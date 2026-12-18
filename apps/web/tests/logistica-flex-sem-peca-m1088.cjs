// Run from apps/web: node tests/logistica-flex-sem-peca-m1088.cjs
// M-1088 (Prévia 185, lote 2, 17/12/2026), item 2: o quadro "Pedidos Flex sem peça" da Logística
// sem o nº do sistema de fora. Uma coluna só, "Pedido na plataforma", com o nº clicável (o
// numeroloja; sem ele, o numero; sem os dois, o bling_id como antes, sem clique) e o "visto há"; o
// clique pede à página a busca pelo mesmo nº; a confirmação e o aviso do "Estoque acertado" dizem
// "Pedido <plataforma> <nº>"; a chave da linha e a rota continuam pelo bling_id.
//
// Compila o LogisticaFlexPedidosSemPeca.vue DE VERDADE (vue/compiler-sfc) e monta num DOM do jsdom
// com um servidor dublê (nada de rede, nenhum dado real: só números de pedido fictícios).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/logistica?tab=flex' })
for (const nome of ['window', 'document', 'navigator', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const REL = '../components/LogisticaFlexPedidosSemPeca.vue'
const fonte = fs.readFileSync(path.resolve(__dirname, REL), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const requerer = (nome) => (nome === 'lucide-vue-next' ? icones : nome === 'vue' ? Vue : require(nome))

// O mundo de cada montagem: as auto-importações do Nuxt (useApi, useToasts) leem daqui.
let G = null
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useToasts: () => ({
    success: (titulo, texto) => G.toasts.push(['success', titulo, texto]),
    error: (titulo, texto) => G.toasts.push(['error', titulo, texto]),
  }),
}
const { descriptor, errors } = parse(fonte, { filename: REL })
assert.deepEqual(errors, [], 'parse')
const tpl = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'flex-sem-peca-check', compilerOptions: { isTS: true } })
assert.deepEqual(tpl.errors, [], 'template')
const { content } = compileScript(descriptor, { id: 'flex-sem-peca', inlineTemplate: true })
const mod = { exports: {} }
new Function('require', 'module', 'exports', ...Object.keys(AUTO), transpile(content))(requerer, mod, mod.exports, ...Object.values(AUTO))
const Quadro = mod.exports.default

// O confirm() do navegador: guarda a pergunta e responde o que o teste mandar.
const perguntas = []
let responder = true
globalThis.confirm = (msg) => { perguntas.push(msg); return responder }

// ---------------------------------------------------------------- os pedidos (fictícios)
const pedido = (o) => ({
  bling_id: 0, numero: null, lote: 'sp', cidade: 'Cidade Teste', plataforma: 'shopee', conta: 'conta-teste', numeroloja: null,
  prazo: null, detectado_em: new Date(Date.now() - 2 * 3600 * 1000).toISOString(), alerta: null, situacao: null,
  skus: ['teste.1'], acerto_pendente: true, ...o,
})
const PEDIDOS = [
  // Com o nº da plataforma: aparece e busca por ele.
  pedido({ bling_id: 910881, numero: '399881', numeroloja: 'PLAT-TESTE-1088', plataforma: 'shopee' }),
  // Sem o nº da plataforma: o nº que já tem.
  pedido({ bling_id: 910882, numero: '399882', numeroloja: null, plataforma: 'ml' }),
  // Sem os dois: o bling_id como antes, sem clique.
  pedido({ bling_id: 910883, numero: null, numeroloja: null, plataforma: 'shopee', acerto_pendente: false, alerta: 'Sem peça no .sp' }),
]

const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

async function montar() {
  const w = { chamadas: [], toasts: [], buscas: [], mudou: 0 }
  w.api = async (url, opts = {}) => {
    w.chamadas.push([opts.method || 'GET', url])
    await new Promise((r) => setTimeout(r, 0))
    if (/^\/api\/flex\/pedidos\/\d+\/acertado$/.test(url) && opts.method === 'POST') return { ok: true }
    throw Object.assign(new Error('404'), { data: { detail: { code: 'rota_nao_prevista' } } })
  }
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({
    render: () => Vue.h(Quadro, {
      pedidos: PEDIDOS, canEdit: true, cidade: 'Cidade Teste', lote: 'sp',
      'onBuscar-pedido': (n) => w.buscas.push(n),
      onMudou: () => { w.mudou++ },
    }),
  })
  app.config.warnHandler = () => {}
  app.mount(el)
  await esperar()
  return { w, el, fechar: () => { app.unmount(); el.remove() } }
}

