// Run from apps/web: node tests/logistica-plataforma-m766.cjs
// M-766 e M-767 (11/12/2026, Prévia 144): a Logística segue o cadastro de Plataforma (Cadastros › Contas ›
// Plataforma). O CÓDIGO é a chave (aba, ?plataforma=); o Nome do cadastro é só o que aparece; o texto
// gravado em logistica.plataforma (caso e regra) NÃO muda ("Mercado Livre", "Shopee"... e as 2 Flex).
//
// Monta a pages/logistica.vue DE VERDADE num DOM do jsdom, com um servidor dublê e o cadastro de mentira
// (reativo, para renomear e reordenar). Cobre:
//  (a) abas: só as 5 que a Logística lê, com o Nome e a ordem do cadastro (ML, Shopee, Amazon, Temu,
//      TikTok); Magalu/Shein/Site/plataforma nova sem aba; Flex (para quem vê) depois delas; a aba manda
//      ?plataforma=<código>;
//  (b) título e Excel (nome da aba e coluna Plataforma) com o Nome; Amazon: "<nome> DBA" / "<nome> Envio
//      próprio"; o cartão do caso com o Nome; texto não reconhecido aparece como está;
//  (c) renomear e reordenar no cadastro mudam aba, título, Excel e cartão; os mesmos pedidos (mesmo GET);
//  (d) Novo caso: Plataforma é lista ("—" + as 5, Nome e ordem do cadastro), grava "Mercado Livre";
//      Editar caso antigo com texto fora da lista: o valor continua (com "(texto antigo)" se colidir);
//  (e) Status: opções do Novo status = as 5 (+ "ML Flex"/"Shopee Flex" para quem vê o Flex), gravando o
//      rótulo de hoje; cartões e filtro com o Nome só para as 7; texto antigo fica (com "(texto antigo)"
//      se colidir); editar a regra antiga sem escolher não regrava. (A janela Juntar saiu na M-793.)
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/logistica' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
// O Atualizar com permissão roda o "recarregar" de hoje, que acompanha o trabalho de 10 em 10 s:
// aqui as esperas longas da página passam na hora.
const esperaDeVerdade = globalThis.setTimeout
globalThis.setTimeout = (fn, ms, ...a) => esperaDeVerdade(fn, ms >= 5000 ? 0 : ms, ...a)
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
// M-766/M-767 (11/12/2026): o cadastro de plataformas (Cadastros › Contas › Plataforma) de mentira,
// com as 11 de reserva — nunca o arquivo real (~/composables/usePlataformas lê o servidor).
const PLATAFORMAS_CADASTRO = Vue.ref([
  ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' })))
const codigoDaPlataformaFalso = (v) => { const k = String(v ?? '').toLowerCase().replace(/\s+/g, ''); return k === 'mercadolivre' ? 'ml' : k }
const PLATAFORMAS_FALSO = {
  codigoDaPlataforma: codigoDaPlataformaFalso,
  usePlataformas: () => {
    const achar = (c) => PLATAFORMAS_CADASTRO.value.find((p) => p.codigo === codigoDaPlataformaFalso(c))
    return {
      lista: () => PLATAFORMAS_CADASTRO.value,
      nome: (c, padrao) => achar(c)?.nome ?? (padrao ?? String(c ?? '')),
      ordem: (c) => achar(c)?.ordem ?? 9999,
      simbolo: (c) => achar(c)?.simbolo ?? '',
      carregado: Vue.ref(true),
      carregar: async () => {},
    }
  },
}
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/composables/usePlataformas') return PLATAFORMAS_FALSO
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    libs.set(nome, exp)
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
  }
  return libs.get(nome)
}

