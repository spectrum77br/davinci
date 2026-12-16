// node tests/erp-pedidos-reembolsos-m752.cjs — M-749 e M-752 (11/12/2026, Prévia 142, Partes D e G): o lado do
// DaVinci da subaba Pedidos › Reembolsos (a tela é do ERP: apps/api/erp_local_tests/pedidos2-reembolsos-m748.cjs).
//  · components/ErpTelas.vue: /erp-pedidos?subaba=reembolsos chega ao quadro da Pedidos (a mensagem com o quadro
//    carregado, ou o quadro nasce com o ?subaba=), depois do aviso de "entrou na Pedidos" (M-693), e sai do endereço;
//  · pages/reembolso.vue: depois da migração (a API diz `so_leitura`), a tela antiga só mostra, com o aviso.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const web = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const transpile = (source) => {
  const out = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const ADMIN_ERP = { status: 'active', role: 'admin', permissions: {}, erp: true }
const SO_PEDIDOS = { status: 'active', role: 'user', stock_tags: ['pi'], permissions: { erp_pedidos: { view: true } }, erp_pedidos: true }
const ORIGEM = 'https://app.exemplo.test'

async function principal() {
  // ------------------------------------------------ ErpTelas: o ?subaba=reembolsos chega ao quadro da Pedidos
  const { descriptor, errors } = parse(web('components/ErpTelas.vue'), { filename: path.join(__dirname, '../components/ErpTelas.vue') })
  assert.deepEqual(errors, [])
  compileScript(descriptor, { id: 'erp-pedidos-reembolsos' })
  function montar(rota, usuario, carregados = []) {
    const enviados = []
    const navegacoes = []
    const win = { location: { origin: ORIGEM }, addEventListener() {}, removeEventListener() {} }
    const corpo = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
      'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver', 'useRequestURL',
      transpile(descriptor.scriptSetup.content.replace(/^import .*$/gm, '')) + '\nreturn { abertas, quadros, origem, subabaPedidosInicial }')
    const m = corpo(Vue.ref, Vue.computed, Vue.watch, () => {}, () => {}, () => rota, () => ({ user: usuario }),
      (...a) => navegacoes.push(a), () => ({ api: async () => ({}) }), () => ({ error() {} }), win,
      () => Vue.ref('lista'), () => 'lista', class {}, () => new URL('https://app.hadken.com/'))
    for (const c of carregados) m.quadros[c] = { contentWindow: { postMessage: (...a) => enviados.push([c, ...a]) } }
    return { m, enviados, navegacoes }
  }
  // 1ª visita: o quadro nasce com o ?subaba= (pedidos2.js abre a subaba) e o DaVinci tira o ?subaba= do endereço.
  let rota = Vue.reactive({ path: '/erp-pedidos', query: { subaba: 'reembolsos', outro: '1' }, hash: '' })
  let r = montar(rota, ADMIN_ERP)
  assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1&subaba=reembolsos#orders/store')
  assert.equal(r.m.origem('/erp-produtos'), '/erp?embed=1#products', 'o Estoque não muda')
  assert.deepEqual(r.enviados, [])
  assert.deepEqual(r.navegacoes, [[{ path: '/erp-pedidos', query: { outro: '1' }, hash: '' }, { replace: true }]])
  // Com o quadro carregado: a mensagem, sem recarregar o quadro; valor estranho, nada.
  rota = Vue.reactive({ path: '/erp-pedidos', query: {}, hash: '' })
  r = montar(rota, ADMIN_ERP, ['/erp-pedidos'])
  rota.query = { subaba: 'reembolsos' }
  await Vue.nextTick()
  assert.deepEqual(r.enviados, [['/erp-pedidos', { tipo: 'erp-abrir-subaba', subaba: 'reembolsos' }, ORIGEM]])
  assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1#orders/store')
  rota.query = { subaba: 'gerente' }
  await Vue.nextTick()
  assert.equal(r.enviados.length, 1)
  assert.equal(r.navegacoes.length, 1)
  // Vindo de outra tela: primeiro o "entrou na Pedidos" (volta à subaba Pedidos), depois o "abre a Reembolsos".
  rota = Vue.reactive({ path: '/erp-produtos', query: {}, hash: '' })
  r = montar(rota, ADMIN_ERP, ['/erp-produtos'])
  rota.path = '/erp-pedidos'
  await Vue.nextTick()
  r.m.quadros['/erp-pedidos'] = { contentWindow: { postMessage: (...a) => r.enviados.push(['/erp-pedidos', ...a]) } }
  rota.path = '/erp-produtos'
  await Vue.nextTick()
  rota.path = '/erp-pedidos'
  rota.query = { subaba: 'reembolsos' }
  await Vue.nextTick()
  assert.deepEqual(r.enviados, [
    ['/erp-pedidos', { tipo: 'erp-entrou-pedidos' }, ORIGEM],
    ['/erp-pedidos', { tipo: 'erp-abrir-subaba', subaba: 'reembolsos' }, ORIGEM],
  ])
  // Quem só consulta a Pedidos não tem a subaba: nada vai ao quadro; o ?subaba= sai do endereço do mesmo jeito.
  rota = Vue.reactive({ path: '/erp-pedidos', query: { subaba: 'reembolsos' }, hash: '' })
  r = montar(rota, SO_PEDIDOS, ['/erp-pedidos'])
  assert.deepEqual(r.enviados, [])
  assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1#orders/store')
  assert.deepEqual(r.navegacoes, [[{ path: '/erp-pedidos', query: {}, hash: '' }, { replace: true }]])
  // 11/12/2026 (Marco: "ativa pedidos pra eles ver o reembolso"): as equipes de venda (o Pedidos dos grupos com a
  // permissão Reembolso) têm a subaba: o quadro nasce com o ?subaba=.
  const EQUIPE = { ...SO_PEDIDOS, permissions: { erp_pedidos: { view: true }, reembolso: { view: true, edit: true } } }
  rota = Vue.reactive({ path: '/erp-pedidos', query: { subaba: 'reembolsos' }, hash: '' })
  r = montar(rota, EQUIPE, ['/erp-pedidos'])
  assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1&subaba=reembolsos#orders/store')
  assert.deepEqual(r.navegacoes, [[{ path: '/erp-pedidos', query: {}, hash: '' }, { replace: true }]])
  // O ERP atende a mesma mensagem e o mesmo ?subaba=.
  const erp = fs.readFileSync(path.resolve(__dirname, '../../api/app/erp_local/static/pedidos2.js'), 'utf8')
  assert.match(erp, /e\.data\?\.tipo!=='erp-abrir-subaba'/)
  assert.match(erp, /URLSearchParams\(location\.search\)\.get\('subaba'\)/)

  // ------------------------------------------------ pages/reembolso.vue: só de leitura depois da migração
  const pagina = web('pages/reembolso.vue')
  assert.match(pagina, /const podeEditar = useCan\('reembolso', 'edit'\)/)
  assert.match(pagina, /const canEdit = computed\(\(\) => podeEditar\.value && !soLeitura\.value\)/, 'tudo o que dependia de editar desliga junto')
  assert.match(pagina, /soLeitura\.value = res\.so_leitura === true/)
  const aviso = /<p\s+v-if="soLeitura"[\s\S]*?<\/p>/.exec(pagina)
  assert.ok(aviso, 'o aviso')
  assert.match(aviso[0], /Esta tela ficou só de leitura/)
  assert.match(aviso[0], /<NuxtLink v-if="temReembolsosNovos" to="\/erp-pedidos\?subaba=reembolsos"/)
  // 11/12/2026: o link também para as equipes de venda (o Pedidos dos grupos; o Reembolso "ver" é o que abre a tela).
  assert.match(pagina, /const veOPedidosDosGrupos = useCan\('erp_pedidos', 'view'\)/)
  assert.match(pagina, /_auth\.user\?\.erp === true \|\| \(_auth\.user\?\.erp_pedidos === true && veOPedidosDosGrupos\.value\)/)
  // A API manda o `so_leitura` na lista e recusa incluir, editar e excluir.
  const rotas = fs.readFileSync(path.resolve(__dirname, '../../api/app/routers/refunds.py'), 'utf8')
  assert.match(rotas, /so_leitura=await reembolsos\.virada\(session\) is not None/)
  assert.equal((rotas.match(/await _so_leitura_depois_da_virada\(session\)/g) || []).length, 3)

  // ------------------------------------------------ M-752: fora do menu; o endereço antigo leva à subaba
  const menu = web('components/AppSidebar.vue')
  // M-960 (16/12/2026): "Reembolso" só existe em Retirar, que é só do administrador (tests/menu-ordem-m960.cjs).
  assert.equal(menu.split("to: '/reembolso'").length, 2)
  assert.ok(menu.indexOf("to: '/reembolso'") > menu.indexOf("label: 'Retirar'"))
  assert.ok(menu.includes("to: '/chamados'"), 'Chamados fica (15/12/2026: Devoluções e Logística saíram)')
  // A página continua (os dados antigos ficam), com a permissão de sempre; quem tem a subaba nova (o Pedidos inteiro
  // e as equipes de venda) é levado para Pedidos › Reembolsos; os outros ficam nela.
  const meta = /definePageMeta\(\{([\s\S]*?)\n\}\)/.exec(pagina)[1]
  assert.match(meta, /permission: \{ resource: 'reembolso', action: 'view' \}/)
  assert.match(meta, /middleware: \[\s*'permission',/, 'a permissão antes do desvio')
  const desvio = /\(\) => \{([\s\S]*?)\n    \},/.exec(meta)[1]
  const ir = (user) => new Function('useAuthStore', 'navigateTo', desvio)(() => ({ user }), (...a) => a)
  assert.deepEqual(ir(ADMIN_ERP), [{ path: '/erp-pedidos', query: { subaba: 'reembolsos' } }, { replace: true }])
  assert.deepEqual(ir(EQUIPE), [{ path: '/erp-pedidos', query: { subaba: 'reembolsos' } }, { replace: true }])
  assert.equal(ir(SO_PEDIDOS), undefined, 'quem só consulta a Pedidos não tem a subaba: fica na tela antiga')
  assert.equal(ir({ status: 'active', role: 'user', permissions: { reembolso: { view: true, edit: true } } }), undefined)
  assert.equal(ir(null), undefined)

  console.log('ok: erp-pedidos-reembolsos-m752')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
