// Contas › Flex (M-357, 03/12/2026, migration 0557). Página de verdade, sem rede.
// A célula mostra a tag de envio da conta (".sp" ou "—"); o menu, com as tags do cadastro, abre só
// em Mercado Livre e Shopee e só para o administrador, e grava só flex_tag.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, pecaDaOrdem, plataformasDeVerdade } = require('./topo-cadastros.cjs')
const filename = path.resolve(__dirname, '../pages/store-info.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'store-flex' })
const template = compileTemplate({ source: descriptor.template.content, filename, id: 'store-flex', compilerOptions: { bindingMetadata: compiled.bindings } })
assert.deepEqual(template.errors, [])
const transpile = (value) => ts.transpileModule(value, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const conta = (id, platform, extra = {}) => ({
  id, platform, account_name: id, user_id: null, departments: ['celular'], has_password: false, has_pricing: true, has_integration: true,
  integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id: null,
  nf_impressao_id: null, nf_impressao_extra_ids: [], etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null,
  uf_restrictions: [], excecoes: [], commercial_team: 1, return_address: 'Rua A, 1', flex_tag: null, ...extra,
})
const CONTAS = [
  conta('atlas', 'ml', { flex_tag: '.sp' }), conta('poofybp', 'mercadolivre'), conta('vita', 'shopee', { flex_tag: '.sp' }),
  conta('nexus', 'amazon', { flex_tag: null }), conta('velha', 'shopee', { archived_at: '2026-11-01T00:00:00Z' }),
]
const JANELA = { innerWidth: 1280, innerHeight: 800 }
// `tags`: a lista de /listas (null = a rota falhou); `contas`: o que a API tem; `erro`: o PATCH recusa.
async function mount({ admin = true, tags = ['.cd', '.sp'], contas = CONTAS, erro = null } = {}) {
  const calls = []
  const banco = structuredClone(contas)
  const ouvintes = {} // tipo -> função (document e window juntos: os tipos não se repetem)
  const ouvir = {
    addEventListener: (tipo, fn) => { ouvintes[tipo] = fn },
    removeEventListener: (tipo, fn) => { if (ouvintes[tipo] === fn) delete ouvintes[tipo] },
  }
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', permissions: { lojas_info: { view: true, edit: true, delete: true } } } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: () => {}, onBeforeUnmount: () => {}, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth,
    useCan: () => Vue.computed(() => true),
    useApi: () => ({ api: async (url, options = {}) => {
      calls.push({ url, options })
      if (options.method === 'PATCH') {
        if (erro) throw { data: { detail: { code: erro } }, message: '422' }
        const c = banco.find((x) => url.endsWith(`/${x.id}`))
        return structuredClone(Object.assign(c, options.body))
      }
      if (url.startsWith('/api/pricing/store-info')) return structuredClone(banco)
      if (url === '/api/produto-cadastros/listas') {
        if (!tags) throw new Error('fora')
        return { categorias: [], tags_envio: [...tags] }
      }
      return []
    } }),
    confirm: () => true, navigator: { clipboard: { writeText: async () => {} } },
    document: { ...ouvir, getElementById: () => null }, window: { ...JANELA, ...ouvir },
    setTimeout: () => 1,
  }
  const libCategorias = {}
  new Function('exports', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/categorias.ts'), 'utf8')))(libCategorias)
  // M-444: os filtros do Layout ▾ (a lib de verdade) e o menu dele fechado (PopoverPortal não desenha).
  const libFiltros = {}
  new Function('exports', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/importacaoFiltros.ts'), 'utf8')))(libFiltros)
  // M-446: a mensagem da recusa (a lib de verdade).
  const libErros = {}
  new Function('exports', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/apiError.ts'), 'utf8')))(libErros)
  const pecaDaSelecao = {}
  new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../composables/useSelecaoLote.ts'), 'utf8')))(pecaDaSelecao, require)
  // M-772: o cadastro de Plataformas (composables/usePlataformas.ts, o de verdade; sem servidor, a reserva).
  const pecaDasPlataformas = {}
  new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../composables/usePlataformas.ts'), 'utf8')))(pecaDasPlataformas, require)
  const requireMock = (name) => {
    if (name === 'vue') return { ...Vue, withAsyncContext: (fn) => [fn(), () => {}] }
    if (name === '~/lib/categorias') return libCategorias
    if (name === '~/lib/importacaoFiltros') return libFiltros
    if (name === '~/lib/apiError') return libErros
    if (name === 'reka-ui') return new Proxy({}, { get: (_, nome) => (nome === 'PopoverPortal' ? { render: () => null } : { setup: (_p, { slots }) => () => slots.default?.() }) })
    if (name === '~/lib/menuCelula') return { vMenuCelula: {} }
    if (name === '~/composables/useOrdemColunas') return pecaDaOrdem()
    // M-568: a peça de seleção da M-550 (composables/useSelecaoLote.ts), a de verdade.
    if (name === '~/composables/useSelecaoLote') return pecaDaSelecao
    if (name === '~/composables/usePlataformas') return pecaDasPlataformas
    if (name === 'lucide-vue-next') return new Proxy({}, { get: () => ({ render: () => Vue.h('i') }) })
    // M-757: o campo Plataforma lê o cadastro (composables/usePlataformas.ts, de verdade; sem navegador, as 11).
    if (name === '~/composables/usePlataformas') return plataformasDeVerdade()
    return require(name)
  }
  const module = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, module, module.exports, ...Object.values(globals))
  const raw = await module.exports.default.setup({}, { expose: () => {} })
  const state = Vue.proxyRefs(raw)
  async function render() {
    const tmod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(template.code))(requireMock, tmod, tmod.exports)
    const app = Vue.createSSRApp({ ...module.exports.default, setup: () => raw, render: tmod.exports.render })
    // M-415: o topo de Cadastros de verdade (o título, as abas e a barra).
    registrarTopo(app, { user: auth.user, rota: '/store-info' })
    app.component('Button', { props: ['disabled', 'size', 'variant'], setup: (props, { slots }) => () => Vue.h('button', { disabled: props.disabled }, slots.default?.()) })
    return renderToString(app)
  }
  const linha = (id) => state.items.find((r) => r.id === id)
  // clique na célula da conta (sempre a mesma por conta), que ocupa `rect` na janela
  const tds = {}
  function clicar(id, rect = {}) {
    const celula = (tds[id] ||= { contains: (n) => n === celula })
    celula.getBoundingClientRect = () => ({ top: 100, bottom: 130, left: 600, ...rect })
    ouvintes.pointerdown?.({ type: 'pointerdown', target: celula })
    state.abrirFlex(linha(id), { currentTarget: celula })
  }
  return { state, calls, render, linha, clicar, ouvintes }
}
const patches = (calls) => calls.filter((c) => c.options.method === 'PATCH').map((c) => [c.url, c.options.body])
const tick = () => new Promise((resolve) => setImmediate(resolve))
// o texto das células do Flex, na ordem da tela, e as opções do menu
const celulas = (html) => [...html.matchAll(/<td[^>]*data-flex-celula[^>]*>([\s\S]*?)<\/td>/g)].map((m) => m[1].replace(/<[^>]+>/g, '').trim())
const opcoes = (html) => [...html.matchAll(/data-flex-tag="([^"]+)"( checked)?/g)].map((m) => m[1] + (m[2] ? '*' : ''))

async function run() {
  const adm = await mount()
  const { state: s, linha, clicar, ouvintes } = adm
  let html = await adm.render()
  // coluna e as 26 colunas (M-446: com o Banco; M-676: sem a Exceções) em todas as linhas inteiras
  assert.match(html, /End\. Devolução<\/th><th class="px-2 py-2 min-w-\[70px\] text-center"[^>]*>Flex<\/th><th[^>]*>Obs<\/th>/)
  assert.doesNotMatch(html, /End\. Dev\./)
  const colunas = html.match(/<thead[\s\S]*?<\/thead>/)[0].match(/<th /g).length
  assert.equal(colunas, 26)
  // M-444: grupo, carregando… e nenhuma conta ocupam as colunas à vista (26 com todas, M-676).
  const inteiras = [...descriptor.template.content.matchAll(/:colspan="(\w+)"/g)].map((m) => m[1])
  assert.deepEqual(inteiras, ['totalColunas', 'totalColunas', 'larguraNovaConta', 'totalColunas'], 'carregando…, nenhuma conta, conta nova e grupo')
  assert.doesNotMatch(descriptor.template.content, /colSpan="\d+"/, 'nenhum colSpan fixo')
  assert.equal(s.totalColunas, 26)
  s.showAdd = true
  const nova = (await adm.render()).match(/<tr class="bg-blue-50\/40[\s\S]*?<\/tr>/)[0]
  const largura = [...nova.matchAll(/<td(?: colspan="(\d+)")?/g)].reduce((t, m) => t + Number(m[1] || 1), 0)
  assert.equal(largura, colunas, 'a linha de conta nova')
  s.showAdd = false
  // o valor na célula e no cartão do celular (depois do endereço de devolução, só leitura)
  assert.deepEqual(celulas(html).sort(), ['.sp', '.sp', '—', '—', '—'])
  assert.deepEqual(s.items.map((r) => `${r.id} ${s.flexLabel(r)}`).sort(), ['atlas .sp', 'nexus —', 'poofybp —', 'velha —', 'vita .sp'])
  assert.equal((html.match(/<dt>Flex<\/dt><dd>(\.sp|—)<\/dd>/g) || []).length, 5)
  const cartao = html.slice(html.indexOf('Endereço de devolução'))
  assert.ok(cartao.indexOf('<dt>Flex</dt>') > 0 && cartao.indexOf('<dt>Flex</dt>') < cartao.indexOf('Endereço de envio'))
  assert.deepEqual(opcoes(html), [], 'o menu só abre no clique')

  // Mercado Livre: abre embaixo da célula, com o contorno na cor do tema e as tags do cadastro
  clicar('atlas')
  assert.deepEqual({ ...s.flexMenu }, { id: 'atlas', top: 130, left: 600 })
  html = await adm.render()
  assert.deepEqual(opcoes(html), ['.cd', '.sp*'])
  assert.equal((html.match(/<td class="[^"]*ring-2 ring-primary ring-inset[^"]*"[^>]*data-flex-celula/g) || []).length, 1)
  // !m-0: o space-y-4 da página empurraria o menu 16px para baixo da célula
  assert.match(html, /class="fixed z-50 !m-0 [^"]*w-64 [^"]*rounded-\[8px\][^"]*p-2 shadow-lg"/)
  // marcar outra troca a escolha, grava só flex_tag e fecha
  await s.escolherFlex(linha('atlas'), '.cd')
  assert.deepEqual(patches(adm.calls), [['/api/pricing/store-info/atlas', { flex_tag: '.cd' }]])
  assert.equal(linha('atlas').flex_tag, '.cd')
  assert.equal(s.flexMenu, null)
  assert.deepEqual(Object.keys(ouvintes), [], 'fechou, não sobra ouvinte')
  // desmarcar deixa "—"
  clicar('atlas')
  await s.escolherFlex(linha('atlas'), '.cd')
  assert.deepEqual(patches(adm.calls).at(-1), ['/api/pricing/store-info/atlas', { flex_tag: null }])
  assert.equal(s.flexLabel(linha('atlas')), '—')

  // Shopee e conta arquivada: iguais
  clicar('vita')
  assert.equal(s.flexMenu.id, 'vita')
  clicar('velha')
  assert.equal(s.flexMenu.id, 'velha', 'clicar em outra conta troca o menu')
  // Amazon: "—" fixo, sem clique, mesmo que a API mande uma tag
  const gravados = patches(adm.calls).length
  clicar('nexus')
  assert.equal(s.flexMenu, null)
  assert.equal(s.flexLabel({ platform: 'amazon', flex_tag: '.sp' }), '—')

  // fechar sem mudar: a mesma célula, fora, rolar, Esc e mudar o tamanho da janela
  clicar('vita')
  clicar('vita')
  assert.equal(s.flexMenu, null, 'o segundo clique na célula fecha')
  for (const [tipo, ev] of [['pointerdown', {}], ['scroll', {}], ['keydown', { key: 'Escape' }], ['resize', {}]]) {
    clicar('vita')
    ouvintes[tipo]({ type: tipo, target: { contains: () => true }, ...ev })
    assert.equal(s.flexMenu, null, tipo)
  }
  clicar('vita')
  ouvintes.keydown({ type: 'keydown', key: 'a', target: {} })
  assert.equal(s.flexMenu.id, 'vita', 'outra tecla não fecha')
  // o campo de texto que perde o foco rola de volta ao começo: não é a tela que rolou
  ouvintes.scroll({ type: 'scroll', target: { contains: () => false } })
  assert.equal(s.flexMenu?.id, 'vita', 'rolar o que não tem a célula não fecha')
  // clique e rolagem dentro do menu não fecham
  const dentro = {}
  s.flexPainel = { contains: (n) => n === dentro }
  ouvintes.pointerdown({ type: 'pointerdown', target: dentro })
  ouvintes.scroll({ type: 'scroll', target: dentro })
  assert.equal(s.flexMenu.id, 'vita')
  s.flexPainel = null
  s.fecharFlex()
  assert.equal(patches(adm.calls).length, gravados, 'fechar não grava')

  // perto da borda: em cima da célula e sem sair da tela (2 tags = 66px de altura)
  clicar('vita', { top: 750, bottom: 780, left: 1200 })
  assert.deepEqual({ ...s.flexMenu }, { id: 'vita', top: 684, left: 1016 })
  clicar('atlas', { top: 10, bottom: 795, left: -40 })
  assert.deepEqual({ ...s.flexMenu }, { id: 'atlas', top: 8, left: 8 })
  s.fecharFlex()

  // tag nova no cadastro aparece sozinha, na ordem da API
  const comNova = await mount({ tags: ['.cd', '.rj', '.sp'] })
  comNova.clicar('poofybp')
  assert.deepEqual(opcoes(await comNova.render()), ['.cd', '.rj', '.sp'])

  // lista não lida (ou vazia) e código no ar sem a tabela (sem flex_tag): valor à vista, sem menu
  const semTabela = CONTAS.map(({ flex_tag, ...c }) => c)
  for (const [caso, opts, texto] of [
    ['lista não lida', { tags: null }, '.sp'], ['lista vazia', { tags: [] }, '.sp'],
    ['sem a tabela', { contas: semTabela }, '—'], ['não administrador', { admin: false }, '.sp'],
  ]) {
    const m = await mount(opts)
    m.clicar('atlas')
    assert.equal(m.state.flexMenu, null, caso)
    assert.equal(m.state.flexLabel(m.linha('atlas')), texto, caso)
    html = await m.render()
    assert.deepEqual(opcoes(html), [], caso)
    assert.equal(celulas(html).length, 5, caso)
    assert.doesNotMatch(html, /<td class="[^"]*cursor-pointer[^"]*"[^>]*data-flex-celula/, caso)
    assert.equal(m.state.error, null, caso)
  }
  const user = await mount({ admin: false })
  await user.state.escolherFlex(user.linha('atlas'), '.cd')
  assert.deepEqual(patches(user.calls), [], 'quem não é administrador não grava')

  // a API recusa: a célula volta ao que era, com o erro na tela
  const ruim = await mount({ erro: 'tag_fora_do_cadastro' })
  ruim.clicar('atlas')
  await ruim.state.escolherFlex(ruim.linha('atlas'), '.cd')
  await tick()
  assert.equal(ruim.linha('atlas').flex_tag, '.sp')
  assert.equal(ruim.state.error, 'tag_fora_do_cadastro')
  assert.match(await ruim.render(), /tag_fora_do_cadastro/)
  ruim.clicar('atlas')
  assert.equal(ruim.state.flexMenu.id, 'atlas', 'dá para tentar de novo')

  console.log('store-info flex: tag na célula e no cartão; menu só em ML e Shopee e só do admin; escolha única no PATCH; fecha sem mudar; 26 colunas.')
}
run().catch((error) => { console.error(error); process.exit(1) })
