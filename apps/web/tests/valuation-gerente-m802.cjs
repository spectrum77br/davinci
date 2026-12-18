// Run from apps/web: node tests/valuation-gerente-m802.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-802 (11/12/2026; regra do dono: o Gerente é a 1ª aba e é ela que abre; as demais em A–Z):
// Financeiro › Valuation — a página DE VERDADE (pages/financeiro/valuation.vue) num DOM do jsdom, com a
// senha extra, a rota e o servidor dublês. O que estas travas protegem:
//  - as abas: Gerente | A Receber | Estoque Bling | Resumo, no padrão .abas-padrao/.aba-padrao/.aba-ativa;
//  - sem ?tab=, abre no Gerente (depois da senha extra, como hoje) e NÃO lê nada da Valuation;
//  - o Gerente é o GerenteArea area="valuation" com a sub-aba no ?gerente= (o sino abre o Resumo);
//  - a aba vai para o endereço ao trocar (?tab=saldo…) e o ?gerente= sai fora do Gerente;
//  - ?tab=saldo|estoque|resumo abre direto na aba pedida e carrega só ela (como hoje);
//  - no Gerente: sem o Recarregar, o texto do cabeçalho é o dele e nada cai no ramo do A Receber;
//  - o endereço mudando com a página aberta (o link do sino) leva à aba e à sub-aba;
//  - M-1064 (17/12/2026): a aba Dashboard por último (depois do Resumo, fora do A–Z), com o api da
//    Valuation; a página não lê nada por ela (o ValuationDashboard carrega sozinho) e não mostra o
//    Recarregar nela.
// Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/financeiro/valuation',
  pretendToBeVisual: true,
  virtualConsole: new VirtualConsole(),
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
// M-777: a Valuation lê os nomes e a ordem das plataformas do cadastro (composables/usePlataformas,
// a base M-756). Aqui vale o composable de verdade, sem leitura (sem $fetch: fica a reserva das 11).
let plataformasMod = null
function usePlataformasDeVerdade() {
  if (!plataformasMod) {
    plataformasMod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(ler('../composables/usePlataformas.ts')))(requerer, plataformasMod, plataformasMod.exports)
  }
  return plataformasMod.exports
}
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === '~/composables/usePlataformas') return usePlataformasDeVerdade()
  return require(nome)
}

// ---------------------------------------------------------------- o mundo dublê
let M = null
const AUTO = {
  definePageMeta: (meta) => { M.meta = meta },
  useRoute: () => M.rota,
  useRouter: () => M.router,
  useAcessoValuation: () => M.acesso,
}
function pagina() {
  const rel = '../pages/financeiro/valuation.vue'
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: 'valuation', inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return mod.exports.default
}
const Valuation = pagina()

const SALDO = { data: '2026-12-11', updated_at: '2026-12-11T08:00:00Z', marketplaces: [], lojas: [], total_a_receber: 0, total_disponivel: 0 }
const ESTOQUE = { data: '2026-12-11', updated_at: '2026-12-11T08:00:00Z', total_qtd: 0, total_valor: 0, locais: [] }

function mundo(query = {}, { destravado = true } = {}) {
  const w = { chamadas: [], trocas: [], meta: null }
  w.rota = Vue.reactive({ path: '/financeiro/valuation', query: { ...query } })
  w.router = {
    replace: async ({ query: q }) => {
      w.trocas.push(JSON.parse(JSON.stringify(q)))
      w.rota.query = { ...q }
    },
  }
  // Como o useAcessoValuation: o token nasce vazio e volta do sessionStorage no onMounted.
  const token = Vue.ref(null)
  w.destravado = destravado
  w.acesso = {
    token,
    trancar: () => { token.value = null },
    api: async (url) => {
      w.chamadas.push(url)
      await new Promise((r) => setTimeout(r, 0))
      if (url === '/api/financeiro/valuation/saldo-marketplace') return SALDO
      if (url === '/api/financeiro/valuation/estoque-bling') return ESTOQUE
      // O Resumo: o erro de hoje (o relatório inteiro não é o assunto aqui).
      if (url === '/api/financeiro/valuation') throw Object.assign(new Error('falhou'), { data: { detail: { code: 'resumo_falhou' } } })
      throw new Error(`rota de teste não prevista: ${url}`)
    },
  }
  return w
}

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

