// Run from apps/web: node tests/chamados-plataforma-m1029.cjs
// M-1029 (Prévia 180, parte 4/7, 17/12/2026): o Bling está saindo do sistema. Com o nº do pedido na
// plataforma (o servidor manda desde a M-1026), o pedido aparece como símbolo da plataforma
// (PlataformaSimbolo, com o CÓDIGO) + esse nº; sem ele, o nº de hoje. O que estas travas protegem:
//  (2) IA de Chamado: 2ª célula = símbolo + nº da plataforma ↗, o link pela busca desse nº; a linha
//      de baixo (plataforma · conta) como hoje; sem o nº da plataforma, "314711 ↗" como hoje;
//  (3) Gerente › Casos: coluna Pedido = símbolo + nº da plataforma ↗, /chamados?search=esse nº; a
//      coluna Plataforma como hoje; sem nenhum nº, "sem pedido";
//  (4) painel Conversa: "Conversa · [símbolo] nº da plataforma", com o código que o painel já
//      normalizou ('Mercado Livre' → ml); sem o nº da plataforma, o nº de hoje, sem símbolo.
// (1) a janela do excluir em lote está em tests/chamados-selecao-lote.cjs (título, subtítulo,
//     "Sem pedido no sistema" e o nome nas recusas). Só dados de exemplo (nº de pedido).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/chamados' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
window.HTMLElement.prototype.scrollIntoView = function () {}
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
  useToasts: () => ({ push() {}, success() {}, error() {}, warning() {}, info() {} }),
  useAuthStore: () => ({ user: G.user }),
  useCan: () => Vue.computed(() => true),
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
const { comp: Ia } = componente('../components/ChamadosIa.vue')
const { comp: Casos } = componente('../components/GerenteChamadosCasos.vue')
const { comp: Painel } = componente('../components/ChamadosPainel.vue')
const { comp: Conversa } = componente('../components/ChamadoConversa.vue')

const Simbolo = { props: ['plataforma', 'tamanho', 'decorativo'], setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma, 'data-tamanho': p.tamanho, 'data-decorativo': p.decorativo ? 'sim' : null }) }
const nada = { render: () => null }
const STUBS = {
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  NuxtLink: { props: ['to'], setup: (pr, { slots, attrs }) => () => Vue.h('a', { ...attrs, 'data-para': JSON.stringify(pr.to) }, slots.default?.()) },
  StatCard: nada, SelecaoLoteBarra: nada, SelecaoLoteCaixa: nada, SelecaoLoteResultado: nada,
  ChamadoServidor: nada, ChamadosIa: nada, InformarThreemaModal: nada, AtendimentoIconePlataforma: nada,
  LayoutColunasMenu: nada, ObservacaoPopover: nada, ChamadoConversa: Conversa, PlataformaSimbolo: Simbolo,
}

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
function comSimbolo(no) {
  const copia = no.cloneNode(true)
  for (const i of copia.querySelectorAll('[data-simbolo]')) i.replaceWith(document.createTextNode(` [${i.dataset.simbolo}] `))
  return texto(copia)
}
async function montar(comp, api, props = {}) {
  G = { api, user: { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} } }
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp, props) }) })
  app.config.warnHandler = (msg) => { if (/Failed to resolve component: PlataformaSimbolo/.test(msg)) throw new Error(`aviso do Vue: ${msg}`) }
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  return { el, $: (s) => el.querySelector(s), $$: (s) => [...el.querySelectorAll(s)], fechar: () => { app.unmount(); el.remove() } }
}
const recusa = (status) => Object.assign(new Error(String(status)), { statusCode: status, status })

