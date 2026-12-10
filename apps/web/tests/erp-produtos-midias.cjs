// Run from apps/web: node tests/erp-produtos-midias.cjs
// M-72 (26/11/2026): Fotos e Embalagem do cadastro do produto no Produtos 2 abrem, na moldura
// (ErpTelas.vue), a MESMA janela da Tabela de Preços › Produtos (MidiasProdutoDrawer).
// O que este teste trava, rodando o <script setup> de verdade com o navegador de mentira:
//  · só abre com mensagem do próprio site E do próprio quadro do Produtos 2; id de linha e aba
//    conferidos (qualquer outra coisa é ignorada, sem chamar a API);
//  · a linha é lida da API do DaVinci (/api/pricing/mega/products/{id}) e vai para a janela;
//  · o que a janela muda volta para o quadro (postMessage só para o próprio site), e fechar ou sair
//    do Produtos 2 desliga o "Enviando…" do quadro.
// M-126 (28/11/2026): "Fotos medidas" e "Fotos salvado" (por PRODUTO, pelo código sem a tag) abrem a
// mesma janela pelo código do produto e pelo quadro: a moldura confere os dois, lê
// /api/produto-midias/{sku}/{quadro} e passa à janela o título e as rotas do quadro; o que muda volta
// como erp-midias-produto (com o sku_base e o quadro).
// M-304 (02/12/2026): "Abrir produto" — /erp-produtos?sku=… abre o produto uma vez a cada chegada; a
// mensagem erp-abrir-produto só do próprio site E do quadro do Pedidos 2 (evento.source) troca para o
// Estoque; os dois passam por SKU_DO_PRODUTO (".", "-" e "+" valem; espaço, barra, "?" e "#", não). Com o
// Estoque carregado, o quadro dele recebe a mensagem; senão, nasce em #products/CÓDIGO (codificado).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.join(__dirname, '../components/ErpTelas.vue')
const source = fs.readFileSync(filename, 'utf8')
const { descriptor, errors } = parse(source, { filename })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'erp-midias' })
const template = compileTemplate({ source: descriptor.template.content, filename, id: 'erp-midias', compilerOptions: { bindingMetadata: script.bindings } })
assert.deepEqual(template.errors, [])
// A janela é a mesma da Tabela de Preços, com os mesmos dados que ela recebe lá.
assert.match(descriptor.template.content, /<MidiasProdutoDrawer\s+v-if="midias"\s+:produto="midias\.linha"\s+:aba-inicial="midias\.aba"\s+:pode-editar="midias\.linha\.pode_editar"\s+:irmaos="midias\.linha\.irmaos"\s+:quadro="midias\.quadro"\s+:aplicar="midias\.quadro \? aplicarQuadro : aplicarMidias"\s+@enviando="aoEnviarMidias"\s+@fechar="fecharMidias"\s+@mega-desconectado="aoMegaDesconectado"/)

