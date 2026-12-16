// Run from apps/web: node tests/pedidos-estoque-migracao-1012.cjs
// 10/12/2026 (Eduardo: "o pessoal do controle de estoque onde eles emitem as etiquetas ... vao ser migrados para a
// aba nova pedidos"; "controle de estoque vamos tirar, vai ficar so pedidos"; "temos um dominio que o pessoal entra
// so nele o gestaoestoque"). O servidor passa a mandar erp_pedidos=true para quem não é administrador e tem o
// Controle de Estoque "ver" + tag (services/erp_acesso.ve_pedidos). Com isso, no site:
//  · no gestaoestoque.com o operador abre /erp-pedidos com a moldura do ERP (/erp?embed=1#orders/store);
//  · /controle-estoque leva a /erp-pedidos (portal e app), também para quem tem outros módulos;
//  · o menu dele não tem mais o Controle de Estoque;
//  · o administrador fica igual a hoje (no portal, o Controle de Estoque; fora, o ERP completo);
//  · no app.hadken.com o operador também vai para a tela nova;
//  · com o servidor antigo (erp_pedidos_estoque sem erp_pedidos) nada muda;
//  · /erp que chegou ao site (sem a rota do Caddy) para no /403, e a moldura não se abre dentro dela mesma.
// 11/12/2026 (Eduardo: remova "Controle de Estoque"): o item saiu do menu de todos (administrador e servidor de
// antes também); os desvios ficam iguais, e o administrador ainda abre /controle-estoque pelo endereço.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const transpile = (src, module = ts.ModuleKind.CommonJS) =>
  ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module, esModuleInterop: true } }).outputText
const nav = (() => { const exp = {}; new Function('exports', 'require', transpile(ler('../lib/navGroups.ts')))(exp, require); return exp })()

const v = { view: true, edit: true, delete: true }
const P = (o) => ({ status: 'active', role: 'user', ...o })
// Como o /me de produção vai chegar (10/12/2026): Controle de Estoque com tag → erp_pedidos e erp_pedidos_estoque.
const COREIA = P({ name: 'coreia', stock_tags: ['sp'], permissions: { controle_estoque: v }, erp: false, erp_movimentacao: true, erp_pedidos: true, erp_pedidos_estoque: true })
const FACTOR = P({ name: 'factor', stock_tags: ['mala', 'eletro', 'cd'], permissions: { controle_estoque: v }, erp: false, erp_movimentacao: true, erp_pedidos: true, erp_pedidos_estoque: true })
// thatcher: também no grupo "Chamados e devoluções" (outros módulos: não fica preso às telas de estoque).
const THATCHER = P({ name: 'thatcher', stock_tags: ['us'], permissions: { controle_estoque: v, chamados: { view: true }, devolucoes: { view: true } }, erp: false, erp_movimentacao: true, erp_pedidos: true, erp_pedidos_estoque: true })
const ADMIN = P({ role: 'admin', stock_tags: ['ci', 'sp'], permissions: { controle_estoque: v }, erp: true, erp_movimentacao: false, erp_pedidos: false, erp_pedidos_estoque: false })
const ADMIN_FORA = P({ role: 'admin', permissions: {}, erp: false, erp_movimentacao: false, erp_pedidos: false, erp_pedidos_estoque: false })
// O servidor de antes (só erp_pedidos_estoque): tudo como era.
const ANTIGO = P({ stock_tags: ['sp'], permissions: { controle_estoque: v }, erp: false, erp_movimentacao: true, erp_pedidos_estoque: true })
// O Pedidos só pela permissão erp_pedidos, sem o Controle de Estoque: continua fora do portal.
const SO_PEDIDOS = P({ stock_tags: ['pi'], permissions: { erp_pedidos: { view: true } }, erp: false, erp_pedidos: true })
const OPERADORES = [COREIA, FACTOR, THATCHER]
const PORTAIS = ['gestaoestoque.com', 'www.gestaoestoque.com']

