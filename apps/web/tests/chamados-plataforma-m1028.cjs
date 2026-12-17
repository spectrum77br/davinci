// Run from apps/web: node tests/chamados-plataforma-m1028.cjs
// M-1028 (Prévia 180, parte 3/7, 17/12/2026): o Bling está saindo do sistema. Na Chamados, o pedido
// aparece pelo nº NA PLATAFORMA com o símbolo da plataforma (PlataformaSimbolo, com o CÓDIGO já
// normalizado) no lugar do nº do Bling; sem o nº da plataforma, o nº de hoje, sem a palavra Bling.
// As chaves (POST, rotas) seguem pelo nº do Bling. O que estas travas protegem:
//  (1) + Incluir: a coluna Pedido = símbolo + nº da plataforma (saem a do Bling e a Plataforma em
//      maiúsculas; colspan 6); sem o nº da plataforma, o nº de hoje sem símbolo; o POST manda os
//      dois; o 404 com letra no número grava em pedido_marketplace (com só dígitos, no do Bling);
//  (2) a busca do + Incluir pede o nº do pedido na plataforma;
//  (3) o aviso "Chamado registrado": "Pedido Shopee 2612162AWPSD54" (sem ele, "Pedido 314711");
//  (4) o título do histórico (Msgs): "Chamado … · [símbolo] 261203UHR6P8MS" (saem "pedido 312018" e
//      "SHOPEE"); sem o nº da plataforma, como hoje;
//  (5) os balões da Observação: título com o nº da plataforma e a plataforma pelo código; o
//      ObservacaoPopover desenha o símbolo antes do nº;
//  (6) Encerrar: "Encerrar chamado · [símbolo] 261203UHR6P8MS"; sem ele, "· pedido 312018";
//  (7) Reabrir: "Reabrir o chamado do pedido Shopee 2612162AWPSD54?"; sem ele, como hoje.
// Monta o ChamadosPainel.vue e o ObservacaoPopover.vue DE VERDADE (jsdom), com um servidor dublê.
// Só números de pedido de exemplo; nenhum dado de cliente.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/chamados' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const casca = { setup: (_p, { slots }) => () => Vue.h('div', slots.default?.()) }
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return new Proxy({}, { get: () => casca })
  if (nome === 'vue') return Vue
  if (nome.endsWith('.css')) return {}
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}

let G = null
const AUTO = {
  ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
  onBeforeUnmount: Vue.onBeforeUnmount, onMounted: Vue.onMounted,
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useToasts: () => ({
    push: (t) => G.toasts.push(t), success: (t, l) => G.toasts.push({ kind: 'success', title: t, lines: l }),
    error: (t, l) => G.toasts.push({ kind: 'error', title: t, lines: l }), warning() {}, info() {},
  }),
  useAuthStore: () => ({ user: G.user }),
  useCan: (r, a) => Vue.computed(() => G.user?.role === 'admin' || G.user?.permissions?.[r]?.[a] === true),
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ replace: async () => {} }),
}
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return { comp: mod.exports.default, fonte }
}
const { comp: Painel, fonte: fontePainel } = componente('../components/ChamadosPainel.vue')
const { comp: Conversa } = componente('../components/ChamadoConversa.vue')
const { comp: Observacao, fonte: fonteObservacao } = componente('../components/ObservacaoPopover.vue')

// O símbolo: guarda o código e o tamanho que a tela mandou (o de verdade lê o cadastro).
const Simbolo = { props: ['plataforma', 'tamanho', 'decorativo'], setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma, 'data-tamanho': p.tamanho, 'data-decorativo': p.decorativo ? 'sim' : null }) }
// O balão da Observação: guarda o título e a plataforma que o painel passou.
const ObservacaoDuble = { props: ['modelValue', 'disabled', 'placeholder', 'titulo', 'plataforma'], setup: (p) => () => Vue.h('div', { 'data-observacao': '', 'data-titulo': p.titulo, 'data-plataforma': p.plataforma ?? '' }) }
const nada = { render: () => null }
const STUBS = {
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  NuxtLink: { props: ['to'], setup: (_p, { slots, attrs }) => () => Vue.h('a', attrs, slots.default?.()) },
  ChamadoServidor: nada, ChamadosIa: nada, InformarThreemaModal: nada, AtendimentoIconePlataforma: nada,
  LayoutColunasMenu: nada, SelecaoLoteBarra: nada, SelecaoLoteCaixa: nada, SelecaoLoteResultado: nada,
  ChamadoConversa: Conversa, ObservacaoPopover: ObservacaoDuble, PlataformaSimbolo: Simbolo,
}

