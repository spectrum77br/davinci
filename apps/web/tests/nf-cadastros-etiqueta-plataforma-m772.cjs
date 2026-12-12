// Run from apps/web: node tests/nf-cadastros-etiqueta-plataforma-m772.cjs
// M-772 (11/12/2026): NF › Cadastros › Etiqueta › "Plataforma *" segue o cadastro de Plataformas
// (Cadastros › Plataformas, M-756). Monta o pages/nf-cadastros.vue DE VERDADE num DOM do jsdom (com
// o composables/usePlataformas.ts e a peça de seleção de verdade), com um servidor dublê: nenhum
// cadastro real, nada de rede. O cadastro de mentira tem uma plataforma nova (KaBuM) e duas
// renomeadas (Magalu → "Magazine Luiza", Site → "Loja Virtual"): só ele explica o que a tela mostra.
// Confere:
//  - o campo virou lista: as plataformas do cadastro em A–Z pelo Nome (como o + Incluir da
//    Contas), sem texto livre; criar sem escolher recusa como hoje; criar grava o CÓDIGO;
//  - etiqueta antiga: o texto gravado que bate (sem diferenciar maiúsculas) com o código, o Nome ou
//    o apelido ("Mercado Livre") abre já escolhido e salva o código; o que não bate aparece como
//    opção extra (só na etiqueta aberta), escolhido, e salva o mesmo texto (nada some);
//  - nada é migrado: abrir a tela ou a janela (e cancelar) não grava; só o Salvar;
//  - a lista mostra o Nome (o texto gravado quando não bate), na ordem: Ordem e depois esse nome;
//    a janela do excluir vários lista pelo Nome;
//  - a Regra (Amazon/Upseller) continua a mesma.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/nf-cadastros' })
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: window.localStorage })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'HTMLInputElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
globalThis.confirm = () => { throw new Error('a tela não pergunta pelo confirm()') }
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- o cadastro de Plataformas de mentira
const CADASTRO = [
  ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magazine Luiza'], ['carrefour', 'Carrefour'],
  ['netshoes', 'Netshoes'], ['site', 'Loja Virtual'], ['kabum', 'KaBuM'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' }))
let leiturasCadastro = 0
const servirPlataformas = async (url) => {
  assert.equal(url, '/api/plataformas')
  leiturasCadastro++
  return { ok: true, status: 200, json: async () => structuredClone(CADASTRO) }
}
globalThis.fetch = servirPlataformas
globalThis.$fetch = async (url) => (await servirPlataformas(url)).json()

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/assets/css/ordemColunas.css') return {}
  if (nome === 'vue') return Vue
  if (nome === '~/lib/navGroups') return { TABS_NF: [] }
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
  definePageMeta: () => {},
  useRequestURL: () => new URL(window.location.href),
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useCan: () => Vue.computed(() => true),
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
const { comp: Pagina, fonte } = componente('../pages/nf-cadastros.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')
const STUBS = {
  RouteTabs: { render: () => null },
  FaturadorUploadNf: { render: () => null },
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  Label: { setup: (_p, { slots }) => () => Vue.h('label', slots.default?.()) },
  Input: {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue'],
    setup: (p, { attrs, emit }) => () => Vue.h('input', { ...attrs, type: p.type || 'text', value: p.modelValue, onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
  SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado,
}

// ---------------------------------------------------------------- o servidor dublê
const etq = (id, plataforma, ordem, o = {}) => ({ id, plataforma, modo: null, ads_power: null, observacao: null, sort_order: ordem, ...o })
function mundo() {
  const w = {
    chamadas: [],
    lotes: [],
    etiquetas: [
      etq('e-amazon', 'amazon', 1, { modo: 'amazon', ads_power: 'perfil-teste' }), // o código
      etq('e-ml', 'Mercado Livre', 2), // o apelido
      etq('e-shopee', 'SHOPEE', 2), // o código em maiúsculas
      etq('e-magalu', 'Magalu', 3, { modo: 'upseller' }), // o código (o Nome agora é outro)
      etq('e-site', 'site', 3), // o código (Nome "Loja Virtual")
      etq('e-antiga', 'Loja Antiga X', 3, { observacao: 'texto livre de antes' }), // não bate
      etq('e-tiktok', 'TikTok', 0), // o Nome
      etq('e-nome', 'magazine luiza', 4), // o Nome em minúsculas
    ],
    novos: 0,
  }
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body && JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    if (url === '/api/nf-cadastro/excluir-varios') { w.lotes.push(opts.body); return { excluidos: [], recusados: [], notas: [] } }
    if (url === '/api/nf-cadastro/faturadores' || url === '/api/nf-cadastro/impressoes') return []
    if (url === '/api/nf-cadastro/etiquetas' && metodo === 'GET') return w.etiquetas.map((x) => ({ ...x }))
    if (url === '/api/nf-cadastro/etiquetas' && metodo === 'POST') {
      const novo = { ...etq(`e-novo-${++w.novos}`, '', 0), ...opts.body }
      w.etiquetas.push(novo)
      return { ...novo }
    }
    const m = /^\/api\/nf-cadastro\/etiquetas\/([^/]+)$/.exec(url)
    if (m && metodo === 'PATCH') {
      const x = w.etiquetas.find((y) => y.id === m[1])
      Object.assign(x, opts.body)
      return { ...x }
    }
    throw Object.assign(new Error('404'), { data: { detail: `rota de teste não prevista: ${metodo} ${url}` } })
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async () => { for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
async function montar(w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  const avisos = []
  app.config.warnHandler = (msg) => { if (!/Suspense/.test(msg)) avisos.push(msg) }
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  const clicar = async (no) => { assert.ok(no, 'o elemento existe'); no.click(); await esperar() }
  const aba = (nome) => clicar([...el.querySelectorAll('.abas-padrao button')].find((b) => texto(b) === nome))
  const linhas = () => [...el.querySelectorAll('table.tabela-padrao tbody tr')].filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  const coluna = () => linhas().map((tr) => texto(tr.children[1]))
  const modal = (titulo) => [...el.querySelectorAll('h2')].find((h) => texto(h) === titulo)?.closest('.fixed') ?? null
  const botao = (raiz, t) => [...raiz.querySelectorAll('button')].find((b) => texto(b) === t)
  const campo = (m) => m.querySelector('select[data-etq-plataforma]')
  const opcoes = (m) => [...campo(m).options].map((o) => [o.value, texto(o), o.disabled])
  const escolher = async (m, nome) => {
    const s = campo(m)
    const op = [...s.options].find((o) => texto(o) === nome)
    assert.ok(op, `a opção ${nome} existe`)
    s.value = op.value
    s.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  // Abre a etiqueta pela linha (a 1ª coluna de dados é o Nome da plataforma).
  const abrir = async (nome, n = 0) => {
    await clicar(linhas().filter((tr) => texto(tr.children[1]) === nome)[n]?.children[1])
    const m = modal('Editar etiqueta')
    assert.ok(m, `abriu a etiqueta ${nome}`)
    return m
  }
  return { el, clicar, aba, linhas, coluna, modal, botao, campo, opcoes, escolher, abrir, avisos, fechar: () => { app.unmount(); el.remove() } }
}
const gravacoes = (w) => w.chamadas.filter(([m]) => m !== 'GET')

;(async () => {
  const w = mundo()
  const t = await montar(w)
  await t.aba('Etiqueta')
  assert.equal(leiturasCadastro, 1, 'o cadastro de Plataformas lido uma vez')

  // ---- a lista: o Nome (o texto gravado quando não bate); Ordem e depois esse nome
  assert.deepEqual(t.coluna(), [
    'TikTok', // 0
    'Amazon', // 1
    'ML', 'Shopee', // 2: "Mercado Livre" e "SHOPEE" pelo Nome
    'Loja Antiga X', 'Loja Virtual', 'Magazine Luiza', // 3: pelo nome mostrado (gravados: "Loja Antiga X", "site", "Magalu")
    'Magazine Luiza', // 4: "magazine luiza"
  ])
  // O cartão do celular mostra o mesmo nome.
  const cartoes = [...t.el.querySelectorAll('.md\\:hidden > div.border')].map((c) => texto(c.querySelector('.grid > div')))
  assert.deepEqual(cartoes, ['Plataforma: TikTok', 'Plataforma: Amazon', 'Plataforma: ML', 'Plataforma: Shopee', 'Plataforma: Loja Antiga X', 'Plataforma: Loja Virtual', 'Plataforma: Magazine Luiza', 'Plataforma: Magazine Luiza'])
  assert.deepEqual(gravacoes(w), [], 'abrir a tela não grava nada (nada é migrado)')

  // ---- Nova etiqueta: a lista do cadastro em A–Z pelo Nome, sem texto livre
  await t.clicar(t.el.querySelector('[data-acao="incluir"]'))
  let m = t.modal('Nova etiqueta')
  assert.ok(m, 'a janela do criar abriu')
  assert.equal(m.querySelector('input[placeholder="ex: amazon, ml, shopee"]'), null, 'sem o texto livre')
  assert.equal(texto(t.campo(m).closest('div').querySelector('label')), 'Plataforma *')
  const AZ = [['aliexpress', 'AliExpress'], ['amazon', 'Amazon'], ['carrefour', 'Carrefour'], ['kabum', 'KaBuM'], ['site', 'Loja Virtual'], ['magalu', 'Magazine Luiza'], ['ml', 'ML'], ['netshoes', 'Netshoes'], ['shein', 'Shein'], ['shopee', 'Shopee'], ['temu', 'Temu'], ['tiktok', 'TikTok']]
  assert.deepEqual(t.opcoes(m), [['', 'Escolha a plataforma', true], ...AZ.map(([v, n]) => [v, n, false])], 'A–Z pelo Nome, valor = código, sem opção extra')
  assert.equal(t.campo(m).value, '', 'nada escolhido')
  // A Regra continua a de hoje.
  assert.deepEqual([...m.querySelectorAll('select')[1].options].map((o) => [o.value, texto(o)]), [['', '— (sem regra ainda)'], ['amazon', 'Amazon (site + agenda)'], ['upseller', 'Upseller']])
  // Sem escolher: a recusa de hoje, nada gravado.
  await t.clicar(t.botao(m, 'Criar'))
  assert.match(texto(m), /erro: preencha a plataforma/)
  assert.deepEqual(gravacoes(w), [])
  // Escolhe KaBuM (só existe no cadastro) e Upseller: grava o código.
  await t.escolher(m, 'KaBuM')
  const regra = m.querySelectorAll('select')[1]
  regra.value = 'upseller'; regra.dispatchEvent(new window.Event('change')); await esperar()
  await t.clicar(t.botao(m, 'Criar'))
  assert.deepEqual(gravacoes(w), [['POST', '/api/nf-cadastro/etiquetas', { plataforma: 'kabum', modo: 'upseller', ads_power: null, observacao: null, sort_order: 0 }]])
  assert.equal(t.modal('Nova etiqueta'), null, 'a janela fechou')
  assert.equal(t.coluna()[0], 'KaBuM', 'a nova aparece pelo Nome (Ordem 0, K antes de T)')
  w.chamadas.length = 0

  // ---- etiquetas antigas: abrem com a plataforma certa e salvam o código
  for (const [nome, n, codigo, gravado] of [
    ['ML', 0, 'ml', 'Mercado Livre'],
    ['Shopee', 0, 'shopee', 'SHOPEE'],
    ['Amazon', 0, 'amazon', 'amazon'],
    ['TikTok', 0, 'tiktok', 'TikTok'],
    ['Loja Virtual', 0, 'site', 'site'],
    ['Magazine Luiza', 0, 'magalu', 'Magalu'],
    ['Magazine Luiza', 1, 'magalu', 'magazine luiza'],
  ]) {
    const antes = w.etiquetas.find((x) => x.plataforma === gravado)
    m = await t.abrir(nome, n)
    assert.equal(t.campo(m).value, codigo, `"${gravado}" abre com ${codigo}`)
    assert.deepEqual(t.opcoes(m).slice(1).map(([v]) => v), AZ.map(([v]) => v), `"${gravado}": sem opção extra`)
    // Cancelar não grava.
    await t.clicar(t.botao(m, 'cancelar'))
    assert.deepEqual(gravacoes(w), [], 'abrir e cancelar não grava')
    m = await t.abrir(nome, n)
    await t.clicar(t.botao(m, 'Salvar'))
    assert.deepEqual(gravacoes(w), [['PATCH', `/api/nf-cadastro/etiquetas/${antes.id}`, {
      plataforma: codigo, modo: antes.modo, ads_power: antes.ads_power, observacao: antes.observacao, sort_order: antes.sort_order,
    }]], `"${gravado}" salva o código, o resto como estava`)
    assert.equal(antes.plataforma, codigo)
    w.chamadas.length = 0
  }
  assert.deepEqual(t.coluna(), ['KaBuM', 'TikTok', 'Amazon', 'ML', 'Shopee', 'Loja Antiga X', 'Loja Virtual', 'Magazine Luiza', 'Magazine Luiza'], 'depois de salvas, a lista igual')

  // ---- a que não bate: opção extra (só nela), escolhida; salva o mesmo texto
  m = await t.abrir('Loja Antiga X')
  assert.equal(t.campo(m).value, 'Loja Antiga X', 'abre com o texto gravado')
  assert.deepEqual(t.opcoes(m).at(-1), ['Loja Antiga X', 'Loja Antiga X', false], 'a opção extra, no fim')
  assert.equal(t.opcoes(m).length, AZ.length + 2)
  await t.clicar(t.botao(m, 'Salvar'))
  assert.deepEqual(gravacoes(w), [['PATCH', '/api/nf-cadastro/etiquetas/e-antiga', { plataforma: 'Loja Antiga X', modo: null, ads_power: null, observacao: 'texto livre de antes', sort_order: 3 }]], 'nada some: salva o texto de antes')
  w.chamadas.length = 0
  // Outra etiqueta não ganha a opção extra.
  m = await t.abrir('ML')
  assert.ok(!t.opcoes(m).some(([v]) => v === 'Loja Antiga X'), 'a opção extra é só da etiqueta aberta')
  await t.clicar(t.botao(m, 'cancelar'))
  // Trocar a antiga por uma do cadastro: grava o código; reaberta, já sem a opção extra.
  m = await t.abrir('Loja Antiga X')
  await t.escolher(m, 'Carrefour')
  await t.clicar(t.botao(m, 'Salvar'))
  assert.equal(gravacoes(w)[0][2].plataforma, 'carrefour')
  assert.ok(t.coluna().includes('Carrefour') && !t.coluna().includes('Loja Antiga X'))
  m = await t.abrir('Carrefour')
  assert.equal(t.campo(m).value, 'carrefour')
  assert.equal(t.opcoes(m).length, AZ.length + 1, 'sem a opção extra')
  await t.clicar(t.botao(m, 'cancelar'))
  w.chamadas.length = 0

  // ---- o excluir vários lista pelo Nome
  const caixa = (nome) => t.linhas().find((tr) => texto(tr.children[1]) === nome).querySelector('input[data-selecionar]')
  await t.clicar(caixa('ML'))
  await t.clicar(caixa('Loja Virtual'))
  await t.clicar(t.el.querySelector('[data-acao="excluir-selecionados"]'))
  const janela = document.querySelector('[data-janela="selecao-lote"]')
  assert.deepEqual([...janela.querySelector('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['ML', 'Loja Virtual'])
  await t.clicar(janela.querySelector('[data-acao="cancelar-selecao"]'))
  assert.deepEqual(w.lotes, [], 'Cancelar não exclui')

  // ---- o que não muda: a Regra por plataforma (Amazon/Upseller) e o texto da sub-aba
  assert.match(fonte, /const ETQ_MODO_OPTIONS = \[\n  \{ value: '', label: '— \(sem regra ainda\)' \},\n  \{ value: 'amazon', label: 'Amazon \(site \+ agenda\)' \},\n  \{ value: 'upseller', label: 'Upseller' \},\n\]/)
  assert.deepEqual(t.avisos, [])
  assert.equal(leiturasCadastro, 1)
  t.fechar()
  console.log('ok — nf-cadastros (M-772): Etiqueta › Plataforma é a lista do cadastro (A–Z pelo Nome, grava o código); antigas abrem escolhidas (código, Nome, apelido) ou com a opção extra; nada migra sem Salvar; lista e excluir pelo Nome')
})().catch((e) => { console.error(e); process.exit(1) })
