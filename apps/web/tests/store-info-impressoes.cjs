// Contas › Impressão com mais de um tipo (migration 0544, 02/12/2026). Página de verdade, sem rede.
// A célula mostra o tipo principal e, embaixo, os adicionais ("+ flex"); o popover troca o principal
// (sem oferecer o Flex) e marca os adicionais mandando a lista inteira. Quem não é admin só vê.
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
const compiled = compileScript(descriptor, { id: 'store-impressoes' })
const template = compileTemplate({ source: descriptor.template.content, filename, id: 'store-impressoes', compilerOptions: { bindingMetadata: compiled.bindings } })
assert.deepEqual(template.errors, [])
const transpile = (value) => ts.transpileModule(value, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const IMPRESSOES = [{ id: 'ag', tipo: 'agencia' }, { id: 'co', tipo: 'correios' }, { id: 'pr', tipo: 'proprio' }, { id: 'fx', tipo: 'flex' }]
const store = {
  id: 'store1', platform: 'ml', account_name: 'atlas', user_id: 'owner1', departments: ['celular'], has_password: false,
  has_pricing: true, has_integration: true, integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null,
  nf_faturador_produto_id: null, nf_etiqueta_id: null, nf_impressao_id: 'ag', nf_impressao_extra_ids: ['fx', 'co'],
  etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null, uf_restrictions: [], excecoes: [], commercial_team: 1,
}
async function mount(admin) {
  const calls = []
  let gravado = structuredClone(store) // o que a API "tem" desta conta
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', permissions: { lojas_info: { view: true, edit: true, delete: true } } } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: () => {}, onBeforeUnmount: () => {}, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth,
    useCan: () => Vue.computed(() => true),
    useApi: () => ({ api: async (url, options = {}) => {
      calls.push({ url, options })
      if (!options.method && url.startsWith('/api/pricing/store-info')) return [structuredClone(store)]
      if (url === '/api/integrations') return []
      if (url.endsWith('/impressoes')) return structuredClone(IMPRESSOES)
      if (url.includes('/nf-cadastro')) return []
      // a API devolve os adicionais sem o principal
      gravado = { ...gravado, ...(options.body || {}) }
      gravado.nf_impressao_extra_ids = (gravado.nf_impressao_extra_ids || []).filter((i) => i !== gravado.nf_impressao_id)
      return structuredClone(gravado)
    } }),
    confirm: () => true, navigator: { clipboard: { writeText: async () => {} } },
    document: { addEventListener: () => {}, removeEventListener: () => {}, getElementById: () => null },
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
  return { state, calls, render }
}
const patches = (calls) => calls.filter((c) => c.options.method === 'PATCH').map((c) => c.options.body)
const tick = () => new Promise((resolve) => setImmediate(resolve))
async function run() {
  const adm = await mount(true)
  const s = adm.state, row = s.items[0]
  // os adicionais pelo nome, na ordem do cadastro (correios antes de flex), sem o principal
  assert.deepEqual(s.impExtrasLabels(row), ['correios', 'flex'])
  assert.deepEqual(s.impExtrasLabels({ nf_impressao_id: 'co', nf_impressao_extra_ids: ['co', 'fx'] }), ['flex'])
  assert.deepEqual(s.impExtrasLabels({ nf_impressao_id: 'ag' }), [], 'conta antiga, sem a lista, não quebra')
  // o Flex não é oferecido como principal; o principal não aparece entre os adicionais
  assert.deepEqual(s.impPrincipais(row).map((o) => o.label), ['agencia', 'correios', 'proprio'])
  assert.deepEqual(s.impPrincipais({ nf_impressao_id: 'fx' }).map((o) => o.label), ['agencia', 'correios', 'proprio', 'flex'])
  assert.deepEqual(s.impAdicionais(row).map((o) => o.label), ['correios', 'proprio', 'flex'])

  let html = await adm.render()
  assert.match(html, /\+ correios/)
  assert.match(html, /\+ flex/)
  assert.doesNotMatch(html, /data-imp-popover/, 'o popover só abre no clique')
  s.openImpPopover(row.id)
  html = await adm.render()
  assert.match(html, /data-imp-popover/)
  assert.match(html, /Principal/)
  assert.match(html, /Também envia por/)
  assert.equal((html.match(/data-imp-extra="/g) || []).length, 3)
  assert.match(html, /data-imp-extra="flex" checked/)
  assert.doesNotMatch(html, /data-imp-extra="proprio" checked/)

  // marcar e desmarcar manda a lista inteira dos adicionais; o principal não vai junto
  s.toggleImpExtra(row, 'pr', true)
  await tick()
  assert.deepEqual(patches(adm.calls).at(-1), { nf_impressao_extra_ids: ['fx', 'co', 'pr'] })
  assert.deepEqual(s.impExtrasLabels(row), ['correios', 'proprio', 'flex'])
  s.toggleImpExtra(row, 'fx', false)
  await tick()
  assert.deepEqual(patches(adm.calls).at(-1), { nf_impressao_extra_ids: ['co', 'pr'] })
  // trocar o principal manda só o principal; escolher o mesmo não manda nada
  const antes = patches(adm.calls).length
  s.setImpPrincipal(row, 'ag')
  await tick()
  assert.equal(patches(adm.calls).length, antes)
  s.setImpPrincipal(row, 'co')
  await tick()
  assert.deepEqual(patches(adm.calls).at(-1), { nf_impressao_id: 'co' })
  assert.equal(row.nf_impressao_id, 'co')
  assert.deepEqual(s.impExtrasLabels(row), ['proprio'], 'o que virou principal saiu dos adicionais')

  // quem não é admin vê os tipos e não abre o popover nem grava
  const user = await mount(false)
  const u = user.state, urow = u.items[0]
  u.openImpPopover(urow.id)
  u.toggleImpExtra(urow, 'pr', true)
  u.setImpPrincipal(urow, 'co')
  await tick()
  assert.equal(u.impPopoverFor, null)
  assert.deepEqual(patches(user.calls), [])
  html = await user.render()
  assert.doesNotMatch(html, /data-imp-popover/)

  console.log('store-info impressões: principal + adicionais na célula; popover sem Flex no principal; lista inteira no PATCH; só admin grava.')
}
run().catch((error) => { console.error(error); process.exit(1) })
