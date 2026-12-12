// Run from apps/web: node tests/store-info-etiqueta-plataforma-m772.cjs
// M-772 (11/12/2026): Cadastros › Contas › coluna Etiqueta mostra o Nome de Cadastros › Plataformas
// da plataforma da etiqueta (NF › Cadastros › Etiqueta), pela mesma regra da sub-aba: o texto
// gravado vale pelo código, pelo Nome ou pelo apelido, sem diferenciar maiúsculas; o que não bate
// aparece como está gravado. A página de verdade (pages/store-info.vue, com o topo de Cadastros e o
// composables/usePlataformas.ts de verdade) num DOM do jsdom, com um DUBLÊ do servidor: só dados
// FALSOS, nenhuma rede. O cadastro de mentira tem uma plataforma nova (KaBuM) e duas renomeadas
// (Site → "Loja Virtual", Magalu → "Magazine Luiza"). Confere:
//  - a célula (tabela) e o cartão (celular) com o Nome; sem etiqueta, "—";
//  - o seletor da célula (administrador) com os mesmos nomes e o PATCH de sempre (o id da etiqueta);
//  - sem o cadastro (a leitura falhou): as 11 de reserva ("site" volta a ser "Site").
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const REL = 'pages/store-info.vue'
const { descriptor, errors } = parse(ler(REL), { filename: REL })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'store-m772' })
const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'store-m772', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])