function linhaChamado(id, o) {
  return {
    id, data: '2026-12-09', pedido_bling: null, pedido_marketplace: null, plataforma: 'shopee', conta: 'kfa',
    produto: 'produto de teste', sku: 'zz-teste', status_bling: 'Problemas', status_bling_atual: 'Problemas',
    origem: 'devolucao', origem_ref: null, chamado: null, chamado_url: null, canal: 'manual', chamado_de_tela: false,
    leitura_robo_at: null, alterar_status_bling: null, valor_recuperado: null, auto_ligada: false, auto_dias: null,
    auto_mensagem: null, auto_ultimo_envio_at: null, auto_proximo_envio_at: null, resolvido: false, resolvido_at: null,
    observacao: 'nota de teste', created_at: '2026-12-09T12:00:00Z', updated_at: '2026-12-09T12:00:00Z', mensagens_total: 1,
    ultima_mensagem_at: null, status_plataforma: null, status_plataforma_at: null, status_aba: 'analise_humano',
    status_aba_at: null, ultima_resposta_at: null, ultima_resposta_direcao: null, ultima_resposta_autor: null, anexos_auto: [],
    revisao_estado: 'falta', revisao_ate: null, revisao_motivo: null, revisao_por_nome: null,
    ...o,
  }
}
const LOOKUP = {
  314711: { data: '2026-12-16', pedido_bling: '314711', pedido_marketplace: '2612162AWPSD54', plataforma: 'shopee', conta: 'oliveira', produto: 'produto de teste', sku: 'a3005', status_bling: 'Em aberto' },
  '2612162AWPSD54': { data: '2026-12-16', pedido_bling: '314711', pedido_marketplace: '2612162AWPSD54', plataforma: 'shopee', conta: 'oliveira', produto: 'produto de teste', sku: 'a3005', status_bling: 'Em aberto' },
  313000: { data: '2026-12-16', pedido_bling: '313000', pedido_marketplace: null, plataforma: 'Mercado Livre', conta: 'forpaper', produto: 'produto de teste', sku: 'a3005', status_bling: 'Em aberto' },
}

