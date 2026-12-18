// Run from apps/web: node tests/app-uranyx-fila-plataforma-m1092.cjs
// M-1092 (17/12/2026, Prévia 185 lote 2 parte 24): App Uranyx › Fila do SAC. A linha mostra
// "pedido <nº da plataforma>" (o DaVinci acrescenta pedido_plataforma no GET da fila, M-1077); sem
// ele, "pedido <nº de hoje>"; sem pedido nenhum, o trecho não aparece. Depois do Reenviar (a resposta
// do POST não traz o nº da plataforma), a linha continua com o nº da plataforma.
// DOM real (jsdom), a página e a lib de verdade, API de mentira; nenhum dado real.
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLOptionElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) globalThis[n] = n === 'window' ? window : window[n]
require('./requerer-til.cjs') // ~/lib/appUranyx de verdade
const ts = require('typescript'), Vue = require('vue'), { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } }).outputText
const icons = new Proxy({}, { get: (_, n) => ({ render: () => Vue.h('i', { 'data-icon': String(n) }) }) })

let fila = []
let reenviarResp = null
let chamadas = []
let toasts = []
const ARQ = path.resolve(__dirname, '../pages/app-uranyx/fila.vue')

function carregar() {
  const { descriptor, errors } = parse(fs.readFileSync(ARQ, 'utf8'), { filename: ARQ })
  assert.deepEqual(errors, [])
  assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename: ARQ, id: 'fila', compilerOptions: { isTS: true } }).errors, [])
  const source = compileScript(descriptor, { id: 'fila', inlineTemplate: true }).content
  const globals = {
    // auto-imports do Nuxt
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, onMounted: Vue.onMounted,
    definePageMeta: () => {},
    useToasts: () => ({ success: (t, l) => toasts.push(['success', t, l]), error: (t, l) => toasts.push(['error', t, l]) }),
  }
  const pecas = {
    'lucide-vue-next': icons,
    '~/components/ui/button': { Button: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { onClick: attrs.onClick }, slots.default?.()) } },
    '~/composables/useAppUranyx': {
      useAppUranyx: () => ({
        indisponivel: Vue.ref(null),
        chamar: async (caminho, opts = {}) => {
          chamadas.push([opts.method || 'GET', caminho])
          if (caminho === 'fila') return structuredClone(fila)
          if (/^fila\/[^/]+\/reenviar$/.test(caminho)) return structuredClone(reenviarResp)
          throw Error(caminho)
        },
      }),
    },
  }
  const mod = { exports: {} }
  const req = (n) => (n in pecas ? pecas[n] : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(source))(req, mod, mod.exports, ...Object.values(globals))
  return mod.exports.default
}

const tick = async () => { for (let i = 0; i < 6; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const limpo = (s) => s.replace(/\s+/g, ' ').trim()

async function montar() {
  chamadas = []
  toasts = []
  const Pagina = carregar()
  const el = document.createElement('div'); document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Pagina) })
  app.component('RouteTabs', { props: ['tabs', 'legado'], render: () => null })
  app.component('PageHeader', { props: ['title', 'description'], setup: (p, { slots }) => () => Vue.h('header', [Vue.h('h1', p.title), slots.actions?.()]) })
  app.component('AppUranyxIndisponivel', { render: () => null })
  app.component('NuxtLink', { props: ['to'], setup: (_, { slots }) => () => Vue.h('a', slots.default?.()) })
  const avisos = []; app.config.warnHandler = (m) => avisos.push(m)
  app.mount(el); await tick()
  const linhas = () => [...el.querySelectorAll('tbody tr')]
  const resumo = (i) => limpo(linhas()[i].querySelector('td .text-xs').textContent)
  const fim = () => { assert.deepEqual(avisos, []); app.unmount(); el.remove() }
  return { el, linhas, resumo, fim }
}

const item = (id, o = {}) => ({
  id, estado: 'falhou', protocolo: `P-${id}`, produto_nome: 'Celular X', categoria: 'celular', pedido_bling: null,
  usuario_id: null, conta_teste: false, tentativas: 2, proxima_tentativa_em: null, ultimo_erro: 'erro de teste',
  enviado_em: '2026-12-17T10:00:00Z', criado_em: '2026-12-17T10:00:00Z', atualizado_em: null, atrasado_24h: false, ...o,
})

;(async () => {
  fila = [
    item('f1', { pedido_bling: '314711', pedido_plataforma: '2612162AWPSD54', plataforma: 'shopee' }),
    item('f2', { pedido_bling: '313800', pedido_plataforma: null, plataforma: null }), // balcão
    item('f3', { pedido_bling: null, pedido_plataforma: null, plataforma: null }), // sem pedido
    item('f4', { pedido_bling: '314950' }), // servidor de antes da M-1077: sem os campos
  ]
  const t = await montar()
  assert.deepEqual(chamadas, [['GET', 'fila']])
  assert.match(t.resumo(0), /^Celular · pedido 2612162AWPSD54 · P-f1 · enviado /)
  assert.ok(!t.resumo(0).includes('314711'), 'o nº de hoje não aparece quando há o da plataforma')
  assert.match(t.resumo(1), /^Celular · pedido 313800 · P-f2 · enviado /, 'sem nº da plataforma: o nº de hoje')
  assert.match(t.resumo(2), /^Celular · P-f3 · enviado /, 'sem pedido: o trecho não aparece')
  assert.ok(!t.resumo(2).includes('pedido'))
  assert.match(t.resumo(3), /^Celular · pedido 314950 · P-f4 · enviado /, 'sem os campos novos: nada quebra')
  assert.ok(!/bling/i.test(t.el.textContent), 'nunca "Bling" na tela')

  // Reenviar: a resposta do POST não traz o nº da plataforma; a linha continua com ele
  reenviarResp = item('f1', { estado: 'na_fila', tentativas: 3, pedido_bling: '314711' })
  const botao = t.linhas()[0].querySelector('button')
  assert.equal(limpo(botao.textContent), 'Reenviar')
  botao.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick()
  assert.deepEqual(chamadas.at(-1), ['POST', 'fila/f1/reenviar'])
  assert.deepEqual(toasts, [['success', 'De volta à fila', 'Celular X: a próxima tentativa é agora.']])
  assert.match(t.resumo(0), /^Celular · pedido 2612162AWPSD54 · P-f1 · enviado /, 'depois do Reenviar, o nº da plataforma fica')
  assert.match(limpo(t.linhas()[0].textContent), /Na fila/, 'o resto da linha vem da resposta')
  assert.match(limpo(t.linhas()[0].textContent), /3 tentativas/)
  // o balcão reenviado continua com o nº de hoje
  reenviarResp = item('f2', { estado: 'na_fila', pedido_bling: '313800' })
  t.linhas()[1].querySelector('button').dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick()
  assert.match(t.resumo(1), /^Celular · pedido 313800 · P-f2 · enviado /)
  t.fim()
  console.log('ok — app-uranyx fila (M-1092): "pedido <nº da plataforma>" (sem ele, o nº de hoje; sem pedido, nada), mantém o nº da plataforma depois do Reenviar')
})().catch((e) => { console.error(e); process.exit(1) })
