// Run from apps/web: node tests/contas-consorcio-m805.cjs
// M-805 (11/12/2026, pedido do dono; Prévia 147): o Consórcio virou a aba Consórcio de Financeiro ›
// Contas (Gerente | Consórcio | Pagar | Receber) e saiu do menu. O que estas travas protegem:
//  - a ordem das abas: Gerente 1º (M-800), as outras em A–Z; Consórcio com a permissão de antes
//    (financeiro_consorcio "ver"), Gerente só do administrador; Pagar e Receber com caixinha própria
//    (financeiro_pagar / financeiro_receber, M-974);
//  - os endereços: /financeiro/consorcio (o antigo) → /financeiro/contas/consorcio com a query e o
//    hash, sem ficar no histórico (replace); na Contas, o administrador sem aba vai ao Gerente; quem
//    só tem o Consórcio vai à aba Consórcio de qualquer outra (Contas, Gerente, Pagar, Receber), com
//    a query e o hash; quem não tem: 403, como antes (o "ver" tem que ser true, como no middleware
//    `permission` da página de antes);
//  - quem não é administrador e só tem o Consórcio: a fileira mostra só a aba Consórcio (marcada),
//    a tela do Consórcio DE VERDADE abre (num DOM do jsdom, servidor dublê) e nada do Gerente, da
//    Pagar ou da Receber é montado ou chamado no servidor;
//  - o Layout guardado neste navegador: as mesmas chaves (consorcio.colunasOcultas e
//    consorcio.colunasOrdem); o "Imposto" herda o que estava guardado para o "Imposto 7%"; um
//    "imposto1_manual" guardado é ignorado; montar a tela não regrava nada;
//  - o nome "Consórcio" na tela de Permissões e no Histórico (também para o endereço novo).
// Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/financeiro/contas/consorcio',
  pretendToBeVisual: true,
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
globalThis.localStorage = window.localStorage
globalThis.confirm = () => { throw new Error('a tela não usa o confirm() do navegador') }
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const { registrarTopo } = require('./topo-cadastros.cjs')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

// ---------------------------------------------------------------- os módulos
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const CHAVE_POPOVER = Symbol('popover')
const reka = {
  PopoverRoot: {
    props: { open: { type: null, default: undefined } },
    emits: ['update:open'],
    setup(p, { slots, emit }) {
      const aberto = Vue.ref(false)
      const estaAberto = Vue.computed(() => (p.open === undefined ? aberto.value : !!p.open))
      Vue.provide(CHAVE_POPOVER, {
        estaAberto,
        alternar: () => {
          const novo = !estaAberto.value
          if (p.open === undefined) aberto.value = novo
          emit('update:open', novo)
        },
      })
      return () => slots.default?.()
    },
  },
  PopoverTrigger: {
    props: { asChild: Boolean },
    inheritAttrs: false,
    setup(_p, { slots, attrs }) {
      const pop = Vue.inject(CHAVE_POPOVER)
      return () => {
        const filhos = slots.default?.() ?? []
        if (filhos.length) return filhos.map((v) => Vue.cloneVNode(v, { onClick: () => pop.alternar() }))
        return Vue.h('button', { ...attrs, type: 'button', onClick: () => pop.alternar() })
      }
    },
  },
  PopoverPortal: { setup: (_p, { slots }) => () => slots.default?.() },
  PopoverContent: {
    inheritAttrs: false,
    setup(_p, { slots, attrs }) {
      const pop = Vue.inject(CHAVE_POPOVER)
      const limpos = () => Object.fromEntries(Object.entries(attrs).filter(([k]) => !['side', 'align', 'side-offset', 'sideOffset', 'collision-padding', 'collisionPadding', 'style'].includes(k)))
      return () => (pop.estaAberto.value ? Vue.h('div', limpos(), slots.default?.()) : null)
    },
  },
}
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === 'reka-ui') return reka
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
const NAV = requerer('~/lib/navGroups')

