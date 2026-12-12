// Run from apps/web: node tests/nf-faturamento-plataforma-m772.cjs
// M-772 (Prévia 144): NF › Faturamento segue Cadastros › Contas › Plataforma (M-756), na tela da M-807
// (barra da Pedidos, filtros de caixinha). O servidor manda, por linha, `plataforma_codigo` (a chave) e
// `plataforma` (o Nome do cadastro; fora dele, o initcap de antes). A tela de verdade (pages/nf-faturamento.vue
// + composables/usePlataformas.ts) num DOM do jsdom, com a API de mentira (nada real, nada gravado). Confere:
//  - o filtro Plataforma: só as das linhas, na ordem do cadastro (uma ordem que não é A–Z), as de fora no fim
//    em A–Z e o "—" por último; valor = código, texto = Nome (um Nome renomeado aparece);
//  - desmarcar uma plataforma esconde só as linhas daquele código (as do servidor e as que só a Notas fiscais
//    tem, pelo Dia do envio); Marcar todas volta;
//  - a coluna Plataforma mostra o Nome; o enviado que só a Notas fiscais tem (ela manda o código) ganha o Nome
//    do cadastro e, fora dele, o código com a 1ª maiúscula;
//  - servidor de antes (sem `plataforma_codigo`): o filtro continua pelo texto;
//  - o cadastro é lido uma vez e nada é gravado.
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLOptionElement', 'HTMLAnchorElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) globalThis[n] = n === 'window' ? window : window[n]
const ts = require('typescript'), Vue = require('vue'), { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icons = new Proxy({}, { get: (_, n) => ({ render: () => Vue.h('i', { 'data-icon': String(n) }) }) })
const { pecaDaOrdem } = require('./topo-cadastros.cjs')

window.HTMLAnchorElement.prototype.click = function () { baixados.push(this.download) }
URL.createObjectURL = () => 'blob:teste'
URL.revokeObjectURL = () => {}
globalThis.confirm = () => true
Object.defineProperty(globalThis, 'localStorage', { value: window.localStorage, configurable: true })

const ARQUIVO = path.resolve(__dirname, '../pages/nf-faturamento.vue')
const caixa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const xlsx = {}
new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/planilhaXlsx.ts'), 'utf8')))(xlsx, require)
let planilhas = []
let baixados = []
let hojeFalso = '2026-12-11'
const pecas = {
  'reka-ui': { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', attrs, slots.default?.()) } },
  '~/lib/planilhaXlsx': { ...xlsx, gerarXlsx: (linhas, aba) => { planilhas.push({ linhas, aba }); return xlsx.gerarXlsx(linhas, aba) } },
  '~/lib/date': {
    isoToday: () => hojeFalso,
    isoDateBrt: (d) => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d),
  },
  '~/lib/navGroups': { TABS_NF: [] },
  'lucide-vue-next': icons,
  '~/composables/usePlataformas': (() => {
    const m = {}
    new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../composables/usePlataformas.ts'), 'utf8')))(m, require)
    return m
  })(),
}

// ---------------------------------------------------------------- a API de mentira
let fat = []
let notas = []
let notasErro = null
let fatErro = null
let chamadas = []
let permissoes = { nf_faturamento: true, notas_fiscais: true }

function carregar() {
  const texto = fs.readFileSync(ARQUIVO, 'utf8')
  const { descriptor, errors } = parse(texto, { filename: ARQUIVO })
  assert.deepEqual(errors, [])
  assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename: ARQUIVO, id: 'nff', compilerOptions: { isTS: true } }).errors, [])
  const source = compileScript(descriptor, { id: 'nff', inlineTemplate: true }).content
  const globals = {
    definePageMeta: () => {},
    useApi: () => ({
      url: (p) => p,
      api: async (url, opts = {}) => {
        chamadas.push({ url, method: opts.method || 'GET' })
        if (url.startsWith('/api/nf-cadastro/faturamento?')) {
          if (fatErro) throw fatErro
          return structuredClone(fat)
        }
        if (url.startsWith('/api/notas-fiscais/pos-vendas?')) {
          if (notasErro) throw notasErro
          return { items: structuredClone(notas), total: notas.length }
        }
        if (/^\/api\/notas-fiscais\/pos-vendas\/nota\/[^/]+\/(xml|pdf)$/.test(url)) return {}
        throw Error(`${opts.method} ${url}`)
      },
    }),
    useToasts: () => ({ push() {}, success() {}, error() {}, warning() {}, info() {} }),
    useCan: (recurso) => Vue.computed(() => permissoes[recurso] === true),
    useAuthStore: () => ({ user: { role: 'admin', erp: true } }),
  }
  const mod = { exports: {} }
  const ordem = pecaDaOrdem({ localStorage: window.localStorage })
  const req = (n) => (n === '~/composables/useOrdemColunas' ? ordem : n in pecas ? pecas[n] : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(source))(req, mod, mod.exports, ...Object.values(globals))
  return mod.exports
}

