// node tests/erp-pedidos-gerente-m724.cjs — M-724 (10/12/2026, Prévia 136): Pedidos › Gerente (Tarefas e Resumo),
// a subaba depois de "Manutenção | Pedidos" da tela Pedidos do ERP, igual à Vendas › Gerente, com a lista PRÓPRIA
// da Pedidos (area = 'pedidos'). O DaVinci ERP mostra a página /gerente?area=pedidos num quadro
// (apps/api/app/erp_local/static/gerente.js e pedidos2.js; o teste do ERP é apps/api/erp_local_tests/gerente-m724.cjs).
// Aqui, o lado do DaVinci:
//  · lib/gerentes.ts: quem vê (quem vê a tela Pedidos: o ERP inteiro ou o Pedidos de consulta) e as frases;
//  · components/ErpTelas.vue: o link do sino (/erp-pedidos?gerente=resumo) chega ao quadro da Pedidos, depois do
//    aviso de "entrou na Pedidos" (M-693);
//  · middleware/auth.global.ts: quem só consulta a Pedidos abre a /gerente (o quadro), não é desviado;
//  · o link do sino da API (services/gerentes.py) bate com a moldura.
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — nem o ERP inteiro de quem não é administrador, nem o
// Pedidos de consulta, nem a caixinha do Estoque abrem mais o Gerente; o middleware não abre mais a /gerente (o quadro)
// para quem não é administrador. O gerente.js (nível restrito = sem o Gerente) está em tests/gerentes-so-admin-m823.cjs.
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
function modulo(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(web(rel)))(mod, mod.exports, (n) => (n === 'vue' ? Vue : require(n)))
  return mod.exports
}

// As pessoas (as chaves do /api/auth/me: services/erp_acesso).
const ADMIN_ERP = { status: 'active', role: 'admin', permissions: {}, erp: true }
const SO_PEDIDOS = { status: 'active', role: 'user', stock_tags: ['pi'], permissions: { erp_pedidos: { view: true } }, erp_pedidos: true }
const OPERADOR = { status: 'active', role: 'user', stock_tags: ['pi'], permissions: { controle_estoque: { view: true } }, erp_movimentacao: true }
// O pessoal do estoque (coordenadora, 10/12): Controle de Estoque "ver" + tag, sem a permissão erp_pedidos, colunas
// travadas; o /me como a API o monta desde a migração do estoque para a tela Pedidos (erp_acesso.ve_pedidos inclui
// ve_pedidos_estoque): erp_pedidos E erp_pedidos_estoque ligados.
const ESTOQUE_PI = {
  status: 'active', role: 'user', stock_tags: ['pi'], permissions: { controle_estoque: { view: true } },
  erp: false, erp_movimentacao: true, erp_produtos: false, erp_pedidos: true, erp_pedidos_estoque: true,
  colunas: { pedidos: { ocultas: ['cep', 'chamado', 'produtos_categoria', 'total', 'video_devolucao', 'video_envio'], sem_layout: true } },
}