// O mundo de cada montagem: quem está logado, o endereço e o servidor dublê. As auto-importações do
// Nuxt leem daqui.
let G = null
const AUTO = {
  definePageMeta: (m) => { G.metas.push(m) },
  navigateTo: (...a) => ({ navigateTo: a }),
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useAuthStore: () => ({ get isAdmin() { return G.user?.role === 'admin' }, get user() { return G.user } }),
  useRoute: () => G.route,
  useRouter: () => ({ replace: async (r) => { G.enderecos.push(r); await Promise.resolve(); G.route.query = r.query } }),
}
function componente(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return mod.exports.default
}
// O que a página declara (o definePageMeta roda ao montar o script, como no Nuxt ao compilar).
function metaDe(rel) {
  const antes = G
  G = { metas: [], user: null, route: Vue.reactive({ path: '/', params: {}, query: {}, hash: '' }), enderecos: [] }
  const Comp = componente(rel)
  // Só para o setup rodar (o definePageMeta está no <script setup>); o desenho não interessa aqui.
  const app = Vue.createApp({ render: () => Vue.h(Comp) })
  app.config.warnHandler = () => {}
  for (const nome of ['RouteTabs', 'GerenteArea', 'ContasConsorcio', 'ContasTabela']) app.component(nome, { render: () => null })
  const el = document.createElement('div')
  app.mount(el)
  app.unmount()
  const metas = G.metas
  G = antes
  return metas.at(-1)
}

// ---------------------------------------------------------------- as pessoas
const ADMIN = { role: 'admin', permissions: {}, status: 'active' }
const SO_CONSORCIO = { role: 'user', status: 'active', permissions: { financeiro_consorcio: { view: true, edit: true, delete: false } } }
const SO_VER = { role: 'user', status: 'active', permissions: { financeiro_consorcio: { view: true } } }
// Quem não via o Consórcio antes (o "ver" tem que ser true) continua sem ver.
const SEM = [
  { role: 'user', status: 'active', permissions: {} },
  { role: 'user', status: 'active', permissions: { financeiro_consorcio: { view: false, edit: true, delete: true } } },
  { role: 'user', status: 'active', permissions: { financeiro_consorcio: { view: 'true' } } },
  { role: 'user', status: 'active', permissions: { faturas: { view: true, edit: true }, valuation: { view: true }, tabela_precos_tarefas: { view: true } } },
  { role: 'user', status: 'active' },
]

// ---------------------------------------------------------------- o servidor dublê
const linha = (o) => ({
  id: 'x', banco_id: null, banco_nome: null, banco_empresa: null, credito: null, emp: null, grupo: null, cota: null, alienacao: null, nf: null,
  parc_a_pagar: null, lance: null, valor_parc: null, atualizado: null, fundo_reserva: null, obs: null, imposto1_manual: null, ...o,
})
const LINHAS = [
  // A do exemplo da M-806 (1513/143): com 7%, Imposto 9.173,01 e Crédito líquido 51.106,75.
  linha({ id: 'c1', emp: 'KIA', grupo: 1513, cota: 143, credito: '131042.96', lance: '70763.20', imposto1_manual: '0.00', fundo_reserva: '5.3%' }),
  // Sem lance: "—" nas duas.
  linha({ id: 'c2', emp: 'KIA', grupo: 1654, cota: 5491, credito: '90000.00', imposto1_manual: '900.00' }),
]
function mundo(user, { aba = 'consorcio', query = {}, hash = '' } = {}) {
  const w = {
    user,
    metas: [],
    enderecos: [],
    chamadas: [],
    route: Vue.reactive({ path: `/financeiro/contas/${aba}`, params: { aba }, query, hash }),
  }
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push(`${metodo} ${url}`)
    await new Promise((r) => setTimeout(r, 0))
    if (url === '/api/financeiro/consorcio' && metodo === 'GET') return JSON.parse(JSON.stringify(LINHAS))
    if (url === '/api/financeiro/consorcio/imposto' && metodo === 'GET') return { percentual: 7 }
    if (url.startsWith('/api/bancos/opcoes')) return []
    throw Object.assign(new Error('404'), { statusCode: 404, data: { detail: `rota de teste não prevista: ${metodo} ${url}` } })
  }
  return w
}

