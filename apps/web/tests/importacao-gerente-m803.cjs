// node tests/importacao-gerente-m803.cjs — M-803 (11/12/2026; regra do dono: o Gerente é a 1ª aba e
// é ela que abre; as demais da fileira em A–Z): Compras › linha de cima Gerente | Celular | Eletro |
// Lote | Mala. A página DE VERDADE (pages/importacao.vue) renderizada no servidor do Vue, com a API, a
// rota e o login dublês (o molde do importacao-m280). O que estas travas protegem:
//  - sem ?cat=, abre no Gerente para quem o vê (o administrador ou o ver de importacao) e nada do
//    departamento é lido (só o contador, como no Lote); quem não o vê abre no Celular, sem a aba;
//  - o Gerente é o GerenteArea area="compras", com a sub-aba do ?gerente= (o sino abre o Resumo), e a
//    linha de baixo some, como no Lote;
//  - sair do Gerente para um departamento relê o departamento (mesmo o mesmo de antes) e tira o
//    ?gerente=; o Lote desliga o Gerente; o Gerente desliga o Lote;
//  - a releitura de 60 s com o Gerente aberto: só o contador (como no Lote); trocar de aba no meio
//    descarta a leitura;
//  - CATEGORIAS continua só com os departamentos (nenhuma rota com categoria=gerente).
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem tem o ver de importacao não vê mais o Gerente e
// abre no departamento (o Celular), mesmo com ?cat=gerente.
// Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

// O DOM antes do Vue: o runtime-dom pega o `document` quando carrega.
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement',
  'HTMLAnchorElement', 'HTMLIFrameElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent',
  'FocusEvent', 'FormData', 'File', 'Blob', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
for (const n of ['getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) globalThis[n] = window[n].bind(window)
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')
const BlobNode = require('node:buffer').Blob

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function lib(rel, deps = {}) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, (n) => deps[n] || require(n))
  return mod.exports
}
const L = lib('../lib/importacaoLote.ts')
const F = lib('../lib/importacaoFiltros.ts')
const PLANILHA = lib('../lib/planilhaXlsx.ts')
const DATA = lib('../lib/date.ts')
const A = lib('../lib/importacaoAbaLote.ts', { './importacaoLote': L, './importacaoFiltros': F })
const HOJE = DATA.isoToday()
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': DATA,
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': lib('../lib/tituloLimpo.ts'),
  '~/lib/planilhaXlsx': PLANILHA,
  '~/lib/importacaoFiltros': F,
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem({ onMounted: Vue.onMounted, localStorage }), // M-473 e M-474
  '~/lib/importacaoLote': L,
  '~/lib/importacaoAbaLote': A,
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}
const icone = { render: () => Vue.h('i') }
// O Popover do reka-ui como dublê: o menu aparece no lugar (sempre aberto).
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const REKA = {
  PopoverRoot: passa,
  PopoverTrigger: passa,
  PopoverPortal: passa,
  PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', { ...attrs }, slots.default?.()) },
}
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await new Promise((r) => setTimeout(r, 0)) } }
const copia = (x) => JSON.parse(JSON.stringify(x))