function mundo(user) {
  const w = {
    user,
    toasts: [],
    chamadas: [],
    chamados: [
      // o exemplo da prévia: chamado 2612090DEN4XHYN, pedido 261203UHR6P8MS (Shopee KFA) = Bling 312018
      linhaChamado('c1', { pedido_bling: '312018', pedido_marketplace: '261203UHR6P8MS', chamado: '2612090DEN4XHYN' }),
      linhaChamado('c2', { pedido_bling: '312019', chamado: 'P2', plataforma: 'mercado livre', conta: 'forpaper' }),
      linhaChamado('c3', { pedido_bling: '312020', pedido_marketplace: '2000020120163466', chamado: 'P3', plataforma: 'Mercado Livre', resolvido: true, status_aba: 'encerrado' }),
    ],
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    if (url.startsWith('/api/chamados?')) {
      return { items: w.chamados, total: w.chamados.length, limit: 100, offset: 0, plataformas: ['shopee', 'ml'], plataforma_totais: {}, contas: [], pode_encerrar: true }
    }
    if (url === '/api/chamados/situacoes') return { nomes: ['Em aberto', 'Problemas', 'Resolvido'] }
    if (url === '/api/chamados/dias') throw recusa(404, 'not_found')
    if (url.startsWith('/api/chamados/pedido-lookup?')) {
      const pedido = new URLSearchParams(url.split('?')[1]).get('pedido')
      if (LOOKUP[pedido]) return LOOKUP[pedido]
      throw recusa(404, { code: 'pedido_nao_encontrado' })
    }
    if (url === '/api/chamados' && metodo === 'POST') {
      const b = opts.body
      return linhaChamado('novo', { pedido_bling: b.pedido_bling, pedido_marketplace: b.pedido_marketplace, plataforma: b.plataforma, conta: b.conta })
    }
    if (/^\/api\/chamados\/[^/]+\/mensagens$/.test(url)) return []
    if (/^\/api\/chamados\/[^/]+\/emails$/.test(url)) return { total: 0, ocultos: 0, itens: [] }
    if (/^\/api\/chamados\/[^/]+\/resolver$/.test(url) && metodo === 'POST') {
      const id = url.split('/')[3]
      const c = w.chamados.find((x) => x.id === id)
      return { ...c, resolvido: opts.body.resolvido }
    }
    if (url.startsWith('/api/chamados/ia/decisoes')) throw recusa(404, 'sem decisão')
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
// O texto com o símbolo marcado: "[shopee] 2612162AWPSD54".
function comSimbolo(no) {
  const copia = no.cloneNode(true)
  for (const i of copia.querySelectorAll('[data-simbolo]')) i.replaceWith(document.createTextNode(` [${i.dataset.simbolo}] `))
  return texto(copia)
}

async function montar(w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Painel) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  return { el, $, clicar, digitar, linha: (id) => $(`#chamado-${id}`), fechar: () => { app.unmount(); el.remove() } }
}

const ADMIN = { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} }