// ═══════════════════════════════════════════════ middlewares
function middleware(rel, user, host = 'app.hadken.com') {
  const exp = {}
  const params = {
    defineNuxtRouteMiddleware: (f) => f,
    useAuthStore: () => ({ user, fetched: true, isAuthenticated: !!user, fetchMe: async () => {} }),
    useRequestURL: () => new URL(`https://${host}/`),
    navigateTo: (to) => ({ para: to }),
  }
  const nomes = Object.keys(params)
  new Function('exports', 'require', ...nomes, transpile(ler(rel)))(exp, require, ...nomes.map((n) => params[n]))
  return exp.default
}
const rodar = async (rel, u, caminho, host) => {
  const url = new URL(caminho, 'https://local.test')
  const r = await middleware(rel, u, host)({ path: url.pathname, query: Object.fromEntries(url.searchParams), fullPath: caminho })
  return r?.para
}
const ERP = '../middleware/erp.ts', DOMINIO = '../middleware/operator-domain.global.ts', GLOBAL = '../middleware/auth.global.ts'

// ═══════════════════════════════════════════════ a moldura (ErpTelas.vue), rodando o <script setup>
function moldura(caminho, usuario, host, { dentroDeOutra = false } = {}) {
  const { descriptor } = parse(ler('../components/ErpTelas.vue'))
  const body = descriptor.scriptSetup.content.replace(/^import .*$/gm, '')
  const win = { location: { origin: `https://${host}` }, addEventListener: () => {}, removeEventListener: () => {} }
  if (dentroDeOutra) { win.self = win; win.top = {} }
  const montar = []
  const tela = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
    'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver', 'useRequestURL',
    transpile(body) + '\nreturn { atual, abertas, origem, completo, soPedidos, soMovimentacao }')(
    Vue.ref, Vue.computed, Vue.watch, (fn) => montar.push(fn), () => {}, () => Vue.reactive({ path: caminho, query: {} }),
    () => ({ user: usuario }), () => {}, () => ({ api: async () => ({}) }), () => ({ error: () => {} }), win,
    () => Vue.ref('lista'), () => 'lista', class { observe() {} disconnect() {} }, () => ({ hostname: host }))
  for (const fn of montar) fn()
  return tela
}
// O template monta as molduras só com um destes três.
assert.match(parse(ler('../components/ErpTelas.vue')).descriptor.template.content, /<template v-if="completo \|\| soMovimentacao \|\| soPedidos">/)

// ═══════════════════════════════════════════════ a página /erp-pedidos (qual tabela ela desenha)
function paginaPedidos(usuario, host) {
  const { descriptor } = parse(ler('../pages/erp-pedidos.vue'))
  const body = descriptor.scriptSetup.content.replace(/^import .*$/gm, '')
  return new Function('computed', 'definePageMeta', 'useAuthStore', 'useRequestURL',
    transpile(body) + '\nreturn { tabelaComercial, tabelaOperacional }')(
    Vue.computed, () => {}, () => ({ user: usuario }), () => new URL(`https://${host}/erp-pedidos`))
}

// ═══════════════════════════════════════════════ o menu (AppSidebar.vue)
function menu(user, host) {
  const { descriptor } = parse(ler('../components/AppSidebar.vue'))
  let src = descriptor.scriptSetup.content
  const icones = src.match(/import\s*\{([^}]*)\}\s*from\s*'lucide-vue-next'/)[1].split(',').map((s) => s.trim()).filter(Boolean)
  src = src.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '').replace(/import\.meta\.client/g, 'false')
  const params = {
    computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {}, onScopeDispose: () => {},
    ...nav, useState: (k, ini) => Vue.ref(ini()),
    defineProps: () => ({}), withDefaults: (p, d) => ({ ...d, ...p, collapsed: false }), defineEmits: () => () => {},
    useAuthStore: () => ({ user, isAdmin: user.role === 'admin' }), useRoute: () => ({ path: '/' }),
    useRuntimeConfig: () => ({ public: { enableMarketing: false } }), useApi: () => ({ api: async () => ({ count: 0 }) }),
    useRequestURL: () => new URL(`https://${host}/`),
  }
  for (const n of icones) params[n] = {}
  const nomes = Object.keys(params)
  const r = new Function(...nomes, transpile(src, ts.ModuleKind.ESNext) + '\nreturn { visibleSections }')(...nomes.map((n) => params[n]))
  return r.visibleSections.value.flatMap((s) => s.items.map((i) => i.to))
}

