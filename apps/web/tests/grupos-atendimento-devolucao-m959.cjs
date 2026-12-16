// Run from apps/web: node tests/grupos-atendimento-devolucao-m959.cjs
// M-959 (Prévia 167, parte D1, 16/12/2026): o Atendimento por subaba e Pedidos › Devolução pelos grupos, no menu de
// verdade (AppSidebar.vue) e na navegação de verdade (os middlewares globais na ordem do Nuxt e os da página, desvio a
// desvio). O /me de cada pessoa é o que o servidor devolve com os grupos de 16/12/2026 e a migração 0670
// (tests/test_grupos_migration_m959.py e tests/test_grupos_atendimento_devolucao_m959.py). O que trava:
//  · Vendas, Churchill, Cairo SA, o thatcher, o dono (sem grupo) e o administrador continuam com o Atendimento;
//  · os operadores de estoque continuam sem ele, com Pedidos e Estoque, no app e no gestaoestoque.com;
//  · quem só tem Devoluções ganha o item Pedidos e entra em /erp-pedidos; em mais nenhuma tela do ERP;
//  · quem só tem as Métricas ou a Garantia entra no Atendimento; quem não tem nada, não.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const transpile = (src, module = ts.ModuleKind.CommonJS) =>
  ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module, esModuleInterop: true } }).outputText
const rodar = (codigo, params) => new Function(...Object.keys(params), codigo)(...Object.values(params))
const nav = (() => { const exp = {}; rodar(transpile(ler('../lib/navGroups.ts')), { exports: exp, require }); return exp })()

const APP = 'app.hadken.com'
const PORTAL = 'gestaoestoque.com'
const v = { view: true, edit: false, delete: false }
const telas = (texto) => Object.fromEntries(texto.split(' ').filter(Boolean).map((k) => [k, v]))
const TRES = ['caixa', 'garantia', 'metricas']
const AT = 'atendimento_caixa atendimento_metricas'
// `abas` = as subabas do Atendimento no /me; `atendimento` acompanha (services/atendimento/acesso.pode_ver).
const P = (name, permissoes, tags, abas, o = {}) => ({
  name, status: 'active', role: 'user', stock_tags: tags, permissions: telas(permissoes), atendimento: abas.length > 0, atendimento_abas: abas,
  erp: false, erp_movimentacao: false, erp_produtos: false, erp_pedidos_estoque: false, erp_pedidos: false, erp_devolucao: false, ...o,
})
const ESTOQUE = { erp_movimentacao: true, erp_pedidos_estoque: true, erp_pedidos: true }
const COM_GRUPO = [
  P('vendas', `${AT} controle_estoque erp_pedidos estoque_produtos devolucoes chamados logistica tabela_precos`, ['ci', 'sp'], TRES, { ...ESTOQUE, erp_produtos: true, erp_devolucao: true }),
  P('churchill', `${AT} controle_estoque erp_pedidos devolucoes chamados margem`, ['ci', 'sp'], TRES, { ...ESTOQUE, erp_devolucao: true }),
  P('cairo sa', `${AT} controle_estoque erp_pedidos devolucoes chamados cadastro nf_faturador`, ['ci', 'sp'], TRES, { ...ESTOQUE, erp_devolucao: true }),
  P('thatcher', `${AT} controle_estoque estoque_produtos devolucoes chamados`, ['dv'], TRES, { ...ESTOQUE, erp_produtos: true, erp_devolucao: true }),
]
const DONO = P('o dono, sem grupo', '', null, TRES)
const ADMIN = P('administrador', '', null, TRES, { role: 'admin', erp: true })
const OPERADOR = P('operador', `${AT} controle_estoque`, ['ra'], [], ESTOQUE)
const SO_DEVOLUCAO = P('só Devoluções', 'devolucoes', null, [], { erp_devolucao: true })
const SO_METRICAS = P('só Métricas', 'atendimento_metricas', null, ['metricas'])
const SO_GARANTIA = P('só Garantia', 'garantias', null, ['garantia'])
const NADA = P('sem grupo', '', null, [])

