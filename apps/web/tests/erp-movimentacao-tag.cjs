// Run from apps/web: node tests/erp-movimentacao-tag.cjs
// M-258 (dono, 02/12/2026: "Cada tag vai poder ver apenas a sua movimentação"): o Estoque (/erp-produtos)
// abre também para quem o /me devolve com `erp_movimentacao: true` (não administrador, Controle de
// Estoque "ver" e tag; a tela do ERP mostra só a aba Movimentação). O Pedidos (/erp-pedidos) não.
// O que este teste trava, com o código de verdade:
//  · middleware/erp.ts: completo nas duas páginas; só Movimentação, só no Estoque; o resto, 403;
//  · middleware/auth.global.ts: o operador de estoque (só Controle de Estoque) passa a abrir o Estoque,
//    e só ele; sem erp_movimentacao, continua preso ao Controle de Estoque;
//  · AppSidebar.vue: o operador ganha só o item "Estoque"; quem tem outras permissões também o vê;
//    no gestaoestoque.com, como hoje (sem o item); o completo, como hoje.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse } = require('vue/compiler-sfc')

const transpile = (src, module = ts.ModuleKind.CommonJS) =>
  ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module, esModuleInterop: true } }).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const nav = (() => { const exp = {}; new Function('exports', 'require', transpile(ler('../lib/navGroups.ts')))(exp, require); return exp })()

const v = { view: true }
const P = (o) => ({ status: 'active', role: 'user', ...o })
const ADMIN_LIBERADO = P({ role: 'admin', erp: true, erp_movimentacao: false })
const ADMIN_FORA = P({ role: 'admin', erp: false, erp_movimentacao: false })
const OPERADOR_PI = P({ stock_tags: ['pi'], permissions: { controle_estoque: { view: true, edit: true } }, erp: false, erp_movimentacao: true })
const OPERADOR_SEM = P({ stock_tags: ['pi'], permissions: { controle_estoque: v }, erp: false, erp_movimentacao: false })
// 05/12/2026: a aba Produtos só para consultar (permissão estoque_produtos → erp_produtos).
// Só a permissão nova, sem o Controle de Estoque: a tela dele é o Estoque.
const SO_ESTOQUE = P({ stock_tags: ['pi'], permissions: { estoque_produtos: v }, erp: false, erp_movimentacao: false, erp_produtos: true })
const SO_PRODUTOS = P({ stock_tags: ['pi'], permissions: { controle_estoque: v, estoque_produtos: v }, erp: false, erp_movimentacao: false, erp_produtos: true })
// 09/12/2026 (Marco, os grupos): o Pedidos só para consultar (permissão erp_pedidos → erp_pedidos no /me).
const OPERADOR_PEDIDOS = P({ stock_tags: ['pi'], permissions: { controle_estoque: { view: true, edit: true }, erp_pedidos: v }, erp: false, erp_movimentacao: true, erp_pedidos: true })
const SO_PEDIDOS = P({ stock_tags: ['pi'], permissions: { erp_pedidos: v }, erp: false, erp_movimentacao: false, erp_pedidos: true })
const SUPERVISOR_PEDIDOS = P({ stock_tags: ['sp'], permissions: { controle_estoque: v, devolucoes: v, erp_pedidos: v }, erp: false, erp_movimentacao: true, erp_pedidos: true })
const SUPERVISOR = P({ stock_tags: ['sp', 'ci'], permissions: { controle_estoque: v, devolucoes: v }, erp: false, erp_movimentacao: true })