// ---------------------------------------------------------------- ajudantes do DOM
const tick = async () => { for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const click = async (el) => { assert.ok(el, 'elemento existe'); el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const limpo = (s) => s.replace(/\s+/g, ' ').trim()
const marcarCaixa = async (cb, sim) => { assert.ok(cb, 'caixinha existe'); cb.checked = sim; cb.dispatchEvent(new window.Event('change', { bubbles: true })); await tick() }
const escrever = async (input, v) => { input.value = v; input.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }

async function montar() {
  chamadas = []
  planilhas = []
  baixados = []
  const M = carregar()
  const el = document.createElement('div'); document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(M.default) })
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
  app.component('RouteTabs', { props: ['tabs'], render: () => null })
  const avisos = []; app.config.warnHandler = (m) => avisos.push(m)
  app.mount(el); await tick()
  const titulos = () => [...el.querySelectorAll('thead th')].map((th) => limpo(th.textContent)).filter(Boolean)
  const linha = (n) => el.querySelector(`tbody tr[data-pedido="${n}"]`)
  const cel = (n, col) => linha(n)?.querySelector(`td[data-col="${col}"]`)
  const txt = (n, col) => limpo(cel(n, col).textContent)
  const pedidos = () => [...el.querySelectorAll('tbody tr[data-pedido]')].map((tr) => tr.dataset.pedido)
  const contador = () => limpo(el.querySelector('[data-contador]').textContent)
  const filtro = (chave) => el.querySelector(`[data-filtro="${chave}"]`)
  const menu = (chave) => el.querySelector(`[data-menu="${chave}"]`)
  const opcao = (chave, valor) => menu(chave).querySelector(`input[data-opcao="${CSS_ESC(valor)}"]`)
  const fim = () => { assert.deepEqual(avisos, []); app.unmount(); el.remove() }
  return { el, titulos, linha, cel, txt, pedidos, contador, filtro, menu, opcao, fim }
}
const CSS_ESC = (v) => v.replace(/"/g, '\\"')


// ---------------------------------------------------------------- o cadastro de Plataformas de mentira
// Ordem de propósito fora do A–Z (Shopee 1ª, ML 3ª) e a Netshoes renomeada: só o cadastro explica a tela.
const CADASTRO = [
  ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['ml', 'ML'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'],
  ['netshoes', 'Netshoes Oficial'], ['site', 'Site'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' }))
let leiturasCadastro = 0
globalThis.$fetch = async (url) => {
  assert.equal(url, '/api/plataformas', 'o cadastro de Plataformas só por aqui')
  leiturasCadastro++
  return structuredClone(CADASTRO)
}

const linhaFat = (n, codigo, nome, o = {}) => ({
  data: '2026-12-11', pedido_bling: String(n), pedido_marketplace: `MP${n}`, plataforma: nome, plataforma_codigo: codigo,
  conta: 'conta-teste', status_bling: 'Em aberto', status_faturamento: 'pendente', erro_faturamento: null,
  status_etiqueta: 'pendente', erro_etiqueta: null, status_impressao: 'pendente', erro_impressao: null,
  sku: 'x1', produto: 'Produto', valor: 10, data_envio: '2026-12-11', ...o,
})
const linhaNota = (n, codigo, o = {}) => ({
  pedido_bling: String(n), pedido_marketplace: `MP${n}`, data_envio: '2026-12-10', envio_com_hora: false,
  loja: 'sem-nf', plataforma: codigo, sku: 'z9', produto: 'Só na Notas', valor: 50, nf_embalagem: null, nf_produto: null,
  pedido_cancelado: false, ...o,
})
const opcoes = (t) => [...t.menu('plataforma').querySelectorAll('label')].map((l) => [l.querySelector('input').dataset.opcao, limpo(l.textContent)])

;(async () => {
  window.localStorage.clear()
  permissoes = { nf_faturamento: true, notas_fiscais: true }
  // ── 1) o filtro: só as das linhas, na ordem do cadastro; as de fora no fim, A–Z; "—" por último
  fat = [
    linhaFat(900001, 'ml', 'ML'),
    linhaFat(900002, 'netshoes', 'Netshoes Oficial'),
    linhaFat(900003, 'zeta', 'Zeta'), // fora do cadastro: o initcap que o servidor manda
    linhaFat(900004, 'shopee', 'Shopee'),
    linhaFat(900005, 'carrefour', 'Carrefour'),
    linhaFat(900006, 'beta', 'Beta'), // fora do cadastro
    linhaFat(900007, 'ml', 'ML'),
    linhaFat(900008, 'site', 'Site'),
    linhaFat(900009, null, null), // conta sem plataforma: "—"
  ]
  notas = [
    // enviados que só a Notas fiscais tem (ela manda o código): entram pelo Dia do envio
    linhaNota(900010, 'carrefour'),
    linhaNota(900011, 'netshoes'),
    linhaNota(900012, 'omega'), // fora do cadastro
    linhaNota(900013, 'mercadolivre'), // o apelido vale ml
  ]
  const t = await montar()
  assert.equal(leiturasCadastro, 1, 'o cadastro de Plataformas lido uma vez')
  assert.deepEqual(opcoes(t), [
    ['shopee', 'Shopee'], ['ml', 'ML'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes Oficial'], ['site', 'Site'],
    ['beta', 'Beta'], ['zeta', 'Zeta'], ['—', '—'],
  ], 'as das linhas, na ordem do cadastro (não A–Z), as de fora no fim em A–Z e o "—" por último; sem Amazon/Temu/… (sem linha)')
  assert.equal(t.pedidos().length, 9)

  // ── 2) a coluna Plataforma mostra o Nome (o renomeado também); fora do cadastro, o texto do servidor
  assert.equal(t.txt('900001', 'plataforma'), 'ML')
  assert.equal(t.txt('900002', 'plataforma'), 'Netshoes Oficial')
  assert.equal(t.txt('900003', 'plataforma'), 'Zeta')
  assert.equal(t.txt('900009', 'plataforma'), '—')

  // ── 3) desmarcar uma: somem só as linhas daquele código; Marcar todas volta
  const porCodigo = {}
  for (const r of fat) (porCodigo[r.plataforma_codigo || '—'] ||= []).push(r.pedido_bling)
  for (const [codigo] of opcoes(t)) {
    await marcarCaixa(t.opcao('plataforma', codigo), false)
    assert.deepEqual(t.pedidos().sort(), fat.map((r) => r.pedido_bling).filter((n) => !porCodigo[codigo].includes(n)).sort(), `${codigo}: some só ela`)
    assert.equal(t.filtro('plataforma').dataset.ligado, '1')
    await marcarCaixa(t.opcao('plataforma', codigo), true)
    assert.equal(t.pedidos().length, 9)
  }
  await click(t.menu('plataforma').querySelector('[data-acao="plataforma-limpar"]'))
  await marcarCaixa(t.opcao('plataforma', 'ml'), true)
  assert.deepEqual(t.pedidos(), ['900001', '900007'])
  await click(t.menu('plataforma').querySelector('[data-acao="plataforma-marcar-todas"]'))
  assert.equal(t.pedidos().length, 9)

  // ── 4) Dia do envio: o que só a Notas fiscais tem ganha o Nome do cadastro e filtra pelo código
  await marcarCaixa(t.menu('data').querySelector('input[data-por="envio"]'), true)
  assert.equal(t.txt('900010', 'plataforma'), 'Carrefour')
  assert.equal(t.txt('900011', 'plataforma'), 'Netshoes Oficial', 'o Nome do cadastro (não a cópia fixa)')
  assert.equal(t.txt('900012', 'plataforma'), 'Omega', 'fora do cadastro: a 1ª maiúscula, como o servidor')
  assert.equal(t.txt('900013', 'plataforma'), 'ML', '"mercadolivre" vale ml')
  assert.deepEqual(opcoes(t).map((o) => o[0]), ['shopee', 'ml', 'carrefour', 'netshoes', 'site', 'beta', 'omega', 'zeta', '—'])
  await marcarCaixa(t.opcao('plataforma', 'carrefour'), false)
  assert.ok(!t.pedidos().includes('900005') && !t.pedidos().includes('900010'), 'o código vale nas duas leituras')
  await marcarCaixa(t.opcao('plataforma', 'ml'), false)
  assert.ok(!t.pedidos().includes('900013'), 'o apelido some junto com o ML')
  assert.equal(leiturasCadastro, 1, 'trocar a Data não relê o cadastro')
  assert.ok(chamadas.every((c) => c.method === 'GET'), 'nada gravado')
  t.fim()

  // ── 5) servidor de antes (sem `plataforma_codigo`): o filtro continua pelo texto
  fat = [linhaFat(900030, null, 'Mercado Livre'), linhaFat(900031, null, 'Shopee')]
  for (const r of fat) delete r.plataforma_codigo
  notas = []
  const v = await montar()
  assert.deepEqual(opcoes(v).map((o) => o[0]).sort(), ['Mercado Livre', 'Shopee'])
  await marcarCaixa(v.opcao('plataforma', 'Shopee'), false)
  assert.deepEqual(v.pedidos(), ['900030'])
  v.fim()

  // ── 6) o que a tela não tem mais: a cópia fixa dos 8 nomes
  const fonte = fs.readFileSync(ARQUIVO, 'utf8')
  assert.doesNotMatch(fonte, /ROTULO_PLATAFORMA|'Mercado Livre'/, 'sem a cópia fixa dos nomes')
  assert.doesNotMatch(fonte, /opcoesDe\(rows\.value\.map\(\(r\) => r\.plataforma\)\)/, 'as opções não saem mais do texto em A–Z')

  console.log('ok — nf-faturamento (M-772): filtro Plataforma pelas linhas (código e Nome, na ordem do cadastro; fora no fim, A–Z), coluna pelo Nome, enviados só da Notas fiscais com o Nome do cadastro, servidor de antes ainda filtra')
})().catch((e) => { console.error(e); process.exit(1) })