const filename = path.resolve(__dirname, '../pages/importacao.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'importacao', inlineTemplate: false })
const tpl = compileTemplate({ source: descriptor.template.content, filename, id: 'importacao', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
assert.deepEqual(tpl.errors, [])
const render = {}
new Function('exports', 'require', transpile(tpl.code))(render, require)
const codigo = transpile(script.content).replace(/import\.meta\.client/g, 'false')
const SCRIPT = semComentario(descriptor.scriptSetup.content)
const AUTO = ['definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'useRouter', 'useToasts', 'onBeforeUnmount']
const VUE_DA_PAGINA = { ...Vue, onMounted: () => {} }
const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }
const COMPRADOR = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } }

async function abrirPagina({ query = {}, auth = ADMIN } = {}) {
  const chamadasPagina = []
  const trocas = []
  const rota = { query: { ...query } }
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    chamadasPagina.push(`${metodo} ${url}`)
    const r = url.split('?')[0]
    if (r === '/api/importacao/config') return { categoria: 'celular', tempo_reposicao: 30, tempo_estoque: 30 }
    if (r === '/api/importacao/products') return []
    if (r === '/api/importacao/lotes') return []
    if (r === '/api/importacao/resumo') return { items: [], total: 0 }
    if (r === '/api/importacao/categoria-counts') return { celular: 68, eletro: 19, mala: 371 }
    if (r === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 14 } }
    throw new Error(`API não esperada: ${metodo} ${url}`)
  }
  const valores = {
    definePageMeta: () => {},
    useApi: () => ({ api, url: (u) => u }),
    useAuthStore: () => auth,
    useRoute: () => rota,
    useRouter: () => ({ replace: async (r) => { trocas.push(copia(r.query)); rota.query = { ...r.query } } }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    onBeforeUnmount: () => {},
  }
  const requerer = (nome) => {
    if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
    if (nome === 'reka-ui') return REKA
    if (nome === 'vue') return VUE_DA_PAGINA
    return LIBS[nome] || require(nome)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...AUTO, codigo)(requerer, mod, mod.exports, ...AUTO.map((nm) => valores[nm]))
  const C = { ...mod.exports.default, render: render.render }
  const caixa = {}
  const vueAvisos = []
  const registrar = (app) => {
    app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
    app.component('CertificacoesPainel', { render: () => null })
    app.component('ImportacaoCaixas', { render: () => null })
    app.component('ImportacaoLotePainel', { render: () => null })
    app.component('ImportacaoLotes', { emits: ['total'], render: () => Vue.h('div', { 'data-aba-lote': '' }) })
    // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês.
    for (const n of ['ImportacaoCotacao', 'ImportacaoSimulador']) app.component(n, { render: () => null })
    app.component('GerenteArea', {
      props: ['area', 'aba'],
      emits: ['update:aba'],
      render() { return Vue.h('div', { 'data-gerente': '', 'data-area': this.area, 'data-sub': this.aba }) },
    })
    app.config.warnHandler = (m) => vueAvisos.push(m)
  }
  const app = Vue.createSSRApp({ ...C, async setup(p, ctx) { const s = await C.setup(p, ctx); caixa.estado = Vue.proxyRefs(s); return s } })
  registrar(app)
  const html = await renderToString(app)
  assert.deepEqual(vueAvisos, [])
  const deNovo = async () => {
    const app2 = Vue.createSSRApp({ ...C, setup: () => caixa.estado })
    registrar(app2)
    return new JSDOM(await renderToString(app2)).window.document
  }
  return { doc: new JSDOM(html).window.document, estado: caixa.estado, chamadasPagina, trocas, deNovo, rota }
}
const fileiras = (doc) => [...doc.querySelectorAll('.abas-padrao')]
const abas = (doc) => [...fileiras(doc)[0].children]
const acesas = (doc) => abas(doc).filter((b) => b.classList.contains('aba-ativa')).map(texto)

