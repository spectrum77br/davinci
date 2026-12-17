// Run from apps/web: node tests/portal-estoque-1112.cjs
// 11/12/2026 (Eduardo, com a foto da tela do paris no gestaoestoque.com, o menu só com "Pedidos" e "Faturador"):
//   1) "está aparecendo faturador para os estoques" — o Faturador (Upload NF) some para o pessoal de armazém;
//   2) "não aparece a conferência de estoque para eles, que creio eu que já está em Estoque, só não liberamos" — o
//      Estoque do ERP (as abas Movimentação e Conferência, nas tags da pessoa) aparece também no gestaoestoque.com.
// A regra do Faturador: administrador ou a tela Faturador liberada no grupo (Cadastros › Usuários grupos, a chave
// nf_faturador "ver"). Ter só o Controle de Estoque não abre mais o menu do operador nem o portal.
// A regra do Estoque no portal: quem vem com o nível dele no /me (erp_movimentacao ou erp_produtos) e tem o Controle
// de Estoque "ver" (o portal é só dele). O administrador fica como estava (no portal, o Controle de Estoque e o
// Faturador › Upload NF; o ERP completo não monta ali).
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
// O pessoal de armazém como o /me de produção manda: Controle de Estoque "ver" + tag → erp_movimentacao,
// erp_pedidos e erp_pedidos_estoque (services/erp_acesso).
const ARMAZEM = { erp: false, erp_movimentacao: true, erp_produtos: false, erp_pedidos: true, erp_pedidos_estoque: true }
const PARIS = P({ name: 'paris', stock_tags: ['pi'], permissions: { controle_estoque: v }, ...ARMAZEM })
const FACTOR = P({ name: 'factor', stock_tags: ['mala', 'eletro', 'cd'], permissions: { controle_estoque: v }, ...ARMAZEM })
// thatcher: armazém e também "Chamados e devoluções" (vê o menu inteiro).
const THATCHER = P({ name: 'thatcher', stock_tags: ['us'], permissions: { controle_estoque: v, chamados: { view: true }, devolucoes: { view: true } }, ...ARMAZEM })
// Alguém de armazém a quem o dono liberou a tela Faturador no grupo.
const COM_FATURADOR = P({ name: 'com-faturador', stock_tags: ['pi'], permissions: { controle_estoque: v, nf_faturador: { view: true } }, ...ARMAZEM })
// Só a tela Faturador, sem o Controle de Estoque (o portal não é dele).
const SO_FATURADOR = P({ name: 'so-faturador', permissions: { nf_faturador: { view: true } }, erp: false })
// Sem o nível do Estoque (a chave da Movimentação desligada no servidor): nada de Estoque no portal.
const SEM_NIVEL = P({ name: 'sem-nivel', stock_tags: ['sp'], permissions: { controle_estoque: v }, ...ARMAZEM, erp_movimentacao: false })
// Só a aba Produtos de consulta, sem o Controle de Estoque: fora do portal.
const SO_ESTOQUE = P({ name: 'so-estoque', stock_tags: ['pi'], permissions: { estoque_produtos: { view: true } }, erp: false, erp_movimentacao: false, erp_produtos: true })
// A Produtos de consulta junto com o Controle de Estoque (o marrocos).
const COM_PRODUTOS = P({ name: 'com-produtos', stock_tags: ['pi'], permissions: { controle_estoque: v, estoque_produtos: { view: true } }, ...ARMAZEM, erp_produtos: true })
const ADMIN = P({ name: 'admin', role: 'admin', stock_tags: ['ci', 'sp'], permissions: { controle_estoque: v }, erp: true, erp_movimentacao: false, erp_produtos: false, erp_pedidos: false, erp_pedidos_estoque: false })
const ADMIN_FORA = P({ name: 'admin-fora', role: 'admin', permissions: {}, erp: false, erp_movimentacao: false, erp_produtos: false, erp_pedidos: false, erp_pedidos_estoque: false })
const PORTAIS = ['gestaoestoque.com', 'www.gestaoestoque.com']
const APP = 'app.hadken.com'

