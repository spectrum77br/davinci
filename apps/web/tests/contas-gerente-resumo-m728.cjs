// Run from apps/web: node tests/contas-gerente-resumo-m728.cjs
// M-728 (10/12/2026; pedido do dono): Financeiro › Contas › Gerente (Tarefas e Resumo, a mesma tela da
// Vendas › Gerente) com a lista PRÓPRIA da Contas (area = 'contas'), só do administrador. Aqui, o lado
// da página e do Resumo (a lista de tarefas tem o teste dela). O que estas travas protegem:
//  - lib/gerentes.ts: a Contas é área do Gerente; só o administrador vê (quem tem as permissões do
//    Financeiro, da Vendas ou da Marketing não); as frases da lista vazia;
//  - as abas: Gerente | Consórcio | Pagar | Receber (M-800: o Gerente em 1º; M-805: o Consórcio); o
//    Gerente só do administrador, sem bolinha;
//  - a página: /financeiro/contas/gerente, e /financeiro/contas sem aba leva a ela (M-800, com a query:
//    /financeiro/contas?gerente=resumo abre o Resumo); ?gerente=resumo abre o Resumo (o F5 e o sino, também com a
//    página já aberta); escolher a sub-aba grava no endereço; fora do Gerente o ?gerente= sai; o
//    GerenteArea com area="contas"; Pagar e Receber, a tabela de sempre;
//  - o GerenteArea da Contas: as sub-abas para o administrador, "Sem acesso" para os outros, sem ler os
//    centros da Vendas; M-823 (Eduardo 12/12/2026): + a sub-aba Chamados (os chamados de origem Contas);
//  - Resumo (o PrecosResumo DE VERDADE num DOM do jsdom, servidor dublê): uma leitura só, ?area=contas,
//    sem centro da Vendas; a barra Centro de custo ▾ | Agente ▾ | Equipes ▾ | Data ▾ | Layout ▾ | Excel
//    | Atualizar … "N linha(s)"; as colunas Centro de custo | Agente | Equipe | Tarefa | Data e hora |
//    Resumo | Erro | Melhoria (sem Plataforma e Conta); os filtros; o Layout; o Excel; a melhoria
//    gravada fica com o Centro de custo e o Agente da linha; vazio, a frase.
// Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/financeiro/contas/gerente',
  pretendToBeVisual: true,
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
globalThis.localStorage = window.localStorage
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo } = require('./topo-cadastros.cjs')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const semComentarios = (h) => h.replace(/<!--[\s\S]*?-->/g, '')

// ---------------------------------------------------------------- módulos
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
    setup(_p, { slots }) {
      const pop = Vue.inject(CHAVE_POPOVER)
      return () => (slots.default?.() ?? []).map((v) => Vue.cloneVNode(v, { onClick: () => pop.alternar() }))
    },
  },
  PopoverPortal: { setup: (_p, { slots }) => () => slots.default?.() },
  PopoverContent: {
    inheritAttrs: false,
    setup(_p, { slots, attrs }) {
      const pop = Vue.inject(CHAVE_POPOVER)
      const limpos = () => Object.fromEntries(Object.entries(attrs).filter(([k]) => !['side', 'align', 'side-offset', 'sideOffset', 'collision-padding', 'collisionPadding'].includes(k)))
      return () => (pop.estaAberto.value ? Vue.h('div', limpos(), slots.default?.()) : null)
    },
  },
}
const planilhas = []
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === 'reka-ui') return reka
  if (nome.endsWith('.css')) return {}
  if (nome === '~/lib/date') return { isoToday: () => '2026-12-10', isoDateBrt: () => '2026-12-10' }
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    if (nome === '~/lib/planilhaXlsx') {
      const gerar = exp.gerarXlsx
      exp.gerarXlsx = (linhas, aba) => {
        planilhas.push({ linhas, aba })
        return gerar(linhas, aba)
      }
    }
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const baixados = []
globalThis.URL.createObjectURL = () => 'blob:teste'
globalThis.URL.revokeObjectURL = () => {}
window.HTMLAnchorElement.prototype.click = function () { baixados.push(this.download) }

let G = null
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useIsAdmin: () => Vue.computed(() => G.user.role === 'admin'),
  useToasts: () => ({ error: (...a) => assert.fail(`aviso de erro: ${a.join(' ')}`), success() {}, info() {}, warning() {} }),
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
const Resumo = componente('../components/PrecosResumo.vue')
// M-828 (13/12/2026): o Resumo ganhou o excluir em massa (a peça comum, M-550) e o símbolo da plataforma.
const Barra = componente('../components/SelecaoLoteBarra.vue')
const Caixa = componente('../components/SelecaoLoteCaixa.vue')
const Resultado = componente('../components/SelecaoLoteResultado.vue')
const GERENTES = requerer('~/lib/gerentes')
const NAV = requerer('~/lib/navGroups')