;(async () => {
  // (2) IA de Chamado: os exemplos da prévia (313720 → ML 2000020120163466; 310066 → TikTok
  //     587325560136434689) e um sem o nº da plataforma
  {
    const decisao = (id, o) => ({ mensagem_id: id, chamado_id: `c-${id}`, quando: '2026-12-16T12:00:00Z', texto: 'Análise da IA de Chamado [esperar]: esperar', avaliacao: null, ...o })
    const decisoes = [
      decisao('m1', { pedido_bling: '313720', pedido_marketplace: '2000020120163466', plataforma: 'ml', conta: 'forpaper' }),
      decisao('m2', { pedido_bling: '310066', pedido_marketplace: '587325560136434689', plataforma: 'TikTok', conta: 'atv' }),
      decisao('m3', { pedido_bling: '314711', pedido_marketplace: null, plataforma: 'shopee', conta: 'oliveira' }),
      decisao('m4', { pedido_bling: '299959', pedido_marketplace: '2000015257260637', plataforma: 'Mercado Livre', conta: 'marquezini' }),
      decisao('m5', { pedido_bling: null, pedido_marketplace: null, plataforma: 'shopee', conta: 'kfa' }),
    ]
    const api = async (url) => {
      if (url === '/api/chamados/ia') return { nome: 'IA de Chamado', ligada: true, exclusivo: true, ultima_passada: null, esperando: 0, regras: [], decisoes }
      throw recusa(404)
    }
    const t = await montar(Ia, api, { canEdit: true })
    const links = t.$$('[data-pedido-decisao]')
    assert.equal(links.length, 4, 'a decisão sem nenhum número fica sem link')
    assert.deepEqual(links.map(comSimbolo), [
      '[ml] 2000020120163466',
      '[tiktok] 587325560136434689',
      '314711',
      '[ml] 2000015257260637',
    ])
    assert.deepEqual(links.map((a) => a.getAttribute('href')), [
      '/chamados?search=2000020120163466',
      '/chamados?search=587325560136434689',
      '/chamados?search=314711',
      '/chamados?search=2000015257260637',
    ])
    assert.equal(links[0].querySelector('[data-simbolo]').dataset.tamanho, '13')
    assert.equal(links[0].getAttribute('target'), '_blank', 'abre em outra aba como hoje')
    // a linha de baixo, como hoje (plataforma · conta)
    assert.deepEqual(links.map((a) => texto(a.nextElementSibling)), ['Mercado Livre · forpaper', 'TikTok · atv', 'Shopee · oliveira', 'Mercado Livre · marquezini'])
    assert.doesNotMatch(texto(t.el), /313720|310066|299959|Bling/, 'o nº do Bling saiu onde há o da plataforma')
    t.fechar()
  }

  // (3) Gerente › Casos: 303842 → TikTok 586590183815283973; 299959 → ML 2000015257260637
  {
    const caso = (pedido, o) => ({
      chamado_id: `id-${pedido}`, pedido_bling: pedido, plataforma: 'shopee', conta: 'loja-a', origem: 'devolucao', resolvido: false,
      aberto_em: '2026-12-01T12:00:00Z', valor_sugerido: null, valor_recuperado: null, gerente: 'Gerente de Chamados', ficha: 'ESPERE',
      trava: null, faria: `faria ${pedido}`, texto: null, prova: null, por_onde: null, diferente: null, se_nao: null,
      proxima_olhada: null, atualizada_em: '2026-12-14T23:00:00Z', ...o,
    })
    const resposta = {
      propostas: [
        caso('303842', { pedido_marketplace: '586590183815283973', plataforma: 'tiktok', conta: 'atv' }),
        caso('299959', { pedido_marketplace: '2000015257260637', plataforma: 'ml', conta: 'marquezini' }),
        caso('312000', { pedido_marketplace: null }),
        caso(null, { pedido_marketplace: null, chamado_id: 'id-vazio' }),
      ],
      abertos: 4, sem_proposta: 0,
    }
    const t = await montar(Casos, async () => resposta)
    const celulas = t.$$('tr[data-caso] td:nth-child(2)')
    assert.deepEqual(celulas.map(comSimbolo), ['[tiktok] 586590183815283973', '[ml] 2000015257260637', '312000', 'sem pedido'])
    const links = t.$$('[data-pedido-caso]')
    assert.deepEqual(links.map((a) => JSON.parse(a.dataset.para).query.search), ['586590183815283973', '2000015257260637', '312000'])
    assert.ok(links.every((a) => JSON.parse(a.dataset.para).path === '/chamados'))
    // a coluna Plataforma como hoje
    assert.deepEqual(t.$$('tr[data-caso] td:nth-child(3)').map(texto), ['TikTok', 'Mercado Livre', 'Shopee', 'Shopee'])
    t.fechar()
  }

  // (4) painel Conversa: o painel passa o código ('Mercado Livre' → ml); sem o nº da plataforma,
  //     o nº de hoje sem símbolo
  {
    const linha = (id, o) => ({
      id, data: '2026-12-09', pedido_bling: null, pedido_marketplace: null, plataforma: 'shopee', conta: 'kfa',
      produto: 'produto de teste', sku: 'zz', status_bling: 'Problemas', status_bling_atual: 'Problemas', origem: 'devolucao',
      origem_ref: null, chamado: null, chamado_url: null, canal: 'manual', chamado_de_tela: false, resolvido: false,
      observacao: null, created_at: '2026-12-09T12:00:00Z', updated_at: '2026-12-09T12:00:00Z', mensagens_total: 0,
      status_aba: 'analise_humano', anexos_auto: [], revisao_estado: 'falta', ...o,
    })
    const itens = [
      linha('c1', { pedido_bling: '312018', pedido_marketplace: '261203UHR6P8MS', chamado: '2612090DEN4XHYN' }),
      linha('c2', { pedido_bling: '313720', pedido_marketplace: '2000020120163466', plataforma: 'Mercado Livre', conta: 'forpaper' }),
      linha('c3', { pedido_bling: '312019' }),
    ]
    const api = async (url) => {
      if (url.startsWith('/api/chamados?')) return { items: itens, total: itens.length, limit: 100, offset: 0, plataformas: [], plataforma_totais: {}, contas: [], pode_encerrar: true }
      if (url === '/api/chamados/situacoes') return { nomes: [] }
      if (/\/mensagens$/.test(url)) return []
      throw recusa(404)
    }
    const t = await montar(Painel, api)
    const abrir = async (id) => {
      t.$(`#chamado-${id} td[data-coluna="conta"]`).click()
      await esperar()
      return t.$('[data-titulo-conversa]')
    }
    let titulo = await abrir('c1')
    assert.equal(comSimbolo(titulo), 'Conversa · [shopee] 261203UHR6P8MS')
    assert.equal(titulo.querySelector('[data-simbolo]').dataset.tamanho, '14')
    titulo = await abrir('c2')
    assert.equal(comSimbolo(titulo), 'Conversa · [ml] 2000020120163466', 'o código já normalizado')
    titulo = await abrir('c3')
    assert.equal(comSimbolo(titulo), 'Conversa · 312019')
    assert.equal(titulo.querySelector('[data-simbolo]'), null, 'sem o nº da plataforma: sem símbolo')
    t.fechar()
  }

  console.log('chamados-plataforma-m1029: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
