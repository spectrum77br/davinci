// Run from apps/web: node tests/mensagens-cliente-modal-m1088.cjs
// M-1088 (Prévia 185, lote 2, 17/12/2026), item 3: a janela "Mensagens ao cliente (Amazon)" da
// Logística pede o "nº do pedido na plataforma" (o servidor da M-1075 acha pelos dois números e
// devolve o da Amazon em "pedido"):
//  - os campos "nº do pedido na plataforma (opcional)" (Testar os textos) e "nº do pedido na
//    plataforma" (Mandar para o comprador), largos (w-64) para o texto caber;
//  - o erro de pedido não encontrado sem a palavra do sistema de fora;
//  - o corpo dos POST continua com a chave pedido_bling (nome interno);
//  - o resultado do envio mostra o r.pedido que o servidor devolve (o nº da Amazon).
//
// Compila o MensagensClienteModal.vue DE VERDADE (vue/compiler-sfc) e monta num DOM do jsdom com um
// servidor dublê (nada de rede, nenhum dado real: só números de pedido fictícios).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/logistica?tab=amazon' })
for (const nome of ['window', 'document', 'navigator', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const REL = '../components/MensagensClienteModal.vue'
const fonte = fs.readFileSync(path.resolve(__dirname, REL), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const requerer = (nome) => (nome === 'lucide-vue-next' ? icones : nome === 'vue' ? Vue : require(nome))

// As auto-importações do Nuxt que o componente usa (ref, watch, useApi) e o servidor dublê.
let G = null
const AUTO = {
  ref: Vue.ref,
  watch: Vue.watch,
  computed: Vue.computed,
  useApi: () => ({ api: (...a) => G.api(...a) }),
}
const { descriptor, errors } = parse(fonte, { filename: REL })
assert.deepEqual(errors, [], 'parse')
const tpl = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'mensagens-check', compilerOptions: { isTS: true } })
assert.deepEqual(tpl.errors, [], 'template')
const { content } = compileScript(descriptor, { id: 'mensagens', inlineTemplate: true })
const mod = { exports: {} }
new Function('require', 'module', 'exports', ...Object.keys(AUTO), transpile(content))(requerer, mod, mod.exports, ...Object.values(AUTO))
const Modal = mod.exports.default
// O <Button> do projeto: um <button> que repassa disabled/onClick (atributos que caem no elemento).
const Button = { setup: (_p, { slots }) => () => Vue.h('button', slots.default?.()) }

// ---------------------------------------------------------------- o servidor dublê
const PEDIDO_AMAZON = '701-0000000-1088001' // fictício
const PEDIDO_ANTIGO = '391088' // fictício: o mesmo caso pelo nº antigo
const NAO_EXISTE = '701-0000000-0000999'
const CFG = {
  envio_ligado: true,
  remetente: 'remetente-de-teste',
  placeholders: { pedido_amazon: 'número do pedido na Amazon' },
  templates: [
    { evento: 'evento_a', label: 'Evento A', assunto: 'Assunto A', corpo: 'Texto A {pedido_amazon}', ativo: true, padrao: true },
    { evento: 'evento_b', label: 'Evento B', assunto: 'Assunto B', corpo: 'Texto B {pedido_amazon}', ativo: true, padrao: true },
  ],
}
function mundo() {
  const w = { chamadas: [] }
  const recusa = (code) => Object.assign(new Error('422'), { data: { detail: { code } } })
  // Como a M-1075: acha pelos dois números e devolve o da Amazon.
  const achar = (x) => (x === PEDIDO_AMAZON || x === PEDIDO_ANTIGO ? PEDIDO_AMAZON : null)
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    if (url === '/api/logistica/mensagens-cliente' && metodo === 'GET') return JSON.parse(JSON.stringify(CFG))
    let m = /^\/api\/logistica\/mensagens-cliente\/(\w+)\/teste$/.exec(url)
    if (m && metodo === 'POST') {
      const x = opts.body.pedido_bling
      const pedido = x == null ? '701-0000000-0000000' : achar(x)
      if (!pedido) throw recusa('pedido_nao_encontrado')
      return { assunto: 'a', corpo: `Pedido usado: ${pedido}.`, pedido, cartao: false }
    }
    m = /^\/api\/logistica\/mensagens-cliente\/(\w+)\/enviar-agora$/.exec(url)
    if (m && metodo === 'POST') {
      const pedido = achar(opts.body.pedido_bling || '')
      if (!pedido) throw recusa('pedido_nao_encontrado')
      return { pedido, destinatario: 'destinatario-de-teste', cartao: true }
    }
    throw recusa('rota_nao_prevista')
  }
  return w
}

const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

async function montar() {
  const w = mundo()
  G = w
  const estado = Vue.reactive({ open: false })
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Modal, { open: estado.open, podeEditar: true }) })
  app.component('Button', Button)
  app.config.warnHandler = () => {}
  app.mount(el)
  await esperar()
  estado.open = true // abrir carrega os textos (o watch do open)
  await esperar()
  const input = (ph) => [...el.querySelectorAll('input')].find((i) => i.getAttribute('placeholder') === ph)
  const botao = (t) => [...el.querySelectorAll('button')].find((b) => texto(b) === t)
  const mudar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new window.Event(no.tagName === 'SELECT' ? 'change' : 'input'))
    await esperar()
  }
  const clicar = async (no) => { assert.ok(no, 'achou o botão'); no.click(); await esperar() }
  const erro = () => texto(el.querySelector('p.text-red-500'))
  return { w, el, input, botao, mudar, clicar, erro, fechar: () => { app.unmount(); el.remove() } }
}

