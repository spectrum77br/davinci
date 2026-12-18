// Run from apps/web: node tests/margem-audit-plataforma-m1091.cjs
// M-1091 (17/12/2026, Prévia 185 lote 2 parte 23): Auditoria de pedidos (/margem-audit, só o dono).
// A coluna Pedido mostra o símbolo da plataforma + o nº do pedido NA PLATAFORMA (o servidor manda
// pedido_plataforma e plataforma desde a M-1076); sem ele (balcão/interno, pedido fora do espelho),
// o nº que o pedido já tem, sem símbolo. O campo de busca pede o nº da plataforma e manda o digitado
// em ?pedido_bling= como hoje (o servidor acha pelos dois números). O título "Pedido" fica.
// DOM real (jsdom), a página e o PlataformaSimbolo de verdade, API de mentira; nenhum dado real.
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLOptionElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) globalThis[n] = n === 'window' ? window : window[n]
require('./requerer-til.cjs') // ~/composables/usePlataformas de verdade (a reserva: ML, Shopee…)
const ts = require('typescript'), Vue = require('vue'), { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } }).outputText
const icons = new Proxy({}, { get: (_, n) => ({ render: () => Vue.h('i', { 'data-icon': String(n) }) }) })

function sfc(rel, globals = {}) {
  const arq = path.resolve(__dirname, '..', rel)
  const { descriptor, errors } = parse(fs.readFileSync(arq, 'utf8'), { filename: arq })
  assert.deepEqual(errors, [], `${rel}: parse`)
  assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename: arq, id: rel, compilerOptions: { isTS: true } }).errors, [], `${rel}: template`)
  const source = compileScript(descriptor, { id: rel, inlineTemplate: true }).content
  const mod = { exports: {} }
  const req = (n) => (n === 'lucide-vue-next' ? icons : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(source))(req, mod, mod.exports, ...Object.values(globals))
  return mod.exports.default
}

let resposta = { items: [], total: 0, limit: 50, offset: 0 }
let chamadas = []
const globals = {
  definePageMeta: () => {},
  useApi: () => ({ api: async (url) => { chamadas.push(url); return structuredClone(resposta) } }),
}

const tick = async () => { for (let i = 0; i < 6; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const limpo = (s) => s.replace(/\s+/g, ' ').trim()
// O texto da célula sem o desenho do símbolo (o <svg> leva <title> e a letra dentro).
const semSimbolo = (cel) => { const c = cel.cloneNode(true); c.querySelectorAll('[data-simbolo]').forEach((x) => x.remove()); return limpo(c.textContent) }

async function montar() {
  chamadas = []
  const Pagina = sfc('pages/margem-audit.vue', globals)
  const el = document.createElement('div'); document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Pagina) })
  app.component('PlataformaSimbolo', sfc('components/PlataformaSimbolo.vue'))
  app.component('AtendimentoIconePlataforma', sfc('components/AtendimentoIconePlataforma.vue'))
  app.component('PageHeader', { props: ['title', 'description'], setup: (p, { slots }) => () => Vue.h('header', [Vue.h('h1', p.title), slots.actions?.()]) })
  app.component('Button', { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { onClick: attrs.onClick, disabled: attrs.disabled }, slots.default?.()) })
  app.component('Input', {
    props: ['modelValue'], emits: ['update:modelValue'], inheritAttrs: false,
    setup: (p, { emit, attrs }) => () => Vue.h('input', { value: p.modelValue ?? '', placeholder: attrs.placeholder, onInput: (e) => emit('update:modelValue', e.target.value), onKeyup: attrs.onKeyup }),
  })
  const avisos = []; app.config.warnHandler = (m) => avisos.push(m)
  app.mount(el); await tick()
  const linhas = () => [...el.querySelectorAll('tbody tr')]
  const celula = (i) => linhas()[i].querySelector('td[data-col="pedido"]')
  const fim = () => { assert.deepEqual(avisos, []); app.unmount(); el.remove() }
  return { el, linhas, celula, fim }
}

