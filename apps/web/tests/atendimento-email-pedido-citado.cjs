// node tests/atendimento-email-pedido-citado.cjs — Prévia 180, parte 6/7 (M-1031, 17/12/2026):
// o "Pedido citado no formulário" do chamado do site (AtendimentoEmailChamado.vue) mostra cada
// pedido achado pelo símbolo da plataforma + o nº da plataforma; sem o nº da plataforma, o nº de
// hoje, sem símbolo. Nunca a palavra "Bling" escrita. O servidor manda a `plataforma` de cada
// pedido sugerido (services/mail_atendimento/chamados.py, M-1027).
// (O atendimento-mail-atendimento.cjs, que também confere esta frase, já cai antes dela na base.)
// Sem dado de cliente: só números de pedido inventados.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], rel)
  return { descriptor, filename }
}
const cache = new Map()
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const nuxt = require('./requerer-nuxt.cjs')((nome) => requerer(nome))
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  const m = /^~\/components\/(.+\.vue)$/.exec(nome)
  if (!m) return nome.startsWith('~/') ? nuxt(nome) : require(nome)
  if (!cache.has(m[1])) {
    const { descriptor } = sfc(`../components/${m[1]}`)
    const mod = { exports: {} }
    if (descriptor.script) new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
    cache.set(m[1], mod.exports)
  }
  return cache.get(m[1])
}
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const texto = (html) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()

