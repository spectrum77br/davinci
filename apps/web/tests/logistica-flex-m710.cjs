// Run from apps/web: node tests/logistica-flex-m710.cjs
// M-710 (10/12/2026, item 10): Logística › Flex sem a vista "Anúncios Flex" (components/LogisticaFlexAnuncios,
// a mesma lista com Aprovar) e sem o botão dela, com o número de esperando aprovação. O Flex de cada anúncio
// está em Estoque › Anúncios (colunas Estoque Flex e Flex). A vista Pedidos Flex da mesma aba e o resto da
// Logística ficam: a mesma lista (/api/logistica?envio=flex), o "Pedidos Flex N", o aviso dos pedidos sem
// peça e a barra de botões das outras abas.
//
// Monta a pages/logistica.vue DE VERDADE num DOM do jsdom (o mesmo jeito da logistica-casos-selecao-m580),
// aberta pelo link antigo `?tab=flex&sub=anuncios`, com um servidor dublê (nada de rede).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/logistica?tab=flex&sub=anuncios', pretendToBeVisual: true })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
const esperaDeVerdade = globalThis.setTimeout
globalThis.setTimeout = (fn, ms, ...a) => esperaDeVerdade(fn, ms >= 5000 ? 0 : ms, ...a)
// A atualização sozinha de 30 s não roda aqui.
globalThis.setInterval = () => 0
globalThis.clearInterval = () => {}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    libs.set(nome, exp)
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
  }
  return libs.get(nome)
}

let G = null
const AUTO = {
  definePageMeta: () => {},
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useToasts: () => ({ push() {}, success() {}, error() {}, warning() {}, info() {} }),
  useAuthStore: () => ({ user: G.user }),
  useCan: (r, a) => Vue.computed(() => G.user?.role === 'admin' || G.user?.permissions?.[r]?.[a] === true),
  useIsAdmin: () => Vue.computed(() => G.user?.role === 'admin'),
  useRoute: () => ({ query: G.query }),
  confirm: () => true,
}
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return { comp: mod.exports.default, fonte, descriptor }
}
const { comp: Pagina, fonte: fontePagina, descriptor: descPagina } = componente('../pages/logistica.vue')
const PECA = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((n) => [n, componente(`../components/${n}.vue`).comp]))
const nada = { inheritAttrs: false, render: () => null }
// O quadro dos pedidos sem peça vira uma marca (para ver que continua na aba).
const STUBS = {
  Button: { inheritAttrs: false, props: ['disabled'], setup: (p, { slots, attrs }) => () => Vue.h('button', { class: attrs.class, type: 'button', disabled: p.disabled, onClick: attrs.onClick }, slots.default?.()) },
  LogisticaFlexPedidosSemPeca: { inheritAttrs: false, props: ['pedidos'], setup: (p) => () => Vue.h('div', { 'data-quadro-sem-peca': String(p.pedidos?.length ?? 0) }) },
  ...PECA,
}
for (const nome of new Set([...descPagina.template.content.matchAll(/<([A-Z][A-Za-z0-9]+)/g)].map((m) => m[1]))) {
  if (!STUBS[nome] && nome !== 'Teleport' && nome !== 'Transition') STUBS[nome] = nada
}