const esperar = async (n = 20) => {
  for (let i = 0; i < n; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}

;(async () => {
  // ---------------------------------------------------------------- a ordem das abas
  {
    assert.deepEqual(NAV.TABS_CONTAS.map((t) => [t.to, t.label]), [
      ['/financeiro/contas/gerente', 'Gerente'],
      ['/financeiro/contas/consorcio', 'Consórcio'],
      ['/financeiro/contas/pagar', 'Pagar'],
      ['/financeiro/contas/receber', 'Receber'],
    ], 'Gerente | Consórcio | Pagar | Receber')
    const depois = NAV.TABS_CONTAS.slice(1).map((t) => t.label)
    assert.deepEqual(depois, [...depois].sort((a, b) => a.localeCompare(b, 'pt-BR')), 'depois do Gerente, em A–Z')
    const consorcio = NAV.TABS_CONTAS[1]
    assert.equal(consorcio.resource, 'financeiro_consorcio', 'a permissão de antes')
    assert.ok(!consorcio.adminOnly && !consorcio.ponto, 'sem trava de administrador e sem bolinha')
    assert.equal(NAV.TABS_CONTAS[0].adminOnly, true, 'Gerente: só administrador')
    // M-974: Pagar e Receber com caixinhas próprias nos grupos (não mais só do administrador).
    assert.deepEqual([NAV.TABS_CONTAS[2], NAV.TABS_CONTAS[3]].map((t) => [t.resource, !!t.adminOnly]),
      [['financeiro_pagar', false], ['financeiro_receber', false]], 'Pagar e Receber: a caixinha de cada uma')
    const rotulos = (u) => NAV.allowedTabs(NAV.TABS_CONTAS, u).map((t) => t.label)
    assert.deepEqual(rotulos(ADMIN), ['Gerente', 'Consórcio', 'Pagar', 'Receber'])
    assert.deepEqual(rotulos(SO_CONSORCIO), ['Consórcio'])
    assert.deepEqual(rotulos(SO_VER), ['Consórcio'])
    assert.deepEqual(rotulos({ role: 'user', status: 'active', permissions: { financeiro_pagar: { view: true } } }), ['Pagar'])
    for (const u of SEM) assert.deepEqual(rotulos(u), [], JSON.stringify(u))
    console.log('PASS abas: Gerente | Consórcio | Pagar | Receber; o Consórcio com a permissão de antes')
  }

  // ---------------------------------------------------------------- os endereços
  {
    // O antigo: /financeiro/consorcio → a aba, com a query e o hash, sem ficar no histórico.
    const velho = metaDe('../pages/financeiro/consorcio.vue')
    assert.equal(velho.path, undefined, 'o endereço é o de sempre (/financeiro/consorcio)')
    assert.equal(velho.middleware.length, 1)
    assert.equal(velho.permission, undefined, 'a permissão é conferida na Contas (sem 403 antes de levar)')
    for (const [query, hash] of [[{}, ''], [{ busca: 'KIA', x: ['1', '2'] }, '#topo']]) {
      assert.deepEqual(velho.middleware[0]({ path: '/financeiro/consorcio', params: {}, query, hash }).navigateTo,
        [{ path: '/financeiro/contas/consorcio', query, hash }, { replace: true }])
    }
    assert.match(ler('../pages/financeiro/consorcio.vue'), /<template>\s*<div \/>\s*<\/template>/, 'a página antiga não desenha nada')

    // A Contas.
    const meta = metaDe('../pages/financeiro/contas.vue')
    assert.equal(meta.path, '/financeiro/contas/:aba(gerente|consorcio|pagar|receber)?')
    assert.equal(meta.middleware.length, 1)
    assert.ok(!meta.middleware.includes('admin'), 'sem o middleware "admin" (o Consórcio não é só do administrador)')
    const entrada = (user, aba, query = { a: '1' }, hash = '#h') => {
      G = mundo(user)
      return meta.middleware[0]({ params: aba ? { aba } : {}, query, hash, path: `/financeiro/contas${aba ? `/${aba}` : ''}` })
    }
    // Administrador: sem aba, o Gerente (M-800); com aba, fica.
    assert.deepEqual(entrada(ADMIN, undefined).navigateTo, [{ path: '/financeiro/contas/gerente', query: { a: '1' }, hash: '#h' }, { replace: true }])
    for (const aba of ['gerente', 'consorcio', 'pagar', 'receber']) assert.equal(entrada(ADMIN, aba), undefined, `admin ${aba}`)
    // Só o Consórcio: qualquer outra aba (e sem aba) leva à aba Consórcio, com a query e o hash.
    for (const u of [SO_CONSORCIO, SO_VER]) {
      for (const aba of [undefined, 'gerente', 'pagar', 'receber']) {
        assert.deepEqual(entrada(u, aba, { gerente: 'resumo' }, '#x').navigateTo,
          [{ path: '/financeiro/contas/consorcio', query: { gerente: 'resumo' }, hash: '#x' }, { replace: true }], `${aba} → consorcio`)
      }
      assert.equal(entrada(u, 'consorcio'), undefined, 'na aba Consórcio, fica')
    }
    // M-974: só a Pagar → vai à Pagar de qualquer outra; Pagar e Receber → fica nas duas; com o
    // Consórcio também, sem aba vai à 1ª da fileira (Consórcio). O Gerente segue só do administrador.
    const SO_PAGAR = { role: 'user', status: 'active', permissions: { financeiro_pagar: { view: true } } }
    for (const aba of [undefined, 'gerente', 'consorcio', 'receber']) {
      assert.deepEqual(entrada(SO_PAGAR, aba, {}, '').navigateTo,
        [{ path: '/financeiro/contas/pagar', query: {}, hash: '' }, { replace: true }], `só Pagar: ${aba} → pagar`)
    }
    assert.equal(entrada(SO_PAGAR, 'pagar'), undefined, 'só Pagar: na Pagar, fica')
    const PAGAR_RECEBER = { role: 'user', status: 'active', permissions: { financeiro_pagar: { view: true }, financeiro_receber: { view: true } } }
    for (const aba of ['pagar', 'receber']) assert.equal(entrada(PAGAR_RECEBER, aba), undefined, `Pagar+Receber: ${aba}`)
    assert.deepEqual(entrada(PAGAR_RECEBER, 'gerente', {}, '').navigateTo[0].path, '/financeiro/contas/pagar')
    const TRES = { role: 'user', status: 'active', permissions: { ...PAGAR_RECEBER.permissions, financeiro_consorcio: { view: true } } }
    assert.deepEqual(entrada(TRES, undefined, {}, '').navigateTo[0].path, '/financeiro/contas/consorcio')
    // Caixinha torta ("true" em texto, view false) não abre a aba.
    for (const view of ['true', false, 1]) {
      assert.deepEqual(entrada({ role: 'user', status: 'active', permissions: { financeiro_pagar: { view } } }, 'pagar').navigateTo, ['/403'], `view ${view}`)
    }
    // Sem o "ver" do Consórcio: 403 em todas, como antes (a Contas só do administrador; o Consórcio,
    // o middleware `permission`).
    for (const u of SEM) {
      for (const aba of [undefined, 'gerente', 'consorcio', 'pagar', 'receber']) {
        assert.deepEqual(entrada(u, aba).navigateTo, ['/403'], `${JSON.stringify(u.permissions)} ${aba}`)
      }
    }
    // O menu de antes do Consórcio (Financeiro › Consórcio) saiu; o item Contas leva cada um à sua aba
    // (as travas do menu: tests/menu-configuracoes-integracoes.cjs).
    const menu = ler('../components/AppSidebar.vue')
    assert.doesNotMatch(menu, /to: '\/financeiro\/consorcio'/)
    assert.match(menu, /to: allowedTabs\(TABS_CONTAS, auth\.user\)\[0\]\?\.to \?\? '\/financeiro\/contas\/consorcio'/)
    console.log('PASS endereços: /financeiro/consorcio → a aba (query e hash, replace); só o Consórcio → a aba; sem permissão, 403')
  }

  // ---------------------------------------------------------------- a página montada
  const Pagina = componente('../pages/financeiro/contas.vue')
  const Consorcio = componente('../components/ContasConsorcio.vue')
  const pecas = {
    SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue'),
    SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue'),
    SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue'),
  }
  async function montar(w) {
    G = w
    const montados = []
    const el = document.createElement('div')
    document.body.appendChild(el)
    const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
    const avisos = []
    app.config.warnHandler = (msg) => { avisos.push(msg) }
    registrarTopo(app, { user: w.user, rota: w.route.path })
    app.component('GerenteArea', { setup: () => { montados.push('GerenteArea'); return () => Vue.h('div', { 'data-stub': 'gerente' }) } })
    app.component('ContasTabela', { props: ['tipo'], setup: (p) => { montados.push(`ContasTabela:${p.tipo}`); return () => Vue.h('div', { 'data-stub': 'tabela' }) } })
    app.component('ContasConsorcio', { setup: () => { montados.push('ContasConsorcio'); return () => Vue.h(Consorcio) } })
    app.component('PageHeader', { props: ['title'], setup: (p) => () => Vue.h('h2', { 'data-pageheader': '' }, p.title) })
    for (const [nome, c] of Object.entries(pecas)) app.component(nome, c)
    app.mount(el)
    await esperar()
    const abas = () => [...el.querySelectorAll('a.aba-padrao')].map((a) => `${texto(a)}${a.classList.contains('aba-ativa') ? '*' : ''}`)
    const cabecalho = () => [...el.querySelectorAll('thead th')].slice(1).map(texto)
    return { el, montados, avisos, abas, cabecalho, fechar: () => { app.unmount(); el.remove() } }
  }
  const SO_TELA_DO_CONSORCIO = (c) => /^(GET|POST|PATCH|PUT|DELETE) \/api\/(financeiro\/consorcio(\/|$)|bancos\/opcoes)/.test(c)

  {
    // Quem não é administrador e só tem o Consórcio: só a aba Consórcio, marcada; a tela de verdade.
    localStorage.clear()
    const w = mundo(SO_CONSORCIO)
    const t = await montar(w)
    assert.equal(texto(t.el.querySelector('h1')), 'Contas', 'o título é o da Contas')
    assert.equal(t.el.querySelector('[data-pageheader]'), null, 'a aba Consórcio não tem título próprio')
    assert.deepEqual(t.abas(), ['Consórcio*'], 'só a aba Consórcio (a fileira aparece mesmo com uma)')
    assert.equal(t.el.querySelector('a.aba-padrao').getAttribute('href'), '/financeiro/contas/consorcio')
    assert.deepEqual(t.montados, ['ContasConsorcio'], 'nada do Gerente, da Pagar ou da Receber é montado')
    assert.ok(t.el.querySelector('[data-barra-consorcio]'), 'a barra do Consórcio')
    assert.equal(t.el.querySelectorAll('tbody [data-coluna="selecao"]').length, 2, 'as cotas do servidor')
    assert.ok(w.chamadas.length >= 2, 'a tela leu o servidor')
    assert.deepEqual(w.chamadas.filter((c) => !SO_TELA_DO_CONSORCIO(c)), [], 'só as rotas do Consórcio')
    assert.ok(w.chamadas.includes('GET /api/financeiro/consorcio'))
    assert.ok(w.chamadas.includes('GET /api/financeiro/consorcio/imposto'))
    // O % e o exemplo da M-806 (1513/143 com 7%).
    assert.equal(t.el.querySelector('[data-imposto-campo]').value, '7')
    const tr = [...t.el.querySelectorAll('tbody tr')].find((x) => x.querySelector('[data-coluna="selecao"]') && texto(x.querySelector('[data-celula="cota"]')) === '143')
    assert.ok(tr, 'a cota 143')
    assert.match(texto(tr.querySelector('[data-celula="imposto7"]')), /9\.173,01/)
    assert.match(texto(tr.querySelector('[data-celula="credito_liquido"]')), /51\.106,75/)
    assert.deepEqual(w.enderecos, [], 'nada muda no endereço')
    t.fechar()

    // Com ?gerente= no endereço (veio de /financeiro/contas?gerente=resumo): sai, como nas outras abas.
    const w2 = mundo(SO_CONSORCIO, { query: { gerente: 'resumo', x: '1' } })
    const t2 = await montar(w2)
    assert.deepEqual(w2.enderecos.map((r) => r.query), [{ x: '1' }])
    assert.deepEqual(t2.montados, ['ContasConsorcio'])
    t2.fechar()
    console.log('PASS só o Consórcio: a aba sozinha, a tela de verdade, só as rotas do Consórcio')
  }

  {
    // O administrador na aba Consórcio: as 4 abas, o Consórcio marcado, a mesma tela.
    localStorage.clear()
    const w = mundo(ADMIN)
    const t = await montar(w)
    assert.deepEqual(t.abas(), ['Gerente', 'Consórcio*', 'Pagar', 'Receber'])
    assert.deepEqual([...t.el.querySelectorAll('a.aba-padrao')].map((a) => a.getAttribute('href')),
      ['/financeiro/contas/gerente', '/financeiro/contas/consorcio', '/financeiro/contas/pagar', '/financeiro/contas/receber'])
    assert.deepEqual(t.montados, ['ContasConsorcio'], 'na aba Consórcio, só o Consórcio')
    assert.deepEqual(w.chamadas.filter((c) => !SO_TELA_DO_CONSORCIO(c)), [])
    t.fechar()
    // E nas outras abas o Consórcio não é montado nem chamado.
    for (const [aba, esperado] of [['gerente', 'GerenteArea'], ['pagar', 'ContasTabela:pagar'], ['receber', 'ContasTabela:receber']]) {
      const wa = mundo(ADMIN, { aba })
      const ta = await montar(wa)
      assert.deepEqual(ta.montados, [esperado], aba)
      assert.deepEqual(wa.chamadas, [], `${aba}: nada do Consórcio no servidor`)
      ta.fechar()
    }
    console.log('PASS administrador: as 4 abas; cada aba monta só a sua tela')
  }

  {
    // A moldura da tabela (computador): desconta o topo, o título "Contas", a fileira de abas e a
    // altura DE VERDADE da barra. 218px + 28px (a barra numa linha) = 246px; medido na prévia a
    // 1440×900: a tabela acaba no mesmo lugar da tela antiga (874px), sem a página rolar. A 1366px
    // com o menu aberto a barra (com o quadro do %) quebra em 2 linhas: a moldura encolhe junto.
    const fonte = ler('../components/ContasConsorcio.vue')
    assert.match(fonte, /<div ref="barraEl" class="flex flex-wrap items-center gap-2" data-barra-consorcio>/)
    assert.match(fonte, /class="mt-\[13px\] overflow-auto rounded border-\[0\.75px\] scroll-pt-10 lg:max-h-\[max\(240px,calc\(100vh-218px-var\(--barra-consorcio,28px\)\)\)\]" :style="\{ '--barra-consorcio': `\$\{alturaBarra\}px` \}" data-moldura/)
    const observadores = []
    globalThis.ResizeObserver = class {
      constructor(fn) { this.fn = fn; this.alvos = []; observadores.push(this) }
      observe(el) { this.alvos.push(el) }
      disconnect() { this.desligado = true }
    }
    localStorage.clear()
    const t = await montar(mundo(ADMIN))
    const barra = t.el.querySelector('[data-barra-consorcio]')
    const moldura = t.el.querySelector('[data-moldura]')
    assert.equal(moldura.style.getPropertyValue('--barra-consorcio'), '28px', 'sem medir: uma linha')
    const obs = observadores.find((o) => o.alvos.includes(barra))
    assert.ok(obs, 'a barra é observada')
    barra.getBoundingClientRect = () => ({ height: 64 })
    obs.fn([])
    await esperar()
    assert.equal(moldura.style.getPropertyValue('--barra-consorcio'), '64px', 'a barra em 2 linhas: a moldura desconta 64px')
    barra.getBoundingClientRect = () => ({ height: 28 })
    obs.fn([])
    await esperar()
    assert.equal(moldura.style.getPropertyValue('--barra-consorcio'), '28px')
    t.fechar()
    assert.ok(obs.desligado, 'ao sair da aba, para de observar')
    delete globalThis.ResizeObserver
    console.log('PASS moldura: desconta a altura de verdade da barra (sem rolagem dupla)')
  }

  {
    // O Layout guardado neste navegador: as mesmas chaves; o "Imposto" herda o do "Imposto 7%".
    const ORDEM_FABRICA = ['Banco', 'Crédito', 'Empresa', 'Grupo', 'Cota', 'Alienação', 'NF', 'Parcela a pagar', 'Lance', 'Imposto',
      'Valor parc.', 'Devedor', 'Atualizado', 'Finalizado', 'Crédito líquido', 'Fundo de reserva', 'Observação']
    localStorage.clear()
    let t = await montar(mundo(SO_CONSORCIO))
    assert.deepEqual(t.cabecalho(), ORDEM_FABRICA, 'sem nada guardado, a de fábrica')
    assert.deepEqual(Object.keys(localStorage), [], 'montar não grava nada')
    t.fechar()

    // O "Imposto 7%" escondido antes: o "Imposto" continua escondido; um "Imposto 1%" escondido não
    // atrapalha (a coluna não existe mais).
    localStorage.clear()
    localStorage.setItem('consorcio.colunasOcultas', 'imposto7,imposto1_manual,nf')
    t = await montar(mundo(SO_CONSORCIO))
    assert.deepEqual(t.cabecalho(), ORDEM_FABRICA.filter((n) => !['Imposto', 'NF'].includes(n)))
    assert.equal(localStorage.getItem('consorcio.colunasOcultas'), 'imposto7,imposto1_manual,nf', 'o guardado fica como estava')
    t.fechar()

    // A ordem guardada com o "Imposto 7%" em 1º e o "Imposto 1%" no meio: o "Imposto" em 1º, o resto
    // na ordem guardada; o "imposto1_manual" é ignorado.
    const CHAVES = ['banco', 'credito', 'emp', 'grupo', 'cota', 'alienacao', 'nf', 'parc_a_pagar', 'lance', 'imposto7',
      'valor_parc', 'devedor', 'atualizado', 'finalizado', 'credito_liquido', 'fundo_reserva', 'obs']
    const fonteTela = ler('../components/ContasConsorcio.vue')
    const colunas = fonteTela.slice(fonteTela.indexOf('const COLUNAS'), fonteTela.indexOf('\n]\n', fonteTela.indexOf('const COLUNAS')))
    assert.deepEqual([...colunas.matchAll(/\{ chave: '([a-z0-9_]+)', rotulo:/g)].map((m) => m[1]), CHAVES, 'as chaves das colunas')
    const resto = CHAVES.filter((c) => c !== 'imposto7')
    const guardada = ['imposto7', ...resto.slice(0, 5), 'imposto1_manual', ...resto.slice(5)]
    localStorage.clear()
    localStorage.setItem('consorcio.colunasOrdem', JSON.stringify(guardada))
    t = await montar(mundo(SO_CONSORCIO))
    assert.deepEqual(t.cabecalho(), ['Imposto', ...ORDEM_FABRICA.filter((n) => n !== 'Imposto')])
    assert.equal(localStorage.getItem('consorcio.colunasOrdem'), JSON.stringify(guardada), 'o guardado fica como estava')
    assert.deepEqual(Object.keys(localStorage).sort(), ['consorcio.colunasOrdem'])
    t.fechar()
    // As chaves no código (iguais às de antes da M-805).
    const fonte = ler('../components/ContasConsorcio.vue')
    assert.match(fonte, /const CHAVE_COLUNAS_OCULTAS = 'consorcio\.colunasOcultas'/)
    assert.match(fonte, /const CHAVE_COLUNAS_ORDEM = 'consorcio\.colunasOrdem'/)
    assert.match(fonte, /\{ chave: 'imposto7', rotulo: 'Imposto', /, 'o Imposto com a chave do Imposto 7%')
    localStorage.clear()
    console.log('PASS Layout: as mesmas chaves; o Imposto herda o do Imposto 7%; o Imposto 1% guardado é ignorado')
  }

  {
    // O nome "Consórcio": na tela de Permissões (o mesmo de antes) e no Histórico (também o endereço novo).
    assert.match(ler('../composables/useCan.ts'), /financeiro_consorcio: 'Consórcio',/)
    const nomes = ler('../../api/app/historico/nomes.py')
    assert.match(nomes, /"\/financeiro\/contas\/consorcio": "Financeiro › Contas › Consórcio",/)
    assert.match(nomes, /"\/financeiro\/consorcio": "Financeiro › Contas › Consórcio",/)
    assert.match(nomes, /"\/api\/financeiro\/consorcio": "Financeiro › Contas › Consórcio",/)
    // O prefixo mais comprido ganha: a aba é a Consórcio, não a "Financeiro › Contas" (o teste da API
    // confere o evento gravado).
    assert.match(nomes, /def _por_prefixo[\s\S]*?len\(prefixo\) > len\(melhor\[0\]\)/)
    console.log('PASS nomes: "Consórcio" nas Permissões e no Histórico')
  }

  console.log('contas-consorcio-m805: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