// ═══════════════════════════════════════════════ o cadastro de Plataformas de mentira
const CADASTRO = [
  ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magazine Luiza'], ['carrefour', 'Carrefour'],
  ['netshoes', 'Netshoes'], ['site', 'Loja Virtual'], ['kabum', 'KaBuM'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' }))
let cadastroFora = false
let leiturasCadastro = 0
const servirPlataformas = async (url) => {
  assert.equal(url, '/api/plataformas')
  leiturasCadastro++
  if (cadastroFora) return { ok: false, status: 503, json: async () => ({ detail: 'fora' }) }
  return { ok: true, status: 200, json: async () => structuredClone(CADASTRO) }
}
globalThis.fetch = servirPlataformas
globalThis.$fetch = async (url) => {
  const r = await servirPlataformas(url)
  if (!r.ok) throw new Error(String(r.status))
  return r.json()
}

// ═══════════════════════════════════════════════ os módulos (a peça de verdade)
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const reka = new Proxy({}, { get: (_, nome) => ({ inheritAttrs: false, setup: (_p, { slots }) => () => Vue.h(nome.replace(/[A-Z]/g, (l, i) => (i ? '-' : '') + l.toLowerCase()), slots.default?.()) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome === '~/lib/menuCelula') return { vMenuCelula: {} }
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
function componente(rel) {
  const { descriptor: d, errors: e } = parse(ler(rel), { filename: rel })
  assert.deepEqual(e, [])
  const s = compileScript(d, { id: rel, inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content))(requerer, mod, mod.exports)
  return mod.exports.default
}
const PECA = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((n) => [n, componente(`components/${n}.vue`)]))

// ═══════════════════════════════════════════════ dados falsos e o dublê do servidor
const conta = (id, platform, nf_etiqueta_id) => ({
  id, platform, account_name: id, user_id: null, departments: ['celular'], has_password: false, has_pricing: true, has_integration: false,
  integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id,
  nf_impressao_id: null, nf_impressao_extra_ids: [], etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null,
  uf_restrictions: null, excecoes: null, restricao_centros: null, commercial_team: 1, flex_tag: null, cpf_name: null, server: null, cnpj: null,
  email: null, phone: null, shipping_address: null, return_address: null, observation: null, bling_store_id: null, upseseller: null,
  archived_at: null, sort_order: 0,
})
// As etiquetas como estão gravadas (texto livre de antes e códigos), na ordem do servidor.
const ETIQUETAS = [
  { id: 'etq-ml', plataforma: 'Mercado Livre' }, // o apelido
  { id: 'etq-amz', plataforma: 'amazon' }, // o código
  { id: 'etq-site', plataforma: 'site' }, // o código (Nome renomeado)
  { id: 'etq-antiga', plataforma: 'Loja Antiga X' }, // não bate
  { id: 'etq-kabum', plataforma: 'kabum' }, // só no cadastro
  { id: 'etq-nome', plataforma: 'magazine luiza' }, // o Nome, em minúsculas
  { id: 'etq-shp', plataforma: 'SHOPEE' }, // o código em maiúsculas
].map((e) => ({ ...e, modo: null, ads_power: null, observacao: null, sort_order: 0 }))
const BASE = () => [
  conta('c-ml', 'ml', 'etq-ml'), conta('c-amz', 'amazon', 'etq-amz'), conta('c-site', 'site', 'etq-site'),
  conta('c-antiga', 'shopee', 'etq-antiga'), conta('c-sem', 'shopee', null), conta('c-kabum', 'site', 'etq-kabum'),
  conta('c-nome', 'magalu', 'etq-nome'), conta('c-shp', 'shopee', 'etq-shp'),
]
function dubleApi() {
  const banco = BASE()
  const calls = []
  const json = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)))
  const api = async (url, options = {}) => {
    const metodo = options.method ?? 'GET'
    const corpo = json(options.body)
    calls.push([metodo, url, corpo])
    if (metodo === 'PATCH') {
      const c = banco.find((x) => url === `/api/pricing/store-info/${x.id}`)
      return json(Object.assign(c, corpo))
    }
    if (url.startsWith('/api/pricing/store-info')) return structuredClone(banco.filter((c) => !c.archived_at))
    if (url === '/api/nf-cadastro/etiquetas') return structuredClone(ETIQUETAS)
    if (url === '/api/produto-cadastros/listas') return { tags_envio: ['.sp'] }
    return []
  }
  return { api, banco, calls }
}

// ═══════════════════════════════════════════════ a página no jsdom
const esperar = async () => { for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
async function montar() {
  const { api, banco, calls } = dubleApi()
  const armazenado = new Map()
  const localStorage = { getItem: (k) => (armazenado.has(k) ? armazenado.get(k) : null), setItem: (k, v) => { armazenado.set(k, String(v)) }, removeItem: (k) => { armazenado.delete(k) } }
  const auth = Vue.reactive({ user: { role: 'admin', status: 'active', permissions: { lojas_info: { view: true } } } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth,
    useApi: () => ({ api }),
    confirm: () => true, navigator: { clipboard: { writeText: async () => {} } }, localStorage,
  }
  const requireMock = (nome) => (nome === '~/composables/useOrdemColunas' ? pecaDaOrdem({ onMounted: Vue.onMounted, localStorage }) : requerer(nome))
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, mod, mod.exports, ...Object.values(globals))
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
  const comp = { ...mod.exports.default, render: t.exports.render }
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  registrarTopo(app, { user: auth.user, rota: '/store-info' })
  app.component('Button', { inheritAttrs: false, setup: (_p, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs }, slots.default?.()) })
  for (const [n, c] of Object.entries(PECA)) app.component(n, c)
  const info = console.info
  console.info = () => {}
  try { app.mount(el); await esperar() } finally { console.info = info }

  const texto = (no) => no.textContent.replace(/\s+/g, ' ').trim()
  // A célula da coluna Etiqueta (pelo índice do cabeçalho "Etiqueta" na tabela das contas).
  const indiceEtiqueta = () => {
    const linha = el.querySelector('tr[id^="store-row-"]')
    const tabela = linha.closest('table')
    return [...tabela.querySelectorAll('thead th')].findIndex((th) => texto(th) === 'Etiqueta')
  }
  const celula = (id) => el.querySelector(`#store-row-${id}`).children[indiceEtiqueta()]
  return { el, texto, celula, banco, calls, fechar: () => { app.unmount(); el.remove() } }
}

;(async () => {
  // ─────────────── a coluna Etiqueta pelo Nome do cadastro
  {
    const t = await montar()
    assert.ok(t.celula('c-ml'), 'a coluna Etiqueta está na tabela')
    const esperado = {
      'c-ml': 'ML', 'c-amz': 'Amazon', 'c-site': 'Loja Virtual', 'c-antiga': 'Loja Antiga X', 'c-sem': '—',
      'c-kabum': 'KaBuM', 'c-nome': 'Magazine Luiza', 'c-shp': 'Shopee',
    }
    for (const [id, nome] of Object.entries(esperado)) assert.equal(t.texto(t.celula(id)), nome, `${id}: ${nome}`)
    // O cartão (celular): "Etiqueta" com o mesmo nome.
    const cartoes = [...t.el.querySelectorAll('dt')].filter((d) => t.texto(d) === 'Etiqueta').map((d) => t.texto(d.nextElementSibling))
    assert.deepEqual([...cartoes].sort(), Object.values(esperado).sort(), 'o cartão mostra os mesmos nomes')

    // O seletor da célula (administrador): os mesmos nomes, na ordem do servidor; grava o id.
    t.celula('c-sem').click()
    await esperar()
    const sel = t.celula('c-sem').querySelector('select')
    assert.ok(sel, 'a célula abriu o seletor')
    assert.deepEqual([...sel.options].map((o) => [o.value, t.texto(o)]), [
      ['', '—'], ['etq-ml', 'ML'], ['etq-amz', 'Amazon'], ['etq-site', 'Loja Virtual'], ['etq-antiga', 'Loja Antiga X'],
      ['etq-kabum', 'KaBuM'], ['etq-nome', 'Magazine Luiza'], ['etq-shp', 'Shopee'],
    ])
    sel.value = 'etq-kabum'
    sel.dispatchEvent(new window.Event('change'))
    await esperar()
    const patches = t.calls.filter(([m]) => m === 'PATCH')
    assert.deepEqual(patches, [['PATCH', '/api/pricing/store-info/c-sem', { nf_etiqueta_id: 'etq-kabum' }]], 'o PATCH de sempre (o id da etiqueta)')
    assert.equal(t.texto(t.celula('c-sem')), 'KaBuM')
    // Nada gravado nas etiquetas (a Contas só lê o cadastro de Etiqueta).
    assert.ok(!t.calls.some(([m, u]) => m !== 'GET' && u.startsWith('/api/nf-cadastro')))
    t.fechar()
  }

  // ─────────────── sem o cadastro (a leitura falhou): as 11 de reserva
  {
    libs.delete('~/composables/usePlataformas') // a leitura é uma vez por carga da página
    cadastroFora = true
    const t = await montar()
    assert.equal(t.texto(t.celula('c-site')), 'Site', 'a reserva: site = Site')
    assert.equal(t.texto(t.celula('c-nome')), 'magazine luiza', 'fora da reserva: o texto gravado')
    assert.equal(t.texto(t.celula('c-kabum')), 'kabum', 'fora da reserva: o texto gravado')
    assert.equal(t.texto(t.celula('c-ml')), 'ML')
    assert.equal(t.texto(t.celula('c-antiga')), 'Loja Antiga X')
    assert.equal(t.calls.filter(([m]) => m !== 'GET').length, 0, 'nada gravado')
    t.fechar()
  }
  assert.equal(leiturasCadastro, 2, 'uma leitura do cadastro por carga da página')
  console.log('store-info-etiqueta-plataforma-m772: coluna Etiqueta (tabela, cartão e seletor) pelo Nome do cadastro de Plataformas; o texto gravado quando não bate; reserva sem o cadastro; ok')
})().catch((e) => { console.error(e); process.exit(1) })