async function montar(w) {
  M = w
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Valuation) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('SenhaExtraTrava', { props: ['titulo', 'trava'], render: () => Vue.h('div', { 'data-trava': '' }, 'Digite a senha') })
  app.component('FinanceiroBloquear', { emits: ['click'], setup: (_p, { emit }) => () => Vue.h('button', { 'data-bloquear': '', onClick: () => emit('click') }, 'Bloquear') })
  // O GerenteArea dublê: a área e a sub-aba que recebeu; os botões trocam a sub-aba (v-model:aba).
  app.component('GerenteArea', {
    props: ['area', 'aba'],
    emits: ['update:aba'],
    setup: (p, { emit }) => () => Vue.h('div', { 'data-gerente': '', 'data-area': p.area, 'data-sub': p.aba }, [
      Vue.h('button', { 'data-subaba': 'tarefas', onClick: () => emit('update:aba', 'tarefas') }, 'Tarefas'),
      Vue.h('button', { 'data-subaba': 'resumo', onClick: () => emit('update:aba', 'resumo') }, 'Resumo'),
    ]),
  })
  // O ValuationDashboard dublê (M-1064): guarda o api que recebeu.
  app.component('ValuationDashboard', {
    props: ['api'],
    setup: (p) => { w.dashboardApi = p.api; return () => Vue.h('div', { 'data-dashboard': '' }) },
  })
  app.mount(el)
  if (w.destravado) w.acesso.token.value = 'chave'
  await esperar()
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (s) => {
    const no = typeof s === 'string' ? $(s) : s
    assert.ok(no, `achou ${s}`)
    no.click()
    await esperar()
  }
  const abas = () => $$('[data-abas-valuation] button').map((b) => [texto(b), b.classList.contains('aba-ativa')])
  const recarregar = () => $$('button').find((b) => texto(b) === 'Recarregar') ?? null
  return { el, $, $$, clicar, abas, recarregar, fechar: () => { app.unmount(); el.remove() } }
}