;(async () => {
  // ── 1) o operador no gestaoestoque.com abre /erp-pedidos com a moldura do ERP
  for (const host of PORTAIS) {
    for (const u of OPERADORES) {
      const quem = `${u.name} em ${host}`
      assert.equal(await rodar(DOMINIO, u, '/', host), '/erp-pedidos', `${quem}: a raiz do portal é o Pedidos`)
      assert.equal(await rodar(DOMINIO, u, '/tarefas', host), '/erp-pedidos', `${quem}: o resto do portal também`)
      assert.equal(await rodar(DOMINIO, u, '/erp-pedidos', host), undefined, `${quem}: operator-domain deixa`)
      assert.equal(await rodar(ERP, u, '/erp-pedidos', host), undefined, `${quem}: middleware erp deixa`)
      assert.equal(await rodar(GLOBAL, u, '/erp-pedidos', host), undefined, `${quem}: auth.global deixa`)
      // 11/12/2026 (Eduardo: "está aparecendo faturador para os estoques"): o Upload NF saiu do portal para eles.
      assert.equal(await rodar(DOMINIO, u, '/nf-cadastros', host), '/erp-pedidos', `${quem}: o Faturador volta para o Pedidos`)
      const t = moldura('/erp-pedidos', u, host)
      assert.equal(t.soPedidos.value, true, `${quem}: o quadro do Pedidos monta no portal`)
      assert.equal(t.completo.value, false)
      assert.equal(t.atual.value, '/erp-pedidos')
      assert.deepEqual(t.abertas.value, ['/erp-pedidos'])
      assert.equal(t.origem('/erp-pedidos'), '/erp?embed=1#orders/store', 'a mesma tela do ERP')
      // 11/12/2026 (Eduardo: "não aparece a conferência de estoque para eles"): o Estoque monta também no portal.
      assert.equal(moldura('/erp-produtos', u, host).atual.value, '/erp-produtos', `${quem}: o Estoque monta no portal`)
      const pagina = paginaPedidos(u, host)
      assert.equal(pagina.tabelaOperacional.value, false, `${quem}: a PedidosEstoque não aparece mais`)
      assert.equal(pagina.tabelaComercial.value, false)
    }
  }

  // ── 2) /controle-estoque leva a /erp-pedidos (portal e app), também com outros módulos e com o atalho antigo
  for (const u of OPERADORES) {
    for (const atalho of ['/controle-estoque', '/controle-estoque/', '/Controle-Estoque?aba=pedidos&pedido=123']) {
      for (const host of ['app.hadken.com', ...PORTAIS]) {
        assert.equal(await rodar(GLOBAL, u, atalho, host), '/erp-pedidos', `${u.name} ${atalho} em ${host}`)
      }
      for (const host of PORTAIS) assert.equal(await rodar(DOMINIO, u, atalho, host), '/erp-pedidos', `${u.name} portal ${atalho}`)
    }
    // O link antigo da aba Operação também abre o Pedidos (não volta ao Controle).
    assert.equal(await rodar(ERP, u, '/erp-pedidos?aba=operacao&subaba=pedidos&pedido=9'), undefined)
  }

  // ── 3) o menu dele não tem o Controle de Estoque (portal e app)
  for (const host of ['app.hadken.com', ...PORTAIS]) {
    for (const u of [COREIA, FACTOR]) {
      const r = menu(u, host)
      assert.ok(!r.includes('/controle-estoque'), `${u.name} em ${host}: sem Controle de Estoque (${r})`)
      assert.ok(r.includes('/erp-pedidos'), `${u.name} em ${host}: com Pedidos`)
      assert.ok(!r.includes('/nf-cadastros'), `${u.name} em ${host}: sem o Faturador (11/12/2026)`)
    }
  }
  assert.deepEqual(menu(COREIA, 'gestaoestoque.com'), ['/erp-pedidos', '/erp-produtos'])
  assert.deepEqual(menu(COREIA, 'app.hadken.com'), ['/erp-pedidos', '/erp-produtos'])
  const thatcher = menu(THATCHER, 'app.hadken.com')
  assert.ok(!thatcher.includes('/controle-estoque') && thatcher.includes('/erp-pedidos') && thatcher.includes('/chamados'), String(thatcher))
  assert.ok(!thatcher.includes('/devolucoes'), '15/12/2026: Devoluções saiu do menu')

  // ── 4) o administrador fica igual a hoje
  for (const host of PORTAIS) {
    assert.equal(await rodar(DOMINIO, ADMIN, '/', host), '/controle-estoque', 'admin no portal: o Controle de Estoque')
    assert.equal(await rodar(DOMINIO, ADMIN, '/controle-estoque', host), undefined)
    assert.equal(await rodar(ERP, ADMIN, '/erp-pedidos', host), '/controle-estoque', 'o portal não monta o ERP do admin')
    assert.deepEqual(moldura('/erp-pedidos', ADMIN, host).abertas.value, [])
    assert.ok(menu(ADMIN, host).includes('/controle-estoque'), 'M-960 (16/12/2026): o item voltou, só para ele, em Retirar')
  }
  for (const u of [ADMIN, ADMIN_FORA]) {
    assert.equal(await rodar(GLOBAL, u, '/controle-estoque'), undefined, 'admin abre o Controle de Estoque')
    assert.ok(menu(u, 'app.hadken.com').includes('/controle-estoque'), 'M-960: e pelo menu, em Retirar')
  }
  assert.equal(await rodar(ERP, ADMIN, '/erp-pedidos'), undefined)
  assert.equal(moldura('/erp-pedidos', ADMIN, 'app.hadken.com').completo.value, true, 'fora do portal, o completo')
  assert.deepEqual(await rodar(ERP, ADMIN, '/erp-pedidos?aba=operacao'), { path: '/controle-estoque', query: { aba: 'pedidos' } }, 'o link antigo do admin, como antes')

  // ── 5) no app.hadken.com o operador também vai para a tela nova
  for (const u of [COREIA, FACTOR]) {
    for (const r of ['/', '/tarefas', '/onboarding']) assert.equal(await rodar(GLOBAL, u, r), '/erp-pedidos', `${u.name} ${r}`)
    assert.equal(await rodar(GLOBAL, u, '/erp-pedidos'), undefined)
    assert.equal(await rodar(ERP, u, '/erp-pedidos'), undefined)
    const t = moldura('/erp-pedidos', u, 'app.hadken.com')
    assert.equal(t.atual.value, '/erp-pedidos')
    assert.equal(paginaPedidos(u, 'app.hadken.com').tabelaOperacional.value, false)
  }
  // Com outros módulos (thatcher) não fica preso: abre as telas dele, mas sem o Controle de Estoque.
  assert.equal(await rodar(GLOBAL, THATCHER, '/tarefas'), undefined)

  // ── 6) o servidor de antes (sem erp_pedidos): tudo como era
  assert.equal(await rodar(GLOBAL, ANTIGO, '/'), '/controle-estoque')
  assert.equal(await rodar(GLOBAL, ANTIGO, '/controle-estoque'), undefined)
  assert.equal(await rodar(DOMINIO, ANTIGO, '/controle-estoque', 'gestaoestoque.com'), undefined)
  assert.equal(await rodar(DOMINIO, ANTIGO, '/', 'gestaoestoque.com'), '/controle-estoque')
  // 11/12/2026: o item saiu do menu também aqui; o desvio para a página (acima) continua. E o Faturador (Upload NF)
  // saiu do menu do pessoal de armazém (só o administrador e quem tem a tela Faturador no grupo); o Estoque (a
  // Movimentação das tags dele) aparece também no gestaoestoque.com (tests/portal-estoque-1112.cjs).
  assert.deepEqual(menu(ANTIGO, 'gestaoestoque.com'), ['/erp-pedidos', '/erp-produtos'])
  assert.equal(paginaPedidos(ANTIGO, 'gestaoestoque.com').tabelaOperacional.value, true, 'a PedidosEstoque de antes')
  assert.deepEqual(moldura('/erp-pedidos', ANTIGO, 'gestaoestoque.com').abertas.value, [])
  // O Pedidos só pela permissão erp_pedidos (sem o Controle de Estoque): fora do portal, como antes.
  assert.equal(await rodar(DOMINIO, SO_PEDIDOS, '/erp-pedidos', 'gestaoestoque.com'), '/403')
  assert.deepEqual(moldura('/erp-pedidos', SO_PEDIDOS, 'gestaoestoque.com').abertas.value, [])
  assert.equal(moldura('/erp-pedidos', SO_PEDIDOS, 'app.hadken.com').atual.value, '/erp-pedidos')

  // ── 7) /erp que chegou ao site (o Caddy sem o @erp_tela no portal): /403, e nada de moldura dentro de moldura
  for (const host of PORTAIS) {
    for (const c of ['/erp', '/erp/assets/app.js']) assert.equal(await rodar(DOMINIO, COREIA, c, host), '/403', `${c} em ${host}`)
  }
  assert.deepEqual(moldura('/erp-pedidos', COREIA, 'gestaoestoque.com', { dentroDeOutra: true }).abertas.value, [])

  console.log('ok pedidos-estoque-migracao-1012')
})().catch((e) => { console.error(e); process.exit(1) })