const reg = (id, o) => ({
  id, created_at: '2026-12-17T10:00:00Z', acao: 'situacao', pedido_bling: '314711', bling_id: null, sku: 'dg1021.pi',
  valor_antigo: 'Em aberto', valor_novo: 'Em andamento', origem: 'margens', mudado_por: null, mudado_por_nome: null,
  pedido_plataforma: null, plataforma: null, ...o,
})

;(async () => {
  resposta = {
    items: [
      reg('a1', { pedido_plataforma: '2612162AWPSD54', plataforma: 'shopee' }),
      reg('a2', { pedido_bling: '313800' }), // balcão: sem nº da plataforma
      reg('a3', { pedido_bling: '314800', pedido_plataforma: 'MLB2000012345', plataforma: 'mercadolivre' }), // a tela normaliza
      reg('a4', { pedido_bling: '314900', pedido_plataforma: '9988776655', plataforma: null }), // loja sem cadastro
      reg('a5', { pedido_bling: '314950', pedido_plataforma: undefined, plataforma: undefined }), // servidor de antes
    ],
    total: 5, limit: 50, offset: 0,
  }
  const t = await montar()
  assert.deepEqual(chamadas, ['/api/margem-audit?limit=50&offset=0'])
  assert.deepEqual([...t.el.querySelectorAll('thead th')].map((th) => th.textContent.trim()), ['Quando', 'Pedido', 'SKU', 'Ação', 'Valor', 'Origem', 'Quem'], 'o título "Pedido" fica')

  // Shopee: símbolo + nº da plataforma, nunca o nº de hoje
  const shopee = t.celula(0)
  assert.equal(semSimbolo(shopee), '2612162AWPSD54')
  assert.ok(!shopee.textContent.includes('314711'))
  const simbolo = shopee.querySelector('[data-simbolo]')
  assert.ok(simbolo, 'com o símbolo da plataforma')
  assert.equal(simbolo.getAttribute('aria-label'), 'Shopee')
  assert.equal(simbolo.getAttribute('width'), '14', 'tamanho 14')
  // balcão: o nº que o pedido já tem, sem símbolo
  assert.equal(semSimbolo(t.celula(1)), '313800')
  assert.equal(t.celula(1).querySelector('[data-simbolo]'), null)
  // "mercadolivre" vira o símbolo do ML
  assert.equal(semSimbolo(t.celula(2)), 'MLB2000012345')
  const ml = t.celula(2).querySelector('[data-simbolo]')
  assert.equal(ml.getAttribute('aria-label'), 'ML')
  // nº da plataforma sem a loja: o nº, sem símbolo
  assert.equal(semSimbolo(t.celula(3)), '9988776655')
  assert.equal(t.celula(3).querySelector('[data-simbolo]'), null)
  // servidor de antes (sem os campos): o nº de hoje
  assert.equal(semSimbolo(t.celula(4)), '314950')
  assert.ok(!/bling/i.test(t.el.textContent), 'nunca "Bling" na tela')
  assert.ok(!t.el.textContent.includes('314711'), 'o nº de hoje do pedido Shopee não aparece')

  // a busca pede o nº da plataforma e manda o digitado em ?pedido_bling= (o servidor acha pelos dois)
  const campo = t.el.querySelector('input[placeholder]')
  assert.equal(campo.getAttribute('placeholder'), 'nº do pedido na plataforma…')
  campo.value = '2612162AWPSD54'; campo.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()
  resposta = { items: [reg('a1', { pedido_plataforma: '2612162AWPSD54', plataforma: 'shopee' })], total: 1, limit: 50, offset: 0 }
  campo.dispatchEvent(new window.KeyboardEvent('keyup', { key: 'Enter', bubbles: true })); await tick()
  assert.equal(chamadas.at(-1), '/api/margem-audit?limit=50&offset=0&pedido_bling=2612162AWPSD54')
  assert.equal(t.linhas().length, 1)
  assert.equal(semSimbolo(t.celula(0)), '2612162AWPSD54')
  t.fim()
  console.log('ok — margem-audit (M-1091): coluna Pedido com símbolo + nº da plataforma (sem ele, o nº de hoje sem símbolo), "mercadolivre" = ML, busca pelo nº da plataforma em ?pedido_bling=')
})().catch((e) => { console.error(e); process.exit(1) })