const transpile = code => ts.transpileModule(code, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const body = descriptor.scriptSetup.content.replace(/^import .*$/gm, '')
const ORIGEM = 'https://app.exemplo.test'
const LINHA = '7b0c2c1e-8f0e-4c55-9a51-2f0b8a3c1d10'

function moldura(caminho = '/erp-produtos', query = {}, host = 'app.exemplo.test', usuario = { erp:true }) {
  const ouvintes = {}
  const enviadas = []
  const chamadas = []
  const avisos = []
  const navegou = []
  const rota = Vue.reactive({ path: caminho, query })
  const win = {
    location: { origin: ORIGEM },
    addEventListener: (tipo, fn) => { (ouvintes[tipo] ||= []).push(fn) },
    removeEventListener: () => {},
  }
  const montar = []
  const api = url => {
    chamadas.push(url)
    // M-126: o quadro do produto (a resposta de GET /api/produto-midias/{sku}/{quadro}).
    if (url.startsWith('/api/produto-midias/')) {
      const quadro = url.endsWith('/medidas') ? 'medidas' : 'salvado'
      const titulo = quadro === 'medidas' ? 'Fotos medidas' : 'Fotos salvado'
      return Promise.resolve({ sku: 'dg115.ci', quadro, titulo, sku_base: 'dg115', fotos_path: null, fotos_url: null, fotos_count: null, videos_count: null, midias_contadas_em: null, pasta_destino: `/Produtos 2/Fotos por produto/dg115/${titulo}`, pode_editar: true })
    }
    return Promise.resolve({ id: LINHA, sku: 'dg019,dg020', name: 'Uranyx F105', department: 'celular', fotos_url: null, fotos_path: null, embalagens_url: null, embalagens_path: null, fotos_count: null, videos_count: null, embalagens_count: null, midias_contadas_em: null, irmaos: [], pode_editar: true })
  }
  // M-145: a moldura também acompanha a tela do Produtos 2 para a ajuda (useTelaErpProdutos); aqui
  // de mentira, o teste dela é o erp-produtos-ajuda.cjs.
  const tela = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
    'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver', 'useRequestURL',
    transpile(body) + '\nreturn { atual, abertas, quadros, midias, aplicarMidias, aplicarQuadro, aoEnviarMidias, fecharMidias, aoMegaDesconectado, origem, produtoInicial }')(
    Vue.ref, Vue.computed, Vue.watch, fn => montar.push(fn), () => {}, () => rota, () => ({ user: usuario }),
    (para) => { navegou.push(para) }, () => ({ api }), () => ({ error: (t, l) => avisos.push([t, l]) }), win,
    () => Vue.ref('lista'), () => 'lista', class { observe() {} disconnect() {} }, () => ({hostname:host}))
  for (const fn of montar) fn()
  const produtos = { postMessage: (m, origem) => enviadas.push([m, origem]) }
  tela.quadros['/erp-produtos'] = { contentWindow: produtos }
  const mensagem = (data, extra = {}) => { for (const fn of ouvintes.message) fn({ origin: ORIGEM, source: produtos, data, ...extra }) }
  return { tela, rota, produtos, enviadas, chamadas, avisos, mensagem, navegou }
}
const espera = () => new Promise(r => setImmediate(r))