// ═══════════════════════════════════════════════ o menu
function menu(user, host = APP) {
  let src = parse(ler('../components/AppSidebar.vue')).descriptor.scriptSetup.content
  const icones = src.match(/import\s*\{([^}]*)\}\s*from\s*'lucide-vue-next'/)[1].split(',').map((s) => s.trim()).filter(Boolean)
  src = src.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '').replace(/import\.meta\.client/g, 'false')
  const r = rodar(transpile(src, ts.ModuleKind.ESNext) + '\nreturn { visibleSections }', {
    computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {}, onScopeDispose: () => {},
    ...nav, useState: (k, ini) => Vue.ref(ini()),
    defineProps: () => ({}), withDefaults: (p, d) => ({ ...d, ...p, collapsed: false }), defineEmits: () => () => {},
    useAuthStore: () => ({ user, isAdmin: user.role === 'admin' }), useRoute: () => ({ path: '/' }),
    useRuntimeConfig: () => ({ public: { enableMarketing: false } }), useApi: () => ({ api: async () => ({ count: 0 }) }),
    useRequestURL: () => new URL(`https://${host}/`), ...Object.fromEntries(icones.map((n) => [n, {}])),
  })
  return r.visibleSections.value.flatMap((s) => s.items).map((i) => i.to)
}

// ═══════════════════════════════════════════════ a navegação
const middleware = (nome, user, host) => {
  const exp = {}
  rodar(transpile(ler(`../middleware/${nome}.ts`)), {
    exports: exp, require, defineNuxtRouteMiddleware: (f) => f, navigateTo: (para) => ({ para }),
    useAuthStore: () => ({ user, fetched: true, isAuthenticated: true, fetchMe: async () => {} }), useRequestURL: () => new URL(`https://${host}/`),
  })
  return exp.default
}
// página → os middlewares dela, conferidos no arquivo (uma página que troque de trava quebra o teste).
const PAGINAS = { '/': [], '/tarefas': [], '/403': [], '/controle-estoque': [], '/erp-pedidos': ['erp'], '/erp-produtos': ['erp'], '/atendimento': ['atendimento'] }
for (const [rota, quais] of Object.entries(PAGINAS)) {
  if (quais.length) assert.match(ler(`../pages${rota}.vue`), new RegExp(`definePageMeta\\(\\{ middleware: \\['${quais[0]}'\\] \\}\\)`), rota)
}
const GLOBAIS = fs.readdirSync(path.resolve(__dirname, '../middleware')).filter((f) => /\.global\.ts$/.test(f)).sort().map((f) => f.replace(/\.ts$/, ''))
async function abrir(user, endereco, host = APP) {
  const passos = [endereco]
  for (;;) {
    const aqui = passos.at(-1)
    assert.ok(PAGINAS[aqui], `rota sem página no teste: ${aqui}`)
    let desvio
    for (const nome of [...GLOBAIS, ...PAGINAS[aqui]]) {
      const r = await middleware(nome, user, host)({ path: aqui, query: {}, hash: '', fullPath: aqui, meta: {} })
      if (r?.para !== undefined) { desvio = r.para; break }
    }
    if (!desvio) return aqui
    const proximo = typeof desvio === 'string' ? desvio : desvio.path
    assert.ok(!passos.includes(proximo), `${user.name}: desvio em círculo ${[...passos, proximo].join(' → ')}`)
    passos.push(proximo)
  }
}

