// Run from apps/web: node tests/menu-sem-produtos-controle-1112.cjs
// 11/12/2026 (Eduardo, sobre Operação › Produtos e o Controle de Estoque: "porque em estoque já temos o que ela faz").
// O que este teste trava, com o menu de verdade (AppSidebar.vue) e a navegação de verdade (os middlewares globais na
// ordem do Nuxt, depois os da página, seguindo cada desvio até a tela onde a pessoa fica):
//  · o administrador com o ERP completo (`erp: true`) não vê Produtos nem Controle de Estoque no menu, vê o Estoque;
//    só o item saiu: /produtos abre SEM desvio (com a query dele) e /anuncios continua indo para
//    /produtos?aba=anuncios, porque há botões que só existem lá (Importar do Bling, Importar CSV, Atualizar,
//    Vincular, Sincronizar, Organizar). Não existe desvio de /produtos nem de /anuncios para /erp-produtos;
//  · quem não tem o ERP completo e vê Produtos: com o Estoque novo (israel, londres, marrocos) perde o item, sem ele (jinshi) fica; a página abre;
//  · o operador de estoque continua caindo no Pedidos;
//  · o administrador ainda abre /controle-estoque pelo endereço (sem desvio), e os desvios de antes não mudaram;
//  · nenhum caminho anda em círculo, e a página, as permissões e a API de Produtos continuam.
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

const v = { view: true }
const vt = { view: true, edit: true, delete: true }
const P = (o) => ({ status: 'active', role: 'user', erp: false, erp_movimentacao: false, erp_produtos: false, erp_pedidos: false, erp_pedidos_estoque: false, ...o })
// O dono (como em produção): administrador liberado no ERP, com tags e o Controle de Estoque.
const ADMIN_ERP = P({ name: 'admin-erp', role: 'admin', erp: true, stock_tags: ['ci', 'sp'], permissions: { controle_estoque: vt } })
// Administrador fora da lista do ERP (erp: false): fica como antes, com Produtos.
const ADMIN_FORA = P({ name: 'admin-fora', role: 'admin', permissions: {} })
// Quem vê Produtos sem o ERP completo: como o israel (estoque + Produtos/Anúncios "ver") e como o jinshi (sem estoque).
const ISRAEL = P({
  name: 'israel', stock_tags: ['ci'], erp_movimentacao: true, erp_pedidos: true, erp_pedidos_estoque: true,
  permissions: { controle_estoque: v, produtos: v, anuncios: v, devolucoes: v },
})
const JINSHI = P({ name: 'jinshi', permissions: { produtos: v, anuncios: v, configuracoes: v } })
// O operador de estoque (Controle de Estoque "ver" + tag; o /me de hoje manda erp_pedidos).
const OPERADOR = P({ name: 'operador', stock_tags: ['sp'], permissions: { controle_estoque: v }, erp_movimentacao: true, erp_pedidos: true, erp_pedidos_estoque: true })
// O servidor de antes (sem erp_pedidos): a casa dele ainda é o Controle de Estoque.
const ANTIGO = P({ name: 'antigo', stock_tags: ['sp'], permissions: { controle_estoque: v }, erp_movimentacao: true, erp_pedidos_estoque: true })
const APP = 'app.hadken.com'
const PORTAL = 'gestaoestoque.com'

// ═══════════════════════════════════════════════ o menu (AppSidebar.vue)
function menu(user, host = APP, rota = '/') {
  const { descriptor } = parse(ler('../components/AppSidebar.vue'))
  let src = descriptor.scriptSetup.content
  const icones = src.match(/import\s*\{([^}]*)\}\s*from\s*'lucide-vue-next'/)[1].split(',').map((s) => s.trim()).filter(Boolean)
  src = src.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '').replace(/import\.meta\.client/g, 'false')
  const params = {
    computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {}, onScopeDispose: () => {},
    ...nav, useState: (k, ini) => Vue.ref(ini()),
    defineProps: () => ({}), withDefaults: (p, d) => ({ ...d, ...p, collapsed: false }), defineEmits: () => () => {},
    useAuthStore: () => ({ user, isAdmin: user.role === 'admin' }), useRoute: () => ({ path: rota }),
    useRuntimeConfig: () => ({ public: { enableMarketing: false } }), useApi: () => ({ api: async () => ({ count: 0 }) }),
    useRequestURL: () => new URL(`https://${host}/`),
  }
  for (const n of icones) params[n] = {}
  const nomes = Object.keys(params)
  const r = new Function(...nomes, transpile(src, ts.ModuleKind.ESNext) + '\nreturn { visibleSections, isActive }')(...nomes.map((n) => params[n]))
  const itens = r.visibleSections.value.flatMap((s) => s.items)
  return { rotas: itens.map((i) => i.to), rotulos: itens.map((i) => i.label), ativos: itens.filter((i) => r.isActive(i)).map((i) => i.label) }
}

