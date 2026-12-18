// Run from apps/web: node tests/valuation-pct-vendido-m1065.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-1065 (17/12/2026, Prévia 156): Financeiro › Valuation › Resumo › MARGEM OPERACIONAL — CATEGORIA — a
// página DE VERDADE (pages/financeiro/valuation.vue) num DOM do jsdom, com o servidor dublê. O Giro% (passava
// de 100%) virou "% vendido" e entrou "Meses p/ vender" (5 colunas por mês); a tabela por plataforma não muda
// (2 colunas). Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/financeiro/valuation?tab=resumo', pretendToBeVisual: true, virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
let plataformas = null
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === '~/composables/usePlataformas') {
    if (!plataformas) {
      plataformas = { exports: {} }
      new Function('require', 'module', 'exports', transpile(ler('../composables/usePlataformas.ts')))(requerer, plataformas, plataformas.exports)
    }
    return plataformas.exports
  }
  return require(nome)
}


// ---------------------------------------------------------------- o relatório (contrato de ValuationReportOut)
const linha = (grp, pct_vendido, meses_vender) => ({ grp, faturamento: 1000, custo: 600, rentabilidade: 400, margem: 40, pct_vendido, meses_vender })
const secao = (mes, linhas, total_pct_vendido, total_meses_vender) => ({
  mes, linhas, total_faturamento: 2000, total_custo: 1200, total_rentabilidade: 800, total_margem: 40,
  total_pct_vendido, total_meses_vender,
})
const relatorio = () => ({
  gerado_em: '2026-12-17T12:00:00Z', situacoes_label: '', valuation_meses: [],
  operacional: { meses: [], linhas: [] },
  comercial: { meses: [], total_aguardando_devolucao: [], total_taxa_devolucao: [], desc_aguardando_devolucao: '', desc_taxa_devolucao: '', empresas: [] },
  por_marketplace: [
    { mes: '2026-11-01', linhas: [{ grp: 'shopee', faturamento: 1, custo: 1, rentabilidade: 1, margem: 1, pct_vendido: null, meses_vender: null }], total_faturamento: 1, total_custo: 1, total_rentabilidade: 1, total_margem: 1, total_pct_vendido: null, total_meses_vender: null },
  ],
  por_categoria: [
    secao('2026-11-01', [linha('Celular', 20, 4), linha('Mala', 53.04, 0.94)], 23.08, 5.7),
    // Dezembro: o ERP não respondeu (ou nada vendido) → "—".
    secao('2026-12-01', [linha('Celular', null, null), linha('Mala', 100, null)], null, null),
  ],
})
let resposta = relatorio()

const rel = '../pages/financeiro/valuation.vue'
const { descriptor, errors } = parse(ler(rel), { filename: rel })
assert.deepEqual(errors, [], rel)
const rota = Vue.reactive({ path: '/financeiro/valuation', query: { tab: 'resumo' } })
// Como o useAcessoValuation: a chave volta do sessionStorage depois de montar.
const token = Vue.ref(null)
const AUTO = {
  definePageMeta: () => {},
  useRoute: () => rota,
  useRouter: () => ({ replace: async ({ query }) => { rota.query = { ...query } } }),
  useAcessoValuation: () => ({
    token, trancar: () => { token.value = null },
    api: async (url) => {
      await new Promise((r) => setTimeout(r, 0))
      assert.equal(url, '/api/financeiro/valuation')
      return resposta
    },
  }),
}
const mod = { exports: {} }
new Function('require', 'module', 'exports', ...Object.keys(AUTO), transpile(compileScript(descriptor, { id: 'valuation', inlineTemplate: true }).content))(
  requerer, mod, mod.exports, ...Object.values(AUTO))

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()