const caso = (id, numero, o = {}) => ({
  id, data: '2026-12-09', pedido_bling: `B-${numero}`, pedido_marketplace: numero, plataforma: 'Mercado Livre', conta: 'atlas',
  produtos: [], meli_status: {}, status_plataforma: '', status_detalhe: [], rastreio: null, localizacao: null,
  divergencia: null, status_bling: 'Em aberto', chamado: null, chamado_auto_at: null, chamado_auto_erro: null,
  chamado_aba: null, observacao: null, acao_match: true, acao_status_id: null, acao_resumo: [], acao_monitorar: false,
  acao_resolvido: false, created_by: null, created_at: '2026-12-09T10:00:00Z', updated_at: '2026-12-09T10:00:00Z',
  envio_tipo: 'self_service', flex_saida: null, ...o,
})
function mundo() {
  const w = { user: { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} }, query: { tab: 'flex', sub: 'anuncios' }, chamadas: [] }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url])
    await new Promise((r) => esperaDeVerdade(r, 0))
    if (url === '/api/flex/acesso') return { cidade: 'São Bernardo do Campo', lote: 'sp' }
    if (url === '/api/logistica?envio=flex') return [caso('f1', 'MLB-F1'), caso('f2', 'SHP-F2', { plataforma: 'Shopee', conta: 'vortan' })]
    if (url === '/api/flex/pedidos?so_alerta=true&abertos=true') return [{ numero: 'B-MLB-F1', alerta: 'Sem peça em São Bernardo do Campo', lote: 'sp' }]
    if (url.startsWith('/api/flex/anuncios')) return { itens: [], resumo: { aguardando: 7 } }
    if (url === '/api/logistica/recarregar' && metodo === 'POST') return { enqueued: true, job_id: 'job-1' }
    if (url === '/api/logistica/recarregar/job-1') return { status: 'complete', resumo: null }
    if (url === '/api/logistica?plataforma=ml') return [caso('m1', 'MLB-1', { envio_tipo: null })]
    if (url === '/api/logistica/opcoes') return { field_order: [], field_labels: {}, field_options: {}, status_bling_options: ['Em aberto'] }
    if (url === '/api/logistica/17track/status') return { sem_quota: false }
    if (url.startsWith('/api/threema/envios/')) throw recusa(404, 'not_found')
    if (metodo === 'GET') return []
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}
const esperar = async () => {
  for (let i = 0; i < 15; i++) {
    await new Promise((r) => esperaDeVerdade(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  assert.equal(fs.existsSync(path.resolve(__dirname, '../components/LogisticaFlexAnuncios.vue')), false, 'o componente saiu')
  for (const resto of ['LogisticaFlexAnuncios', 'flexSub', 'flexAnuncios', 'flexAguardando', 'flex-acoes-topo', '/api/flex/anuncios', "'anuncios'", 'Anúncios Flex<', 'esperando sua aprovação']) {
    assert.ok(!fontePagina.replace(/\/\/.*$/gm, '').replace(/<!--[\s\S]*?-->/g, '').includes(resto), `nada de ${resto} na página`)
  }
  for (const rel of fs.readdirSync(path.resolve(__dirname, '../components')).filter((n) => n.endsWith('.vue'))) {
    const src = ler(`../components/${rel}`).replace(/\/\/.*$/gm, '').replace(/<!--[\s\S]*?-->/g, '')
    assert.ok(!/<LogisticaFlexAnuncios\b/.test(src), `${rel} não usa a vista`)
  }

  // ---------------------------------------------------------------- a aba Flex pelo link antigo
  const w = mundo()
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  const info = console.info
  console.info = () => {}
  try {
    app.mount(el)
    await esperar()
  } finally {
    console.info = info
  }
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  // `&sub=anuncios` abre a aba Flex nos Pedidos Flex.
  const abaFlex = $$('button.border-b-2').find((b) => texto(b).startsWith('Flex'))
  assert.ok(abaFlex.classList.contains('border-primary'), 'a aba Flex aberta')
  assert.equal(texto(abaFlex), 'Flex 2')
  // Só o "Pedidos Flex N"; nada do "Anúncios Flex" nem do número de esperando aprovação.
  const grupo = $('[role="tablist"]')
  assert.deepEqual([...grupo.querySelectorAll('button')].map(texto), ['Pedidos Flex 2'])
  assert.equal(grupo.querySelector('button').getAttribute('aria-selected'), 'true')
  assert.doesNotMatch(texto(el), /Anúncios Flex|esperando sua aprovação|Aprovar/)
  assert.equal($('#flex-acoes-topo'), null)
  assert.ok(!$$('span').some((s) => s.classList.contains('bg-amber-400')), 'sem o número âmbar')
  // A lista dos pedidos Flex fica. (Aberta pelo link, a aba lê o aviso dos pedidos sem peça só na releitura
  // seguinte, como antes: o Atualizar.)
  assert.ok(w.chamadas.some(([, u]) => u === '/api/logistica?envio=flex'))
  const barraBotoes = () => [...$('.ml-auto.flex.flex-wrap').children].filter((b) => b.tagName === 'BUTTON')
  const antes = w.chamadas.length
  barraBotoes().find((b) => texto(b) === 'Atualizar').click()
  await esperar()
  const depois = w.chamadas.slice(antes).map(([, u]) => u)
  assert.ok(depois.includes('/api/logistica?envio=flex'))
  assert.ok(depois.includes('/api/flex/pedidos?so_alerta=true&abertos=true'))
  // A leitura dos anúncios Flex (o número de esperando aprovação) saiu.
  assert.ok(!w.chamadas.some(([, u]) => u.startsWith('/api/flex/anuncios')), 'ninguém lê /api/flex/anuncios')
  assert.ok(!$$('span').some((s) => s.classList.contains('bg-amber-400')), 'sem o número âmbar')
  assert.deepEqual([...$('[role="tablist"]').querySelectorAll('button')].map(texto), ['Pedidos Flex 2'])
  // Pedidos Flex como antes: o aviso dos pedidos sem peça, o quadro embaixo, a barra (a da aba Flex: o Atualizar
  // Tracken no lugar do Correios) e a lista.
  assert.ok($$('button').some((b) => texto(b) === '1 pedido(s) Flex sem peça em São Bernardo do Campo'))
  assert.equal($('[data-quadro-sem-peca]')?.getAttribute('data-quadro-sem-peca'), '1')
  const barraFlex = barraBotoes().map(texto)
  assert.deepEqual(barraFlex, ['Atualizar', 'Incluir', 'Atualizar Tracken', 'Excel', 'Informar'])
  const linhas = $$('table tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  assert.equal(linhas.length, 2)
  // Na aba Mercado Livre, a barra de sempre e sem o grupo do Flex; de volta ao Flex, nada lê /api/flex/anuncios.
  $$('button.border-b-2').find((b) => texto(b).startsWith('Mercado Livre')).click()
  await esperar()
  assert.equal($('[role="tablist"]'), null, 'o grupo do Flex só na aba Flex')
  assert.deepEqual(barraBotoes().map(texto), ['Atualizar', 'Incluir', 'Correios', 'Excel', 'Informar'])
  $$('button.border-b-2').find((b) => texto(b).startsWith('Flex')).click()
  await esperar()
  assert.deepEqual([...$('[role="tablist"]').querySelectorAll('button')].map(texto), ['Pedidos Flex 2'])
  assert.ok(!w.chamadas.some(([, u]) => u.startsWith('/api/flex/anuncios')))
  app.unmount()
  console.log('logistica-flex-m710: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