// ═══════════════════════════════════════════════ a navegação (middlewares globais + da página, desvio a desvio)
function carregarMiddleware(rel, user, host) {
  const exp = {}
  const params = {
    defineNuxtRouteMiddleware: (f) => f,
    useAuthStore: () => ({ user, fetched: true, isAuthenticated: !!user, fetchMe: async () => {} }),
    useRequestURL: () => new URL(`https://${host}/`),
    navigateTo: (to, opcoes) => ({ para: to, opcoes }),
  }
  const nomes = Object.keys(params)
  new Function('exports', 'require', ...nomes, transpile(ler(rel)))(exp, require, ...nomes.map((n) => params[n]))
  return exp.default
}
// O definePageMeta da página (só o objeto, sem rodar o resto do <script setup>).
function metaDaPagina(rel) {
  const src = parse(ler(rel)).descriptor.scriptSetup.content
  const ini = src.indexOf('definePageMeta(')
  if (ini < 0) return {}
  let i = ini + 'definePageMeta('.length
  let fundo = 1
  for (; fundo > 0; i++) { if (src[i] === '(') fundo++; else if (src[i] === ')') fundo-- }
  const arg = src.slice(ini + 'definePageMeta('.length, i - 1)
  const exp = {}
  new Function('exports', 'navigateTo', transpile(`exports.meta = (${arg})`))(exp, (to, opcoes) => ({ para: to, opcoes }))
  return exp.meta
}
const PAGINAS = {
  '/': '../pages/index.vue',
  '/produtos': '../pages/produtos.vue',
  '/anuncios': '../pages/anuncios.vue',
  '/erp-produtos': '../pages/erp-produtos.vue',
  '/erp-pedidos': '../pages/erp-pedidos.vue',
  '/controle-estoque': '../pages/controle-estoque.vue',
  '/tarefas': '../pages/tarefas.vue',
  '/403': '../pages/403.vue',
}
const GLOBAIS = ['admin-segments.global', 'auth.global', 'operator-domain.global']
// Os globais do teste são os da pasta (na ordem do Nuxt, a alfabética): um global novo tem de entrar aqui, para o
// teste continuar seguindo todos os desvios de verdade.
assert.deepEqual(
  fs.readdirSync(path.resolve(__dirname, '../middleware')).filter((f) => /\.global\.ts$/.test(f)).map((f) => f.replace(/\.ts$/, '')).sort(),
  GLOBAIS, 'middleware global novo: acrescente-o em GLOBAIS',
)
// Segue os desvios até a tela onde a pessoa fica. Devolve { fim, query, passos, opcoes } (opcoes do último desvio).
async function navegar(user, endereco, host = APP) {
  let url = new URL(endereco, 'https://local.test')
  const passos = [url.pathname + url.search]
  let opcoes
  for (let hop = 0; hop < 12; hop++) {
    const caminho = url.pathname.replace(/\/+$/, '') || '/'
    const pagina = PAGINAS[caminho.toLowerCase()]
    assert.ok(pagina, `rota sem página no teste: ${caminho}`)
    const meta = metaDaPagina(pagina)
    const to = { path: url.pathname, query: Object.fromEntries(url.searchParams), hash: '', fullPath: url.pathname + url.search, meta }
    const cadeia = [
      ...GLOBAIS.map((n) => carregarMiddleware(`../middleware/${n}.ts`, user, host)),
      ...[].concat(meta.middleware ?? []).map((m) => (typeof m === 'function' ? m : carregarMiddleware(`../middleware/${m}.ts`, user, host))),
    ]
    let desvio
    for (const mw of cadeia) {
      const r = await mw(to)
      if (r?.para !== undefined) { desvio = r; break }
    }
    // A página / só manda para /tarefas no <script setup> (pages/index.vue), depois dos middlewares.
    if (!desvio && caminho === '/') desvio = { para: '/tarefas' }
    if (!desvio) return { fim: caminho, query: Object.fromEntries(url.searchParams), passos, opcoes }
    opcoes = desvio.opcoes
    const p = desvio.para
    if (typeof p === 'string') url = new URL(p, 'https://local.test')
    else {
      url = new URL(p.path, 'https://local.test')
      for (const [k, val] of Object.entries(p.query ?? {})) url.searchParams.set(k, String(val))
    }
    const proximo = url.pathname + url.search
    assert.ok(!passos.includes(proximo), `desvio em círculo para ${user.name} em ${host}: ${[...passos, proximo].join(' → ')}`)
    passos.push(proximo)
  }
  throw new Error(`desvios demais para ${user.name}: ${passos.join(' → ')}`)
}