;(async () => {
  // ---------- sem ?tab=: abre no Gerente, sem ler nada da Valuation
  {
    const w = mundo()
    const t = await montar(w)
    assert.deepEqual(w.meta, { middleware: ['admin'] }, 'só administrador, como hoje')
    assert.ok(t.$('.abas-padrao[role="tablist"]'), 'o padrão .abas-padrao')
    assert.deepEqual(t.abas(), [['Gerente', true], ['A Receber', false], ['Estoque Bling', false], ['Resumo', false], ['Dashboard', false]])
    assert.ok(t.$$('[data-abas-valuation] button').every((b) => b.classList.contains('aba-padrao')))
    assert.equal(t.$('[data-abas-valuation] .bg-primary'), null, 'sem o estilo antigo (bg-primary)')
    const g = t.$('[data-gerente]')
    assert.ok(g, 'o GerenteArea')
    assert.equal(g.getAttribute('data-area'), 'valuation')
    assert.equal(g.getAttribute('data-sub'), 'tarefas')
    assert.deepEqual(w.chamadas, [], 'o Gerente não lê nada da Valuation (nem cai no A Receber)')
    assert.equal(t.recarregar(), null, 'sem o Recarregar no Gerente')
    assert.match(texto(t.$('h1').parentElement), /Tarefas e resumo do Gerente da Valuation\./)
    assert.ok(!texto(t.el).includes('Saldo das contas por marketplace'))
    assert.deepEqual(w.trocas, [], 'abrir não reescreve o endereço')
    // A sub-aba vai ao endereço.
    await t.clicar('[data-subaba="resumo"]')
    assert.deepEqual(w.trocas.at(-1), { tab: 'gerente', gerente: 'resumo' })
    assert.equal(t.$('[data-gerente]').getAttribute('data-sub'), 'resumo')
    // Trocar de aba: grava ?tab= e tira o ?gerente=; carrega só a aba pedida.
    await t.clicar('[data-aba="saldo"]')
    assert.deepEqual(w.trocas.at(-1), { tab: 'saldo' })
    assert.deepEqual(w.chamadas, ['/api/financeiro/valuation/saldo-marketplace'])
    assert.equal(t.$('[data-gerente]'), null)
    assert.ok(t.recarregar(), 'o Recarregar volta fora do Gerente')
    assert.match(texto(t.$('h1').parentElement), /Saldo das contas por marketplace/)
    await t.clicar('[data-aba="estoque"]')
    assert.deepEqual(w.trocas.at(-1), { tab: 'estoque' })
    assert.deepEqual(w.chamadas, ['/api/financeiro/valuation/saldo-marketplace', '/api/financeiro/valuation/estoque-bling'])
    // Recarregar relê só a aba aberta.
    await t.clicar(t.recarregar())
    assert.equal(w.chamadas.at(-1), '/api/financeiro/valuation/estoque-bling')
    await t.clicar('[data-aba="resumo"]')
    assert.deepEqual(w.trocas.at(-1), { tab: 'resumo' })
    assert.equal(w.chamadas.at(-1), '/api/financeiro/valuation')
    // De volta ao Gerente: nada lido; a sub-aba escolhida volta ao endereço.
    const antes = w.chamadas.length
    await t.clicar('[data-aba="gerente"]')
    assert.deepEqual(w.trocas.at(-1), { tab: 'gerente', gerente: 'resumo' })
    assert.equal(w.chamadas.length, antes)
    assert.deepEqual(t.abas().map(([, a]) => a), [true, false, false, false, false])
    t.fechar()
    console.log('PASS Valuation: abre no Gerente (sem ler a Valuation), abas A–Z, ?tab= e ?gerente= no endereço')
  }

  // ---------- M-1064: a aba Dashboard (a última), com o api da Valuation; a página não lê nada por ela
  {
    const w = mundo({ tab: 'dashboard' })
    const t = await montar(w)
    assert.deepEqual(t.abas().map(([n, a]) => (a ? n : null)).filter(Boolean), ['Dashboard'])
    assert.ok(t.$('[data-dashboard]'), 'o ValuationDashboard')
    assert.equal(w.dashboardApi, w.acesso.api, 'o api da Valuation (manda o X-Valuation-Token)')
    assert.deepEqual(w.chamadas, [], 'a página não lê nada (nem cai no A Receber)')
    assert.equal(t.recarregar(), null, 'sem o Recarregar no Dashboard (ele tem o Atualizar dele)')
    assert.match(texto(t.$('h1').parentElement), /por dia ou mês, com filtros e comparativo/)
    await t.clicar('[data-aba="resumo"]')
    assert.equal(t.$('[data-dashboard]'), null)
    assert.deepEqual(w.chamadas, ['/api/financeiro/valuation'])
    await t.clicar('[data-aba="dashboard"]')
    assert.deepEqual(w.trocas.at(-1), { tab: 'dashboard' })
    assert.deepEqual(w.chamadas, ['/api/financeiro/valuation'])
    // Trancar: a aba some (o que ela leu vai junto).
    await t.clicar('[data-bloquear]')
    assert.equal(t.$('[data-dashboard]'), null)
    t.fechar()
    console.log('PASS Valuation: a aba Dashboard por último, com o api da Valuation e sem o Recarregar')
  }

  // ---------- links diretos: ?tab=saldo abre no A Receber; ?gerente= fora do Gerente sai
  {
    const w = mundo({ tab: 'saldo', gerente: 'resumo' })
    const t = await montar(w)
    assert.deepEqual(t.abas().map(([n, a]) => (a ? n : null)).filter(Boolean), ['A Receber'])
    assert.deepEqual(w.chamadas, ['/api/financeiro/valuation/saldo-marketplace'])
    assert.deepEqual(w.trocas, [{ tab: 'saldo' }], 'o ?gerente= sai fora do Gerente')
    t.fechar()
  }
  {
    const w = mundo({ tab: 'estoque' })
    const t = await montar(w)
    assert.deepEqual(t.abas().map(([n, a]) => (a ? n : null)).filter(Boolean), ['Estoque Bling'])
    assert.deepEqual(w.chamadas, ['/api/financeiro/valuation/estoque-bling'])
    assert.deepEqual(w.trocas, [])
    t.fechar()
  }
  {
    // O link do sino: o Resumo do Gerente.
    const w = mundo({ tab: 'gerente', gerente: 'resumo' })
    const t = await montar(w)
    assert.equal(t.$('[data-gerente]').getAttribute('data-sub'), 'resumo')
    assert.deepEqual(w.chamadas, [])
    assert.deepEqual(w.trocas, [])
    // Aba que não existe: o Gerente.
    t.fechar()
    const x = mundo({ tab: 'xyz' })
    const tx = await montar(x)
    assert.ok(tx.$('[data-gerente]'))
    assert.deepEqual(x.chamadas, [])
    tx.fechar()
    console.log('PASS Valuation: links diretos (?tab=saldo|estoque|gerente&gerente=resumo) e aba desconhecida → Gerente')
  }

  // ---------- o endereço muda com a página aberta (o sino de quem já está na Valuation)
  {
    const w = mundo({ tab: 'saldo' })
    const t = await montar(w)
    w.rota.query = { tab: 'gerente', gerente: 'resumo' }
    await esperar()
    assert.equal(t.$('[data-gerente]').getAttribute('data-sub'), 'resumo')
    assert.deepEqual(t.abas().map(([, a]) => a), [true, false, false, false, false])
    w.rota.query = { tab: 'resumo' }
    await esperar()
    assert.equal(t.$('[data-gerente]'), null)
    assert.equal(w.chamadas.at(-1), '/api/financeiro/valuation')
    t.fechar()
    console.log('PASS Valuation: o endereço muda com a página aberta → a aba e a sub-aba seguem')
  }

  // ---------- trancada: a senha extra primeiro (como hoje); destravar no Gerente não lê nada
  {
    const w = mundo({}, { destravado: false })
    const t = await montar(w)
    assert.ok(t.$('[data-trava]'), 'a senha extra antes de tudo')
    assert.equal(t.$('[data-abas-valuation]'), null)
    w.acesso.token.value = 'chave'
    await esperar()
    assert.ok(t.$('[data-gerente]'), 'depois da senha, o Gerente')
    assert.deepEqual(w.chamadas, [], 'destravar no Gerente não lê nada')
    await t.clicar('[data-bloquear]')
    assert.ok(t.$('[data-trava]'))
    t.fechar()
    const s = mundo({ tab: 'saldo' }, { destravado: false })
    const ts2 = await montar(s)
    assert.deepEqual(s.chamadas, [])
    s.acesso.token.value = 'chave'
    await esperar()
    assert.deepEqual(s.chamadas, ['/api/financeiro/valuation/saldo-marketplace'], 'destravar no A Receber lê só ele (como hoje)')
    ts2.fechar()
    console.log('PASS Valuation: a senha extra continua antes; destravar no Gerente não lê nada')
  }
  console.log('OK valuation-gerente-m802')
})().catch((e) => { console.error(e); process.exit(1) })