;(async () => {
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(mod.exports.default) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  for (const nome of ['SenhaExtraTrava', 'FinanceiroBloquear', 'GerenteArea', 'ValuationDashboard']) app.component(nome, { render: () => Vue.h('div') })
  app.mount(el)
  token.value = 'chave'
  await esperar()
  const secoes = [...el.querySelectorAll('section')]
  const cat = secoes.find((s) => /Margem operacional — categoria/i.test(texto(s.querySelector('h2'))))
  const plat = secoes.find((s) => /Margem operacional — plataforma/i.test(texto(s.querySelector('h2'))))
  assert.ok(cat && plat, 'as duas tabelas da margem')
  // Título com a explicação nova; nada de Giro.
  assert.match(texto(cat.querySelector('h2')), /% vendido: vendido ÷ \(vendido \+ estoque que sobrou\) · Meses: estoque ÷ venda do mês/)
  assert.doesNotMatch(el.textContent, /Giro/)
  // Cabeçalho: 5 colunas por mês (colspan 5) e as duas novas com a dica (i).
  const meses = [...cat.querySelectorAll('thead tr:first-child th[colspan]')]
  assert.deepEqual(meses.map((th) => th.getAttribute('colspan')), ['5', '5'])
  const sub = [...cat.querySelectorAll('thead tr:nth-child(2) th')].map((th) => texto(th))
  assert.deepEqual(sub, ['Fat.', 'Rent.', 'Rent.%', '% vendido', 'Meses p/ vender', 'Fat.', 'Rent.', 'Rent.%', '% vendido', 'Meses p/ vender'])
  const dicas = [...cat.querySelectorAll('thead tr:nth-child(2) th span[title]')].map((s) => s.getAttribute('title'))
  assert.match(dicas[3], /vendido \+ o estoque que sobrou\) × 100\. Nunca passa de 100%/)
  assert.match(dicas[4], /estoque que sobrou ÷ custo vendido no mês\. No mês em andamento a venda é projetada/)
  assert.match(dicas[4], /de 12\/2026 em diante, o valor do Estoque do DaVinci/)
  // Linhas: Celular (20% e 4 meses em novembro; "—" em dezembro) e Mala.
  const linhas = [...cat.querySelectorAll('tbody tr')]
  const celulas = (tr) => [...tr.cells].map((td) => texto(td))
  assert.deepEqual(celulas(linhas[0]).slice(4, 6), ['20,00%', '4,0'])
  assert.deepEqual(celulas(linhas[0]).slice(9, 11), ['—', '—'])
  assert.deepEqual(celulas(linhas[1]).slice(4, 6), ['53,04%', '0,9'])
  assert.deepEqual(celulas(linhas[1]).slice(9, 11), ['100,00%', '—'], 'vendido 0 → Meses "—"; o % nunca passa de 100')
  assert.equal(linhas[0].cells.length, 1 + 5 * 2)
  const total = celulas(cat.querySelector('tfoot tr'))
  assert.deepEqual(total.slice(4, 6), ['23,08%', '5,7'])
  assert.deepEqual(total.slice(9, 11), ['—', '—'])
  // A tabela por plataforma não muda: 2 colunas por mês (Valor, %).
  assert.deepEqual([...plat.querySelectorAll('thead tr:first-child th[colspan]')].map((th) => th.getAttribute('colspan')), ['2'])
  assert.equal(plat.querySelector('tbody tr').cells.length, 3)
  // Sem dados: a linha vazia ocupa as 5 colunas de cada mês.
  resposta = { ...relatorio(), por_categoria: [secao('2026-12-01', [], null, null)] }
  ;[...el.querySelectorAll('button')].find((b) => texto(b) === 'Recarregar').click()
  await esperar()
  const vazio = [...el.querySelectorAll('section')].find((s) => /categoria/i.test(texto(s.querySelector('h2')))).querySelector('tbody td')
  assert.equal(vazio.getAttribute('colspan'), String(1 * 5 + 1))
  app.unmount()
  console.log('OK valuation-pct-vendido-m1065')
})().catch((e) => { console.error(e); process.exit(1) })