// ---------------------------------------------------------------- o servidor dublê (só o Resumo)
function mundo({ resumo = [] } = {}) {
  const w = { user: { role: 'admin' }, chamadas: [], resumo }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    if (url.startsWith('/api/pricing/resumo?') && metodo === 'GET') return { linhas: JSON.parse(JSON.stringify(w.resumo)), cortado: false }
    // Gravar a melhoria: o servidor devolve a linha sem o Centro de custo e o Agente (o padrão null).
    // M-828 (13/12/2026): a rota nova da Melhoria da equipe (o campo `melhoria_equipe`).
    const melhoria = /^\/api\/pricing\/resumo\/([^/]+)\/melhoria-equipe$/.exec(url)
    if (melhoria && metodo === 'PATCH') {
      const l = JSON.parse(JSON.stringify(w.resumo.find((x) => x.id === melhoria[1])))
      return { ...l, centro_custo: null, agente: null, melhoria_equipe: opts.body.melhoria_equipe || null, melhoria_equipe_por_nome: 'adm', melhoria_equipe_em: '2026-12-10T13:00:00-03:00' }
    }
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
async function montar(w, Comp, props) {
  G = w
  planilhas.length = 0
  baixados.length = 0
  window.localStorage.clear()
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Comp, props) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('SelecaoLoteBarra', Barra)
  app.component('SelecaoLoteCaixa', Caixa)
  app.component('SelecaoLoteResultado', Resultado)
  // M-828 (13/12/2026): a célula Plataforma mostra o símbolo (PlataformaSimbolo, auto-import do Nuxt): aqui, um dublê.
  app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho', 'decorativo', 'simbolo'], setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma }) })
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  return { el, $, $$, clicar, fechar: () => { app.unmount(); el.remove() } }
}
const VAZIO_TAREFAS = GERENTES.fraseTarefasVazia('contas')
const VAZIO_RESUMO = GERENTES.fraseResumoVazio('contas')