;(async () => {
  // ── 1) o administrador com o ERP completo: sem Produtos e sem Controle de Estoque no menu; o Estoque no lugar
  {
    const m = menu(ADMIN_ERP)
    assert.ok(!m.rotas.includes('/produtos') && !m.rotulos.includes('Produtos'), `sem Produtos: ${m.rotulos}`)
    assert.ok(!m.rotas.includes('/controle-estoque') && !m.rotulos.includes('Controle de Estoque'), `sem Controle: ${m.rotulos}`)
    assert.deepEqual(m.rotas.slice(0, 2), ['/erp-produtos', '/erp-pedidos'], 'Operação começa no Estoque e no Pedidos')
    assert.deepEqual(menu(ADMIN_ERP, APP, '/erp-produtos').ativos, ['Estoque'])
    const portal = menu(ADMIN_ERP, PORTAL)
    assert.ok(!portal.rotas.includes('/produtos') && !portal.rotas.includes('/controle-estoque'), `portal: ${portal.rotas}`)

    // Só o item saiu do menu. /produtos abre pelo endereço SEM desvio, com a query dele (os botões que só existem
    // lá continuam alcançáveis), como o Controle de Estoque para o administrador.
    for (const [endereco, query] of [
      ['/produtos', {}], ['/produtos/', {}], ['/produtos?dept=mala', { dept: 'mala' }],
      ['/produtos?aba=anuncios&dept=mala', { aba: 'anuncios', dept: 'mala' }],
    ]) {
      const r = await navegar(ADMIN_ERP, endereco)
      assert.equal(r.fim, '/produtos', `${endereco}: sem desvio para o Estoque (${r.passos.join(' → ')})`)
      assert.equal(r.passos.length, 1, `${endereco}: sem desvio (${r.passos.join(' → ')})`)
      assert.deepEqual(r.query, query, `${endereco}: a query fica`)
    }
    // /anuncios (favorito antigo) continua indo para a aba Anúncios de Produtos, com a query, como antes de 11/12.
    for (const [endereco, query] of [['/anuncios', { aba: 'anuncios' }], ['/anuncios?dept=celular', { dept: 'celular', aba: 'anuncios' }]]) {
      const r = await navegar(ADMIN_ERP, endereco)
      assert.equal(r.fim, '/produtos', `${endereco}: ${r.passos.join(' → ')}`)
      assert.deepEqual(r.query, query, `${endereco}: a aba Anúncios, com a query`)
      assert.equal(r.passos.length, 2, `${endereco}: um desvio só, o de sempre (${r.passos.join(' → ')})`)
      assert.deepEqual(r.opcoes, { replace: true })
    }
    // Aberta pelo endereço, a página não marca item nenhum do menu (nem o Estoque por engano).
    assert.deepEqual(menu(ADMIN_ERP, APP, '/produtos').ativos, [])
    assert.deepEqual(menu(ADMIN_ERP, APP, '/anuncios').ativos, [])
    assert.equal((await navegar(ADMIN_ERP, '/erp-produtos')).fim, '/erp-produtos', 'o Estoque abre direto')
    assert.equal((await navegar(ADMIN_ERP, '/erp-pedidos')).fim, '/erp-pedidos')
    // Controle de Estoque: pelo endereço continua abrindo, sem desvio.
    for (const endereco of ['/controle-estoque', '/controle-estoque?aba=envios']) {
      const r = await navegar(ADMIN_ERP, endereco)
      assert.equal(r.fim, '/controle-estoque', endereco)
      assert.equal(r.passos.length, 1, `${endereco}: sem desvio`)
    }
    // No gestaoestoque.com tudo como antes: a casa do administrador é o Controle de Estoque.
    for (const endereco of ['/', '/produtos', '/anuncios', '/controle-estoque', '/erp-pedidos']) {
      assert.equal((await navegar(ADMIN_ERP, endereco, PORTAL)).fim, '/controle-estoque', `portal ${endereco}`)
    }
  }

  // ── 2) o administrador fora do ERP: Produtos fica (item e página); o Controle só pelo endereço
  {
    const m = menu(ADMIN_FORA)
    assert.equal(m.rotas[0], '/produtos', 'Produtos continua o primeiro item')
    assert.ok(!m.rotas.includes('/erp-produtos'), 'sem o ERP, sem o Estoque')
    assert.ok(!m.rotas.includes('/controle-estoque'), 'o Controle de Estoque saiu do menu de todos')
    assert.deepEqual(menu(ADMIN_FORA, APP, '/anuncios').ativos, ['Produtos'], 'o item fica marcado em /anuncios, como antes')
    assert.equal((await navegar(ADMIN_FORA, '/produtos?dept=mala')).fim, '/produtos')
    const anuncios = await navegar(ADMIN_FORA, '/anuncios?dept=celular')
    assert.equal(anuncios.fim, '/produtos')
    assert.deepEqual(anuncios.query, { dept: 'celular', aba: 'anuncios' }, '/anuncios leva à aba Anúncios, como antes')
    assert.equal((await navegar(ADMIN_FORA, '/controle-estoque')).fim, '/controle-estoque')
    // Sem tabela em Pedidos, a tela dele continua sendo o Controle de Estoque (middleware erp, sem mudança).
    assert.equal((await navegar(ADMIN_FORA, '/erp-pedidos')).fim, '/controle-estoque')
  }

  // ── 3) quem vê Produtos sem o ERP completo. 11/12/2026 (Eduardo: "o marrocos ainda aparece produtos"): quem tem
  // o Estoque novo (israel, londres, marrocos) perde o item Produtos; quem não tem nenhum Estoque (jinshi) fica com
  // ele. A página continua abrindo pelo endereço para os dois.
  {
    const m = menu(ISRAEL)
    assert.ok(!m.rotas.includes('/produtos') && !m.rotulos.includes('Produtos'), `israel: sem Produtos (${m.rotulos})`)
    assert.ok(m.rotas.includes('/erp-produtos'), 'israel: com o Estoque')
  }
  assert.ok(menu(JINSHI).rotas.includes('/produtos'), 'jinshi (sem Estoque): continua com Produtos')
  for (const u of [ISRAEL, JINSHI]) {
    const m = menu(u)
    assert.ok(!m.rotas.includes('/controle-estoque'), `${u.name}: sem Controle de Estoque`)
    for (const endereco of ['/produtos', '/produtos?aba=anuncios']) {
      const r = await navegar(u, endereco)
      assert.equal(r.fim, '/produtos', `${u.name} ${endereco}: ${r.passos.join(' → ')}`)
      assert.equal(r.passos.length, 1, `${u.name} ${endereco}: sem desvio`)
    }
    const anuncios = await navegar(u, '/anuncios')
    assert.equal(anuncios.fim, '/produtos')
    assert.deepEqual(anuncios.query, { aba: 'anuncios' })
  }
  assert.ok(menu(ISRAEL).rotas.includes('/erp-produtos'), 'o israel continua com o Estoque das tags dele')
  // O israel trabalha no Pedidos: o Controle de Estoque (endereço antigo) continua levando para lá.
  assert.equal((await navegar(ISRAEL, '/controle-estoque')).fim, '/erp-pedidos')

  // ── 4) o operador de estoque continua caindo no Pedidos (app e portal), sem Produtos nem Controle no menu
  for (const host of [APP, PORTAL, 'www.gestaoestoque.com']) {
    for (const endereco of ['/', '/tarefas', '/produtos', '/anuncios', '/controle-estoque', '/controle-estoque?aba=pedidos']) {
      const r = await navegar(OPERADOR, endereco, host)
      assert.equal(r.fim, '/erp-pedidos', `operador ${endereco} em ${host}: ${r.passos.join(' → ')}`)
    }
    const m = menu(OPERADOR, host)
    assert.ok(m.rotas.includes('/erp-pedidos') && !m.rotas.includes('/controle-estoque') && !m.rotas.includes('/produtos'), `${host}: ${m.rotas}`)
  }
  // 11/12/2026 (Eduardo: "está aparecendo faturador para os estoques"): sem o Faturador (Upload NF) também.
  assert.deepEqual(menu(OPERADOR).rotas, ['/erp-pedidos', '/erp-produtos'])
  // E o Estoque (a Movimentação das tags dele) aparece também no gestaoestoque.com (tests/portal-estoque-1112.cjs).
  assert.deepEqual(menu(OPERADOR, PORTAL).rotas, ['/erp-pedidos', '/erp-produtos'])
  // O servidor de antes (sem erp_pedidos): a casa dele continua o Controle de Estoque (sem círculo), só sem o item.
  for (const host of [APP, PORTAL]) {
    assert.equal((await navegar(ANTIGO, '/', host)).fim, '/controle-estoque', `antigo em ${host}`)
    assert.equal((await navegar(ANTIGO, '/produtos', host)).fim, '/controle-estoque')
    assert.ok(!menu(ANTIGO, host).rotas.includes('/controle-estoque'))
  }

  // ── 5) o que fica: a página Produtos, a do Controle, as permissões e a API (nada apagado)
  const sidebar = ler('../components/AppSidebar.vue')
  assert.doesNotMatch(sidebar, /label: 'Controle de Estoque'/, 'o item saiu do menu')
  assert.doesNotMatch(sidebar, /to: '\/controle-estoque'/)
  assert.doesNotMatch(sidebar, /\bWarehouse\b/, 'o ícone dele não fica sobrando')
  assert.match(sidebar, /\{ to: '\/produtos', label: 'Produtos', icon: Package, resource: 'produtos', match: \['\/produtos', '\/anuncios'\], foraDoErpCompleto: true \}/)
  assert.match(sidebar, /if \(it\.foraDoErpCompleto && \(auth\.user\?\.erp === true \|\| soMovimentacao\.value\)\) return false/)
  for (const rel of ['../pages/produtos.vue', '../pages/controle-estoque.vue', '../components/ProdutosAnunciosPainel.vue']) {
    assert.ok(fs.existsSync(path.resolve(__dirname, rel)), `${rel} continua`)
  }
  // /produtos e /anuncios com os middlewares de antes de 11/12: só a permissão (e, em /anuncios, a ida para a aba).
  assert.deepEqual(metaDaPagina('../pages/produtos.vue'), {
    middleware: ['permission'],
    permissionAny: [{ resource: 'produtos', action: 'view' }, { resource: 'anuncios', action: 'view' }],
  }, 'Produtos sem desvio: só a permissão')
  const metaAnuncios = metaDaPagina('../pages/anuncios.vue')
  assert.deepEqual(metaAnuncios.permission, { resource: 'anuncios', action: 'view' })
  assert.equal(metaAnuncios.middleware.length, 2)
  assert.equal(metaAnuncios.middleware[0], 'permission')
  assert.deepEqual(
    metaAnuncios.middleware[1]({ query: { dept: 'mala' }, hash: '' }),
    { para: { path: '/produtos', query: { dept: 'mala', aba: 'anuncios' }, hash: '' }, opcoes: { replace: true } },
  )
  assert.deepEqual(metaDaPagina('../pages/controle-estoque.vue'), { middleware: ['permission'], permission: { resource: 'controle_estoque', action: 'view' } }, 'o Controle sem desvio novo')
  assert.deepEqual(metaDaPagina('../pages/erp-produtos.vue'), { middleware: ['erp'] }, 'o Estoque nunca volta para /produtos')
  const can = ler('../composables/useCan.ts')
  for (const r of ['produtos', 'anuncios', 'controle_estoque']) assert.match(can, new RegExp(`'${r}'`), `a permissão ${r} continua`)
  for (const rota of ['@router.get("/products", ', '@router.get("/products/departamentos", ']) {
    assert.ok(ler('../../api/app/routers/products.py').includes(rota), `a API de Produtos continua (${rota})`)
  }
  // Sem desvio de Produtos para o Estoque: o middleware produtos-no-estoque não existe, e as duas páginas (o
  // <script setup> inteiro, não só o definePageMeta seguido acima) não mandam ninguém para /erp-produtos.
  assert.ok(!fs.existsSync(path.resolve(__dirname, '../middleware/produtos-no-estoque.ts')), 'o desvio de Produtos para o Estoque não volta')
  for (const rel of ['../pages/produtos.vue', '../pages/anuncios.vue']) {
    const src = ler(rel)
    assert.doesNotMatch(src, /produtos-no-estoque|produtosNoEstoque/, `${rel}: sem o middleware do desvio`)
    assert.doesNotMatch(src, /(?:navigateTo|\.push|\.replace)\([^)]*\/erp-produtos/, `${rel}: não manda ninguém para o Estoque`)
  }

  console.log('ok menu-sem-produtos-controle-1112')
})().catch((e) => { console.error(e); process.exit(1) })
