// Run from apps/web: node tests/controle-estoque-mobile.cjs
// Execute the real SFC against a local fake API. Responsive browser checks cover
// portrait/landscape layout; these checks cover card data, actions and access.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/controle-estoque.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'stock-mobile' })
const template = compileTemplate({ source: descriptor.template.content, filename, id: 'stock-mobile',
  compilerOptions: { bindingMetadata: script.bindings } })
assert.deepEqual(template.errors, [])
for (const style of descriptor.styles) {
  assert.deepEqual(compileStyle({ source: style.content, filename, id: 'stock-mobile', scoped: style.scoped }).errors, [])
}
function evaluate(source, globals = {}) {
  const output = ts.transpileModule(source, { compilerOptions: {
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS,
  }, reportDiagnostics: true })
  assert.deepEqual(output.diagnostics, [])
  const exports = {}
  const names = Object.keys(globals)
  new Function('exports', 'require', ...names, output.outputText)(exports,
    (name) => name.startsWith('~/')
      ? evaluate(fs.readFileSync(path.resolve(__dirname, '..', `${name.slice(2)}.ts`), 'utf8'))
      : require(name), ...names.map((name) => globals[name]))
  return exports
}
const render = evaluate(template.code).render
function app(component) {
  return Vue.createSSRApp(component)
    .component('InformarThreemaModal', { render: () => null })
    .component('NuxtLink', { props: ['to'], setup: (props, { slots }) => () => {
      const href = typeof props.to === 'string' ? props.to
        : `${props.to.path}${props.to.query ? `?${new URLSearchParams(props.to.query)}` : ''}`
      return Vue.h('a', { href }, slots.default?.())
    } })
}
async function page(role = 'admin', query = {}, conferencia = () => ({ total: 1, conferido: 1, percent: 100 }), usuario = {}, gravarLote, responderApi) {
  let instance
  let meta
  const calls = []
  const auth = Vue.reactive({ user: { role, name: 'Teste mobile', email: 'mobile@example.invalid', permissions: {}, ...usuario } })
  const janela = { confirm: () => true }
  const component = evaluate(script.content, {
    definePageMeta: (value) => { meta = value },
    window: janela,
    useAuthStore: () => auth,
    useRoute: () => ({ path: query.aba === 'operacao' ? '/erp-pedidos' : '/controle-estoque', query }),
    useApi: () => {
      instance = Vue.getCurrentInstance()
      return { api: async (url, options) => {
        calls.push({ url, options })
        if (responderApi) return responderApi(url, options)
        if (url === '/api/estoque/check/lote') return gravarLote(options.body)
        if (url.includes('conferencia-hoje')) return conferencia()
        return { data: [], total: 0 }
      } }
    },
  }).default
  component.render = render
  await renderToString(app(component))
  assert.deepEqual(meta, { middleware: ['permission'], permission: { resource: 'controle_estoque', action: 'view' } })
  const state = instance.setupState
  return { state, calls, auth, janela, html: () => renderToString(app({ setup: () => state, render })) }
}
function section(html, label) {
  const match = html.match(new RegExp(`<section\\b[^>]*aria-label="${label}"[^>]*>([\\s\\S]*?)</section>`))
  assert.ok(match, `section ${label}`)
  return match[1]
}
function text(markup) {
  return markup.replace(/<!--[\s\S]*?-->/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
}
function tags(markup, tag) {
  return [...markup.matchAll(new RegExp(`<${tag}\\b[^>]*>([\\s\\S]*?)</${tag}>`, 'g'))].map((m) => text(m[1]))
}
// Text in a closed <details> is still emitted by SSR. Remove that whole
// subtree before checking the fields, so a collapsed-card regression fails.
function withoutDetails(markup) {
  return markup.replace(/<details\b[^>]*>[\s\S]*?<\/details>/g, '')
}
function orderCard(markup, marketplaceId) {
  const card = [...markup.matchAll(/<article\b[^>]*>([\s\S]*?)<\/article>/g)]
    .map((match) => match[1]).find((entry) => tags(entry, 'h2')[0] === marketplaceId)
  assert.ok(card, `order card ${marketplaceId}`)
  return withoutDetails(card)
}
function facts(markup) {
  return Object.fromEntries(tags(markup, 'dt').map((label, index) => [label, tags(markup, 'dd')[index]]))
}
const PRODUCT = {
  sku: 'mala.24', nome: 'Mala de viagem 24 polegadas', entradas: [{ movement_id: 'entry-1', qty: 12, obs: 'Recebido hoje' }],
  saidas: [{ movement_id: 'exit-1', qty: 3 }], saida_qty_total: 3,
  saldo_fisico: 9, reserva: 2, saldo_virtual: 7, conferido: false,
}
const BASE_ORDER = {
  data: '2026-10-04', data_pedido: '2026-10-04', data_envio: '2026-10-05', loja: 'AMAZON loja teste',
  cliente: 'Cliente de teste', quantidade: 1, status: 'nao_enviado', conferido: false, observacao: null,
  bling_id: 1, etiqueta_disponivel: true, nf_caixa: false, estoque_compartilhado: false,
  etiqueta_em: '2026-10-05T12:00:00Z', etiqueta_impressa_em: null, enviado_em: null,
  ship_deadline: null, chamado_atraso: null, previsao_impressa_em: null, pede_video: false, video: null,
}
const ORDERS = [
  { ...BASE_ORDER, id: 'item-1', pedido_bling: '101', pedido_marketplace: 'AMZ-101', sku: 'mala.24', produto: 'Mala 24', quantidade: 2, observacao: 'Conferir rodinhas',
    etiqueta_impressa_em: '2026-10-05T13:30:00Z', nf_caixa: true,
    video: { link: 'https://mega.nz/file/test#fake-key', salvo_em: '2026-10-05T14:20:00Z', salvo_por: 'Operador teste' },
    chamado_atraso: { chamado_id: 'ticket-1', chamado: 'CH-42', canal: 'manual', resolvido: false, status: 'aberto', motivo: 'energia' } },
  { ...BASE_ORDER, id: 'item-2', pedido_bling: '101', pedido_marketplace: 'AMZ-101', sku: 'cadeado', produto: 'Cadeado', quantidade: 1 },
  { ...BASE_ORDER, id: 'item-3', pedido_bling: '102', pedido_marketplace: 'AMZ-102', sku: 'mala.20', produto: 'Mala 20', status: 'enviado', enviado_em: '2026-10-05T15:00:00Z' },
]
const SHIPMENT = { data: '2026-10-05', envios: 12, conferido: false, conferencia_estoque: 'parcial',
  videos: { necessarios: 2, feitos: 1, pendentes: ['101'], status: 'parcial' } }
async function testeConferenciaEmLote(contexto) {
  const acesso = { stock_tags: ['mala'], erp_pedidos_estoque: true, permissions: { controle_estoque: { view: true, edit: true } } }
  let liberar
  let falhar = false
  const equipe = await page('user', contexto, undefined, acesso, body => {
    if (falhar) throw new Error('catálogo indisponível')
    return new Promise(resolve => { liberar = () => resolve({ ok:true, total:body.skus.length }) })
  })
  const linhas = () => [
    { ...PRODUCT, sku:'b001', conferido:false },
    { ...PRODUCT, sku:'b002', conferido:false },
    { ...PRODUCT, sku:'b003', conferido:true },
  ]
  equipe.state.produtos = linhas()
  const lote = equipe.state.conferirTodos()
  await equipe.state.conferirTodos() // Segundo clique durante a gravação.
  await equipe.state.toggleProduto(equipe.state.produtos[0])
  const gravacoes = equipe.calls.filter(call => call.options?.method === 'POST')
  assert.equal(gravacoes.length, 1)
  assert.equal(gravacoes[0].url, '/api/estoque/check/lote')
  assert.deepEqual(gravacoes[0].options.body, { skus: ['b001','b002'], reference_date: equipe.state.dia })
  assert.deepEqual(equipe.state.produtos.map(p => p.conferido), [false,false,true])
  liberar()
  await lote
  assert.deepEqual(equipe.state.produtos.map(p => p.conferido), [true,true,true])
  equipe.state.produtos = linhas()
  falhar = true
  await equipe.state.conferirTodos()
  assert.deepEqual(equipe.state.produtos.map(p => p.conferido), [false,false,true])
  assert.match(await equipe.html(), /Não foi possível confirmar a conferência do lote/)
  assert.equal(equipe.state.conferindoTodos, false)
  falhar = false
  const repetido = equipe.state.conferirTodos()
  liberar()
  await repetido
  assert.deepEqual(equipe.state.produtos.map(p => p.conferido), [true,true,true])
  assert.equal(equipe.state.erroConferencia, '')
  equipe.state.dia = '2026-01-10'
  equipe.state.produtos = linhas()
  await equipe.state.conferirTodos()
  assert.equal(equipe.calls.filter(c => c.url.startsWith('/api/estoque/check?')).length, 2, 'histórico usa gravação por item')
  const leitura = await page('user', contexto, undefined, { ...acesso, permissions: { controle_estoque: { view: true } } })
  leitura.state.produtos = linhas()
  await leitura.state.conferirTodos()
  await leitura.state.toggleProduto(leitura.state.produtos[0])
  assert.equal(leitura.calls.filter(c => c.options?.method === 'POST').length, 0)
  const html = await leitura.html()
  assert.doesNotMatch(html, /✓ Conferir todos/)
  assert.match(html, /<input[^>]*disabled[^>]*aria-label="Conferido: b001"/)
  assert.deepEqual(leitura.state.produtos.map(p => p.conferido), [false,false,true])
}
// M-949 (15/12/2026): a solicitação de vídeo virou só aviso — a lista abre com ela pendente. O que ficou
// é o "Carregando…" e o "Tentar novamente" do pessoal do estoque, no lugar da lista que não veio.
async function testeVideoNaoTranca(contexto) {
  let responder
  const equipe = await page('user', contexto, undefined,
    {erp_pedidos_estoque:true, stock_tags:['sp'], permissions:{controle_estoque:{view:true},controle_estoque_pedidos_todas_tags:true}},
    undefined, (url, opcoes) => responder(url, opcoes))
  const dados = equipe.state
  const tabela = /aria-label="Tabela de pedidos"/
  assert.equal(dados.mostraPedidos,false)
  let liberar
  responder = () => new Promise(resolve => { liberar = resolve })
  const leitura = dados.loadPedidos()
  assert.match(await equipe.html(), /Carregando pedidos/)
  assert.doesNotMatch(await equipe.html(), tabela)
  liberar({ data:[structuredClone(BASE_ORDER)] })
  await leitura
  assert.match(await equipe.html(), tabela)
  // O pedido de vídeo aparece em cima e a lista continua embaixo, mesmo com o `trava` da API antiga.
  responder = url => {
    assert.equal(url,'/api/estoque/videos-pendentes')
    return { data: [{pedido_bling:'999', itens:[{ sku: 'dg019.sp', produto: 'Caixa', quantidade: 1 }], trava:true}] }
  }
  await dados.refreshVideosPendentes()
  let html = await equipe.html()
  assert.match(html, /1 vídeo solicitado pela Devoluções/)
  assert.match(html, tabela)
  // M-1056: sem o nº da plataforma, o quadro mostra o nº que a venda já tem na Marketplace; sem "Pedido Bling".
  const quadro = html.match(/class="stock-pending-videos[\s\S]*?<\/table>/)?.[0]
  assert.ok(quadro, 'quadro dos vídeos')
  assert.doesNotMatch(quadro, /Pedido Bling/)
  assert.equal(text(quadro.match(/<td data-label="Marketplace"[^>]*>([\s\S]*?)<\/td>/)[1]), '999')
  assert.doesNotMatch(text(html), /antes de acessar seus pedidos|trava|tranca/)
  responder = url => url.startsWith('/api/estoque/videos-pendentes') ? {data:[]} : {data:[structuredClone(BASE_ORDER)]}
  await dados.loadPedidos()
  html = await equipe.html()
  assert.match(html, tabela); assert.match(html, /1 vídeo solicitado/)
  // Responder tira o aviso e não relê a lista.
  dados.videoLinkDraft['999'] = 'https://mega.nz/file/oMV0HRyS#vK2VCD7kON8nv9zplMPFaPfWSzP5jxYrhprVtjQd3V8'
  const pedidas = []
  responder = url => { pedidas.push(url); return {} }
  await dados.responderVideo(dados.videosPendentes[0], 'link')
  assert.deepEqual(pedidas, ['/api/estoque/videos-pendentes/999'])
  assert.doesNotMatch(await equipe.html(), /solicitado pela Devoluções/)
  // Falhou a lista: some, com o "Tentar novamente"; falhou só o aviso: a lista fica.
  responder = () => { throw Error('indisponível') }
  await dados.refreshVideosPendentes()
  assert.match(await equipe.html(), tabela)
  await dados.loadPedidos()
  assert.equal(dados.pedidos.length,0)
  html = await equipe.html()
  assert.doesNotMatch(html, tabela); assert.match(html, /Tentar novamente/)
}
// M-949: o filtro de tag só oferece o que o servidor aceita da pessoa: as tags do código que as tags de envio abrem.
async function testeFiltroDeTag() {
  const slugs = p => p.state.tagOptions.map(o => o.slug)
  const admin = await page('admin')
  assert.ok(['dv', 'sa', 'fake', 'mala'].every(t => slugs(admin).includes(t)))
  assert.equal(admin.state.tagOptions.find(o => o.slug === 'dv').label, 'DV')
  const todas = await page('user', {}, undefined, { name: 'churchill', stock_tags: ['cd', 'ci', 'dv', 'pi', 'ra', 'sp'] })
  assert.deepEqual(slugs(todas).sort(), ['cd', 'ci', 'dv', 'eletro', 'mala', 'pi', 'ra', 'sp', 'us'])
  const cd = await page('user', {}, undefined, { name: 'churchill', stock_tags: ['cd'] })
  assert.deepEqual(slugs(cd).sort(), ['cd', 'eletro', 'mala'])
  const gerente = await page('user', {}, undefined, { stock_tags: ['sp'], permissions: { controle_estoque: { view: true }, controle_estoque_pedidos_todas_tags: true } })
  assert.equal(slugs(gerente).length, slugs(admin).length)
}
async function testeObservacaoPedido() {
  const query = { aba: 'operacao', subaba: 'pedidos' }
  const perfil = edit => ({ erp_pedidos_estoque: true, stock_tags: ['sp'], permissions: { controle_estoque: { view: true, edit } } })
  const leitura = await page('user', query, undefined, perfil(false))
  const preparar = tela => {
    tela.state.acessoListaPedidos = 'ok'
    tela.state.pedidos = [structuredClone(ORDERS[0])]
    return tela.state.pedidos[0]
  }
  const campos = html => (html.match(/<input\b[^>]*>/g) || []).filter(campo => /placeholder="(?:Adicionar observação|observação)"/.test(campo))
  const linhaLeitura = preparar(leitura)
  const somenteLeitura = campos(await leitura.html())
  assert.equal(somenteLeitura.length, 2, 'campo de observação do celular e da tabela')
  assert.ok(somenteLeitura.every(campo => campo.includes('readonly')))
  const campoLeitura = { value: 'Alteração indevida' }
  await leitura.state.patchPedidoObs(linhaLeitura, { currentTarget: campoLeitura })
  assert.equal(campoLeitura.value, linhaLeitura.observacao)
  assert.ok(!leitura.calls.some(call => call.options?.method === 'POST'))

  let responder
  const edicao = await page('user', query, undefined, perfil(true), undefined, (url, opcoes) => responder(url, opcoes))
  const linha = preparar(edicao)
  assert.ok(campos(await edicao.html()).every(campo => !campo.includes('readonly')))
  let confirmar
  responder = (url, opcoes) => {
    const params = new URL(url, 'https://teste.invalid').searchParams
    assert.equal(params.get('section'), 'pedido')
    assert.equal(params.get('reference_id'), linha.id)
    assert.equal(params.get('observacao'), 'Embalagem revisada')
    assert.equal(opcoes.method, 'POST')
    return new Promise(resolve => { confirmar = resolve })
  }
  const campo = { value: 'Embalagem revisada' }
  const gravacao = edicao.state.patchPedidoObs(linha, { currentTarget: campo })
  assert.equal(linha.observacao, ORDERS[0].observacao)
  assert.ok(campos(await edicao.html()).every(item => item.includes('readonly')))
  confirmar({ ok: true })
  await gravacao
  assert.equal(linha.observacao, 'Embalagem revisada')

  responder = () => { throw Error('Falha na gravação') }
  campo.value = 'Alteração que falhou'
  await edicao.state.patchPedidoObs(linha, { currentTarget: campo })
  assert.equal(campo.value, 'Embalagem revisada')
  assert.equal(linha.observacao, 'Embalagem revisada')
  assert.match(await edicao.html(), /Não foi possível salvar a observação/)
  assert.ok(campos(await edicao.html()).every(item => !item.includes('readonly')))
}
// M-1056 (17/12/2026): sai a coluna "Pedido Bling" (tabela, relatório impresso, vídeos e celular). A Marketplace
// mostra o nº da plataforma e, sem ele, o nº que a venda já tem; as chaves internas seguem pelo pedido_bling.
async function testeSemColunaPedidoBling() {
  const admin = await page('admin', { aba: 'pedidos' })
  const st = admin.state
  st.tab = 'pedidos'
  st.pedidos = [structuredClone(ORDERS[2]),
    { ...BASE_ORDER, id: 'item-4', pedido_bling: '313800', pedido_marketplace: null, sku: 'mala.28', produto: 'Mala 28', cliente: 'Balcão teste' }]
  let html = await admin.html()
  const tabela = html.match(/aria-label="Tabela de pedidos"[\s\S]*?<\/table>/)?.[0]
  assert.ok(tabela, 'tabela de pedidos')
  const cabecalho = tags(tabela.match(/<thead>([\s\S]*?)<\/thead>/)[1], 'th')
  assert.ok(!cabecalho.includes('Pedido Bling'), 'sem a coluna Pedido Bling')
  assert.equal(cabecalho[cabecalho.indexOf('Data Envio') + 1], 'Marketplace', 'Marketplace logo depois de Data Envio')
  assert.equal(cabecalho.length, 15)
  const linhas = [...tabela.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/g)].map(m => tags(m[1], 'td')).filter(t => t.length > 3)
  const balcao = linhas.find(t => t.includes('mala.28'))
  assert.equal(balcao[2], '313800', 'sem nº da plataforma, a Marketplace mostra o nº de hoje')
  assert.equal(linhas.find(t => t.includes('mala.20'))[2], 'AMZ-102')
  assert.deepEqual(st.ORDENAR_OPCOES.map(o => o.key).includes('pedido_bling'), false)
  assert.deepEqual(st.PEDIDO_COLS.map(o => o.key).includes('pedido_bling'), false)
  // Ordena pelo que a célula mostra.
  st.ordenarPor('pedido_marketplace')
  assert.deepEqual(st.pedidosFilteredGrouped.map(r => r.pedido_marketplace || r.pedido_bling), ['313800', 'AMZ-102'])
  // Celular: o título do cartão é o nº que a Marketplace mostra.
  assert.match(text(orderCard(section(html, 'Pedidos por conta'), '313800')), /Pedido no marketplace 313800/)
  assert.doesNotMatch(html, /Pedido Bling/)
  // Vazio: uma célula só, do tamanho da tabela nova.
  st.pedidos = []
  html = await admin.html()
  assert.match(html, /<td colspan="15"[^>]*>\s*Nenhum pedido nesse período\./)
  // Celular: nas linhas de continuação do quadro dos vídeos escondem-se as 4 células do pedido.
  const css = descriptor.styles.map(st2 => st2.content).join('\n')
  assert.match(css, /\.stock-video-continuation td:nth-child\(-n\+4\)/)
  assert.doesNotMatch(css, /\.stock-video-continuation td:nth-child\(-n\+5\)/)
  // Relatório impresso.
  st.pedidos = [structuredClone(ORDERS[2]),
    { ...BASE_ORDER, id: 'item-4', pedido_bling: '313800', pedido_marketplace: null, sku: 'mala.28', produto: 'Mala 28', cliente: 'Balcão teste' }]
  st.toggleEtiquetaSel('102'); st.toggleEtiquetaSel('313800')
  let escrito = ''
  admin.janela.open = () => ({ document: { write: (h) => { escrito += h }, close: () => {} } })
  st.imprimirRelatorio()
  assert.match(escrito, /<th>Pedido Marketplace<\/th>/)
  assert.doesNotMatch(escrito, /Pedido Bling/)
  const cab = tags(escrito.match(/<thead>([\s\S]*?)<\/thead>/)[1], 'th')
  assert.deepEqual(cab, ['Data Envio', 'Nome da Conta', 'Pedido Marketplace', 'Cliente', 'Código (SKU)', 'Qtd', 'Descrição'])
  const corpo = [...escrito.match(/<tbody>([\s\S]*?)<\/tbody>/)[1].matchAll(/<tr>([\s\S]*?)<\/tr>/g)].map(m => tags(m[1], 'td'))
  assert.deepEqual(corpo.map(t => t[2]).sort(), ['313800', 'AMZ-102'])
}
async function run() {
  for (const contexto of [{ aba: 'estoque' }, { aba: 'operacao', subaba: 'estoque' }]) {
    await testeConferenciaEmLote(contexto)
  }
  for (const contexto of [{ aba: 'pedidos' }, { aba: 'operacao', subaba: 'pedidos' }]) {
    await testeVideoNaoTranca(contexto)
  }
  await testeFiltroDeTag()
  await testeObservacaoPedido()
  await testeSemColunaPedidoBling()
  const admin = await page()
  assert.equal(admin.state.tab, 'estoque')
  const operacao = (await page('user', { aba:'operacao', subaba:'pedidos', data_inicio:'2026-12-01', data_fim:'2026-12-08', pedido:'MP-45' })).state
  assert.equal(operacao.tab, 'pedidos')
  assert.equal(operacao.search, 'MP-45')
  assert.deepEqual(operacao.pedidosPeriodo, { inicio:'2026-12-01', fim:'2026-12-08' })
  assert.equal((await page('user', { aba:'operacao', subaba:'envios' })).state.tab, 'envios')
  const atalho = await page('user', { aba: 'pedidos', data_inicio:'2026-12-01', data_fim:'2026-12-08', pedido:'MP-45' })
  assert.equal(atalho.state.tab, 'pedidos', 'o atalho de vídeo abre a aba que atende a solicitação')
  assert.equal(atalho.state.search, 'MP-45')
  assert.deepEqual(atalho.state.pedidosPeriodo, operacao.pedidosPeriodo)
  assert.equal((await page('user', { aba:'envios' })).state.tab, 'envios')
  assert.equal(admin.state.mobileTable, false, 'compact list is the default')
  admin.state.produtos = [structuredClone(PRODUCT)]
  let html = await admin.html()
  // 13/11/2026: as abas descem para a linha de baixo do título — saem do
  // cabeçalho (título + botões) e ficam entre ele e a barra de filtros.
  const header = html.match(/<div class="stock-header[\s\S]*?Transferir estoque\s*<\/button><\/div>/)
  assert.ok(header, 'header keeps title and action buttons together')
  // M-1057 (17/12/2026): sai o botão "Atualizar Bling" (e os avisos dele); o "Recarregar" fica.
  assert.doesNotMatch(header[0], /Atualizar Bling|Atualizando…|Iniciando atualização/)
  assert.match(text(header[0]), /Recarregar/)
  assert.equal(admin.state.atualizarBling, undefined)
  assert.equal(admin.state.blingJobToast, undefined)
  assert.equal(admin.state.blingJobRunning, undefined)
  assert.doesNotMatch(header[0], /stock-tabs|Upload NF/, 'tabs are no longer inside the header row')
  const posTabs = html.indexOf('class="stock-tabs')
  assert.ok(posTabs > header.index + header[0].length, 'tabs come right after the header')
  assert.ok(posTabs < html.indexOf('class="stock-filters'), 'tabs come before the filters')
  assert.deepEqual(
    [...html.slice(posTabs, html.indexOf('class="stock-filters')).matchAll(/<button type="button" aria-pressed="(true|false)"[^>]*>[\s\S]*?<\/(?:svg|i)>\s*([^<]+?)\s*<\/button>/g)].map((m) => m[2]),
    ['Estoque', 'Pedidos', 'Envios'],
  )
  let mobile = section(html, 'Produtos em estoque')
  assert.deepEqual(tags(mobile, 'h2'), [PRODUCT.nome])
  assert.deepEqual(tags(mobile, 'dt'), ['Atual', 'Reserva', 'Disponível'])
  assert.deepEqual(tags(mobile, 'dd'), ['9', '2', '7'], 'stock counts are not mixed up')
  assert.match(mobile, /mala\.24/)
  assert.match(mobile, /<details\b/)
  assert.match(mobile, /Recebido hoje/)
  assert.match(mobile, /12 un\./)
  assert.match(mobile, /3 un\./)
  admin.state.produtos = [{ ...PRODUCT, saldo_fisico: null, reserva: 0, saldo_virtual: null }]
  html = await admin.html()
  assert.deepEqual(tags(section(html, 'Produtos em estoque'), 'dd'), ['—','0','—'])
  const tabelaProduto = html.match(/aria-label="Tabela de estoque"[^>]*>([\s\S]*?)<\/table>/)?.[1]
  assert.ok(tabelaProduto)
  assert.match(text(tabelaProduto), /— 0 —/)
  admin.state.produtos = [structuredClone(PRODUCT)]
  await admin.state.toggleProduto(admin.state.produtos[0])
  assert.equal(admin.state.produtos[0].conferido, true)
  const check = admin.calls.find((call) => call.url.startsWith('/api/estoque/check?'))
  const params = new URL(check.url, 'https://test.invalid').searchParams
  assert.equal(params.get('section'), 'estoque')
  assert.equal(params.get('reference_id'), PRODUCT.sku)
  assert.equal(params.get('conferido'), 'true')
  assert.equal(check.options.method, 'POST', 'card reuses the existing stock check action')

  admin.state.tab = 'pedidos'
  admin.state.pedidos = structuredClone(ORDERS)
  html = await admin.html()
  mobile = section(html, 'Pedidos por conta')
  assert.equal(tags(mobile, 'article').length, 2, 'two items from one order share a single card')
  const first = admin.state.pedidosMobile.find((group) => group.key === '101')
  assert.deepEqual(first.itens.map((item) => [item.sku, item.quantidade]), [['mala.24', 2], ['cadeado', 1]])
  assert.deepEqual(new Set(tags(mobile, 'h2')), new Set(['AMZ-101', 'AMZ-102']))
  assert.match(mobile, /Não enviado/)
  assert.match(mobile, />Enviado<\/span>/)
  assert.match(mobile, /Mala 24/)
  assert.match(mobile, /Cadeado/)
  assert.match(mobile, /2 un\./)
  assert.match(mobile, /Cliente de teste/)
  assert.match(mobile, /Conferir rodinhas/)
  assert.match(mobile, /href="\/api\/estoque\/pedidos\/101\/etiqueta"/, 'existing label URL is retained')
  const visibleFirst = orderCard(mobile, 'AMZ-101')
  assert.deepEqual(tags(visibleFirst, 'h2'), ['AMZ-101'])
  assert.match(text(visibleFirst), /Pedido no marketplace AMZ-101/)
  assert.doesNotMatch(text(visibleFirst), /Pedido Bling/)
  assert.match(text(visibleFirst), /Cliente: Cliente de teste/)
  assert.match(text(visibleFirst), /AMAZON loja teste/)
  for (const value of ['Mala 24', 'mala.24', '2 un.', 'Cadeado', 'cadeado', '1 un.']) {
    assert.ok(text(visibleFirst).includes(value), `${value} is outside collapsed details`)
  }
  assert.deepEqual(facts(visibleFirst), {
    'Data de envio': '05/10/2026',
    'Etiqueta recebida': admin.state.etiquetaHora(first.row),
    'Etiqueta impressa': admin.state.impressaHora(first.row),
    'Envio confirmado': 'Ainda não enviado',
  }, 'all dates/timestamps are exposed, including the full shipping year')
  const visibleSent = orderCard(mobile, 'AMZ-102')
  assert.equal(facts(visibleSent)['Envio confirmado'], '05/10 12:00', 'confirmation timestamp is visible without opening details')
  assert.equal(facts(visibleSent).Chamado, '—', 'missing ticket is explicit')
  assert.match(visibleFirst, /href="\/api\/estoque\/pedidos\/101\/etiqueta"/)
  assert.match(text(visibleFirst), /Imprimir etiqueta/)
  assert.match(visibleFirst, /href="https:\/\/mega\.nz\/file\/test#fake-key"/)
  assert.match(text(visibleFirst), /Ver vídeo/)
  assert.match(text(visibleFirst), /Editar vídeo/)
  assert.ok(text(visibleFirst).includes(`Vídeo salvo em ${admin.state.fmtDataHoraBrt(first.row.video.salvo_em)} por Operador teste.`))
  assert.match(visibleFirst, /href="\/chamados\?search=101"/)
  assert.match(text(visibleFirst), /Chamado: nº CH-42/)
  assert.match(text(visibleFirst), /Motivo do chamado: queda de energia/)
  assert.match(text(visibleFirst), /NF de 100%.*dentro da caixa/)
  assert.match(text(visibleFirst), /Selecionar para impressão em lote/)
  assert.match(visibleFirst, /value="Conferir rodinhas"/, 'item observation is not hidden in details')
  assert.deepEqual(tags(visibleFirst, 'label').filter((value) => value.startsWith('Observação')),
    ['Observação · mala.24', 'Observação · cadeado'], 'each item keeps its own editable observation')
  assert.match(withoutDetails(mobile), /Selecionar todos os pedidos com etiqueta/)
  admin.state.toggleEtiquetaSel('101')
  assert.equal(admin.state.etiquetasSel.has('101'), true)
  assert.equal(admin.state.selecionadosCount, 1)
  admin.state.toggleTodasEtiquetas()
  assert.deepEqual(new Set(admin.state.etiquetasSel), new Set(['101', '102']), 'select all uses distinct orders, not item count')
  assert.equal(admin.state.todasSelecionadas, true)
  const selectedMobile = withoutDetails(section(await admin.html(), 'Pedidos por conta'))
  assert.match(selectedMobile.slice(0, selectedMobile.indexOf('<article')), /<input\b[^>]*checked/, 'select-all checkbox reflects selection')
  admin.state.toggleTodasEtiquetas()
  assert.equal(admin.state.selecionadosCount, 0, 'select all toggles off')
  // 11/12/2026: an order in Aguardando cancelamento or Cancelado in the batch — the server refuses the whole batch
  // (409, nothing printed, nothing stamped); its sentence is the warning, not the generic error.
  {
    const alertas = []
    const antes = { fetch: globalThis.fetch, alert: globalThis.alert }
    const frase = 'Nada foi impresso. Pedido cancelado ou aguardando cancelamento não imprime etiqueta: 101 (Aguardando cancelamento). Tire da seleção e imprima de novo.'
    globalThis.alert = (m) => { alertas.push(m) }
    try {
      globalThis.fetch = async () => ({ status: 409, ok: false,
        json: async () => ({ detail: { code: 'pedidos_nao_imprimem', message: frase, pedidos: ['101'] } }) })
      await admin.state.executarLote(['101'], false)
      assert.deepEqual(alertas, [frase], 'the server sentence')
      assert.equal(admin.state.imprimindoLote, null)
      globalThis.fetch = async () => ({ status: 409, ok: false, json: async () => { throw new Error('sem corpo') } })
      await admin.state.executarLote(['101'], true)
      assert.equal(alertas[1], 'Pedido cancelado ou aguardando cancelamento na seleção. Nada foi impresso.')
    } finally {
      globalThis.fetch = antes.fetch
      globalThis.alert = antes.alert
    }
  }
  admin.state.abrirVideo(first.row)
  assert.equal(admin.state.videoModal.pedido, '101', 'video editor targets the same order')
  admin.state.videoModal = null
  admin.state.search = 'cadeado'
  assert.deepEqual(admin.state.pedidosMobile.map((group) => group.itens.map((item) => item.sku)), [['cadeado']], 'cards honor the existing search')
  admin.state.search = ''
  admin.state.plataformaFilter = 'SHOPEE'
  assert.equal(admin.state.pedidosMobile.length, 0, 'cards honor marketplace filter')
  admin.state.plataformaFilter = ''

  // Other ticket causes must not be silently presented as queue delays.
  for (const [motivo, label] of [['fila', 'fila na postagem'], ['etiqueta', 'problema na emissão da etiqueta'], ['outro', 'outro (escrever o motivo)']]) {
    admin.state.pedidos[0].chamado_atraso.motivo = motivo
    const visible = orderCard(section(await admin.html(), 'Pedidos por conta'), 'AMZ-101')
    assert.ok(text(visible).includes(`Motivo do chamado: ${label}.`))
  }
  admin.state.pedidos = [{ ...BASE_ORDER, id: 'no-label', pedido_bling: '103', pedido_marketplace: null,
    produto: 'Produto de previsão', sku: 'prev.sp', status: 'previsao', etiqueta_disponivel: false,
    etiqueta_em: null, previsao_impressa_em: '2026-10-05T11:00:00Z', pede_video: true }]
  const missing = orderCard(section(await admin.html(), 'Pedidos por conta'), '103')
  assert.match(text(missing), /Pedido no marketplace 103/)
  assert.doesNotMatch(text(missing), /Pedido Bling/)
  assert.equal(facts(missing)['Arquivo da etiqueta'], 'Ainda não disponível')
  assert.equal(facts(missing)['Previsão impressa'], admin.state.previsaoImpressaHora(admin.state.pedidos[0]))
  assert.match(text(missing), /Vídeo obrigatório/)
  assert.match(text(missing), /Selecionar previsão para impressão/)
  assert.doesNotMatch(missing, /Imprimir etiqueta/)

  admin.state.tab = 'envios'
  admin.state.envios = { items: [structuredClone(SHIPMENT)], total: 0, total_envios: 12 }
  mobile = section(await admin.html(), 'Envios por dia')
  assert.match(mobile, /12 envio\(s\)/)
  assert.deepEqual(tags(mobile, 'dd'), ['Parcial', '1/2 feitos'])
  assert.match(mobile, /Pedidos com vídeo pendente/)
  assert.match(mobile, />101<\/li>/)
  assert.match(mobile, /type="checkbox"/, 'admin can confirm shipments')

  for (const contexto of [{ aba: 'envios' }, { aba: 'operacao', subaba: 'estoque' }]) {
    const etiquetador = await page('user', contexto, undefined, {
      stock_tags: [], erp_pedidos_estoque: true,
      permissions: { controle_estoque: { view: true }, controle_estoque_pedidos_todas_tags: true },
    })
    assert.deepEqual(etiquetador.state.visibleTabs, ['pedidos'])
    assert.equal(etiquetador.state.tab, 'pedidos')
    await etiquetador.state.refreshConferenciaHoje()
    assert.ok(!etiquetador.calls.some(c => c.url.includes('conferencia-hoje')))
  }
  const reader = await page('user')
  reader.state.tab = 'pedidos'
  reader.state.pedidos = ORDERS.filter(o => o.pedido_bling === '101').map(o => ({
    ...o, etiqueta_restrita: true, etiqueta_disponivel: false,
  }))
  html = await reader.html()
  assert.match(text(orderCard(section(html, 'Pedidos por conta'), 'AMZ-101')), /Impressão pela equipe autorizada/)
  assert.doesNotMatch(html, /href="\/api\/estoque\/pedidos\/101\/etiqueta"/)
  assert.deepEqual(reader.state.pedidosComEtiqueta, [])
  reader.state.tab = 'pedidos'
  reader.state.pedidos = structuredClone(ORDERS)
  reader.state.videosPendentes = [{ pedido_bling: '999', pedido_marketplace: 'P-999', loja: 'Loja teste', cliente: 'Cliente',
    itens: [{ sku: 'mala', produto: 'Mala', quantidade: 1 }], solicitado_em: null, solicitado_por: 'Teste',
    refazer_motivo: null, etiqueta_disponivel: false, etiqueta_restrita: true }]
  html = await reader.html()
  assert.match(html, /aria-label="Pedidos por conta"/, 'M-949: o vídeo pendente é só aviso, também no celular')
  assert.match(html, /1 vídeo solicitado pela Devoluções/)
  assert.match(html, /Impressão pela equipe autorizada/)
  assert.doesNotMatch(html, /href="\/api\/estoque\/pedidos\/999\/etiqueta"/)
  reader.state.tab = 'envios'
  reader.state.envios = { items: [structuredClone(SHIPMENT)], total: 0, total_envios: 12 }
  html = await reader.html()
  assert.doesNotMatch(html, /aria-label="Envios por dia"/, 'mobile cannot bypass stock conference lock')
  reader.state.conferenciaHoje = { total: 200, conferido: 199, percent: 100 }
  assert.equal(reader.state.canAccessEnvios, false, 'arredondar a porcentagem não libera a última unidade')
  reader.state.estoqueFilter = 'com'
  await reader.state.loadEnvios()
  assert.equal(new URL(reader.calls.at(-1).url, 'http://localhost').searchParams.get('estoque_filter'),'com')
  reader.state.envios = { items: [structuredClone(SHIPMENT)], total: 0, total_envios: 12 }
  reader.state.conferenciaHoje = { total: 1, conferido: 1, percent: 100 }
  mobile = section(await reader.html(), 'Envios por dia')
  assert.doesNotMatch(mobile, /type="checkbox"/, 'reader cannot confirm shipments')
  assert.match(mobile, /Envios não conferidos/)
  for (const query of [{ aba: 'envios' }, { aba: 'operacao', subaba: 'envios' }]) {
    let conferido = 0
    const aberta = await page('user', query, () => ({ total: 1, conferido, percent: 100 * conferido }))
    assert.equal(aberta.state.tab, 'envios')
    for (const contagem of [0, 1, 0]) {
      conferido = contagem
      aberta.state.autoRefreshTick()
      await new Promise(resolve => setImmediate(resolve))
      assert.equal(aberta.state.canAccessEnvios, Boolean(contagem), 'a aba de Envios aberta acompanha a conferência feita em outra tela')
    }
  }
  const semConsulta = await page('user', {}, () => { throw new Error('indisponível') })
  semConsulta.state.tab = 'envios'
  semConsulta.state.conferenciaHoje = { total: 1, conferido: 1, percent: 100 }
  await semConsulta.state.refreshConferenciaHoje()
  assert.equal(semConsulta.state.canAccessEnvios, false)
  assert.match(await semConsulta.html(), /Não foi possível consultar a conferência de hoje/)

  admin.state.tab = 'estoque'
  admin.state.produtos = []
  assert.match(section(await admin.html(), 'Produtos em estoque'), /Nenhum produto/)
  admin.state.loading = true
  assert.match(section(await admin.html(), 'Produtos em estoque'), /Carregando estoque/)
  admin.state.tab = 'pedidos'
  admin.state.pedidos = []
  assert.match(section(await admin.html(), 'Pedidos por conta'), /Carregando pedidos/)
  admin.state.loading = false
  assert.match(section(await admin.html(), 'Pedidos por conta'), /Nenhum pedido/)
}
run().then(() => console.log('PASS: mobile stock/order/shipment cards preserve values, grouping, filters and access; all order fields/actions exposed with full dates, selection and metadata; empty/loading states'))
  .catch((error) => { console.error(error); process.exitCode = 1 })
