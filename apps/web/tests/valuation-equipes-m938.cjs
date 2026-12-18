// Run from apps/web: node tests/valuation-equipes-m938.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-938 (15/12/2026): Financeiro › Valuation › Resumo, a tabela Comercial — a página DE VERDADE
// (pages/financeiro/valuation.vue) num DOM do jsdom, com o servidor dublê. Uma linha por equipe do
// cadastro, como o servidor manda (M-937): nenhuma lista fixa na tela, o texto é o label do servidor, a
// ordem é a dele, e a chave da linha é a equipe (uma equipe pode se chamar "Total"). Só dados FALSOS.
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
const MESES = ['2026-10', '2026-11', '2026-12']
const equipe = (empresa, label, n) => ({ empresa, label, aguardando_devolucao: [n, n + 1, n + 2], taxa_devolucao: [0.01, null, 0.03], membros: [] })
const relatorio = (empresas) => ({
  gerado_em: '2026-12-15T12:00:00Z', situacoes_label: '', valuation_meses: [],
  operacional: { meses: MESES, linhas: [] },
  comercial: {
    meses: MESES, total_aguardando_devolucao: [900, 901, 902], total_taxa_devolucao: [0.05, 0.05, 0.05],
    desc_aguardando_devolucao: 'a', desc_taxa_devolucao: 'b', empresas,
  },
  por_marketplace: [], por_categoria: [],
})
let resposta = null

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
  // Chave repetida numa atualização = aviso do Vue: aqui vira erro.
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  for (const nome of ['SenhaExtraTrava', 'FinanceiroBloquear', 'GerenteArea', 'ValuationDashboard']) app.component(nome, { render: () => Vue.h('div') })
  resposta = relatorio([equipe(2, 'Equipe 2', 20), equipe(3, 'Equipe 3', 30), equipe(10, 'Equipe 10', 100), equipe(4, 'Total', 40), equipe(null, 'Sem equipe', 7)])
  app.mount(el)
  token.value = 'chave'
  await esperar()
  const tabela = () => {
    const t = [...el.querySelectorAll('table')].find((x) => texto(x.querySelector('th')) === 'Equipe')
    assert.ok(t, 'a tabela Comercial')
    return t
  }
  const linhas = () => [...tabela().querySelectorAll('tbody tr')]
  const chaves = () => linhas().map((tr) => tr.__vnode.key)
  const nomes = () => linhas().map((tr) => texto(tr.cells[0]))
  // O texto e a ordem do servidor, o Total primeiro (em negrito) e o Sem equipe no fim.
  assert.deepEqual(nomes(), ['Total', 'Equipe 2', 'Equipe 3', 'Equipe 10', 'Total', 'Sem equipe'])
  assert.deepEqual(chaves(), ['total', 'e2', 'e3', 'e10', 'e4', 'sem'])
  assert.deepEqual(linhas().map((tr) => tr.classList.contains('font-semibold')), [true, false, false, false, false, false], 'só o Total de cima é o Total')
  assert.equal(linhas()[1].cells.length, 1 + 2 * MESES.length)
  assert.match(texto(linhas()[1].cells[1]), /20,00/)
  assert.match(texto(linhas()[4].cells[1]), /40,00/)
  assert.match(texto(linhas()[5].cells[1]), /7,00/)

  // Relida com outra ordem, uma equipe renomeada para "Sem equipe" e uma nova: cada linha segue a sua
  // equipe, sem aviso de chave repetida.
  resposta = relatorio([equipe(10, 'Londres', 100), equipe(4, 'Sem equipe', 40), equipe(7, 'Total', 70), equipe(2, 'Zeta', 20), equipe(null, 'Sem equipe', 7)])
  ;[...el.querySelectorAll('button')].find((b) => texto(b) === 'Recarregar').click()
  await esperar()
  assert.deepEqual(nomes(), ['Total', 'Londres', 'Sem equipe', 'Total', 'Zeta', 'Sem equipe'])
  assert.equal(new Set(chaves()).size, 6)
  assert.deepEqual(chaves(), ['total', 'e10', 'e4', 'e7', 'e2', 'sem'])
  assert.deepEqual(linhas().slice(1).map((tr) => texto(tr.cells[1]).replace(/[^\d,]/g, '')), ['100,00', '40,00', '70,00', '20,00', '7,00'])
  app.unmount()
  console.log('OK valuation-equipes-m938')
})().catch((e) => { console.error(e); process.exit(1) })