async function principal() {
  // ------------------------------------------------ lib/gerentes.ts
  const G = modulo('lib/gerentes.ts')
  assert.equal(G.ehAreaGerente('pedidos'), true)
  // (M-728: a Contas ganhou o Gerente.)
  // M-801: a 'compras' virou área (Compras › Gerente); a inválida agora é outra.
  for (const v of ['PEDIDOS', 'pedido', 'COMPRAS']) assert.equal(G.ehAreaGerente(v), false, v)
  // Quem vê (item 6: "a permissão é a mesma de quem vê a Pedidos"): o ERP inteiro (`erp`) ou o Pedidos de
  // consulta (`erp_pedidos`, que o servidor só dá a quem não é do Controle de Estoque). O administrador sempre
  // (pela API; a tela é que só abre para quem entra no ERP).
  // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — o ERP inteiro e o Pedidos de consulta de quem não é
  // administrador não abrem mais (até aqui, abriam).
  const p = (extra = {}, role = 'user') => ({ role, permissions: {}, ...extra })
  const casos = [
    [null, false],
    [p({}, 'admin'), true],
    [p({}), false],
    [p({ erp: true }), false],
    [p({ erp_pedidos: true }), false],
    [p({ erp: true, erp_pedidos: true, permissions: { erp_pedidos: { view: true } } }), false],
    [p({ erp_movimentacao: true }), false],
    [p({ erp_produtos: true }), false],
    [p({ permissions: { controle_estoque: { view: true } } }), false],
    [p({ permissions: { tabela_precos: { view: true }, tabela_precos_tarefas: { view: true } } }), false],
    // O pessoal do estoque não vê o Gerente da Pedidos, mesmo lendo os pedidos na tela (decisão do Eduardo; até
    // lá, não) — nem com um grupo que lhe dê o erp_pedidos "ver".
    [p({ erp_pedidos_estoque: true }), false],
    [p({ erp_pedidos: true, erp_pedidos_estoque: true }), false],
    [ESTOQUE_PI, false],
    [{ ...ESTOQUE_PI, permissions: { controle_estoque: { view: true }, erp_pedidos: { view: true } } }, false],
    [p({ erp: true, erp_pedidos_estoque: true }), false],
    [ADMIN_ERP, true],
  ]
  for (const [pessoa, ve] of casos) {
    const tudo = [G.podeVerTarefas(pessoa, 'pedidos'), G.podeVerResumo(pessoa, 'pedidos'), G.podeVerGerente(pessoa, 'pedidos')]
    assert.deepEqual(tudo, [ve, ve, ve], JSON.stringify(pessoa))
  }
  // Quem só consulta a Pedidos não vê o Gerente do Estoque (e o operador do Estoque não vê o da Pedidos).
  assert.equal(G.podeVerGerente(p({ erp_pedidos: true }), 'estoque'), false)
  // O pessoal do estoque não vê o da Pedidos. O do Estoque (M-718: quem abre o Estoque), desde 12/12/2026 (Eduardo: "Em
  // estoque é pro pessoal ver só movimentação"), só com a caixinha "Estoque — aba Gerente" do grupo.
  assert.equal(G.podeVerGerente(ESTOQUE_PI, 'estoque'), false)
  // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — com a caixinha também não (até aqui, via o do Estoque).
  const ESTOQUE_PI_GERENTE = { ...ESTOQUE_PI, permissions: { ...ESTOQUE_PI.permissions, estoque_gerente: { view: true } } }
  assert.equal(G.podeVerGerente(ESTOQUE_PI_GERENTE, 'estoque'), false)
  assert.equal(G.podeVerGerente(ESTOQUE_PI_GERENTE, 'pedidos'), false)
  // M-823: a sub-aba Chamados da Pedidos: Logística, Melhor Envio e Devolução; o "+ Abrir chamado" sem o Melhor Envio.
  assert.deepEqual(G.origensDoGerente('pedidos'), ['logistica', 'melhor_envio', 'devolucao'])
  assert.deepEqual(G.origensParaAbrir('pedidos'), ['logistica', 'devolucao'])
  // Item 5: as frases.
  assert.equal(G.fraseTarefasVazia('pedidos'), 'Nenhuma tarefa da Pedidos ainda. Use Incluir para criar a primeira.')
  assert.equal(G.fraseResumoVazio('pedidos'), 'Nenhuma linha. O resumo aparece quando as tarefas da Pedidos forem feitas.')

  // ------------------------------------------------ ErpTelas: o link do sino chega ao quadro da Pedidos
  {
    const filename = path.join(__dirname, '../components/ErpTelas.vue')
    const { descriptor, errors } = parse(web('components/ErpTelas.vue'), { filename })
    assert.deepEqual(errors, [])
    compileScript(descriptor, { id: 'erp-gerente-pedidos' })
    // `ouvintes`: guarda o ouvinte de mensagens da moldura (o onMounted roda), para mandar o "V número" do Estoque.
    function montar(rota, usuario, carregados = [], ouvintes = null) {
      const enviados = []
      const navegacoes = []
      const win = { location: { origin: 'https://app.exemplo.test' }, addEventListener: (t, f) => ouvintes?.push([t, f]), removeEventListener() {} }
      const corpo = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
        'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver', 'useRequestURL',
        transpile(descriptor.scriptSetup.content.replace(/^import .*$/gm, '')) + '\nreturn { abertas, quadros, origem, gerenteInicial }')
      const m = corpo(Vue.ref, Vue.computed, Vue.watch, ouvintes ? (f) => f() : () => {}, () => {}, () => rota, () => ({ user: usuario }),
        (...a) => navegacoes.push(a), () => ({ api: async () => ({}) }), () => ({ error() {} }), win,
        () => Vue.ref('lista'), () => 'lista', class {}, () => new URL('https://app.hadken.com/'))
      // O quadro já carregado existe ANTES da mudança de endereço.
      for (const c of carregados) m.quadros[c] = { contentWindow: { postMessage: (...a) => enviados.push([c, ...a]) } }
      return { m, enviados, navegacoes }
    }
    const ORIGEM = 'https://app.exemplo.test'
    for (const usuario of [ADMIN_ERP, SO_PEDIDOS]) {
      // 1ª visita à Pedidos pelo sino: o quadro nasce com o ?gerente= (gerente.js abre a subaba) e o DaVinci tira
      // o ?gerente= do endereço.
      let rota = Vue.reactive({ path: '/erp-pedidos', query: { gerente: 'resumo', outro: '1' }, hash: '' })
      let r = montar(rota, usuario)
      assert.deepEqual(r.m.abertas.value, ['/erp-pedidos'], usuario.role)
      assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1&gerente=resumo#orders/store')
      assert.equal(r.m.origem('/erp-produtos'), '/erp?embed=1#products', 'o Estoque não muda')
      assert.equal(r.m.gerenteInicial.value, '', 'o do Estoque não muda')
      assert.deepEqual(r.enviados, [])
      assert.deepEqual(r.navegacoes, [[{ path: '/erp-pedidos', query: { outro: '1' }, hash: '' }, { replace: true }]])

      // Com o quadro da Pedidos já carregado: a mensagem com a área (gerente.js confere quem vê).
      rota = Vue.reactive({ path: '/erp-pedidos', query: {}, hash: '' })
      r = montar(rota, usuario, ['/erp-pedidos'])
      assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1#orders/store', 'sem o sino, a Pedidos de sempre')
      rota.query = { gerente: 'tarefas' }
      await Vue.nextTick()
      assert.deepEqual(r.enviados, [['/erp-pedidos', { tipo: 'erp-abrir-gerente', aba: 'tarefas', area: 'pedidos' }, ORIGEM]])
      assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1#orders/store', 'o endereço do quadro não muda (não recarrega)')
      assert.equal(r.navegacoes.length, 1)
      // Valor estranho: nada.
      rota.query = { gerente: 'x' }
      await Vue.nextTick()
      assert.equal(r.enviados.length, 1)
      // M-823: + a sub-aba Chamados (?gerente=chamados).
      rota.query = { gerente: 'chamados' }
      await Vue.nextTick()
      assert.deepEqual(r.enviados.at(-1), ['/erp-pedidos', { tipo: 'erp-abrir-gerente', aba: 'chamados', area: 'pedidos' }, ORIGEM])
      assert.equal(r.enviados.length, 2)
    }

    // Vindo de outra tela, o sino da Pedidos: primeiro o "entrou na Pedidos" (M-693: volta à subaba Pedidos),
    // depois o "abre o Gerente" — senão a subaba Pedidos apagaria o Gerente.
    const rota = Vue.reactive({ path: '/erp-produtos', query: {}, hash: '' })
    const r = montar(rota, ADMIN_ERP, ['/erp-produtos'])
    rota.path = '/erp-pedidos'
    await Vue.nextTick()
    r.m.quadros['/erp-pedidos'] = { contentWindow: { postMessage: (...a) => r.enviados.push(['/erp-pedidos', ...a]) } }
    rota.path = '/erp-produtos'
    await Vue.nextTick()
    assert.deepEqual(r.enviados, [])
    rota.path = '/erp-pedidos'
    rota.query = { gerente: 'resumo' }
    await Vue.nextTick()
    assert.deepEqual(r.enviados, [
      ['/erp-pedidos', { tipo: 'erp-entrou-pedidos' }, ORIGEM],
      ['/erp-pedidos', { tipo: 'erp-abrir-gerente', aba: 'resumo', area: 'pedidos' }, ORIGEM],
    ])
    // O sino do Estoque continua indo só para o quadro do Estoque, sem área.
    rota.path = '/erp-produtos'
    rota.query = { gerente: 'resumo' }
    await Vue.nextTick()
    assert.deepEqual(r.enviados.at(-1), ['/erp-produtos', { tipo: 'erp-abrir-gerente', aba: 'resumo' }, ORIGEM])

    // M-792 (revisão independente): o "V 310854" do Estoque com o quadro da Pedidos já carregado. A moldura passa o
    // pedido ao quadro e troca de tela SEM o "entrou na Pedidos" (ele levaria o quadro de volta à subaba de entrada, o
    // Gerente, por cima do pedido). Depois, a entrada pelo menu volta a avisar.
    {
      const ouvintes = []
      const rota = Vue.reactive({ path: '/erp-pedidos', query: {}, hash: '' })
      const r = montar(rota, ADMIN_ERP, ['/erp-pedidos'], ouvintes)
      const [[tipo, ouvir]] = ouvintes
      assert.equal(tipo, 'message')
      rota.path = '/erp-produtos'
      await Vue.nextTick()
      ouvir({ origin: ORIGEM, data: { tipo: 'erp-abrir-pedido', numero: '310854' } })
      assert.deepEqual(r.enviados, [['/erp-pedidos', { tipo: 'erp-abrir-pedido', numero: '310854' }, ORIGEM]])
      assert.deepEqual(r.navegacoes.at(-1), ['/erp-pedidos'])
      rota.path = '/erp-pedidos'
      await Vue.nextTick()
      assert.deepEqual(r.enviados.map((e) => e[1].tipo), ['erp-abrir-pedido'], 'sem o erp-entrou-pedidos')
      rota.path = '/erp-produtos'
      await Vue.nextTick()
      rota.path = '/erp-pedidos'
      await Vue.nextTick()
      assert.deepEqual(r.enviados.map((e) => e[1].tipo), ['erp-abrir-pedido', 'erp-entrou-pedidos'], 'pelo menu, avisa')
      // O pedido pedido de dentro da própria Pedidos (sem troca de tela) não segura o aviso da próxima entrada.
      ouvir({ origin: ORIGEM, data: { tipo: 'erp-abrir-pedido', numero: '310855' } })
      rota.path = '/erp-produtos'
      await Vue.nextTick()
      rota.path = '/erp-pedidos'
      await Vue.nextTick()
      assert.deepEqual(r.enviados.map((e) => e[1].tipo), ['erp-abrir-pedido', 'erp-entrou-pedidos', 'erp-abrir-pedido', 'erp-entrou-pedidos'])
      // A troca do "V número" parou em outra tela (outro clique no meio): a próxima entrada pelo menu avisa.
      rota.path = '/erp-produtos'
      await Vue.nextTick()
      ouvir({ origin: ORIGEM, data: { tipo: 'erp-abrir-pedido', numero: '310856' } })
      rota.path = '/dashboard'
      await Vue.nextTick()
      rota.path = '/erp-pedidos'
      await Vue.nextTick()
      assert.deepEqual(r.enviados.slice(-2).map((e) => e[1].tipo), ['erp-abrir-pedido', 'erp-entrou-pedidos'])
    }
  }

  // ------------------------------------------------ o link do sino (API) bate com a moldura
  const servico = fs.readFileSync(path.resolve(__dirname, '../../api/app/services/gerentes.py'), 'utf8')
  assert.match(servico, /AREA_PEDIDOS: "\/erp-pedidos\?gerente=resumo"/)

  // ------------------------------------------------ middleware/auth.global.ts
  // Quem só consulta a Pedidos (tag, sem outra permissão) fica preso à tela dele. Até 12/12 a /gerente (o quadro do
  // Gerente DENTRO da Pedidos) passava. M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — a exceção saiu:
  // quem não é administrador e abre a /gerente vai para a tela dele. No portal do estoque, como antes.
  {
    const global = (u, rota, host = 'https://app.hadken.com/') => {
      const params = {
        defineNuxtRouteMiddleware: (f) => f,
        useAuthStore: () => ({ user: u, fetched: true, isAuthenticated: !!u, fetchMe: async () => {} }),
        useRequestURL: () => new URL(host),
        navigateTo: (to) => ({ para: to }),
      }
      const exp = {}
      const nomes = Object.keys(params)
      new Function('exports', 'require', ...nomes, transpile(web('middleware/auth.global.ts')))(exp, require, ...nomes.map((n) => params[n]))
      // Como o Nuxt entrega a rota: o caminho e o ?area= separados.
      const url = new URL(rota, 'https://local.test')
      return exp.default({ path: url.pathname, query: Object.fromEntries(url.searchParams), fullPath: rota })
    }
    const QUADRO_PEDIDOS = '/gerente?area=pedidos&aba=tarefas', QUADRO_ESTOQUE = '/gerente?area=estoque&aba=tarefas'
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, o quadro abria).
    assert.deepEqual(await global(SO_PEDIDOS, QUADRO_PEDIDOS), { para: '/erp-pedidos' }, 'a consulta da Pedidos: a tela dele')
    assert.deepEqual(await global(SO_PEDIDOS, '/gerente?area=pedidos&aba=chamados'), { para: '/erp-pedidos' }, 'nem os Chamados')
    assert.equal(await global(SO_PEDIDOS, '/erp-pedidos'), undefined)
    assert.deepEqual(await global(SO_PEDIDOS, '/gerentes'), { para: '/erp-pedidos' }, 'só a /gerente')
    assert.deepEqual(await global(SO_PEDIDOS, '/tarefas'), { para: '/erp-pedidos' }, 'o resto, como antes')
    assert.notEqual(await global(SO_PEDIDOS, QUADRO_PEDIDOS, 'https://gestaoestoque.com/'), undefined, 'no portal do estoque, como antes')
    // Eduardo 12/12/2026: o Pedidos de consulta libera só o quadro da Pedidos (nem o do Estoque, nem a /gerente sem área).
    assert.deepEqual(await global(SO_PEDIDOS, QUADRO_ESTOQUE), { para: '/erp-pedidos' }, 'a consulta da Pedidos: o quadro do Estoque não')
    assert.deepEqual(await global(SO_PEDIDOS, '/gerente'), { para: '/erp-pedidos' }, 'a /gerente sem área')
    // O Estoque (M-718): desde 12/12/2026, só com a caixinha "Estoque — aba Gerente" do grupo; sem ela, a tela dele.
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — com a caixinha também a tela dele.
    assert.deepEqual(await global(OPERADOR, QUADRO_ESTOQUE), { para: '/controle-estoque' }, 'o Estoque sem a caixinha')
    const OPERADOR_GERENTE = { ...OPERADOR, permissions: { ...OPERADOR.permissions, estoque_gerente: { view: true } } }
    assert.deepEqual(await global(OPERADOR_GERENTE, QUADRO_ESTOQUE), { para: '/controle-estoque' }, 'o Estoque com a caixinha: a tela dele')
    assert.deepEqual(await global(OPERADOR_GERENTE, QUADRO_PEDIDOS), { para: '/controle-estoque' }, 'a caixinha do Estoque não abre o quadro da Pedidos')
    // O pessoal do estoque trabalha na Pedidos (o Controle de Estoque leva a ela). Eduardo 12/12/2026 ("é pra aparecer
    // só movimentação em estoque pra eles"): o endereço do Gerente do Estoque sem a caixinha volta para a tela dele.
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — o quadro da Pedidos também volta (até aqui, abria
    // pelo Pedidos de consulta e mostrava "Sem acesso"), e com a caixinha também.
    assert.deepEqual(await global(ESTOQUE_PI, '/controle-estoque'), { para: '/erp-pedidos' })
    assert.equal(await global(ESTOQUE_PI, '/erp-pedidos'), undefined)
    assert.deepEqual(await global(ESTOQUE_PI, QUADRO_PEDIDOS), { para: '/erp-pedidos' })
    assert.deepEqual(await global(ESTOQUE_PI, QUADRO_ESTOQUE), { para: '/erp-pedidos' }, 'o estoque sem a caixinha: a tela dele')
    assert.deepEqual(await global(ESTOQUE_PI, '/gerente?area=estoque&aba=resumo'), { para: '/erp-pedidos' })
    assert.deepEqual(await global(ESTOQUE_PI_GERENTE, QUADRO_ESTOQUE), { para: '/erp-pedidos' }, 'o estoque com a caixinha: a tela dele')
    // O administrador abre os dois quadros.
    for (const q of [QUADRO_PEDIDOS, QUADRO_ESTOQUE]) assert.equal(await global({ ...ADMIN_ERP, stock_tags: ['pi'] }, q), undefined, q)
  }

  console.log('ok: erp-pedidos-gerente-m724')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
