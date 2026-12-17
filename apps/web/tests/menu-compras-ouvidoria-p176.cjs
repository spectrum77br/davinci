// Run from apps/web: node tests/menu-compras-ouvidoria-p176.cjs
// Prévia 176, Parte A (M-992, 17/12/2026, aprovada pelo dono): "usuário não tem acesso à compras, faturador, jurídico
// denúncia. Verificar por que está aparecendo esses itens na tela dele e corrigir." Compras, Jurídico e Denúncia só
// aparecem no menu para quem tem a caixinha (soComPermissao); a seção que fica vazia some. Monta o AppSidebar.vue de
// verdade (jsdom), como o menu-ordem-m960.cjs. As páginas continuam com a mesma trava.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const n of ['window', 'document', 'navigator', 'Document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'ShadowRoot', 'localStorage']) {
  Object.defineProperty(globalThis, n, { value: n === 'window' ? window : window[n], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const web = (p) => path.resolve(__dirname, '..', p)
const ler = (p) => fs.readFileSync(web(p), 'utf8')
const cjs = (src) => ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } })
  .outputText.replaceAll('import.meta.client', 'true')
const icones = new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
const nav = {}
new Function('exports', 'require', cjs(ler('lib/navGroups.ts')))(nav, () => ({}))

const sfc = parse(ler('components/AppSidebar.vue')).descriptor
const codigo = cjs(compileScript(sfc, { id: 'menu', inlineTemplate: true }).content)
async function montar(user, { rota = '/', host = 'app.hadken.com' } = {}) {
  const caminho = Vue.reactive({ path: rota })
  const estado = {}
  const auto = {
    useAuthStore: () => ({ user, isAdmin: user.role === 'admin' }), useRoute: () => caminho,
    useRuntimeConfig: () => ({ public: { enableMarketing: true } }), useRequestURL: () => new URL(`https://${host}/`),
    useApi: () => ({ api: async () => ({ count: 0 }) }), useState: (k, ini) => (estado[k] ??= Vue.ref(ini())),
    setInterval: () => 0, clearInterval: () => {},
  }
  const mod = { exports: {} }
  const requerer = (n) => (n === 'vue' ? Vue : n === 'lucide-vue-next' ? icones : n === '~/lib/navGroups' ? nav : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(auto), codigo)(requerer, mod, mod.exports, ...Object.values(auto))
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(mod.exports.default, { collapsed: false }) })
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
  app.component('LogoMark', { render: () => null })
  app.config.warnHandler = (m) => { throw new Error(m) }
  app.mount(el)
  for (let i = 0; i < 6; i++) { await new Promise((r) => setImmediate(r)); await Vue.nextTick() }
  const blocos = () => [...el.querySelectorAll('nav > div')].map((d) => ({
    titulo: d.querySelector('button span span')?.textContent ?? null,
    itens: [...d.querySelectorAll('a')].map((a) => a.textContent.trim()),
  }))
  return {
    titulos: () => blocos().map((b) => b.titulo),
    secao: (t) => blocos().find((b) => b.titulo === t)?.itens ?? null,
    itens: () => blocos().flatMap((b) => b.itens),
    hrefs: () => [...el.querySelectorAll('nav a')].map((a) => a.getAttribute('href')),
    fechar: () => { app.unmount(); el.remove() },
  }
}

const v = { view: true }
const ve = { view: true, edit: true }
// As caixinhas do grupo Vendas no ar em 17/12/2026 (israel, londres, marrocos, teste): sem importacao e sem denuncia.
const PERMS_VENDAS = {
  anuncios: ve, atendimento_caixa: v, atendimento_metricas: v, atendimento_zap: ve, chamados: ve, controle_estoque: ve, devolucoes: v,
  erp_pedidos: ve, estoque_produtos: ve, faturamento: v, logistica: v, lojas_info: v, marketing: v, marketing_lives: ve, produtos: ve,
  reembolso: ve, tabela_precos: v, tabela_precos_contas: v, tabela_precos_produtos: ve, tabela_precos_tarefas: v,
}
const BASE = { role: 'user', status: 'active', stock_tags: ['ci', 'pi'], atendimento: true, erp_movimentacao: true, erp_produtos: true, erp_pedidos: true, erp_pedidos_estoque: true }
const VENDAS = { ...BASE, id: 'v', name: 'israel', permissions: PERMS_VENDAS }
const SO_COMPRAS = { ...BASE, id: 'c', name: 'compras', permissions: { importacao: v } }
const SO_DENUNCIA = { ...BASE, id: 'd', name: 'denuncia', permissions: { denuncia: v } }
const ADMIN_SEM = { id: 'a', name: 'admin', role: 'admin', status: 'active', permissions: {}, atendimento: true }
// Editar sem Ver: a página pede o Ver (middleware permission), então o menu também.
// Com o Ver do Marketing: sem nenhum Ver e com tags de estoque, a pessoa cairia no menu do operador de estoque
// (que já não mostra os três) e o caso não testaria nada.
const SO_EDITAR = { ...BASE, id: 'e', name: 'editar', permissions: { marketing: v, importacao: { view: false, edit: true }, denuncia: { view: false, edit: true } } }

