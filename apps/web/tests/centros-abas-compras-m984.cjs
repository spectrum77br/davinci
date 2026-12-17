// node tests/centros-abas-compras-m984.cjs — M-984 (Prévia 173, Parte C3; 16/12/2026): a Compras
// mostra só as abas Celular/Eletro/Mala dos centros de custo da pessoa (o /me manda
// `centros_departamentos`; null = todas); o ?cat= de fora abre a 1ª permitida (o Celular, se ela o
// tem). O Lote fica (o servidor só devolve os lotes dela, M-982). A página DE VERDADE
// (pages/importacao.vue) renderizada no servidor do Vue, no molde do importacao-gerente-m803 (copiado
// de lá: a montagem e a API dublê). Só dados FALSOS.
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


const comCentros = (centros, permissions = { importacao: { view: true } }) => ({ isAdmin: false, user: { role: 'user', permissions, centros_departamentos: centros } })
const categoriasLidas = (chamadas) => [...new Set(chamadas.map((c) => /categoria=([^&]+)/.exec(c)?.[1]).filter(Boolean))]

;(async () => {
  // ── administrador e quem tem todos (null): como hoje
  {
    const { doc } = await abrirPagina({ query: { cat: 'celular' } })
    assert.deepEqual(abas(doc).map(texto), ['Gerente', 'Celular', 'Eletro', 'Lote', 'Mala'])
    for (const auth of [comCentros(null), COMPRADOR]) {
      const r = await abrirPagina({ auth })
      assert.deepEqual(abas(r.doc).map(texto), ['Celular', 'Eletro', 'Lote', 'Mala'])
      assert.deepEqual(acesas(r.doc), ['Celular'])
    }
  }
  console.log('PASS Compras: administrador e todos os centros como hoje')

  // ── a marrocos (só Mala): Lote | Mala; ?cat=celular e sem ?cat= abrem a Mala; só a Mala é lida
  for (const query of [{ cat: 'celular' }, {}, { cat: 'eletro' }, { cat: 'gerente' }]) {
    const { doc, estado, chamadasPagina } = await abrirPagina({ auth: comCentros(['mala']), query })
    assert.deepEqual(abas(doc).map(texto), ['Lote', 'Mala'], JSON.stringify(query))
    assert.deepEqual(acesas(doc), ['Mala'], JSON.stringify(query))
    assert.equal(estado.categoria, 'mala')
    assert.deepEqual(categoriasLidas(chamadasPagina), ['mala'], `${JSON.stringify(query)}: ${chamadasPagina}`)
  }
  // ?cat=lote: a aba Lote, com a Mala como departamento guardado.
  {
    const { doc, estado } = await abrirPagina({ auth: comCentros(['mala']), query: { cat: 'lote' } })
    assert.deepEqual(acesas(doc), ['Lote'])
    assert.equal(estado.categoria, 'mala')
  }
  console.log('PASS Compras: só Mala → Lote | Mala; o ?cat= de fora abre a Mala')

  // ── Celular + Eletro: sem a Mala; o ?cat=mala abre o Celular; a troca para o Eletro lê o Eletro
  {
    const { doc, estado, chamadasPagina } = await abrirPagina({ auth: comCentros(['celular', 'eletro']), query: { cat: 'mala' } })
    assert.deepEqual(abas(doc).map(texto), ['Celular', 'Eletro', 'Lote'])
    assert.deepEqual(acesas(doc), ['Celular'])
    assert.deepEqual(categoriasLidas(chamadasPagina), ['celular'])
    assert.equal(estado.CATEGORIAS_DA_PESSOA.map((c) => c.key).join(), 'celular,eletro')
  }
  // Só o Eletro: o ?cat=celular abre o Eletro.
  {
    const { doc } = await abrirPagina({ auth: comCentros(['eletro']), query: { cat: 'celular' } })
    assert.deepEqual([abas(doc).map(texto), acesas(doc)], [['Eletro', 'Lote'], ['Eletro']])
  }
  console.log('PASS Compras: Celular + Eletro e só Eletro')

  // ── nenhum departamento (só Insumos): só a aba Lote
  {
    const { doc } = await abrirPagina({ auth: comCentros([]), query: { cat: 'lote' } })
    assert.deepEqual(abas(doc).map(texto), ['Lote'])
  }
  console.log('PASS Compras: centro sem departamento (Insumos) só com o Lote')

  // ── M-984 (correção da revisão, 16/12/2026): só Insumos (o /me manda centros_departamentos = []) ou um
  // centro cuja raiz não é Celular/Eletro/Mala. Antes, sem ?cat= ou com ?cat= de fora, a tela caía no
  // Celular: as sub-abas Compras | Resumo | Cotação | Frete e as leituras ?categoria=celular (403). Agora
  // abre direto a aba Lote, como o ?cat=lote: nada de departamento é montado nem lido.
  for (const [centros, query] of [
    [[], {}], [[], { cat: 'celular' }], [[], { cat: 'mala' }], [[], { cat: 'gerente' }], [[], { cat: 'lote' }],
    [['brinquedos'], { cat: 'eletro' }],
  ]) {
    const caso = `${JSON.stringify(centros)} ${JSON.stringify(query)}`
    const { doc, estado, chamadasPagina } = await abrirPagina({ auth: comCentros(centros), query })
    assert.deepEqual(abas(doc).map(texto), ['Lote'], caso)
    assert.deepEqual(acesas(doc), ['Lote'], caso)
    assert.equal(estado.abaLote, true, caso)
    assert.equal(estado.abaGerente, false, caso)
    assert.ok(doc.querySelector('[data-aba-lote]'), `${caso}: a aba Lote montada`)
    assert.equal(fileiras(doc).length, 1, `${caso}: sem as sub-abas Compras | Resumo | Cotação | Frete`)
    assert.equal(doc.querySelector('[data-gerente]'), null, caso)
    // Só o contador dos departamentos (sem ?categoria=); nada de config, products, lotes, resumo, cotação, frete.
    assert.deepEqual(categoriasLidas(chamadasPagina), [], `${caso}: ${chamadasPagina}`)
    assert.deepEqual(chamadasPagina, ['GET /api/importacao/categoria-counts'], caso)
    // A releitura de 60 s também: só o contador.
    assert.deepEqual(Object.values(estado.leiturasDaAba()), ['/api/importacao/categoria-counts'], caso)
  }
  console.log('PASS Compras: sem departamento → a aba Lote direto, sem ler nenhum departamento')
  console.log('centros-abas-compras-m984: ok')
})().catch((e) => { console.error(e); process.exit(1) })