// O componente de verdade (setup + template), com a API e os toasts falsos; o símbolo é um dublê
// que só diz qual plataforma.
const SIMBOLO = { props: ['plataforma', 'tamanho', 'decorativo'], setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma }) }
async function htmlDo(chamado) {
  const rel = '../components/AtendimentoEmailChamado.vue'
  const { descriptor, filename } = sfc(rel)
  const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: false })
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(tpl.errors, [], 'template compila')
  const g = {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: () => {}, onBeforeUnmount: () => {},
    useApi: () => ({ api: async (url) => { throw new Error(`rota inesperada: ${url}`) } }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const props = Vue.reactive({ chamado, outros: [], podeMexer: true })
  const bruto = comp.setup(props, { emit: () => {}, expose: () => {}, attrs: {}, slots: {} })
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  const app = Vue.createSSRApp({ render: () => Vue.h(filho, props) })
  app.config.warnHandler = (m) => { throw new Error(`o Vue reclamou: ${m}`) }
  app.component('PlataformaSimbolo', SIMBOLO)
  app.component('Button', { props: ['disabled'], setup: (p, { slots }) => () => Vue.h('button', { disabled: p.disabled }, slots.default?.()) })
  return semComentarios(await renderToString(app))
}

const H = requerer('~/components/AtendimentoEmailChamado.vue')
const BASE = { conversa_id: 'c1', protocolo: 'US-26-0901', protocolos: ['US-26-0901'], status: 'aberto', status_rotulo: 'Aberto', alertas: [] }

async function principal() {
  // As funções puras: o nº da plataforma primeiro; o símbolo só com ele.
  {
    assert.equal(H.frasePedidoSugerido({ pedido_citado: null, pedido_sugerido: null }), '')
    assert.deepEqual(H.pedidosAchados({ pedido_citado: null, pedido_sugerido: null }), [])
    const nao = { pedido_citado: '777', pedido_sugerido: { numero: '777', achado: false, pedidos: [] } }
    assert.equal(H.frasePedidoSugerido(nao), 'Pedido citado no formulário: 777 (não achado)')
    assert.deepEqual(H.pedidosAchados(nao), [])
    const c = {
      pedido_citado: '777',
      pedido_sugerido: {
        numero: '777', achado: true,
        pedidos: [
          { numero_bling: '55001', numero_loja: '2612170SHP01', data: null, confere: true, plataforma: 'shopee' },
          { numero_bling: '55002', numero_loja: null, data: null, confere: false, plataforma: 'ml' },
          { numero_bling: '55003', numero_loja: '2612170X03', data: null, confere: null, plataforma: null },
        ],
      },
    }
    assert.deepEqual(H.pedidosAchados(c), [
      { numero: '2612170SHP01', plataforma: 'shopee', conferencia: 'o nome confere' },
      { numero: '55002', plataforma: null, conferencia: 'OUTRO nome: confira antes de ligar' },
      { numero: '2612170X03', plataforma: null, conferencia: 'sem nome para conferir' },
    ], 'sem o nº da plataforma: o nº de hoje e nenhum símbolo')
    assert.equal(
      H.frasePedidoSugerido(c),
      'Pedido citado no formulário: 777 — achado: 2612170SHP01 (o nome confere); 55002 (OUTRO nome: confira antes de ligar); 2612170X03 (sem nome para conferir). Só sugestão: nada foi ligado.',
    )
    // O pedido dividido (o mesmo nº da plataforma em dois do sistema, o mesmo nome): uma vez só;
    // com nomes diferentes, os dois avisos ficam.
    const dividido = { pedido_citado: '2612170SHP01', pedido_sugerido: { numero: '2612170SHP01', achado: true, pedidos: [
      { numero_bling: '55001', numero_loja: '2612170SHP01', data: null, confere: true, plataforma: 'shopee' },
      { numero_bling: '55004', numero_loja: '2612170SHP01', data: null, confere: true, plataforma: 'shopee' },
      { numero_bling: '55005', numero_loja: '2612170SHP01', data: null, confere: false, plataforma: 'shopee' },
    ] } }
    assert.deepEqual(H.pedidosAchados(dividido).map((p) => p.conferencia), ['o nome confere', 'OUTRO nome: confira antes de ligar'])
    // Servidor antigo (sem `plataforma`): sem símbolo, nada quebra.
    const velho = { pedido_citado: '777', pedido_sugerido: { numero: '777', achado: true, pedidos: [{ numero_bling: '55001', numero_loja: '777', data: null, confere: true }] } }
    assert.deepEqual(H.pedidosAchados(velho), [{ numero: '777', plataforma: null, conferencia: 'o nome confere' }])
  }

  // Na tela: o símbolo antes do nº da plataforma; o nº do Bling não aparece escrito.
  {
    const h = await htmlDo({
      ...BASE,
      pedido_citado: '777',
      pedido_sugerido: { numero: '777', achado: true, pedidos: [
        { numero_bling: '55001', numero_loja: '2612170SHP01', data: null, confere: true, plataforma: 'shopee' },
        { numero_bling: '55002', numero_loja: null, data: null, confere: false, plataforma: 'ml' },
      ] },
    })
    const linha = (h.match(/<div[^>]*data-email-pedido-sugerido[^>]*>([\s\S]*?)<\/div>/) || [])[1] || ''
    assert.match(linha, /data-email-pedido-achado><i data-simbolo="shopee"><\/i><span class="font-mono text-foreground">2612170SHP01<\/span><\/span>/)
    assert.match(linha, /data-email-pedido-achado><span class="font-mono text-foreground">55002<\/span><\/span>/, 'sem o nº da plataforma: sem símbolo')
    assert.equal(texto(linha), 'Pedido citado no formulário: 777 — achado: 2612170SHP01 (o nome confere); 55002 (OUTRO nome: confira antes de ligar). Só sugestão: nada foi ligado.')
    assert.doesNotMatch(texto(h), /Bling|55001/, 'nada do Bling escrito')
  }
  {
    const h = await htmlDo({ ...BASE, pedido_citado: '888', pedido_sugerido: { numero: '888', achado: false, pedidos: [] } })
    assert.match(h, /data-email-pedido-sugerido[^>]*>Pedido citado no formulário: 888 \(não achado\)<\/div>/)
    assert.doesNotMatch(h, /data-simbolo|Bling/)
  }
  {
    const h = await htmlDo({ ...BASE, pedido_citado: null, pedido_sugerido: null })
    assert.doesNotMatch(h, /data-email-pedido-sugerido/)
  }

  // O tipo do cartão aceita a `plataforma`; o servidor manda (pela loja de cada pedido).
  assert.match(ler('../components/AtendimentoEmailCartao.vue'), /plataforma\?: string \| null/)
  const srv = fs.readFileSync(path.resolve(__dirname, '../../api/app/services/mail_atendimento/chamados.py'), 'utf8')
  assert.match(srv, /pedido\["plataforma"\] = plataformas\.get\(chave\)/)
  // O título do aviso de pedido citado sem a palavra Bling (Cadastros › Contas).
  assert.match(ler('../components/AtendimentoEmailCartao.vue'), /o pedido é procurado só no sistema de pedidos \(ligue em Cadastros › Contas\)/)

  console.log('ok: atendimento-email-pedido-citado (frase, símbolo e servidor)')
}

principal().catch((e) => { console.error(e); process.exit(1) })
