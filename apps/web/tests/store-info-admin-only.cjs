// Offline regression: actual Vue page and handlers, no real accounts or mutations.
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
const compiled = compileScript(descriptor, { id: 'store-admin-only' })
const template = compileTemplate({ source: descriptor.template.content, filename, id: 'store-admin-only', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const transpile = (value) => ts.transpileModule(value, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const store = {
  id: 'store1', platform: 'mercadolivre', account_name: 'Loja Exemplo', user_id: 'owner1', departments: ['celular', 'eletro'], has_password: true,
  email: 'loja@example.com', phone: '11999999999', cpf_name: 'Responsável', cnpj: '11222333000100', server: 'Servidor',
  has_pricing: true, has_integration: true, integration_id: 'integration1', nf_faturador_id: 'nf1', nf_faturador_por_tipo: { celular: 'nf1', eletro: 'nf2' },
  nf_faturador_produto_id: null, nf_etiqueta_id: null, nf_impressao_id: null, etiqueta_horarios: '10:00, 15:00', etiqueta_sabado_horario: '11:00', etiqueta_sabado_tags: 'ci',
  shipping_address: 'Rua dos Ipês, 123 — bloco A, apartamento 456\nBairro Jardim das Flores, São Paulo/SP\nCEP 01234-567\nReferência: portaria lateral, entregar ao responsável pelo recebimento',
  return_address: 'Avenida da Devolução, 9876\r\nGalpão 12, entrada B — setor de conferência\r\nBairro Industrial, Campinas/SP — CEP 13000-000', observation: 'Observação', bling_store_id: 'bling1',
  upseseller: true, duoker: false, uf_restrictions: ['AC', 'AM'], excecoes: [{ tipo: 'sku', termos: ['modelo-original'] }], commercial_team: 1,
}
async function mount(admin = false, { clipboardError = null } = {}) {
  const calls = [], confirmations = [], copied = []
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', permissions: { lojas_info: { view: true, edit: true, delete: true } } } })
  let state, vnodeTree
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: () => {}, onBeforeUnmount: () => {}, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth,
    // Legacy explicit permissions must never override the admin-only rule.
    useCan: () => Vue.computed(() => true),
    useApi: () => ({ api: async (url, options = {}) => {
      calls.push({ url, options })
      if (url.endsWith('/password')) return { password: 'local-test-password' }
      if (!options.method && url.startsWith('/api/pricing/store-info')) return [structuredClone(store)]
      if (url === '/api/integrations') return [{ id: 'integration1', name: 'Integração Exemplo', platform: 'ml' }]
      if (url.includes('/nf-cadastro')) return [{ id: 'nf1', nome: 'Faturador 1', plataforma: 'ML', tipo: 'Padrão' }, { id: 'nf2', nome: 'Faturador 2' }]
      return { ...structuredClone(store), ...(options.body || {}) }
    } }),
    confirm: (message) => { confirmations.push(message); return true },
    navigator: { clipboard: { writeText: async (value) => {
      if (clipboardError) throw clipboardError
      copied.push(value)
    } } },
    document: { addEventListener: () => {}, removeEventListener: () => {}, getElementById: () => null },
    setTimeout: () => 1,
  }
  // M-23 (23/11/2026): a ordem das categorias (Celular, Eletro, Mala), a lib de verdade.
  const libCategorias = {}
  new Function('exports', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/categorias.ts'), 'utf8')))(libCategorias)
  // M-444: os filtros do Layout ▾ (a lib de verdade) e o menu dele fechado (PopoverPortal não desenha).
  const libFiltros = {}
  new Function('exports', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/importacaoFiltros.ts'), 'utf8')))(libFiltros)
  // M-446: a mensagem da recusa (a lib de verdade).
  const libErros = {}
  new Function('exports', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/apiError.ts'), 'utf8')))(libErros)
  // M-922: as equipes do cadastro (a lib de verdade; o dublê não responde /api/equipes com a lista: vale a reserva).
  const libEquipes = {}
  new Function('exports', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/equipes.ts'), 'utf8')))(libEquipes)
  const pecaDaSelecao = {}
  new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../composables/useSelecaoLote.ts'), 'utf8')))(pecaDaSelecao, require)
  const requireMock = (name) => {
    if (name === 'vue') return { ...Vue, withAsyncContext: (fn) => [fn(), () => {}] }
    if (name === '~/lib/categorias') return libCategorias
    if (name === '~/lib/importacaoFiltros') return libFiltros
    if (name === '~/lib/apiError') return libErros
    if (name === '~/lib/equipes') return libEquipes
    if (name === 'reka-ui') return new Proxy({}, { get: (_, nome) => (nome === 'PopoverPortal' ? { render: () => null } : { setup: (_p, { slots }) => () => slots.default?.() }) })
    if (name === '~/lib/menuCelula') return { vMenuCelula: {} }
    if (name === '~/composables/useOrdemColunas') return pecaDaOrdem()
    // M-568: a peça de seleção da M-550 (composables/useSelecaoLote.ts), a de verdade.
    if (name === '~/composables/useSelecaoLote') return pecaDaSelecao
    if (name === 'lucide-vue-next') return new Proxy({}, { get: () => ({ render: () => Vue.h('i') }) })
    // M-757: o campo Plataforma lê o cadastro (composables/usePlataformas.ts, de verdade; sem navegador, as 11).
    if (name === '~/composables/usePlataformas') return plataformasDeVerdade()
    return require(name)
  }
  const module = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, module, module.exports, ...Object.values(globals))
  const raw = await module.exports.default.setup({}, { expose: () => {} })
  state = Vue.proxyRefs(raw)
  async function render() {
    const tmod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(template.code))(requireMock, tmod, tmod.exports)
    const component = { ...module.exports.default, setup: () => raw, render(...args) {
      vnodeTree = tmod.exports.render.apply(this, args)
      return vnodeTree
    } }
    const app = Vue.createSSRApp(component)
    // M-415: o topo de Cadastros de verdade (o título, as abas e a barra).
    registrarTopo(app, { user: auth.user, rota: '/store-info' })
    app.component('Button', { props: ['disabled', 'size', 'variant'], setup: (props, { slots }) => () => Vue.h('button', { disabled: props.disabled }, slots.default?.()) })
    return renderToString(app)
  }
  function addressButtons() {
    const found = []
    function visit(node) {
      if (!node || typeof node !== 'object') return
      if (/^Copiar endereço de (envio|devolução)$/.test(node.props?.['aria-label'] || '')) found.push(node)
      if (Array.isArray(node.children)) node.children.forEach(visit)
    }
    visit(vnodeTree)
    return found
  }
  return { state, auth, calls, confirmations, copied, render, addressButtons }
}
async function run() {
  const user = await mount(false)
  const s = user.state, row = s.items[0]
  // M-23 (23/11/2026): os tipos da loja e as caixinhas do Tipo em ordem
  // alfabética (Celular, Eletro, Mala); Catálogo/Shein, que não são categoria, depois.
  // M-980 (16/12/2026): a coluna é "Centro de custo", com os nomes do cadastro (aqui a
  // reserva de lib/categorias: a API falsa não manda a lista).
  assert.deepEqual(s.centrosDaConta({ departments: ['catalogo', 'mala', 'celular', 'eletro', 'shein'] }).map((c) => c.slug),
    ['celular', 'eletro', 'mala', 'catalogo', 'shein'])
  assert.equal(s.textoCentros({ departments: ['catalogo', 'mala', 'celular', 'eletro', 'shein'] }), 'Celular, Eletro, Mala, Catálogo, Shein')
  assert.deepEqual(s.tipoOpcoes({ departments: [] }).map((o) => o.label), ['Celular', 'Eletro', 'Mala'])
  assert.deepEqual(s.fatTipos({ departments: ['mala', 'eletro', 'celular'] }), ['celular', 'eletro', 'mala'])
  assert.equal(s.canEdit, false)
  assert.equal(s.canDelete, false)
  await s.startEdit(row, 'password')
  assert.equal(s.editing, null)
  s.editing = { id: row.id, field: 'password' }; s.editValue = 'forbidden'; s.editOriginal = 'before'
  await s.commitEdit()
  assert.equal(s.editing, null)
  const input = { checked: false }
  const operations = [
    () => s.openStoreTable(row), () => s.openAdd(), () => s.submitNew(),
    // M-568: Arquivar, Desarquivar e Excluir agora são das contas marcadas (a peça da M-550): quem não é
    // administrador não marca, não abre a janela e não confirma.
    () => s.selecao.alternar(row), () => s.selecao.alternarTodos(), () => s.selecao.abrir(s.selecao.excluir),
    () => s.selecao.abrir(s.selecao.extras[0]), () => s.selecao.confirmar(),
    () => s.attachIntegration(row, 'other'), () => s.unlinkIntegration(row), () => s.updateField(row, 'email', 'changed@example.com'),
    // M-676: uma janela só para a Restrição (centros de custo, estados e exceções).
    () => s.toggleRestPopover(row.id), () => s.toggleUf(row, 'SP', true), () => s.marcarUfs(row, true), () => s.marcarUfs(row, false),
    () => s.toggleCentro(row, 'mala', true), () => s.cycleTriBool(row, 'upseseller'),
    () => s.toggleHorPopover(row.id), () => s.setHorarios(row, ['13:00']), () => s.addHorario(row), () => s.removeHorario(row, '10:00'),
    () => s.toggleTagSabado(row, 'sp'), () => s.setHoraSabado(row, '14:00'),
    () => s.addExcecao(row), () => s.removeExcecao(row, 0), () => s.openTipoPopover(row.id), () => s.openFatPopover(row.id),
    () => s.patchFaturador(row, 'key', { nf_faturador_id: 'nf2' }), () => s.setFatPorTipo(row, 'celular', 'nf2'), () => s.setFatPadrao(row, 'nf2'),
    () => s.toggleDepartment(row, 'celular', input),
  ]
  s.novoHorario = '12:00'; s.excDraft.tipo = 'sku'; s.excDraft.termos = 'alteração'; s.newRow.account_name = 'Proibida'
  for (const operation of operations) await operation()
  assert.equal(user.calls.filter((call) => call.options.method).length, 0, 'every mutation entry point blocks a non-admin with legacy edit/delete permissions')
  assert.equal(user.confirmations.length, 0)
  assert.equal(s.showAdd, false)
  assert.equal(s.selecao.selecionados.length, 0, 'não marca')
  assert.equal(s.selecao.janelaAcao, null, 'não abre a janela')
  assert.equal(s.selecao.podeMarcar, false)
  assert.equal(s.selecao.podeUsar(s.selecao.excluir), false)
  assert.equal(s.selecao.podeUsar(s.selecao.extras[0]), false)
  assert.equal(s.selecao.dicaMarcar, 'Só administrador')
  assert.equal(input.checked, true, 'department control restores its displayed value')
  assert.equal(s.openRestRowId, null); assert.equal(s.openHorRowId, null)
  assert.equal(s.tipoPopoverFor, null); assert.equal(s.fatPopoverFor, null)

  await s.toggleReveal(row.id)
  assert.equal(s.revealedPasswords.get(row.id), 'local-test-password')
  await s.copyPassword(row.id); await s.copyText(row.email)
  assert.deepEqual(user.copied, ['local-test-password', 'loja@example.com'])
  assert.equal(user.calls.filter((call) => call.options.method).length, 0, 'reading and clipboard access remain read-only')

  // Copy the stored address, not the clipped cell or a normalized one-line value.
  await s.copyAddress(row, 'shipping_address')
  assert.equal(user.copied.at(-1), store.shipping_address, 'shipping copy preserves every character and LF')
  assert.equal(s.copiedAddress, 'store1:shipping_address')
  await s.copyAddress(row, 'return_address')
  assert.equal(user.copied.at(-1), store.return_address, 'return copy preserves every character and CRLF')
  assert.equal(s.copiedAddress, 'store1:return_address')
  assert.equal(s.editing, null, 'read-only users do not enter the editor when copying')
  assert.equal(user.calls.filter((call) => call.options.method).length, 0)
  await s.startEdit(row, 'shipping_address'); await s.startEdit(row, 'return_address')
  assert.equal(s.editing, null, 'copying does not grant address editing')

  // Stale editor/popover state must never resurrect writable controls.
  s.editing = { id: row.id, field: 'password' }; s.showAdd = true
  s.openRestRowId = row.id; s.openHorRowId = row.id
  s.tipoPopoverFor = row.id; s.fatPopoverFor = row.id
  let html = await user.render()
  assert.doesNotMatch(html, /Nova conta|Incluir|Editar na tabela|Arquivar|Ativar conta|Excluir|Desvincular|Vincular departamentos|Escolher o centro de custo|adicionar regra|clique em qualquer célula para editar/)
  assert.doesNotMatch(html, /type="checkbox"|type="time"|id="new-store-account"|ring-2 ring-(?:blue-500|primary) ring-inset bg-background/)
  assert.match(html, /Mostrar senha|Ocultar senha/)
  assert.match(html, /Copiar senha|Copiada/)
  assert.match(html, /local-test-password/)
  assert.match(html, /AC, AM/)
  assert.match(html, /SKU modelo-original/)
  assert.match(html, /loja@example.com/)
  // 13/11/2026: a coluna Duoke saiu da tabela e do cartão do celular (o dado
  // continua no banco). Upseller fica, e a ordem é Upseller · Restrição.
  assert.doesNotMatch(html, /Duoke/, 'Duoke column and mobile detail are gone')
  assert.match(html, />Upseller<\/th>\s*<th[^>]*>Restrição<\/th>/, 'Restrição follows Upseller directly')
  const headCells = (html.match(/<thead[\s\S]*?<\/thead>/)[0].match(/<th[\s>]/g) || []).length
  const rowCells = (html.match(/<tr id="store-row-store1"[\s\S]*?<\/tr>/)[0].replace(/<!--[\s\S]*?-->/g, '').match(/<td[\s>]/g) || []).length
  assert.equal(rowCells, headCells, 'each store row has one cell per header column')
  assert.equal((html.match(/aria-label="Copiar endereço de envio"/g) || []).length, 2, 'shipping copy appears in mobile cards and the desktop table')
  assert.equal((html.match(/aria-label="Copiar endereço de devolução"/g) || []).length, 2, 'return copy appears in mobile cards and the desktop table')
  s.mobileTableView = true
  html = await user.render()
  assert.doesNotMatch(html, /colunas de edição|clique em qualquer célula para editar/)
  assert.equal((html.match(/aria-label="Copiar endereço de envio"/g) || []).length, 1, 'table-only mode retains shipping copy')
  assert.equal((html.match(/aria-label="Copiar endereço de devolução"/g) || []).length, 1, 'table-only mode retains return copy')

  const denied = await mount(false, { clipboardError: new Error('NotAllowedError') })
  denied.state.copiedAddress = 'store1:shipping_address'
  await denied.state.copyAddress(denied.state.items[0], 'return_address')
  assert.deepEqual(denied.copied, [])
  assert.equal(denied.state.copiedAddress, null, 'clipboard rejection cannot leave a success indicator')
  assert.match(denied.state.error, /Não foi possível copiar o endereço/)
  const deniedHtml = await denied.render()
  assert.match(deniedHtml, /Não foi possível copiar o endereço/, 'clipboard failure is visible')
  assert.doesNotMatch(deniedHtml, /Copiado!/)
  assert.equal(denied.calls.filter((call) => call.options.method).length, 0)

  const admin = await mount(true), a = admin.state, adminRow = a.items[0]
  assert.equal(a.canEdit, true); assert.equal(a.canDelete, true)
  a.mobileTableView = true
  const adminHtml = await admin.render()
  // M-568: "+ Incluir" no lugar do "Nova conta"; Arquivar e a lixeira são da barra das marcadas (a peça).
  assert.match(adminHtml, /data-acao="incluir"[^>]*>[\s\S]*?Incluir/); assert.doesNotMatch(adminHtml, /Nova conta/)
  assert.equal(a.selecao.podeMarcar, true); assert.equal(a.selecao.podeUsar(a.selecao.excluir), true)
  assert.deepEqual(a.selecao.extras.map((x) => [x.rotulo, a.selecao.podeUsar(x)]), [['Arquivar', true]])
  // Invoke the compiled template handlers: the copy click must not bubble to
  // the editable table cell (or change editor state) even for administrators.
  for (const tableOnly of [true, false]) {
    a.mobileTableView = tableOnly
    await admin.render()
    const buttons = admin.addressButtons()
    assert.equal(buttons.length, tableOnly ? 2 : 4)
    for (const button of buttons) {
      let stopped = false
      await button.props.onClick({ stopPropagation() { stopped = true } })
      assert.equal(stopped, true, 'copy handles the click instead of opening the cell editor')
      assert.equal(a.editing, null)
      const expected = button.props['aria-label'].endsWith('envio') ? store.shipping_address : store.return_address
      assert.equal(admin.copied.at(-1), expected)
    }
  }
  assert.equal(admin.calls.filter((call) => call.options.method).length, 0, 'admin address copying is also read-only')
  a.mobileTableView = true
  await a.startEdit(adminRow, 'email'); a.editValue = 'admin-changed@example.com'; await a.commitEdit()
  assert.ok(admin.calls.some((call) => call.options.method === 'PATCH' && call.options.body.email === 'admin-changed@example.com'))
  a.openAdd(); assert.equal(a.showAdd, true)
  // A conta marcada e a janela da lixeira aberta antes de perder o administrador.
  a.selecao.alternar(adminRow); await a.selecao.abrir(a.selecao.excluir)
  assert.equal(a.selecao.janelaAcao?.chave, 'excluir')
  a.openRestRowId = adminRow.id; a.openHorRowId = adminRow.id
  a.tipoPopoverFor = adminRow.id; a.fatPopoverFor = adminRow.id
  await a.startEdit(adminRow, 'password')
  const before = admin.calls.filter((call) => call.options.method).length
  admin.auth.user.role = 'user'
  assert.equal(a.editing, null, 'revocation closes an already-open password editor')
  assert.equal(a.showAdd, false)
  assert.equal(a.openRestRowId, null); assert.equal(a.openHorRowId, null)
  assert.equal(a.tipoPopoverFor, null); assert.equal(a.fatPopoverFor, null)
  await a.commitEdit()
  assert.equal(a.selecao.podeConfirmar, false, 'a janela aberta não confirma mais')
  await a.selecao.confirmar(); a.selecao.fechar()
  await a.selecao.abrir(a.selecao.extras[0]); await a.selecao.confirmar()
  assert.equal(a.selecao.janelaAcao, null)
  assert.equal(admin.calls.filter((call) => call.options.method).length, before)
  console.log('store-info admin-only: mutation guards preserved; full multiline addresses copy on desktop/mobile without editing; clipboard failure visible; revoked role closes editors.')
}
run().catch((error) => { console.error(error); process.exitCode = 1 })
