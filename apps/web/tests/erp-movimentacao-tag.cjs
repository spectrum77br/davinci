// Run from apps/web: node tests/erp-movimentacao-tag.cjs
// Pedidos reúne a operação por tag e a consulta por grupo. A permissão de Produtos
// continua independente. Exercita os dois middlewares e o menu com esses perfis.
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
function middleware(rel, auth, host = 'app.hadken.com') {
  const exp = {}
  const params = {
    defineNuxtRouteMiddleware: (f) => f,
    useAuthStore: () => auth,
    useRequestURL: () => new URL(`https://${host}/`),
    navigateTo: (to) => ({ para: to }),
  }
  const nomes = Object.keys(params)
  new Function('exports', 'require', ...nomes, transpile(ler(rel)))(exp, require, ...nomes.map((n) => params[n]))
  return exp.default
}
{
  const erp = (u, path, host) => middleware('../middleware/erp.ts', { user: u }, host)({ path })
  for (const p of ['/erp-produtos', '/erp-pedidos']) assert.equal(erp(ADMIN_LIBERADO, p), undefined, `completo: ${p}`)
  assert.equal(erp(OPERADOR_PI, '/erp-produtos'), undefined, 'só Movimentação: o Estoque abre')
  assert.equal(erp(SUPERVISOR, '/erp-produtos'), undefined)
  assert.equal(erp(SO_PRODUTOS, '/erp-produtos'), undefined, 'só a Produtos de consulta: o Estoque abre')
  // 09/12/2026 (Marco: "retire daí, não faz sentido"): a Operação saiu de dentro de Pedidos. Quem não tem
  // tabela lá (sem erp_pedidos_estoque) e opera o Controle de Estoque vai para a tela dele.
  const controle = { para: '/controle-estoque' }
  assert.deepEqual(erp(SO_PRODUTOS, '/erp-pedidos'), controle, 'sem tabela em Pedidos: a tela é o Controle de Estoque')
  assert.deepEqual(erp(OPERADOR_PI, '/erp-pedidos'), controle)
  assert.deepEqual(erp(SO_ESTOQUE, '/erp-pedidos'), { para:'/403' }, 'só Produtos não concede operações de Pedidos')
  const comPedidos = { ...OPERADOR_SEM, erp_pedidos_estoque: true }
  assert.equal(erp(comPedidos, '/erp-pedidos'), undefined)
  assert.deepEqual(erp(comPedidos, '/erp-produtos'), { para: '/403' })
  for (const u of [OPERADOR_PEDIDOS, SO_PEDIDOS, SUPERVISOR_PEDIDOS]) assert.equal(erp(u, '/erp-pedidos'), undefined)
  for (const host of ['gestaoestoque.com', 'www.gestaoestoque.com']) {
    assert.deepEqual(erp(SO_PEDIDOS, '/erp-pedidos', host), { para: '/403' })
    // 10/12/2026 (Eduardo: "controle de estoque vamos tirar, vai ficar so pedidos"): o pessoal de estoque com
    // erp_pedidos abre a tela Pedidos também no portal (tests/pedidos-estoque-migracao-1012.cjs).
    assert.equal(erp(OPERADOR_PEDIDOS, '/erp-pedidos', host), undefined, 'no portal, o pessoal de estoque abre o Pedidos')
    assert.equal(erp(comPedidos, '/erp-pedidos', host), undefined, 'a tabela operacional abre também no portal')
    assert.deepEqual(erp(ADMIN_LIBERADO, '/erp-pedidos', host), controle, 'o portal não monta o ERP')
  }
  assert.equal(erp(OPERADOR_PEDIDOS, '/erp-produtos'), undefined)
  assert.deepEqual(erp(SO_PEDIDOS, '/erp-produtos'), { para: '/403' }, 'só o Pedidos: o Estoque não')
  for (const u of [ADMIN_FORA, OPERADOR_SEM]) {
    assert.deepEqual(erp(u, '/erp-produtos'), { para: '/403' })
    assert.deepEqual(erp(u, '/erp-pedidos'), controle, 'a operação é a tela Controle de Estoque')
  }
  // O link antigo da aba Operação vira o atalho do Controle de Estoque, com a sub-aba, as datas e o pedido.
  const antigo = (u, query, host) => middleware('../middleware/erp.ts', { user: u }, host)({ path: '/erp-pedidos', query })
  const cheio = { aba: 'operacao', subaba: 'pedidos', data_inicio: '2026-12-08', data_fim: '2026-12-09', pedido: 'MP-45', outro: 'x' }
  for (const u of [ADMIN_LIBERADO, comPedidos, OPERADOR_PI, ADMIN_FORA]) {
    assert.deepEqual(antigo(u, cheio), { para: { path: '/controle-estoque', query: { aba: 'pedidos', data_inicio: '2026-12-08', data_fim: '2026-12-09', pedido: 'MP-45' } } })
  }
  assert.deepEqual(antigo(comPedidos, { aba: 'operacao' }), { para: { path: '/controle-estoque', query: { aba: 'pedidos' } } })
  // 10/12/2026: quem já está na tela nova (erp_pedidos com o Controle de Estoque) fica no Pedidos com o link antigo.
  for (const host of ['app.hadken.com', 'gestaoestoque.com']) assert.equal(antigo(OPERADOR_PEDIDOS, cheio, host), undefined)
  assert.deepEqual(antigo(comPedidos, { aba: 'operacao', subaba: 'envios' }, 'gestaoestoque.com'), { para: { path: '/controle-estoque', query: { aba: 'envios' } } })
  assert.deepEqual(antigo(comPedidos, { aba: 'operacao', subaba: 'estoque', pedido: ['a'] }), { para: { path: '/controle-estoque', query: {} } })
  // Quem não opera o Controle de Estoque não é levado para lá: a consulta segue no Pedidos; sem nada, /403.
  assert.equal(antigo(SO_PEDIDOS, cheio), undefined)
  assert.deepEqual(antigo(SO_ESTOQUE, cheio), { para: '/403' })
  // A aba Estoque também saiu: o endereço antigo abre o Pedidos de quem tem tabela.
  for (const u of [ADMIN_LIBERADO, comPedidos, SO_PEDIDOS]) assert.equal(antigo(u, { aba: 'estoque' }), undefined)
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
  // 11/12/2026 (Eduardo: remova "Controle de Estoque"): o item saiu do menu de todos, também do operador com o
  // servidor de antes (sem erp_pedidos); os desvios dos middlewares (abaixo) não mudaram.
  // 11/12/2026: o Faturador (Upload NF) saiu do menu do operador, e o item Estoque aparece também no
  // gestaoestoque.com para quem tem o Controle de Estoque "ver" (tests/portal-estoque-1112.cjs).
  assert.deepEqual(rotas(OPERADOR_PI), ['/erp-pedidos', '/erp-produtos'], 'o operador ganha só o item Estoque')
  assert.deepEqual(rotas(SO_ESTOQUE), ['/erp-produtos'], 'sem o Controle de Estoque, só o Estoque')
  assert.deepEqual(montarMenu(OPERADOR_PI).visibleSections.value[0].items.map((i) => i.label), ['Pedidos', 'Estoque'])
  assert.deepEqual(rotas(OPERADOR_SEM), ['/erp-pedidos'], 'sem erp_movimentacao: sem o item')
  assert.deepEqual(rotas(SO_PRODUTOS), ['/erp-pedidos', '/erp-produtos'], 'a permissão nova não abre o menu inteiro')
  const noPortal = ['/erp-pedidos', '/erp-produtos']
  assert.deepEqual(rotas(OPERADOR_PI, { host: 'gestaoestoque.com' }), noPortal, 'gestaoestoque.com: com o item (11/12/2026)')
  assert.deepEqual(rotas(OPERADOR_PI, { host: 'www.gestaoestoque.com' }), noPortal)
  assert.deepEqual(rotas(OPERADOR_SEM, { host: 'gestaoestoque.com' }), ['/erp-pedidos'], 'sem o nível, sem o item')
  // No portal o Estoque é de quem tem o Controle de Estoque "ver" (o portal é só dele); fora dele, como sempre.
  assert.deepEqual(rotas(SO_ESTOQUE, { host: 'gestaoestoque.com' }), [], 'gestaoestoque.com sem o Controle de Estoque: sem o item')
  // SSR: o servidor desenha o mesmo menu que o navegador (sem window; o host da requisição).
  assert.equal(typeof globalThis.window, 'undefined')
  assert.deepEqual(rotas(OPERADOR_PI, { servidor: 'gestaoestoque.com' }), noPortal, 'SSR no gestaoestoque.com: com o item')
  assert.deepEqual(rotas(OPERADOR_PI, { servidor: 'app.hadken.com' }), noPortal, 'SSR no app: com o item')
  assert.deepEqual(rotas(SO_ESTOQUE, { servidor: 'gestaoestoque.com' }), [], 'SSR no gestaoestoque.com: o host da requisição')
  assert.deepEqual(rotas(SO_ESTOQUE, { servidor: 'app.hadken.com' }), ['/erp-produtos'], 'SSR no app')
  // O useRequestURL vale mesmo com um window de outro host (o do Nuxt manda).
  assert.deepEqual(rotas(SO_ESTOQUE, { servidor: 'gestaoestoque.com', host: 'app.hadken.com' }), [])
  assert.deepEqual(rotas(SO_ESTOQUE, { servidor: 'app.hadken.com', host: 'gestaoestoque.com' }), ['/erp-produtos'])
  // O perfil com outros módulos conserva o Estoque e a operação de Pedidos.
  assert.ok(rotas({ ...OPERADOR_PI, erp_pedidos_estoque: true }).includes('/erp-pedidos'))
  assert.ok(rotas({ ...OPERADOR_PI, erp_pedidos_estoque: true }, { host: 'gestaoestoque.com' }).includes('/erp-pedidos'))
  // 10/12/2026 (Eduardo: "controle de estoque vamos tirar, vai ficar so pedidos"): com erp_pedidos, sem o Controle.
  assert.deepEqual(rotas(OPERADOR_PEDIDOS), ['/erp-pedidos', '/erp-produtos'])
  assert.deepEqual(montarMenu(OPERADOR_PEDIDOS).visibleSections.value[0].items.map(i => i.label), ['Pedidos', 'Estoque'])
  assert.deepEqual(rotas(SO_PEDIDOS), ['/erp-pedidos'], 'permissão de consulta isolada')
  for (const opts of [{ host: 'gestaoestoque.com' }, { servidor: 'gestaoestoque.com' }]) {
    assert.deepEqual(rotas(OPERADOR_PEDIDOS, opts), ['/erp-pedidos', '/erp-produtos'], 'portal de estoque: o Pedidos no lugar do Controle, e o Estoque')
    assert.ok(!rotas(SO_PEDIDOS, opts).includes('/erp-pedidos'), 'o portal de estoque não oferece consulta comercial')
  }
  const supPedidos = rotas(SUPERVISOR_PEDIDOS)
  assert.equal(supPedidos.filter(p => p === '/erp-pedidos').length, 1)
  assert.ok(!supPedidos.includes('/controle-estoque'), 'com outros módulos também perde o Controle de Estoque')
  assert.ok(supPedidos.includes('/erp-produtos'))
  const sup = rotas(SUPERVISOR)
  assert.ok(sup.includes('/erp-produtos') && sup.includes('/erp-pedidos'), JSON.stringify(sup))
  // 11/12/2026: com outros módulos também (o menu inteiro), o Estoque aparece no portal; o Faturador, não.
  assert.ok(rotas(SUPERVISOR, { host: 'gestaoestoque.com' }).includes('/erp-produtos'))
  assert.ok(!rotas(SUPERVISOR, { host: 'gestaoestoque.com' }).includes('/nf-cadastros'))
  // O administrador sem ERP chega à operação de Pedidos. O portal de estoque não monta o ERP.
  assert.ok(!rotas(P({permissions:{}})).includes('/erp-pedidos'))
  assert.deepEqual(rotas(P({stock_tags:['sp'], permissions:{}})), [])
  assert.ok(!rotas(ADMIN_LIBERADO, {servidor:'gestaoestoque.com'}).includes('/erp-produtos'))
  for (const usuario of [ADMIN_LIBERADO, ADMIN_FORA, SUPERVISOR, OPERADOR_PI]) {
    assert.equal(rotas(usuario).filter(p => p === '/erp-pedidos').length,1)
    // 11/12/2026: o Controle de Estoque saiu do menu; M-960 (16/12/2026): voltou só para o administrador, em Retirar.
    assert.equal(rotas(usuario).filter(p => p === '/controle-estoque').length, usuario.role === 'admin' ? 1 : 0)
  }
  for (const usuario of [SO_PEDIDOS, SO_ESTOQUE, P({permissions:{devolucoes:v}})]) {
    assert.ok(!rotas(usuario).includes('/controle-estoque'), 'somente o perfil autorizado vê o Controle')
  }
  const adm = rotas(ADMIN_LIBERADO)
  assert.ok(adm.includes('/erp-produtos') && adm.includes('/erp-pedidos'))
  const fora = rotas(ADMIN_FORA)
  assert.ok(!fora.includes('/erp-produtos') && fora.includes('/erp-pedidos'))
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
    // 10/12/2026: e a casa dele passa a ser o Pedidos (o Controle de Estoque saiu).
    assert.deepEqual(comPedidos, [undefined, undefined, { para: '/erp-pedidos' }])
    const casaPedidos = { para: '/erp-pedidos' }
    assert.deepEqual(soPedidos, [undefined, casaPedidos, casaPedidos, casaPedidos, undefined], 'só o Pedidos: a casa é o Pedidos, e o /403 não volta em círculo')
    const casa = { para: '/erp-produtos' }
    assert.deepEqual(soEstoque, [undefined, casa, casa, undefined], 'sem o Controle de Estoque: vai ao Estoque, e o /403 não volta em círculo')
    assert.deepEqual(semNada, [{ para: '/403' }, undefined], 'sem nada: para no /403')
    assert.equal(produtos, undefined, 'com a Produtos de consulta também')
    assert.deepEqual(produtosFora, { para: '/controle-estoque' }, 'e continua preso às telas de estoque')
    assert.equal(estoque, undefined, 'o operador com a Movimentação abre o Estoque')
    assert.equal(pedidos, undefined, 'abre as operações autorizadas')
    assert.deepEqual(tarefas, { para: '/controle-estoque' })
    assert.deepEqual(semNivel, { para: '/controle-estoque' }, 'sem erp_movimentacao, como hoje')
    assert.equal(controle, undefined, 'Controle de Estoque mantém sua rota própria')
  }).then(menu).then(() => console.log('ok erp-movimentacao-tag')).catch((e) => { console.error(e); process.exit(1) })
}