;(async () => {
  const { w, el, fechar } = await montar()
  const linhas = [...el.querySelectorAll('tbody tr')]
  assert.equal(linhas.length, 3)

  // ------------------------------------------------ uma coluna só: "Pedido na plataforma"
  const ths = [...el.querySelectorAll('thead th')].map(texto)
  assert.deepEqual(ths, ['Pedido na plataforma', 'Conta', 'SKU', 'Despachar até', 'O que falta', 'Ação'])
  assert.ok(!ths.some((t) => /bling/i.test(t)), 'sem a coluna Pedido Bling')
  for (const tr of linhas) assert.equal(tr.children.length, ths.length, 'cada linha com uma célula por coluna')

  // Com numeroloja: o nº da plataforma clicável + "visto há"; o nº antigo não aparece.
  const [c1, c2, c3] = linhas.map((tr) => tr.children[0])
  const b1 = c1.querySelector('button')
  assert.equal(texto(b1), 'PLAT-TESTE-1088')
  assert.equal(b1.title, 'Mostrar este pedido na lista Pedidos Flex')
  assert.match(texto(c1), /^PLAT-TESTE-1088 ?visto há 2 h$/)
  assert.ok(!texto(linhas[0]).includes('399881') && !texto(linhas[0]).includes('910881'), 'nem o nº antigo nem o id interno')
  // Sem numeroloja: o nº que já tem, clicável.
  assert.equal(texto(c2.querySelector('button')), '399882')
  assert.match(texto(c2), /^399882 ?visto há 2 h$/)
  // Sem os dois: o bling_id como antes, sem botão.
  assert.equal(c3.querySelector('button'), null)
  assert.match(texto(c3), /^910883 ?visto há 2 h$/)

  // ------------------------------------------------ o clique pede a busca pelo mesmo nº
  b1.click()
  await esperar()
  c2.querySelector('button').click()
  await esperar()
  assert.deepEqual(w.buscas, ['PLAT-TESTE-1088', '399882'], 'emite buscar-pedido com o nº mostrado')

  // ------------------------------------------------ textos sem a palavra do sistema de fora
  const intro = texto(el.querySelector('p'))
  assert.ok(intro.includes('ficam aqui até alguém acertar o estoque (saiu de outro lote): até lá o sistema desconta o pedido das peças livres em Cidade Teste.'), intro)
  const falta = texto(linhas[0].children[4])
  assert.equal(falta, 'Já saiu sem passar pelo .sp — acerte o estoque (transferência para o .sp).')
  const acertar = linhas[0].querySelector('td:last-child button')
  assert.equal(texto(acertar), 'Estoque acertado')
  assert.equal(acertar.title, 'Já transferi a peça para o .sp: parar de descontar este pedido')
  assert.doesNotMatch(el.textContent, /bling/i, 'nenhum "Bling" no texto da tela')
  for (const no of el.querySelectorAll('[title], [placeholder], [aria-label]')) {
    for (const a of ['title', 'placeholder', 'aria-label']) assert.doesNotMatch(no.getAttribute(a) || '', /bling/i, `${a}: ${no.getAttribute(a)}`)
  }

  // ------------------------------------------------ Estoque acertado: confirmação e aviso
  // Cancelar a pergunta: nada vai ao servidor.
  responder = false
  acertar.click()
  await esperar()
  assert.equal(perguntas.length, 1)
  assert.equal(w.chamadas.length, 0, 'cancelou: nada foi ao servidor')
  // Confirmar: "Pedido <plataforma> <nº>", a rota pelo bling_id e o aviso.
  responder = true
  acertar.click()
  await esperar()
  assert.equal(perguntas[1], perguntas[0])
  assert.equal(
    perguntas[1],
    'Pedido Shopee PLAT-TESTE-1088: você já acertou o estoque?\n\n' +
      'Ele saiu pelo Flex (estoque .sp), mas baixou outro lote. Confirme só depois de transferir a peça ' +
      'para o .sp — até lá o sistema desconta o pedido das peças livres de lá.',
  )
  assert.deepEqual(w.chamadas, [['POST', '/api/flex/pedidos/910881/acertado']], 'a rota continua pelo bling_id')
  assert.deepEqual(w.toasts, [['success', 'Estoque acertado', 'Pedido Shopee PLAT-TESTE-1088.']])
  assert.equal(w.mudou, 1, 'a página relê a lista')
  // Sem o nº da plataforma: o nº que já tem, com o nome da plataforma.
  linhas[1].querySelector('td:last-child button').click()
  await esperar()
  assert.match(perguntas[2], /^Pedido Mercado Livre 399882: você já acertou o estoque\?\n\n/)
  assert.deepEqual(w.chamadas.at(-1), ['POST', '/api/flex/pedidos/910882/acertado'])
  assert.deepEqual(w.toasts.at(-1), ['success', 'Estoque acertado', 'Pedido Mercado Livre 399882.'])
  for (const p of perguntas) assert.doesNotMatch(p, /bling/i, 'a confirmação não cita o sistema de fora')
  for (const t of w.toasts) assert.doesNotMatch(t.join(' '), /bling/i, 'o aviso também não')
  fechar()

  // Sem os dois números: a confirmação e o aviso usam o nº interno (como antes), com o nome da
  // plataforma e sem a palavra (o 3º pedido, agora com o acerto pendente para ter o botão).
  {
    PEDIDOS[2].acerto_pendente = true
    const t = await montar()
    const linha3 = t.el.querySelectorAll('tbody tr')[2]
    linha3.querySelector('td:last-child button').click()
    await esperar()
    assert.match(perguntas.at(-1), /^Pedido Shopee 910883: você já acertou o estoque\?/)
    assert.deepEqual(t.w.toasts.at(-1), ['success', 'Estoque acertado', 'Pedido Shopee 910883.'])
    t.fechar()
  }

  console.log('logistica-flex-sem-peca-m1088: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
