// Run from apps/web: node tests/sync-logs-plataformas-m778.cjs
// M-778 (11/12/2026), item 4: Sync logs › filtro Plataforma segue o cadastro de Plataforma.
//  - Opções: "todas plataformas", bling (nome de hoje) e TODAS as do cadastro, na ordem do cadastro,
//    com o Nome. A lista não vem dos dados. O valor continua o código (?platform=ml).
//  - Coluna e detalhe: o Nome do cadastro; o bling e o código fora do cadastro, crus.
//  - Plataforma nova no cadastro aparece na hora no filtro.
// Monta a página real (jsdom) com o composable de verdade (composables/usePlataformas, base M-756).
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/sync-logs' })
for (const k of ['window', 'document', 'navigator', 'Node', 'Element', 'HTMLElement', 'SVGElement', 'Event', 'MouseEvent']) {
  Object.defineProperty(globalThis, k, { value: k === 'window' ? window : window[k], configurable: true, writable: true })
}
const ts = require('typescript'), Vue = require('vue'), { parse, compileScript } = require('vue/compiler-sfc')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icons = new Proxy({}, { get: (_, n) => ({ render: () => Vue.h('i', { 'data-icon': String(n) }) }) })

// o composable de verdade (sem $fetch: começa com a reserva das 11; o teste troca a lista)
const plat = { exports: {} }
new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.resolve(__dirname, '../composables/usePlataformas.ts'), 'utf8')))(
  (n) => (n === 'vue' ? Vue : require(n)), plat, plat.exports)

let chamadas = []
const LOGS = [
  { id: 'a', created_at: '2026-12-11T10:00:00Z', platform: 'ml', action: 'push_stock', status: 'ok', qty_before: 1, qty_after: 2 },
  { id: 'b', created_at: '2026-12-11T10:01:00Z', platform: 'bling', action: 'pull', status: 'ok', qty_before: null, qty_after: null },
  { id: 'c', created_at: '2026-12-11T10:02:00Z', platform: 'xyz', action: 'push_stock', status: 'fatal', qty_before: 0, qty_after: 0 },
  { id: 'd', created_at: '2026-12-11T10:03:00Z', platform: 'tiktok', action: 'push_stock', status: 'ok', qty_before: 3, qty_after: 3 },
]
function carregar() {
  const arq = path.resolve(__dirname, '../pages/sync-logs.vue')
  const { descriptor, errors } = parse(fs.readFileSync(arq, 'utf8'), { filename: arq })
  assert.deepEqual(errors, [])
  const source = compileScript(descriptor, { id: 'sync', inlineTemplate: true }).content
  const globals = {
    definePageMeta: () => {},
    useApi: () => ({
      api: async (url) => {
        chamadas.push(url)
        if (url.startsWith('/api/sync-logs/stats')) return { fatal: 1, ok: 3, retryable: 0, skipped: 0, requires_review: 0 }
        if (url.startsWith('/api/sync-logs?')) {
          const p = new URL(url, 'https://x').searchParams.get('platform')
          const items = LOGS.filter((l) => !p || l.platform === p)
          return { items, total: items.length }
        }
        throw Error(url)
      },
    }),
    useCan: () => Vue.computed(() => false),
  }
  const mod = { exports: {} }
  const req = (n) => (n === '~/composables/usePlataformas' ? plat.exports : n === 'lucide-vue-next' ? icons : n === 'vue' ? Vue : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(source))(req, mod, mod.exports, ...Object.values(globals))
  return mod.exports.default
}
const tick = async () => { for (let i = 0; i < 6; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const limpo = (s) => s.replace(/\s+/g, ' ').trim()

;(async () => {
  const Pagina = carregar()
  const el = document.createElement('div'); document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Pagina) })
  const caixa = { inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('div', slots.default?.()) }
  for (const c of ['PageHeader', 'Button', 'StatCard', 'Input']) app.component(c, caixa)
  const avisos = []; app.config.warnHandler = (m) => avisos.push(m)
  app.mount(el); await tick()

  const select = () => el.querySelectorAll('select')[0]
  const opcoes = () => [...select().options].map((o) => [o.value, limpo(o.textContent)])
  // 1) as 11 do cadastro de hoje (a reserva = o cadastro de hoje), na ordem dele, mais o bling
  assert.deepEqual(opcoes(), [
    ['', 'todas plataformas'], ['bling', 'bling'],
    ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
    ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site'],
  ], 'todas plataformas, bling e as 11 do cadastro com o Nome; o valor é o código')

  // 2) coluna: Nome do cadastro; bling e fora do cadastro crus
  const colunaPlataforma = () => [...el.querySelectorAll('tbody tr')].map((tr) => limpo(tr.querySelectorAll('td')[1]?.textContent || '')).filter(Boolean)
  assert.deepEqual(colunaPlataforma(), ['ML', 'bling', 'xyz', 'TikTok'])

  // 3) escolher ML filtra pelo código (?platform=ml) e traz os mesmos logs de antes
  chamadas = []
  select().value = 'ml'; select().dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  assert.ok(chamadas.some((u) => /^\/api\/sync-logs\?.*platform=ml(&|$)/.test(u)), chamadas.join(' | '))
  assert.deepEqual(colunaPlataforma(), ['ML'])

  // 4) o detalhe (clicar na linha) mostra o Nome
  el.querySelector('tbody tr').dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick()
  const detalhe = [...document.querySelectorAll('dt')].find((dt) => limpo(dt.textContent) === 'plataforma')
  assert.equal(limpo(detalhe.nextElementSibling.textContent), 'ML')

  // 5) renomear e incluir no cadastro: o filtro muda na hora (nome novo e a nova no lugar dela)
  plat.exports.aplicarPlataformas([
    { codigo: 'shopee', nome: 'Shopee', ordem: 1 }, { codigo: 'ml', nome: 'Mercado Livre', ordem: 2 }, { codigo: 'teste', nome: 'Plataforma Teste', ordem: 3 },
  ])
  await tick()
  assert.deepEqual(opcoes(), [['', 'todas plataformas'], ['bling', 'bling'], ['shopee', 'Shopee'], ['ml', 'Mercado Livre'], ['teste', 'Plataforma Teste']])
  assert.deepEqual(colunaPlataforma(), ['Mercado Livre'])

  assert.deepEqual(avisos, [])
  app.unmount(); el.remove()
  console.log('ok — sync-logs (M-778): filtro com o bling e as do cadastro (Nome, ordem, código no endereço), coluna e detalhe com o Nome, plataforma nova na hora')
})().catch((e) => { console.error(e); process.exit(1) })