// ═══════════════════════════════════════════════ middlewares
function middleware(rel, user, host = APP) {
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
const rodar = async (rel, u, caminho, host, meta) => {
  const url = new URL(caminho, 'https://local.test')
  const r = await middleware(rel, u, host)({ path: url.pathname, query: Object.fromEntries(url.searchParams), fullPath: caminho, meta })
  return r?.para
}
const ERP = '../middleware/erp.ts', DOMINIO = '../middleware/operator-domain.global.ts', GLOBAL = '../middleware/auth.global.ts'
const PERMISSAO = '../middleware/permission.ts'
// A ordem do Nuxt: os globais em ordem alfabética (auth, operator-domain) e depois o da página. Devolve o primeiro desvio.
async function navegar(u, caminho, host, daPagina) {
  for (const rel of [GLOBAL, DOMINIO, ...(daPagina ? [daPagina.rel] : [])]) {
    const r = await rodar(rel, u, caminho, host, daPagina?.meta)
    if (r !== undefined) return r
  }
  return undefined
}
// O que a página /nf-cadastros pede (definePageMeta), lido do arquivo dela.
const fonteFaturador = ler('../pages/nf-cadastros.vue')
// Prévia 176 (M-993, 17/12/2026): só a caixinha Faturador abre a página (o Estoque › Movimentação não abre mais).
assert.match(fonteFaturador, /definePageMeta\(\{\s*middleware: \['permission'\],\s*permission: \{ resource: 'nf_faturador', action: 'view' \},\s*\}\)/)
const PAGINA_FATURADOR = { rel: PERMISSAO, meta: { permission: { resource: 'nf_faturador', action: 'view' } } }
const PAGINA_ESTOQUE = { rel: ERP }
assert.match(ler('../pages/erp-produtos.vue'), /definePageMeta\(\{ middleware: \['erp'\] \}\)/)

// ═══════════════════════════════════════════════ a moldura (ErpTelas.vue), rodando o <script setup>
function moldura(caminho, usuario, host, { dentroDeOutra = false } = {}) {
  const { descriptor } = parse(ler('../components/ErpTelas.vue'))
  const body = descriptor.scriptSetup.content.replace(/^import .*$/gm, '')
  const win = { location: { origin: `https://${host}` }, addEventListener: () => {}, removeEventListener: () => {} }
  if (dentroDeOutra) { win.self = win; win.top = {} }
  const montar = []
  const tela = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
    'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver', 'useRequestURL',
    transpile(body) + '\nreturn { atual, abertas, origem, completo, soPedidos, soMovimentacao, soProdutos }')(
    Vue.ref, Vue.computed, Vue.watch, (fn) => montar.push(fn), () => {}, () => Vue.reactive({ path: caminho, query: {} }),
    () => ({ user: usuario }), () => {}, () => ({ api: async () => ({}) }), () => ({ error: () => {} }), win,
    () => Vue.ref('lista'), () => 'lista', class { observe() {} disconnect() {} }, () => ({ hostname: host }))
  for (const fn of montar) fn()
  return tela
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
  const itens = r.visibleSections.value.flatMap((s) => s.items)
  return { rotas: itens.map((i) => i.to), nomes: itens.map((i) => i.label), item: (to) => itens.find((i) => i.to === to) }
}