;(async () => {
  // ── 1) ninguém perde tela: quem via o Atendimento continua com o item e a página
  for (const u of [...COM_GRUPO, DONO, ADMIN]) {
    assert.ok(menu(u).includes('/atendimento'), `${u.name}: o item Atendimento`)
    assert.equal(await abrir(u, '/atendimento'), '/atendimento', u.name)
  }
  for (const u of COM_GRUPO) {
    assert.ok(menu(u).includes('/erp-pedidos') && menu(u).includes('/erp-produtos'), u.name)
    assert.equal(await abrir(u, '/erp-pedidos'), '/erp-pedidos', u.name)
    assert.equal(await abrir(u, '/erp-pedidos', PORTAL), '/erp-pedidos', `${u.name} no portal`)
    assert.equal(await abrir(u, '/tarefas'), '/tarefas', `${u.name}: não vira operador`)
  }
  assert.equal(await abrir(DONO, '/erp-pedidos'), '/403', 'o dono sem grupo continua sem o Pedidos')
  assert.ok(!menu(DONO).includes('/erp-pedidos'))

  // ── 2) o operador de estoque, com as duas chaves do grupo Estoque gravadas, fica igual
  for (const host of [APP, PORTAL]) {
    assert.deepEqual(menu(OPERADOR, host), ['/erp-pedidos', '/erp-produtos'], host)
    for (const endereco of ['/', '/tarefas', '/atendimento']) assert.equal(await abrir(OPERADOR, endereco, host), '/erp-pedidos', `${host} ${endereco}`)
  }

  // ── 3) quem só tem Devoluções: o item Pedidos e /erp-pedidos, e nada mais do ERP
  {
    const m = menu(SO_DEVOLUCAO)
    assert.ok(m.includes('/erp-pedidos') && !m.includes('/erp-produtos') && !m.includes('/atendimento'), m.join())
    assert.equal(await abrir(SO_DEVOLUCAO, '/erp-pedidos'), '/erp-pedidos')
    assert.equal(await abrir(SO_DEVOLUCAO, '/erp-produtos'), '/403')
    assert.equal(await abrir(SO_DEVOLUCAO, '/atendimento'), '/403')
    // O portal do estoque continua só de quem tem o Controle de Estoque.
    assert.equal(await abrir(SO_DEVOLUCAO, '/erp-pedidos', PORTAL), '/403')
    assert.ok(!menu(SO_DEVOLUCAO, PORTAL).includes('/erp-pedidos'))
    // Com a tag de estoque também (não vira operador: Devoluções é outra tela).
    assert.equal(await abrir({ ...SO_DEVOLUCAO, stock_tags: ['pi'] }, '/erp-pedidos'), '/erp-pedidos')
  }

  // ── 4) uma subaba basta para o Atendimento; sem nenhuma, nem o item nem a página
  for (const u of [SO_METRICAS, SO_GARANTIA]) {
    assert.ok(menu(u).includes('/atendimento') && !menu(u).includes('/erp-pedidos'), u.name)
    assert.equal(await abrir(u, '/atendimento'), '/atendimento', u.name)
  }
  assert.ok(!menu(NADA).includes('/atendimento') && !menu(NADA).includes('/erp-pedidos'))
  assert.equal(await abrir(NADA, '/atendimento'), '/403')
  assert.equal(await abrir(NADA, '/erp-pedidos'), '/403')

  // ── 5) a moldura do ERP monta para quem só tem a Devolução, fora do portal (o resto abre com cliques na prévia)
  const molduras = ler('../components/ErpTelas.vue')
  const soPedidos = molduras.match(/const soPedidos = computed\(\(\) => ([\s\S]*?)\)\n\/\//)[1]
  const monta = (user, portalEstoque) => rodar(`return ${soPedidos}`, {
    completo: { value: false }, dentroDeMoldura: false, portalEstoque, auth: { user },
  })
  assert.equal(monta(SO_DEVOLUCAO, false), true)
  assert.equal(monta(SO_DEVOLUCAO, true), false)
  assert.equal(monta(OPERADOR, true), true)
  assert.equal(monta(NADA, false), false)

  console.log('ok grupos-atendimento-devolucao-m959')
})().catch((e) => { console.error(e); process.exit(1) })
