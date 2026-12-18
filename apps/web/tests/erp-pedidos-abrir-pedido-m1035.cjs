// node tests/erp-pedidos-abrir-pedido-m1035.cjs — M-1035 (17/12/2026): /erp-pedidos?pedido=N abre o pedido N na Pedidos.
// O sino do Robô do Melhor Envio (apps/api/app/services/vigia_robo_melhorenvio.py) leva ao pedido, onde o painel
// "Envio do pedido" tem o "Suspender entrega" (a tela Logística vai sair do menu).
//  · components/ErpTelas.vue: com o quadro da Pedidos carregado, a mensagem {tipo: 'erp-abrir-pedido', numero} (a mesma
//    do "V número"); senão, o quadro nasce em #orders/store/N; depois, o ?pedido= sai do endereço. Só o completo; só
//    dígitos.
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
  const { descriptor, errors } = parse(web('components/ErpTelas.vue'), { filename: path.join(__dirname, '../components/ErpTelas.vue') })
  assert.deepEqual(errors, [])
  compileScript(descriptor, { id: 'erp-pedidos-abrir-pedido' })
  function montar(rota, usuario, carregados = []) {
    const enviados = []
    const navegacoes = []
    const win = { location: { origin: ORIGEM }, addEventListener() {}, removeEventListener() {} }
    const corpo = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
      'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver', 'useRequestURL',
      transpile(descriptor.scriptSetup.content.replace(/^import .*$/gm, '')) + '\nreturn { abertas, quadros, origem, pedidoInicial }')
    const m = corpo(Vue.ref, Vue.computed, Vue.watch, () => {}, () => {}, () => rota, () => ({ user: usuario }),
      (...a) => navegacoes.push(a), () => ({ api: async () => ({}) }), () => ({ error() {} }), win,
      () => Vue.ref('lista'), () => 'lista', class {}, () => new URL('https://app.hadken.com/'))
    for (const c of carregados) m.quadros[c] = { contentWindow: { postMessage: (...a) => enviados.push([c, ...a]) } }
    return { m, enviados, navegacoes }
  }
  // 1ª visita: o quadro nasce no pedido (navigation.js abre #orders/store/N) e o ?pedido= sai do endereço.
  let rota = Vue.reactive({ path: '/erp-pedidos', query: { pedido: '309193', outro: '1' }, hash: '' })
  let r = montar(rota, ADMIN_ERP)
  assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1#orders/store/309193')
  assert.equal(r.m.origem('/erp-produtos'), '/erp?embed=1#products', 'o Estoque não muda')
  assert.deepEqual(r.enviados, [])
  assert.deepEqual(r.navegacoes, [[{ path: '/erp-pedidos', query: { outro: '1' }, hash: '' }, { replace: true }]])
  // Com o quadro carregado: a mensagem do "V número", sem recarregar o quadro.
  rota = Vue.reactive({ path: '/erp-pedidos', query: {}, hash: '' })
  r = montar(rota, ADMIN_ERP, ['/erp-pedidos'])
  rota.query = { pedido: '309193' }
  await Vue.nextTick()
  assert.deepEqual(r.enviados, [['/erp-pedidos', { tipo: 'erp-abrir-pedido', numero: '309193' }, ORIGEM]])
  assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1#orders/store')
  assert.equal(r.navegacoes.length, 1)
  // Número torto: nada vai ao quadro, e o ?pedido= sai do endereço do mesmo jeito.
  rota.query = { pedido: '30x9' }
  await Vue.nextTick()
  assert.equal(r.enviados.length, 1)
  assert.equal(r.navegacoes.length, 2)
  assert.equal(r.m.pedidoInicial.value, '')
  // Quem não tem o completo (a consulta da Pedidos): como o "V número", nada abre; o ?pedido= sai.
  rota = Vue.reactive({ path: '/erp-pedidos', query: { pedido: '309193' }, hash: '' })
  r = montar(rota, SO_PEDIDOS, ['/erp-pedidos'])
  assert.deepEqual(r.enviados, [])
  assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1#orders/store')
  assert.deepEqual(r.navegacoes, [[{ path: '/erp-pedidos', query: {}, hash: '' }, { replace: true }]])
  // Outra tela com ?pedido=: não é com ela.
  rota = Vue.reactive({ path: '/erp-produtos', query: { pedido: '309193' }, hash: '' })
  r = montar(rota, ADMIN_ERP, ['/erp-pedidos'])
  assert.deepEqual(r.enviados, [])
  assert.deepEqual(r.navegacoes, [])

  // O link do sino é este endereço (o servidor confere em tests/test_vigia_robo_melhorenvio.py).
  const vigia = fs.readFileSync(path.resolve(__dirname, '../../api/app/services/vigia_robo_melhorenvio.py'), 'utf8')
  assert.match(vigia, /LINK_PEDIDO = "\/erp-pedidos\?pedido=\{numero\}"/)
  // E o quadro da Pedidos atende a mesma mensagem e o mesmo endereço do "V número".
  const erp = fs.readFileSync(path.resolve(__dirname, '../../api/app/erp_local/static/product-stock.js'), 'utf8')
  assert.match(erp, /e\.data\?\.tipo!=='erp-abrir-pedido'\)return;openSaleByNumber/)

  console.log('ok: erp-pedidos-abrir-pedido-m1035')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
