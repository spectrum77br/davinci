// Run from apps/web: node tests/historico-usuarios-m967.cjs
// M-967 (16/12/2026): Cadastros › Usuários › Histórico. A página, o Layout, a gaveta e a janela do Excel
// DE VERDADE num DOM (jsdom); o servidor é um dublê no formato da M-966. Trava:
//  - a subaba: Usuários | Grupos | Tarefas | Histórico, quem a vê e o 404 dos outros;
//  - Nome | Local | Ação | Horário, a busca e os filtros que vão ao servidor, o período e as páginas;
//  - o Excel: o período da janela, as colunas da tela, o erro em vermelho;
//  - M-968: "Quem pode ver" só para quem gerencia, gravando na hora; os endereços antigos do Histórico;
//  - o Local: o caminho de cada tela do site e do ERP, e o cabeçalho só nos pedidos à API do DaVinci.
// Só dados inventados; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/usuarios-historico', pretendToBeVisual: true, virtualConsole: new VirtualConsole() })
for (const nome of ['window', 'document', 'navigator', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'localStorage']) {
  Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const HOJE = '2026-12-16'
const icones = new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const reka = { PopoverRoot: passa, PopoverTrigger: passa, PopoverPortal: passa, PopoverContent: { setup: (_, { slots }) => () => Vue.h('div', slots.default?.()) } }
const libs = { '~/lib/navGroups': nav }
function requerer(n) {
  if (n === 'vue') return Vue
  if (n === 'lucide-vue-next') return icones
  if (n === 'reka-ui') return reka
  if (n === '~/lib/date') return { isoToday: () => HOJE }
  if (!n.startsWith('~/')) return require(n)
  if (!libs[n]) new Function('exports', 'require', transpile(ler(`${n.slice(2)}.ts`)))(libs[n] = {}, requerer)
  return libs[n]
}
const H = requerer('~/lib/historico')
const L = requerer('~/lib/localDaTela')
const P = requerer('~/lib/localNoPedido')

// ═══════════════════════════════════════════════ 1) o período
assert.deepEqual(H.periodoDoAtalho('hoje'), { de: HOJE, ate: HOJE })
assert.deepEqual(H.periodoDoAtalho('7'), { de: '2026-12-10', ate: HOJE }, '7 dias contando hoje')
assert.deepEqual(H.periodoDoAtalho('30'), { de: '2026-11-17', ate: HOJE })
assert.deepEqual(H.ultimosDias(366), { de: '2025-12-16', ate: HOJE })
assert.equal(H.diasDoPeriodo(H.ultimosDias(366)), 366)
assert.equal(H.atalhoDoPeriodo({ de: '2026-12-10', ate: HOJE }), '7')
assert.equal(H.atalhoDoPeriodo({ de: '2026-12-09', ate: '2026-12-15' }), '', '7 dias que não terminam hoje não são o atalho')
assert.equal(H.erroDoPeriodo({ de: '', ate: HOJE }), 'Escolha o De e o Até.')
assert.equal(H.erroDoPeriodo({ de: HOJE, ate: '2026-12-15' }), 'O Até vem antes do De.')
assert.equal(H.erroDoPeriodo({ de: '2025-12-15', ate: HOJE }), 'No máximo 366 dias.')
assert.equal(H.erroDoPeriodo({ de: '2025-12-16', ate: HOJE }), '')
assert.equal(H.diaEHora('2026-12-16T11:24:17Z'), '16/12/2026 08:24:17', 'dia, hora e segundos de Brasília')
assert.equal(H.diaEHora('2026-12-16T03:00:05Z'), '16/12/2026 00:00:05', 'meia-noite é 00, não 24')
assert.equal(H.diaEHora(null), '—')

// ═══════════════════════════════════════════════ 2) o Local: a tela de cada endereço
const ADMIN = { role: 'admin', status: 'active', permissions: {}, historico: true, historico_threema: true, atendimento: true }
const VENDAS = { role: 'user', status: 'active', permissions: { cadastro: { view: true }, marketing: { view: true } }, historico: true }
const local = (url, pessoa = ADMIN) => {
  const u = new URL(url, 'http://localhost')
  return L.localDaTela({ path: u.pathname, query: Object.fromEntries(u.searchParams) }, pessoa)
}
for (const [url, nome] of [
  ['/alertas', 'Cadastros › Integrações › Alertas'], // o exemplo do dono
  ['/integrations', 'Cadastros › Integrações'],
  ['/usuarios', 'Cadastros › Usuários'],
  ['/usuarios/', 'Cadastros › Usuários'],
  ['/usuarios-grupos', 'Cadastros › Usuários › Grupos'],
  ['/usuarios-historico', 'Cadastros › Usuários › Histórico'],
  ['/cadastros/categoria-venda', 'Cadastros › Venda › Categoria'],
  ['/cadastros/lojas-celular', 'Cadastros › Contas › Celular'],
  ['/cadastros/financeiro-conta-financeira', 'Cadastros › Financeiro › Conta financeira'], // M-1068: era /bancos (Cadastros › Banco); M-1119: a subaba Conta financeira (o nome não repete)
  ['/cadastros/financeiro-conta-banco', 'Cadastros › Financeiro › Conta financeira › Banco'], // M-1119
  ['/cadastros/financeiro-conta-categoria', 'Cadastros › Financeiro › Conta financeira › Categoria'], // M-1119
  ['/cadastros/financeiro-categoria', 'Cadastros › Financeiro › Contas › Categoria'], // M-1094, M-1116
  ['/cadastros/financeiro-categoria-grupo', 'Cadastros › Financeiro › Contas › Grupo'], // M-1116
  ['/cadastros/financeiro-categoria-tipo', 'Cadastros › Financeiro › Contas › Tipo'], // M-1116
  ['/cadastros/financeiro-parceiro-modelo', 'Cadastros › Financeiro › Parceiro › Categoria'], // M-1117: era Parceiro modelo
  ['/cadastros/financeiro-parceiro', 'Cadastros › Financeiro › Parceiro'], // M-1117: a subaba Parceiro (o nome não repete)
  ['/envios-threema', 'Cadastros › Threema'],
  ['/envios-threema?aba=grupos', 'Cadastros › Threema › Grupos'],
  ['/threema-envios?chave=x', 'Cadastros › Threema › Envios'],
  ['/tarefas', 'Cadastros › Usuários › Tarefas'],
  ['/financeiro/contas/pagar', 'Financeiro › Contas › Pagar'],
  ['/financeiro/contas/gerente?gerente=resumo', 'Financeiro › Contas › Gerente › Resumo'],
  ['/nf-faturamento', 'Faturador › Faturamento NF'],
  ['/pricing/tabela', 'Vendas'],
  ['/pricing/comissao', 'Vendas › Faturamento › Comissão'],
  ['/pricing/tarefas', 'Vendas › Gerente › Tarefas'],
  ['/conciliacao', 'Conciliação › Gerente'],
  ['/conciliacao?visao=gerente&gerente=resumo', 'Conciliação › Gerente › Resumo'],
  ['/conciliacao?visao=extrato', 'Conciliação › Extrato do dia'],
  ['/atendimento', 'Atendimento › Gerente'],
  ['/atendimento?conversa=abc', 'Atendimento › Caixa'],
  ['/importacao?cat=lote', 'Compras › Lote'],
  ['/chamados?tab=gerente&gerente=casos', 'Chamados › Gerente › Casos'],
  ['/importacao?cat=gerente&gerente=casos', 'Compras › Gerente'],
  ['/importacao?cat=mala', 'Compras'],
  ['/ouvidoria/robos?aba=ocorrencias', 'Ouvidoria › Robôs › Ocorrências'],
  ['/gerente?area=estoque&aba=tarefas', 'Estoque › Gerente'],
  ['/erp-produtos', 'Estoque'],
  ['/app-uranyx/receitas', 'App Uranyx'],
  ['/login', null],
  ['/', null],
  ['/constructor', null],
  ['/produtos?aba=constructor', 'Produtos'],
]) assert.equal(local(url), nome, url)
// Quem não é administrador: as Tarefas são o item do menu; sem o Gerente, fica o nome da tela.
assert.equal(local('/tarefas', VENDAS), 'Tarefas')
assert.equal(local('/conciliacao', VENDAS), 'Conciliação')
assert.equal(local('/conciliacao?visao=gerente', VENDAS), 'Conciliação')
assert.equal(local('/usuarios-historico', VENDAS), 'Cadastros › Usuários › Histórico')
// O Atendimento abre na Caixa ou, para quem não a tem no grupo, na primeira aba da pessoa.
const doAtendimento = (...abas) => ({ role: 'user', status: 'active', permissions: {}, atendimento: true, atendimento_abas: abas })
for (const [url, pessoa, nome] of [
  ['/atendimento', doAtendimento('caixa', 'garantia', 'metricas'), 'Atendimento › Caixa'],
  ['/atendimento?tab=metricas', doAtendimento('caixa', 'metricas'), 'Atendimento › Métricas'],
  ['/atendimento', doAtendimento('garantia', 'metricas'), 'Atendimento › Garantia'],
  ['/atendimento?conversa=abc', doAtendimento('garantia'), 'Atendimento › Garantia'],
  ['/atendimento?tab=mail', doAtendimento('metricas'), 'Atendimento › Métricas'],
  ['/atendimento?tab=mail', doAtendimento('caixa', 'garantia'), 'Atendimento › Caixa'],
  ['/atendimento', doAtendimento(), 'Atendimento'],
  ['/atendimento', { ...doAtendimento(), atendimento_abas: undefined }, 'Atendimento › Caixa'],
  ['/atendimento', { ...ADMIN, atendimento_abas: ['caixa', 'garantia', 'metricas'] }, 'Atendimento › Gerente'],
]) assert.equal(local(url, pessoa), nome, `${url} ${pessoa.atendimento_abas}`)
// Tudo o que pode sair está na lista, cabe no limite do servidor (120) e vira cabeçalho válido.
const doSite = L.locaisDoSite()
assert.equal(new Set(doSite).size, doSite.length)
for (const nome of doSite) {
  assert.ok(nome.length <= 120 && !/ › $|^ › | ›  ›/.test(nome), nome)
  assert.match(L.valorDoCabecalho(nome), /^[\x21-\x7e]+$/, nome)
  assert.equal(decodeURIComponent(L.valorDoCabecalho(nome)), nome)
}
for (const url of ['/alertas', '/usuarios-historico', '/pricing/comissao', '/conciliacao?visao=gerente&gerente=resumo', '/atendimento', '/importacao?cat=lote', '/gerente?area=pedidos']) assert.ok(doSite.includes(local(url)), url)

// ═══════════════════════════════════════════════ 3) o cabeçalho: só na API do próprio site
;(async () => {
  const idas = []
  const real = async (u, o) => { idas.push([u instanceof Request ? u.url : String(u), o ? Object.fromEntries(new Headers(o.headers)) : null]); return 'ok' }
  const f = P.fetchComLocal(real, 'http://localhost')
  await f('/api/x')
  assert.deepEqual(idas.pop(), ['/api/x', null], 'sem tela conhecida, o pedido sai como veio')
  P.usarLocal(() => 'Cadastros › Banco')
  await f('/api/x', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
  assert.deepEqual(idas.pop(), ['/api/x', { 'content-type': 'application/json', 'x-davinci-local': 'Cadastros%20%E2%80%BA%20Banco' }])
  await f('http://localhost/api/y')
  assert.equal(idas.pop()[1]['x-davinci-local'], 'Cadastros%20%E2%80%BA%20Banco')
  await f(new Request('http://localhost/api/z', { headers: { a: 'b' } }))
  assert.deepEqual(idas.pop()[1], { a: 'b', 'x-davinci-local': 'Cadastros%20%E2%80%BA%20Banco' }, 'os cabeçalhos do Request ficam')
  for (const fora of ['https://open-api.exemplo.com/api/x', '/_nuxt/a.js', '/apidoc', 'blob:http://localhost/1', 'http://localhost:9/api/x']) {
    await f(fora, { headers: { a: 'b' } })
    assert.deepEqual(idas.pop(), [fora, { a: 'b' }], `${fora} não leva o cabeçalho`)
  }
  P.usarLocal(() => { throw new Error('tela quebrada') })
  await f('/api/x')
  assert.deepEqual(idas.pop(), ['/api/x', null], 'um erro aqui nunca atrapalha o pedido')
  P.usarLocal(() => null)
  assert.match(ler('composables/useApi.ts'), /headers: comLocal\(opts\.headers \?\? requestHeaders\)/)
  assert.match(ler('plugins/local-da-tela.client.ts'), /usarLocal\(\(\) => localDaTela\(router\.currentRoute\.value, auth\.user\)\)\s+window\.fetch = fetchComLocal\(window\.fetch\.bind\(window\), window\.location\.origin\)/)

  // ─────────────── as telas do ERP
  const estatico = (n) => fs.readFileSync(path.resolve(__dirname, '../../api/app/erp_local/static', n), 'utf8')
  const scripts = [...estatico('index.html').matchAll(/assets\/([\w.-]+\.js)/g)].map((m) => m[1])
  assert.deepEqual(scripts.slice(0, 2), ['nivel.js', 'local-da-tela.js'], 'logo depois da cerca')
  function erp({ portao = true, ...estado }) {
    const pedidos = []
    const win = { fetch: async (u, o) => { pedidos.push([String(u), o ? Object.fromEntries(new Headers(o.headers)) : null, o?.headers]) } }
    const tela = { page: 'products', productsView: 'products', editingProduct: '', salesView: 'store', pvSubaba: null, ...estado }
    const nomes = Object.keys(tela)
    const todos = new Function('window', 'location', 'erpAtrasDoPortao', ...nomes, `${estatico('local-da-tela.js')}\nreturn LOCAIS_DO_ERP`)(
      win, new URL('http://localhost/erp?embed=1'), () => portao, ...Object.values(tela))
    return { todos, pedir: async (u, o) => { await win.fetch(u, o); const [, h] = pedidos.pop(); return h?.['x-davinci-local'] ? decodeURIComponent(h['x-davinci-local']) : null }, win, pedidos }
  }
  for (const [estado, nome] of [
    [{ productsView: 'movimentacao' }, 'Estoque › Movimentação'],
    [{ productsView: 'listings' }, 'Estoque › Anúncios'],
    [{ productsView: 'consulta' }, 'Estoque › Produtos'],
    [{ productsView: 'listings', editingProduct: 'SKU-1' }, 'Estoque › Produtos'],
    [{ productsView: 'outra' }, 'Estoque'],
    [{ page: 'orders', pvSubaba: 'pedidos' }, 'Pedidos'],
    [{ page: 'orders', pvSubaba: 'reembolsos' }, 'Pedidos › Reembolsos'],
    [{ page: 'orders', salesView: 'own', pvSubaba: 'reembolsos' }, 'Pedidos'],
    [{ page: 'accounts' }, null],
  ]) assert.equal(await erp(estado).pedir('/api/estoque/x'), nome, JSON.stringify(estado))
  for (const u of ['/api/erp-local/state', 'https://fora.exemplo.com/api/x', '/erp/assets/x.js']) assert.equal(await erp({}).pedir(u), null, u)
  assert.equal(await erp({ portao: false }).pedir('/api/estoque/x'), null, 'o ERP aberto sozinho não manda')
  {
    const e = erp({})
    await e.win.fetch('/api/logistica/status', { method: 'POST', headers: { 'X-DaVinci-Logistica-Plataformas': '1' } })
    assert.deepEqual(e.pedidos.pop()[1], { 'x-davinci-local': 'Estoque%20%E2%80%BA%20Produtos', 'x-davinci-logistica-plataformas': '1' }, 'os outros cabeçalhos ficam')
    // O formato é o da tela: o objeto comum continua objeto comum, com os nomes como vieram (a cerca do nivel.js lê
    // por eles); um Headers continua Headers, e os dela não são mexidos.
    const daTela = { 'Idempotency-Key': 'k1' }
    await e.win.fetch('/api/pedidos-venda/1/trocar-produto', { method: 'POST', headers: daTela })
    assert.deepEqual(e.pedidos.pop()[2], { 'Idempotency-Key': 'k1', 'X-DaVinci-Local': 'Estoque%20%E2%80%BA%20Produtos' })
    assert.deepEqual(daTela, { 'Idempotency-Key': 'k1' })
    await e.win.fetch('/api/x', { headers: new Headers({ a: 'b' }) })
    assert.deepEqual(e.pedidos.pop()[1], { a: 'b', 'x-davinci-local': 'Estoque%20%E2%80%BA%20Produtos' })
    await e.win.fetch('/api/x')
    assert.deepEqual(e.pedidos.pop()[2], { 'X-DaVinci-Local': 'Estoque%20%E2%80%BA%20Produtos' })
    // A lista e as abas de hoje do ERP.
    const abas = [...estatico('listings-tab.js').match(/const productViews=\[(.*?)\]\.sort/)[1].matchAll(/'([^']+)'\]/g)].map((m) => `Estoque › ${m[1]}`)
    const subabas = [...estatico('pedidos2.js').match(/const PV_SUBABAS=\[(.*?)\];/)[1].matchAll(/'([^']+)'\]/g)].map((m) => (m[1] === 'Pedidos' ? 'Pedidos' : `Pedidos › ${m[1]}`))
    for (const n of [...abas, ...subabas, 'Estoque › Gerente']) assert.ok(e.todos.includes(n), n)
    // O servidor conhece cada pedaço de cada nome do site e do ERP (o nome inteiro: locais.do_cabecalho).
    const doServidor = ['nomes', 'locais'].map((n) => ler(`../api/app/historico/${n}.py`)).join('\n')
    const pedacosConhecidos = new Set([...doServidor.matchAll(/"([^"\n]+)"/g)].flatMap((m) => m[1].split(' › ')))
    for (const n of [...doSite, ...e.todos]) for (const p of n.split(' › ')) assert.ok(pedacosConhecidos.has(p), `${n}: "${p}" não está em historico/locais.py`)
  }

  // ═══════════════════════════════════════════════ 4) a subaba e quem entra
  const tos = (u) => nav.allowedTabs(nav.TABS_USUARIOS, u).map((t) => t.to)
  assert.deepEqual(tos(ADMIN), ['/usuarios', '/usuarios-grupos', '/tarefas', '/usuarios-historico'])
  assert.deepEqual(tos({ ...ADMIN, historico: undefined }), ['/usuarios', '/usuarios-grupos', '/tarefas'], 'administrador sem a chave não vê')
  assert.deepEqual(tos(VENDAS), ['/usuarios-historico'], 'com o Histórico no grupo, só ele')
  assert.deepEqual(tos({ ...VENDAS, historico: undefined }), [])
  assert.equal(nav.allowedTabs(nav.TABS_CADASTROS, VENDAS).find((t) => t.label === 'Usuários').to, '/usuarios-historico')
  let meta
  const barrados = []
  let mundo
  Object.assign(globalThis, {
    definePageMeta: (m) => { meta = m },
    useAuthStore: () => ({ user: mundo.user }),
    createError: (e) => e, abortNavigation: (e) => { barrados.push(e.statusCode); return false },
    useOrdemColunas: pecaDaOrdem({ onMounted: Vue.onMounted, localStorage }).useOrdemColunas,
    navigateTo: (para, opcoes) => ({ para, opcoes }),
    useApi: () => ({ api: async (url, { query, responseType, method, body } = {}) => {
      if (method) { mundo.gravados.push([method, url, body]); if (mundo.falha) throw mundo.falha; return { ok: true } }
      mundo.chamadas.push([url, structuredClone(query ?? null), ...(responseType ? [responseType] : [])])
      return structuredClone(await mundo.servidor(url, query))
    } }),
  })
  const componentes = {}
  const componente = (arq) => {
    if (!componentes[arq]) {
      const { descriptor, errors } = parse(ler(arq), { filename: arq.split('/').pop() })
      assert.deepEqual(errors, [], arq)
      const mod = { exports: {} }
      new Function('require', 'module', 'exports', transpile(compileScript(descriptor, { id: arq, inlineTemplate: true }).content))(requerer, mod, mod.exports)
      componentes[arq] = mod.exports.default
    }
    return componentes[arq]
  }

  // ═══════════════════════════════════════════════ 5) a tela
  const REGISTROS = [
    { id: 11, criado_em: '2026-12-16T11:24:17Z', ator: 'Ana', via: 'site', tela: 'Cadastros › Integrações › Alertas', acao: null, acao_texto: 'alterou alerta · Estoque baixo · +2 alterações', metodo: 'PUT', status: 200, n_alteracoes: 3, itens: null, alteracoes: [{ id: 1, tabela: 't', entidade: 'Alerta', operacao: 'U', verbo: 'alterou', item: 'Estoque baixo', campos: [{ campo: 'a', nome: 'Limite', antes: '5', depois: '9' }], vezes: 1 }] },
    { id: 10, criado_em: '2026-12-16T11:00:00Z', ator: 'Bruno', via: 'claude', tela: null, acao: 'enviou o preço', acao_texto: 'enviou o preço · SKU-1 · terminou com erro', metodo: 'POST', status: 502, n_alteracoes: 0, itens: 'SKU-1', alteracoes: [] },
    { id: 9, criado_em: '2026-12-15T02:59:59Z', ator: 'Sistema', via: 'site', tela: 'Pedidos', acao: 'entrou', acao_texto: 'entrou', metodo: 'POST', status: 200, n_alteracoes: 0, itens: null, alteracoes: [] },
  ]
  const LISTAS = {
    atores: [{ id: 'u-a', nome: 'Ana' }, { id: 'u-b', nome: 'Bruno' }, { id: 'sistema', nome: 'Sistema' }],
    locais: [{ id: 'l1', nome: 'Cadastros › Integrações › Alertas' }, { id: 'l2', nome: 'Pedidos' }, { id: 'em_branco', nome: '(em branco)' }],
    acoes: [{ id: 'a1', nome: 'alterou alerta' }, { id: 'a2', nome: 'entrou' }, { id: 'a3', nome: 'enviou o preço' }],
  }
  const servidor = (extra = {}) => async (url) => {
    if (url === '/api/historico') {
      if (mundo.falha) throw mundo.falha
      return { items: REGISTROS, total: 3, pode_gerenciar: false, telas: [], pessoas: [], ...LISTAS, ...extra }
    }
    if (url === '/api/historico/acesso') return [
      { id: 'u-h', nome: 'Helena', liberado: true, pode_gerenciar: true, situacao: null },
      { id: 'u-a', nome: 'Ana', liberado: true, pode_gerenciar: false, situacao: null },
      { id: 'u-c', nome: 'Caio', liberado: false, pode_gerenciar: false, situacao: null },
      { id: 'u-d', nome: 'Davi', liberado: false, pode_gerenciar: false, situacao: 'desativado' },
    ]
    if (url === '/api/historico/excel') { if (mundo.falha) throw mundo.falha; return 'planilha' }
    const m = /^\/api\/historico\/(\d+)$/.exec(url)
    if (m) return { ...REGISTROS.find((r) => r.id === Number(m[1])), pagina: '/alertas', caminho: '/api/alertas/1', ip: '10.0.0.1', corpo: { limite: 9, senha: { _oculto: true } } }
    throw new Error(`o dublê não conhece ${url}`)
  }
  const pedacos = (no) => (no.nodeType === 3 ? [no.textContent] : [...no.childNodes].flatMap(pedacos))
  const texto = (no) => (no ? pedacos(no).join(' ').replace(/\s+/g, ' ').trim() : '')
  const esperar = async (ms = 0) => { await new Promise((r) => setTimeout(r, ms)); for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
  let desmontar = () => {}
  async function montar({ user = ADMIN, extra, falha } = {}) {
    desmontar()
    mundo = { user, chamadas: [], gravados: [], servidor: servidor(extra), falha }
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const quebras = []
    const app = Vue.createApp(componente('pages/usuarios-historico.vue'))
    app.config.warnHandler = (m) => quebras.push(m)
    app.config.errorHandler = (e) => quebras.push(String(e?.stack || e))
    registrarTopo(app, { user, rota: '/usuarios-historico' })
    for (const n of ['LayoutColunasMenu', 'HistoricoDetalhe', 'HistoricoExcelJanela', 'HistoricoQuemPodeVer']) app.component(n, componente(`components/${n}.vue`))
    app.mount(raiz)
    desmontar = () => { app.unmount(); raiz.remove(); assert.deepEqual(quebras, []) }
    await esperar()
    const um = (s) => document.querySelector(s)
    const t = {
      um, todos: (s) => [...document.querySelectorAll(s)],
      pedidos: () => mundo.chamadas.splice(0),
      async clicar(s, ms) { const b = typeof s === 'string' ? um(s) : s; assert.ok(b, `existe ${s}`); b.click(); await esperar(ms) },
      async digitar(s, v, ms) { const i = um(s); assert.ok(i, `existe ${s}`); i.value = v; i.dispatchEvent(new window.Event('input')); await esperar(ms) },
      linhas: () => t.todos('[data-registro]').map((tr) => [...tr.querySelectorAll('[data-celula]')].map(texto)),
      colunas: () => t.todos('[data-tabela-historico] th').map(texto),
      filtrar: (rotulo) => t.clicar(t.todos('button').find((b) => b.getAttribute('aria-label')?.endsWith(`: ${rotulo}`))),
      caixa: (chave, rotulo) => t.todos(`[data-quadro="${chave}"] label`).find((l) => texto(l) === rotulo).querySelector('input'),
    }
    return t
  }
  const ESPERA = 320
  let t = await montar()
  assert.equal(meta.middleware.length, 1)
  const entrar = (query = {}) => meta.middleware[0]({ fullPath: '/usuarios-historico', query })
  assert.equal(entrar(), undefined, 'com a chave, entra')
  // M-968: /historico (e o ?ver=threema dele) leva às telas novas.
  assert.ok(ler('nuxt.config.ts').includes("    '/historico': { redirect: '/usuarios-historico' },"))
  assert.ok(!fs.existsSync(path.resolve(__dirname, '../pages/historico.vue')), 'a tela antiga saiu')
  assert.deepEqual(entrar({ ver: 'threema', chave: 'x', dias: '180' }), { para: { path: '/threema-envios', query: { chave: 'x', dias: '180' } }, opcoes: { replace: true } })
  mundo.user = { ...ADMIN, historico: undefined }
  entrar()
  assert.deepEqual(barrados, [404], 'sem a chave, a página não existe, nem para administrador')

  const PADRAO = { de: '2026-12-10', ate: HOJE, limit: 100, offset: 0 }
  assert.deepEqual(t.pedidos(), [['/api/historico', PADRAO]], 'abre nos últimos 7 dias')
  assert.deepEqual(t.colunas(), ['Nome', 'Local', 'Ação', 'Horário'])
  assert.deepEqual(t.linhas(), [
    ['Ana', 'Cadastros › Integrações › Alertas', 'alterou alerta · Estoque baixo · +2 alterações', '16/12/2026 08:24:17'],
    ['Bruno via Claude', '—', 'enviou o preço · SKU-1 terminou com erro', '16/12/2026 08:00:00'],
    ['Sistema', 'Pedidos', 'entrou', '14/12/2026 23:59:59'],
  ])
  assert.equal(texto(t.um('[data-contador]')), '1–3 de 3')
  assert.equal(t.um('[data-paginas]'), null, 'com uma página só, sem os botões')
  assert.deepEqual(t.todos('[data-cadastros-barra] > * [data-acao], [data-cadastros-barra] > [data-acao]').map((b) => b.dataset.acao).filter((a) => !a.startsWith('layout-')), ['layout', 'excel', 'atualizar'], 'Layout, Excel e Atualizar; sem Incluir nem, para quem não gerencia, Quem pode ver')
  assert.deepEqual(t.todos('[data-tabela-historico] th').map((th) => th.style.width), ['150px', '330px', '', '160px'])
  assert.equal(t.todos('[data-celula="acao"] .truncate')[0].title, 'alterou alerta · Estoque baixo · +2 alterações', 'o mouse mostra tudo')
  assert.ok(t.um('[data-cadastros-topo]').textContent.includes('Histórico'))

  // ─────────────── a busca e os filtros vão ao servidor
  await t.digitar('[data-campo="busca"]', ' alerta ')
  assert.deepEqual(t.pedidos(), [], 'espera a pessoa parar de digitar')
  await esperar(ESPERA)
  assert.deepEqual(t.pedidos(), [['/api/historico', { ...PADRAO, busca: 'alerta' }]])
  await t.digitar('[data-campo="busca"]', '', ESPERA)
  t.pedidos()
  const layout = () => t.um('[data-acao="layout"]').className.includes('bg-primary')
  assert.equal(layout(), false)
  await t.filtrar('Nome'); await t.filtrar('Local'); await t.filtrar('Ação'); await t.filtrar('Horário')
  assert.deepEqual(t.todos('[data-quadro="nome"] label').map(texto), ['Ana', 'Bruno', 'Sistema'])
  assert.deepEqual(t.todos('[data-quadro="local"] label').map(texto), ['Cadastros › Integrações › Alertas', 'Pedidos', '(em branco)'])
  await t.clicar(t.caixa('nome', 'Sistema'))
  await t.clicar(t.caixa('local', '(em branco)'))
  await t.clicar(t.caixa('acao', 'entrou'))
  await t.clicar(t.caixa('acao', 'alterou alerta'), ESPERA)
  assert.deepEqual(t.pedidos(), [['/api/historico', { ...PADRAO, sem_ator: 'sistema', sem_tela: 'em_branco', sem_acao: 'a2,a1' }]], 'uma leitura só, com os desmarcados')
  assert.equal(layout(), true, 'com filtro o botão fica cheio')
  for (const [c, r] of [['nome', 'Sistema'], ['local', '(em branco)'], ['acao', 'entrou'], ['acao', 'alterou alerta']]) await t.clicar(t.caixa(c, r))
  await esperar(ESPERA)
  assert.deepEqual(t.pedidos(), [['/api/historico', PADRAO]])
  assert.equal(layout(), false)

  // ─────────────── o Horário: uma escolha só; nenhuma = 366 dias
  const marcados = () => t.todos('[data-periodo]').filter((i) => i.checked).map((i) => i.dataset.periodo)
  assert.deepEqual(marcados(), ['7'])
  await t.clicar('[data-periodo="hoje"]', ESPERA)
  assert.deepEqual([marcados(), t.pedidos()], [['hoje'], [['/api/historico', { ...PADRAO, de: HOJE }]]])
  assert.equal(layout(), true)
  await t.clicar('[data-periodo="hoje"]', ESPERA)
  assert.deepEqual([marcados(), t.pedidos()], [[], [['/api/historico', { ...PADRAO, de: '2025-12-16' }]]])
  await t.clicar('[data-periodo="30"]', ESPERA); t.pedidos()
  await t.clicar('[data-periodo="entre"]', ESPERA)
  assert.deepEqual([marcados(), t.pedidos()], [['entre'], []], 'o De / Até começa no período que estava')
  assert.equal(t.um('[data-campo="periodo-de"]').value, '2026-11-17')
  await t.digitar('[data-campo="periodo-de"]', '2027-01-01', ESPERA)
  assert.equal(texto(t.um('[data-quadro="horario"] [data-aviso="periodo"]')), 'O Até vem antes do De.')
  assert.deepEqual(t.pedidos(), [], 'com o período errado nada é lido')
  await t.digitar('[data-campo="periodo-de"]', '2026-12-01', ESPERA)
  assert.deepEqual(t.pedidos(), [['/api/historico', { ...PADRAO, de: '2026-12-01' }]])

  // ─────────────── Excel: começa no período do Layout, com as colunas, o filtro e a busca
  const baixados = []
  URL.createObjectURL = () => 'blob:x'
  URL.revokeObjectURL = () => {}
  window.HTMLAnchorElement.prototype.click = function () { baixados.push(this.download) }
  await t.clicar(t.todos('[data-layout-item="local"] input')[0])
  await t.clicar(t.caixa('nome', 'Bruno'), ESPERA); t.pedidos()
  await t.clicar('[data-acao="excel"]')
  const janela = () => t.um('[data-janela="excel"]')
  assert.match(texto(janela()), /^Período do Excel Hoje Últimos 7 dias Últimos 30 dias De Até 16 dias · até 366 dias Sai com as colunas, o filtro e a busca da tela\. Cancelar Gerar$/)
  const atalhos = () => t.todos('[data-atalho]').filter((i) => i.checked).map((i) => i.dataset.atalho)
  assert.deepEqual([atalhos(), t.um('[data-campo="excel-de"]').value, t.um('[data-campo="excel-ate"]').value], [[], '2026-12-01', HOJE])
  await t.clicar('[data-atalho="7"]')
  assert.deepEqual([atalhos(), t.um('[data-campo="excel-de"]').value, texto(t.um('[data-conta-dias]'))], [['7'], '2026-12-10', '7 dias · até 366 dias'])
  await t.clicar('[data-atalho="7"]')
  assert.deepEqual(atalhos(), ['7'], 'clicar na marcada não desmarca')
  for (const [campo, valor, frase] of [['de', '', 'Escolha o De e o Até.'], ['de', '2027-01-01', 'O Até vem antes do De.'], ['de', '2025-01-01', 'No máximo 366 dias.']]) {
    await t.digitar(`[data-campo="excel-${campo}"]`, valor)
    assert.equal(texto(janela().querySelector('[data-aviso="periodo"]')), frase)
    assert.equal(t.um('[data-acao="gerar"]').disabled, true)
  }
  await t.clicar('[data-atalho="hoje"]')
  mundo.falha = Object.assign(new Error('400'), { data: new Blob([JSON.stringify({ detail: 'Período grande demais.' })]) })
  t.um('[data-janela="excel"] form').dispatchEvent(new window.Event('submit', { cancelable: true }))
  await esperar(20)
  assert.equal(texto(janela().querySelector('[data-aviso="periodo"]')), 'Período grande demais.', 'a recusa do servidor, na janela')
  mundo.falha = null; t.pedidos()
  t.um('[data-janela="excel"] form').dispatchEvent(new window.Event('submit', { cancelable: true }))
  await esperar(20)
  assert.deepEqual(t.pedidos(), [['/api/historico/excel', { de: HOJE, ate: HOJE, sem_ator: 'u-b', colunas: 'nome,acao,horario' }, 'blob']])
  assert.deepEqual([baixados, janela()], [[`historico_${HOJE}_a_${HOJE}.xlsx`], null])
  assert.equal(localStorage.getItem('cadastros.usuarios.historico.colunasOcultas'), 'local', 'a coluna escondida fica no navegador')
  await t.clicar('[data-acao="excel"]')
  document.defaultView.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' })); await esperar()
  assert.equal(janela(), null, 'Esc fecha')

  // ─────────────── a gaveta
  await t.clicar('[data-registro="11"]')
  const gaveta = texto(t.um('[data-gaveta="historico"]'))
  for (const p of ['alterou alerta', 'Campo Antes Depois Limite 5 9', 'O que a tela enviou', '(oculta)', 'Página: /alertas · endereço: PUT /api/alertas/1 · IP: 10.0.0.1', 'Ana · 16/12/2026 08:24:17 · Cadastros › Integrações › Alertas']) assert.ok(gaveta.includes(p), `${p} em ${gaveta}`)
  await t.clicar('[data-gaveta="historico"] [title="Fechar"]')
  assert.equal(t.um('[data-gaveta="historico"]'), null)

  // ─────────────── M-968: Quem pode ver (os administradores), só para quem gerencia
  t = await montar({ extra: { pode_gerenciar: true } })
  await t.clicar('[data-acao="quem-pode-ver"]')
  const quem = () => t.um('[data-janela="quem-pode-ver"]')
  assert.deepEqual(t.todos('[data-janela="quem-pode-ver"] li').map(texto), ['Helena você (quem libera)', 'Ana', 'Caio', 'Davi (desativado: desmarque para tirar)'])
  const acessos = () => t.todos('[data-janela="quem-pode-ver"] input').map((i) => [i.checked, i.disabled])
  assert.deepEqual(acessos(), [[true, true], [true, false], [false, false], [false, true]], 'quem gerencia não se tira; desativado não entra')
  await t.clicar('#acesso-u-c')
  assert.deepEqual(mundo.gravados.splice(0), [['PUT', '/api/historico/acesso/u-c', { liberado: true }]])
  mundo.falha = new Error('500')
  await t.clicar('#acesso-u-a')
  assert.equal(texto(quem().querySelector('[role="alert"]')), 'Não deu para tirar Ana.')
  assert.deepEqual(acessos()[1], [true, false], 'a caixa volta a mostrar o que vale')
  mundo.falha = null
  await t.clicar('[data-janela="quem-pode-ver"] [title="Fechar"]')
  assert.equal(quem(), null)

  // ─────────────── a coluna guardada, as páginas e quem só tem o Histórico
  t = await montar({ user: VENDAS, extra: { total: 250 } })
  assert.deepEqual(t.colunas(), ['Nome', 'Ação', 'Horário'])
  assert.deepEqual(t.todos('[data-cadastros-topo] nav[aria-label="Seções dentro desta aba"] a').map(texto), ['Histórico'], 'só a subaba dela, mesmo sendo uma só')
  assert.equal(texto(t.um('[data-contador]')), '1–100 de 250')
  assert.match(texto(t.um('[data-paginas]')), /^« ‹ página 1 de 3 › »$/)
  t.pedidos()
  await t.clicar('[aria-label="Última página"]')
  assert.deepEqual(t.pedidos(), [['/api/historico', { ...PADRAO, offset: 200 }]])
  assert.equal(texto(t.um('[data-contador]')), '201–250 de 250')
  await t.digitar('[data-campo="busca"]', 'x', ESPERA)
  assert.deepEqual(t.pedidos(), [['/api/historico', { ...PADRAO, busca: 'x' }]], 'filtrar volta à 1ª página')
  for (const c of ['nome', 'acao', 'horario']) await t.clicar(t.um(`[data-layout-item="${c}"] input`))
  assert.equal(texto(t.um('[data-vazio]')), 'Nenhuma coluna marcada no Layout.')
  assert.equal(t.um('[data-acao="excel"]').disabled, true)
  localStorage.clear()

  // ─────────────── vazio e erro
  t = await montar({ extra: { items: [], total: 0 } })
  assert.deepEqual([texto(t.um('[data-vazio]')), texto(t.um('[data-contador]'))], ['Nada registrado neste período.', '0–0 de 0'])
  await t.digitar('[data-campo="busca"]', 'zzz', ESPERA)
  assert.equal(texto(t.um('[data-vazio]')), 'Nada com esses filtros.')
  t = await montar({ falha: new Error('rede') })
  assert.equal(texto(t.um('[data-aviso="erro"]')), 'Não deu para carregar o Histórico. Tente atualizar.')
  desmontar()

  // ─────────────── o Layout das outras telas não muda: sem o slot, tudo como antes
  assert.match(ler('components/LayoutColunasMenu.vue'), /ligadas\?: Record<string, boolean>/)
  console.log('historico-usuarios-m967: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