;(async () => {
  for (const host of ['gestaoestoque.com','www.gestaoestoque.com']) {
    for (const caminho of ['/erp-pedidos','/erp-produtos']) {
      assert.deepEqual(moldura(caminho, {}, host).tela.abertas.value, [])
      assert.deepEqual(moldura(caminho, {}, host, {erp_produtos:true}).tela.abertas.value, [])
    }
  }
  // 09/12/2026 (Marco): as abas Estoque e Operação saíram de dentro de Pedidos. O endereço antigo não
  // esconde mais a tela (o ?aba=operacao nem chega aqui: o middleware erp leva ao Controle de Estoque).
  for (const query of [{}, {aba:'estoque'}, {aba:'operacao'}]) {
    const antiga = moldura('/erp-pedidos', query)
    assert.equal(antiga.tela.atual.value,'/erp-pedidos')
    assert.deepEqual(antiga.tela.abertas.value,['/erp-pedidos'])
  }
  const semAbas = fs.readFileSync(path.resolve(__dirname, '../pages/erp-pedidos.vue'), 'utf8')
  for (const sobra of ['Áreas de Pedidos', 'PedidosEstoqueCatalogo', 'controle-estoque.vue', '<nav', 'NuxtLink']) {
    assert.ok(!semAbas.includes(sobra), `a página de Pedidos não leva mais: ${sobra}`)
  }
  assert.match(semAbas, /<PedidosEstoque :usuario-id="auth\.user\.id" \/>/)
  const m = moldura()
  assert.deepEqual(m.tela.abertas.value, ['/erp-produtos'])
  // Ignorado: outro site, outra janela do mesmo site, id que não é de linha, aba desconhecida.
  m.mensagem({ tipo: 'erp-abrir-midias', pricing_id: LINHA, aba: 'fotos' }, { origin: 'https://outro.test' })
  m.mensagem({ tipo: 'erp-abrir-midias', pricing_id: LINHA, aba: 'fotos' }, { source: { postMessage() {} } })
  m.mensagem({ tipo: 'erp-abrir-midias', pricing_id: '../../api/users', aba: 'fotos' })
  m.mensagem({ tipo: 'erp-abrir-midias', pricing_id: LINHA, aba: 'videos' })
  m.mensagem({ tipo: 'erp-abrir-pedido', numero: '1' })
  await espera()
  assert.deepEqual(m.chamadas, [])
  assert.equal(m.tela.midias.value, null)

  // Do próprio quadro: lê a linha com o login da pessoa e abre a janela na aba pedida.
  m.mensagem({ tipo: 'erp-abrir-midias', pricing_id: LINHA, aba: 'embalagens' })
  await espera()
  assert.deepEqual(m.chamadas, [`/api/pricing/mega/products/${LINHA}`])
  assert.equal(m.tela.midias.value.aba, 'embalagens')
  assert.equal(m.tela.midias.value.linha.sku, 'dg019,dg020')

  // O que a janela muda volta para o quadro, só para o próprio site.
  m.tela.aoEnviarMidias(true)
  m.tela.aplicarMidias(LINHA, { fotos_path: '/Celular/Uranyx F105', fotos_count: 3, videos_count: undefined })
  assert.equal(m.tela.midias.value.linha.fotos_count, 3)
  assert.deepEqual(m.enviadas, [
    [{ tipo: 'erp-midias-enviando', pricing_id: LINHA, ativo: true }, ORIGEM],
    [{ tipo: 'erp-midias', pricing_id: LINHA, campos: { fotos_path: '/Celular/Uranyx F105', fotos_count: 3 } }, ORIGEM],
  ])

  // Fechar desliga o "Enviando…" do quadro; sair do Produtos 2 fecha a janela.
  m.enviadas.length = 0
  m.tela.fecharMidias()
  assert.equal(m.tela.midias.value, null)
  assert.deepEqual(m.enviadas, [[{ tipo: 'erp-midias-enviando', pricing_id: LINHA, ativo: false }, ORIGEM]])
  m.mensagem({ tipo: 'erp-abrir-midias', pricing_id: LINHA, aba: 'fotos' })
  await espera()
  assert.equal(m.tela.midias.value.aba, 'fotos')
  // M-529 (06/12/2026): a janela achou a conta MEGA desconectada: o quadro do Produtos 2 é avisado (o selo
  // do menu Configuração passa a "MEGA desconectado — Conectar"), só para o próprio site.
  m.enviadas.length = 0
  m.tela.aoMegaDesconectado()
  assert.deepEqual(m.enviadas, [[{ tipo: 'erp-mega-desconectado' }, ORIGEM]])
  m.rota.path = '/pricing/produtos'
  await espera()
  assert.equal(m.tela.midias.value, null)

  // A API recusou (sem permissão, linha apagada): aviso, sem janela.
  const falha = moldura()
  falha.tela.quadros['/erp-produtos'].contentWindow = falha.produtos
  const recusa = Object.assign(new Error('403'), { data: { detail: { code: 'forbidden' } } })
  falha.chamadas.push = () => { throw recusa }
  falha.mensagem({ tipo: 'erp-abrir-midias', pricing_id: LINHA, aba: 'fotos' })
  await espera()
  assert.equal(falha.tela.midias.value, null)
  assert.equal(falha.avisos.length, 1)
  assert.match(falha.avisos[0][1][0], /Não foi possível abrir as fotos/)

  // M-126: Fotos medidas / Fotos salvado, pelo código do produto e pelo quadro.
  const q = moldura()
  // Ignorado: quadro desconhecido, código com barra/espaço/vazio, outro site, outra janela.
  q.mensagem({ tipo: 'erp-abrir-midias', sku: 'dg115.ci', quadro: 'embalagens' })
  q.mensagem({ tipo: 'erp-abrir-midias', sku: 'dg115.ci', quadro: 'fotos' })
  q.mensagem({ tipo: 'erp-abrir-midias', sku: '../../api/users', quadro: 'medidas' })
  q.mensagem({ tipo: 'erp-abrir-midias', sku: 'dg 115', quadro: 'medidas' })
  q.mensagem({ tipo: 'erp-abrir-midias', sku: '', quadro: 'medidas' })
  q.mensagem({ tipo: 'erp-abrir-midias', sku: 'dg115.ci', quadro: 'medidas' }, { origin: 'https://outro.test' })
  q.mensagem({ tipo: 'erp-abrir-midias', sku: 'dg115.ci', quadro: 'medidas' }, { source: { postMessage() {} } })
  await espera()
  assert.deepEqual(q.chamadas, [])
  assert.equal(q.tela.midias.value, null)
  // Do próprio quadro: lê o quadro com o login da pessoa e abre a janela dele (só Fotos, título e rotas do quadro).
  q.mensagem({ tipo: 'erp-abrir-midias', sku: 'dg115.ci', quadro: 'salvado' })
  await espera()
  assert.deepEqual(q.chamadas, ['/api/produto-midias/dg115.ci/salvado'])
  const aberto = q.tela.midias.value
  assert.equal(aberto.aba, 'fotos')
  assert.deepEqual(JSON.parse(JSON.stringify(aberto.quadro)), { titulo: 'Fotos salvado', base: '/api/produto-midias/dg115.ci/salvado', pastaDestino: '/Produtos 2/Fotos por produto/dg115/Fotos salvado', sku_base: 'dg115', quadro: 'salvado' })
  assert.equal(aberto.linha.id, 'produto-midias/dg115/salvado')
  assert.equal(aberto.linha.name, 'Fotos salvado')
  assert.equal(aberto.linha.sku, 'dg115')
  assert.deepEqual(aberto.linha.irmaos, [])
  assert.equal(aberto.linha.pode_editar, true)
  // Kit: o código vai codificado no endereço.
  q.mensagem({ tipo: 'erp-abrir-midias', sku: 'dg019.ra+a020.ra', quadro: 'medidas' })
  await espera()
  assert.equal(q.chamadas.at(-1), '/api/produto-midias/dg019.ra%2Ba020.ra/medidas')
  assert.equal(q.tela.midias.value.quadro.base, '/api/produto-midias/dg019.ra%2Ba020.ra/medidas')
  q.mensagem({ tipo: 'erp-abrir-midias', sku: 'dg115.ci', quadro: 'salvado' })
  await espera()
  // O que a janela muda volta ao quadro do produto (sku_base + quadro), também depois de fechar.
  q.tela.aoEnviarMidias(true)
  q.tela.aplicarQuadro('produto-midias/dg115/salvado', { fotos_path: '/Produtos 2/Fotos por produto/dg115/Fotos salvado', fotos_count: 2, videos_count: 0 })
  assert.equal(q.tela.midias.value.linha.fotos_count, 2)
  q.tela.fecharMidias()
  q.tela.aplicarQuadro('produto-midias/dg115/salvado', { fotos_count: 3 })
  // Id que não é de quadro: nada vai.
  q.tela.aplicarQuadro('produto-midias/dg115/embalagens', { fotos_count: 9 })
  q.tela.aplicarQuadro(LINHA, { fotos_count: 9 })
  assert.deepEqual(q.enviadas, [
    [{ tipo: 'erp-midias-produto-enviando', sku_base: 'dg115', quadro: 'salvado', ativo: true }, ORIGEM],
    [{ tipo: 'erp-midias-produto', sku_base: 'dg115', quadro: 'salvado', campos: { fotos_path: '/Produtos 2/Fotos por produto/dg115/Fotos salvado', fotos_count: 2, videos_count: 0 } }, ORIGEM],
    [{ tipo: 'erp-midias-produto-enviando', sku_base: 'dg115', quadro: 'salvado', ativo: false }, ORIGEM],
    [{ tipo: 'erp-midias-produto', sku_base: 'dg115', quadro: 'salvado', campos: { fotos_count: 3 } }, ORIGEM],
  ])
  // Fotos e Embalagem continuam pela linha, sem o quadro.
  q.mensagem({ tipo: 'erp-abrir-midias', pricing_id: LINHA, aba: 'fotos' })
  await espera()
  assert.equal(q.chamadas.at(-1), `/api/pricing/mega/products/${LINHA}`)
  assert.equal(q.tela.midias.value.quadro, undefined)

  // M-304: "Abrir produto". O endereço /erp-produtos?sku=… (o Painel de Faturamento): o Estoque ainda não
  // carregado nasce em #products/CÓDIGO (codificado), sem mensagem.
  const e1 = moldura('/erp-produtos', { sku: 'dg019.ra+a020.ra' })
  assert.equal(e1.tela.produtoInicial.value, 'dg019.ra+a020.ra')
  assert.equal(e1.tela.origem('/erp-produtos'), '/erp?embed=1#products/dg019.ra%2Ba020.ra')
  assert.equal(e1.tela.origem('/erp-pedidos'), '/erp?embed=1#orders/store', 'o Pedidos não muda')
  assert.deepEqual(e1.enviadas, [])
  // Sem ?sku= (ou fora do Estoque): como antes.
  assert.equal(moldura('/erp-produtos').tela.origem('/erp-produtos'), '/erp?embed=1#products')
  assert.equal(moldura('/erp-pedidos', { sku: 'dg1021.pi' }).tela.produtoInicial.value, '')
  // Código que não passa em SKU_DO_PRODUTO: nada.
  for (const ruim of ['dg 1021', '../api', 'a?b', 'a#b', '', 'x'.repeat(121)]) {
    const r = moldura('/erp-produtos', { sku: ruim })
    assert.equal(r.tela.produtoInicial.value, '', ruim)
    assert.equal(r.tela.origem('/erp-produtos'), '/erp?embed=1#products', ruim)
  }
  // ".", "-" e "+" valem.
  for (const bom of ['dg1021.pi', 'uaf-001m1', 'b002.12+b002.18']) assert.equal(moldura('/erp-produtos', { sku: bom }).tela.produtoInicial.value, bom)

  // Estoque já carregado: o quadro dele recebe a mensagem, uma vez a cada chegada.
  const e2 = moldura('/erp-pedidos')
  e2.tela.abertas.value.push('/erp-produtos')
  e2.tela.quadros['/erp-produtos'] = { contentWindow: e2.produtos }
  e2.rota.path = '/erp-produtos'; e2.rota.query = { sku: 'dg1021.pi' }
  await espera()
  assert.deepEqual(e2.enviadas, [[{ tipo: 'erp-abrir-produto', sku: 'dg1021.pi' }, ORIGEM]])
  assert.equal(e2.tela.produtoInicial.value, '', 'o quadro carregado não recarrega')
  e2.rota.query = { sku: 'dg1021.pi', x: '1' }
  await espera()
  assert.equal(e2.enviadas.length, 1, 'a mesma chegada: não abre de novo')
  e2.rota.path = '/nf-faturamento'; e2.rota.query = {}
  await espera()
  e2.rota.path = '/erp-produtos'; e2.rota.query = { sku: 'dg1021.pi' }
  await espera()
  assert.equal(e2.enviadas.length, 2, 'nova chegada: abre de novo')

  // A mensagem do quadro do Pedidos 2 (o "Abrir produto" de Situações): troca para o Estoque.
  const e3 = moldura('/erp-pedidos')
  const pedidos = { postMessage: () => {} }
  assert.deepEqual(e3.tela.abertas.value, ['/erp-pedidos'])
  e3.tela.quadros['/erp-pedidos'] = { contentWindow: pedidos }
  // Ignorado: outro site, outra janela (até o quadro do Estoque), código ruim.
  e3.mensagem({ tipo: 'erp-abrir-produto', sku: 'dg1021.pi' }, { origin: 'https://outro.test', source: pedidos })
  e3.mensagem({ tipo: 'erp-abrir-produto', sku: 'dg1021.pi' }, { source: { postMessage() {} } })
  e3.mensagem({ tipo: 'erp-abrir-produto', sku: 'dg1021.pi' })
  e3.mensagem({ tipo: 'erp-abrir-produto', sku: 'dg 1021' }, { source: pedidos })
  e3.mensagem({ tipo: 'erp-abrir-produto', sku: '../../api/users' }, { source: pedidos })
  await espera()
  assert.deepEqual(e3.navegou, [])
  assert.equal(e3.tela.produtoInicial.value, '')
  // Do quadro do Pedidos, com "+": o Estoque (não carregado ainda) nasce no produto.
  e3.mensagem({ tipo: 'erp-abrir-produto', sku: 'dg115.sp+a003.sp' }, { source: pedidos })
  await espera()
  assert.deepEqual(e3.navegou, ['/erp-produtos'])
  assert.equal(e3.tela.origem('/erp-produtos'), '/erp?embed=1#products/dg115.sp%2Ba003.sp')
  // Estoque carregado: a mensagem vai ao quadro dele (só para o próprio site), sem recarregar.
  e3.tela.abertas.value.push('/erp-produtos')
  e3.tela.quadros['/erp-produtos'] = { contentWindow: e3.produtos }
  e3.mensagem({ tipo: 'erp-abrir-produto', sku: 'DG1021.PI' }, { source: pedidos })
  await espera()
  assert.deepEqual(e3.enviadas, [[{ tipo: 'erp-abrir-produto', sku: 'DG1021.PI' }, ORIGEM]])
  assert.equal(e3.tela.produtoInicial.value, 'dg115.sp+a003.sp', 'o endereço do quadro não muda')
  assert.deepEqual(e3.navegou, ['/erp-produtos', '/erp-produtos'])
  console.log('ok erp-produtos-midias')
})().catch(e => { console.error(e); process.exit(1) })
