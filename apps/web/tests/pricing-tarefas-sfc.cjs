// Run from apps/web: node tests/pricing-tarefas-sfc.cjs
// M-219 (01/12/2026, Prévia 66): Tabela de Preços › Tarefas (components/PrecosTarefas.vue).
// Roda o <script setup> de verdade (api falsa) e renderiza o template no servidor (os
// menus de reka-ui sempre abertos, para conferir os textos). Confere: a barra
// (Buscar tarefa... | Plataforma | Contas | Layout | Excel … N tarefa(s) | Adicionar Tarefa,
// sem Equipes e sem Vincular Integrações), as colunas e larguras, o visual da sub-aba
// Tabela de Preços, os textos das células e dos menus (notas de topo e rodapé EXATAS),
// os horários (09:00 + k × 24 ÷ vezes), o que cada clique grava (PATCH), o "Adicionar
// Tarefa" (só com tudo preenchido), a lixeira com confirmação, o Layout, o Excel
// (tarefas-<departamento>-<data>.xlsx) e que quem não é administrador só lê.
// 04/12/2026 (pedido do Marco): "Tarefas" subiu para a linha dos departamentos e mostra as de
// TODOS (prop `departamentos`), com o filtro Departamento ▾ e a coluna Departamento; e o
// título da coluna "Cobrança" virou "Informativo" (tela, Layout e Excel). Com um departamento
// só (as props de antes) a tela é a de antes — o caso de todos está no fim.
// M-478 (04/12/2026): arrastar a linha no Layout muda a ordem das colunas, com a peça comum de
// verdade (composables/useOrdemColunas.ts; as regras dela em ordem-colunas.cjs).
// M-502 (05/12/2026): a tarefa tem um ou mais centros de custo (segment_ids, M-501): o menu de
// caixinhas na célula Centro de custo, plataformas e contas da soma dos centros, o menu Contas
// separado por centro, uma leitura só da lista e o filtro por algum centro — casos (a)–(h) no fim.
// Revisão: marcar outro centro numa célula "Todas (N)" deixa "Todas" (Eletro Todas (30) + Celular
// = Todas (60) na hora, o teste (a) ao pé da letra); escolha parcial fica como está.
// M-505 (05/12/2026, Prévia 98): a coluna "Informativo" virou "Observação" (chave `cobranca` no
// Layout), com duas linhas ("Cobrança: X" / "Informativo: Y"), o menu com os blocos COBRANÇA
// (Nenhuma, Plataforma, Equipes, usuários) e INFORMATIVO (Nenhum, Equipes, usuários), gravar só
// o par do bloco mexido, a tarefa nova com Informativo "Nenhum" e o Excel com as duas colunas —
// casos (a)–(h) do pedido no bloco "M-505" no fim.
// M-573 (06/12/2026): sem a coluna da lixeira; a caixinha de seleção na 1ª coluna; "+ Incluir"
// (branco) no lugar do "Adicionar Tarefa", com o ✓ e o ✕ da linha nova na célula da Tarefa; à
// direita, a peça da M-550 (aqui um dublê que mostra o contador e o slot da janela; a peça de
// verdade, a janela e a rota de lote ficam em pricing-tarefas-lote-m573.cjs).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

const filename = path.join(__dirname, '../components/PrecosTarefas.vue')
const fonte = fs.readFileSync(filename, 'utf8')
const { descriptor, errors } = parse(fonte, { filename })
assert.deepEqual(errors, [])
// O SFC inteiro compila (script + template).
const sc = compileScript(descriptor, { id: 'precos-tarefas', inlineTemplate: true })
assert.ok(sc.content.length > 0)
const tpl = compileTemplate({ source: descriptor.template.content, filename, id: 'precos-tarefas' })
assert.deepEqual(tpl.errors, [])
const renderizado = {}
new Function('exports', 'require', transpile(tpl.code))(renderizado, require)

// Props e evento (o [tab].vue passa segment-id, departamento — o slug do ?dept= — e
// departamento-nome e ouve 'mudou').
const setup = descriptor.scriptSetup.content
// 04/12/2026: ou `departamentos` (a lista de todos; "Tarefas" subiu para a linha de cima).
assert.match(setup, /type DepartamentoDasTarefas = \{ slug: string; nome: string; segmentId: string \}/)
// M-718: + a área do Gerente e a frase da lista vazia (opcionais; a Vendas não manda).
assert.match(setup, /const props = defineProps<\{\s*segmentId\?: string\s*departamentoNome\?: string\s*departamento\?: string\s*departamentos\?: DepartamentoDasTarefas\[\]\s*(?:\/\/[^\n]*\s*)?area\?: string\s*(?:\/\/[^\n]*\s*)?vazio\?: string\s*\}>\(\)/)
assert.match(setup, /const emit = defineEmits<\{ \(e: 'mudou'\): void \}>\(\)/)
// O Excel pelo mesmo gerador da aba Contas.
assert.match(setup, /^import \{ gerarXlsx, TIPO_XLSX, type CelulaPlanilha \} from '~\/lib\/planilhaXlsx'$/m)
// Só o administrador edita (o papel mesmo).
assert.match(setup, /const podeEditar = useIsAdmin\(\)/)

const planilha = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/planilhaXlsx.ts'), 'utf8')))(planilha)

// M-573: a peça de seleção de verdade (composables/useSelecaoLote.ts; só importa do vue).
const selecaoLote = {}
new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, '../composables/useSelecaoLote.ts'), 'utf8')))(
  selecaoLote, (n) => (n === 'vue' ? Vue : require(n)))

const pecaDaOrdem = transpile(fs.readFileSync(path.join(__dirname, '../composables/useOrdemColunas.ts'), 'utf8'))
const libDaOrdem = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/ordemColunas.ts'), 'utf8')))(libDaOrdem)

const NOMES = [
  'tarefas', 'opcoes', 'carregando', 'erro', 'carregar', 'tarefasOrdenadas', 'tarefasVisiveis',
  'busca', 'plataformasDesmarcadas', 'nomesDesmarcados', 'opcoesFiltroPlataforma', 'opcoesFiltroContas',
  'rotuloFiltroContas', 'alternarNaLista', 'rotuloPlataforma',
  'COLUNAS_LAYOUT', 'CHAVE_COLUNAS_OCULTAS', 'colunasOcultas', 'mostra', 'naTela', 'marcarColunas', 'totalColunas',
  'lerColunasOcultas', 'VEZES_POR_DIA', 'horarios', 'textoHorarios', 'detalheVezes', 'textoFrequencia', 'textoCobranca',
  'nomeArquivoExcel', 'textoPlataformas', 'tituloPlataformas', 'contasDisponiveis', 'textoContas', 'tituloContas',
  'notaContas', 'rodapeCobranca', 'novaAberta', 'salvandoNova', 'nova', 'novaCompleta', 'abrirNova', 'fecharNova',
  'salvarNova', 'linhas', 'vazioDa', 'estaVerde', 'menu', 'menuAberto', 'alternarMenu', 'opcoesPlataformaDa',
  'alternarPlataforma', 'marcarPlataformas', 'alternarConta', 'marcarContas', 'escolherVezes', 'alternarFimDeSemana',
  'escolherCobranca', 'cobrancaMarcada', 'editandoTarefa', 'valorTarefa', 'guardarCampoTarefa', 'abrirTarefa',
  'cancelarTarefa', 'gravarTarefa', 'linhasExcel', 'exportarExcel', 'podeEditar',
  // M-347
  'plataformasDaCelula', 'itensDaTarefa', 'partesDaTarefa', 'textoParaEditar', 'crescer', 'enterNaTarefa', 'enterNaNova',
  // M-349
  'DIAS_DA_SEMANA', 'ehSemanal', 'temDiaDaSemana', 'vezesDoMenu', 'vezesMarcada', 'rodapeFrequencia', 'notaFrequencia',
  'escolherSemanal', 'escolherDia',
  // 04/12/2026: todos os departamentos
  'deptos', 'variosDeptos', 'deptosDesmarcados', 'rotuloFiltroDeptos', 'nomeDoDepto', 'deptoPorChave', 'opcoesPorDepto',
  'opcoesDe',
  // M-502: um ou mais centros de custo por tarefa
  'centrosAZ', 'textoCentros', 'centrosDaTarefa', 'chavePorCentro', 'gruposDeContas', 'mudarCentros', 'alternarCentro',
  'marcarCentros', 'deptosIniciaisDaNova',
  // M-505: Observação (Cobrança + Informativo)
  'textoInformativo', 'escolherInformativo', 'informativoMarcado', 'linhasObservacao', 'tituloObservacao', 'usuariosAZ',
  'NOTA_OBSERVACAO', 'informativoUsuarioDa',
  // M-478
  'COLUNAS', 'colunasNaTela', 'ordemOriginal', 'pegarColuna', 'classeDaColuna', 'estiloDaColuna', 'dicaDaAlca', 'cabecalhoDaColuna',
  // M-573: a peça de seleção (a lixeira da barra)
  'selecao', 'AVISO_THREEMA', 'tarefaPorId', 'nomeNaJanela', 'nomeCurtoDaTarefa', 'fraseExcluir',
  // M-721: o Filtrar de cada coluna no Layout
  'filtrosColunas', 'filtroLayoutAberto', 'buscaDoFiltro', 'tituloDaTarefa', 'valoresDaColuna', 'opcoesDoFiltro',
  'desmarcadosDaColuna', 'filtrarColuna', 'valorDoFiltroMarcado', 'marcarValorDoFiltro', 'marcarValoresDoFiltro',
  'filtroColunaLigado', 'filtroLayoutLigado', 'valoresNaCaixa', 'alternarFiltroLayoutAberto', 'aoAbrirFecharLayout',
]

function armazenamento(inicial = {}) {
  const store = { ...inicial }
  return {
    store,
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v) },
    removeItem: (k) => { delete store[k] },
  }
}

const settle = () => new Promise(setImmediate)

const PV = require('./plataformas-vendas-duble.cjs')
let cadastroPlataformas = PV.ONZE
function montar({ admin = true, segmentId = 'seg-cel', departamentoNome = 'Celular', departamento, departamentos, confirmar = true, ls, area } = {}) {
  const calls = []
  const api = (url, opts = {}) => new Promise((resolve, reject) => calls.push({ url, opts, resolve, reject }))
  const props = Vue.reactive(departamentos ? { departamentos, area } : { segmentId, departamentoNome, departamento, area })
  const emitidos = []
  const mounted = []
  const planilhas = []
  const baixados = []
  const perguntas = []
  const timers = []
  const armaz = ls ?? armazenamento()
  // A peça da ordem lê a guardada antes do onMounted da tela (como no navegador).
  const peca = {}
  const antes = []
  let ordem
  new Function('exports', 'require', 'localStorage', pecaDaOrdem)(peca, (n) => (
    n === 'vue' ? { ...Vue, onMounted: (fn) => antes.push(fn), onBeforeUnmount() {} } : n === '~/lib/ordemColunas' ? libDaOrdem : {}), armaz)
  const script = setup.replace(/^import .*$/gm, '')
  const s = new Function(
    'ref', 'reactive', 'computed', 'watch', 'nextTick', 'onMounted', 'defineProps', 'defineEmits',
    'useApi', 'useIsAdmin', 'isoToday', 'gerarXlsx', 'TIPO_XLSX', 'document', 'URL', 'Blob', 'confirm',
    'localStorage', 'setTimeout', 'useOrdemColunas', 'rotaDeLote', 'useSelecaoLote', 'usePlataformas', 'plataformasVendas',
    `${transpile(script)}\nreturn { ${NOMES.join(', ')} }`,
  )(
    Vue.ref, Vue.reactive, Vue.computed, Vue.watch, Vue.nextTick, (fn) => mounted.push(() => { antes.forEach((f) => f()); fn() }), () => props,
    () => (ev) => emitidos.push(ev), () => ({ api }), () => Vue.computed(() => admin), () => '2026-12-01',
    (linhas, aba) => {
      const bytes = planilha.gerarXlsx(linhas, aba)
      planilhas.push({ linhas, aba })
      return bytes
    },
    planilha.TIPO_XLSX,
    {
      getElementById: () => null,
      createElement: () => {
        const a = { click() { baixados.push(a.download) } }
        return a
      },
    },
    { createObjectURL: () => 'blob:teste', revokeObjectURL() {} },
    class { constructor(partes, opcoes) { this.partes = partes; this.opcoes = opcoes } },
    (texto) => { perguntas.push(texto); return confirmar },
    armaz,
    (fn) => { timers.push(fn); return timers.length },
    (...a) => (ordem = peca.useOrdemColunas(...a)),
    selecaoLote.rotaDeLote,
    selecaoLote.useSelecaoLote,
    // M-769: o cadastro de Plataforma (dublê com as 11 de hoje, ou a lista do caso) e a peça real da Vendas.
    () => PV.usePlataformas(cadastroPlataformas),
    PV.plataformasVendas,
  )
  // Soltar a linha `chave` logo antes da linha `antesDe` do menu (null = depois da última).
  const soltar = (chave, antesDe) => ordem.mover(chave, antesDe, s.COLUNAS_LAYOUT.value.map((c) => c.chave))
  return { s, calls, props, emitidos, mounted, planilhas, baixados, perguntas, timers, armaz, soltar }
}

// Celular: Amazon com 5 contas, Shopee com 2, ML com 1. M-501: cada conta traz o centro dela.
const CONTAS = [
  { id: 'a-atlas', nome: 'atlas', plataforma: 'amazon', equipe: '2' },
  { id: 'a-kia', nome: 'kia', plataforma: 'amazon', equipe: '1' },
  { id: 'a-nexus', nome: 'nexus', plataforma: 'amazon', equipe: '2' },
  { id: 'a-vortan', nome: 'vortan', plataforma: 'amazon', equipe: '1' },
  { id: 'a-vr', nome: 'VR', plataforma: 'amazon', equipe: '2' },
  { id: 's-atlas', nome: 'atlas', plataforma: 'shopee', equipe: '2' },
  { id: 's-kia', nome: 'kia', plataforma: 'shopee', equipe: '1' },
  { id: 'm-forpaper', nome: 'forpaper', plataforma: 'mercadolivre', equipe: '1 / 2' },
].map((c) => ({ ...c, segment_id: 'seg-cel' }))
const conta = (id) => CONTAS.find((c) => c.id === id)
const OPCOES = {
  plataformas: [
    { valor: 'amazon', rotulo: 'Amazon' },
    { valor: 'mercadolivre', rotulo: 'ML' },
    { valor: 'shopee', rotulo: 'Shopee' },
  ],
  contas: CONTAS,
  usuarios: [
    { id: 'u-heis', nome: 'heisenberg' },
    { id: 'u-isr', nome: 'israel' },
    { id: 'u-lon', nome: 'londres' },
    { id: 'u-mar', nome: 'marrocos' },
  ],
  equipes: [
    { equipe: 2, nome: 'Equipe 2', nomes: ['israel'] },
    { equipe: 1, nome: 'Equipe 1', nomes: ['heisenberg', 'londres'] },
    { equipe: 3, nome: 'Equipe 3', nomes: ['marrocos'] },
  ],
}
function tarefa(v = {}) {
  return {
    id: 't1',
    segment_id: 'seg-cel',
    plataformas: ['amazon'],
    contas: ['a-atlas', 'a-kia', 'a-nexus', 'a-vortan', 'a-vr'].map(conta),
    tarefa: 'Corrigir os anúncios com pendência no DaVinci',
    vezes_por_dia: 1,
    fim_de_semana: false,
    cobranca_tipo: 'equipe',
    cobranca_usuario: null,
    // M-504: o Informativo (as tarefas de hoje ficam "nenhum").
    informativo_tipo: 'nenhum',
    informativo_usuario_id: null,
    informativo_usuario: null,
    ativo: true,
    criado_em: '2026-12-01T12:00:00-03:00',
    criado_por_nome: 'heisenberg',
    ultimo_disparo_em: null,
    ...v,
    // M-501: os centros da tarefa (sem eles no fixture, o segment_id dela).
    segment_ids: v.segment_ids ?? [v.segment_id ?? 'seg-cel'],
  }
}
const T1 = () => tarefa()
const T2 = () => tarefa({
  id: 't2',
  plataformas: ['shopee', 'amazon'],
  contas: ['s-kia', 'a-vortan', 'a-kia'].map(conta),
  tarefa: 'Conferir preços',
  vezes_por_dia: 2,
  fim_de_semana: true,
  cobranca_tipo: 'usuario',
  cobranca_usuario: { id: 'u-heis', nome: 'heisenberg' },
})
const T3 = () => tarefa({
  id: 't3',
  plataformas: ['mercadolivre'],
  contas: [conta('m-forpaper')],
  tarefa: 'Ajustar estoque',
  vezes_por_dia: 6,
  cobranca_tipo: 'plataforma',
})

async function carregado(opcoes = {}, lista = [T1(), T2(), T3()]) {
  const m = montar(opcoes)
  assert.equal(m.mounted.length, 1)
  m.mounted[0]()
  const admin = opcoes.admin ?? true
  assert.equal(m.calls[0].url, `/api/pricing/tarefas?segment_id=${opcoes.segmentId ?? 'seg-cel'}`)
  m.calls[0].resolve(lista)
  // /tarefas/opcoes é de todos (o "Todas (N)" das células); usuários e equipes só vêm
  // para o administrador.
  assert.equal(m.calls[1].url, `/api/pricing/tarefas/opcoes?segment_id=${opcoes.segmentId ?? 'seg-cel'}`)
  m.calls[1].resolve(admin ? OPCOES : { ...OPCOES, usuarios: [], equipes: [] })
  await settle()
  m.calls.length = 0
  return m
}