// O mundo de cada montagem (o usuário e o servidor dublê): as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  definePageMeta: () => {},
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useToasts: () => ({ push() {}, success() {}, error() {}, warning() {}, info() {} }),
  useAuthStore: () => ({ user: G.user }),
  useCan: (r, a) => Vue.computed(() => G.user?.role === 'admin' || G.user?.permissions?.[r]?.[a] === true),
  useIsAdmin: () => Vue.computed(() => G.user?.role === 'admin'),
  useRoute: () => ({ query: G.query || {} }),
  confirm: (msg) => { G.confirmacoes.push(msg); return true },
}
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return { comp: mod.exports.default, fonte, descriptor }
}
const { comp: Pagina, fonte: fontePagina, descriptor: descPagina } = componente('../pages/logistica.vue')
const PECA = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((n) => [n, componente(`../components/${n}.vue`).comp]))

// Os componentes da página que não importam aqui viram nada; os do formulário, o básico.
const nada = { inheritAttrs: false, render: () => null }
const STUBS = {
  Button: { inheritAttrs: false, props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { class: attrs.class, type: 'button', disabled: p.disabled, onClick: attrs.onClick }, slots.default?.()) },
  Label: { setup: (_p, { slots }) => () => Vue.h('label', slots.default?.()) },
  Input: {
    inheritAttrs: false,
    props: ['modelValue'],
    emits: ['update:modelValue'],
    setup: (p, { emit, attrs }) => () => Vue.h('input', { value: p.modelValue ?? '', placeholder: attrs.placeholder, onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
  NuxtLink: { props: ['to'], setup: (_p, { slots, attrs }) => () => Vue.h('a', attrs, slots.default?.()) },
  ...PECA,
}
for (const nome of new Set([...descPagina.template.content.matchAll(/<([A-Z][A-Za-z0-9]+)/g)].map((m) => m[1]))) {
  if (!STUBS[nome] && nome !== 'Teleport' && nome !== 'Transition') STUBS[nome] = nada
}


// ---------------------------------------------------------------- o servidor dublê
// Como o servidor da M-766: ?plataforma=<código> casa lower(trim(plataforma)) com o código, os apelidos
// e o Nome do cadastro.
const APELIDOS = { ml: ['mercado livre', 'mercadolivre', 'ml'], shopee: ['shopee'], amazon: ['amazon'], tiktok: ['tiktok', 'tik tok', 'tiktok shop'], temu: ['temu'] }
const daAba = (c, codigo) => {
  const t = String(c.plataforma || '').trim().toLowerCase()
  const nome = PLATAFORMAS_CADASTRO.value.find((p) => p.codigo === codigo)?.nome?.toLowerCase()
  return t === codigo || (APELIDOS[codigo] || []).includes(t) || (!!nome && t === nome)
}
const caso = (id, numero, o = {}) => ({
  id, data: '2026-12-05', pedido_bling: `B-${numero}`, pedido_marketplace: numero, plataforma: 'Mercado Livre', conta: 'atlas',
  produtos: [], meli_status: {}, status_plataforma: '', status_detalhe: [], rastreio: null, localizacao: null,
  divergencia: null, status_bling: 'Em aberto', chamado: null, chamado_auto_at: null, chamado_auto_erro: null,
  chamado_aba: null, observacao: null, acao_match: true, acao_status_id: null, acao_resumo: [], acao_monitorar: false,
  acao_resolvido: false, created_by: null, created_at: '2026-12-05T10:00:00Z', updated_at: '2026-12-05T10:00:00Z', ...o,
})
const CASOS = () => [
  caso('c1', 'MLB-1'),
  caso('c2', 'MLB-2', { plataforma: 'ML' }), // gravado pelo apelido: antes não aparecia em aba nenhuma
  caso('c3', 'MLB-3', { plataforma: 'mercado livre', conta: 'fiore' }),
  caso('s1', 'SHP-1', { plataforma: 'Shopee', conta: 'vortan' }),
  caso('a1', 'AMZ-1', { plataforma: 'Amazon', conta: 'kfa', amazon_canal: 'proprio' }),
  caso('a2', 'AMZ-2', { plataforma: 'Amazon', conta: 'kfa', amazon_canal: 'dba' }),
  caso('t1', 'TMU-1', { plataforma: 'Temu', conta: 'barbosa' }),
]
const regra = (id, plataforma, status, o = {}) => ({
  id, plataforma, status_plataforma: status, status_atual: null, localizacao_contem: null, alterar_status_bling: null,
  monitoramento: false, abrir_chamado: false, abrir_reembolso: false, mensagem_chamado: null, mensagem_bling: null,
  mensagem_threema: null, threema_recipients: null, anexos: [], avisos: [], ...o,
})
const REGRAS = () => [
  regra('r1', 'Mercado Livre', 'Pago | Enviado'), regra('r2', 'mercado livre', 'Entregue'), regra('r3', 'Tiktok', 'AWAITING'),
  regra('r4', 'Shopee', 'SHIPPED'), regra('r5', 'Mercado Livre Flex', 'Entregue'), regra('r6', 'ML', 'Antiga'),
  regra('r7', 'Correios', 'Extraviado'), regra('r8', null, 'Geral'),
]
function mundo({ user, flex = false, query = {} }) {
  const w = { user, query, casos: CASOS(), regras: REGRAS(), chamadas: [], confirmacoes: [], excel: [], novos: 0 }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))
    w.chamadas.push([metodo, url, corpo])
    await new Promise((r) => esperaDeVerdade(r, 0))
    const lista = /^\/api\/logistica\?plataforma=([a-z]+)$/.exec(url)
    if (lista && metodo === 'GET') return structuredClone(w.casos.filter((c) => daAba(c, lista[1])))
    if (url === '/api/logistica' && metodo === 'POST') {
      const novo = caso(`novo-${++w.novos}`, corpo.pedido_marketplace, { ...corpo, meli_status: {} })
      w.casos.push(novo)
      return structuredClone(novo)
    }
    const um = /^\/api\/logistica\/([^/?]+)$/.exec(url)
    if (um && metodo === 'PATCH') {
      const c = w.casos.find((x) => x.id === um[1])
      Object.assign(c, corpo)
      return structuredClone(c)
    }
    if (url === '/api/logistica/export.xlsx' && metodo === 'POST') { w.excel.push(corpo); return { size: 1 } }
    if (url === '/api/logistica/status' && metodo === 'GET') return structuredClone(w.regras)
    if (url === '/api/logistica/status' && metodo === 'POST') {
      const nova = regra(`nova-${++w.novos}`, corpo.plataforma, corpo.status_plataforma, { ...corpo, status_atual: null })
      w.regras.push(nova)
      return structuredClone(nova)
    }
    const st = /^\/api\/logistica\/status\/([^/]+)$/.exec(url)
    if (st && metodo === 'PATCH') {
      const r = w.regras.find((x) => x.id === st[1])
      Object.assign(r, corpo)
      return structuredClone(r)
    }
    if (url === '/api/logistica/opcoes') return { field_order: [], field_labels: {}, field_options: {}, status_bling_options: ['Em aberto', 'Problemas'] }
    if (url === '/api/logistica/17track/status') return { sem_quota: false }
    if (url === '/api/flex/acesso') { if (flex) return { cidade: 'São Bernardo do Campo', lote: 'sp' }; throw recusa(403, { code: 'forbidden' }) }
    if (url.startsWith('/api/threema/envios/')) throw recusa(404, 'not_found')
    if (metodo === 'GET') return []
    return {}
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async () => {
  for (let i = 0; i < 12; i++) {
    await new Promise((r) => esperaDeVerdade(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
URL.createObjectURL = () => 'blob:teste'
URL.revokeObjectURL = () => {}
window.HTMLAnchorElement.prototype.click = function () {} // o download do Excel (sem navegação no jsdom)

async function montar(w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  const info = console.info
  console.info = () => {}
  try {
    app.mount(el)
    await esperar()
  } finally {
    console.info = info
  }
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const escolher = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  const digitar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  // As abas do topo (o rótulo, sem a contagem da aba escolhida).
  const abasBotoes = () => $$('button.border-b-2')
  const rotuloAba = (b) => texto(b.childNodes[0]) || texto(b).replace(/\s+\d+$/, '')
  const abas = () => abasBotoes().map(rotuloAba)
  const aba = (rotulo) => abasBotoes().find((b) => rotuloAba(b) === rotulo)
  const titulo = () => texto($$('span').find((s) => / — (casos a acompanhar|todos os pedidos)$/.test(texto(s))))
  const cartoes = () => $$('.md\\:hidden > div.border')
  const cartaoDe = (numero) => cartoes().find((c) => texto(c).includes(numero) || (c.querySelector("input[data-selecionar]")?.getAttribute("aria-label") || "").includes(` · ${numero} · `))
  const excel = async () => {
    await clicar($$('button').find((b) => texto(b) === 'Excel'))
    return w.excel[w.excel.length - 1]
  }
  const modal = (titulo) => [...document.querySelectorAll('h2')].find((h) => texto(h) === titulo)?.closest('.fixed') || null
  const opcoes = (sel) => [...sel.querySelectorAll('option')].map((o) => [o.value, texto(o)])
  const chipsStatus = () => $$('button').filter((b) => b.querySelector('span.text-xl')).map((b) => [texto(b.querySelector('span')), texto(b.querySelector('span.text-xl'))])
  return {
    el, $, $$, clicar, escolher, digitar, abas, aba, titulo, cartoes, cartaoDe, excel, modal, opcoes, chipsStatus,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const RESERVA = JSON.parse(JSON.stringify(PLATAFORMAS_CADASTRO.value))
const cadastro = (fn) => { const l = JSON.parse(JSON.stringify(RESERVA)); fn?.(l); PLATAFORMAS_CADASTRO.value = l }
const gets = (w) => w.chamadas.filter(([m, u]) => m === 'GET' && u.startsWith('/api/logistica?')).map(([, u]) => u)

const ADMIN = { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} }
const EDITA = { id: 'u2', role: 'user', email: 'equipe@x', permissions: { logistica: { view: true, edit: true } } }

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  assert.doesNotMatch(fontePagina, /label: 'Mercado Livre'/, 'a lista fixa de abas saiu')
  assert.doesNotMatch(fontePagina, /placeholder="ex: Mercado Livre"/, 'a Plataforma do caso não é mais texto livre')
  // O servidor desenha com a reserva; depois de montar, as abas são redesenhadas (a :key muda), para a aba
  // marcada não ficar no lugar errado depois de reordenar o cadastro (a hidratação não acerta a classe).
  assert.match(fontePagina, /<div :key="montado \? 'abas' : 'abas-servidor'" class="flex flex-wrap gap-0\.5">\s*<template v-if="podeLogistica">\s*<button\s+v-for="t in ABAS_VISIVEIS"/)
  assert.match(fontePagina, /onMounted\(\(\) => \{ montado\.value = true \}\)/)

  // (a) + (b) abas, título, Excel e cartão com o Nome do cadastro
  {
    cadastro()
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.deepEqual(t.abas().slice(0, 5), ['ML', 'Shopee', 'Amazon', 'Temu', 'TikTok'], 'as 5, com o Nome e a ordem do cadastro')
    assert.ok(!t.abas().some((a) => /Magalu|Shein|Site|AliExpress|Flex/.test(a)), 'sem aba para quem a Logística não lê; sem Flex para quem não vê')
    assert.deepEqual(gets(w), ['/api/logistica?plataforma=ml'], 'a aba manda o código')
    assert.equal(t.titulo(), 'ML — casos a acompanhar')
    assert.deepEqual(t.cartoes().map((c) => texto(c.querySelector('.text-xs.text-muted-foreground.truncate'))).sort(), ['ML · atlas', 'ML · atlas', 'ML · fiore'], 'cartão: "Mercado Livre", "ML" e "mercado livre" gravados aparecem com o Nome')
    const x = await t.excel()
    assert.equal(x.aba, 'ML', 'Excel: o nome da aba')
    const iPlat = x.colunas.findIndex((c) => c.titulo === 'Plataforma')
    assert.deepEqual(x.linhas.map((l) => l[iPlat]), ['ML', 'ML', 'ML'], 'Excel: a coluna Plataforma com o Nome')
    // Raio-X do caso gravado "mercado livre": o Nome do cadastro, como no cartão (revisão da M-766)
    await t.clicar(t.$$('tr').find((tr) => texto(tr).includes('MLB-3')))
    const raio = t.$$('span').find((s) => /^· .+ · \d/.test(texto(s)))
    assert.ok(raio, 'o Raio-X abriu')
    assert.match(texto(raio), /^· ML · /)
    // Temu: aba própria, nome do cadastro
    await t.clicar(t.aba('Temu'))
    assert.equal(gets(w).at(-1), '/api/logistica?plataforma=temu')
    assert.equal(t.titulo(), 'Temu — casos a acompanhar')
    // texto que nada reconhece aparece como está (no cartão e no Excel)
    w.casos.push(caso('t2', 'TMU-2', { plataforma: 'temu' }))
    await t.clicar(t.aba('Shopee'))
    w.casos.find((c) => c.id === 's1').plataforma = 'shopee'
    w.casos.push(caso('s2', 'SHP-2', { plataforma: ' Shopee ' }))
    await t.clicar(t.aba('Temu'))
    await t.clicar(t.aba('Shopee'))
    assert.deepEqual(t.cartoes().map((c) => texto(c.querySelector('.text-xs.text-muted-foreground.truncate'))).sort(), ['Shopee · atlas', 'Shopee · vortan'])
    t.fechar()
  }
  // texto que nada reconhece (o dublê manda junto na aba Temu): aparece como está, no cartão e no Excel
  {
    cadastro()
    const w = mundo({ user: ADMIN, query: { tab: 'temu' } })
    const base = w.api
    w.api = async (url, opts) => (url === '/api/logistica?plataforma=temu' ? [...(await base(url, opts)), caso('z1', 'XPTO-1', { plataforma: 'Xpto Shop' })] : base(url, opts))
    const t = await montar(w)
    assert.equal(t.titulo(), 'Temu — casos a acompanhar')
    const plats = t.cartoes().map((c) => texto(c.querySelector('.text-xs.text-muted-foreground.truncate')))
    assert.deepEqual(plats.sort(), ['Temu · barbosa', 'Xpto Shop · atlas'], 'o texto não reconhecido como está')
    const x = await t.excel()
    const iPlat = x.colunas.findIndex((c) => c.titulo === 'Plataforma')
    assert.deepEqual(x.linhas.map((l) => l[iPlat]).sort(), ['Temu', 'Xpto Shop'])
    t.fechar()
  }

  // Amazon: "<nome> DBA" / "<nome> Envio próprio" no Excel; o título com o Nome
  {
    cadastro((l) => { l.find((p) => p.codigo === 'amazon').nome = 'AMZ' })
    const w = mundo({ user: ADMIN, query: { tab: 'amazon', sub: 'proprio' } })
    const t = await montar(w)
    assert.equal(gets(w).at(-1), '/api/logistica?plataforma=amazon')
    assert.match(t.titulo(), /^AMZ · Envio próprio — /)
    assert.equal((await t.excel()).aba, 'AMZ Envio próprio')
    t.fechar()
    const w2 = mundo({ user: ADMIN, query: { tab: 'amazon', sub: 'dba' } })
    const t2 = await montar(w2)
    assert.equal((await t2.excel()).aba, 'AMZ DBA')
    t2.fechar()
  }

  // (c) renomear e reordenar no cadastro: aba, título, Excel e cartão mudam na hora; o mesmo GET.
  // Plataforma nova no cadastro: sem aba. Flex (para quem vê) depois das 5.
  {
    cadastro()
    const w = mundo({ user: ADMIN, flex: true })
    const t = await montar(w)
    assert.deepEqual(t.abas().slice(0, 6), ['ML', 'Shopee', 'Amazon', 'Temu', 'TikTok', 'Flex'], 'Flex no lugar de hoje, depois das 5')
    cadastro((l) => {
      l.find((p) => p.codigo === 'ml').nome = 'Mercado Livre BR'
      l.find((p) => p.codigo === 'tiktok').ordem = 0
      l.push({ codigo: 'teste', nome: 'Plataforma Teste', ordem: 2, simbolo: '' })
    })
    await Vue.nextTick()
    await t.clicar(t.aba('Mercado Livre BR'))
    assert.deepEqual(t.abas().slice(0, 6), ['TikTok', 'Mercado Livre BR', 'Shopee', 'Amazon', 'Temu', 'Flex'], 'o Nome e a ordem novos; sem aba para a nova')
    assert.equal(t.titulo(), 'Mercado Livre BR — casos a acompanhar')
    assert.ok(t.cartoes().every((c) => texto(c.querySelector('.text-xs.text-muted-foreground.truncate')).startsWith('Mercado Livre BR')))
    const x = await t.excel()
    assert.equal(x.aba, 'Mercado Livre BR')
    assert.ok(new Set(gets(w)).size === 1 && gets(w)[0] === '/api/logistica?plataforma=ml', 'os mesmos pedidos (o mesmo código)')
    t.fechar()
  }

  // (d) Novo caso / Editar caso: a Plataforma é lista
  {
    cadastro()
    const w = mundo({ user: EDITA })
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    const m = t.modal('Novo caso')
    assert.ok(m, 'o "Novo caso" abriu')
    const sel = m.querySelector('[data-campo="caso-plataforma"]')
    assert.equal(sel.tagName, 'SELECT')
    assert.deepEqual(t.opcoes(sel), [['', '—'], ['Mercado Livre', 'ML'], ['Shopee', 'Shopee'], ['Amazon', 'Amazon'], ['Temu', 'Temu'], ['TikTok', 'TikTok']],
      '"—" e as 5 (Nome e ordem do cadastro), gravando o rótulo de hoje; sem Flex e sem plataforma sem aba')
    assert.equal(sel.value, '', 'nasce em branco, como hoje')
    const campos = m.querySelectorAll('input')
    await t.digitar(campos[0], '2026-12-05')
    await t.digitar(campos[1], 'NOVO-1') // M-1086: o campo "Pedido Bling" saiu da janela
    await t.escolher(sel, 'Mercado Livre')
    await t.clicar([...m.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
    const post = w.chamadas.find(([mt, u]) => mt === 'POST' && u === '/api/logistica')[2]
    assert.equal(post.plataforma, 'Mercado Livre', 'grava "Mercado Livre"')
    assert.ok(t.cartaoDe('NOVO-1'), 'o caso novo aparece na aba ML')
    // Editar caso antigo gravado "ML" (texto fora da lista, igual ao nome da opção ML)
    await t.clicar(t.cartaoDe('MLB-2'))
    const me = t.modal('Editar caso')
    assert.ok(me, 'o "Editar caso" abriu')
    const sel2 = me.querySelector('[data-campo="caso-plataforma"]')
    assert.deepEqual(t.opcoes(sel2).at(-1), ['ML', 'ML (texto antigo)'], 'o valor antigo continua na lista, marcado')
    assert.equal(sel2.value, 'ML', 'e escolhido')
    await t.clicar([...me.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
    const patch = w.chamadas.find(([mt, u]) => mt === 'PATCH' && u === '/api/logistica/c2')[2]
    assert.equal(patch.plataforma, 'ML', 'salvar sem escolher não troca o texto')
    // "mercado livre" (minúsculo) também fica como está, sem "(texto antigo)" (não colide)
    await t.clicar(t.cartaoDe('MLB-3'))
    const me3 = t.modal('Editar caso')
    assert.deepEqual(t.opcoes(me3.querySelector('[data-campo="caso-plataforma"]')).at(-1), ['mercado livre', 'mercado livre'])
    t.fechar()
  }

  // (e) Status: opções, cartões, filtro e edição
  {
    cadastro()
    const w = mundo({ user: ADMIN, query: { tab: 'status' } })
    const t = await montar(w)
    assert.deepEqual(t.chipsStatus(), [
      ['Todas as regras', '8'], ['Correios', '1'], ['ML', '2'], ['ML Flex', '1'], ['ML (texto antigo)', '1'], ['Shopee', '1'], ['TikTok', '1'], ['Geral (sem plataforma)', '1'],
    ], 'cartões pelo texto gravado; o Nome só para as 7; "ML" antigo marcado; mesmas contagens')
    const filtro = t.$$('label').find((l) => texto(l).startsWith('Plataforma')).querySelector('select')
    assert.deepEqual(t.opcoes(filtro).map(([, r]) => r), ['Todas', 'Correios', 'ML', 'ML Flex', 'ML (texto antigo)', 'Shopee', 'TikTok', 'Geral (sem plataforma)'])
    assert.deepEqual(t.opcoes(filtro).map(([v]) => v), ['', 'correios', 'mercado livre', 'mercado livre flex', 'ml', 'shopee', 'tiktok', '__geral__'], 'o filtro segue pelo texto')
    // Novo status: as 5 (sem Flex para quem não vê), gravando o rótulo de hoje
    await t.clicar('[data-acao="incluir"]')
    const m = t.modal('Novo status')
    const sel = m.querySelector('select')
    assert.deepEqual(t.opcoes(sel), [['', 'Geral (todas as plataformas)'], ['Mercado Livre', 'ML'], ['Shopee', 'Shopee'], ['Amazon', 'Amazon'], ['Temu', 'Temu'], ['TikTok', 'TikTok']])
    await t.escolher(sel, 'Mercado Livre')
    await t.digitar(m.querySelectorAll('input')[0], 'TESTE-NOVA')
    await t.clicar([...m.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
    assert.equal(w.chamadas.find(([mt, u]) => mt === 'POST' && u === '/api/logistica/status')[2].plataforma, 'Mercado Livre', 'grava "Mercado Livre"')
    // a regra antiga "ML": a célula mostra "ML (texto antigo)"; a lista tem o valor dela; sair sem escolher não grava
    const linha = t.$$('table tbody tr').find((tr) => texto(tr).includes('Antiga'))
    const celula = linha.children[1]
    assert.equal(texto(celula), 'ML (texto antigo)')
    await t.clicar(celula)
    const selCel = celula.querySelector('select')
    assert.equal(selCel.value, 'ML')
    assert.deepEqual(t.opcoes(selCel).at(-1), ['ML', 'ML (texto antigo)'])
    selCel.dispatchEvent(new window.Event('blur'))
    await new Promise((r) => esperaDeVerdade(r, 0)); await Vue.nextTick()
    assert.equal(w.chamadas.filter(([mt, u]) => mt === 'PATCH' && u === '/api/logistica/status/r6').length, 0, 'não regrava a regra antiga')
    // renomear o ml: os cartões e as opções mudam; o "ML" antigo deixa de colidir
    cadastro((l) => { l.find((p) => p.codigo === 'ml').nome = 'Meli' })
    await Vue.nextTick()
    const nomes = t.chipsStatus().map(([r]) => r)
    assert.ok(nomes.includes('Meli') && nomes.includes('Meli Flex') && nomes.includes('ML') && !nomes.includes('ML (texto antigo)'), `${nomes}`)
    t.fechar()
  }
  // Status para quem vê o Flex: + "ML Flex" e "Shopee Flex" (gravando "Mercado Livre Flex" / "Shopee Flex")
  {
    cadastro()
    const w = mundo({ user: ADMIN, flex: true, query: { tab: 'status' } })
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    const sel = t.modal('Novo status').querySelector('select')
    assert.deepEqual(t.opcoes(sel).slice(1), [
      ['Mercado Livre', 'ML'], ['Shopee', 'Shopee'], ['Amazon', 'Amazon'], ['Temu', 'Temu'], ['TikTok', 'TikTok'],
      ['Mercado Livre Flex', 'ML Flex'], ['Shopee Flex', 'Shopee Flex'],
    ])
    // plataforma de teste no cadastro: sem opção nova
    cadastro((l) => { l.push({ codigo: 'teste', nome: 'Plataforma Teste', ordem: 3, simbolo: '' }) })
    await Vue.nextTick()
    assert.ok(!t.opcoes(sel).some(([, r]) => r === 'Plataforma Teste'))
    t.fechar()
  }
  cadastro()
  console.log('ok — logistica-plataforma-m766')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