;(async () => {
  // ---------- sem ?cat=: o Gerente, para o administrador. M-823 (Eduardo 12/12/2026): o Gerente é só do
  // administrador (até aqui, também para quem tinha o ver de importacao — o comprador, logo abaixo).
  for (const [quem, auth] of [['administrador', ADMIN]]) {
    const { doc, estado, chamadasPagina, trocas } = await abrirPagina({ auth })
    assert.equal(estado.abaGerente, true, quem)
    assert.equal(estado.abaLote, false)
    assert.equal(estado.categoria, 'celular', 'o departamento de entrada continua o Celular (não é departamento)')
    assert.deepEqual(abas(doc).map(texto), ['Gerente', 'Celular', 'Eletro', 'Lote', 'Mala'])
    assert.deepEqual(abas(doc).map((b) => b.getAttribute('data-aba')), ['gerente', 'celular', 'eletro', 'lote', 'mala'])
    assert.deepEqual(acesas(doc), ['Gerente'])
    const g = doc.querySelector('[data-gerente]')
    assert.ok(g, 'o GerenteArea')
    assert.equal(g.getAttribute('data-area'), 'compras')
    assert.equal(g.getAttribute('data-sub'), 'tarefas')
    assert.equal(fileiras(doc).length, 1, 'a linha de baixo some, como no Lote')
    assert.equal(doc.querySelector('table'), null)
    assert.equal(doc.querySelector('[data-aba-lote]'), null)
    assert.deepEqual(chamadasPagina, ['GET /api/importacao/categoria-counts'], 'nada do departamento é lido')
    assert.deepEqual(trocas, [], 'abrir não reescreve o endereço')
  }
  console.log('PASS Compras: sem ?cat= abre no Gerente (o administrador); nada do departamento é lido')

  // ---------- quem não vê o Gerente: sem a aba, abre no Celular (a 1ª que pode ver). M-823 (Eduardo 12/12/2026): o
  // Gerente é só do administrador — o comprador (o ver de importacao) também, e o ?cat=gerente dele abre o departamento.
  for (const [quem, auth, query] of [
    ['sem permissão', { isAdmin: false, user: { role: 'user', permissions: {} } }, {}],
    ['comprador', COMPRADOR, {}],
    ['comprador com ?cat=gerente', COMPRADOR, { cat: 'gerente', gerente: 'resumo' }],
  ]) {
    const { doc, estado, chamadasPagina, trocas } = await abrirPagina({ auth, query })
    assert.equal(estado.abaGerente, false, quem)
    assert.deepEqual(abas(doc).map(texto), ['Celular', 'Eletro', 'Lote', 'Mala'], quem)
    assert.deepEqual(acesas(doc), ['Celular'], quem)
    assert.equal(estado.gerenteAba, 'tarefas', quem)
    assert.ok(chamadasPagina.includes('GET /api/importacao/products?categoria=celular'), quem)
    assert.equal(doc.querySelector('[data-gerente]'), null, quem)
    assert.equal(fileiras(doc).length, 2, `${quem}: a linha de baixo do departamento`)
    // O Gerente não abre nem pela função da aba (o link do sino com a página aberta).
    estado.abrirAbaGerente()
    await tick()
    assert.equal(estado.abaGerente, false, quem)
    assert.ok(!trocas.some((q) => q.cat === 'gerente'), `${quem}: o endereço não vai ao Gerente`)
  }
  console.log('PASS Compras: quem não vê o Gerente (M-823: todo não-administrador) abre no Celular, sem a aba, mesmo com ?cat=gerente')

  // ---------- links diretos: ?cat=gerente&gerente=resumo (o sino) e ?cat=eletro
  {
    const { doc, estado } = await abrirPagina({ query: { cat: 'gerente', gerente: 'resumo' } })
    assert.equal(estado.abaGerente, true)
    assert.equal(doc.querySelector('[data-gerente]').getAttribute('data-sub'), 'resumo')
    const e = await abrirPagina({ query: { cat: 'eletro' } })
    assert.equal(e.estado.abaGerente, false)
    assert.deepEqual(acesas(e.doc), ['Eletro'])
    assert.equal(fileiras(e.doc).length, 2, 'a linha de baixo do departamento')
    // O ?gerente= só vale com o Gerente aberto: num departamento é ignorado (a revisão achou).
    const c = await abrirPagina({ query: { cat: 'celular', gerente: 'resumo' } })
    assert.equal(c.estado.abaGerente, false)
    assert.equal(c.estado.gerenteAba, 'tarefas')
    const l = await abrirPagina({ query: { cat: 'lote' } })
    assert.equal(l.estado.abaGerente, false)
    assert.deepEqual(acesas(l.doc), ['Lote'])
    console.log('PASS Compras: links diretos (?cat=gerente&gerente=resumo, ?cat=eletro, ?cat=lote)')
  }

  // ---------- trocas: Gerente → Celular (o mesmo departamento é relido) → Gerente → Lote → Gerente → Mala
  {
    const { estado, chamadasPagina, trocas, deNovo } = await abrirPagina({ query: { gerente: 'resumo' } })
    assert.equal(estado.gerenteAba, 'resumo')
    // (A sub-aba indo ao endereço é um watch: no servidor do Vue ele não roda; conferido no fonte.)
    estado.gerenteAba = 'tarefas'
    // A releitura de 60 s com o Gerente aberto: só o contador.
    let n = chamadasPagina.length
    assert.deepEqual(estado.leiturasDaAba(), { counts: '/api/importacao/categoria-counts' })
    assert.equal(estado.motivoParaPular(), null)
    assert.equal(await estado.releituraAutomatica(), 'relida')
    assert.deepEqual(chamadasPagina.slice(n), ['GET /api/importacao/categoria-counts'])
    // Para o Celular (o mesmo departamento de entrada): sai do Gerente, lê o Celular, tira o ?gerente=.
    n = chamadasPagina.length
    estado.setCategoria('celular')
    await tick()
    assert.equal(estado.abaGerente, false)
    assert.deepEqual(trocas.at(-1), { cat: 'celular' })
    assert.ok(chamadasPagina.slice(n).includes('GET /api/importacao/products?categoria=celular'), 'o departamento é lido')
    let d = await deNovo()
    assert.deepEqual(acesas(d), ['Celular'])
    assert.equal(fileiras(d).length, 2)
    assert.equal(d.querySelector('[data-gerente]'), null)
    // De volta ao Gerente: ?cat=gerente com a sub-aba; o painel do lote da grade fecha.
    estado.painelLoteId = 'x'
    estado.abrirAbaGerente()
    await tick()
    assert.equal(estado.abaGerente, true)
    assert.equal(estado.painelLoteId, null)
    assert.deepEqual(trocas.at(-1), { cat: 'gerente', gerente: 'tarefas' })
    d = await deNovo()
    assert.deepEqual(acesas(d), ['Gerente'])
    // Gerente → Lote: o Gerente desliga e o ?gerente= sai.
    estado.abrirAbaLote()
    await tick()
    assert.equal(estado.abaGerente, false)
    assert.equal(estado.abaLote, true)
    assert.deepEqual(trocas.at(-1), { cat: 'lote' })
    d = await deNovo()
    assert.deepEqual(acesas(d), ['Lote'])
    // Lote → Gerente: o Lote desliga.
    estado.abrirAbaGerente()
    await tick()
    assert.equal(estado.abaLote, false)
    assert.equal(estado.abaGerente, true)
    // Gerente → Mala (outro departamento): muda a categoria; o watch(categoria) troca o endereço sem
    // o ?gerente= e lê a Mala (no servidor do Vue o watch não roda: conferido no fonte, abaixo).
    estado.setCategoria('mala')
    await tick()
    assert.equal(estado.abaGerente, false)
    assert.equal(estado.categoria, 'mala')
    assert.ok(chamadasPagina.every((c) => !/categoria=(gerente|lote)/.test(c)), 'nenhuma chamada com categoria=gerente')
    console.log('PASS Compras: Gerente ↔ departamentos ↔ Lote, o ?gerente= só no Gerente, releitura só do contador')
  }

  // ---------- a releitura que começou num departamento e terminou no Gerente é descartada
  {
    const { estado } = await abrirPagina({ query: { cat: 'celular' } })
    const lendo = estado.releituraAutomatica()
    estado.abrirAbaGerente()
    assert.equal(await lendo, 'descartada')
  }

  // ---------- fonte: CATEGORIAS só com os departamentos; o GerenteArea antes do <template v-else>
  {
    const blocoCat = SCRIPT.slice(SCRIPT.indexOf('const CATEGORIAS ='), SCRIPT.indexOf('], (c) => c.key)'))
    assert.doesNotMatch(blocoCat, /gerente|lote/i, 'Gerente e Lote não são departamentos')
    // M-984 (16/12/2026): a categoria de entrada é um departamento dos centros de custo da pessoa.
    assert.match(SCRIPT, /const categoria = ref<Categoria>\(categoriaDeEntrada\(route\.query\.cat\)\)/)
    assert.match(SCRIPT, /const minhas = CATEGORIAS_DA_PESSOA\.value\.map\(\(c\) => c\.key\)/)
    assert.match(SCRIPT, /watch\(categoria, \(c\) => \{\s*fecharPainelLote\(\)\s*zerarFiltros\(\)\s*void router\.replace\(\{ query: \{ \.\.\.semGerente\(route\.query\), cat: c \} \}\)\s*void loadAll\(\)/)
    assert.match(SCRIPT, /watch\(gerenteAba, \(g\) => \{\s*if \(abaGerente\.value && route\.query\.gerente !== g\) \{\s*void router\.replace\(\{ query: \{ \.\.\.route\.query, cat: 'gerente', gerente: g \} \}\)/)
    assert.match(SCRIPT, /function semGerente\(query: Record<string, any>\): Record<string, any> \{\s*const q = \{ \.\.\.query \}\s*delete q\.gerente\s*return q\s*\}/)
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, também o ver de importacao).
    assert.match(SCRIPT, /const veGerente = computed\(\(\) => auth\.isAdmin\)/)
    assert.doesNotMatch(SCRIPT, /permissions\?\.importacao\?\.view/)
    console.log('PASS Compras: CATEGORIAS só com os departamentos; quem vê o Gerente = só o administrador')
  }
  console.log('OK importacao-gerente-m803')
})().catch((e) => { console.error(e); process.exit(1) })