;(async () => {
  // ── 1) o operador de armazém no gestaoestoque.com: o menu é Pedidos + Estoque, SEM o Faturador
  for (const host of PORTAIS) {
    for (const u of [PARIS, FACTOR]) {
      const quem = `${u.name} em ${host}`
      const m = menu(u, host)
      assert.deepEqual(m.nomes, ['Pedidos', 'Estoque'], `${quem}: o menu`)
      assert.deepEqual(m.rotas, ['/erp-pedidos', '/erp-produtos'], `${quem}: as rotas`)
      // /nf-cadastros dele volta para a casa (o Pedidos), pelo desvio do operador e pelo do portal.
      assert.equal(await rodar(GLOBAL, u, '/nf-cadastros', host), '/erp-pedidos', `${quem}: auth.global leva o Faturador ao Pedidos`)
      assert.equal(await rodar(DOMINIO, u, '/nf-cadastros', host), '/erp-pedidos', `${quem}: o portal leva o Faturador ao Pedidos`)
      assert.equal(await navegar(u, '/nf-cadastros', host, PAGINA_FATURADOR), '/erp-pedidos', `${quem}: /nf-cadastros → /erp-pedidos`)
      assert.equal(await navegar(u, '/nf-faturamento', host), '/erp-pedidos', `${quem}: o Faturamento NF também`)
      // /erp-produtos abre (os dois globais e o da página), com a moldura do Estoque do ERP.
      assert.equal(await navegar(u, '/erp-produtos', host, PAGINA_ESTOQUE), undefined, `${quem}: o Estoque abre`)
      const t = moldura('/erp-produtos', u, host)
      assert.equal(t.soMovimentacao.value, true, `${quem}: o quadro do Estoque monta no portal`)
      assert.equal(t.completo.value, false, `${quem}: nunca o ERP completo`)
      assert.equal(t.soProdutos.value, false)
      assert.equal(t.atual.value, '/erp-produtos')
      assert.deepEqual(t.abertas.value, ['/erp-produtos'])
      // #products: no nível restrito o ERP abre a Movimentação, com a Conferência ao lado (ver o item 7).
      assert.equal(t.origem('/erp-produtos'), '/erp?embed=1#products')
      // O Pedidos continua igual.
      assert.equal(await navegar(u, '/erp-pedidos', host, PAGINA_ESTOQUE), undefined, `${quem}: o Pedidos continua`)
      assert.equal(moldura('/erp-pedidos', u, host).origem('/erp-pedidos'), '/erp?embed=1#orders/store')
      assert.equal(await navegar(u, '/', host), '/erp-pedidos', `${quem}: a casa continua o Pedidos`)
      // A aba Gerente do Estoque (a página /gerente?area=estoque num quadro dentro da moldura). Eduardo 12/12/2026 ("Em
      // estoque é pro pessoal ver só movimentação"): sem a caixinha "Estoque — aba Gerente" do grupo, o endereço do quadro
      // volta para a casa (o Pedidos); com ela, abria como no app, e o menu continua Pedidos + Estoque.
      assert.equal(await navegar(u, '/gerente?area=estoque&aba=tarefas', host), '/erp-pedidos', `${quem}: sem a caixinha, sem o Gerente do Estoque`)
      assert.equal(await rodar(DOMINIO, u, '/gerente?area=estoque&aba=tarefas', host), '/erp-pedidos', `${quem}: o portal também`)
      const comCaixinha = { ...u, permissions: { ...u.permissions, estoque_gerente: { view: true } } }
      // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — com a caixinha também volta para a casa (até aqui,
      // o quadro abria), nos dois globais (auth.global e o do portal).
      assert.equal(await navegar(comCaixinha, '/gerente?area=estoque&aba=tarefas', host), '/erp-pedidos', `${quem}: com a caixinha, sem o Gerente do Estoque`)
      assert.equal(await rodar(DOMINIO, comCaixinha, '/gerente?area=estoque&aba=tarefas', host), '/erp-pedidos', `${quem}: o portal também, com a caixinha`)
      assert.equal(await rodar(DOMINIO, comCaixinha, '/gerente?area=estoque&aba=chamados', host), '/erp-pedidos', `${quem}: nem os Chamados`)
      assert.deepEqual(menu(comCaixinha, host).nomes, ['Pedidos', 'Estoque'], `${quem}: a caixinha não muda o menu`)
      assert.equal(await navegar(comCaixinha, '/', host), '/erp-pedidos', `${quem}: nem a casa`)
      assert.equal(await rodar(DOMINIO, comCaixinha, '/gerente?area=pedidos&aba=tarefas', host), '/erp-pedidos', `${quem}: só o do Estoque`)
      assert.equal(await rodar(DOMINIO, comCaixinha, '/gerente', host), '/erp-pedidos')
      // Nada de moldura dentro de moldura, e a página do ERP que chegou ao site para no /403.
      assert.deepEqual(moldura('/erp-produtos', u, host, { dentroDeOutra: true }).abertas.value, [], `${quem}: dentro de outra moldura, nada`)
      for (const c of ['/erp', '/erp/assets/app.js']) assert.equal(await rodar(DOMINIO, u, c, host), '/403')
    }
  }

  // ── 2) quem não tem o nível do Estoque não ganha nada no portal
  for (const host of PORTAIS) {
    // Sem erp_movimentacao no /me: sem o item, e o endereço volta para a casa.
    assert.deepEqual(menu(SEM_NIVEL, host).rotas, ['/erp-pedidos'])
    assert.equal(await rodar(DOMINIO, SEM_NIVEL, '/erp-produtos', host), '/erp-pedidos')
    assert.deepEqual(moldura('/erp-produtos', SEM_NIVEL, host).abertas.value, [])
    assert.equal(await rodar(DOMINIO, SEM_NIVEL, '/gerente?area=estoque', host), '/erp-pedidos')
    // Sem o Controle de Estoque (só a Produtos de consulta): o portal não é dele.
    assert.deepEqual(menu(SO_ESTOQUE, host).rotas, [])
    assert.equal(await rodar(DOMINIO, SO_ESTOQUE, '/erp-produtos', host), '/403')
    assert.deepEqual(moldura('/erp-produtos', SO_ESTOQUE, host).abertas.value, [])
    // Com o Controle de Estoque e a Produtos de consulta: o Estoque dele (com as fotos só para ver) também no portal.
    assert.deepEqual(menu(COM_PRODUTOS, host).rotas, ['/erp-pedidos', '/erp-produtos'])
    assert.equal(await navegar(COM_PRODUTOS, '/erp-produtos', host, PAGINA_ESTOQUE), undefined)
    const t = moldura('/erp-produtos', COM_PRODUTOS, host)
    assert.equal(t.soProdutos.value, true)
    assert.equal(t.atual.value, '/erp-produtos')
  }

  // ── 3) com outros módulos (thatcher, o menu inteiro): no portal, o Estoque aparece e o Faturador some
  for (const host of PORTAIS) {
    const m = menu(THATCHER, host)
    assert.ok(m.rotas.includes('/erp-pedidos') && m.rotas.includes('/erp-produtos'), `thatcher em ${host}: ${m.rotas}`)
    assert.equal(m.item('/erp-produtos').label, 'Estoque')
    assert.ok(!m.rotas.includes('/nf-cadastros'), `thatcher em ${host}: sem o Faturador`)
    assert.equal(await navegar(THATCHER, '/nf-cadastros', host, PAGINA_FATURADOR), '/erp-pedidos')
    assert.equal(await navegar(THATCHER, '/erp-produtos', host, PAGINA_ESTOQUE), undefined)
    assert.equal(moldura('/erp-produtos', THATCHER, host).atual.value, '/erp-produtos')
  }

  // ── 4) a pessoa com a tela Faturador liberada no grupo continua vendo (portal e app)
  for (const host of PORTAIS) {
    const m = menu(COM_FATURADOR, host)
    assert.equal(m.item('/nf-cadastros')?.label, 'Faturador', `com a tela liberada em ${host}: o item fica`)
    assert.equal(await navegar(COM_FATURADOR, '/nf-cadastros', host, PAGINA_FATURADOR), undefined, `com a tela liberada em ${host}: abre`)
    assert.ok(m.rotas.includes('/erp-produtos') && m.rotas.includes('/erp-pedidos'))
    // Só a tela Faturador, sem o Controle de Estoque: o portal continua fechado para ela.
    assert.equal(await rodar(DOMINIO, SO_FATURADOR, '/nf-cadastros', host), '/403')
  }
  for (const u of [COM_FATURADOR, SO_FATURADOR]) {
    assert.equal(menu(u, APP).item('/nf-cadastros')?.label, 'Faturador', `${u.name} no app: o item fica`)
    assert.equal(await navegar(u, '/nf-cadastros', APP, PAGINA_FATURADOR), undefined, `${u.name} no app: abre`)
  }
  // A caixinha que manda é a do grupo: sem ela, nem "editar" no Controle de Estoque abre o portal do Faturador.
  assert.equal(await rodar(DOMINIO, P({ stock_tags: ['pi'], permissions: { controle_estoque: v, nf_faturador: { view: false, edit: true } }, ...ARMAZEM }), '/nf-cadastros', 'gestaoestoque.com'), '/erp-pedidos')

  // ── 5) o administrador no portal continua com o que tinha
  for (const host of PORTAIS) {
    for (const u of [ADMIN, ADMIN_FORA]) {
      const quem = `${u.name} em ${host}`
      assert.equal(await navegar(u, '/', host), '/controle-estoque', `${quem}: a casa é o Controle de Estoque`)
      assert.equal(await navegar(u, '/controle-estoque', host), undefined)
      assert.equal(await navegar(u, '/nf-cadastros', host, PAGINA_FATURADOR), undefined, `${quem}: o Faturador › Upload NF abre`)
      const m = menu(u, host)
      // M-960 (16/12/2026): o item Controle de Estoque voltou, só para o administrador, em Retirar.
      assert.ok(m.rotas.includes('/controle-estoque'), `${quem}: o item Controle de Estoque`)
      assert.equal(m.item('/nf-cadastros')?.label, 'Faturador', `${quem}: o item Faturador`)
      assert.ok(!m.rotas.includes('/erp-produtos'), `${quem}: sem o Estoque (o ERP completo não monta no portal)`)
      assert.equal(await rodar(DOMINIO, u, '/erp-produtos', host), '/controle-estoque')
      assert.deepEqual(moldura('/erp-produtos', u, host).abertas.value, [])
      assert.deepEqual(moldura('/erp-pedidos', u, host).abertas.value, [])
    }
  }
  // No portal a página do Faturador mostra só a aba Upload NF (o que a página já fazia).
  assert.match(fonteFaturador, /const abasVisiveis = computed\(\(\) => TABS\.filter\(t => t\.key === 'upload-nf' \? canViewUpload\.value : canViewCadastros\.value && !portalEstoque\)\)/)

  // ── 6) no app.hadken.com nada muda para ninguém, além do Faturador do operador
  // O operador: perde só o Faturador (o Estoque ele já tinha ali).
  for (const u of [PARIS, FACTOR]) {
    assert.deepEqual(menu(u, APP).nomes, ['Pedidos', 'Estoque'], `${u.name} no app`)
    assert.equal(await navegar(u, '/nf-cadastros', APP, PAGINA_FATURADOR), '/erp-pedidos', `${u.name} no app: o Faturador volta para o Pedidos`)
    assert.equal(await navegar(u, '/erp-produtos', APP, PAGINA_ESTOQUE), undefined)
    assert.equal(moldura('/erp-produtos', u, APP).atual.value, '/erp-produtos')
  }
  // Prévia 176 (M-993, 17/12/2026, dono: "Não tem acesso ao faturador, porém aparece o faturador no usuário"): quem
  // tem o Controle de Estoque e não tem a caixinha Faturador perde o Faturador (e o Upload NF) também no app.
  assert.equal(menu(THATCHER, APP).item('/nf-cadastros'), undefined)
  assert.equal(await navegar(THATCHER, '/nf-cadastros', APP, PAGINA_FATURADOR), '/403')
  assert.deepEqual(nav.TABS_NF[0], { to: '/nf-cadastros', label: 'Faturador', resource: 'nf_faturador' })
  // O grupo Vendas no ar (17/12/2026: israel, londres, marrocos, teste; tem o Controle de Estoque, não o Faturador):
  // sem o item Faturador e /nf-cadastros vai para o 403.
  {
    const ve = { view: true, edit: true }, so = { view: true }
    const VENDAS = P({
      name: 'israel', stock_tags: ['ci', 'pi'], atendimento: true, erp: false, erp_movimentacao: true, erp_produtos: true, erp_pedidos: true, erp_pedidos_estoque: true,
      permissions: {
        anuncios: ve, atendimento_caixa: so, atendimento_metricas: so, atendimento_zap: ve, chamados: ve, controle_estoque: ve, devolucoes: so,
        erp_pedidos: ve, estoque_produtos: ve, faturamento: so, logistica: so, lojas_info: so, marketing: so, marketing_lives: ve, produtos: ve,
        reembolso: ve, tabela_precos: so, tabela_precos_contas: so, tabela_precos_produtos: ve, tabela_precos_tarefas: so,
      },
    })
    assert.equal(menu(VENDAS, APP).item('/nf-cadastros'), undefined, 'grupo Vendas no app: sem o Faturador')
    assert.equal(await navegar(VENDAS, '/nf-cadastros', APP, PAGINA_FATURADOR), '/403', 'grupo Vendas no app: /nf-cadastros vai para o 403')
  }
  // O administrador: o grupo Faturador (com o Faturamento NF), o Estoque e o Pedidos do ERP completo, o Controle.
  const adm = menu(ADMIN, APP)
  assert.equal(adm.item('/nf-cadastros')?.label, 'Faturador')
  for (const r of ['/erp-produtos', '/erp-pedidos']) assert.ok(adm.rotas.includes(r), `admin no app: ${r}`)
  assert.ok(adm.rotas.includes('/controle-estoque'), 'admin no app: o item Controle de Estoque (M-960, em Retirar)')
  assert.equal(moldura('/erp-produtos', ADMIN, APP).completo.value, true)
  const fora = menu(ADMIN_FORA, APP)
  assert.ok(!fora.rotas.includes('/erp-produtos') && fora.rotas.includes('/erp-pedidos') && fora.rotas.includes('/nf-cadastros'))
  // Só a Produtos de consulta, sem o Controle de Estoque: o Estoque no app, como antes.
  assert.deepEqual(menu(SO_ESTOQUE, APP).rotas, ['/erp-produtos'])
  assert.equal(moldura('/erp-produtos', SO_ESTOQUE, APP).atual.value, '/erp-produtos')
  assert.equal(await navegar(SO_ESTOQUE, '/erp-produtos', APP, PAGINA_ESTOQUE), undefined)

  // ── 7) dentro da tela do ERP, o nível restrito tem só a Movimentação, com as rotas dele. 11/12/2026 (dono: "a
  // conferência é só do administrador"): a Conferência saiu das rotas e das abas de quem entra por tag
  // (o comportamento de verdade está em apps/api/erp_local_tests/conferencia.cjs e movimentacao.cjs).
  const estatico = (nome) => ler(`../../api/app/erp_local/static/${nome}`)
  const rotasDoNivel = estatico('nivel.js').match(/const ERP_ROTAS_MOVIMENTACAO=\[([^\]]*)\]/)[1]
  for (const r of ['/api/estoque/movimentacao', '/api/estoque/check']) assert.ok(rotasDoNivel.includes(`'${r}'`), r)
  assert.ok(!rotasDoNivel.includes("'/api/estoque/conferencia'"), 'a Conferência é só do administrador')
  assert.ok(!rotasDoNivel.includes('erp-local'), 'nenhum dado do ERP no nível restrito')
  const movimento = estatico('product-movement.js')
  assert.match(movimento, /\[\['movimentacao','Movimentação'\]\]/, 'a aba Movimentação')
  assert.doesNotMatch(movimento, /\['conferencia','Conferência'\]/, 'sem a aba Conferência para quem entra por tag')
  // 11/12/2026 (5ae1dbfb5): a equipe de venda sem a Movimentação cai na aba Anúncios; quem tem a Movimentação (o
  // armazém), como antes.
  assert.match(movimento, /page='products';productsView=erpPessoa\?\.produtos\?CONS_VIEW:erpPessoa\?\.movimentacao\|\|!erpPessoa\?\.anuncios\?'movimentacao':'listings'/, '#products abre a Movimentação de quem não tem a Produtos')
  // O portal serve a página /erp e os arquivos dela pelo portão dos dois níveis, e /api/* pela API.
  const caddy = ler('../../../infra/caddy/Caddyfile')
  const portal = caddy.slice(caddy.indexOf('gestaoestoque.com, www.gestaoestoque.com {'))
  assert.match(portal, /@erp_tela path \/erp \/erp\/assets\/\*[\s\S]*?uri \/api\/erp-gate\/authorize-tela[\s\S]*?reverse_proxy erp:8765/)
  assert.match(portal, /@api path \/api \/api\/\*\s*handle @api \{\s*reverse_proxy api:8000/)

  console.log('ok portal-estoque-1112')
})().catch((e) => { console.error(e); process.exit(1) })