const OS_TRES = ['Compras', 'Jurídico', 'Denúncia']
const ROTAS = ['/importacao', '/ouvidoria/juridico', '/denuncia']

;(async () => {
  // a) O grupo Vendas: nem os três itens nem os títulos Suprimentos e Ouvidoria (nos dois endereços).
  for (const host of ['app.hadken.com', 'gestaoestoque.com']) {
    const m = await montar(VENDAS, { host })
    for (const it of OS_TRES) assert.ok(!m.itens().includes(it), `${host}: ${it}`)
    for (const r of ROTAS) assert.ok(!m.hrefs().includes(r), `${host}: ${r}`)
    assert.ok(!m.titulos().includes('Suprimentos') && !m.titulos().includes('Ouvidoria'), `${host}: ${m.titulos()}`)
    m.fechar()
  }
  // Os itens que não mudam continuam para o grupo Vendas: Marketing, Vendas e Chamados.
  {
    const m = await montar(VENDAS)
    for (const it of ['Marketing', 'Vendas', 'Chamados']) assert.ok(m.secao('Operação').includes(it), it)
    m.fechar()
  }

  // b) Só com Compras "ver": Suprimentos › Compras, sem a Ouvidoria.
  {
    const m = await montar(SO_COMPRAS)
    assert.deepEqual(m.secao('Suprimentos'), ['Compras'])
    assert.equal(m.secao('Ouvidoria'), null)
    assert.ok(m.hrefs().includes('/importacao'))
    m.fechar()
  }

  // c) Só com Denúncia "ver": Ouvidoria › Jurídico e Denúncia, sem Suprimentos.
  {
    const m = await montar(SO_DENUNCIA)
    assert.deepEqual(m.secao('Ouvidoria'), ['Jurídico', 'Denúncia'])
    assert.equal(m.secao('Suprimentos'), null)
    assert.ok(m.hrefs().includes('/ouvidoria/juridico') && m.hrefs().includes('/denuncia'))
    m.fechar()
  }

  // d) O administrador, mesmo sem nenhuma caixinha, vê os três.
  {
    const m = await montar(ADMIN_SEM)
    assert.deepEqual(m.secao('Suprimentos'), ['Compras'])
    assert.deepEqual(m.secao('Ouvidoria'), ['Jurídico', 'Denúncia'])
    m.fechar()
  }

  // e) Editar sem Ver: não vê (como a página).
  {
    const m = await montar(SO_EDITAR)
    assert.ok(m.itens().includes('Marketing') && m.titulos().includes('Operação'), 'o menu de sempre, não o do operador')
    for (const it of OS_TRES) assert.ok(!m.itens().includes(it), it)
    assert.ok(!m.titulos().includes('Suprimentos') && !m.titulos().includes('Ouvidoria'))
    m.fechar()
  }

  // Os três itens no código: soComPermissao, sem tambemCom (a chave é a mesma da página).
  const menu = ler('components/AppSidebar.vue')
  assert.match(menu, /\{ to: '\/importacao', label: 'Compras', icon: Ship, resource: 'importacao', soComPermissao: true \}/)
  assert.match(menu, /\{ to: '\/ouvidoria\/juridico', label: 'Jurídico', icon: Gavel, resource: 'denuncia', soComPermissao: true \}/)
  assert.match(menu, /\{ to: '\/denuncia', label: 'Denúncia', icon: Flag, resource: 'denuncia', soComPermissao: true \}/)

  // f) As páginas mantêm a trava de sempre (o menu só esconde; quem barra é a página).
  assert.match(ler('pages/importacao.vue'), /permission: \{ resource: 'importacao', action: 'view' \}/)
  assert.match(ler('pages/ouvidoria/juridico.vue'), /middleware: \['permission'\], permission: \{ resource: 'denuncia', action: 'view' \}/)
  assert.match(ler('pages/denuncia/index.vue'), /middleware: \['permission'\], permission: \{ resource: 'denuncia', action: 'view' \}/)

  console.log('menu-compras-ouvidoria-p176: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