;(async () => {
  // nenhum texto de tela com "Bling" nos pedaços que a M-1028 trocou
  assert.doesNotMatch(fontePainel, /Pedido Marketplace</, 'a coluna "Pedido Marketplace" virou "Pedido"')
  assert.doesNotMatch(fontePainel, /nº do pedido ou do marketplace/)

  // (1) (2) (3) + Incluir com o nº da plataforma
  {
    const w = mundo(ADMIN)
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    const busca = t.$('[data-incluir] input')
    assert.equal(busca.getAttribute('placeholder'), 'nº do pedido na plataforma (ex.: 2612162AWPSD54)')
    await t.digitar(busca, '2612162AWPSD54')
    await t.clicar([...t.el.querySelectorAll('[data-incluir] button')].find((b) => texto(b) === 'buscar'))
    const tabela = t.$('[data-incluir] table')
    assert.ok(tabela, 'a linha do pedido apareceu')
    assert.equal(tabela.querySelector('thead tr th').getAttribute('colspan'), '6', 'Identificação: 8 → 6 colunas')
    const titulos = [...tabela.querySelectorAll('thead tr:last-child th')].map(texto)
    assert.deepEqual(titulos.slice(0, 6), ['Data', 'Pedido', 'Produto', 'SKU', 'Conta', 'Situação do pedido'], 'saem "Pedido Marketplace" e "Plataforma"')
    assert.equal(tabela.querySelectorAll('tbody tr:first-child td').length, titulos.length, 'células = colunas')
    const celula = tabela.querySelector('[data-incluir-pedido]')
    assert.equal(comSimbolo(celula), '[shopee] 2612162AWPSD54', 'símbolo + nº da plataforma')
    assert.equal(celula.querySelector('[data-simbolo]').dataset.tamanho, '14')
    assert.doesNotMatch(texto(tabela), /314711/, 'o nº do Bling saiu da linha')
    assert.doesNotMatch(texto(tabela), /SHOPEE/, 'a plataforma em maiúsculas saiu')
    tabela.querySelector('select[data-campo="origem-incluir"]').value = 'devolucao'
    tabela.querySelector('select[data-campo="origem-incluir"]').dispatchEvent(new window.Event('change'))
    await esperar()
    await t.clicar([...tabela.querySelectorAll('button')].find((b) => texto(b) === 'adicionar'))
    const post = w.chamadas.find(([m, u]) => m === 'POST' && u === '/api/chamados')
    assert.ok(post, 'o POST saiu')
    assert.equal(post[2].pedido_bling, '314711', 'o POST continua mandando o nº do Bling')
    assert.equal(post[2].pedido_marketplace, '2612162AWPSD54')
    assert.deepEqual(w.toasts.at(-1), { kind: 'success', title: 'Chamado registrado', lines: 'Pedido Shopee 2612162AWPSD54' })
    t.fechar()
  }

  // (1) (3) sem o nº da plataforma: o nº de hoje, sem símbolo, e "Pedido 313000"
  {
    const w = mundo(ADMIN)
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    await t.digitar(t.$('[data-incluir] input'), '313000')
    await t.clicar([...t.el.querySelectorAll('[data-incluir] button')].find((b) => texto(b) === 'buscar'))
    const celula = t.$('[data-incluir-pedido]')
    assert.equal(comSimbolo(celula), '313000')
    assert.equal(celula.querySelector('[data-simbolo]'), null, 'sem símbolo')
    const origem = t.$('select[data-campo="origem-incluir"]')
    origem.value = 'devolucao'
    origem.dispatchEvent(new window.Event('change'))
    await esperar()
    await t.clicar([...t.el.querySelectorAll('[data-incluir] button')].find((b) => texto(b) === 'adicionar'))
    assert.equal(w.toasts.at(-1).lines, 'Pedido 313000')
    t.fechar()
  }

  // (1) 404: com letra vai para o nº da plataforma; só dígitos, para o do Bling (como hoje)
  for (const [digitado, esperado] of [
    ['2612099ZZTEST1', { pedido_bling: null, pedido_marketplace: '2612099ZZTEST1' }],
    ['399999', { pedido_bling: '399999', pedido_marketplace: null }],
  ]) {
    const w = mundo(ADMIN)
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    await t.digitar(t.$('[data-incluir] input'), digitado)
    await t.clicar([...t.el.querySelectorAll('[data-incluir] button')].find((b) => texto(b) === 'buscar'))
    assert.match(texto(t.$('[data-incluir]')), /pedido não encontrado no DaVinci/)
    assert.equal(comSimbolo(t.$('[data-incluir-pedido]')), digitado, 'o número digitado aparece')
    const origem = t.$('select[data-campo="origem-incluir"]')
    origem.value = 'devolucao'
    origem.dispatchEvent(new window.Event('change'))
    await esperar()
    await t.clicar([...t.el.querySelectorAll('[data-incluir] button')].find((b) => texto(b) === 'adicionar'))
    const post = w.chamadas.find(([m, u]) => m === 'POST' && u === '/api/chamados')
    assert.equal(post[2].pedido_bling, esperado.pedido_bling, `${digitado}: pedido_bling`)
    assert.equal(post[2].pedido_marketplace, esperado.pedido_marketplace, `${digitado}: pedido_marketplace`)
    assert.equal(w.toasts.at(-1).lines, `Pedido ${digitado}`)
    t.fechar()
  }

  // (4) (5) histórico (Msgs) e Observação; (6) Encerrar
  {
    const w = mundo(ADMIN)
    const t = await montar(w)
    await t.clicar(t.linha('c1').querySelector('[data-acao="msgs"]'))
    const titulo = document.querySelector('[data-titulo-historico]')
    assert.equal(comSimbolo(titulo), 'Chamado 2612090DEN4XHYN · [shopee] 261203UHR6P8MS')
    assert.doesNotMatch(texto(titulo), /312018|SHOPEE|pedido/, 'saem "pedido 312018" e "SHOPEE"')
    const obs = document.querySelector('[data-observacao]')
    assert.equal(obs.dataset.titulo, 'Observação · 261203UHR6P8MS')
    assert.equal(obs.dataset.plataforma, 'shopee')
    t.fechar()
  }
  {
    const w = mundo(ADMIN)
    const t = await montar(w)
    await t.clicar(t.linha('c2').querySelector('[data-acao="msgs"]'))
    assert.equal(comSimbolo(document.querySelector('[data-titulo-historico]')), 'Chamado P2 · pedido 312019', 'sem o nº da plataforma: como hoje')
    const obs = document.querySelector('[data-observacao]')
    assert.equal(obs.dataset.titulo, 'Observação · 312019')
    assert.equal(obs.dataset.plataforma, '', 'sem símbolo')
    t.fechar()
  }
  {
    const w = mundo(ADMIN)
    const t = await montar(w)
    await t.clicar(t.linha('c1').querySelector('td[data-coluna="conta"]'))
    await t.clicar('[data-acao="encerrar"]')
    assert.equal(comSimbolo(document.querySelector('[data-titulo-encerrar]')), 'Encerrar chamado · [shopee] 261203UHR6P8MS')
    t.fechar()
  }
  {
    const w = mundo(ADMIN)
    const t = await montar(w)
    await t.clicar(t.linha('c2').querySelector('td[data-coluna="conta"]'))
    await t.clicar('[data-acao="encerrar"]')
    assert.equal(comSimbolo(document.querySelector('[data-titulo-encerrar]')), 'Encerrar chamado · pedido 312019')
    t.fechar()
  }

  // (7) Reabrir: o confirm com o Nome da plataforma (código normalizado: 'Mercado Livre' → ML)
  {
    const w = mundo(ADMIN)
    const t = await montar(w)
    const perguntas = []
    globalThis.confirm = window.confirm = (q) => { perguntas.push(q); return false }
    await t.clicar('[data-status="encerrado"]') // Status ▾: marcar Encerrado
    await t.clicar(t.linha('c3').querySelector('td[data-coluna="conta"]'))
    await t.clicar('[data-acao="reabrir"]')
    assert.deepEqual(perguntas, ['Reabrir o chamado do pedido ML 2000020120163466?'])
    w.chamados[2] = { ...w.chamados[2], pedido_marketplace: null }
    t.fechar()
    const t2 = await montar(w)
    await t2.clicar('[data-status="encerrado"]')
    await t2.clicar(t2.linha('c3').querySelector('td[data-coluna="conta"]'))
    await t2.clicar('[data-acao="reabrir"]')
    assert.equal(perguntas.at(-1), 'Reabrir o chamado do pedido 312020?', 'sem o nº da plataforma: como hoje')
    t2.fechar()
  }

  // (5) o ObservacaoPopover de verdade: o símbolo antes do nº; sem plataforma, o título de sempre
  {
    assert.match(fonteObservacao, /plataforma\?: string/)
    const montarObs = async (props) => {
      const el = document.createElement('div')
      document.body.appendChild(el)
      const app = Vue.createApp({ render: () => Vue.h(Observacao, { modelValue: 'nota', ...props }) })
      app.config.warnHandler = () => {}
      app.component('PlataformaSimbolo', Simbolo)
      app.mount(el)
      await esperar()
      return { el, fechar: () => { app.unmount(); el.remove() } }
    }
    let o = await montarObs({ titulo: 'Observação · 2612162AWPSD54', plataforma: 'shopee' })
    const tit = o.el.querySelector('[data-titulo-observacao]')
    assert.equal(comSimbolo(tit), 'Observação · [shopee] 2612162AWPSD54')
    assert.equal(tit.querySelector('[data-simbolo]').dataset.tamanho, '13')
    o.fechar()
    o = await montarObs({ titulo: 'Observação · 312019' })
    assert.equal(o.el.querySelector('[data-titulo-observacao]'), null)
    assert.equal(texto(o.el.querySelector('div.mb-1')), 'Observação · 312019')
    assert.equal(o.el.querySelector('[data-simbolo]'), null)
    o.fechar()
    o = await montarObs({ titulo: 'Observação', plataforma: '' })
    assert.equal(texto(o.el.querySelector('div.mb-1')), 'Observação', 'o padrão de sempre')
    o.fechar()
  }

  console.log('chamados-plataforma-m1028: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
