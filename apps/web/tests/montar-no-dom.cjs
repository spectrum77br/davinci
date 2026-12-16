// Monta uma tela ou peça DE VERDADE (o .vue inteiro, com o template dela) num DOM do jsdom, com o
// que o Nuxt daria pronto trocado por dublês. Para os testes da senha e da tela Entrar (M-948,
// M-950 e M-951). Sozinho não testa nada.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { JSDOM } = require('jsdom')

const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.exemplo/', pretendToBeVisual: true })
for (const k of ['window', 'document', 'Node', 'Element', 'HTMLElement', 'SVGElement', 'Event', 'KeyboardEvent', 'MouseEvent', 'HTMLInputElement']) {
  globalThis[k] = k === 'window' ? window : window[k]
}
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const raiz = path.resolve(__dirname, '..')
const ler = (rel) => fs.readFileSync(path.join(raiz, rel), 'utf8')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const requerer = require('./requerer-nuxt.cjs')((nome) => (nome === 'lucide-vue-next' ? icones : require(nome)))

const VUE_AUTO = ['ref', 'computed', 'reactive', 'watch', 'nextTick', 'onMounted', 'onBeforeUnmount', 'onUnmounted', 'onScopeDispose']

function componente(rel, globais) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: rel, inlineTemplate: true })
  // O Nuxt importa sozinho; quem já importa de 'vue' não recebe de novo (daria nome repetido).
  const importa = new Set([...s.content.matchAll(/import\s*\{([^}]*)\}\s*from\s*['"]vue['"]/g)].flatMap((m) => m[1].split(',').map((x) => x.trim().split(/\s+as\s+/).pop())))
  const todos = { ...Object.fromEntries(VUE_AUTO.filter((n) => !importa.has(n)).map((n) => [n, Vue[n]])), ...globais }
  const codigo = transpile(s.content.replaceAll('import.meta.client', 'true').replaceAll('import.meta.server', 'false'))
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(todos), codigo)(requerer, mod, mod.exports, ...Object.values(todos))
  return mod.exports.default
}

const esperar = async () => { for (let i = 0; i < 6; i++) await new Promise((r) => setTimeout(r, 0)) }

// O Button e o Input de components/ui, sem as classes.
const UI = {
  Button: { props: ['disabled'], setup: (p, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs, disabled: p.disabled }, slots.default?.()) },
  Input: {
    props: ['modelValue'],
    emits: ['update:modelValue'],
    setup: (p, { emit, attrs }) => () => Vue.h('input', { ...attrs, value: p.modelValue, onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
  ...Object.fromEntries(['Card', 'CardHeader', 'CardTitle', 'CardDescription', 'CardContent', 'ClientOnly'].map((n) => [n, { setup: (_, { slots }) => () => Vue.h('div', { 'data-ui': n }, slots.default?.()) }])),
  Label: { setup: (_, { slots, attrs }) => () => Vue.h('label', attrs, slots.default?.()) },
  LogoMark: { render: () => Vue.h('i', { 'data-icone': 'LogoMark' }) },
}

async function montar(rel, { globais = {}, props = {}, pecas = {} } = {}) {
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(componenteRaiz, props) })
  const componenteRaiz = componente(rel, globais)
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries({ ...UI, ...pecas })) app.component(n, typeof c === 'string' ? componente(c, globais) : c)
  app.mount(el)
  await esperar()
  const um = (s) => {
    const x = document.body.querySelector(s)
    assert.ok(x, `não achei ${s} na tela`)
    return x
  }
  return {
    el,
    um,
    tem: (s) => !!document.body.querySelector(s),
    texto: () => document.body.textContent.replace(/\s+/g, ' ').trim(),
    botao: (t) => [...document.body.querySelectorAll('button')].find((b) => b.textContent.trim() === t),
    // Digita como no navegador: o maxlength vale (o jsdom não corta sozinho).
    async digitar(s, v) {
      const campo = um(s)
      const max = campo.maxLength > 0 ? campo.maxLength : Infinity
      campo.value = String(v).slice(0, max)
      campo.dispatchEvent(new window.Event('input', { bubbles: true }))
      await esperar()
      return campo.value
    },
    async clicar(alvo) {
      const x = typeof alvo === 'string' ? um(alvo) : alvo
      assert.ok(x, 'botão que não existe')
      x.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }))
      await esperar()
    },
    async enviar(s = 'form') {
      um(s).dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))
      await esperar()
    },
    async tecla(alvo, key) {
      alvo.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }))
      await esperar()
    },
    desmontar() { app.unmount(); el.remove() },
  }
}

const recusa = (detail, status = 422) => Object.assign(new Error(`[${status}]`), { status, data: { detail } })

module.exports = { montar, componente, requerer, ler, recusa, esperar, Vue, window }