const ICONES = ['AlertCircle', 'Check', 'ChevronDown', 'Download', 'Loader2', 'Plus', 'Search', 'Trash2', 'X']
async function render(s) {
  // M-718: `vazio` (a frase da lista vazia de outra área) é prop; a Vendas não manda.
  const app = Vue.createSSRApp({ props: ['vazio'], setup: () => s, render: renderizado.render })
  for (const nome of ICONES) app.component(nome, { render: () => Vue.h('i', { 'data-icone': nome }) })
  // M-573: dublês da peça (o contador, o slot da janela e a caixinha; a de verdade fica no
  // pricing-tarefas-lote-m573.cjs).
  app.component('SelecaoLoteBarra', {
    props: ['selecao'],
    setup: (p, { slots }) => () => Vue.h('div', { 'data-selecao': '' }, [
      Vue.h('span', { 'data-contador': '' }, p.selecao.contador),
      Vue.h('div', { 'data-slot-janela': '' }, slots.janela?.({ acao: null, itens: [], detalhes: null })),
    ]),
  })
  app.component('SelecaoLoteCaixa', {
    props: ['selecao', 'item'],
    setup: (p) => () => Vue.h('input', { type: 'checkbox', 'data-selecionar': p.item.id, disabled: !p.selecao.podeMarcar }),
  })
  app.component('SelecaoLoteResultado', { props: ['selecao'], setup: () => () => null })
  // M-828 (13/12/2026): a célula Plataforma mostra o símbolo (PlataformaSimbolo): um dublê.
  app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho', 'decorativo'], setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma }) })
  // Popovers do reka-ui: aqui sempre abertos, para conferir os menus.
  for (const nome of ['PopoverRoot', 'PopoverTrigger', 'PopoverPortal', 'PopoverContent']) {
    app.component(nome, { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', nome === 'PopoverContent' ? attrs : {}, slots.default?.()) })
  }
  return renderToString(app)
}

const semTags = (html) => html.replace(/<!--[\s\S]*?-->/g, '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const desescapa = (t) => t.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
// O trecho de um menu da célula (data-menu-celula="x") da linha `id`.
function menuDaLinha(html, id, campo) {
  const ini = html.indexOf(`data-linha-tarefa="${id}"`)
  assert.ok(ini > 0, `linha ${id}`)
  const fim = html.indexOf('data-linha-tarefa=', ini + 10)
  const linha = html.slice(ini, fim > 0 ? fim : undefined)
  const i = linha.indexOf(`data-menu-celula="${campo}"`)
  assert.ok(i > 0, `menu ${campo} da linha ${id}`)
  const abre = linha.lastIndexOf('<div', i)
  // até o fim da célula
  return linha.slice(abre, linha.indexOf('</td>', i))
}
// As caixinhas de um trecho: [valor do atributo, marcada].
function caixasDe(trecho, atributo) {
  return [...trecho.matchAll(/<input [^>]*>/g)]
    .map((m) => [new RegExp(`${atributo}="([^"]*)"`).exec(m[0])?.[1], /\schecked(\s|>|=)/.test(m[0])])
    .filter(([v]) => v != null)
}
function linhaHtml(html, id) {
  const ini = html.indexOf(`data-linha-tarefa="${id}"`)
  const fim = html.indexOf('data-linha-tarefa=', ini + 10)
  return html.slice(html.lastIndexOf('<tr', ini), fim > 0 ? html.lastIndexOf('<tr', fim) : html.indexOf('</tbody>'))
}
// As células de uma linha, só o texto do botão/div (sem os menus). M-347: Plataforma e
// Conta têm pedaços (<span>) dentro do botão/div; a Tarefa, uma linha por parte.
function textosDasCelulas(html, id) {
  const l = linhaHtml(html, id)
  const out = []
  for (const m of l.matchAll(/<td[^>]*data-coluna="(\w+)"[^>]*>([\s\S]*?)<\/td>/g)) {
    if (m[1] === 'selecao') continue // M-573: a caixinha de seleção (sem texto)
    const corpo = m[2]
    const cel = /data-celula="\w+"[^>]*>([\s\S]*?)<\/button>/.exec(corpo)
      || /data-leitura="\w+"[^>]*>([\s\S]*?)<\/div>/.exec(corpo)
      || /<div class="truncate"[^>]*>([^<]*)</.exec(corpo)
    out.push([m[1], desescapa(semTags(cel ? cel[1] : corpo))])
  }
  return out
}
// O <td> de uma coluna da linha `id`, sem os comentários do SSR.
function celulaHtml(html, id, coluna) {
  const m = new RegExp(`<td[^>]*data-coluna="${coluna}"[^>]*>([\\s\\S]*?)<\\/td>`).exec(linhaHtml(html, id))
  assert.ok(m, `${coluna} da linha ${id}`)
  return m[0].replace(/<!--[\s\S]*?-->/g, '')
}
// As partes da Tarefa na tela: [tipo, classe, texto].
function partesNaTela(html, id) {
  return [...celulaHtml(html, id, 'tarefa').matchAll(/<div(?: class="([^"]*)")? data-parte-tarefa="(\w+)">([\s\S]*?)<\/div>/g)]
    .map((m) => [m[2], m[1] || '', desescapa(semTags(m[3]))])
}

async function run() {
  // ------------------------------------------------ M-769: nomes do cadastro de Plataforma
  {
    // Antes de /tarefas/opcoes chegar: o nome do cadastro; código fora dele, o próprio código.
    const { s } = montar()
    assert.deepEqual(['mercadolivre', 'aliexpress', 'tiktok', 'xyz'].map(s.rotuloPlataforma), ['ML', 'AliExpress', 'TikTok', 'xyz'])
    // Renomeado o ml no cadastro: "Mercado Livre" (o que /tarefas/opcoes trouxer, também do cadastro, vale primeiro).
    cadastroPlataformas = PV.ONZE.map((p) => (p.codigo === 'ml' ? { ...p, nome: 'Mercado Livre' } : p))
    const r = montar().s
    assert.equal(r.rotuloPlataforma('mercadolivre'), 'Mercado Livre')
    cadastroPlataformas = PV.ONZE
    console.log('pricing-tarefas-sfc: nomes do cadastro (M-769) ok')
  }
  // ------------------------------------------------ horários e textos
  {
    const { s } = montar()
    // M-349: 12x e 24x saíram do menu (os horários delas continuam na conta).
    assert.deepEqual(s.VEZES_POR_DIA, [1, 2, 3, 4, 6, 8], 'as vezes do menu, sem 12 e 24')
    assert.deepEqual(s.horarios(1), ['09:00'])
    assert.deepEqual(s.horarios(2), ['09:00', '21:00'])
    assert.deepEqual(s.horarios(3), ['09:00', '17:00', '01:00'])
    assert.deepEqual(s.horarios(4), ['09:00', '15:00', '21:00', '03:00'])
    assert.deepEqual(s.horarios(6), ['09:00', '13:00', '17:00', '21:00', '01:00', '05:00'])
    assert.deepEqual(s.horarios(8), ['09:00', '12:00', '15:00', '18:00', '21:00', '00:00', '03:00', '06:00'])
    assert.deepEqual(s.horarios(12), ['09:00', '11:00', '13:00', '15:00', '17:00', '19:00', '21:00', '23:00', '01:00', '03:00', '05:00', '07:00'])
    const h24 = s.horarios(24)
    assert.equal(h24.length, 24)
    assert.equal(h24[0], '09:00')
    assert.equal(h24[14], '23:00')
    assert.equal(h24[15], '00:00')
    assert.equal(h24[23], '08:00')
    assert.equal(s.textoHorarios(2), 'Horários: 09:00, 21:00.')
    assert.equal(s.textoHorarios(6), 'Horários: 09:00, 13:00, 17:00, 21:00, 01:00, 05:00.')
    assert.equal(s.textoHorarios(1), 'Horários: 09:00.')
    assert.deepEqual([1, 2, 3, 4, 6, 8, 12, 24].map(s.detalheVezes),
      ['às 09:00', 'a cada 12 h', 'a cada 8 h', 'a cada 6 h', 'a cada 4 h', 'a cada 3 h', 'a cada 2 h', 'a cada 1 h'])
    // M-349: a célula sem o fim de semana; a semanal com o dia (0 = segunda … 6 = domingo).
    assert.equal(s.textoFrequencia(1, null), '1x ao dia')
    assert.equal(s.textoFrequencia(2, undefined), '2x ao dia')
    assert.equal(s.textoFrequencia(12, null), '12x ao dia')
    assert.equal(s.textoFrequencia(null, null), '—')
    assert.equal(s.textoFrequencia(null, null, '— escolha —'), '— escolha —')
    assert.deepEqual([0, 1, 2, 3, 4, 5, 6].map((d) => s.textoFrequencia(1, d)), [
      '1x por semana · segunda', '1x por semana · terça', '1x por semana · quarta', '1x por semana · quinta',
      '1x por semana · sexta', '1x por semana · sábado', '1x por semana · domingo',
    ])
    assert.equal(s.ehSemanal(0), true, 'o 0 (segunda) vale')
    assert.equal(s.ehSemanal(null), false)
    assert.equal(s.ehSemanal(undefined), false)
    assert.equal(s.ehSemanal(7), false)
    assert.deepEqual(s.DIAS_DA_SEMANA, ['Segunda-feira', 'Terça-feira', 'Quarta-feira', 'Quinta-feira', 'Sexta-feira', 'Sábado', 'Domingo'])
    // M-348: nomes curtos — "Plataforma", "Equipes" e só o nome do usuário.
    assert.equal(s.textoCobranca('plataforma', null), 'Plataforma')
    assert.equal(s.textoCobranca('equipe', null), 'Equipes')
    assert.equal(s.textoCobranca('usuario', { id: 'u', nome: 'heisenberg' }), 'heisenberg')
    // Usuário que não está mais na lista: o nome que vem gravado na tarefa, sem "Threema · ".
    assert.equal(s.textoCobranca('usuario', { id: 'u-fora', nome: 'harry potter' }), 'harry potter')
    assert.equal(s.textoCobranca(null, null), '—')
    assert.equal(s.textoCobranca(null, null, '— escolha —'), '— escolha —', 'tarefa nova sem escolha')
    for (const t of ['plataforma', 'equipe']) assert.doesNotMatch(s.textoCobranca(t, null), /Threema|Direto|equipe das contas/i)
    assert.equal(s.nomeArquivoExcel('Celular', '2026-12-01'), 'tarefas-celular-2026-12-01.xlsx')
    assert.equal(s.nomeArquivoExcel('Eletro', '2026-12-01'), 'tarefas-eletro-2026-12-01.xlsx')
    assert.equal(s.nomeArquivoExcel('Câmeras e Áudio', '2026-12-01'), 'tarefas-cameras-e-audio-2026-12-01.xlsx')
  }

  // ------------------------------------------------ admin: barra, colunas, células, menus
  {
    const { s } = await carregado()
    assert.equal(s.carregando.value, false)
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t1', 't2', 't3'], 'A–Z: Amazon, "Amazon, Shopee", ML')
    const html = await render(s)

    // Barra: Buscar | Plataforma | Contas | Layout | Excel | + Incluir e, à direita, a peça
    // (M-573: no lugar do "N tarefa(s)" e do "Adicionar Tarefa").
    const barra = html.slice(html.indexOf('data-barra-tarefas'), html.indexOf('data-tabela-tarefas'))
    assert.match(barra, /placeholder="Buscar tarefa\.\.\."/)
    const ordem = ['data-campo="busca-tarefas"', 'data-filtro-plataforma', 'data-filtro-contas', 'data-acao="layout-tarefas"',
      'data-acao="excel-tarefas"', 'data-acao="incluir"', 'data-selecao', 'data-contador']
    const pos = ordem.map((o) => barra.indexOf(o))
    assert.ok(pos.every((p) => p > 0), `tudo na barra: ${pos}`)
    assert.deepEqual([...pos].sort((a, b) => a - b), pos, 'na ordem da M-573')
    assert.match(semTags(barra), /\b3 tarefas · 0 selecionadas\b/)
    assert.doesNotMatch(barra, /tarefa\(s\)|data-contador-tarefas|Adicionar Tarefa|adicionar-tarefa|Atualizar/)
    assert.match(barra, /<button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir">/, '+ Incluir branco')
    assert.match(semTags(barra), /\bIncluir\b/)
    assert.doesNotMatch(semTags(barra), /Equipes|Vincular Integrações/, 'sem Equipes e sem Vincular Integrações')
    for (const filtro of ['data-menu-plataforma', 'data-menu-contas', 'data-menu-layout-tarefas']) {
      const i = barra.indexOf(filtro)
      const menu = semTags(barra.slice(i, barra.indexOf('</label>', i)))
      assert.match(menu, /^.*Marcar todas · Limpar/, `${filtro}: "Marcar todas · Limpar" no alto`)
    }
    // Filtros pelas tarefas do departamento, A–Z.
    assert.deepEqual(s.opcoesFiltroPlataforma.value, ['amazon', 'mercadolivre', 'shopee'])
    assert.deepEqual(s.opcoesFiltroContas.value.map((o) => o.rotulo), ['atlas', 'forpaper', 'kia', 'nexus', 'vortan', 'VR'])

    // Cabeçalho: visual da sub-aba Tabela de Preços (branco, 24px, 11px/600), larguras da M-219.
    const thead = html.slice(html.indexOf('<thead'), html.indexOf('</thead>'))
    assert.match(thead, /<thead class="sticky top-0 bg-background z-10">/)
    const ths = [...thead.matchAll(/<th class="([^"]*)" data-coluna="(\w+)"[^>]*>([^<]*)<\/th>/g)].map((m) => [m[2], m[3], m[1]])
    assert.deepEqual(ths.map(([c, t]) => [c, t]), [
      ['plataforma', 'Plataforma'], ['conta', 'Conta'], ['tarefa', 'Tarefa'], ['frequencia', 'Frequência'],
      ['cobranca', 'Observação'],
    ])
    // M-573: a caixinha de seleção na 1ª coluna (32px, cabeçalho vazio); sem a lixeira.
    assert.match(thead.replace(/<!--[\s\S]*?-->/g, ''), /<tr><th class="h-6 px-2 py-0 align-middle w-8 min-w-\[32px\] max-w-\[32px\]" aria-label="Seleção" data-coluna="selecao"><\/th><th[^>]*data-coluna="plataforma"/)
    assert.doesNotMatch(html, /data-coluna="lixeira"|data-acao="excluir-tarefa"/)
    // 04/12/2026: com um departamento só, sem o filtro e sem a coluna Departamento.
    assert.equal(s.variosDeptos.value, false)
    assert.doesNotMatch(html, /data-filtro-departamento|data-menu-departamento|data-coluna="departamento"/)
    for (const [c, , cls] of ths) {
      assert.match(cls, /(^| )h-6 px-2 py-0 align-middle /, `${c}: 24px`)
      assert.match(cls, /text-\[11px\] font-semibold leading-\[14px\]/, `${c}: 11px/600`)
      assert.doesNotMatch(cls, /border/, `${c}: sem linha vertical`)
    }
    const classe = Object.fromEntries(ths.map(([c, , cls]) => [c, cls]))
    // M-347: Plataforma 150, Conta 130, Frequência 215; Tarefa o resto, nunca menos de 240px.
    // M-505: Observação (a antiga Cobrança) com 190px, à esquerda.
    assert.match(classe.plataforma, /text-left .*w-\[150px\] min-w-\[150px\] max-w-\[150px\]/)
    assert.match(classe.conta, /text-center .*w-\[130px\] min-w-\[130px\] max-w-\[130px\]/)
    assert.match(classe.tarefa, /text-left/)
    assert.doesNotMatch(classe.tarefa, /(^| )(max-)?w-\[/, 'Tarefa ocupa o resto')
    assert.match(classe.tarefa, /(^| )min-w-\[240px\]( |$)/, 'nunca menos de 240px')
    assert.match(classe.frequencia, /text-center .*w-\[215px\] min-w-\[215px\] max-w-\[215px\]/)
    assert.match(classe.cobranca, /text-left .*w-\[190px\] min-w-\[190px\] max-w-\[190px\]/)
    // Tela estreita: a tabela rola de lado, por dentro da moldura.
    assert.match(html, /<div class="border rounded overflow-auto max-h-\[calc\(100vh-320px\)\]">\s*<table class="tabela-padrao w-full/)

    // Linhas: 34px só com o traço de cima; 12px; sem linha vertical nem de grupo; sem seta na célula.
    const tbody = html.slice(html.indexOf('<tbody'), html.indexOf('</tbody>'))
    const trs = [...tbody.matchAll(/<tr class="([^"]*)"/g)].map((m) => m[1])
    assert.equal(trs.length, 3, 'uma linha por tarefa, sem linha de grupo')
    // M-347: 34px no mínimo (a altura da <tr> cresce com o texto) e tudo no meio, na vertical.
    for (const c of trs) assert.match(c, /^h-\[34px\] border-t align-middle\b/)
    for (const c of trs) assert.doesNotMatch(c, /hover:/, 'M-237: a linha com o mouse vem da .tabela-padrao')
    assert.doesNotMatch(tbody, /border-[lrxy]\b|border-[lr]-|divide-x/, 'sem linha vertical')
    assert.doesNotMatch(tbody.replace(/data-menu-celula[\s\S]*?<\/td>/g, ''), /data-icone="ChevronDown"/, 'sem seta na célula')
    // 12px; a Tarefa com 8px em cima e embaixo e linha de 18px.
    for (const m of tbody.matchAll(/<td class="([^"]*)"[^>]*data-coluna=/g)) assert.match(m[1], /px-2 py-[12] text-xs/, '12px')
    assert.match(html, /<table class="tabela-padrao w-full text-xs border-collapse"/)

    // Células.
    assert.deepEqual(textosDasCelulas(html, 't1'), [
      ['plataforma', 'Amazon'], ['conta', 'Todas (5)'], ['tarefa', 'Corrigir os anúncios com pendência no DaVinci'],
      ['frequencia', '1x ao dia'], ['cobranca', 'Cobrança: Equipes Informativo: —'],
    ])
    assert.deepEqual(textosDasCelulas(html, 't2'), [
      ['plataforma', 'Amazon, Shopee'], ['conta', 'kia, kia, vortan'], ['tarefa', 'Conferir preços'],
      ['frequencia', '2x ao dia'], ['cobranca', 'Cobrança: heisenberg Informativo: —'],
    ])
    assert.deepEqual(textosDasCelulas(html, 't3'), [
      ['plataforma', 'ML'], ['conta', 'forpaper'], ['tarefa', 'Ajustar estoque'],
      ['frequencia', '6x ao dia'], ['cobranca', 'Cobrança: Plataforma Informativo: —'],
    ])
    // M-348: ao passar o mouse, o mesmo nome curto. M-505: as duas linhas.
    assert.match(celulaHtml(html, 't1', 'cobranca'), /title="Cobrança: Equipes\nInformativo: —"[^>]*data-celula="cobranca"/)
    assert.match(celulaHtml(html, 't2', 'cobranca'), /title="Cobrança: heisenberg\nInformativo: —"[^>]*data-celula="cobranca"/)
    assert.match(celulaHtml(html, 't3', 'cobranca'), /title="Cobrança: Plataforma\nInformativo: —"[^>]*data-celula="cobranca"/)
    // Nomes inteiros ao passar o mouse. M-347: a Tarefa inteira (sem "…"), 12px, linha de
    // 18px, 8px em cima e embaixo, palavra comprida quebra; a Conta em até 3 linhas e "…";
    // a Plataforma inteira, quebrando só entre os nomes.
    const l1 = linhaHtml(html, 't1')
    assert.match(l1, /title="atlas, kia, nexus, vortan, VR"[^>]*data-celula="contas"/)
    const tdTarefa = celulaHtml(html, 't1', 'tarefa')
    assert.match(tdTarefa, /^<td class="w-full min-w-\[240px\] px-2 py-2 text-xs leading-\[18px\] text-left/)
    assert.doesNotMatch(tdTarefa, /truncate|max-w-0|title=/, 'sem cortar')
    assert.match(tdTarefa, /<div class="\[overflow-wrap:anywhere\]" data-texto-tarefa>/)
    assert.deepEqual(partesNaTela(html, 't1'), [['texto', '', 'Corrigir os anúncios com pendência no DaVinci']])
    assert.match(celulaHtml(html, 't1', 'conta'), /data-celula="contas"><span class="line-clamp-3 \[overflow-wrap:anywhere\]">Todas \(5\)<\/span><\/button>/)
    for (const c of ['plataforma', 'conta']) assert.doesNotMatch(celulaHtml(html, 't1', c).replace(/data-menu-celula[\s\S]*$/, ''), /truncate/, `${c} sem cortar numa linha`)
    {
      const td = celulaHtml(html, 't2', 'plataforma')
      const botao = /data-celula="plataformas">([\s\S]*?)<\/button>/.exec(td)[1]
      // M-828 (13/12/2026): só os símbolos (o nome de cada um no title, aria-hidden), e o texto de antes
      // para o leitor de tela (sr-only).
      assert.equal(botao.trim().replace(/>\s+</g, '><'), '<span class="sr-only">Amazon, Shopee</span><span class="inline-flex flex-wrap items-center gap-1 align-middle" aria-hidden="true" data-simbolos-plataforma><span class="inline-flex" title="Amazon" data-simbolo-plataforma="amazon"><i data-simbolo="amazon"></i></span><span class="inline-flex" title="Shopee" data-simbolo-plataforma="shopee"><i data-simbolo="shopee"></i></span></span>',
        'um símbolo por plataforma, com o nome no title')
    }
    assert.match(linhaHtml(html, 't2'), /title="Amazon · kia, Amazon · vortan, Shopee · kia"[^>]*data-celula="contas"/,
      'com várias plataformas, "Amazon · kia" ao passar o mouse')
    // Todas as plataformas marcadas: "Todas (3)".
    assert.equal(s.textoPlataformas(['shopee', 'mercadolivre', 'amazon']), 'Todas (3)')
    assert.equal(s.tituloPlataformas(['shopee', 'mercadolivre', 'amazon']), 'Amazon, ML, Shopee')
    assert.equal(s.textoPlataformas([]), '—')
    assert.equal(s.textoContas(['amazon'], []), '—')
    assert.equal(s.textoContas(['amazon'], [conta('a-vortan'), conta('a-kia')]), 'kia, vortan')

    // Menus da célula: 12px, linha de 24px, 256px, raio 8px, sombra, caixinha 16px azul.
    for (const campo of ['plataformas', 'contas', 'frequencia', 'cobranca']) {
      const m = menuDaLinha(html, 't1', campo)
      // M-505 (revisão): o da Observação é ainda limitado pela altura livre (coluna flex que rola).
      const ALTURA = campo === 'cobranca' ? 'flex w-64 max-w-\\[calc\\(100vw-16px\\)\\] max-h-\\[var\\(--reka-popover-content-available-height\\)\\] flex-col overflow-y-auto' : 'w-64 max-w-\\[calc\\(100vw-16px\\)\\]'
      assert.match(m, new RegExp(`class="z-\\[70\\] ${ALTURA} rounded-lg border bg-background p-2 text-xs shadow-lg"`), `${campo}: menu`)
      const caixas = [...m.matchAll(/<input type="checkbox" class="([^"]*)"/g)].map((x) => x[1])
      assert.ok(caixas.length > 0)
      for (const c of caixas) assert.equal(c, 'size-4 shrink-0 accent-primary', `${campo}: caixinha 16px azul`)
      for (const x of m.matchAll(/<label class="([^"]*)"/g)) assert.match(x[1], /^flex h-6 /, `${campo}: linha de 24px`)
    }
    // Plataforma: várias, A–Z, com "Marcar todas · Limpar".
    {
      const m = menuDaLinha(html, 't1', 'plataformas')
      assert.equal(semTags(m), 'Marcar todas · Limpar Amazon ML Shopee')
      assert.deepEqual(caixasDe(m, 'data-plataforma'), [['amazon', true], ['mercadolivre', false], ['shopee', false]])
    }
    // Conta: só as das plataformas escolhidas, A–Z, com a nota.
    {
      const m = menuDaLinha(html, 't1', 'contas')
      assert.equal(semTags(m), 'Só as contas da plataforma escolhida (Amazon). Marcar todas · Limpar atlas kia nexus vortan VR')
      const m2 = menuDaLinha(html, 't2', 'contas')
      assert.equal(semTags(m2), 'Só as contas das plataformas escolhidas. Marcar todas · Limpar '
        + 'Amazon · atlas Amazon · kia Amazon · nexus Amazon · vortan Amazon · VR Shopee · atlas Shopee · kia')
      assert.deepEqual(caixasDe(m2, 'data-conta').filter(([, c]) => c).map(([v]) => v), ['a-kia', 'a-vortan', 's-kia'])
    }
    // Frequência: uma; "às 09:00" / "a cada N h"; separador; fim de semana; nota e horários.
    {
      // M-349: sem 12x e 24x; sem a chave dia_da_semana no servidor, sem a semanal e a nota de antes.
      assert.equal(s.temDiaDaSemana.value, false)
      const m = menuDaLinha(html, 't3', 'frequencia')
      assert.equal(desescapa(semTags(m)),
        'Sempre diária: escolha quantas vezes por dia. Os horários se dividem por igual nas 24 horas, a partir das 09:00. '
        + '1x ao dia às 09:00 2x ao dia a cada 12 h 3x ao dia a cada 8 h 4x ao dia a cada 6 h 6x ao dia a cada 4 h '
        + '8x ao dia a cada 3 h Fazer aos finais de semana '
        + 'Horários: 09:00, 13:00, 17:00, 21:00, 01:00, 05:00.')
      assert.doesNotMatch(m, /data-frequencia=|data-dia=|data-dias-semana/, 'sem a semanal')
      assert.match(m, /<div class="my-1 border-t">/, 'separador antes do fim de semana')
      assert.deepEqual(caixasDe(m, 'data-vezes').filter(([, c]) => c).map(([v]) => v), ['6'], 'uma só')
      assert.deepEqual(caixasDe(m, 'data-campo'), [['fim-de-semana', false]])
      assert.deepEqual(caixasDe(menuDaLinha(html, 't2', 'frequencia'), 'data-campo'), [['fim-de-semana', true]])
      assert.match(semTags(menuDaLinha(html, 't2', 'frequencia')), /Horários: 09:00, 21:00\.$/)
    }
    // Cobrança: uma; Plataforma; separador; Pelo Threema; Equipes; usuários A–Z; nota e rodapé (M-348).
    // M-505: o menu Observação — nota nova; COBRANÇA (Nenhuma, Plataforma, Pelo Threema, Equipes,
    // usuários A–Z); traço; INFORMATIVO (Nenhum, Pelo Threema, Equipes, usuários A–Z); rodapé.
    {
      const RODAPE = 'Pelo Threema vai uma cobrança dividida por equipe. "Equipes": cada equipe recebe a sua parte '
        + '(Equipe 1: heisenberg, londres; Equipe 2: israel; Equipe 3: marrocos).'
      assert.equal(s.rodapeCobranca.value, RODAPE)
      // M-933: A–Z pelo Nome do cadastro (o número pelo valor); sem nome, "—", no fim e pelo número.
      {
        const antes = s.opcoesPorDepto.value
        const com = (equipes) => { s.opcoesPorDepto.value = Object.fromEntries(Object.entries(antes).map(([k, o]) => [k, { ...o, equipes }])) }
        com([
          { equipe: 9, nomes: ['zeca'] }, { equipe: 10, nome: 'Equipe 10', nomes: ['dez'] }, { equipe: 1, nome: 'Londres', nomes: ['londres'] },
          { equipe: 8, nome: null, nomes: ['ana'] }, { equipe: 2, nome: 'Equipe 2', nomes: ['israel'] },
        ])
        assert.match(s.rodapeCobranca.value, / \(Equipe 2: israel; Equipe 10: dez; Londres: londres; —: ana; —: zeca\)\.$/)
        com([])
        assert.match(s.rodapeCobranca.value, /"Equipes": cada equipe recebe a sua parte\.$/)
        s.opcoesPorDepto.value = antes
        assert.equal(s.rodapeCobranca.value, RODAPE)
      }
      const m = menuDaLinha(html, 't2', 'cobranca')
      assert.equal(desescapa(semTags(m)),
        'Cobrança: quem faz ou cobra a tarefa (a plataforma faz sozinha; pelo Threema cobra o usuário). '
        + 'Informativo: quem só recebe o aviso pelo Threema, sem cobrança. '
        + 'Cobrança Nenhuma Plataforma Pelo Threema Equipes heisenberg israel londres marrocos '
        + 'Informativo Nenhum Pelo Threema Equipes heisenberg israel londres marrocos ' + RODAPE)
      assert.doesNotMatch(desescapa(semTags(html)), /Direto na plataforma|Equipe das contas|equipe das contas|Threema · /,
        'nomes antigos não sobram nesta tela')
      assert.match(m, /<div class="my-1 border-t">/, 'separador')
      assert.deepEqual(caixasDe(m, 'data-cobranca'), [['nenhuma', false], ['plataforma', false], ['equipe', false]])
      assert.deepEqual(caixasDe(m, 'data-cobranca-usuario').filter(([, c]) => c).map(([v]) => v), ['u-heis'])
      assert.deepEqual(caixasDe(menuDaLinha(html, 't1', 'cobranca'), 'data-cobranca'), [['nenhuma', false], ['plataforma', false], ['equipe', true]])
      // M-505: as tarefas de hoje com o Informativo "Nenhum" marcado.
      assert.deepEqual(caixasDe(m, 'data-informativo'), [['nenhum', true], ['equipe', false]])
      assert.deepEqual(caixasDe(m, 'data-informativo-usuario').filter(([, c]) => c), [])
    }
    // M-573: a caixinha em cada linha (administrador), sem a lixeira por linha; a caixinha não abre
    // a edição (a célula dela para o clique).
    assert.equal((tbody.match(/<td class="px-2 py-1 text-xs text-center w-8 min-w-\[32px\] max-w-\[32px\]" data-coluna="selecao">/g) || []).length, 3)
    assert.deepEqual([...tbody.matchAll(/data-selecionar="(\w+)"/g)].map((m) => m[1]), ['t1', 't2', 't3'])
    assert.doesNotMatch(tbody, /<input[^>]*data-selecionar[^>]*disabled/, 'administrador marca')
    assert.doesNotMatch(tbody, /data-acao="excluir-tarefa"|data-icone="Trash2"/)
    assert.doesNotMatch(semTags(html), /Ajuda/)
  }

  // ------------------------------------------------ cliques gravam na hora (PATCH) + verde
  {
    const { s, calls, timers } = await carregado()
    const linha = (id) => s.linhas.value.find((l) => l.id === id)
    // Abrir menu.
    s.alternarMenu('t2', 'plataformas', true)
    assert.equal(s.menuAberto('t2', 'plataformas'), true)
    s.alternarMenu('t2', 'plataformas', false)
    assert.equal(s.menu.value, null)
    // Tirar a Shopee tira as contas dela na mesma gravação.
    s.alternarPlataforma(linha('t2'), 'shopee')
    const t2 = s.tarefas.value.find((t) => t.id === 't2')
    assert.deepEqual(t2.plataformas, ['amazon'])
    assert.deepEqual(t2.contas.map((c) => c.id), ['a-vortan', 'a-kia'], 'na tela já sem a kia da Shopee')
    await settle()
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, '/api/pricing/tarefas/t2')
    assert.deepEqual(calls[0].opts, { method: 'PATCH', body: { plataformas: ['amazon'] } })
    calls[0].resolve(tarefa({ ...T2(), plataformas: ['amazon'], contas: [conta('a-kia'), conta('a-vortan')] }))
    await settle()
    assert.equal(s.estaVerde('t2', 'plataformas'), true, 'verde de "gravado"')
    timers.at(-1)()
    assert.equal(s.estaVerde('t2', 'plataformas'), false, 'por 1,2 s')
    calls.length = 0

    // Contas: várias.
    s.alternarConta(linha('t2'), 'a-atlas')
    await settle()
    assert.deepEqual(calls[0].opts, { method: 'PATCH', body: { conta_ids: ['a-kia', 'a-vortan', 'a-atlas'] } })
    calls[0].resolve(tarefa({ ...T2(), plataformas: ['amazon'], contas: ['a-atlas', 'a-kia', 'a-vortan'].map(conta) }))
    await settle()
    calls.length = 0
    s.marcarContas(linha('t2'), true)
    await settle()
    assert.deepEqual(calls[0].opts.body, { conta_ids: ['a-atlas', 'a-kia', 'a-nexus', 'a-vortan', 'a-vr'] })
    calls[0].resolve(tarefa({ ...T2(), plataformas: ['amazon'], contas: ['a-atlas', 'a-kia', 'a-nexus', 'a-vortan', 'a-vr'].map(conta) }))
    await settle()
    assert.equal(s.textoContas(['amazon'], s.tarefas.value.find((t) => t.id === 't2').contas), 'Todas (5)')
    calls.length = 0

    // Frequência: uma; e o fim de semana.
    s.escolherVezes(linha('t1'), 6)
    await settle()
    assert.deepEqual(calls[0].opts.body, { vezes_por_dia: 6 })
    calls[0].resolve(tarefa({ vezes_por_dia: 6 }))
    await settle()
    calls.length = 0
    // Clicar de novo na marcada: não grava e a caixa continua marcada (uma escolha só).
    const caixa = { checked: false }
    s.escolherVezes(linha('t1'), 6, { target: caixa })
    await settle()
    assert.equal(calls.length, 0, 'a mesma escolha não grava de novo')
    assert.equal(caixa.checked, true, 'a caixa marcada não desmarca sozinha')
    s.alternarFimDeSemana(linha('t1'))
    await settle()
    assert.deepEqual(calls[0].opts.body, { fim_de_semana: true })
    calls[0].resolve(tarefa({ vezes_por_dia: 6, fim_de_semana: true }))
    await settle()
    calls.length = 0

    // Cobrança: o usuário só vai no tipo "usuario".
    s.escolherCobranca(linha('t1'), 'usuario', { id: 'u-isr', nome: 'israel' })
    await settle()
    assert.deepEqual(calls[0].opts.body, { cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-isr' })
    calls[0].resolve(tarefa({ vezes_por_dia: 6, fim_de_semana: true, cobranca_tipo: 'usuario', cobranca_usuario: { id: 'u-isr', nome: 'israel' } }))
    await settle()
    calls.length = 0
    s.escolherCobranca(linha('t1'), 'plataforma')
    await settle()
    // M-505: o par da Cobrança, com o usuário vazio fora do "usuario".
    assert.deepEqual(calls[0].opts.body, { cobranca_tipo: 'plataforma', cobranca_usuario_id: null })
    calls[0].resolve(tarefa({ vezes_por_dia: 6, fim_de_semana: true, cobranca_tipo: 'plataforma' }))
    await settle()
    calls.length = 0
    const caixaCobranca = { checked: false }
    s.escolherCobranca(linha('t1'), 'plataforma', null, { target: caixaCobranca })
    await settle()
    assert.equal(calls.length, 0)
    assert.equal(caixaCobranca.checked, true, 'Cobrança: a marcada não desmarca sozinha')
    // O template passa o evento às duas.
    assert.match(descriptor.template.content, /@change="escolherVezes\(l, v, \$event\)"/)
    for (const chamada of ["escolherCobranca(l, 'plataforma', null, $event)", "escolherCobranca(l, 'equipe', null, $event)", "escolherCobranca(l, 'usuario', u, $event)"]) {
      assert.ok(descriptor.template.content.includes(`@change="${chamada}"`), chamada)
    }
    // M-349: a semanal e os dias também (sem o evento, a já marcada desmarcaria no clique).
    for (const chamada of ['escolherSemanal(l, $event)', 'escolherDia(l, i, $event)']) {
      assert.ok(descriptor.template.content.includes(`@change="${chamada}"`), chamada)
    }

    // Tarefa: sair grava; Esc desiste; vazio ou igual não grava (M-347: o Enter e o
    // Ctrl/Cmd+Enter no bloco "a caixa de várias linhas da Tarefa").
    s.abrirTarefa(linha('t3'))
    assert.equal(s.editandoTarefa.value, 't3')
    assert.equal(s.valorTarefa.value, 'Ajustar estoque')
    s.valorTarefa.value = 'Outro texto'
    s.cancelarTarefa()
    s.gravarTarefa()
    await settle()
    assert.equal(calls.length, 0, 'Esc desiste')
    s.abrirTarefa(linha('t3'))
    s.valorTarefa.value = '   '
    s.gravarTarefa()
    s.abrirTarefa(linha('t3'))
    s.gravarTarefa()
    await settle()
    assert.equal(calls.length, 0, 'vazio ou sem mudança não grava')
    s.abrirTarefa(linha('t3'))
    s.valorTarefa.value = '  Ajustar estoque das contas  '
    s.gravarTarefa()
    assert.equal(s.editandoTarefa.value, null)
    await settle()
    assert.deepEqual(calls[0].opts.body, { tarefa: 'Ajustar estoque das contas' })
    calls[0].resolve(tarefa({ ...T3(), tarefa: 'Ajustar estoque das contas' }))
    await settle()
    assert.equal(s.estaVerde('t3', 'tarefa'), true)
    calls.length = 0

    // Um PATCH por vez em cada tarefa; só a resposta do último clique entra.
    s.alternarPlataforma(linha('t3'), 'shopee')
    s.alternarPlataforma(linha('t3'), 'amazon')
    await settle()
    assert.equal(calls.length, 1, 'o segundo espera o primeiro')
    assert.deepEqual(calls[0].opts.body, { plataformas: ['mercadolivre', 'shopee'] }, 'A–Z pelo rótulo: ML, Shopee')
    calls[0].resolve(tarefa({ ...T3(), plataformas: ['mercadolivre', 'shopee'] }))
    await settle()
    assert.deepEqual(s.tarefas.value.find((t) => t.id === 't3').plataformas, ['amazon', 'mercadolivre', 'shopee'],
      'a resposta velha não apaga o último clique')
    assert.equal(calls.length, 2)
    assert.deepEqual(calls[1].opts.body, { plataformas: ['amazon', 'mercadolivre', 'shopee'] })
    calls[1].resolve(tarefa({ ...T3(), plataformas: ['amazon', 'mercadolivre', 'shopee'] }))
    await settle()
    calls.length = 0

    // Recusa do servidor: relê a lista (o valor antigo volta) e mostra o detail.
    s.escolherVezes(linha('t3'), 8)
    await settle()
    assert.deepEqual(calls[0].opts.body, { vezes_por_dia: 8 }, 'sem a chave: só as vezes')
    calls[0].reject({ data: { detail: 'Vezes por dia inválida.' } })
    await settle()
    assert.equal(calls[1].url, '/api/pricing/tarefas?segment_id=seg-cel', 'relê')
    calls[1].resolve([T1(), T2(), T3()])
    calls[2].resolve(OPCOES)
    await settle()
    assert.equal(s.tarefas.value.find((t) => t.id === 't3').vezes_por_dia, 6, 'o valor antigo volta')
    assert.equal(s.erro.value, 'Vezes por dia inválida.')
    const html = await render(s)
    assert.match(html, /data-erro-tarefas[^>]*>[\s\S]*Vezes por dia inválida\./)
  }

  // ------------------------------------------------ Adicionar Tarefa
  {
    const { s, calls, emitidos } = await carregado()
    s.abrirNova()
    assert.equal(s.novaAberta.value, true)
    assert.equal(s.linhas.value[0].nova, true, 'linha nova no alto')
    let html = await render(s)
    const nova = linhaHtml(html, 'nova')
    assert.match(nova, /^<tr class="h-\[34px\] border-t align-middle bg-blue-50\/40 dark:bg-blue-900\/10"/, 'azul-claro')
    // M-347: a tarefa nova numa caixa de várias linhas que começa com uma linha.
    {
      const caixa = /<textarea [^>]*data-campo="nova-tarefa"[^>]*>/.exec(nova)?.[0]
      assert.ok(caixa, 'caixa de várias linhas')
      assert.match(caixa, / id="nova-tarefa"/)
      assert.match(caixa, / rows="1"/, 'começa com uma linha')
      assert.match(caixa, / class="block w-full min-w-0 flex-1 resize-none overflow-hidden rounded border bg-background px-1\.5 py-1 text-xs leading-\[18px\]"/,
        '12px, borda fina, raio 4px; cresce com o texto')
      assert.doesNotMatch(nova, /<input [^>]*data-campo="nova-tarefa"/)
    }
    assert.deepEqual(textosDasCelulas(html, 'nova').map(([c, t]) => [c, t]).filter(([c]) => c !== 'tarefa'), [
      ['plataforma', '— escolha —'], ['conta', '— escolha —'], ['frequencia', '— escolha —'],
      // M-505: a Cobrança sem escolha; o Informativo já nasce "Nenhum".
      ['cobranca', 'Cobrança: — escolha — Informativo: —'],
    ])
    assert.match(nova, /placeholder="Descreva a tarefa"/)
    assert.match(nova, /data-acao="salvar-tarefa"[^>]*>|disabled[^>]*data-acao="salvar-tarefa"/)
    assert.match(nova, /data-icone="Check"/)
    assert.match(nova, /data-icone="X"/)
    assert.doesNotMatch(nova, /data-acao="excluir-tarefa"/)
    // M-573: o ✓ e o ✕ na célula da Tarefa (a coluna da lixeira saiu); a nova sem caixinha.
    assert.match(celulaHtml(html, 'nova', 'tarefa'), /data-campo="nova-tarefa"[\s\S]*data-acao="salvar-tarefa"[\s\S]*data-icone="Check"[\s\S]*data-acao="desistir-tarefa"[\s\S]*data-icone="X"/)
    assert.match(celulaHtml(html, 'nova', 'selecao'), /^<td class="px-2 py-1 text-xs text-center w-8 min-w-\[32px\] max-w-\[32px\]" data-coluna="selecao"><\/td>$/)
    assert.match(html, /disabled[^>]*data-acao="incluir"|data-acao="incluir"[^>]*disabled/, 'um de cada vez')
    // Contas da nova: só as das plataformas escolhidas.
    const l = () => s.linhas.value[0]
    s.alternarPlataforma(l(), 'amazon')
    s.alternarPlataforma(l(), 'shopee')
    s.alternarConta(l(), 'a-kia')
    s.alternarConta(l(), 's-kia')
    s.alternarPlataforma(l(), 'shopee')
    assert.deepEqual(s.nova.plataformas, ['amazon'])
    assert.deepEqual(s.nova.conta_ids, ['a-kia'], 'tirar a Shopee tira a kia dela')
    s.nova.tarefa = '  Revisar fotos  '
    s.escolherVezes(l(), 2)
    // Incompleta (sem cobrança): não salva.
    await s.salvarNova()
    assert.equal(calls.length, 0, 'salva só com tudo preenchido')
    s.escolherCobranca(l(), 'usuario', null)
    assert.equal(s.novaCompleta.value, false, 'usuário sem escolher')
    s.escolherCobranca(l(), 'equipe')
    assert.equal(s.novaCompleta.value, true)
    // Na linha nova também: clicar de novo na marcada não a desmarca.
    const caixaNova = { checked: false }
    s.escolherVezes(l(), 2, { target: caixaNova })
    assert.equal(caixaNova.checked, true)
    assert.equal(s.nova.vezes_por_dia, 2)
    html = await render(s)
    assert.deepEqual(textosDasCelulas(html, 'nova').filter(([c]) => c !== 'tarefa'), [
      ['plataforma', 'Amazon'], ['conta', 'kia'], ['frequencia', '2x ao dia'], ['cobranca', 'Cobrança: Equipes Informativo: —'],
    ])
    // M-348: o mesmo menu da tarefa pronta, com os nomes curtos. M-505: o menu Observação.
    assert.match(desescapa(semTags(menuDaLinha(html, 'nova', 'cobranca'))),
      /^Cobrança: quem faz ou cobra a tarefa \(a plataforma faz sozinha; pelo Threema cobra o usuário\)\. Informativo: quem só recebe o aviso pelo Threema, sem cobrança\. Cobrança Nenhuma Plataforma Pelo Threema Equipes heisenberg israel londres marrocos Informativo Nenhum Pelo Threema Equipes heisenberg israel londres marrocos Pelo Threema vai uma cobrança dividida por equipe\. "Equipes": /)
    assert.equal(calls.length, 0, 'nada grava antes do ✓')
    const p = s.salvarNova()
    assert.equal(calls[0].url, '/api/pricing/tarefas')
    assert.deepEqual(calls[0].opts, {
      method: 'POST',
      body: {
        segment_ids: ['seg-cel'], plataformas: ['amazon'], conta_ids: ['a-kia'], tarefa: 'Revisar fotos',
        vezes_por_dia: 2, fim_de_semana: false, cobranca_tipo: 'equipe', informativo_tipo: 'nenhum',
      },
    })
    calls[0].resolve(tarefa({ id: 't9', contas: [conta('a-kia')], tarefa: 'Revisar fotos', vezes_por_dia: 2 }))
    await p
    assert.equal(s.novaAberta.value, false)
    assert.ok(s.tarefas.value.some((t) => t.id === 't9'))
    assert.deepEqual(emitidos, ['mudou'], 'o [tab].vue relê o contador')
    // Com um usuário: ele vai junto.
    s.abrirNova()
    s.alternarPlataforma(l(), 'mercadolivre')
    s.marcarContas(l(), true)
    s.nova.tarefa = 'X'
    s.escolherVezes(l(), 1)
    s.alternarFimDeSemana(l())
    s.escolherCobranca(l(), 'usuario', { id: 'u-mar', nome: 'marrocos' })
    calls.length = 0
    void s.salvarNova()
    assert.deepEqual(calls[0].opts.body, {
      segment_ids: ['seg-cel'], plataformas: ['mercadolivre'], conta_ids: ['m-forpaper'], tarefa: 'X',
      vezes_por_dia: 1, fim_de_semana: true, cobranca_tipo: 'usuario', informativo_tipo: 'nenhum', cobranca_usuario_id: 'u-mar',
    })
    calls[0].reject({ data: { detail: 'Usuário sem Threema.' } })
    await settle()
    assert.equal(s.erro.value, 'Usuário sem Threema.')
    assert.equal(s.novaAberta.value, true, 'recusada: a linha continua para corrigir')
    s.fecharNova()
    assert.equal(s.novaAberta.value, false)
    // Com Layout escondendo colunas, a linha nova mostra todas (salva só com tudo preenchido).
    s.marcarColunas(false)
    assert.equal(s.totalColunas.value, 1, 'M-721: a Plataforma também sai (fica só a caixinha de seleção)')
    s.abrirNova()
    assert.equal(s.totalColunas.value, 6)
    s.fecharNova()
  }

  // ------------------------------------------------ M-573: a lixeira da barra (a peça da M-550)
  {
    const { s, calls, emitidos, perguntas } = await carregado()
    // A pergunta da lixeira de hoje (o mesmo texto) com uma; com várias, a da peça.
    assert.equal(s.fraseExcluir([s.tarefas.value[2]]), 'Excluir tarefa "Ajustar estoque"?')
    assert.equal(s.fraseExcluir(s.tarefas.value.slice(0, 2)), 'Excluir as 2 tarefas marcadas?')
    // O nome na janela: nome · Centro de custo · Plataforma (a célula), o nome antes do "1.".
    assert.equal(s.nomeNaJanela(s.tarefas.value[2]), 'Ajustar estoque · Celular · ML')
    assert.equal(s.nomeNaJanela(s.tarefas.value[1]), 'Conferir preços · Celular · Amazon, Shopee')
    assert.equal(s.nomeCurtoDaTarefa('desconto 1.se o produto nao tiver oferta'), 'desconto')
    assert.equal(s.nomeCurtoDaTarefa('ads\n1. ativar\n2. excluir'), 'ads')
    assert.equal(s.nomeCurtoDaTarefa('x'.repeat(100)), `${'x'.repeat(79)}…`)
    assert.equal(s.AVISO_THREEMA, 'A cobrança e o informativo pelo Threema destas tarefas param de sair.')
    assert.equal(s.selecao.contador, '3 tarefas · 0 selecionadas')
    s.selecao.alternar(s.tarefas.value[2])
    assert.equal(s.selecao.contador, '3 tarefas · 1 selecionada')
    await s.selecao.abrir(s.selecao.excluir)
    assert.equal(s.selecao.frase, 'Excluir tarefa "Ajustar estoque"?')
    assert.equal(s.selecao.podeConfirmar, true, 'sem detalhe do servidor: o Excluir liga logo')
    assert.equal(calls.length, 0, 'abrir a janela não chama ninguém')
    const p = s.selecao.confirmar()
    assert.deepEqual([calls[0].url, calls[0].opts], ['/api/pricing/tarefas/excluir-varios',
      { method: 'POST', body: { ids: ['t3'], confirmados: [], vistos: {} } }])
    calls[0].resolve({ excluidos: ['t3'], recusados: [], notas: [] })
    await settle()
    // A releitura (a lista e as opções do departamento).
    assert.deepEqual(calls.slice(1).map((c) => c.url), ['/api/pricing/tarefas?segment_id=seg-cel', '/api/pricing/tarefas/opcoes?segment_id=seg-cel'])
    calls[1].resolve([T1(), T2()])
    calls[2].resolve(OPCOES)
    await p
    assert.deepEqual(s.tarefas.value.map((t) => t.id), ['t1', 't2'])
    assert.equal(s.selecao.textoResultado, '1 excluída.')
    assert.equal(s.selecao.contador, '2 tarefas · 0 selecionadas')
    assert.deepEqual(emitidos, ['mudou'])
    assert.deepEqual(perguntas, [], 'sem o confirm() do navegador')
  }

  // ------------------------------------------------ filtros e busca
  {
    const { s } = await carregado()
    s.plataformasDesmarcadas.value = ['amazon']
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t2', 't3'], 'sai só quem tem todas desmarcadas')
    s.plataformasDesmarcadas.value = ['amazon', 'shopee']
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t3'])
    s.plataformasDesmarcadas.value = []
    s.nomesDesmarcados.value = ['atlas', 'nexus', 'vr', 'kia']
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t1', 't2', 't3'], 'vortan e forpaper continuam')
    assert.equal(s.rotuloFiltroContas.value, 'Contas (2)')
    s.nomesDesmarcados.value = ['atlas', 'nexus', 'vr', 'kia', 'vortan']
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t3'])
    s.nomesDesmarcados.value = []
    assert.equal(s.rotuloFiltroContas.value, 'Contas')
    s.busca.value = 'PREÇOS'
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t2'])
    s.busca.value = 'forpaper'
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t3'], 'busca também a conta')
    s.busca.value = 'shopee'
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t2'], 'e a plataforma')
    s.busca.value = ''
  }

  // ------------------------------------------------ Layout e Excel
  {
    const ls = armazenamento({ 'precos.tarefas.colunasOcultas': 'frequencia,coisa' })
    const { s, planilhas, baixados } = await carregado({ ls })
    // 04/12/2026: "Cobrança" virou "Informativo" (só o título; a chave guardada segue `cobranca`).
    // M-505: e agora "Observação" (a chave continua `cobranca`).
    assert.deepEqual(s.COLUNAS_LAYOUT.value.map((c) => [c.chave, c.rotulo]),
      [['plataforma', 'Plataforma'], ['conta', 'Conta'], ['tarefa', 'Tarefa'], ['frequencia', 'Frequência'], ['cobranca', 'Observação']],
      'na ordem da tabela (M-478); M-721: com a Plataforma')
    assert.equal(s.CHAVE_COLUNAS_OCULTAS, 'precos.tarefas.colunasOcultas')
    assert.deepEqual(s.colunasOcultas.value, ['frequencia'], 'lembrado neste navegador (só chaves válidas)')
    let html = await render(s)
    assert.doesNotMatch(html.slice(html.indexOf('<thead'), html.indexOf('</thead>')), /Frequência/)
    const menu = html.slice(html.indexOf('data-menu-layout-tarefas'), html.lastIndexOf('<button', html.indexOf('data-acao="excel-tarefas"')))
    // M-721: cada coluna com a caixinha e o "Filtrar".
    assert.equal(semTags(menu).replace(/^[^>]*> ?/, ''),
      'Marcar todas · Limpar · Ordem original Plataforma Filtrar Conta Filtrar Tarefa Filtrar Frequência Filtrar Observação Filtrar')
    assert.deepEqual(caixasDe(menu, 'data-campo'),
      [['layout-tarefas-plataforma', true], ['layout-tarefas-conta', true], ['layout-tarefas-tarefa', true], ['layout-tarefas-frequencia', false], ['layout-tarefas-cobranca', true]])
    s.marcarColunas(true)
    await settle()
    assert.equal(ls.store['precos.tarefas.colunasOcultas'], '')
    s.colunasOcultas.value = s.alternarNaLista(s.colunasOcultas.value, 'cobranca')
    await settle()
    assert.equal(ls.store['precos.tarefas.colunasOcultas'], 'cobranca')
    html = await render(s)
    assert.doesNotMatch(html.slice(html.indexOf('<thead'), html.indexOf('</thead>')), /Observação|Informativo|Cobrança/)
    assert.equal(s.totalColunas.value, 5)

    // Excel: linhas da tela (com filtros) e colunas à vista, texto da célula.
    s.plataformasDesmarcadas.value = ['mercadolivre']
    s.exportarExcel()
    assert.deepEqual(baixados, ['tarefas-celular-2026-12-01.xlsx'])
    assert.equal(planilhas[0].aba, 'Tarefas')
    assert.deepEqual(planilhas[0].linhas, [
      ['Plataforma', 'Conta', 'Tarefa', 'Frequência'],
      ['Amazon', 'Todas (5)', 'Corrigir os anúncios com pendência no DaVinci', '1x ao dia'],
      ['Amazon, Shopee', 'kia, kia, vortan', 'Conferir preços', '2x ao dia'],
    ])
    s.marcarColunas(true)
    s.plataformasDesmarcadas.value = []
    // M-505: no lugar da coluna Informativo, "Cobrança" e "Informativo", com "—" quando vazio.
    assert.deepEqual(s.linhasExcel()[3], ['ML', 'forpaper', 'Ajustar estoque', '6x ao dia', 'Plataforma', '—'])
    // M-348: Cobrança no Excel com os nomes curtos da célula.
    assert.deepEqual(s.linhasExcel().map((r) => r[4]), ['Cobrança', 'Equipes', 'heisenberg', 'Plataforma'])
    assert.deepEqual(s.linhasExcel().map((r) => r[5]), ['Informativo', '—', '—', '—'])
    {
      // Usuário que não está mais na lista: só o nome gravado na tarefa.
      const t2 = s.tarefas.value.find((t) => t.id === 't2')
      const antes = t2.cobranca_usuario
      t2.cobranca_usuario = { id: 'u-fora', nome: 'harry potter' }
      assert.equal(s.linhasExcel()[2][4], 'harry potter')
      t2.cobranca_usuario = antes
    }
    // Sem linhas na tela, o Excel não baixa.
    s.busca.value = 'nada disso'
    s.exportarExcel()
    assert.equal(baixados.length, 1)
  }

  // ------------------------------------------------ trocar de departamento
  {
    const { s, calls, props } = await carregado()
    s.plataformasDesmarcadas.value = ['amazon']
    s.busca.value = 'x'
    s.abrirNova()
    props.segmentId = 'seg-ele'
    await settle()
    assert.deepEqual(s.plataformasDesmarcadas.value, [])
    assert.equal(s.busca.value, '')
    assert.equal(s.novaAberta.value, false)
    assert.deepEqual(s.tarefas.value, [])
    assert.equal(calls[0].url, '/api/pricing/tarefas?segment_id=seg-ele')
    assert.equal(calls[1].url, '/api/pricing/tarefas/opcoes?segment_id=seg-ele')
  }

  // ------------------------------------------------ pelo slug do ?dept=
  // Quem vê a Tabela sem a permissão segmentos não tem o id da raiz: lê pelo slug. O id
  // que chega depois (/api/segments) não relê; trocar de departamento relê.
  {
    const m = montar({ segmentId: '', departamento: 'celular' })
    m.mounted[0]()
    assert.equal(m.calls[0].url, '/api/pricing/tarefas?dept=celular')
    assert.equal(m.calls[1].url, '/api/pricing/tarefas/opcoes?dept=celular')
    m.calls[0].resolve([T1()])
    m.calls[1].resolve(OPCOES)
    await settle()
    m.calls.length = 0
    m.props.segmentId = 'seg-cel'
    await settle()
    assert.equal(m.calls.length, 0, 'o id chegando não relê')
    m.props.departamento = 'eletro'
    m.props.segmentId = 'seg-ele'
    await settle()
    assert.deepEqual(m.calls.map((c) => c.url), ['/api/pricing/tarefas?dept=eletro', '/api/pricing/tarefas/opcoes?dept=eletro'])
  }

  // ------------------------------------------------ quem não é administrador só lê
  {
    const { s, calls } = await carregado({ admin: false })
    assert.equal(s.podeEditar.value, false)
    const html = (await render(s)).replace(/<!--[\s\S]*?-->/g, '')
    assert.doesNotMatch(html, /data-acao="adicionar-tarefa"|Adicionar Tarefa/)
    assert.doesNotMatch(html, /data-acao="excluir-tarefa"/)
    // M-573: "+ Incluir" e as caixinhas desligados, com "Só administrador" (a lixeira da peça
    // também: s.selecao.podeUsar).
    assert.match(html, /<button type="button" class="btn btn-sm h-7 py-0" disabled title="Só administrador" data-acao="incluir">/)
    assert.equal((html.match(/<input[^>]*data-selecionar="\w+"[^>]*disabled/g) || []).length, 3)
    assert.equal(s.selecao.podeMarcar, false)
    assert.equal(s.selecao.podeUsar(s.selecao.excluir), false)
    assert.equal(s.selecao.dicaMarcar, 'Só administrador')
    assert.doesNotMatch(html, /data-menu-celula/, 'sem menus de edição')
    assert.doesNotMatch(html, /cursor-pointer[^"]*"[^>]*data-coluna=/, 'célula sem cara de clicável')
    // Com /tarefas/opcoes (plataformas e contas), o mesmo "Todas (N)" do administrador.
    assert.deepEqual(textosDasCelulas(html, 't1'), [
      ['plataforma', 'Amazon'], ['conta', 'Todas (5)'], ['tarefa', 'Corrigir os anúncios com pendência no DaVinci'],
      ['frequencia', '1x ao dia'], ['cobranca', 'Cobrança: Equipes Informativo: —'],
    ])
    assert.equal(textosDasCelulas(html, 't2').find(([c]) => c === 'cobranca')[1], 'Cobrança: heisenberg Informativo: —')
    assert.equal(textosDasCelulas(html, 't3').find(([c]) => c === 'cobranca')[1], 'Cobrança: Plataforma Informativo: —')
    // M-347: a mesma leitura do administrador (Plataforma inteira, Conta em até 3 linhas). M-828: os símbolos.
    {
      const div = /<div title="Amazon, Shopee" data-leitura="plataformas">([\s\S]*?)<\/div>/.exec(linhaHtml(html, 't2'))
      assert.ok(div, 'a leitura da Plataforma')
      assert.equal(div[1].trim().replace(/>\s+</g, '><'), '<span class="sr-only">Amazon, Shopee</span><span class="inline-flex flex-wrap items-center gap-1 align-middle" aria-hidden="true" data-simbolos-plataforma><span class="inline-flex" title="Amazon" data-simbolo-plataforma="amazon"><i data-simbolo="amazon"></i></span><span class="inline-flex" title="Shopee" data-simbolo-plataforma="shopee"><i data-simbolo="shopee"></i></span></span>')
    }
    assert.match(linhaHtml(html, 't1'), /<div class="line-clamp-3 \[overflow-wrap:anywhere\]" title="atlas, kia, nexus, vortan, VR" data-leitura="contas">Todas \(5\)<\/div>/)
    assert.doesNotMatch(html, /<textarea/, 'sem caixa de editar')
    s.alternarMenu('t1', 'plataformas', true)
    assert.equal(s.menu.value, null)
    s.abrirTarefa(s.linhas.value[0])
    assert.equal(s.editandoTarefa.value, null)
    s.abrirNova()
    assert.equal(s.novaAberta.value, false)
    s.selecao.alternar(s.tarefas.value[0])
    await s.selecao.abrir(s.selecao.excluir)
    assert.equal(s.selecao.selecionados.length, 0)
    assert.equal(s.selecao.janelaAcao, null)
    assert.equal(calls.length, 0)
    // O Excel e os filtros são de todos.
    assert.match(html, /data-acao="excel-tarefas"/)
    assert.match(html, /data-filtro-plataforma/)
  }

  // ------------------------------------------------ carregando, vazio, departamento sem id
  {
    const m = montar()
    let html = await render(m.s)
    assert.match(semTags(html), /carregando…/, 'antes de ler')
    m.mounted[0]()
    m.calls[0].resolve([])
    m.calls[1].resolve(OPCOES)
    await settle()
    html = await render(m.s)
    assert.equal((html.match(/<tr[ >]/g) || []).length, 1, 'nasce vazia: só o cabeçalho')
    assert.match(semTags(html), /\b0 tarefas · 0 selecionadas\b/)
    assert.match(html, /disabled[^>]*data-acao="excel-tarefas"|data-acao="excel-tarefas"[^>]*disabled/)
    const sem = montar({ segmentId: '' })
    sem.mounted[0]()
    await settle()
    assert.equal(sem.calls.length, 0, 'sem o id do departamento, não pede nada')
    assert.equal(sem.s.carregando.value, false)
  }

  // ------------------------------------------------ M-347: separar o texto da tarefa (só para mostrar)
  const ADS = 'ads 1.ativar de acordo com % estipulado para todos os produtos estipulados 2.excluir de produtos que nao existem 3.verificar…'
  {
    const { s } = montar()
    const P = (texto) => s.partesDaTarefa(texto).map((p) => [p.tipo, p.numero, p.texto])
    // O exemplo do pedido (03/12, Celular; gravado numa linha só): ads em negrito e 3 itens.
    assert.deepEqual(P(ADS), [
      ['nome', '', 'ads'],
      ['item', '1', 'ativar de acordo com % estipulado para todos os produtos estipulados'],
      ['item', '2', 'excluir de produtos que nao existem'],
      ['item', '3', 'verificar…'],
    ])
    assert.deepEqual(s.itensDaTarefa(ADS), [
      'ads', '1. ativar de acordo com % estipulado para todos os produtos estipulados',
      '2. excluir de produtos que nao existem', '3. verificar…',
    ], 'um espaço depois do ponto')
    // Nome e 1 item; o R$3,00 fica.
    assert.deepEqual(P('cupom 1.fazer cupom de 10%, limitado a R$3,00'),
      [['nome', '', 'cupom'], ['item', '1', 'fazer cupom de 10%, limitado a R$3,00']])
    // 2.5% e datas (03.12) ficam no texto: dígito depois do ponto.
    assert.deepEqual(P('subir o ads em 2.5% nas contas'), [['texto', '', 'subir o ads em 2.5% nas contas']])
    assert.deepEqual(P('lance 1.subir 2.5% 2.baixar'), [['nome', '', 'lance'], ['item', '1', 'subir 2.5%'], ['item', '2', 'baixar']])
    assert.deepEqual(P('conferir dia 03.12 1.preço 2.estoque'),
      [['nome', '', 'conferir dia 03.12'], ['item', '1', 'preço'], ['item', '2', 'estoque']])
    assert.deepEqual(P('03.12 revisar 1.fotos'), [['nome', '', '03.12 revisar'], ['item', '1', 'fotos']])
    // Fora de ordem ou repetido fica no texto: "1. 3. 2." → 2 itens.
    assert.deepEqual(s.itensDaTarefa('1. 3. 2.'), ['1. 3.', '2.'])
    assert.deepEqual(P('1. 3. 2.'), [['item', '1', '3.'], ['item', '2', '']])
    assert.deepEqual(P('fazer 1.a 1.b 2.c'), [['nome', '', 'fazer'], ['item', '1', 'a 1.b'], ['item', '2', 'c']])
    assert.deepEqual(s.itensDaTarefa('x 2.a 1.b 3.c'), ['x 2.a', '1. b 3.c'])
    assert.deepEqual(P('x 2.a 1.b 3.c'), [['nome', '', 'x 2.a'], ['item', '1', 'b 3.c']])
    // "2." sem "1.": não separa.
    assert.deepEqual(P('verificar 2.estoque 3.preço'), [['texto', '', 'verificar 2.estoque 3.preço']])
    // Número colado em letra não é item ("x1." fica).
    assert.deepEqual(P('item x1.a 1.b'), [['nome', '', 'item x1.a'], ['item', '1', 'b']])
    // 10 itens.
    const DEZ = 'rotina ' + Array.from({ length: 10 }, (_, i) => `${i + 1}.item ${i + 1}`).join(' ')
    assert.deepEqual(P(DEZ), [['nome', '', 'rotina'], ...Array.from({ length: 10 }, (_, i) => ['item', String(i + 1), `item ${i + 1}`])])
    // Começa em "1.": sem nome.
    assert.deepEqual(P('1.a 2.b'), [['item', '1', 'a'], ['item', '2', 'b']])
    assert.deepEqual(s.itensDaTarefa('1.   ativar'), ['1. ativar'])
    // Linha sem número no meio: texto normal (sem negrito); só a 1ª é o nome.
    assert.deepEqual(P('ads\n1. a\nobs geral\n2. b'), [['nome', '', 'ads'], ['item', '1', 'a'], ['texto', '', 'obs geral'], ['item', '2', 'b']])
    assert.deepEqual(P('1. a\nobs\n2. b'), [['item', '1', 'a'], ['texto', '', 'obs'], ['item', '2', 'b']])
    // Sem número: texto normal, com as quebras dele, sem negrito.
    assert.deepEqual(P('a\nb'), [['texto', '', 'a'], ['texto', '', 'b']])
    assert.deepEqual(P('só texto'), [['texto', '', 'só texto']])
    // Com quebras (\r\n, \r, \n): sem os espaços das pontas e as linhas vazias; nada se
    // quebra por dentro.
    assert.deepEqual(s.itensDaTarefa('  ads  \r\n\r\n1.ativar 2.excluir\r3. ver \n'), ['ads', '1. ativar 2.excluir', '3. ver'])
    assert.deepEqual(P('  ads  \r\n\r\n1.ativar 2.excluir\r3. ver \n'), [['nome', '', 'ads'], ['item', '1', 'ativar 2.excluir'], ['item', '3', 'ver']])
    // Vazia: nada (a célula mostra "—").
    assert.deepEqual(P(''), [])
    assert.deepEqual(P(' \n \r\n '), [])
    // O que a caixa abre: numa linha só, já separada; com quebras, como gravado.
    assert.equal(s.textoParaEditar(ADS), 'ads\n1. ativar de acordo com % estipulado para todos os produtos estipulados\n'
      + '2. excluir de produtos que nao existem\n3. verificar…')
    assert.equal(s.textoParaEditar('ads\r\n1.ativar'), 'ads\r\n1.ativar')
    assert.equal(s.textoParaEditar('Ajustar estoque'), 'Ajustar estoque')
    // M-828 (13/12/2026): no lugar dos pedaços de nome (pedacosPlataformas), um símbolo por plataforma, A–Z
    // pelo nome; vazio = nenhum (a célula mostra o texto de vazio).
    assert.deepEqual(s.plataformasDaCelula(['tiktok', 'shopee', 'mercadolivre', 'amazon']).map((p) => p.rotulo), ['Amazon', 'ML', 'Shopee', 'TikTok'])
    assert.deepEqual(s.plataformasDaCelula([]), [])
    // A caixa cresce com o texto: altura do conteúdo + a borda.
    const caixa = { style: {}, scrollHeight: 54, offsetHeight: 28, clientHeight: 26 }
    s.crescer({ target: caixa })
    assert.equal(caixa.style.height, '56px')
  }

  // ------------------------------------------------ M-347: a Tarefa inteira na tela
  {
    const lista = [
      T1(), T2(), T3(),
      tarefa({ id: 't4', tarefa: ADS }),
      tarefa({ id: 't6', tarefa: 'a <b>negrito</b>\n1. <i>item</i>' }),
      tarefa({ id: 't7', tarefa: '' }),
      tarefa({ id: 't8', tarefa: 'a\nb' }),
    ]
    const { s } = await carregado({}, lista)
    // M-828: "Todas (3)" = os 3 símbolos (todas as plataformas do centro).
    assert.equal(s.textoPlataformas(['shopee', 'mercadolivre', 'amazon']), 'Todas (3)')
    assert.deepEqual(s.plataformasDaCelula(['shopee', 'mercadolivre', 'amazon']).map((p) => p.valor), ['amazon', 'mercadolivre', 'shopee'])
    const html = await render(s)
    assert.deepEqual(partesNaTela(html, 't4'), [
      ['nome', 'font-bold', 'ads'],
      ['item', 'flex', '1. ativar de acordo com % estipulado para todos os produtos estipulados'],
      ['item', 'flex', '2. excluir de produtos que nao existem'],
      ['item', 'flex', '3. verificar…'],
    ])
    // O número e o texto do item lado a lado: a continuação fica recuada no texto do item.
    assert.match(celulaHtml(html, 't4', 'tarefa'),
      /<div class="flex" data-parte-tarefa="item"><span class="shrink-0 whitespace-pre">1\. <\/span><span class="min-w-0">ativar de acordo/)
    // Sempre como texto, nunca como HTML.
    const t6 = celulaHtml(html, 't6', 'tarefa')
    assert.doesNotMatch(t6, /<b>|<i>/)
    assert.ok(t6.includes('a &lt;b&gt;negrito&lt;/b&gt;'))
    assert.deepEqual(partesNaTela(html, 't6'), [['nome', 'font-bold', 'a <b>negrito</b>'], ['item', 'flex', '1. <i>item</i>']])
    // Vazia: "—".
    assert.equal(textosDasCelulas(html, 't7').find(([c]) => c === 'tarefa')[1], '—')
    assert.deepEqual(partesNaTela(html, 't7'), [])
    // Sem número: as quebras dele, sem negrito.
    assert.deepEqual(partesNaTela(html, 't8'), [['texto', '', 'a'], ['texto', '', 'b']])
    // Excel e busca: o texto como gravado.
    assert.ok(s.linhasExcel().some((l) => l[2] === ADS), 'Excel: o texto como gravado')
    s.busca.value = 'estipulados 2.excluir'
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['t4'], 'busca no texto como gravado')
    s.busca.value = ''
  }

  // ------------------------------------------------ M-347: a caixa de várias linhas da Tarefa
  {
    const { s, calls } = await carregado({}, [T1(), T2(), tarefa({ id: 't4', tarefa: ADS }), tarefa({ id: 't5', tarefa: 'ads\r\n1.ativar\r\n' })])
    const linha = (id) => s.linhas.value.find((l) => l.id === id)
    const tecla = (v = {}) => {
      const ev = { ctrlKey: false, metaKey: false, isComposing: false, impedido: false, ...v }
      ev.preventDefault = () => { ev.impedido = true }
      return ev
    }
    const separado = s.textoParaEditar(ADS)
    // Uma linha só: abre já separada. Abrir e sair sem mudar: nenhum PATCH.
    s.abrirTarefa(linha('t4'))
    assert.equal(s.valorTarefa.value, separado)
    s.gravarTarefa()
    await settle()
    assert.equal(calls.length, 0, 'abrir e sair: sem PATCH')
    assert.equal(s.editandoTarefa.value, null)
    assert.equal(s.tarefas.value.find((t) => t.id === 't4').tarefa, ADS, 'o texto gravado não muda')
    // Com quebras: abre como gravado; os espaços das pontas não contam como mudança.
    s.abrirTarefa(linha('t5'))
    assert.equal(s.valorTarefa.value, 'ads\r\n1.ativar\r\n')
    s.valorTarefa.value = '  ads\r\n1.ativar  '
    s.gravarTarefa()
    await settle()
    assert.equal(calls.length, 0, 'sem mudança da pessoa (sem os espaços das pontas)')
    // Enter sozinho não grava (quebra a linha); Ctrl+Enter grava: um PATCH só, mesmo com o sair em seguida.
    s.abrirTarefa(linha('t4'))
    s.valorTarefa.value += '\n4. conferir'
    const enter = tecla()
    s.enterNaTarefa(enter)
    assert.equal(enter.impedido, false, 'o Enter quebra a linha')
    s.enterNaTarefa(tecla({ ctrlKey: true, isComposing: true }))
    assert.equal(s.editandoTarefa.value, 't4', 'continua editando')
    await settle()
    assert.equal(calls.length, 0, 'Enter não grava')
    const ctrl = tecla({ ctrlKey: true })
    s.enterNaTarefa(ctrl)
    assert.equal(ctrl.impedido, true)
    assert.equal(s.editandoTarefa.value, null, 'fecha a caixa')
    s.gravarTarefa() // o sair que vem em seguida
    await settle()
    assert.equal(calls.length, 1, 'um PATCH só')
    assert.deepEqual(calls[0].opts, { method: 'PATCH', body: { tarefa: `${separado}\n4. conferir` } })
    calls[0].resolve(tarefa({ id: 't4', tarefa: `${separado}\n4. conferir` }))
    await settle()
    assert.equal(s.estaVerde('t4', 'tarefa'), true)
    calls.length = 0
    // Cmd+Enter também.
    s.abrirTarefa(linha('t2'))
    s.valorTarefa.value = 'Conferir preços\n1. Amazon'
    s.enterNaTarefa(tecla({ metaKey: true }))
    s.gravarTarefa()
    await settle()
    assert.equal(calls.length, 1)
    assert.deepEqual(calls[0].opts.body, { tarefa: 'Conferir preços\n1. Amazon' })
    calls[0].resolve(tarefa({ ...T2(), tarefa: 'Conferir preços\n1. Amazon' }))
    await settle()
    calls.length = 0
    // Esc: nenhum (o sair depois não grava).
    s.abrirTarefa(linha('t1'))
    s.valorTarefa.value = 'Outro texto'
    s.cancelarTarefa()
    s.gravarTarefa()
    await settle()
    assert.equal(calls.length, 0, 'Esc desiste')

    // Tarefa nova: Enter quebra a linha; Ctrl/Cmd+Enter é o ✓ (só com tudo preenchido); Esc desiste.
    s.abrirNova()
    const l0 = () => s.linhas.value[0]
    s.alternarPlataforma(l0(), 'amazon')
    s.alternarConta(l0(), 'a-kia')
    s.nova.tarefa = 'revisar\n1. fotos'
    s.escolherVezes(l0(), 1)
    s.enterNaNova(tecla({ ctrlKey: true }))
    assert.equal(calls.length, 0, 'incompleta: não salva')
    s.escolherCobranca(l0(), 'equipe')
    const enterNova = tecla()
    s.enterNaNova(enterNova)
    assert.equal(enterNova.impedido, false)
    assert.equal(calls.length, 0, 'Enter quebra a linha na nova também')
    assert.equal(s.novaAberta.value, true)
    s.enterNaNova(tecla({ metaKey: true }))
    assert.equal(calls.length, 1)
    assert.equal(calls[0].opts.method, 'POST')
    assert.equal(calls[0].opts.body.tarefa, 'revisar\n1. fotos')
    calls[0].resolve(tarefa({ id: 't9', contas: [conta('a-kia')], tarefa: 'revisar\n1. fotos' }))
    await settle()
    assert.equal(s.novaAberta.value, false)
    calls.length = 0

    // O template: caixas de várias linhas; Enter sozinho não é impedido; nunca v-html.
    const tplT = descriptor.template.content
    assert.match(tplT, /<textarea\s+v-else-if="editandoTarefa === l\.id"\s+:ref="guardarCampoTarefa"\s+v-model="valorTarefa"\s+rows="1"\s+class="block w-full resize-none overflow-hidden rounded border bg-background px-1\.5 py-1 text-xs leading-\[18px\] outline-none"\s+data-campo="tarefa"\s+@input="crescer"\s+@blur="gravarTarefa"\s+@keydown\.enter="enterNaTarefa"\s+@keydown\.escape\.prevent="cancelarTarefa"\s*\/>/)
    // M-573: a caixa da nova dentro do <div v-if="l.nova"> (com o ✓ e o ✕ ao lado).
    assert.match(tplT, /<div v-if="l\.nova" class="flex items-start gap-0\.5">\s*<textarea\s+id="nova-tarefa"\s+v-model="nova\.tarefa"\s+rows="1"[\s\S]*?data-campo="nova-tarefa"\s+@input="crescer"\s+@keydown\.enter="enterNaNova"\s+@keydown\.escape\.prevent="fecharNova"\s*\/>/)
    assert.doesNotMatch(tplT, /@keydown\.enter\.prevent/, 'o Enter sozinho quebra a linha')
    assert.doesNotMatch(tplT, /v-html/, 'sempre como texto')
  }

  // ------------------------------------------------ M-349: sem a chave dia_da_semana, ou sem tarefa
  {
    const vazio = await carregado({}, [])
    assert.equal(vazio.s.temDiaDaSemana.value, false, 'sem tarefa: sem a semanal')
    vazio.s.abrirNova()
    const html = await render(vazio.s)
    const m = menuDaLinha(html, 'nova', 'frequencia')
    assert.match(desescapa(semTags(m)), /^Sempre diária: escolha quantas vezes por dia\./, 'a nota de antes')
    assert.doesNotMatch(m, /data-frequencia=|1x por semana/)
    assert.deepEqual(caixasDe(m, 'data-vezes'), [['1', false], ['2', false], ['3', false], ['4', false], ['6', false], ['8', false]],
      'nova: sem 12 e 24, nada marcado')
    // Sem a chave, o POST não leva dia_da_semana.
    const { s, calls } = vazio
    const l0 = () => s.linhas.value[0]
    s.alternarPlataforma(l0(), 'amazon')
    s.alternarConta(l0(), 'a-kia')
    s.nova.tarefa = 'fotos'
    s.escolherVezes(l0(), 8)
    s.escolherSemanal(l0())
    assert.equal(s.nova.dia_da_semana, null, 'sem a chave, a semanal não existe')
    s.escolherCobranca(l0(), 'equipe')
    void s.salvarNova()
    assert.deepEqual(calls[0].opts.body, {
      segment_ids: ['seg-cel'], plataformas: ['amazon'], conta_ids: ['a-kia'], tarefa: 'fotos',
      vezes_por_dia: 8, fim_de_semana: false, cobranca_tipo: 'equipe', informativo_tipo: 'nenhum',
    })
    calls[0].resolve(tarefa({ id: 't9', contas: [conta('a-kia')], tarefa: 'fotos', vezes_por_dia: 8 }))
    await settle()
  }

  // ------------------------------------------------ M-349: 12x e 24x gravadas (saíram do menu)
  {
    const LISTA = () => [
      T1(), T3(),
      tarefa({ id: 't12', tarefa: 'Doze', vezes_por_dia: 12 }),
      tarefa({ id: 't24', tarefa: 'Vinte e quatro', vezes_por_dia: 24, fim_de_semana: true }),
    ]
    const { s, calls } = await carregado({}, LISTA())
    const linha = (id) => s.linhas.value.find((l) => l.id === id)
    let html = await render(s)
    const freq = (id) => textosDasCelulas(html, id).find(([c]) => c === 'frequencia')[1]
    assert.equal(freq('t12'), '12x ao dia')
    assert.equal(freq('t24'), '24x ao dia')
    // Só no menu dela, marcada, depois de "8x ao dia".
    const m12 = menuDaLinha(html, 't12', 'frequencia')
    assert.deepEqual(caixasDe(m12, 'data-vezes'),
      [['1', false], ['2', false], ['3', false], ['4', false], ['6', false], ['8', false], ['12', true]])
    assert.match(desescapa(semTags(m12)), / 8x ao dia a cada 3 h 12x ao dia a cada 2 h Fazer aos finais de semana Horários: 09:00, 11:00, /)
    const m24 = menuDaLinha(html, 't24', 'frequencia')
    assert.deepEqual(caixasDe(m24, 'data-vezes'),
      [['1', false], ['2', false], ['3', false], ['4', false], ['6', false], ['8', false], ['24', true]])
    assert.match(desescapa(semTags(m24)), / 24x ao dia a cada 1 h /)
    for (const id of ['t1', 't3']) {
      assert.deepEqual(caixasDe(menuDaLinha(html, id, 'frequencia'), 'data-vezes').map(([v]) => v), ['1', '2', '3', '4', '6', '8'],
        `${id}: sem 12 e 24`)
    }
    // Trocada por outra, some.
    s.escolherVezes(linha('t12'), 2)
    assert.deepEqual(s.vezesDoMenu(linha('t12')), [1, 2, 3, 4, 6, 8])
    await settle()
    assert.deepEqual(calls[0].opts.body, { vezes_por_dia: 2 })
    // Recusa: volta o gravado (a célula e a linha marcada).
    calls[0].reject({ data: { detail: 'Falhou.' } })
    await settle()
    calls[1].resolve(LISTA())
    calls[2].resolve(OPCOES)
    await settle()
    html = await render(s)
    assert.equal(freq('t12'), '12x ao dia')
    assert.deepEqual(caixasDe(menuDaLinha(html, 't12', 'frequencia'), 'data-vezes').filter(([, c]) => c).map(([v]) => v), ['12'])
    // Excel (A–Z: Corrigir, Doze, Vinte e quatro, Ajustar estoque): o mesmo texto da célula.
    assert.deepEqual(s.linhasExcel().slice(1).map((l) => l[3]), ['1x ao dia', '12x ao dia', '24x ao dia', '6x ao dia'])
  }

  // ------------------------------------------------ M-349: com a chave dia_da_semana (tarefa semanal)
  {
    // O exemplo de 03/12: ads semanal (segunda). A T3 sem a chave: basta uma tarefa trazer.
    const LISTA = () => [
      tarefa({ dia_da_semana: null }),
      tarefa({ ...T2(), vezes_por_dia: 1, dia_da_semana: 0 }),
      T3(),
    ]
    const { s, calls } = await carregado({}, LISTA())
    const linha = (id) => s.linhas.value.find((l) => l.id === id)
    assert.equal(s.temDiaDaSemana.value, true)
    const NOTA = 'Escolha 1x por semana ou quantas vezes por dia. Os horários do dia se dividem por igual nas 24 horas, a partir das 09:00.'
    const DIARIAS = '1x ao dia às 09:00 2x ao dia a cada 12 h 3x ao dia a cada 8 h 4x ao dia a cada 6 h 6x ao dia a cada 4 h 8x ao dia a cada 3 h'
    let html = await render(s)
    const freq = (id) => textosDasCelulas(html, id).find(([c]) => c === 'frequencia')[1]
    assert.equal(freq('t1'), '1x ao dia')
    assert.equal(freq('t2'), '1x por semana · segunda')
    assert.equal(freq('t3'), '6x ao dia')
    assert.equal(s.linhasExcel()[2][3], '1x por semana · segunda', 'Excel: o mesmo texto')
    // Diária: "1x por semana" no alto, sem os dias; o fim de semana e os horários como antes.
    {
      const m = menuDaLinha(html, 't1', 'frequencia')
      assert.equal(desescapa(semTags(m)), `${NOTA} 1x por semana às 09:00 ${DIARIAS} Fazer aos finais de semana Horários: 09:00.`)
      assert.deepEqual(caixasDe(m, 'data-frequencia'), [['semanal', false]])
      assert.deepEqual(caixasDe(m, 'data-vezes').filter(([, c]) => c).map(([v]) => v), ['1'])
      assert.doesNotMatch(m, /data-dias-semana/)
      assert.match(m, /<div class="my-1 border-t">/)
    }
    // Semanal: os dias abaixo dela, recuados, em duas colunas; um só; sem o fim de semana.
    {
      const m = menuDaLinha(html, 't2', 'frequencia')
      assert.equal(desescapa(semTags(m)), `${NOTA} 1x por semana às 09:00 Segunda-feira Terça-feira Quarta-feira Quinta-feira `
        + `Sexta-feira Sábado Domingo ${DIARIAS} Horário: segunda-feira, 09:00.`)
      assert.deepEqual(caixasDe(m, 'data-frequencia'), [['semanal', true]])
      assert.deepEqual(caixasDe(m, 'data-dia'),
        [['0', true], ['1', false], ['2', false], ['3', false], ['4', false], ['5', false], ['6', false]])
      assert.deepEqual(caixasDe(m, 'data-vezes').filter(([, c]) => c), [], '"1x ao dia" não fica marcada')
      assert.deepEqual(caixasDe(m, 'data-campo'), [], 'sem "Fazer aos finais de semana"')
      assert.doesNotMatch(m, /my-1 border-t/, 'nem o traço dela')
      assert.match(m, /<div class="grid grid-cols-2 pl-4" data-dias-semana>/)
      for (const c of [...m.matchAll(/<input type="checkbox" class="([^"]*)"/g)].map((x) => x[1])) {
        assert.equal(c, 'size-4 shrink-0 accent-primary', 'caixinha 16px na cor do tema')
      }
      const pos = ['data-frequencia="semanal"', 'data-dias-semana', 'data-vezes="1"'].map((o) => m.indexOf(o))
      assert.ok(pos.every((p) => p > 0))
      assert.deepEqual([...pos].sort((a, b) => a - b), pos, 'a semanal no alto, os dias, depois as diárias')
    }

    // O dia já marcado e a semanal já marcada: não gravam nem trocam o dia.
    const caixaDia = { checked: false }
    s.escolherDia(linha('t2'), 0, { target: caixaDia })
    const caixaSemanal = { checked: false }
    s.escolherSemanal(linha('t2'), { target: caixaSemanal })
    await settle()
    assert.equal(calls.length, 0)
    assert.equal(caixaDia.checked, true)
    assert.equal(caixaSemanal.checked, true)
    assert.equal(linha('t2').dia, 0)
    // Cada dia: um PATCH só, com as vezes (1) e o dia; a célula muda na hora.
    for (const [d, curto] of [[1, 'terça'], [2, 'quarta'], [3, 'quinta'], [4, 'sexta'], [5, 'sábado'], [6, 'domingo']]) {
      s.escolherDia(linha('t2'), d)
      assert.equal(s.textoFrequencia(linha('t2').vezes, linha('t2').dia), `1x por semana · ${curto}`)
      await settle()
      assert.equal(calls.length, 1)
      assert.deepEqual(calls[0].opts, { method: 'PATCH', body: { vezes_por_dia: 1, dia_da_semana: d } })
      calls[0].resolve(tarefa({ ...T2(), vezes_por_dia: 1, dia_da_semana: d }))
      await settle()
      calls.length = 0
    }
    html = await render(s)
    assert.match(semTags(menuDaLinha(html, 't2', 'frequencia')), /Horário: domingo, 09:00\.$/)
    // Já semanal num dia que não é a segunda: clicar de novo em "1x por semana" ou no dia
    // marcado não grava nem volta para a segunda (item 10).
    {
      const caixa = { checked: false }
      s.escolherSemanal(linha('t2'), { target: caixa })
      const caixaDom = { checked: false }
      s.escolherDia(linha('t2'), 6, { target: caixaDom })
      await settle()
      assert.equal(calls.length, 0)
      assert.equal(caixa.checked, true)
      assert.equal(caixaDom.checked, true)
      assert.equal(linha('t2').dia, 6)
      assert.equal(s.textoFrequencia(linha('t2').vezes, linha('t2').dia), '1x por semana · domingo')
    }
    // De volta à segunda: o 0 vale.
    s.escolherDia(linha('t2'), 0)
    await settle()
    assert.deepEqual(calls[0].opts.body, { vezes_por_dia: 1, dia_da_semana: 0 })
    calls[0].resolve(tarefa({ ...T2(), vezes_por_dia: 1, dia_da_semana: 0 }))
    await settle()
    calls.length = 0
    assert.equal(s.estaVerde('t2', 'frequencia'), true)

    // Da semanal para "1x ao dia": as vezes são iguais, mas grava; o fim de semana gravado volta.
    s.escolherVezes(linha('t2'), 1)
    await settle()
    assert.deepEqual(calls[0].opts.body, { vezes_por_dia: 1, dia_da_semana: null })
    calls[0].resolve(tarefa({ ...T2(), vezes_por_dia: 1, dia_da_semana: null }))
    await settle()
    calls.length = 0
    html = await render(s)
    assert.equal(freq('t2'), '1x ao dia')
    {
      const m = menuDaLinha(html, 't2', 'frequencia')
      assert.deepEqual(caixasDe(m, 'data-campo'), [['fim-de-semana', true]], 'o fim de semana gravado reaparece na diária')
      assert.deepEqual(caixasDe(m, 'data-vezes').filter(([, c]) => c).map(([v]) => v), ['1'])
      assert.deepEqual(caixasDe(m, 'data-frequencia'), [['semanal', false]])
      assert.match(semTags(m), /Horários: 09:00\.$/)
    }
    // A diária já marcada: como antes (não grava). Outra diária leva dia_da_semana: null.
    s.escolherVezes(linha('t2'), 1)
    await settle()
    assert.equal(calls.length, 0)
    s.escolherVezes(linha('t3'), 2)
    await settle()
    assert.deepEqual(calls[0].opts.body, { vezes_por_dia: 2, dia_da_semana: null })
    calls[0].resolve(tarefa({ ...T3(), vezes_por_dia: 2, dia_da_semana: null }))
    await settle()
    calls.length = 0
    // O fim de semana segue sozinho.
    s.alternarFimDeSemana(linha('t3'))
    await settle()
    assert.deepEqual(calls[0].opts.body, { fim_de_semana: true })
    calls[0].resolve(tarefa({ ...T3(), vezes_por_dia: 2, dia_da_semana: null, fim_de_semana: true }))
    await settle()
    calls.length = 0

    // Diária para semanal: começa na segunda (0).
    s.escolherSemanal(linha('t1'))
    assert.equal(linha('t1').dia, 0)
    await settle()
    assert.deepEqual(calls[0].opts.body, { vezes_por_dia: 1, dia_da_semana: 0 })
    // Recusa: a opção, o dia e a célula voltam ao gravado.
    calls[0].reject({ data: { detail: 'Dia da semana inválido.' } })
    await settle()
    assert.equal(calls[1].url, '/api/pricing/tarefas?segment_id=seg-cel', 'relê')
    calls[1].resolve(LISTA())
    calls[2].resolve(OPCOES)
    await settle()
    calls.length = 0
    assert.equal(s.erro.value, 'Dia da semana inválido.')
    html = await render(s)
    assert.equal(freq('t1'), '1x ao dia')
    assert.equal(freq('t2'), '1x por semana · segunda')
    assert.deepEqual(caixasDe(menuDaLinha(html, 't1', 'frequencia'), 'data-frequencia'), [['semanal', false]])
    s.escolherDia(linha('t2'), 3)
    assert.equal(linha('t2').dia, 3)
    await settle()
    calls[0].reject({ data: { detail: 'Falhou.' } })
    await settle()
    calls[1].resolve(LISTA())
    calls[2].resolve(OPCOES)
    await settle()
    calls.length = 0
    assert.equal(linha('t2').dia, 0, 'o dia volta ao gravado')
    s.erro.value = ''

    // Tarefa nova: o mesmo menu; nada marcado até escolher.
    s.abrirNova()
    const l0 = () => s.linhas.value[0]
    html = await render(s)
    assert.equal(freq('nova'), '— escolha —')
    {
      const m = menuDaLinha(html, 'nova', 'frequencia')
      assert.deepEqual(caixasDe(m, 'data-frequencia'), [['semanal', false]])
      assert.deepEqual(caixasDe(m, 'data-vezes'), [['1', false], ['2', false], ['3', false], ['4', false], ['6', false], ['8', false]])
    }
    s.alternarPlataforma(l0(), 'amazon')
    s.alternarConta(l0(), 'a-kia')
    s.nova.tarefa = 'ads'
    s.escolherCobranca(l0(), 'equipe')
    assert.equal(s.novaCompleta.value, false, 'sem frequência')
    s.escolherSemanal(l0())
    assert.equal(s.nova.vezes_por_dia, 1)
    assert.equal(s.nova.dia_da_semana, 0)
    assert.equal(s.novaCompleta.value, true, 'segunda (0) conta como preenchido')
    html = await render(s)
    assert.equal(freq('nova'), '1x por semana · segunda')
    {
      const m = menuDaLinha(html, 'nova', 'frequencia')
      assert.deepEqual(caixasDe(m, 'data-dia').filter(([, c]) => c).map(([v]) => v), ['0'])
      assert.deepEqual(caixasDe(m, 'data-vezes').filter(([, c]) => c), [])
      assert.deepEqual(caixasDe(m, 'data-campo'), [])
      assert.match(semTags(m), /Horário: segunda-feira, 09:00\.$/)
    }
    s.escolherDia(l0(), 5)
    // Na nova também: "1x por semana" já marcada não volta para a segunda.
    s.escolherSemanal(l0())
    assert.equal(s.nova.dia_da_semana, 5)
    assert.equal(calls.length, 0, 'nada grava antes do ✓')
    void s.salvarNova()
    assert.deepEqual(calls[0].opts, {
      method: 'POST',
      body: {
        segment_ids: ['seg-cel'], plataformas: ['amazon'], conta_ids: ['a-kia'], tarefa: 'ads',
        vezes_por_dia: 1, dia_da_semana: 5, fim_de_semana: false, cobranca_tipo: 'equipe', informativo_tipo: 'nenhum',
      },
    })
    calls[0].resolve(tarefa({ id: 't9', contas: [conta('a-kia')], tarefa: 'ads', dia_da_semana: 5 }))
    await settle()
    calls.length = 0
    assert.equal(s.novaAberta.value, false)
    // Diária na nova (depois de passar pela semanal): dia_da_semana null; o fim de semana como antes.
    s.abrirNova()
    s.alternarPlataforma(l0(), 'amazon')
    s.alternarConta(l0(), 'a-kia')
    s.nova.tarefa = 'fotos'
    s.escolherCobranca(l0(), 'equipe')
    s.escolherSemanal(l0())
    s.escolherVezes(l0(), 3)
    s.alternarFimDeSemana(l0())
    void s.salvarNova()
    assert.deepEqual(calls[0].opts.body, {
      segment_ids: ['seg-cel'], plataformas: ['amazon'], conta_ids: ['a-kia'], tarefa: 'fotos',
      vezes_por_dia: 3, dia_da_semana: null, fim_de_semana: true, cobranca_tipo: 'equipe', informativo_tipo: 'nenhum',
    })
    calls[0].resolve(tarefa({ id: 't10', contas: [conta('a-kia')], tarefa: 'fotos', vezes_por_dia: 3, dia_da_semana: null, fim_de_semana: true }))
    await settle()
    calls.length = 0
    // Semanal na segunda (0), sem escolher outro dia: o POST leva o 0 (não vira diária).
    s.abrirNova()
    s.alternarPlataforma(l0(), 'amazon')
    s.alternarConta(l0(), 'a-kia')
    s.nova.tarefa = 'cupom'
    s.escolherCobranca(l0(), 'equipe')
    s.escolherSemanal(l0())
    void s.salvarNova()
    assert.deepEqual(calls[0].opts, {
      method: 'POST',
      body: {
        segment_ids: ['seg-cel'], plataformas: ['amazon'], conta_ids: ['a-kia'], tarefa: 'cupom',
        vezes_por_dia: 1, dia_da_semana: 0, fim_de_semana: false, cobranca_tipo: 'equipe', informativo_tipo: 'nenhum',
      },
    })
    calls[0].resolve(tarefa({ id: 't11', contas: [conta('a-kia')], tarefa: 'cupom', dia_da_semana: 0 }))
    await settle()
    assert.equal(s.novaAberta.value, false)
  }

  // ------------------------------------------------ 04/12/2026: todos os departamentos juntos
  // "Tarefas" na linha de cima: todas as tarefas na tela (nenhuma some), o filtro Centro de
  // custo ▾ e a coluna Centro de custo. M-502: a lista numa leitura só, sem o centro (a M-501
  // devolve cada tarefa uma vez, com os centros dela); as opções, uma leitura por centro.
  {
    const DEPTOS = [
      { slug: 'celular', nome: 'Celular', segmentId: 'seg-cel' },
      { slug: 'eletro', nome: 'Eletro', segmentId: 'seg-ele' },
      { slug: 'mala', nome: 'Mala', segmentId: 'seg-mala' },
    ]
    const C_ELE = [
      { id: 'e-aguiar', nome: 'aguiar', plataforma: 'shopee', equipe: '1' },
      { id: 'e-nexus', nome: 'nexus', plataforma: 'shopee', equipe: '2' },
    ].map((c) => ({ ...c, segment_id: 'seg-ele' }))
    const C_MALA = [
      { id: 'x-poofy', nome: 'Poofy', plataforma: 'amazon', equipe: '3' },
      { id: 'x-kfa', nome: 'KFA', plataforma: 'shopee', equipe: '3' },
    ].map((c) => ({ ...c, segment_id: 'seg-mala' }))
    const OP_ELE = { ...OPCOES, plataformas: [{ valor: 'shopee', rotulo: 'Shopee' }], contas: C_ELE }
    const OP_MALA = { ...OPCOES, plataformas: [{ valor: 'amazon', rotulo: 'Amazon' }, { valor: 'shopee', rotulo: 'Shopee' }], contas: C_MALA }
    const TE = () => tarefa({ id: 'te', segment_id: 'seg-ele', plataformas: ['shopee'], contas: C_ELE, tarefa: 'Ads do Eletro', cobranca_tipo: 'plataforma' })
    const TM = () => tarefa({ id: 'tm', segment_id: 'seg-mala', plataformas: ['amazon'], contas: [C_MALA[0]], tarefa: 'Cupom da Mala' })
    const URLS = [
      '/api/pricing/tarefas',
      '/api/pricing/tarefas/opcoes?dept=celular', '/api/pricing/tarefas/opcoes?dept=eletro', '/api/pricing/tarefas/opcoes?dept=mala',
    ]
    async function todos(opcoes = {}) {
      const m = montar({ departamentos: DEPTOS, ...opcoes })
      m.mounted[0]()
      assert.deepEqual(m.calls.map((c) => c.url), URLS, 'M-502: a lista numa leitura só, sem o centro; as opções, uma por centro')
      // O servidor devolve na ordem dele (plataformas, tarefa); a tela ordena pelo centro.
      const respostas = [[TE(), T1(), TM(), T2(), T3()], OPCOES, OP_ELE, OP_MALA]
      m.calls.forEach((c, i) => c.resolve(respostas[i]))
      await settle()
      m.calls.length = 0
      return m
    }

    const { s, calls, planilhas, baixados, emitidos } = await todos()
    assert.equal(s.variosDeptos.value, true)
    assert.deepEqual(s.deptos.value.map((d) => [d.chave, d.nome, d.segmentId]),
      [['celular', 'Celular', 'seg-cel'], ['eletro', 'Eletro', 'seg-ele'], ['mala', 'Mala', 'seg-mala']])
    // Nenhuma tarefa some: as 3 do Celular + a do Eletro + a da Mala, cada uma com o centro dela.
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => [t.id, s.centrosDaTarefa(t)]),
      [['t1', ['celular']], ['t2', ['celular']], ['t3', ['celular']], ['te', ['eletro']], ['tm', ['mala']]],
      'por centro (A–Z) e, dentro dele, a ordem de antes')
    let html = await render(s)
    const barra = html.slice(html.indexOf('data-barra-tarefas'), html.indexOf('data-tabela-tarefas'))
    assert.match(semTags(barra), /\b5 tarefas · 0 selecionadas\b/)
    // Departamento ▾: antes de Plataforma ▾, no molde dos outros (caixas, "Marcar todos · Limpar").
    assert.ok(barra.indexOf('data-filtro-departamento') > 0 && barra.indexOf('data-filtro-departamento') < barra.indexOf('data-filtro-plataforma'))
    const menuDepto = barra.slice(barra.indexOf('data-menu-departamento'), barra.indexOf('data-filtro-plataforma'))
    assert.match(semTags(menuDepto), /Marcar todos · Limpar Celular Eletro Mala/)
    assert.deepEqual(caixasDe(menuDepto, 'data-campo'),
      [['filtro-departamento-celular', true], ['filtro-departamento-eletro', true], ['filtro-departamento-mala', true]])
    assert.equal(s.rotuloFiltroDeptos.value, 'Centro de custo')
    // Colunas: Centro de custo (M-500; antes "Departamento") na frente; "Observação" (M-505) no lugar de "Cobrança".
    const thead = html.slice(html.indexOf('<thead'), html.indexOf('</thead>'))
    assert.deepEqual([...thead.matchAll(/<th class="[^"]*" data-coluna="(\w+)"[^>]*>([^<]*)<\/th>/g)].map((m) => [m[1], m[2]]), [
      ['departamento', 'Centro de custo'], ['plataforma', 'Plataforma'], ['conta', 'Conta'], ['tarefa', 'Tarefa'],
      ['frequencia', 'Frequência'], ['cobranca', 'Observação'],
    ])
    assert.equal(s.totalColunas.value, 7)
    // Cada linha com o centro dela; o "Todas (N)" conta as contas do centro DELA.
    assert.deepEqual(textosDasCelulas(html, 'te').filter(([c]) => c !== 'tarefa'), [
      ['departamento', 'Eletro'], ['plataforma', 'Shopee'], ['conta', 'Todas (2)'], ['frequencia', '1x ao dia'],
      ['cobranca', 'Cobrança: Plataforma Informativo: —'],
    ])
    assert.deepEqual(textosDasCelulas(html, 'tm').slice(0, 3), [['departamento', 'Mala'], ['plataforma', 'Amazon'], ['conta', 'Poofy']])
    assert.deepEqual(textosDasCelulas(html, 't1').slice(0, 3), [['departamento', 'Celular'], ['plataforma', 'Amazon'], ['conta', 'Todas (5)']])
    // Os menus de uma linha oferecem só o que é do centro dela.
    const linha = (id) => s.linhas.value.find((l) => l.id === id)
    assert.deepEqual(s.opcoesPlataformaDa(linha('te')).map((o) => o.valor), ['shopee'])
    assert.deepEqual(s.contasDisponiveis(['shopee'], ['eletro']).map((d) => d.conta.id), ['e-aguiar', 'e-nexus'])
    assert.deepEqual(s.contasDisponiveis(['shopee'], ['mala']).map((d) => d.conta.id), ['x-kfa'])
    assert.deepEqual(s.contasDisponiveis(['shopee'], ['celular']).map((d) => d.conta.id), ['s-atlas', 's-kia'])

    // O filtro: desmarcar tira só as tarefas daquele centro; a busca acha pelo nome dele.
    s.deptosDesmarcados.value = ['celular']
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['te', 'tm'])
    assert.equal(s.rotuloFiltroDeptos.value, 'Centro de custo (2)')
    html = await render(s)
    assert.match(html, /class="btn btn-sm h-7 py-0 border-primary bg-primary[^"]*"[^>]*data-filtro-departamento/, 'filtro parcial: botão aceso')
    s.deptosDesmarcados.value = ['celular', 'eletro', 'mala']
    assert.deepEqual(s.tarefasVisiveis.value, [])
    s.deptosDesmarcados.value = []
    s.busca.value = 'eletro'
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['te'])
    s.busca.value = ''

    // Layout: Departamento entra na lista (na ordem da tabela, M-478) e some da tela quando desmarcado.
    assert.deepEqual(s.COLUNAS_LAYOUT.value.map((c) => c.rotulo), ['Centro de custo', 'Plataforma', 'Conta', 'Tarefa', 'Frequência', 'Observação'])
    // Excel: Departamento na frente; sem um departamento só, o arquivo sai sem o nome.
    s.exportarExcel()
    assert.deepEqual(baixados, ['tarefas-2026-12-01.xlsx'])
    assert.deepEqual(planilhas[0].linhas[0], ['Centro de custo', 'Plataforma', 'Conta', 'Tarefa', 'Frequência', 'Cobrança', 'Informativo'])
    assert.deepEqual(planilhas[0].linhas.slice(1).map((l) => [l[0], l[1], l[2]]), [
      ['Celular', 'Amazon', 'Todas (5)'], ['Celular', 'Amazon, Shopee', 'kia, kia, vortan'], ['Celular', 'ML', 'forpaper'],
      ['Eletro', 'Shopee', 'Todas (2)'], ['Mala', 'Amazon', 'Poofy'],
    ])
    s.deptosDesmarcados.value = ['celular', 'mala']
    s.exportarExcel()
    assert.equal(baixados[1], 'tarefas-eletro-2026-12-01.xlsx', 'com o filtro num departamento só, o nome dele')
    assert.deepEqual(planilhas[1].linhas.map((l) => l[0]), ['Centro de custo', 'Eletro'])
    s.colunasOcultas.value = ['departamento']
    assert.deepEqual(s.linhasExcel()[0], ['Plataforma', 'Conta', 'Tarefa', 'Frequência', 'Cobrança', 'Informativo'], 'coluna desmarcada no Layout sai do Excel')
    html = await render(s)
    assert.doesNotMatch(html.slice(html.indexOf('<thead'), html.indexOf('</thead>')), /Centro de custo|Departamento/)
    s.colunasOcultas.value = []

    // Tarefa nova: com o filtro num centro só, nasce nele; o POST leva a raiz DELE (M-502: em segment_ids).
    const l0 = () => s.linhas.value[0]
    s.abrirNova()
    assert.deepEqual(s.nova.deptos, ['eletro'])
    s.fecharNova()
    s.deptosDesmarcados.value = []
    s.abrirNova()
    assert.deepEqual(s.nova.deptos, [], 'com todos na tela, a pessoa escolhe')
    html = await render(s)
    // M-502: a célula é um menu de caixinhas (não mais o select), sem seta; "— escolha —" cinza.
    const celDepto = celulaHtml(html, 'nova', 'departamento')
    assert.doesNotMatch(celDepto, /<select|<option|data-icone="ChevronDown"/)
    assert.match(celDepto, /<button type="button" class="block w-full text-left text-muted-foreground" data-celula="departamento">— escolha —<\/button>/)
    const menuCentro = menuDaLinha(html, 'nova', 'departamento')
    assert.equal(desescapa(semTags(menuCentro)), 'Marcar todas · Limpar Celular Eletro Mala', 'no alto "Marcar todas · Limpar"; os centros A–Z')
    assert.deepEqual(caixasDe(menuCentro, 'data-centro'), [['celular', false], ['eletro', false], ['mala', false]])
    // M-500: com vários na tela, nada visível com "Departamento" (texto nem aria-label).
    assert.doesNotMatch(html.replace(/<!--[\s\S]*?-->/g, ''), />[^<]*Departamento|aria-label="Departamento/)
    assert.deepEqual(s.opcoesPlataformaDa(l0()), [], 'sem centro, nenhuma plataforma no menu')
    s.alternarCentro(l0(), 'mala')
    assert.deepEqual(s.opcoesPlataformaDa(l0()).map((o) => o.valor), ['amazon', 'shopee'])
    s.alternarPlataforma(l0(), 'shopee')
    s.marcarContas(l0(), true)
    assert.deepEqual(s.nova.conta_ids, ['x-kfa'], 'só as contas da Mala')
    // M-502: marcar o Eletro junto soma (nada sai); desmarcar a Mala tira só o que era só dela.
    s.alternarCentro(l0(), 'eletro')
    assert.deepEqual([s.nova.deptos, s.nova.plataformas, s.nova.conta_ids], [['eletro', 'mala'], ['shopee'], ['x-kfa']])
    assert.deepEqual(s.contasDisponiveis(['shopee'], l0().deptos).map((d) => d.conta.id), ['e-aguiar', 'x-kfa', 'e-nexus'])
    s.alternarCentro(l0(), 'mala')
    assert.deepEqual([s.nova.deptos, s.nova.plataformas, s.nova.conta_ids], [['eletro'], ['shopee'], []],
      'a Shopee fica (o Eletro tem); a conta da Mala sai')
    s.alternarConta(l0(), 'e-aguiar')
    s.nova.tarefa = 'Conferir o Eletro'
    s.escolherVezes(l0(), 1)
    s.escolherCobranca(l0(), 'equipe')
    assert.equal(s.novaCompleta.value, true)
    s.deptosDesmarcados.value = ['eletro']
    const p = s.salvarNova()
    assert.equal(calls[0].url, '/api/pricing/tarefas')
    assert.deepEqual(calls[0].opts.body, {
      segment_ids: ['seg-ele'], plataformas: ['shopee'], conta_ids: ['e-aguiar'], tarefa: 'Conferir o Eletro',
      vezes_por_dia: 1, fim_de_semana: false, cobranca_tipo: 'equipe', informativo_tipo: 'nenhum',
    })
    calls[0].resolve(tarefa({ id: 'tn', segment_id: 'seg-ele', plataformas: ['shopee'], contas: [C_ELE[0]], tarefa: 'Conferir o Eletro' }))
    await p
    assert.deepEqual(s.centrosDaTarefa(s.tarefas.value.find((t) => t.id === 'tn')), ['eletro'])
    assert.deepEqual(s.deptosDesmarcados.value, [], 'o filtro que a esconderia volta a ficar marcado')
    assert.deepEqual(emitidos, ['mudou'])
    assert.equal(s.tarefasVisiveis.value.length, 6)
    // Sem a raiz do centro (quem não lê /api/segments): as tarefas entram pelo centro das
    // contas das opções (M-501), mas a tarefa nova não salva.
    {
      const m = await todos({ departamentos: DEPTOS.map((d) => ({ ...d, segmentId: '' })) })
      assert.deepEqual(m.s.tarefasVisiveis.value.map((t) => [t.id, m.s.centrosDaTarefa(t)]),
        [['t1', ['celular']], ['t2', ['celular']], ['t3', ['celular']], ['te', ['eletro']], ['tm', ['mala']]])
      m.s.abrirNova()
      m.s.alternarCentro(m.s.linhas.value[0], 'mala')
      m.s.alternarPlataforma(m.s.linhas.value[0], 'amazon')
      m.s.alternarConta(m.s.linhas.value[0], 'x-poofy')
      m.s.nova.tarefa = 'x'
      m.s.escolherVezes(m.s.linhas.value[0], 1)
      m.s.escolherCobranca(m.s.linhas.value[0], 'equipe')
      assert.equal(m.s.novaCompleta.value, false)
    }

    // Gravar numa linha (PATCH) não tira a tarefa do centro dela.
    calls.length = 0
    s.escolherVezes(linha('tm'), 2)
    await settle()
    assert.equal(calls[0].url, '/api/pricing/tarefas/tm')
    calls[0].resolve(TM())
    await settle()
    assert.deepEqual(s.centrosDaTarefa(s.tarefas.value.find((t) => t.id === 'tm')), ['mala'])

    // As opções de um centro que falham mostram o erro; a lista e as outras entram.
    {
      const m = montar({ departamentos: DEPTOS })
      m.mounted[0]()
      const respostas = [[T1(), TE(), TM()], OPCOES, null, OP_MALA]
      m.calls.forEach((c, i) => (respostas[i] ? c.resolve(respostas[i]) : c.reject({ data: { detail: 'falhou' } })))
      await settle()
      assert.deepEqual(m.s.tarefasVisiveis.value.map((t) => [t.id, m.s.centrosDaTarefa(t)]),
        [['t1', ['celular']], ['te', ['eletro']], ['tm', ['mala']]])
      assert.deepEqual(Object.keys(m.s.opcoesPorDepto.value), ['celular', 'mala'])
      assert.equal(m.s.erro.value, 'falhou')
      assert.equal(m.s.carregando.value, false)
    }
    // A lista que falha mostra o erro e não apaga o que já estava na tela.
    {
      const m = await todos()
      const p2 = m.s.carregar()
      m.calls.forEach((c, i) => (i ? c.resolve([OPCOES, OP_ELE, OP_MALA][i - 1]) : c.reject({ data: { detail: 'falhou' } })))
      await p2
      assert.deepEqual(m.s.tarefasVisiveis.value.map((t) => t.id), ['t1', 't2', 't3', 'te', 'tm'])
      assert.equal(m.s.erro.value, 'falhou')
      assert.equal(m.s.carregando.value, false)
    }

    // ---------------------------------------------- M-478: a ordem das colunas pelo Layout
    const CHAVE = 'precos.tarefas.colunasOrdem'
    const FABRICA = ['departamento', 'plataforma', 'conta', 'tarefa', 'frequencia', 'cobranca']
    const ROTULOS = { departamento: 'Centro de custo', plataforma: 'Plataforma', conta: 'Conta', tarefa: 'Tarefa', frequencia: 'Frequência', cobranca: 'Observação' }
    const colunas = (trecho) => [...trecho.matchAll(/<t[hd][^>]*data-coluna="(\w+)"/g)].map((m) => m[1])
    const menuLayout = (h) => h.slice(h.indexOf('data-menu-layout-tarefas'), h.lastIndexOf('<button', h.indexOf('data-acao="excel-tarefas"')))
    const theadDe = (h) => h.slice(h.indexOf('<thead'), h.indexOf('</thead>'))
    // O cabeçalho, as linhas `ids` e o menu com as colunas `naTela`, nesta ordem (as `noMenu`, marcadas ou não).
    async function confere(m, naTela, onde, { ids = ['t1', 'te'], noMenu = naTela, ligados = [] } = {}) {
      const h = await render(m.s)
      // M-573: a caixinha de seleção na frente (fora do Layout), sem a lixeira no fim.
      assert.deepEqual(colunas(theadDe(h)), ['selecao', ...naTela], `${onde}: cabeçalho`)
      for (const id of ids) assert.deepEqual(colunas(linhaHtml(h, id)), ['selecao', ...naTela], `${onde}: linha ${id}`)
      assert.equal(m.s.totalColunas.value, naTela.length + 1, `${onde}: largura do "carregando…"`)
      assert.equal(semTags(menuLayout(h)).replace(/^[^>]*> ?/, ''),
        // M-721: a Plataforma também está no menu, e cada coluna tem o "Filtrar".
        ['Marcar todas · Limpar · Ordem original', ...noMenu.map((c) => `${ROTULOS[c]} ${ligados.includes(c) ? 'Filtro ligado' : 'Filtrar'}`)].join(' '),
        `${onde}: menu`)
      return h
    }
    const com = (chave, texto) => ({ ls: armazenamento({ [chave]: texto }) })
    const sem = (lista, ...fora) => lista.filter((c) => !fora.includes(c))
    // A célula inteira (largura, alinhamento, data-*, menus) de cada coluna, sem a ordem.
    const celulas = (h) => Object.fromEntries([theadDe(h), ...['t1', 'te', 'nova'].map((id) => linhaHtml(h, id))]
      .flatMap((t, i) => [...t.matchAll(/<(t[hd])[^>]*data-coluna="(\w+)"[\s\S]*?<\/\1>/g)].map((m) => [`${i}-${m[2]}`, m[0]])))

    // O exemplo: Informativo (M-505: Observação) solto antes da Conta. Tarefa nova aberta, com tudo à vista.
    {
      const m = await todos()
      await confere(m, FABRICA, 'sem chave')
      m.s.abrirNova()
      m.s.nova.tarefa = 'digitado'
      const antes = celulas(await confere(m, FABRICA, 'sem chave, com a nova', { ids: ['nova', 't1'] }))
      const excel = m.s.linhasExcel()
      const nova = ['departamento', 'plataforma', 'cobranca', 'conta', 'tarefa', 'frequencia']
      m.soltar('departamento', 'plataforma') // no lugar (M-721: a Plataforma está no menu, logo depois)
      m.soltar('cobranca', null)
      assert.deepEqual(m.armaz.store, {}, 'solta no lugar, nada grava')
      m.soltar('cobranca', 'conta')
      const h = await confere(m, nova, 'no meio', { ids: ['nova', 't1', 'te'] })
      assert.equal(m.armaz.store[CHAVE], JSON.stringify(nova), 'a lista inteira, com a Plataforma e sem a caixinha')
      assert.deepEqual(celulas(h), antes, 'cada coluna leva a célula dela')
      assert.equal(m.s.nova.tarefa, 'digitado')
      // M-573: Salvar e Desistir na célula da Tarefa (a coluna da lixeira saiu), onde ela estiver.
      assert.match(celulaHtml(h, 'nova', 'tarefa'), /data-acao="salvar-tarefa"[\s\S]*data-acao="desistir-tarefa"/, 'Salvar e Desistir na Tarefa')
      assert.deepEqual(m.s.linhasExcel(), excel, 'o Excel não muda')
      assert.equal(m.calls.length, 0, 'sem reler o servidor')
      // A busca e os filtros ficam; recarregar: igual.
      await confere(await todos({ ls: m.armaz }), nova, 'recarregada')

      // Caixinha, Marcar todas e Limpar não mexem na ordem: a escondida guarda o lugar.
      m.s.fecharNova()
      m.s.colunasOcultas.value = ['cobranca']
      await confere(m, sem(nova, 'cobranca'), 'escondida', { noMenu: nova })
      m.s.marcarColunas(false)
      // M-721: a Plataforma também sai (fica só a caixinha de seleção).
      await confere(m, [], 'Limpar', { noMenu: nova })
      assert.deepEqual([...m.s.colunasOcultas.value].sort(), [...FABRICA].sort(), 'as do menu (todas)')
      m.s.abrirNova()
      await confere(m, nova, 'com a nova, todas à vista', { ids: ['nova'] })
      m.s.fecharNova()
      m.s.marcarColunas(true)
      await confere(m, nova, 'Marcar todas')
      // Ordem original: a de fábrica, sem a chave nova; caixinhas e filtros ficam.
      m.s.colunasOcultas.value = ['tarefa']
      m.s.deptosDesmarcados.value = ['mala']
      await settle()
      m.s.ordemOriginal()
      // M-721: o Centro de custo desmarcado na barra aparece como "Filtro ligado" no Layout (o mesmo filtro).
      await confere(m, sem(FABRICA, 'tarefa'), 'Ordem original', { noMenu: FABRICA, ligados: ['departamento'] })
      assert.deepEqual(m.armaz.store, { 'precos.tarefas.colunasOcultas': 'tarefa' })
      assert.deepEqual(m.s.deptosDesmarcados.value, ['mala'])
    }
    // No alto e depois da última linha.
    {
      const m = await todos()
      m.soltar('departamento', null)
      await confere(m, [...sem(FABRICA, 'departamento'), 'departamento'], 'no fim')
      m.soltar('tarefa', 'conta')
      await confere(m, ['plataforma', 'tarefa', 'conta', 'frequencia', 'cobranca', 'departamento'], 'no alto')
    }
    // Um departamento só: o Departamento some da tela e do menu, mas fica na lista guardada.
    {
      const ordem = ['conta', 'departamento', 'plataforma', 'tarefa', 'frequencia', 'cobranca']
      const m = await carregado(com(CHAVE, JSON.stringify(ordem)))
      await confere(m, sem(ordem, 'departamento'), 'um departamento', { ids: ['t1'] })
      m.soltar('cobranca', 'tarefa')
      const depois = ['conta', 'departamento', 'plataforma', 'cobranca', 'tarefa', 'frequencia']
      await confere(m, sem(depois, 'departamento'), 'um departamento, depois', { ids: ['t1'] })
      assert.equal(m.armaz.store[CHAVE], JSON.stringify(depois))
    }
    // Chave estragada, desconhecida, repetida ou incompleta (ler não grava).
    for (const [texto, esperada] of [
      ['{{{', FABRICA], ['conta,tarefa', FABRICA], ['null', FABRICA],
      [JSON.stringify(['cobranca', 'lixeira', 'x', ...sem(FABRICA, 'cobranca')]), ['cobranca', ...sem(FABRICA, 'cobranca')]],
      [JSON.stringify(['tarefa', ...FABRICA]), ['tarefa', ...sem(FABRICA, 'tarefa')]],
      [JSON.stringify(['tarefa', 'conta', 'departamento']), ['tarefa', 'frequencia', 'cobranca', 'conta', 'departamento', 'plataforma']],
    ]) {
      const m = await todos(com(CHAVE, texto))
      await confere(m, esperada, texto)
      assert.equal(m.armaz.store[CHAVE], texto)
    }
    // O menu: três botões numa linha (6px entre eles), a alça fora do label, 24px por linha e só as cores do tema.
    {
      const { s: tela } = await todos(com(CHAVE, JSON.stringify(['conta', ...sem(FABRICA, 'conta')])))
      const h = await render(tela)
      const menu = menuLayout(h)
      assert.match(h, /<div(?=[^>]* data-menu-layout-tarefas)[^>]* class="z-\[70\] w-64 /, '256px')
      assert.match(menu, /<div class="flex h-6 items-center gap-\[6px\] whitespace-nowrap px-1 text-xs">/)
      assert.match(menu, /<button type="button" class="text-primary hover:underline" data-acao="layout-tarefas-ordem-original">Ordem original<\/button>/)
      const itens = menu.split('data-ordem-item=').slice(1)
      assert.equal(itens.length, 6, 'M-721: a Plataforma também')
      for (const i of itens) {
        assert.match(i, /^"\w+"><div class="ordem-linha flex h-6 [^"]*"><span class="ordem-alca" title="Arraste para mudar a ordem" aria-hidden="true"><\/span><label /)
      }
      assert.doesNotMatch(menu, /(text|bg|border)-(blue|yellow|amber|green|red)-\d/, 'Amarelo e Azul: as cores do tema')
      assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0" data-acao="layout-tarefas" title="Escolher as colunas e filtrar as linhas">/, 'a ordem própria não acende o Layout')
    }
  }

  // ------------------------------------------------ M-502: um ou mais centros de custo por tarefa
  // Pedido do dono (05/12/2026, Prévia 97): a linha "ads" com Celular e Eletro nas 4 plataformas
  // = Contas "Todas (60)"; o menu Contas separado por centro. Casos (a)–(h) do pedido.
  {
    const DEPTOS = [
      { slug: 'celular', nome: 'Celular', segmentId: 'seg-cel' },
      { slug: 'eletro', nome: 'Eletro', segmentId: 'seg-ele' },
      { slug: 'mala', nome: 'Mala', segmentId: 'seg-mala' },
    ]
    // Celular e Eletro: 30 contas cada nas 4 plataformas (Amazon 5, ML 8, Shopee 9, TikTok 8). A
    // mesma loja nos dois centros são duas contas, cada uma com o centro dela (M-501).
    const LOJAS = {
      amazon: ['atlas', 'kia', 'nexus', 'VR', 'vortan'],
      mercadolivre: Array.from({ length: 8 }, (_, i) => `ml${String(i + 1).padStart(2, '0')}`),
      shopee: Array.from({ length: 9 }, (_, i) => `sp${String(i + 1).padStart(2, '0')}`),
      tiktok: Array.from({ length: 8 }, (_, i) => `tt${String(i + 1).padStart(2, '0')}`),
    }
    const contasDo = (prefixo, segmento) => Object.entries(LOJAS).flatMap(([plataforma, nomes]) =>
      nomes.map((nome) => ({ id: `${prefixo}-${plataforma}-${nome}`, nome, plataforma, equipe: '1', segment_id: segmento })))
    const C_CEL = contasDo('cel', 'seg-cel')
    const C_ELE = contasDo('ele', 'seg-ele')
    // A Mala tem a Magalu, que nem o Celular nem o Eletro têm.
    const C_MALA = [
      { id: 'x-poofy', nome: 'Poofy', plataforma: 'amazon', equipe: '3', segment_id: 'seg-mala' },
      { id: 'x-mag', nome: 'Poofy', plataforma: 'magalu', equipe: '3', segment_id: 'seg-mala' },
    ]
    assert.equal(C_CEL.length, 30)
    assert.equal(C_ELE.length, 30)
    const QUATRO = [
      { valor: 'amazon', rotulo: 'Amazon' }, { valor: 'mercadolivre', rotulo: 'ML' },
      { valor: 'shopee', rotulo: 'Shopee' }, { valor: 'tiktok', rotulo: 'TikTok' },
    ]
    const OP_CEL = { ...OPCOES, plataformas: QUATRO, contas: C_CEL }
    const OP_ELE = { ...OPCOES, plataformas: QUATRO, contas: C_ELE }
    const OP_MALA = { ...OPCOES, plataformas: [{ valor: 'amazon', rotulo: 'Amazon' }, { valor: 'magalu', rotulo: 'Magalu' }], contas: C_MALA }
    const TODAS4 = ['amazon', 'mercadolivre', 'shopee', 'tiktok']
    const ADS = (v = {}) => tarefa({ id: 'ads', segment_id: 'seg-ele', plataformas: TODAS4, contas: C_ELE, tarefa: 'ads', ...v })
    const CEL = () => tarefa({ id: 'cel', plataformas: ['amazon'], contas: C_CEL.slice(0, 5), tarefa: 'Conferir preços' })
    const MALA = () => tarefa({ id: 'mala', segment_id: 'seg-mala', plataformas: ['amazon'], contas: [C_MALA[0]], tarefa: 'Cupom da Mala' })
    const URLS = [
      '/api/pricing/tarefas',
      '/api/pricing/tarefas/opcoes?dept=celular', '/api/pricing/tarefas/opcoes?dept=eletro', '/api/pricing/tarefas/opcoes?dept=mala',
    ]
    async function carga(lista = [ADS(), CEL(), MALA()], opcoes = {}) {
      const m = montar({ departamentos: DEPTOS, ...opcoes })
      m.mounted[0]()
      // (d) uma leitura só da lista, sem o centro: a M-501 devolve cada tarefa uma vez.
      assert.deepEqual(m.calls.map((c) => c.url), URLS)
      const respostas = [lista, OP_CEL, OP_ELE, OP_MALA]
      m.calls.forEach((c, i) => c.resolve(respostas[i]))
      await settle()
      m.calls.length = 0
      return m
    }
    const nomesDoMenu = (trecho) => desescapa(semTags(trecho))

    const { s, calls } = await carga()
    const linha = (id) => s.linhas.value.find((l) => l.id === id)
    let html = await render(s)
    // (f) tarefa com um centro: igual a hoje — o nome do centro, "Todas (N)" das contas DELE e o
    // menu Contas sem título de grupo.
    assert.deepEqual(textosDasCelulas(html, 'ads').slice(0, 3), [['departamento', 'Eletro'], ['plataforma', 'Todas (4)'], ['conta', 'Todas (30)']])
    assert.deepEqual(textosDasCelulas(html, 'cel').slice(0, 3), [['departamento', 'Celular'], ['plataforma', 'Amazon'], ['conta', 'Todas (5)']])
    assert.doesNotMatch(menuDaLinha(html, 'ads', 'contas'), /data-grupo-contas/)
    assert.match(nomesDoMenu(menuDaLinha(html, 'cel', 'contas')),
      /^Só as contas da plataforma escolhida \(Amazon\)\. Marcar todas · Limpar atlas kia nexus vortan VR$/)
    // A célula Centro de custo: o menu de caixinhas (256px, caixinha de 16px na cor do tema), sem seta.
    const celCentro = celulaHtml(html, 'ads', 'departamento')
    assert.match(celCentro, /^<td class="px-2 py-1 text-xs text-left w-\[110px\] min-w-\[110px\] max-w-\[110px\] cursor-pointer" data-coluna="departamento">/)
    assert.doesNotMatch(celCentro, /data-icone="ChevronDown"|<select/)
    assert.match(celCentro, /data-menu-celula="departamento" class="z-\[70\] w-64 max-w-\[calc\(100vw-16px\)\] rounded-lg border bg-background p-2 text-xs shadow-lg"/)
    for (const cx of celCentro.match(/<input [^>]*>/g)) assert.match(cx, /^<input type="checkbox" class="size-4 shrink-0 accent-primary"/)
    assert.deepEqual(caixasDe(celCentro, 'data-centro'), [['celular', false], ['eletro', true], ['mala', false]])

    // (a) marcar o Celular além do Eletro: "Celular, Eletro" e, na hora (sem abrir o menu Contas),
    // Contas "Todas (60)". Revisão (05/12/2026): a célula que mostrava "Todas (30)" continua
    // "Todas" — as 30 do Celular nas 4 plataformas da linha entram na mesma gravação.
    s.alternarCentro(linha('ads'), 'celular')
    await settle()
    assert.equal(calls.length, 1, 'uma gravação só')
    assert.deepEqual([calls[0].url, calls[0].opts.method, Object.keys(calls[0].opts.body)], ['/api/pricing/tarefas/ads', 'PATCH', ['segment_ids', 'conta_ids']],
      'as plataformas já eram as 4 do Celular: não vão')
    assert.deepEqual(calls[0].opts.body.segment_ids, ['seg-cel', 'seg-ele'], 'os centros A–Z')
    assert.deepEqual(calls[0].opts.body.conta_ids.slice().sort(), [...C_CEL, ...C_ELE].map((c) => c.id).sort(), 'as 30 do Eletro + as 30 do Celular')
    assert.deepEqual(linha('ads').deptos, ['celular', 'eletro'])
    assert.equal(s.contasDisponiveis(TODAS4, linha('ads').deptos).length, 60, 'as contas oferecidas: 30 + 30')
    assert.deepEqual(s.opcoesPlataformaDa(linha('ads')).map((o) => o.valor), TODAS4, 'cada plataforma uma vez')
    assert.equal(s.textoPlataformas(TODAS4, '—', linha('ads').deptos), 'Todas (4)')
    html = await render(s)
    assert.deepEqual(textosDasCelulas(html, 'ads').slice(0, 3), [['departamento', 'Celular, Eletro'], ['plataforma', 'Todas (4)'], ['conta', 'Todas (60)']],
      'antes da resposta do servidor')
    calls[0].resolve(ADS({ segment_id: 'seg-cel', segment_ids: ['seg-cel', 'seg-ele'], contas: [...C_CEL, ...C_ELE] }))
    await settle()
    assert.equal(s.estaVerde('ads', 'departamento'), true, 'o verde de "gravado"')
    calls.length = 0
    html = await render(s)
    assert.deepEqual(textosDasCelulas(html, 'ads').slice(0, 3), [['departamento', 'Celular, Eletro'], ['plataforma', 'Todas (4)'], ['conta', 'Todas (60)']])
    assert.deepEqual(caixasDe(celulaHtml(html, 'ads', 'departamento'), 'data-centro'), [['celular', true], ['eletro', true], ['mala', false]])

    // (b) o menu Contas com os grupos CELULAR e ELETRO (11px, negrito, cinza, maiúsculas) e,
    // embaixo de cada um, as contas dele como hoje ("Amazon · atlas"), A–Z.
    const menuContas = menuDaLinha(html, 'ads', 'contas')
    const grupos = [...menuContas.matchAll(/<div class="([^"]*)" data-grupo-contas="(\w+)">([^<]*)<\/div>/g)].map((m) => [m[2], m[3], m[1]])
    assert.deepEqual(grupos.map(([c, t]) => [c, t]), [['celular', 'Celular'], ['eletro', 'Eletro']])
    for (const [, , cls] of grupos) assert.equal(cls, 'flex h-6 items-center px-1 text-[11px] font-bold uppercase text-muted-foreground')
    const textoMenu = nomesDoMenu(menuContas)
    assert.match(textoMenu, /^Só as contas das plataformas escolhidas\. Marcar todas · Limpar Celular Amazon · atlas Amazon · kia Amazon · nexus Amazon · vortan Amazon · VR ML · ml01 /)
    assert.match(textoMenu, / TikTok · tt08 Eletro Amazon · atlas Amazon · kia /)
    const caixasContas = caixasDe(menuContas, 'data-conta')
    assert.equal(caixasContas.length, 60)
    assert.ok(caixasContas.slice(0, 30).every(([id, marcada]) => id.startsWith('cel-') && marcada), 'as 30 do Celular primeiro')
    assert.ok(caixasContas.slice(30).every(([id, marcada]) => id.startsWith('ele-') && marcada))
    assert.equal(menuContas.match(/data-grupo-contas/g).length, 2, 'um título por centro, sem repetir')

    // (d) nenhuma tarefa aparece duas vezes (a "ads" tem dois centros).
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['cel', 'ads', 'mala'], '"Celular", "Celular, Eletro", "Mala"')
    assert.equal(html.split('data-linha-tarefa="ads"').length - 1, 1)
    assert.match(semTags(html), /\b3 tarefas · 0 selecionadas\b/)

    // (e) o filtro Centro de custo: a tarefa aparece se tiver algum dos centros marcados.
    s.deptosDesmarcados.value = ['eletro', 'mala']
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['cel', 'ads'], 'só Celular: a "ads" (Celular e Eletro) aparece')
    s.deptosDesmarcados.value = ['celular', 'mala']
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['ads'], 'só Eletro: também')
    s.deptosDesmarcados.value = ['celular', 'eletro']
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['mala'])
    s.deptosDesmarcados.value = []
    s.busca.value = 'eletro'
    assert.deepEqual(s.tarefasVisiveis.value.map((t) => t.id), ['ads'], 'a busca acha por qualquer centro da tarefa')
    s.busca.value = ''

    // (g) Excel: a coluna Centro de custo com os nomes separados por vírgula.
    assert.deepEqual(s.linhasExcel().slice(0, 3).map((l) => l.slice(0, 4)), [
      ['Centro de custo', 'Plataforma', 'Conta', 'Tarefa'],
      ['Celular', 'Amazon', 'Todas (5)', 'Conferir preços'],
      ['Celular, Eletro', 'Todas (4)', 'Todas (60)', 'ads'],
    ])

    // Quem não é administrador lê os nomes com vírgula.
    {
      const m = await carga([ADS({ segment_id: 'seg-cel', segment_ids: ['seg-cel', 'seg-ele'], contas: [...C_CEL, ...C_ELE] })], { admin: false })
      const h = await render(m.s)
      assert.match(linhaHtml(h, 'ads'), /<div title="Celular, Eletro" data-leitura="departamento">Celular, Eletro<\/div>/)
      assert.deepEqual(textosDasCelulas(h, 'ads').slice(0, 3), [['departamento', 'Celular, Eletro'], ['plataforma', 'Todas (4)'], ['conta', 'Todas (60)']])
      assert.doesNotMatch(h, /data-menu-celula/)
    }

    // (c) desmarcar o Celular: as contas dele saem antes de gravar e volta a "Todas (30)".
    s.alternarCentro(linha('ads'), 'celular')
    await settle()
    assert.deepEqual(calls[0].opts.body, { segment_ids: ['seg-ele'] }, 'o Eletro tem as 4 plataformas: elas ficam')
    assert.equal(s.tarefas.value.find((t) => t.id === 'ads').contas.length, 30)
    html = await render(s)
    assert.deepEqual(textosDasCelulas(html, 'ads').slice(0, 3), [['departamento', 'Eletro'], ['plataforma', 'Todas (4)'], ['conta', 'Todas (30)']])
    assert.doesNotMatch(menuDaLinha(html, 'ads', 'contas'), /data-grupo-contas/, 'com um centro, sem título')
    calls[0].resolve(ADS())
    await settle()
    calls.length = 0

    // Item 4: desmarcar um centro tira as plataformas que só existiam nele (a Magalu da Mala) e
    // as contas dele; a Amazon fica (o Eletro também tem).
    {
      const MIX = () => tarefa({
        id: 'mix', segment_id: 'seg-ele', segment_ids: ['seg-ele', 'seg-mala'], plataformas: ['amazon', 'magalu', 'tiktok'],
        contas: [C_MALA[0], C_MALA[1], C_ELE.find((c) => c.id === 'ele-tiktok-tt01'), C_ELE.find((c) => c.id === 'ele-amazon-kia')], tarefa: 'mix',
      })
      const m = await carga([MIX()])
      const l = () => m.s.linhas.value.find((x) => x.id === 'mix')
      assert.deepEqual(l().deptos, ['eletro', 'mala'])
      assert.deepEqual(m.s.gruposDeContas(l()).map((g) => [g.titulo, g.contas.length]), [['Eletro', 13], ['Mala', 2]],
        'Eletro: Amazon 5 + TikTok 8; Mala: Amazon e Magalu')
      m.s.alternarCentro(l(), 'mala')
      await settle()
      assert.deepEqual(m.calls[0].opts.body, { segment_ids: ['seg-ele'], plataformas: ['amazon', 'tiktok'] })
      const t = m.s.tarefas.value[0]
      assert.deepEqual([t.plataformas, t.contas.map((c) => c.id)], [['amazon', 'tiktok'], ['ele-tiktok-tt01', 'ele-amazon-kia']])
      // Na tarefa nova, o mesmo (sem gravar).
      m.calls[0].resolve({ ...MIX(), segment_ids: ['seg-ele'], plataformas: ['amazon', 'tiktok'], contas: t.contas })
      await settle()
      m.calls.length = 0
      m.s.abrirNova()
      const n = () => m.s.linhas.value[0]
      m.s.marcarCentros(n(), true)
      assert.deepEqual(m.s.nova.deptos, ['celular', 'eletro', 'mala'])
      m.s.marcarPlataformas(n(), true)
      assert.deepEqual(m.s.nova.plataformas, ['amazon', 'magalu', 'mercadolivre', 'shopee', 'tiktok'])
      m.s.marcarContas(n(), true)
      assert.equal(m.s.nova.conta_ids.length, 62)
      m.s.alternarCentro(n(), 'mala')
      assert.deepEqual([m.s.nova.deptos, m.s.nova.plataformas, m.s.nova.conta_ids.length], [['celular', 'eletro'], ['amazon', 'mercadolivre', 'shopee', 'tiktok'], 60])
      assert.equal(m.calls.length, 0, 'a nova não grava antes do ✓')
      m.s.marcarCentros(n(), false)
      assert.deepEqual([m.s.nova.deptos, m.s.nova.plataformas, m.s.nova.conta_ids], [[], [], []], 'Limpar na nova: nada fica')
      assert.equal(m.s.novaCompleta.value, false, 'pelo menos um centro para gravar')
    }

    // Pelo menos um: na gravada, o último centro não sai (a caixa fica marcada) e aparece a frase
    // do servidor; nada grava. Marcar outro grava e tira a frase.
    {
      const ev = { target: { checked: false } }
      s.alternarCentro(linha('cel'), 'celular', ev)
      assert.equal(ev.target.checked, true)
      s.marcarCentros(linha('cel'), false)
      await settle()
      assert.equal(calls.length, 0)
      assert.equal(s.erro.value, 'Escolha pelo menos um centro de custo.')
      assert.deepEqual(linha('cel').deptos, ['celular'])
      // A "cel" tem Contas "Todas (5)" (as 5 da Amazon do Celular): a Poofy da Amazon da Mala entra.
      s.alternarCentro(linha('cel'), 'mala')
      await settle()
      assert.deepEqual(calls[0].opts.body, { segment_ids: ['seg-cel', 'seg-mala'], conta_ids: [...C_CEL.slice(0, 5).map((c) => c.id), 'x-poofy'] })
      assert.equal(s.erro.value, '')
      const CEL_MALA = [...C_CEL.slice(0, 5), C_MALA[0]]
      calls[0].resolve(tarefa({ ...CEL(), segment_ids: ['seg-cel', 'seg-mala'], contas: CEL_MALA }))
      await settle()
      calls.length = 0
      assert.deepEqual(textosDasCelulas(await render(s), 'cel').slice(0, 3), [['departamento', 'Celular, Mala'], ['plataforma', 'Amazon'], ['conta', 'Todas (6)']])
      // Marcar todas: os três, A–Z; as 5 da Amazon do Eletro entram. A Plataforma era só a Amazon
      // (não "Todas"): fica só ela.
      s.marcarCentros(linha('cel'), true)
      await settle()
      assert.deepEqual(Object.keys(calls[0].opts.body), ['segment_ids', 'conta_ids'])
      assert.deepEqual(calls[0].opts.body.segment_ids, ['seg-cel', 'seg-ele', 'seg-mala'])
      assert.deepEqual(calls[0].opts.body.conta_ids.slice().sort(), [...CEL_MALA, ...C_ELE.slice(0, 5)].map((c) => c.id).sort())
      calls[0].resolve(tarefa({ ...CEL(), segment_ids: ['seg-cel', 'seg-ele', 'seg-mala'], contas: [...CEL_MALA, ...C_ELE.slice(0, 5)] }))
      await settle()
      calls.length = 0
      assert.equal(linha('cel').deptos.join(), 'celular,eletro,mala')
      assert.deepEqual(textosDasCelulas(await render(s), 'cel').slice(0, 3), [['departamento', 'Celular, Eletro, Mala'], ['plataforma', 'Amazon'], ['conta', 'Todas (11)']])
    }

    // Revisão (05/12/2026): escolha parcial de contas fica como está ao marcar outro centro (as
    // contas do centro novo a pessoa marca no menu, no grupo dele); a Plataforma "Todas" ganha as
    // plataformas do centro novo (a Magalu da Mala) e a Contas "Todas", as contas dele.
    {
      const PARCIAL = () => tarefa({
        id: 'parcial', segment_id: 'seg-ele', plataformas: ['amazon', 'tiktok'],
        contas: C_ELE.filter((c) => c.id === 'ele-amazon-atlas' || c.id === 'ele-amazon-kia'), tarefa: 'parcial',
      })
      const m = await carga([ADS(), PARCIAL()])
      const l = (id) => m.s.linhas.value.find((x) => x.id === id)
      let h = await render(m.s)
      assert.deepEqual(textosDasCelulas(h, 'parcial').slice(0, 3), [['departamento', 'Eletro'], ['plataforma', 'Amazon, TikTok'], ['conta', 'atlas, kia']])
      m.s.alternarCentro(l('parcial'), 'celular')
      await settle()
      assert.deepEqual(m.calls[0].opts.body, { segment_ids: ['seg-cel', 'seg-ele'] }, 'parcial: nem plataforma nem conta entram')
      assert.deepEqual(m.s.tarefas.value.find((t) => t.id === 'parcial').contas.map((c) => c.id), ['ele-amazon-atlas', 'ele-amazon-kia'])
      h = await render(m.s)
      assert.deepEqual(textosDasCelulas(h, 'parcial').slice(0, 3), [['departamento', 'Celular, Eletro'], ['plataforma', 'Amazon, TikTok'], ['conta', 'atlas, kia']])
      m.calls[0].resolve(PARCIAL())
      await settle()
      m.calls.length = 0

      // "ads" (Eletro, Todas (4), Todas (30)) + Mala: Todas (5) com a Magalu e Todas (32) com as 2 da Mala.
      m.s.alternarCentro(l('ads'), 'mala')
      await settle()
      const corpo = m.calls[0].opts.body
      assert.deepEqual([corpo.segment_ids, corpo.plataformas], [['seg-ele', 'seg-mala'], ['amazon', 'magalu', 'mercadolivre', 'shopee', 'tiktok']])
      assert.deepEqual(corpo.conta_ids.slice().sort(), [...C_ELE, ...C_MALA].map((c) => c.id).sort())
      h = await render(m.s)
      assert.deepEqual(textosDasCelulas(h, 'ads').slice(0, 3), [['departamento', 'Eletro, Mala'], ['plataforma', 'Todas (5)'], ['conta', 'Todas (32)']])
      m.calls[0].resolve(ADS({ segment_ids: ['seg-ele', 'seg-mala'], plataformas: corpo.plataformas, contas: [...C_ELE, ...C_MALA] }))
      await settle()
      m.calls.length = 0
      // Desmarcar a Mala: a Magalu e as contas dela saem (o servidor tira as contas sozinho).
      m.s.alternarCentro(l('ads'), 'mala')
      await settle()
      assert.deepEqual(m.calls[0].opts.body, { segment_ids: ['seg-ele'], plataformas: TODAS4 })
      h = await render(m.s)
      assert.deepEqual(textosDasCelulas(h, 'ads').slice(0, 3), [['departamento', 'Eletro'], ['plataforma', 'Todas (4)'], ['conta', 'Todas (30)']])
    }

    // Tarefa nova com dois centros: o POST leva os dois em segment_ids (A–Z), e as contas da soma.
    {
      const m = await carga()
      m.s.deptosDesmarcados.value = ['celular']
      m.s.abrirNova()
      assert.deepEqual(m.s.nova.deptos, [], 'dois centros no filtro: a pessoa escolhe')
      m.s.deptosDesmarcados.value = ['eletro', 'mala']
      m.s.fecharNova()
      m.s.abrirNova()
      // (6) com um só centro no filtro, nasce nele.
      assert.deepEqual(m.s.nova.deptos, ['celular'])
      const n = () => m.s.linhas.value[0]
      m.s.marcarPlataformas(n(), true)
      m.s.marcarContas(n(), true)
      let h = await render(m.s)
      assert.deepEqual(textosDasCelulas(h, 'nova').slice(0, 3), [['departamento', 'Celular'], ['plataforma', 'Todas (4)'], ['conta', 'Todas (30)']])
      // Revisão (05/12/2026): na nova também — marcar o Eletro com "Todas (30)" já dá "Todas (60)".
      m.s.alternarCentro(n(), 'eletro')
      assert.equal(m.s.nova.conta_ids.length, 60)
      h = await render(m.s)
      assert.deepEqual(textosDasCelulas(h, 'nova').slice(0, 3), [['departamento', 'Celular, Eletro'], ['plataforma', 'Todas (4)'], ['conta', 'Todas (60)']])
      assert.deepEqual(menuDaLinha(h, 'nova', 'contas').match(/data-grupo-contas="\w+"/g), ['data-grupo-contas="celular"', 'data-grupo-contas="eletro"'])
      m.s.nova.tarefa = 'ads'
      m.s.escolherVezes(n(), 1)
      m.s.escolherCobranca(n(), 'equipe')
      // O filtro só no Celular já mostra a nova (um dos centros dela está marcado): fica como está.
      const p = m.s.salvarNova()
      assert.deepEqual(m.calls[0].opts.body.segment_ids, ['seg-cel', 'seg-ele'])
      assert.equal(m.calls[0].opts.body.conta_ids.length, 60)
      assert.equal(m.calls[0].opts.body.segment_id, undefined, 'só segment_ids (a M-501)')
      m.calls[0].resolve(ADS({ id: 'nova-ads', segment_id: 'seg-cel', segment_ids: ['seg-cel', 'seg-ele'], contas: [...C_CEL, ...C_ELE] }))
      await p
      assert.deepEqual(m.s.deptosDesmarcados.value, ['eletro', 'mala'])
      assert.ok(m.s.tarefasVisiveis.value.some((t) => t.id === 'nova-ads'))
      // Todos os centros dela desmarcados no filtro: voltam a ficar marcados para ela aparecer.
      m.calls.length = 0
      m.s.deptosDesmarcados.value = []
      m.s.abrirNova()
      m.s.alternarCentro(m.s.linhas.value[0], 'eletro')
      m.s.alternarCentro(m.s.linhas.value[0], 'celular')
      assert.deepEqual(m.s.nova.deptos, ['celular', 'eletro'], 'A–Z, na ordem que for marcado')
      m.s.alternarPlataforma(m.s.linhas.value[0], 'amazon')
      m.s.alternarConta(m.s.linhas.value[0], 'ele-amazon-kia')
      m.s.nova.tarefa = 'outra'
      m.s.escolherVezes(m.s.linhas.value[0], 1)
      m.s.escolherCobranca(m.s.linhas.value[0], 'equipe')
      m.s.deptosDesmarcados.value = ['celular', 'eletro']
      const p2 = m.s.salvarNova()
      m.calls[0].resolve(ADS({ id: 'outra', segment_id: 'seg-cel', segment_ids: ['seg-cel', 'seg-ele'], plataformas: ['amazon'], contas: [C_ELE[1]] }))
      await p2
      assert.deepEqual(m.s.deptosDesmarcados.value, [])
      h = await render(m.s)
      assert.equal(h.split('data-linha-tarefa="outra"').length - 1, 1)
    }

    // Centro fora da tela (não está na barra): não aparece; a tarefa só com ele não entra (como
    // antes, quando a tela lia só os centros da barra). Servidor sem segment_ids: vale o segment_id.
    {
      const m = await carga([
        ADS({ id: 'fora', segment_id: 'seg-catalogo', segment_ids: ['seg-catalogo'], contas: [] }),
        ADS({ id: 'meio', segment_id: 'seg-catalogo', segment_ids: ['seg-catalogo', 'seg-mala'], contas: [] }),
        { ...CEL(), id: 'antiga', segment_ids: undefined },
      ])
      assert.deepEqual(m.s.tarefasVisiveis.value.map((t) => [t.id, m.s.centrosDaTarefa(t)]), [['antiga', ['celular']], ['meio', ['mala']]])
    }
  }

  // ------------------------------------------------ M-505: Observação = Cobrança + Informativo
  // Pedido do dono (05/12/2026, Prévia 98): "Eu posso ter cobrança para a plataforma informativo ao
  // Harry Potter", plataforma sem informativo e nem cobrança nem informativo. A M-504 (servidor)
  // aceita a cobrança "nenhuma" e o informativo_tipo/informativo_usuario_id.
  {
    const HP = { id: 'u-hp', nome: 'harry potter' }
    // Os usuários fora de ordem: o menu mostra A–Z.
    const OPC = { ...OPCOES, usuarios: [OPCOES.usuarios[3], OPCOES.usuarios[0], HP, OPCOES.usuarios[1], OPCOES.usuarios[2]] }
    const NOTA = 'Cobrança: quem faz ou cobra a tarefa (a plataforma faz sozinha; pelo Threema cobra o usuário). '
      + 'Informativo: quem só recebe o aviso pelo Threema, sem cobrança.'
    async function carga(lista, { admin = true, ls } = {}) {
      const m = montar({ admin, ls })
      m.mounted[0]()
      m.calls[0].resolve(lista)
      m.calls[1].resolve(admin ? OPC : { ...OPC, usuarios: [], equipes: [] })
      await settle()
      m.calls.length = 0
      return m
    }
    // As 9 tarefas de hoje (P-503): 8 cobradas pelo harry potter e 1 por Equipes, Informativo "nenhum".
    const HOJE = () => [
      ...Array.from({ length: 8 }, (_, i) => tarefa({
        id: `h${i + 1}`, tarefa: `Tarefa ${i + 1}`, cobranca_tipo: 'usuario', cobranca_usuario: HP,
      })),
      tarefa({ id: 'h9', tarefa: 'Tarefa 9', plataformas: ['shopee'], contas: [conta('s-kia')] }),
    ]
    const obs = (html, id) => textosDasCelulas(html, id).find(([c]) => c === 'cobranca')[1]
    const linhaObs = (html, id, qual) => desescapa(semTags(
      new RegExp(`<span class="block truncate" data-observacao="${qual}">([\\s\\S]*?)</span></span>`).exec(celulaHtml(html, id, 'cobranca'))[1]))

    // (a) cabeçalho e Layout dizem Observação; o Layout salvo antes (ordem e coluna escondida) fica igual.
    {
      const ORDEM = JSON.stringify(['departamento', 'plataforma', 'cobranca', 'conta', 'tarefa', 'frequencia'])
      const ls = armazenamento({ 'precos.tarefas.colunasOcultas': 'cobranca', 'precos.tarefas.colunasOrdem': ORDEM })
      const { s } = await carga(HOJE(), { ls })
      assert.deepEqual(s.COLUNAS.find((c) => c.chave === 'cobranca'), { chave: 'cobranca', rotulo: 'Observação' }, 'a chave continua cobranca')
      assert.deepEqual(s.colunasOcultas.value, ['cobranca'], 'escondida antes, escondida agora')
      assert.deepEqual(s.COLUNAS_LAYOUT.value.map((c) => [c.chave, c.rotulo]),
        [['plataforma', 'Plataforma'], ['cobranca', 'Observação'], ['conta', 'Conta'], ['tarefa', 'Tarefa'], ['frequencia', 'Frequência']], 'na ordem salva')
      let html = await render(s)
      assert.doesNotMatch(html.slice(html.indexOf('<thead'), html.indexOf('</thead>')), /Observação|Informativo|Cobrança/)
      const menu = html.slice(html.indexOf('data-menu-layout-tarefas'), html.lastIndexOf('<button', html.indexOf('data-acao="excel-tarefas"')))
      assert.equal(semTags(menu).replace(/^[^>]*> ?/, ''),
        'Marcar todas · Limpar · Ordem original Plataforma Filtrar Observação Filtrar Conta Filtrar Tarefa Filtrar Frequência Filtrar')
      assert.deepEqual(caixasDe(menu, 'data-campo')[1], ['layout-tarefas-cobranca', false])
      await settle()
      assert.equal(ls.store['precos.tarefas.colunasOcultas'], 'cobranca', 'nada regravado ao abrir')
      assert.equal(ls.store['precos.tarefas.colunasOrdem'], ORDEM)
      // Marcar de volta: Observação aparece onde estava (logo depois da Plataforma).
      s.colunasOcultas.value = s.alternarNaLista(s.colunasOcultas.value, 'cobranca')
      html = await render(s)
      const ths = [...html.slice(html.indexOf('<thead'), html.indexOf('</thead>')).matchAll(/<th class="([^"]*)" data-coluna="(\w+)"[^>]*>([^<]*)<\/th>/g)]
      // M-573: sem a lixeira no fim (a caixinha, na frente, tem aria-label e fica fora desta lista).
      assert.deepEqual(ths.map((m) => m[3]), ['Plataforma', 'Observação', 'Conta', 'Tarefa', 'Frequência'])
      // 190px, à esquerda (como a célula).
      assert.match(ths[1][1], /^h-6 px-2 py-0 align-middle text-left text-\[11px\] font-semibold leading-\[14px\] w-\[190px\] min-w-\[190px\] max-w-\[190px\]$/)
    }

    // (b) as 9 tarefas de hoje: "Cobrança: harry potter" ou "Cobrança: Equipes" e "Informativo: —".
    {
      const { s } = await carga(HOJE())
      const html = await render(s)
      for (let i = 1; i <= 8; i++) assert.equal(obs(html, `h${i}`), 'Cobrança: harry potter Informativo: —', `h${i}`)
      assert.equal(obs(html, 'h9'), 'Cobrança: Equipes Informativo: —')
      // Duas linhas sem quebrar (cada uma "block truncate"), 12px, à esquerda; o rótulo cinza e o valor preto.
      const td = celulaHtml(html, 'h1', 'cobranca')
      assert.match(td, /^<td class="px-2 py-1 text-xs text-left w-\[190px\] min-w-\[190px\] max-w-\[190px\] cursor-pointer" data-coluna="cobranca">/)
      const botao = /data-celula="cobranca">([\s\S]*?)<\/button>/.exec(td)[1]
      assert.equal(botao, '<span class="block truncate" data-observacao="cobranca"><span class="text-muted-foreground">Cobrança:</span> <span class="">harry potter</span></span>'
        + '<span class="block truncate" data-observacao="informativo"><span class="text-muted-foreground">Informativo:</span> <span>—</span></span>')
      assert.equal(linhaObs(html, 'h9', 'cobranca'), 'Cobrança: Equipes')
      assert.equal(linhaObs(html, 'h9', 'informativo'), 'Informativo: —')
      // Texto simples, sem seta: a caixinha só aparece no menu.
      assert.doesNotMatch(td.replace(/data-menu-celula[\s\S]*$/, ''), /data-icone=|<input/)
      // O menu: as tarefas de hoje com o usuário (ou Equipes) e o Informativo "Nenhum" marcados.
      const m = menuDaLinha(html, 'h1', 'cobranca')
      assert.deepEqual(caixasDe(m, 'data-cobranca'), [['nenhuma', false], ['plataforma', false], ['equipe', false]])
      assert.deepEqual(caixasDe(m, 'data-cobranca-usuario').filter(([, c]) => c).map(([v]) => v), ['u-hp'])
      assert.deepEqual(caixasDe(m, 'data-informativo'), [['nenhum', true], ['equipe', false]])
      assert.deepEqual(caixasDe(m, 'data-informativo-usuario').filter(([, c]) => c), [])
      // O servidor de antes (sem as chaves do Informativo): "Informativo: —", "Nenhum" marcado.
      const antiga = tarefa({ id: 'velha', tarefa: 'Velha' })
      delete antiga.informativo_tipo
      delete antiga.informativo_usuario_id
      delete antiga.informativo_usuario
      const v = await carga([antiga])
      const hv = await render(v.s)
      assert.equal(obs(hv, 'velha'), 'Cobrança: Equipes Informativo: —')
      assert.deepEqual(caixasDe(menuDaLinha(hv, 'velha', 'cobranca'), 'data-informativo'), [['nenhum', true], ['equipe', false]])
      assert.deepEqual(v.s.linhasExcel()[1].slice(-2), ['Equipes', '—'])
    }

    // O menu (256px, caixinha 16px na cor do tema): a nota no alto; COBRANÇA (Nenhuma, Plataforma,
    // "Pelo Threema", Equipes, usuários A–Z); traço; INFORMATIVO (Nenhum, "Pelo Threema", Equipes,
    // usuários A–Z); o rodapé das equipes.
    {
      const { s } = await carga(HOJE())
      assert.equal(s.NOTA_OBSERVACAO, NOTA)
      assert.deepEqual(s.usuariosAZ.value.map((u) => u.nome), ['harry potter', 'heisenberg', 'israel', 'londres', 'marrocos'])
      const html = await render(s)
      const m = menuDaLinha(html, 'h9', 'cobranca')
      assert.match(m, /class="z-\[70\] flex w-64 max-w-\[calc\(100vw-16px\)\] max-h-\[var\(--reka-popover-content-available-height\)\] flex-col overflow-y-auto rounded-lg border bg-background p-2 text-xs shadow-lg"/)
      const USUARIOS = 'harry potter heisenberg israel londres marrocos'
      assert.equal(desescapa(semTags(m)), `${NOTA} Cobrança Nenhuma Plataforma Pelo Threema Equipes ${USUARIOS} `
        + `Informativo Nenhum Pelo Threema Equipes ${USUARIOS} ${s.rodapeCobranca.value}`)
      assert.match(m, /<p class="shrink-0 px-1 pb-1 text-\[11px\] leading-snug text-muted-foreground" data-nota-cobranca>/, 'nota cinza no alto')
      // Títulos de grupo: 11px, negrito, cinza, maiúsculas (os do menu Contas da M-502).
      const grupos = [...m.matchAll(/<div class="([^"]*)" data-grupo-observacao="(\w+)">([^<]*)<\/div>/g)].map((x) => [x[2], x[3], x[1]])
      assert.deepEqual(grupos.map(([g, t]) => [g, t]), [['cobranca', 'Cobrança'], ['informativo', 'Informativo']])
      for (const [, , cls] of grupos) assert.equal(cls, 'flex h-6 items-center px-1 text-[11px] font-bold uppercase text-muted-foreground')
      // "Pelo Threema": subtítulo de 11px, cinza, sem maiúsculas e sem caixinha (um em cada bloco).
      const subs = [...m.matchAll(/<div class="([^"]*)">Pelo Threema<\/div>/g)].map((x) => x[1])
      assert.deepEqual(subs, ['flex h-6 items-center px-1 text-[11px] text-muted-foreground', 'flex h-6 items-center px-1 text-[11px] text-muted-foreground'])
      // O traço fino entre os blocos, antes do INFORMATIVO.
      assert.match(m.replace(/<!--[\s\S]*?-->/g, ''), /<div class="my-1 border-t"><\/div><div class="[^"]*" data-grupo-observacao="informativo">/)
      // Caixinhas e linhas iguais às dos outros menus.
      for (const c of [...m.matchAll(/<input type="checkbox" class="([^"]*)"/g)].map((x) => x[1])) assert.equal(c, 'size-4 shrink-0 accent-primary')
      for (const x of m.matchAll(/<label class="([^"]*)"/g)) assert.match(x[1], /^flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted\/50$/)
      assert.equal([...m.matchAll(/<input /g)].length, 3 + 5 + 2 + 5, 'COBRANÇA 3 + 5 usuários; INFORMATIVO 2 + 5 usuários')
      assert.deepEqual(caixasDe(m, 'data-cobranca-usuario').map(([v]) => v), ['u-hp', 'u-heis', 'u-isr', 'u-lon', 'u-mar'], 'A–Z')
      assert.deepEqual(caixasDe(m, 'data-informativo-usuario').map(([v]) => v), ['u-hp', 'u-heis', 'u-isr', 'u-lon', 'u-mar'], 'A–Z')
      // O rodapé das equipes continua, no fim.
      assert.match(m, /<p class="mt-1 shrink-0 border-t px-1 pt-1 text-\[11px\] leading-snug text-muted-foreground" data-rodape-cobranca>Pelo Threema vai uma cobrança dividida por equipe\./)
      // O template passa o evento a todas (sem ele, a marcada desmarcaria no clique).
      const tplT = descriptor.template.content
      for (const chamada of [
        "escolherCobranca(l, 'nenhuma', null, $event)", "escolherCobranca(l, 'plataforma', null, $event)",
        "escolherCobranca(l, 'equipe', null, $event)", "escolherCobranca(l, 'usuario', u, $event)",
        "escolherInformativo(l, 'nenhum', null, $event)", "escolherInformativo(l, 'equipe', null, $event)",
        "escolherInformativo(l, 'usuario', u, $event)",
      ]) assert.ok(tplT.includes(`@change="${chamada}"`), chamada)
      assert.doesNotMatch(tplT, /Quem vai cobrar/, 'a nota de antes saiu')
    }

    // Revisão (05/12/2026): o menu cabe na tela. Com os 10 usuários de hoje os dois blocos dão uns
    // 710px e o menu inteiro uns 880px; o reka-ui não empurra nem encolhe o menu na vertical (o
    // shift só corrige o lado, o size só grava a variável de altura livre). Com só max-h-[60vh] na
    // lista, numa tela de 1080p o menu tinha 685px e não cabia nem acima nem abaixo da maioria das
    // linhas: a nota e o começo da COBRANÇA (ou o fim do INFORMATIVO e o rodapé) ficavam fora da
    // tela, sem como rolar. Agora o menu é limitado pelo espaço livre do lado em que abre
    // (--reka-popover-content-available-height, como em store-info.vue): coluna flex, nota e rodapé
    // que não encolhem e só a lista dos dois blocos encolhe e rola (no mínimo 3 linhas de 24px; se
    // nem isso couber, o menu inteiro rola, nada fica escondido).
    {
      const DEZ = Array.from({ length: 10 }, (_, i) => ({ id: `u-${i}`, nome: `usuario ${String(i).padStart(2, '0')}` }))
      const m10 = montar()
      m10.mounted[0]()
      m10.calls[0].resolve(HOJE())
      m10.calls[1].resolve({ ...OPC, usuarios: DEZ })
      await settle()
      const html = (await render(m10.s)).replace(/<!--[\s\S]*?-->/g, '')
      const m = menuDaLinha(html, 'h1', 'cobranca')
      assert.equal([...m.matchAll(/<input /g)].length, 3 + 10 + 2 + 10, 'os 10 usuários nos dois blocos')
      // O menu: no máximo a altura livre do lado em que abriu; coluna flex; rola se nem a nota e o
      // rodapé couberem.
      const abertura = m.slice(0, m.indexOf('>') + 1)
      assert.match(abertura, /data-menu-celula="cobranca"/)
      const cls = /class="([^"]*)"/.exec(abertura)[1].split(' ')
      for (const c of ['flex', 'flex-col', 'max-h-[var(--reka-popover-content-available-height)]', 'overflow-y-auto', 'w-64']) {
        assert.ok(cls.includes(c), `menu com ${c}`)
      }
      // Filhos diretos do menu, nesta ordem: nota (não encolhe), lista dos dois blocos (encolhe e
      // rola, mínimo 72px, teto de 60vh), rodapé (não encolhe).
      const corpo = m.slice(m.indexOf('>') + 1)
      const nota = /^<p class="([^"]*)" data-nota-cobranca>/.exec(corpo)
      assert.ok(nota, 'a nota é o primeiro filho')
      assert.ok(nota[1].split(' ').includes('shrink-0'), 'a nota não encolhe')
      const lista = /<\/p><div class="([^"]*)" data-lista-observacao>/.exec(corpo)
      assert.ok(lista, 'a lista vem logo depois da nota')
      const cl = lista[1].split(' ')
      for (const c of ['min-h-[72px]', 'max-h-[60vh]', 'overflow-y-auto']) assert.ok(cl.includes(c), `lista com ${c}`)
      assert.ok(!cl.includes('shrink-0') && !cl.some((c) => /^h-|^flex-none$/.test(c)), 'a lista pode encolher')
      // Os dois blocos rolam juntos, dentro da lista.
      const dentro = corpo.slice(corpo.indexOf('data-lista-observacao'), corpo.indexOf('data-rodape-cobranca'))
      assert.match(dentro, /data-grupo-observacao="cobranca"[\s\S]*data-grupo-observacao="informativo"/)
      assert.equal([...dentro.matchAll(/<input /g)].length, 25, 'todas as caixinhas na lista que rola')
      const rodape = /<\/div><p class="([^"]*)" data-rodape-cobranca>/.exec(corpo)
      assert.ok(rodape, 'o rodapé vem logo depois da lista')
      assert.ok(rodape[1].split(' ').includes('shrink-0'), 'o rodapé não encolhe')
      // O menu abre embaixo e o reka-ui troca de lado quando falta espaço (nada de prender o lado).
      const tplT = descriptor.template.content
      const tagMenu = /<PopoverContent\s[^>]*data-menu-celula="cobranca"[^>]*>/.exec(tplT)[0]
      assert.match(tagMenu, /side="bottom"/)
      assert.doesNotMatch(tagMenu, /:avoid-collisions="false"|avoid-collisions="false"|prioritize-position/)
    }

    // (c) Plataforma + um usuário: grava (só o par do bloco mexido) e mostra as duas linhas.
    {
      const { s, calls, timers } = await carga(HOJE())
      const linha = () => s.linhas.value.find((l) => l.id === 'h1')
      const t = () => s.tarefas.value.find((x) => x.id === 'h1')
      s.escolherCobranca(linha(), 'plataforma')
      await settle()
      assert.equal(calls[0].url, '/api/pricing/tarefas/h1')
      assert.deepEqual(calls[0].opts, { method: 'PATCH', body: { cobranca_tipo: 'plataforma', cobranca_usuario_id: null } })
      calls[0].resolve(tarefa({ ...t(), cobranca_tipo: 'plataforma', cobranca_usuario: null }))
      await settle()
      assert.equal(s.estaVerde('h1', 'cobranca'), true, 'verde de "gravado"')
      timers.at(-1)()
      calls.length = 0
      s.escolherInformativo(linha(), 'usuario', HP)
      // Na tela na hora, antes da resposta.
      assert.equal(s.tituloObservacao(linha()), 'Cobrança: Plataforma\nInformativo: harry potter')
      await settle()
      assert.deepEqual(calls[0].opts, { method: 'PATCH', body: { informativo_tipo: 'usuario', informativo_usuario_id: 'u-hp' } },
        'só o par do Informativo; a Cobrança não vai')
      calls[0].resolve(tarefa({ ...t(), cobranca_tipo: 'plataforma', informativo_tipo: 'usuario', informativo_usuario_id: 'u-hp', informativo_usuario: HP }))
      await settle()
      assert.equal(s.estaVerde('h1', 'cobranca'), true)
      calls.length = 0
      let html = await render(s)
      assert.equal(obs(html, 'h1'), 'Cobrança: Plataforma Informativo: harry potter')
      assert.match(celulaHtml(html, 'h1', 'cobranca'), /title="Cobrança: Plataforma\nInformativo: harry potter"[^>]*data-celula="cobranca"/)
      let m = menuDaLinha(html, 'h1', 'cobranca')
      assert.deepEqual(caixasDe(m, 'data-cobranca'), [['nenhuma', false], ['plataforma', true], ['equipe', false]])
      assert.deepEqual(caixasDe(m, 'data-cobranca-usuario').filter(([, c]) => c), [], 'um por bloco: o harry potter saiu da Cobrança')
      assert.deepEqual(caixasDe(m, 'data-informativo'), [['nenhum', false], ['equipe', false]])
      assert.deepEqual(caixasDe(m, 'data-informativo-usuario').filter(([, c]) => c).map(([v]) => v), ['u-hp'])
      // Clicar na marcada não desmarca nem grava.
      const caixa = { checked: false }
      s.escolherInformativo(linha(), 'usuario', HP, { target: caixa })
      s.escolherCobranca(linha(), 'plataforma', null, { target: caixa })
      await settle()
      assert.equal(calls.length, 0)
      assert.equal(caixa.checked, true, 'a marcada não desmarca sozinha')
      // Marcar outro usuário troca o marcado.
      s.escolherInformativo(linha(), 'usuario', { id: 'u-isr', nome: 'israel' })
      await settle()
      assert.deepEqual(calls[0].opts.body, { informativo_tipo: 'usuario', informativo_usuario_id: 'u-isr' })
      calls[0].resolve(tarefa({ ...t(), informativo_tipo: 'usuario', informativo_usuario_id: 'u-isr', informativo_usuario: { id: 'u-isr', nome: 'israel' } }))
      await settle()
      calls.length = 0
      // Informativo às Equipes: o usuário vai vazio.
      s.escolherInformativo(linha(), 'equipe')
      await settle()
      assert.deepEqual(calls[0].opts.body, { informativo_tipo: 'equipe', informativo_usuario_id: null })
      calls[0].resolve(tarefa({ ...t(), informativo_tipo: 'equipe', informativo_usuario_id: null, informativo_usuario: null }))
      await settle()
      calls.length = 0
      html = await render(s)
      assert.equal(obs(html, 'h1'), 'Cobrança: Plataforma Informativo: Equipes')
      m = menuDaLinha(html, 'h1', 'cobranca')
      assert.deepEqual(caixasDe(m, 'data-informativo'), [['nenhum', false], ['equipe', true]])
      assert.deepEqual(caixasDe(m, 'data-informativo-usuario').filter(([, c]) => c), [])

      // (d) Plataforma + Nenhum: "Informativo: —".
      s.escolherInformativo(linha(), 'nenhum')
      await settle()
      assert.deepEqual(calls[0].opts.body, { informativo_tipo: 'nenhum', informativo_usuario_id: null })
      calls[0].resolve(tarefa({ ...t(), informativo_tipo: 'nenhum', informativo_usuario_id: null, informativo_usuario: null }))
      await settle()
      calls.length = 0
      html = await render(s)
      assert.equal(obs(html, 'h1'), 'Cobrança: Plataforma Informativo: —')
      assert.deepEqual(caixasDe(menuDaLinha(html, 'h1', 'cobranca'), 'data-informativo'), [['nenhum', true], ['equipe', false]])

      // (e) Nenhuma + Nenhum: "—" nas duas.
      s.escolherCobranca(linha(), 'nenhuma')
      await settle()
      assert.deepEqual(calls[0].opts.body, { cobranca_tipo: 'nenhuma', cobranca_usuario_id: null })
      calls[0].resolve(tarefa({ ...t(), cobranca_tipo: 'nenhuma', cobranca_usuario: null }))
      await settle()
      calls.length = 0
      html = await render(s)
      assert.equal(obs(html, 'h1'), 'Cobrança: — Informativo: —')
      m = menuDaLinha(html, 'h1', 'cobranca')
      assert.deepEqual(caixasDe(m, 'data-cobranca'), [['nenhuma', true], ['plataforma', false], ['equipe', false]])
      assert.deepEqual(caixasDe(m, 'data-informativo'), [['nenhum', true], ['equipe', false]])
      // Clicar de novo em Nenhuma ou Nenhum não grava.
      const caixa2 = { checked: false }
      s.escolherCobranca(linha(), 'nenhuma', null, { target: caixa2 })
      s.escolherInformativo(linha(), 'nenhum', null, { target: caixa2 })
      await settle()
      assert.equal(calls.length, 0)
      assert.equal(caixa2.checked, true)
      // As outras 8 tarefas não mudaram.
      html = await render(s)
      for (let i = 2; i <= 8; i++) assert.equal(obs(html, `h${i}`), 'Cobrança: harry potter Informativo: —')
      assert.equal(obs(html, 'h9'), 'Cobrança: Equipes Informativo: —')

      // Recusa do servidor: relê a lista (o valor antigo volta) e mostra a frase.
      s.escolherInformativo(linha(), 'usuario', { id: 'u-lon', nome: 'londres' })
      await settle()
      calls[0].reject({ data: { detail: 'O usuário do informativo precisa estar ativo e com Threema.' } })
      await settle()
      assert.equal(calls[1].url, '/api/pricing/tarefas?segment_id=seg-cel', 'relê')
      calls[1].resolve([tarefa({ ...t(), informativo_tipo: 'nenhum', informativo_usuario_id: null, informativo_usuario: null }), ...HOJE().slice(1)])
      calls[2].resolve(OPC)
      await settle()
      assert.equal(s.erro.value, 'O usuário do informativo precisa estar ativo e com Threema.')
      assert.equal(s.tarefas.value.find((x) => x.id === 'h1').informativo_tipo, 'nenhum', 'o valor antigo volta')
    }

    // Usuário apagado (tipo "usuario" sem usuário): "—" e nada marcado no bloco.
    {
      const apagada = tarefa({
        id: 'ap', tarefa: 'Apagado', cobranca_tipo: 'usuario', cobranca_usuario: null,
        informativo_tipo: 'usuario', informativo_usuario_id: null, informativo_usuario: null,
      })
      const { s, calls } = await carga([apagada])
      const html = await render(s)
      assert.equal(obs(html, 'ap'), 'Cobrança: — Informativo: —')
      const m = menuDaLinha(html, 'ap', 'cobranca')
      assert.ok(caixasDe(m, 'data-cobranca').concat(caixasDe(m, 'data-cobranca-usuario'), caixasDe(m, 'data-informativo'),
        caixasDe(m, 'data-informativo-usuario')).every(([, c]) => !c), 'nada marcado')
      assert.deepEqual(s.linhasExcel()[1].slice(-2), ['—', '—'])
      // Escolher um usuário grava (não é "o mesmo").
      s.escolherInformativo(s.linhas.value[0], 'usuario', HP)
      await settle()
      assert.deepEqual(calls[0].opts.body, { informativo_tipo: 'usuario', informativo_usuario_id: 'u-hp' })
    }

    // (f) tarefa nova: Cobrança obrigatória ("Nenhuma" vale); Informativo começa em "Nenhum".
    {
      const { s, calls, emitidos } = await carga(HOJE())
      s.abrirNova()
      const l0 = () => s.linhas.value[0]
      assert.equal(s.nova.informativo_tipo, 'nenhum')
      assert.equal(s.nova.informativo_usuario_id, null)
      let html = await render(s)
      assert.equal(obs(html, 'nova'), 'Cobrança: — escolha — Informativo: —')
      assert.match(celulaHtml(html, 'nova', 'cobranca'), /<span class="text-muted-foreground">Cobrança:<\/span> <span class="text-muted-foreground">— escolha —<\/span>/,
        '"— escolha —" cinza, como as outras células da nova')
      let m = menuDaLinha(html, 'nova', 'cobranca')
      assert.deepEqual(caixasDe(m, 'data-cobranca'), [['nenhuma', false], ['plataforma', false], ['equipe', false]], 'Cobrança sem escolha')
      assert.deepEqual(caixasDe(m, 'data-informativo'), [['nenhum', true], ['equipe', false]], 'Informativo "Nenhum"')
      s.alternarPlataforma(l0(), 'amazon')
      s.alternarConta(l0(), 'a-kia')
      s.nova.tarefa = 'Revisar fotos'
      s.escolherVezes(l0(), 1)
      assert.equal(s.novaCompleta.value, false, 'sem Cobrança não salva')
      s.escolherCobranca(l0(), 'nenhuma')
      assert.equal(s.novaCompleta.value, true, '"Nenhuma" vale')
      // Informativo a um usuário: precisa do usuário.
      s.escolherInformativo(l0(), 'usuario', null)
      assert.equal(s.novaCompleta.value, false, 'usuário do informativo sem escolher')
      s.escolherInformativo(l0(), 'usuario', HP)
      assert.equal(s.novaCompleta.value, true)
      html = await render(s)
      assert.equal(obs(html, 'nova'), 'Cobrança: — Informativo: harry potter')
      m = menuDaLinha(html, 'nova', 'cobranca')
      assert.deepEqual(caixasDe(m, 'data-cobranca'), [['nenhuma', true], ['plataforma', false], ['equipe', false]])
      assert.deepEqual(caixasDe(m, 'data-informativo-usuario').filter(([, c]) => c).map(([v]) => v), ['u-hp'])
      // A marcada não desmarca na nova também.
      const caixa = { checked: false }
      s.escolherInformativo(l0(), 'usuario', HP, { target: caixa })
      assert.equal(caixa.checked, true)
      assert.equal(calls.length, 0, 'nada grava antes do ✓')
      void s.salvarNova()
      assert.deepEqual(calls[0].opts, {
        method: 'POST',
        body: {
          segment_ids: ['seg-cel'], plataformas: ['amazon'], conta_ids: ['a-kia'], tarefa: 'Revisar fotos',
          vezes_por_dia: 1, fim_de_semana: false, cobranca_tipo: 'nenhuma', informativo_tipo: 'usuario', informativo_usuario_id: 'u-hp',
        },
      })
      calls[0].resolve(tarefa({ id: 'tn', contas: [conta('a-kia')], tarefa: 'Revisar fotos', cobranca_tipo: 'nenhuma', informativo_tipo: 'usuario', informativo_usuario_id: 'u-hp', informativo_usuario: HP }))
      await settle()
      assert.equal(s.novaAberta.value, false)
      assert.deepEqual(emitidos, ['mudou'])
      html = await render(s)
      assert.equal(obs(html, 'tn'), 'Cobrança: — Informativo: harry potter')
      calls.length = 0
      // Nenhuma + Nenhum (o Informativo nem mexido): grava "nenhum"; o usuário não vai.
      s.abrirNova()
      assert.equal(s.nova.informativo_tipo, 'nenhum', 'abrir de novo volta a "Nenhum"')
      s.alternarPlataforma(l0(), 'mercadolivre')
      s.marcarContas(l0(), true)
      s.nova.tarefa = 'Só registrar'
      s.escolherVezes(l0(), 2)
      s.escolherCobranca(l0(), 'nenhuma')
      void s.salvarNova()
      assert.deepEqual(calls[0].opts.body, {
        segment_ids: ['seg-cel'], plataformas: ['mercadolivre'], conta_ids: ['m-forpaper'], tarefa: 'Só registrar',
        vezes_por_dia: 2, fim_de_semana: false, cobranca_tipo: 'nenhuma', informativo_tipo: 'nenhum',
      })
      calls[0].resolve(tarefa({ id: 'tn2', plataformas: ['mercadolivre'], contas: [conta('m-forpaper')], tarefa: 'Só registrar', vezes_por_dia: 2, cobranca_tipo: 'nenhuma' }))
      await settle()
      html = await render(s)
      assert.equal(obs(html, 'tn2'), 'Cobrança: — Informativo: —')
    }

    // (g) Excel: "Cobrança" e "Informativo" no lugar da coluna Informativo, "—" quando vazio; as
    // duas saem só com Observação marcada no Layout.
    {
      const lista = [
        tarefa({ id: 'x1', tarefa: 'A', cobranca_tipo: 'plataforma', informativo_tipo: 'usuario', informativo_usuario_id: 'u-hp', informativo_usuario: HP }),
        tarefa({ id: 'x2', tarefa: 'B', cobranca_tipo: 'plataforma' }),
        tarefa({ id: 'x3', tarefa: 'C', cobranca_tipo: 'nenhuma' }),
        tarefa({ id: 'x4', tarefa: 'D', cobranca_tipo: 'usuario', cobranca_usuario: HP, informativo_tipo: 'equipe' }),
      ]
      const { s, planilhas } = await carga(lista)
      s.exportarExcel()
      assert.deepEqual(planilhas[0].linhas, [
        ['Plataforma', 'Conta', 'Tarefa', 'Frequência', 'Cobrança', 'Informativo'],
        ['Amazon', 'Todas (5)', 'A', '1x ao dia', 'Plataforma', 'harry potter'],
        ['Amazon', 'Todas (5)', 'B', '1x ao dia', 'Plataforma', '—'],
        ['Amazon', 'Todas (5)', 'C', '1x ao dia', '—', '—'],
        ['Amazon', 'Todas (5)', 'D', '1x ao dia', 'harry potter', 'Equipes'],
      ])
      s.colunasOcultas.value = ['cobranca']
      assert.deepEqual(s.linhasExcel()[0], ['Plataforma', 'Conta', 'Tarefa', 'Frequência'], 'Observação desmarcada: nenhuma das duas')
      assert.deepEqual(s.linhasExcel()[1], ['Amazon', 'Todas (5)', 'A', '1x ao dia'])
    }

    // Quem não é administrador lê as duas linhas (o nome do informativo vem com a tarefa).
    {
      const lista = [tarefa({ id: 'r1', cobranca_tipo: 'plataforma', informativo_tipo: 'usuario', informativo_usuario_id: 'u-hp', informativo_usuario: HP })]
      const { s } = await carga(lista, { admin: false })
      const html = (await render(s)).replace(/<!--[\s\S]*?-->/g, '')
      assert.doesNotMatch(html, /data-menu-celula/)
      assert.equal(obs(html, 'r1'), 'Cobrança: Plataforma Informativo: harry potter')
      assert.match(celulaHtml(html, 'r1', 'cobranca'), /<div title="Cobrança: Plataforma\nInformativo: harry potter" data-leitura="cobranca"><span class="block truncate" data-observacao="cobranca"><span class="text-muted-foreground">Cobrança:<\/span> <span>Plataforma<\/span><\/span>/)
    }

    // Textos.
    {
      const { s } = montar()
      assert.equal(s.textoCobranca('nenhuma', null), '—')
      assert.equal(s.textoCobranca('nenhuma', null, '— escolha —'), '—', '"Nenhuma" escolhida na nova também é "—"')
      assert.equal(s.textoCobranca('usuario', null), '—', 'usuário apagado')
      assert.equal(s.textoInformativo('nenhum', null), '—')
      assert.equal(s.textoInformativo(undefined, undefined), '—', 'servidor de antes')
      assert.equal(s.textoInformativo('equipe', null), 'Equipes')
      assert.equal(s.textoInformativo('usuario', HP), 'harry potter')
      assert.equal(s.textoInformativo('usuario', null), '—', 'usuário apagado')
    }
  }

  // M-718: o Gerente de outra área (o Estoque) lê e grava só a área dele, rodando a tela de verdade.
  {
    const m = montar({ area: 'estoque' })
    m.mounted[0]()
    assert.equal(m.calls[0].url, '/api/pricing/tarefas?segment_id=seg-cel&area=estoque')
    assert.equal(m.calls[1].url, '/api/pricing/tarefas/opcoes?segment_id=seg-cel&area=estoque')
    m.calls[0].resolve([])
    m.calls[1].resolve(OPCOES)
    await settle()
    m.calls.length = 0
    const { s, calls } = m
    s.abrirNova()
    const l = () => s.linhas.value[0]
    s.alternarPlataforma(l(), 'amazon')
    s.marcarContas(l(), true)
    s.nova.tarefa = 'Conferir o estoque'
    s.escolherVezes(l(), 1)
    s.escolherCobranca(l(), 'equipe')
    void s.salvarNova()
    assert.equal(calls[0].url, '/api/pricing/tarefas')
    assert.equal(calls[0].opts.body.area, 'estoque')
    // A Vendas (sem área) não manda o campo (o corpo de sempre, conferido acima).
  }

  // M-721 (10/12/2026): o "Filtrar" em cada linha do Layout ▾.
  {
    const lista = [
      T1(),
      { ...T2(), tarefa: 'Conferir preços\n1. Amazon\n2. Shopee' },
      { ...T3(), cobranca_tipo: 'nenhuma' },
    ]
    const ls = armazenamento({ 'precos.tarefas.colunasOcultas': 'frequencia,plataforma' })
    const m = await carregado({ ls }, lista)
    const { s } = m
    const ids = () => s.tarefasVisiveis.value.map((t) => t.id)
    const guardadoAntes = { ...ls.store }
    // A chave de antes continua valendo; a Plataforma agora também se esconde pelo Layout.
    assert.deepEqual(s.colunasOcultas.value, ['frequencia', 'plataforma'])
    assert.deepEqual(s.colunasNaTela.value.map((c) => c.chave), ['conta', 'tarefa', 'cobranca'])
    s.colunasOcultas.value = []
    // Os valores de cada coluna (A–Z, números em ordem, "—" no fim).
    const opcoes = (c) => s.opcoesDoFiltro.value[c].map((o) => o.rotulo)
    assert.deepEqual(opcoes('plataforma'), ['Amazon', 'ML', 'Shopee'])
    assert.deepEqual(opcoes('conta'), ['atlas', 'forpaper', 'kia', 'nexus', 'vortan', 'VR'])
    assert.deepEqual(opcoes('tarefa'), ['Ajustar estoque', 'Conferir preços', 'Corrigir os anúncios com pendência no DaVinci'], 'o título (1º item)')
    assert.deepEqual(opcoes('frequencia'), ['1x ao dia', '2x ao dia', '6x ao dia'])
    assert.deepEqual(opcoes('cobranca'), ['Equipes', 'heisenberg', '—'], 'quem está na Cobrança e no Informativo; "—" = as duas vazias')
    assert.deepEqual(lista.map((t) => s.valoresDaColuna('cobranca', t).map((v) => v.valor)), [['Equipes'], ['heisenberg'], ['—']])
    assert.equal(s.filtroLayoutLigado.value, false)
    // Tarefa: sai a desmarcada.
    s.marcarValorDoFiltro('tarefa', 'Conferir preços', false)
    assert.deepEqual(ids(), ['t1', 't3'])
    assert.equal(s.filtroColunaLigado('tarefa'), true)
    assert.equal(s.filtroLayoutLigado.value, true, 'o botão Layout fica cheio')
    s.marcarValorDoFiltro('tarefa', 'Conferir preços', true)
    assert.deepEqual(ids(), ['t1', 't2', 't3'])
    assert.equal(s.filtroLayoutLigado.value, false)
    // Frequência, com a busca de dentro da caixa: Limpar desmarca só os encontrados.
    s.alternarFiltroLayoutAberto('frequencia')
    s.buscaDoFiltro.value = '6X'
    assert.deepEqual(s.valoresNaCaixa('frequencia').map((o) => o.valor), ['6x ao dia'])
    s.marcarValoresDoFiltro('frequencia', false)
    assert.deepEqual(ids(), ['t1', 't2'])
    assert.deepEqual(s.filtrosColunas.value.frequencia, ['6x ao dia'])
    // Abrir outra caixa fecha a primeira e zera a busca; o filtro fica.
    s.alternarFiltroLayoutAberto('cobranca')
    assert.equal(s.filtroLayoutAberto.value, 'cobranca')
    assert.equal(s.buscaDoFiltro.value, '')
    assert.deepEqual(ids(), ['t1', 't2'])
    s.marcarValoresDoFiltro('frequencia', true)
    assert.deepEqual(ids(), ['t1', 't2', 't3'])
    // Observação (revisão): o "—" de uma metade vazia não conta; desmarcar "Equipes" tira o T1.
    s.marcarValorDoFiltro('cobranca', 'Equipes', false)
    assert.deepEqual(ids(), ['t2', 't3'])
    s.marcarValorDoFiltro('cobranca', '—', false)
    assert.deepEqual(ids(), ['t2'], 'o T3 não tem Cobrança nem Informativo')
    s.marcarValoresDoFiltro('cobranca', true)
    // A busca da caixa também filtra o "—" (o Limpar de uma busca não desmarca as vazias).
    assert.equal(s.filtroLayoutAberto.value, 'cobranca', 'a caixa da Observação ainda aberta')
    s.buscaDoFiltro.value = 'equip'
    assert.deepEqual(s.valoresNaCaixa('cobranca').map((o) => o.valor), ['Equipes'])
    s.marcarValoresDoFiltro('cobranca', false)
    assert.deepEqual(s.filtrosColunas.value.cobranca, ['Equipes'])
    s.marcarValoresDoFiltro('cobranca', true)
    s.alternarFiltroLayoutAberto('cobranca')
    assert.equal(s.filtroLayoutAberto.value, null)
    // Conta e Plataforma: o mesmo estado dos botões da barra.
    s.marcarValorDoFiltro('conta', 'forpaper', false)
    assert.deepEqual(s.nomesDesmarcados.value, ['forpaper'])
    assert.deepEqual(ids(), ['t1', 't2'])
    s.nomesDesmarcados.value = []
    assert.equal(s.valorDoFiltroMarcado('conta', 'forpaper'), true)
    s.plataformasDesmarcadas.value = ['amazon']
    assert.equal(s.valorDoFiltroMarcado('plataforma', 'amazon'), false, 'desmarcada no botão da barra')
    assert.equal(s.filtroColunaLigado('plataforma'), true)
    assert.deepEqual(ids(), ['t2', 't3'], 'o T2 tem Shopee')
    s.plataformasDesmarcadas.value = []
    // Valor que não existe mais não liga o filtro.
    s.filtrarColuna('tarefa', ['Sumiu'])
    assert.equal(s.filtroColunaLigado('tarefa'), false)
    assert.equal(s.filtroLayoutLigado.value, false)
    // O que vale com a coluna escondida e no Excel (só as linhas à vista).
    s.filtrarColuna('tarefa', ['Ajustar estoque'])
    s.colunasOcultas.value = ['tarefa']
    assert.deepEqual(ids(), ['t1', 't2'], 'filtra com a coluna escondida')
    assert.deepEqual(s.linhasExcel().map((l) => l[0]), ['Plataforma', 'Amazon', 'Amazon, Shopee'])
    // O menu: "Filtro ligado" na linha, o botão cheio e a caixa aberta com a busca e as caixinhas.
    s.colunasOcultas.value = []
    s.alternarFiltroLayoutAberto('tarefa')
    s.buscaDoFiltro.value = 'conf'
    const html = desescapa(await render(s))
    assert.match(html, /data-filtrar="tarefa"[^>]*>\s*Filtro ligado\s*</)
    assert.match(html, /data-filtrar="frequencia"[^>]*>\s*Filtrar\s*</)
    assert.match(html, /data-acao="layout-tarefas" data-filtro-ligado="1" title="Escolher as colunas e filtrar as linhas \(há filtro ligado\)"/)
    assert.equal((html.match(/data-caixa-filtro=/g) || []).length, 1, 'uma caixa aberta por vez')
    assert.match(html, /placeholder="Buscar..."[^>]*data-campo="busca-filtro-tarefa"/)
    assert.deepEqual([...html.matchAll(/data-opcao-filtro="tarefa:([^"]*)"/g)].map((x) => x[1]), ['Conferir preços'])
    assert.match(html, /data-acao="filtro-tarefa-marcar-todas"[^>]*>Marcar todas<[\s\S]*data-acao="filtro-tarefa-limpar"[^>]*>Limpar</)
    // Fechar o Layout fecha a caixa; o filtro não fica guardado (só as colunas, nas chaves de sempre).
    s.aoAbrirFecharLayout(false)
    assert.equal(s.filtroLayoutAberto.value, null)
    assert.equal(s.buscaDoFiltro.value, '')
    assert.deepEqual(Object.keys(ls.store).sort(), Object.keys(guardadoAntes).sort())
    assert.doesNotMatch(JSON.stringify(ls.store), /Ajustar|filtro/i)
    // Revisão: a tarefa nova aparece mesmo com o Filtrar do Layout desmarcando os valores dela (só os
    // valores dela voltam; o resto do filtro fica).
    s.filtrarColuna('tarefa', [])
    s.filtrarColuna('frequencia', ['1x ao dia', '6x ao dia'])
    s.filtrarColuna('cobranca', ['—', 'heisenberg'])
    assert.deepEqual(ids(), [])
    s.abrirNova()
    const l = () => s.linhas.value[0]
    s.alternarPlataforma(l(), 'amazon')
    s.marcarContas(l(), true)
    s.nova.tarefa = 'Nova'
    s.escolherVezes(l(), 1)
    s.escolherCobranca(l(), 'nenhuma')
    const salvando = s.salvarNova()
    const post = m.calls.find((c) => c.opts.method === 'POST')
    post.resolve(tarefa({ id: 't9', tarefa: 'Nova', cobranca_tipo: 'nenhuma' }))
    await salvando
    assert.deepEqual(ids(), ['t1', 't9'], 'o "1x ao dia" volta marcado (o T1 também é 1x ao dia)')
    assert.deepEqual(s.filtrosColunas.value.frequencia, ['6x ao dia'])
    assert.deepEqual(s.filtrosColunas.value.cobranca, ['heisenberg'])
    m.calls.length = 0

    // Trocar de departamento zera os filtros da coluna.
    m.props.segmentId = 'seg-mala'
    m.props.departamento = 'mala'
    await settle()
    assert.deepEqual(s.filtrosColunas.value, {})
    assert.equal(s.filtroLayoutAberto.value, null)
  }

  console.log('pricing-tarefas-sfc: ok')
}

run().catch((e) => {
  console.error(e)
  process.exit(1)
})