;(async () => {
  // ---------- lib/gerentes.ts: a Contas, só o administrador; as frases
  {
    const p = (permissions, role = 'user', extra = {}) => ({ role, permissions, ...extra })
    assert.equal(GERENTES.ehAreaGerente('contas'), true)
    assert.equal(GERENTES.podeVerGerente(p({}, 'admin'), 'contas'), true)
    assert.equal(GERENTES.podeVerTarefas(p({}, 'admin'), 'contas'), true)
    assert.equal(GERENTES.podeVerResumo(p({}, 'admin'), 'contas'), true)
    const tudo = { view: true, edit: true, create: true, delete: true }
    for (const [nome, pessoa] of [
      ['faturas e valuation (tudo)', p({ faturas: tudo, valuation: tudo })],
      ['Gerente da Vendas', p({ tabela_precos_tarefas: { view: true }, tabela_precos: { view: true } })],
      ['Gerente da Marketing', p({ marketing_criativos: { view: true } })],
      ['Gerente da Conciliação', p({ conciliacao: { view: true } })],
      ['Gerente do Estoque', p({}, 'user', { erp: true, erp_movimentacao: true, erp_produtos: true })],
      ['nada', p({})],
    ]) {
      assert.equal(GERENTES.podeVerGerente(pessoa, 'contas'), false, nome)
      assert.equal(GERENTES.podeVerTarefas(pessoa, 'contas'), false, nome)
      assert.equal(GERENTES.podeVerResumo(pessoa, 'contas'), false, nome)
    }
    assert.equal(GERENTES.podeVerGerente(null, 'contas'), false)
    assert.equal(VAZIO_TAREFAS, 'Nenhuma tarefa da Contas ainda. Use Incluir para criar a primeira.')
    assert.equal(VAZIO_RESUMO, 'Nenhuma linha. O resumo aparece quando as tarefas da Contas forem feitas.')
    assert.ok(GERENTES.AREAS_SEM_CENTRO_WEB.includes('contas'), 'sem o centro da Vendas')
    console.log('PASS lib/gerentes: Contas = só o administrador; frases')
  }

  // ---------- as abas: Gerente | Consórcio | Pagar | Receber (M-800: o Gerente em 1º; M-805: o Consórcio)
  {
    assert.deepEqual(NAV.TABS_CONTAS.map((t) => [t.label, t.to, !!t.adminOnly, t.ponto ?? null]), [
      ['Gerente', '/financeiro/contas/gerente', true, null],
      ['Consórcio', '/financeiro/contas/consorcio', false, null],
      // M-974: Pagar e Receber pelas caixinhas dos grupos (financeiro_pagar / financeiro_receber).
      ['Pagar', '/financeiro/contas/pagar', false, 'contas'],
      ['Receber', '/financeiro/contas/receber', false, null],
    ])
    assert.deepEqual(NAV.allowedTabs(NAV.TABS_CONTAS, { role: 'admin', permissions: {} }).map((t) => t.label), ['Gerente', 'Consórcio', 'Pagar', 'Receber'])
    const tudo = { view: true, edit: true }
    assert.equal(NAV.allowedTabs(NAV.TABS_CONTAS, { role: 'user', permissions: { faturas: tudo, valuation: tudo, tabela_precos_tarefas: tudo } }).length, 0, 'as caixinhas de outras telas não abrem a Contas')
    assert.deepEqual(NAV.allowedTabs(NAV.TABS_CONTAS, { role: 'user', permissions: { financeiro_pagar: tudo, financeiro_receber: tudo } }).map((t) => t.label), ['Pagar', 'Receber'], 'o Gerente segue só do administrador')
    console.log('PASS abas: Gerente | Consórcio | Pagar | Receber (Gerente só administrador, sem bolinha)')
  }

  // ---------- a página: /financeiro/contas/gerente; ?gerente=tarefas|resumo
  {
    const rel = '../pages/financeiro/contas.vue'
    const filename = path.resolve(__dirname, rel)
    const { descriptor } = parse(ler(rel), { filename })
    const compiled = compileTemplate({ source: descriptor.template.content, filename, id: 'contas', compilerOptions: { isTS: true } })
    assert.deepEqual(compiled.errors, [])
    const script = compileScript(descriptor, { id: 'contas' })
    const render = (() => { const c = {}; new Function('exports', 'require', transpile(compiled.code))(c, require); return c.render })()
    const nomes = Object.keys(script.bindings).filter((n) => new RegExp(`^(?:const|let|function|async function) ${n}\\b`, 'm').test(descriptor.scriptSetup.content))
    const fonte = descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
    const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
    const metas = []
    // Quem está logado (o middleware da página lê; M-805).
    let quem = { role: 'admin', permissions: {} }
    // O roteador de mentira: o replace muda o endereço depois (como o de verdade).
    async function pagina(aba, query = {}) {
      const route = Vue.reactive({ path: aba ? `/financeiro/contas/${aba}` : '/financeiro/contas', params: aba ? { aba } : {}, query, hash: '' })
      const enderecos = []
      // O onMounted só roda no navegador (nunca na montagem do servidor): o teste chama `montar()`.
      const aoMontar = []
      const params = {
        computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, onMounted: (fn) => { aoMontar.push(fn) },
        TABS_CONTAS: NAV.TABS_CONTAS,
        allowedTabs: NAV.allowedTabs, // M-974: o middleware usa a regra da fileira
        useRoute: () => route,
        useRouter: () => ({ replace: async (r) => { enderecos.push(r.query); await Promise.resolve(); route.query = r.query } }),
        navigateTo: (...a) => ({ navigateTo: a }),
        definePageMeta: (m) => { metas.push(m) },
        useAuthStore: () => ({ user: quem }),
      }
      const estado = await new AsyncFunction(...Object.keys(params), `${transpile(fonte, ts.ModuleKind.ESNext)}\nreturn { ${nomes.join(', ')} }`)(...Object.values(params))
      const html = async () => {
        const app = Vue.createSSRApp({ setup: () => ({ ...estado, TABS_CONTAS: NAV.TABS_CONTAS }), render })
        app.config.warnHandler = () => {}
        registrarTopo(app, { user: { role: 'admin', permissions: {} }, rota: route.path })
        app.component('GerenteArea', { props: ['area', 'aba'], setup: (p) => () => Vue.h('div', { 'data-stub-gerente': p.area, 'data-aba': p.aba }) })
        app.component('ContasTabela', { props: ['tipo'], setup: (p) => () => Vue.h('div', { 'data-stub-tabela': p.tipo }) })
        return semComentarios(await renderToString(app))
      }
      const abas = async () => [...(await html()).matchAll(/<a href="[^"]*" class="aba-padrao shrink-0( aba-ativa)?"[^>]*>\s*([^<]*?)\s*<\/a>/g)].map((b) => `${b[2]}${b[1] ? '*' : ''}`)
      const montar = async () => { for (const fn of aoMontar) fn(); await esperar() }
      return { route, estado, enderecos, html, abas, montar }
    }

    // O endereço da página e o redirecionamento sem aba (o ?gerente= vai junto, como o resto).
    await pagina('pagar')
    const meta = metas.at(-1)
    assert.equal(meta.path, '/financeiro/contas/:aba(gerente|consorcio|pagar|receber)?')
    // M-800: sem aba, o administrador vai ao Gerente, com a query e o hash (?gerente=resumo abre o Resumo).
    // Quem não é administrador: tests/contas-consorcio-m805.cjs.
    assert.equal(meta.middleware.length, 1)
    const entrada = meta.middleware[0]
    assert.deepEqual(entrada({ params: {}, query: { gerente: 'resumo' }, hash: '#x' }).navigateTo,
      [{ path: '/financeiro/contas/gerente', query: { gerente: 'resumo' }, hash: '#x' }, { replace: true }])
    for (const aba of ['gerente', 'consorcio', 'pagar', 'receber']) assert.equal(entrada({ params: { aba }, query: {}, hash: '' }), undefined, aba)
    quem = { role: 'user', permissions: { faturas: { view: true, edit: true } } }
    assert.deepEqual(entrada({ params: { aba: 'gerente' }, query: {}, hash: '' }).navigateTo, ['/403'], 'só administrador')
    quem = { role: 'admin', permissions: {} }

    // O link do sino (e o F5): ?gerente=resumo abre o Resumo; a aba Gerente marcada; sem a tabela.
    const sino = await pagina('gerente', { gerente: 'resumo' })
    assert.deepEqual(await sino.abas(), ['Gerente*', 'Consórcio', 'Pagar', 'Receber'])
    assert.equal(sino.estado.gerenteAba.value, 'resumo')
    assert.match(await sino.html(), /<div data-stub-gerente="contas" data-aba="resumo"><\/div>/)
    assert.doesNotMatch(await sino.html(), /data-stub-tabela/, 'só o Gerente embaixo')
    // M-823: ?gerente=chamados abre a sub-aba Chamados.
    const ch = await pagina('gerente', { gerente: 'chamados' })
    assert.equal(ch.estado.gerenteAba.value, 'chamados')
    assert.match(await ch.html(), /<div data-stub-gerente="contas" data-aba="chamados"><\/div>/)
    // Sem ?gerente (ou com um estranho): Tarefas.
    assert.equal((await pagina('gerente')).estado.gerenteAba.value, 'tarefas')
    assert.equal((await pagina('gerente', { gerente: 'xyz' })).estado.gerenteAba.value, 'tarefas')
    // Pagar e Receber: a tabela de sempre, sem o Gerente.
    for (const aba of ['pagar', 'receber']) {
      const p = await pagina(aba)
      const h = await p.html()
      assert.match(h, new RegExp(`<div data-stub-tabela="${aba}"></div>`))
      assert.doesNotMatch(h, /data-stub-gerente/)
      assert.equal(p.estado.ehGerente.value, false)
    }
    assert.deepEqual(await (await pagina('receber')).abas(), ['Gerente', 'Consórcio', 'Pagar', 'Receber*'])

    // Escolher a sub-aba grava no endereço (o resto do endereço fica).
    const m = await pagina('gerente', { x: '1' })
    m.estado.gerenteAba.value = 'resumo'
    await esperar()
    assert.deepEqual(m.enderecos, [{ x: '1', gerente: 'resumo' }])
    assert.equal(m.estado.gerenteAba.value, 'resumo')
    assert.match(await m.html(), /data-stub-gerente="contas" data-aba="resumo"/)
    m.estado.gerenteAba.value = 'resumo'
    await esperar()
    assert.equal(m.enderecos.length, 1, 'a mesma sub-aba não mexe no endereço')
    // O sino com a página já aberta (só o ?gerente= muda; a página não é montada de novo).
    m.route.query = { gerente: 'tarefas' }
    await esperar()
    assert.equal(m.estado.gerenteAba.value, 'tarefas')
    m.route.query = { gerente: 'resumo' }
    await esperar()
    assert.equal(m.estado.gerenteAba.value, 'resumo')
    assert.match(await m.html(), /data-stub-gerente="contas" data-aba="resumo"/)
    assert.equal(m.enderecos.length, 1, 'seguir o endereço não grava nada')
    // Sair do Gerente: o ?gerente= sai.
    m.route.query = { x: '1', gerente: 'resumo' }
    m.route.params.aba = 'receber'
    m.route.path = '/financeiro/contas/receber'
    await esperar()
    assert.deepEqual(m.enderecos.at(-1), { x: '1' })
    assert.equal(m.enderecos.length, 2)
    assert.match(await m.html(), /<div data-stub-tabela="receber"><\/div>/)
    // Pelas abas (o link já vem sem o ?gerente=): nada a tirar.
    m.route.params.aba = 'gerente'
    await esperar()
    m.route.params.aba = 'pagar'
    await esperar()
    assert.equal(m.enderecos.length, 2)
    // No Nuxt a página nasce de novo a cada aba (a chave dela é o caminho): quem já CHEGA à Pagar ou
    // à Receber com ?gerente= (ex.: /financeiro/contas?gerente=resumo → /financeiro/contas/pagar,
    // o middleware leva a query junto) também perde o dele, logo ao montar.
    for (const aba of ['pagar', 'receber']) {
      const nova = await pagina(aba, { x: '1', gerente: 'resumo' })
      await esperar()
      await nova.html()
      assert.deepEqual(nova.enderecos, [], `${aba}: na montagem do servidor (SSR) nada muda`)
      await nova.montar()
      assert.deepEqual(nova.enderecos, [{ x: '1' }], `${aba} nasce sem ?gerente`)
    }
    // Já no Gerente (ou fora dele sem ?gerente), montar não mexe no endereço.
    for (const [aba, q] of [['gerente', { gerente: 'resumo' }], ['pagar', { x: '1' }]]) {
      const nova = await pagina(aba, q)
      await nova.montar()
      assert.deepEqual(nova.enderecos, [], `${aba} ${JSON.stringify(q)}`)
    }

    const tpl = descriptor.template.content
    assert.match(tpl, /<GerenteArea v-if="ehGerente" v-model:aba="gerenteAba" area="contas" \/>/)
    assert.match(tpl, /<ContasTabela v-else :key="aba" :tipo="aba" \/>/)
    console.log('PASS página: /financeiro/contas/gerente; ?gerente=tarefas|resumo (F5 e sino); fora do Gerente sem ?gerente=')
  }

  // ---------- o GerenteArea da Contas (Vue SSR): as sub-abas e o "Sem acesso"
  {
    const rel = '../components/GerenteArea.vue'
    const filename = path.resolve(__dirname, rel)
    const { descriptor } = parse(ler(rel), { filename })
    const script = compileScript(descriptor, { id: 'gerente-area', inlineTemplate: false })
    const tpl = compileTemplate({ source: descriptor.template.content, filename, id: 'gerente-area', compilerOptions: { bindingMetadata: script.bindings } })
    assert.deepEqual(tpl.errors, [])
    const tmod = { exports: {} }
    new Function('exports', 'require', transpile(tpl.code))(tmod.exports, (n) => (n === 'vue' ? Vue : require(n)))
    let usuario = null
    const lerCentros = []
    const smod = { exports: {} }
    new Function('module', 'exports', 'require', 'useAuthStore', 'useCentrosDasTarefas', transpile(script.content))(
      smod, smod.exports, (n) => (n === 'vue' ? Vue : n === '~/lib/gerentes' ? GERENTES : require(n)),
      () => ({ user: usuario }), (ler) => { lerCentros.push(ler); return Vue.ref([{ slug: 'celular', nome: 'Celular', segmentId: 's1' }]) },
    )
    const Componente = { ...smod.exports.default, render: tmod.exports.render }
    const stub = (qual) => Vue.defineComponent({
      props: ['area', 'vazio'],
      setup: (p) => () => Vue.h('div', { 'data-stub': qual, 'data-area': p.area, 'data-vazio': p.vazio }),
    })
    async function montarArea(pessoa, props) {
      usuario = pessoa
      const app = Vue.createSSRApp({ render: () => Vue.h(Componente, props) })
      app.component('PrecosTarefas', stub('tarefas'))
      app.component('PrecosResumo', stub('resumo'))
      // M-823: o ChamadosPainel dublê (as props que recebeu).
      app.component('ChamadosPainel', {
        props: ['origens', 'modo', 'origensAbrir'],
        setup: (p) => () => Vue.h('div', { 'data-stub': 'chamados', 'data-origens': p.origens.join(','), 'data-modo': p.modo, 'data-abrir': p.origensAbrir.join(',') }),
      })
      const html = semComentarios(await renderToString(app))
      const sub = [...html.matchAll(/<button[^>]*class="aba-padrao( aba-ativa)?"[^>]*>\s*([^<]*?)\s*<\/button>/g)].map((x) => `${x[2]}${x[1] ? '*' : ''}`)
      return { html, sub }
    }
    let r = await montarArea({ role: 'admin', permissions: {} }, { area: 'contas' })
    // M-823 (Eduardo 12/12/2026): + a sub-aba Chamados depois do Resumo.
    assert.deepEqual(r.sub, ['Tarefas*', 'Resumo', 'Chamados'])
    assert.match(r.html, new RegExp(`<div data-stub="tarefas" data-area="contas" data-vazio="${VAZIO_TAREFAS}"></div>`))
    r = await montarArea({ role: 'admin', permissions: {} }, { area: 'contas', aba: 'resumo' })
    assert.deepEqual(r.sub, ['Tarefas', 'Resumo*', 'Chamados'])
    assert.match(r.html, new RegExp(`<div data-stub="resumo" data-area="contas" data-vazio="${VAZIO_RESUMO}"></div>`))
    r = await montarArea({ role: 'admin', permissions: {} }, { area: 'contas', aba: 'chamados' })
    assert.deepEqual(r.sub, ['Tarefas', 'Resumo', 'Chamados*'])
    assert.match(r.html, /<div data-stub="chamados" data-origens="contas" data-modo="gerente" data-abrir="contas" data-gerente-chamados><\/div>/)
    r = await montarArea({ role: 'user', permissions: { faturas: { view: true, edit: true }, valuation: { view: true } } }, { area: 'contas', aba: 'resumo' })
    assert.deepEqual(r.sub, [])
    assert.doesNotMatch(r.html, /data-stub=/)
    assert.match(r.html, /data-gerente-sem-acesso[^>]*>Sem acesso ao Gerente\.</)
    assert.deepEqual(lerCentros, [false, false, false, false], 'a Contas não lê os centros da Vendas (/api/segments)')
    console.log('PASS GerenteArea: Contas = Tarefas | Resumo | Chamados para o administrador; "Sem acesso" para os outros')
  }

  // ---------- Resumo: ?area=contas sem centro; barra, colunas, filtros, Layout, Excel, melhoria
  {
    const linhaR = (id, centro, agente, o = {}) => ({
      id, lote_id: id, tarefa_id: 't', conta_id: null, plataforma: '', conta: '', equipe: null, tarefa: `Tarefa ${id}`,
      executada_em: '2026-12-10T12:00:00-03:00', modo: 'usuario', resumo: `Resumo ${id}`, erro: true, erro_detalhe: null,
      melhoria: null, melhoria_por_nome: null, melhoria_em: null, marcas: [], redes: [], centro_custo: centro, agente, ...o,
    })
    const w = mundo({ resumo: [
      linhaR('r1', 'Celular, Eletro', 'Fornecedores'),
      linhaR('r2', null, 'hostinguer, vurtr'),
      linhaR('r3', 'Mala', 'Todos', { executada_em: '2026-12-09T08:30:00-03:00' }),
    ] })
    const r = await montar(w, Resumo, { area: 'contas', vazio: VAZIO_RESUMO, departamentos: [{ slug: 'celular', nome: 'Celular', segmentId: 's1' }, { slug: 'eletro', nome: 'Eletro', segmentId: '' }] })
    // Uma leitura só (os centros da Vendas, se vierem, não contam), sem dept e sem segment_id.
    assert.equal(w.chamadas.length, 1)
    const [metodo, url] = w.chamadas[0]
    assert.equal(metodo, 'GET')
    assert.equal(url.split('?')[0], '/api/pricing/resumo')
    assert.deepEqual(Object.fromEntries(new URLSearchParams(url.split('?')[1])), { erro: 'true', area: 'contas' })
    // A barra.
    const barra = r.$('[data-barra-resumo]')
    const botoes = [...barra.querySelectorAll('[data-filtro-barra], [data-filtro-plataforma], [data-filtro-contas], [data-filtro-departamento], [data-filtro-equipe], [data-filtro-data], [data-acao]')]
      .map((b) => b.getAttribute('data-filtro-barra') ?? b.getAttribute('data-acao') ?? b.getAttributeNames().find((n) => n.startsWith('data-filtro')))
    // M-828 (13/12/2026): à direita, a peça do excluir em massa (Selecionar todos, a lixeira, o contador).
    assert.deepEqual(botoes, ['centro', 'agente', 'data-filtro-equipe', 'data-filtro-data', 'layout-resumo', 'excel-resumo', 'atualizar-resumo', 'selecionar-todos', 'excluir-selecionados'])
    assert.deepEqual(r.$$('[data-filtro-barra]').map(texto), ['Centro de custo', 'Agente'])
    for (const fora of ['[data-filtro-plataforma]', '[data-filtro-contas]', '[data-filtro-departamento]']) assert.equal(r.$(fora), null, `sem ${fora}`)
    assert.equal(texto(r.$('[data-contador]')), '3 linhas · 0 selecionadas')
    // As colunas e as células. M-828: a 1ª é a caixinha de seleção; "Resumo" virou "Erro"; a coluna Erro
    // (Sim/Não) saiu; a Melhoria é o campo digitado na linha (em branco: o texto da célula é vazio).
    const cab = () => [...r.$('thead tr').cells].map(texto)
    assert.deepEqual(cab(), ['', 'Centro de custo', 'Agente', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    const corpo = (n) => [...r.$$('[data-linha-resumo]')[n].cells].slice(1).map(texto)
    const linhasNaTela = () => r.$$('[data-linha-resumo]').map((tr) => texto(tr.cells[4]))
    assert.deepEqual(corpo(0), ['Celular, Eletro', 'Fornecedores', '—', 'Tarefa r1', '10/12/2026 12:00', 'Resumo r1', ''])
    assert.deepEqual(corpo(1).slice(0, 3), ['—', 'hostinguer, vurtr', '—'], 'sem centro: "—"')
    assert.deepEqual(corpo(2).slice(0, 2), ['Mala', 'Todos'])

    // Centro de custo ▾: o texto de cada linha, A–Z, "—" no fim; desmarcar esconde, marcar mostra.
    await r.clicar('[data-filtro-barra="centro"]')
    const opC = (v) => document.querySelector(`[data-menu-filtro-barra="centro"] [data-opcao-barra="centro:${v}"]`)
    assert.deepEqual([...document.querySelectorAll('[data-menu-filtro-barra="centro"] label')].map(texto), ['Celular, Eletro', 'Mala', '—'])
    await r.clicar(opC('—'))
    assert.deepEqual(linhasNaTela(), ['Tarefa r1', 'Tarefa r3'])
    assert.equal(texto(r.$('[data-filtro-barra="centro"]')), 'Centro de custo (2)')
    assert.equal(texto(r.$('[data-contador]')), '2 linhas · 0 selecionadas')
    await r.clicar(opC('—'))
    assert.deepEqual(linhasNaTela(), ['Tarefa r1', 'Tarefa r2', 'Tarefa r3'])
    assert.equal(texto(r.$('[data-filtro-barra="centro"]')), 'Centro de custo')
    await r.clicar('[data-filtro-barra="centro"]')
    // Agente ▾: só os nomes marcados → só a linha deles.
    await r.clicar('[data-filtro-barra="agente"]')
    const opA = (v) => document.querySelector(`[data-menu-filtro-barra="agente"] [data-opcao-barra="agente:${v}"]`)
    assert.deepEqual([...document.querySelectorAll('[data-menu-filtro-barra="agente"] label')].map(texto), ['Fornecedores', 'hostinguer, vurtr', 'Todos'])
    await r.clicar(opA('Todos'))
    await r.clicar(opA('Fornecedores'))
    assert.deepEqual(linhasNaTela(), ['Tarefa r2'])
    assert.equal(texto(r.$('[data-filtro-barra="agente"]')), 'Agente (1)')
    await r.clicar(opA('Todos'))
    await r.clicar(opA('Fornecedores'))
    assert.equal(r.$$('[data-linha-resumo]').length, 3)
    await r.clicar('[data-filtro-barra="agente"]')

    // O Layout: as colunas com a caixinha e o Filtrar (M-721); o Filtrar é o mesmo filtro da barra.
    // M-828: sem a coluna Erro (Sim/Não); o "Resumo" se chama "Erro" (chave 'resumo').
    await r.clicar('[data-acao="layout-resumo"]')
    const menu = () => document.querySelector('[data-menu-layout-resumo]')
    assert.deepEqual([...menu().querySelectorAll('[data-layout-fixa]')].map((x) => x.getAttribute('data-layout-fixa')), ['centro', 'agente', 'equipe', 'tarefa', 'data'])
    assert.deepEqual([...menu().querySelectorAll('[data-layout-fixa] span, [data-layout-item] label span')].map(texto),
      ['Centro de custo', 'Agente', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    assert.equal(menu().querySelector('[data-campo="layout-erro"]'), null, 'M-828: a coluna Erro (Sim/Não) saiu do Layout')
    for (const k of ['centro', 'agente', 'equipe', 'tarefa', 'data', 'resumo', 'melhoria']) {
      assert.equal(menu().querySelector(`input[type="checkbox"][data-campo="layout-${k}"]`)?.checked, true, `caixinha ${k}`)
      assert.ok(menu().querySelector(`[data-filtrar="${k}"]`), `Filtrar ${k}`)
    }
    await r.clicar(menu().querySelector('[data-filtrar="centro"]'))
    await r.clicar(menu().querySelector('[data-opcao-filtro="centro:Mala"]'))
    assert.deepEqual(linhasNaTela(), ['Tarefa r1', 'Tarefa r2'])
    assert.equal(texto(r.$('[data-filtro-barra="centro"]')), 'Centro de custo (2)', 'o Filtrar do Layout e o botão da barra são o mesmo filtro')
    await r.clicar(menu().querySelector('[data-opcao-filtro="centro:Mala"]'))
    assert.equal(r.$$('[data-linha-resumo]').length, 3)
    // Tirar a coluna Agente: some da tabela e fica lembrada na chave da Contas.
    await r.clicar(menu().querySelector('[data-campo="layout-agente"]'))
    assert.deepEqual(cab(), ['', 'Centro de custo', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    assert.equal(window.localStorage.getItem('gerente.contas.resumo.colunasOcultas'), 'agente')
    await r.clicar(menu().querySelector('[data-campo="layout-agente"]'))
    assert.equal(cab()[2], 'Agente')
    await r.clicar('[data-acao="layout-resumo"]')

    // O Excel: as colunas da Contas e o nome do arquivo.
    await r.clicar('[data-acao="excel-resumo"]')
    const xl = planilhas.at(-1).linhas
    // M-828: o "Resumo" sai como "Erro" e a coluna Erro (Sim/Não) não sai mais.
    assert.deepEqual(xl[0], ['Centro de custo', 'Agente', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    assert.deepEqual(xl.slice(1).map((l) => l.slice(0, 2)), [['Celular, Eletro', 'Fornecedores'], ['', 'hostinguer, vurtr'], ['Mala', 'Todos']])
    assert.equal(baixados.at(-1), 'resumo-contas-2026-12-10.xlsx')

    // Gravar a melhoria (a resposta vem sem o Centro de custo e o Agente): a linha fica com os dela.
    // M-828: o campo já está na linha (data-campo="melhoria-equipe"); o Enter tira o foco e grava.
    const campo = r.$$('[data-linha-resumo]')[0].querySelector('input[data-campo="melhoria-equipe"]')
    const Jan = campo.ownerDocument.defaultView
    campo.focus()
    campo.value = 'Conferir o boleto antes'
    campo.dispatchEvent(new Jan.Event('input'))
    campo.dispatchEvent(new Jan.KeyboardEvent('keydown', { key: 'Enter' }))
    await esperar()
    assert.deepEqual(w.chamadas.at(-1), ['PATCH', '/api/pricing/resumo/r1/melhoria-equipe', { melhoria_equipe: 'Conferir o boleto antes' }])
    assert.deepEqual(corpo(0).slice(0, 2), ['Celular, Eletro', 'Fornecedores'])
    assert.equal(r.$$('[data-linha-resumo]')[0].querySelector('input[data-campo="melhoria-equipe"]').value, 'Conferir o boleto antes')
    // Nada além do Resumo (nem os centros, nem os agentes, nem os segments).
    assert.ok(w.chamadas.every((c) => c[1].startsWith('/api/pricing/resumo')))
    r.fechar()

    // Vazio: a frase da Contas (o Resumo da Contas nasce vazio); Equipes fica.
    const v = await montar(mundo(), Resumo, { area: 'contas', vazio: VAZIO_RESUMO })
    assert.equal(texto(v.$('[data-resumo-vazio]')), VAZIO_RESUMO)
    assert.ok(v.$('[data-filtro-equipe]'), 'Equipes fica mesmo vazio')
    assert.equal(v.$('[data-filtro-plataforma]'), null)
    assert.equal(texto(v.$('[data-contador]')), '0 linhas · 0 selecionadas')
    assert.deepEqual([...v.$('thead tr').cells].map(texto), ['', 'Centro de custo', 'Agente', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    v.fechar()
    console.log('PASS Resumo: ?area=contas; Centro de custo | Agente | Equipes | Data …; colunas; filtros; Layout; Excel; melhoria; vazio')
  }
  console.log('contas-gerente-resumo-m728: ok')
})().catch((e) => { console.error(e); process.exit(1) })