const semBling = (el, onde) => {
  assert.doesNotMatch(el.textContent, /bling/i, `${onde}: texto`)
  for (const no of el.querySelectorAll('[title], [placeholder], [aria-label]')) {
    for (const a of ['title', 'placeholder', 'aria-label']) assert.doesNotMatch(no.getAttribute(a) || '', /bling/i, `${onde}: ${a}`)
  }
}

;(async () => {
  const t = await montar()
  assert.equal(texto(t.el.querySelector('h2')), 'Mensagens ao cliente (Amazon)')
  assert.deepEqual(t.w.chamadas.map(([m, u]) => `${m} ${u}`), ['GET /api/logistica/mensagens-cliente'])

  // ------------------------------------------------ os dois campos novos
  const campoTeste = t.input('nº do pedido na plataforma (opcional)')
  const campoAgora = t.input('nº do pedido na plataforma')
  assert.ok(campoTeste, 'Testar os textos: "nº do pedido na plataforma (opcional)"')
  assert.ok(campoAgora, 'Mandar para o comprador: "nº do pedido na plataforma"')
  for (const c of [campoTeste, campoAgora]) {
    assert.ok(c.classList.contains('w-64'), 'w-64: o texto cabe')
    assert.ok(!c.classList.contains('w-40'))
  }
  assert.equal(t.input('pedido Bling (opcional)'), undefined)
  assert.equal(t.input('pedido Bling'), undefined)
  semBling(t.el, 'janela aberta')

  // ------------------------------------------------ Testar os textos: o corpo segue com pedido_bling
  await t.mudar(t.input('seu e-mail'), 'equipe@teste.invalid')
  await t.mudar(campoTeste, `  ${PEDIDO_AMAZON}  `)
  await t.clicar(t.botao('Enviar teste'))
  const testes = t.w.chamadas.filter(([, u]) => u.endsWith('/teste'))
  assert.deepEqual(testes.map(([m, u]) => `${m} ${u}`), [
    'POST /api/logistica/mensagens-cliente/evento_a/teste',
    'POST /api/logistica/mensagens-cliente/evento_b/teste',
  ])
  for (const [, , corpo] of testes) {
    assert.deepEqual(Object.keys(corpo).sort(), ['email', 'pedido_bling'], 'a chave do corpo continua pedido_bling')
    assert.deepEqual(corpo, { email: 'equipe@teste.invalid', pedido_bling: PEDIDO_AMAZON })
  }
  assert.equal(t.erro(), '')
  assert.match(texto(t.el), /Enviado para equipe@teste\.invalid: Evento A, Evento B\./)
  // Em branco: o exemplo (pedido_bling null, como antes).
  await t.mudar(campoTeste, '')
  await t.clicar(t.botao('Enviar teste'))
  assert.deepEqual(t.w.chamadas.at(-1)[2], { email: 'equipe@teste.invalid', pedido_bling: null })

  // ------------------------------------------------ o erro de pedido não encontrado
  await t.mudar(campoTeste, NAO_EXISTE)
  await t.clicar(t.botao('Enviar teste'))
  assert.equal(t.w.chamadas.at(-1)[2].pedido_bling, NAO_EXISTE)
  assert.equal(t.erro(), 'Não achei esse pedido na aba Amazon. Deixe em branco para usar o exemplo.')
  semBling(t.el, 'erro do teste')

  // ------------------------------------------------ Mandar para o comprador: pelo nº antigo também
  await t.mudar(campoAgora, PEDIDO_ANTIGO)
  await t.mudar(t.el.querySelector('select'), 'evento_b')
  await t.clicar(t.botao('Enviar ao comprador'))
  await t.clicar(t.botao('Confirmar envio ao cliente'))
  const agora = t.w.chamadas.at(-1)
  assert.equal(agora[1], '/api/logistica/mensagens-cliente/evento_b/enviar-agora')
  assert.deepEqual(agora[2], { pedido_bling: PEDIDO_ANTIGO }, 'a chave do corpo continua pedido_bling')
  // O resultado mostra o nº que o servidor devolve (o da Amazon).
  assert.ok(texto(t.el).includes(`"Evento B" enviada ao comprador do pedido ${PEDIDO_AMAZON} (destinatario-de-teste), com o cartão de rastreio anexado.`))
  assert.equal(t.erro(), '')
  // Pelo nº da Amazon, o mesmo caso.
  await t.mudar(campoAgora, PEDIDO_AMAZON)
  await t.clicar(t.botao('Enviar ao comprador'))
  await t.clicar(t.botao('Confirmar envio ao cliente'))
  assert.deepEqual(t.w.chamadas.at(-1)[2], { pedido_bling: PEDIDO_AMAZON })
  // Não encontrado: o mesmo erro, sem a palavra.
  await t.mudar(campoAgora, NAO_EXISTE)
  await t.clicar(t.botao('Enviar ao comprador'))
  await t.clicar(t.botao('Confirmar envio ao cliente'))
  assert.deepEqual(t.w.chamadas.at(-1)[2], { pedido_bling: NAO_EXISTE })
  assert.equal(t.erro(), 'Não achei esse pedido na aba Amazon. Deixe em branco para usar o exemplo.')
  semBling(t.el, 'erro do envio')
  t.fechar()

  console.log('mensagens-cliente-modal-m1088: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