// ═══════════════════════════════════════════════ middleware/erp.ts
function middleware(rel, auth) {
  const exp = {}
  const params = {
    defineNuxtRouteMiddleware: (f) => f,
    useAuthStore: () => auth,
    navigateTo: (to) => ({ para: to }),
  }
  const nomes = Object.keys(params)
  new Function('exports', 'require', ...nomes, transpile(ler(rel)))(exp, require, ...nomes.map((n) => params[n]))
  return exp.default
}
{
  const erp = (u, path) => middleware('../middleware/erp.ts', { user: u })({ path })
  for (const p of ['/erp-produtos', '/erp-pedidos']) assert.equal(erp(ADMIN_LIBERADO, p), undefined, `completo: ${p}`)
  assert.equal(erp(OPERADOR_PI, '/erp-produtos'), undefined, 'só Movimentação: o Estoque abre')
  assert.equal(erp(SUPERVISOR, '/erp-produtos'), undefined)
  assert.equal(erp(SO_PRODUTOS, '/erp-produtos'), undefined, 'só a Produtos de consulta: o Estoque abre')
  assert.deepEqual(erp(SO_PRODUTOS, '/erp-pedidos'), { para: '/403' })
  assert.deepEqual(erp(OPERADOR_PI, '/erp-pedidos'), { para: '/403' }, 'só Movimentação: o Pedidos não')
  // 09/12/2026: com o erp_pedidos, o Pedidos abre; e só ele (o Estoque segue pelas suas próprias chaves).
  for (const u of [OPERADOR_PEDIDOS, SO_PEDIDOS, SUPERVISOR_PEDIDOS]) assert.equal(erp(u, '/erp-pedidos'), undefined)
  assert.equal(erp(OPERADOR_PEDIDOS, '/erp-produtos'), undefined)
  assert.deepEqual(erp(SO_PEDIDOS, '/erp-produtos'), { para: '/403' }, 'só o Pedidos: o Estoque não')
  for (const u of [ADMIN_FORA, OPERADOR_SEM]) {
    assert.deepEqual(erp(u, '/erp-produtos'), { para: '/403' })
    assert.deepEqual(erp(u, '/erp-pedidos'), { para: '/403' })
  }
  assert.deepEqual(erp(null, '/erp-produtos'), { para: '/login' })
  // As duas páginas deixam o middleware erp decidir (sem o 'admin'; a do Pedidos, desde 09/12/2026).
  assert.match(ler('../pages/erp-produtos.vue'), /definePageMeta\(\{ middleware: \['erp'\] \}\)/)
  assert.match(ler('../pages/erp-pedidos.vue'), /definePageMeta\(\{ middleware: \['erp'\] \}\)/)
  // A ajuda: quem não tem `erp` (só a Movimentação) vê sempre a da Movimentação (nada de custo, Incluir, cadastro).
  assert.match(ler('../pages/erp-produtos.vue'), /useAjuda\(\(\) => \(auth\.user\?\.erp !== true \? \(auth\.user\?\.erp_produtos === true && telaProdutos\.value !== 'movimentacao' \? AJUDA_CONSULTA : AJUDA_MOVIMENTACAO\) : /)
  // A moldura: só o Estoque nesse nível, e ele não abre cadastro, pedido nem fotos (M-304 item 8).
  const telas = ler('../components/ErpTelas.vue')
  assert.match(telas, /function abrirProduto\(sku: string\) \{\n  if \(!completo\.value\) return false/)
  assert.match(telas, /function aoMensagem\(evento: MessageEvent\) \{\n  if \(!completo\.value\) return/)
  assert.match(telas, /function aoMensagemMidias\(evento: MessageEvent\) \{\n  if \(!completo\.value && !soProdutos\.value\) return/)
  // Na consulta, as fotos abrem só para ver (sem enviar), e os quadros do cadastro não abrem.
  assert.match(telas, /if \(!completo\.value\) linha\.pode_editar = false/)
  assert.match(telas, /if \('quadro' in evento\.data\) \{\n    if \(!completo\.value\) return/)
}

// ═══════════════════════════════════════════════ AppSidebar.vue (o menu de verdade)
function montarMenu(user, { host, servidor } = {}) {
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
  }
  // No servidor (SSR) não há window: o host vem do useRequestURL, como no Nuxt.
  if (servidor) params.useRequestURL = () => new URL(`https://${servidor}/erp-produtos`)
  for (const n of icones) params[n] = {}
  const nomes = Object.keys(params)
  const antes = globalThis.window
  if (host) globalThis.window = { location: { hostname: host } }
  try {
    return new Function(...nomes, transpile(src, ts.ModuleKind.ESNext) + '\nreturn { visibleSections }')(...nomes.map((n) => params[n]))
  } finally {
    if (host) { if (antes === undefined) delete globalThis.window; else globalThis.window = antes }
  }
}
const rotas = (u, o) => montarMenu(u, o).visibleSections.value.flatMap((s) => s.items.map((i) => i.to))
function menu() {
  assert.deepEqual(rotas(OPERADOR_PI), ['/controle-estoque', '/erp-produtos', '/nf-cadastros'], 'o operador ganha só o item Estoque')
  assert.deepEqual(rotas(SO_ESTOQUE), ['/erp-produtos'], 'sem o Controle de Estoque, só o Estoque')
  assert.deepEqual(montarMenu(OPERADOR_PI).visibleSections.value[0].items.map((i) => i.label), ['Controle de Estoque', 'Estoque', 'Faturador'])
  assert.deepEqual(rotas(OPERADOR_SEM), ['/controle-estoque', '/nf-cadastros'], 'sem erp_movimentacao: como hoje')
  assert.deepEqual(rotas(SO_PRODUTOS), ['/controle-estoque', '/erp-produtos', '/nf-cadastros'], 'a permissão nova não abre o menu inteiro')
  assert.deepEqual(rotas(OPERADOR_PI, { host: 'gestaoestoque.com' }), ['/controle-estoque', '/nf-cadastros'], 'gestaoestoque.com: sem o item')
  assert.deepEqual(rotas(OPERADOR_PI, { host: 'www.gestaoestoque.com' }), ['/controle-estoque', '/nf-cadastros'])
  // SSR: o servidor desenha o mesmo menu que o navegador (sem window; o host da requisição).
  assert.equal(typeof globalThis.window, 'undefined')
  assert.deepEqual(rotas(OPERADOR_PI, { servidor: 'gestaoestoque.com' }), ['/controle-estoque', '/nf-cadastros'], 'SSR no gestaoestoque.com: sem o item')
  assert.deepEqual(rotas(OPERADOR_PI, { servidor: 'app.hadken.com' }), ['/controle-estoque', '/erp-produtos', '/nf-cadastros'], 'SSR no app: com o item')
  // O useRequestURL vale mesmo com um window de outro host (o do Nuxt manda).
  assert.deepEqual(rotas(OPERADOR_PI, { servidor: 'gestaoestoque.com', host: 'app.hadken.com' }), ['/controle-estoque', '/nf-cadastros'])
  // 09/12/2026: o operador com o Pedidos de consulta ganha o item "Pedidos" depois do Estoque; só com ele, só ele;
  // no gestaoestoque.com, como hoje; quem tem o menu inteiro também o vê.
  assert.deepEqual(rotas(OPERADOR_PEDIDOS), ['/controle-estoque', '/erp-produtos', '/erp-pedidos', '/nf-cadastros'])
  assert.deepEqual(montarMenu(OPERADOR_PEDIDOS).visibleSections.value[0].items.map((i) => i.label), ['Controle de Estoque', 'Estoque', 'Pedidos', 'Faturador'])
  assert.deepEqual(rotas(SO_PEDIDOS), ['/erp-pedidos'], 'sem o Controle de Estoque, só o Pedidos')
  assert.deepEqual(rotas(OPERADOR_PEDIDOS, { host: 'gestaoestoque.com' }), ['/controle-estoque', '/nf-cadastros'], 'gestaoestoque.com: sem o item')
  assert.deepEqual(rotas(OPERADOR_PEDIDOS, { servidor: 'gestaoestoque.com' }), ['/controle-estoque', '/nf-cadastros'])
  const supPedidos = rotas(SUPERVISOR_PEDIDOS)
  assert.ok(supPedidos.includes('/erp-produtos') && supPedidos.includes('/erp-pedidos'), JSON.stringify(supPedidos))
  assert.ok(!rotas(SUPERVISOR_PEDIDOS, { host: 'gestaoestoque.com' }).includes('/erp-pedidos'))
  // Quem tem outras permissões (o menu inteiro) também vê o Estoque, mas não o Pedidos.
  const sup = rotas(SUPERVISOR)
  assert.ok(sup.includes('/erp-produtos') && !sup.includes('/erp-pedidos'), JSON.stringify(sup))
  assert.ok(!rotas(SUPERVISOR, { host: 'gestaoestoque.com' }).includes('/erp-produtos'))
  // O completo, como hoje: Estoque e Pedidos; o administrador fora da lista, nenhum dos dois.
  const adm = rotas(ADMIN_LIBERADO)
  assert.ok(adm.includes('/erp-produtos') && adm.includes('/erp-pedidos'))
  const fora = rotas(ADMIN_FORA)
  assert.ok(!fora.includes('/erp-produtos') && !fora.includes('/erp-pedidos'))
}

// ═══════════════════════════════════════════════ middleware/auth.global.ts (o operador de estoque)
{
  const global = (u, path) => middleware('../middleware/auth.global.ts', {
    user: u, fetched: true, isAuthenticated: !!u, fetchMe: async () => {},
  })({ path, fullPath: path })
  Promise.all([
    global(OPERADOR_PI, '/erp-produtos'), global(OPERADOR_PI, '/erp-pedidos'), global(OPERADOR_PI, '/tarefas'),
    global(OPERADOR_SEM, '/erp-produtos'), global(OPERADOR_PI, '/controle-estoque'),
    global(SO_PRODUTOS, '/erp-produtos'), global(SO_PRODUTOS, '/tarefas'),
    Promise.all(['/erp-produtos', '/tarefas', '/', '/403'].map((p) => global(SO_ESTOQUE, p))),
    Promise.all(['/erp-produtos', '/403'].map((p) => global(P({ stock_tags: ['pi'], permissions: {} }), p))),
    Promise.all(['/erp-pedidos', '/erp-produtos', '/tarefas'].map((p) => global(OPERADOR_PEDIDOS, p))),
    Promise.all(['/erp-pedidos', '/erp-produtos', '/tarefas', '/', '/403'].map((p) => global(SO_PEDIDOS, p))),
  ]).then(([estoque, pedidos, tarefas, semNivel, controle, produtos, produtosFora, soEstoque, semNada, comPedidos, soPedidos]) => {
    // 09/12/2026: o operador com o Pedidos de consulta abre também o Pedidos, e continua preso às telas dele.
    assert.deepEqual(comPedidos, [undefined, undefined, { para: '/controle-estoque' }])
    const casaPedidos = { para: '/erp-pedidos' }
    assert.deepEqual(soPedidos, [undefined, casaPedidos, casaPedidos, casaPedidos, undefined], 'só o Pedidos: a casa é o Pedidos, e o /403 não volta em círculo')
    const casa = { para: '/erp-produtos' }
    assert.deepEqual(soEstoque, [undefined, casa, casa, undefined], 'sem o Controle de Estoque: vai ao Estoque, e o /403 não volta em círculo')
    assert.deepEqual(semNada, [{ para: '/controle-estoque' }, undefined], 'sem nada: para no /403')
    assert.equal(produtos, undefined, 'com a Produtos de consulta também')
    assert.deepEqual(produtosFora, { para: '/controle-estoque' }, 'e continua preso às telas de estoque')
    assert.equal(estoque, undefined, 'o operador com a Movimentação abre o Estoque')
    assert.deepEqual(pedidos, { para: '/controle-estoque' }, 'e nenhuma outra página')
    assert.deepEqual(tarefas, { para: '/controle-estoque' })
    assert.deepEqual(semNivel, { para: '/controle-estoque' }, 'sem erp_movimentacao, como hoje')
    assert.equal(controle, undefined)
  }).then(menu).then(() => console.log('ok erp-movimentacao-tag')).catch((e) => { console.error(e); process.exit(1) })
}

