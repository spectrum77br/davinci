// Run from apps/web: node tests/juridico-gerente-m825.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-825 (Harry/Eduardo 12/12/2026): Ouvidoria › Jurídico › Gerente — as abas "Gerente | Processos" (.abas-padrao,
// como a Marketing) só para o administrador (o Gerente inteiro é só dele, M-823). No molde do
// gerentes-valuation-compras-m801.cjs (o PrecosTarefas DE VERDADE num DOM do jsdom, com o servidor dublê) e do
// valuation-gerente-m802.cjs (a página DE VERDADE com a rota dublê). O que estas travas protegem:
//  - lib/gerentes.ts: o Jurídico é área do Gerente, só do administrador (a denúncia "ver" não abre), sem centro e só
//    tarefa (como a Valuation e a Compras), com as frases "do Jurídico" e a sub-aba Chamados das origens ['juridico'];
//  - a página (pages/ouvidoria/juridico.vue): o administrador abre no Gerente (o PageHeader "Jurídico", a fileira
//    Gerente | Processos e o GerenteArea da área 'juridico'); o clique em Processos mostra o JuridicoPainel e grava
//    ?aba=processos; ?aba=gerente&gerente=resumo|chamados abre a sub-aba; o endereço mudando com a página aberta (o
//    sino) leva à aba e à sub-aba; quem não é administrador não vê a fileira e só tem o JuridicoPainel (mesmo com
//    ?aba=gerente), com o endereço como chegou;
//  - o GerenteArea de verdade na página: Tarefas | Resumo | Chamados; os Chamados com as origens ['juridico'] (e o
//    "+ Abrir chamado" com ['juridico']); sem ler os centros; a sub-aba vai ao endereço (v-model:aba);
//  - o PrecosTarefas de verdade com area="juridico": as leituras ?area=juridico, as colunas Tarefa | Frequência |
//    Observação, o POST exato com area 'juridico' e o Excel tarefas-juridico-<data>.xlsx.
// Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/ouvidoria/juridico',
  pretendToBeVisual: true,
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
globalThis.localStorage = window.localStorage
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- módulos (o molde do m722)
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
// Os centros que cada GerenteArea pediu (o Jurídico não lê /api/segments).
const centrosLidos = []
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useIsAdmin: () => Vue.computed(() => G.user.role === 'admin'),
  useToasts: () => ({ error: (...a) => assert.fail(`aviso de erro: ${a.join(' ')}`), success() {}, info() {}, warning() {} }),
  useAuthStore: () => ({ user: G.user }),
  useCentrosDasTarefas: (lerOsCentros) => { centrosLidos.push(lerOsCentros); return Vue.ref([]) },
  definePageMeta: (meta) => { G.meta = meta },
  useRoute: () => G.rota,
  useRouter: () => G.router,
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
const Tarefas = componente('../components/PrecosTarefas.vue')
const Barra = componente('../components/SelecaoLoteBarra.vue')
const Caixa = componente('../components/SelecaoLoteCaixa.vue')
const Resultado = componente('../components/SelecaoLoteResultado.vue')
const GerenteArea = componente('../components/GerenteArea.vue')
const Juridico = componente('../pages/ouvidoria/juridico.vue')
const LIB = requerer('~/lib/gerentes')

// ---------------------------------------------------------------- o servidor dublê (o molde do m801)
const USUARIOS = [{ id: 'u-lon', nome: 'londres' }, { id: 'u-isr', nome: 'israel' }]
const usuario = (id) => USUARIOS.find((u) => u.id === id) ?? null
const AREA = 'juridico'

function gravada(id, texto, o = {}) {
  return {
    id, area: AREA, segment_id: null, segment_ids: [], plataformas: [], contas: [], tarefa: texto,
    centro_custo_ids: [], agente_tipo: 'todos', agente_ids: [], marca_ids: [], redes: [],
    vezes_por_dia: 1, fim_de_semana: false, dia_da_semana: null,
    cobranca_tipo: 'nenhuma', cobranca_usuario_id: null,
    informativo_tipo: 'nenhum', informativo_usuario_id: null,
    ativo: true, criado_em: '2026-12-12T12:00:00Z', criado_por_nome: 'heisenberg', ultimo_disparo_em: null, ...o,
  }
}
function saida(t) {
  const { cobranca_usuario_id: cu, ...resto } = t
  return JSON.parse(JSON.stringify({
    ...resto,
    cobranca_usuario: t.cobranca_tipo === 'usuario' ? usuario(cu) : null,
    informativo_usuario: t.informativo_tipo === 'usuario' ? usuario(t.informativo_usuario_id) : null,
    centros_custo: [], agentes: [], marcas: [],
  }))
}
const HOJE = () => [
  gravada('t-prazos', 'Conferir os prazos dos processos', { vezes_por_dia: 2, cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-lon' }),
  gravada('t-advogado', 'Falar com o advogado', { informativo_tipo: 'usuario', informativo_usuario_id: 'u-lon' }),
  gravada('t-semana', 'Revisar as audiências da semana', { dia_da_semana: 0 }),
]

function mundo({ user = { role: 'admin', permissions: {} }, query = {} } = {}) {
  const w = { user, chamadas: [], tarefas: HOJE(), novas: 0, trocas: [], meta: null }
  w.rota = Vue.reactive({ path: '/ouvidoria/juridico', query: { ...query } })
  w.router = {
    replace: async ({ query: q }) => {
      w.trocas.push(JSON.parse(JSON.stringify(q)))
      w.rota.query = { ...q }
    },
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    const admin = w.user.role === 'admin'
    if (url === `/api/pricing/tarefas?area=${AREA}` && metodo === 'GET') return w.tarefas.map(saida)
    if (url === `/api/pricing/tarefas/opcoes?area=${AREA}` && metodo === 'GET') {
      return {
        plataformas: [], contas: [], usuarios: admin ? USUARIOS : [], equipes: [], marcas: [], redes: [],
        centros_custo: [], agentes: [],
      }
    }
    if (url === '/api/pricing/tarefas' && metodo === 'POST') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const b = opts.body
      const t = gravada(`nova-${++w.novas}`, b.tarefa, {
        vezes_por_dia: b.vezes_por_dia, dia_da_semana: b.dia_da_semana ?? null,
        cobranca_tipo: b.cobranca_tipo, cobranca_usuario_id: b.cobranca_usuario_id ?? null,
        informativo_tipo: b.informativo_tipo, informativo_usuario_id: b.informativo_usuario_id ?? null,
      })
      w.tarefas.push(t)
      return saida(t)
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
function ajudantes(el) {
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (no, valor) => {
    assert.ok(no, 'achou o campo')
    no.value = valor
    no.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  return { $, $$, clicar, digitar }
}
async function montarTarefas(w, props) {
  G = w
  planilhas.length = 0
  baixados.length = 0
  window.localStorage.clear()
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Tarefas, props) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('SelecaoLoteBarra', Barra)
  app.component('SelecaoLoteCaixa', Caixa)
  app.component('SelecaoLoteResultado', Resultado)
  // M-828 (13/12/2026): a célula Plataforma mostra o símbolo (PlataformaSimbolo, auto-import do Nuxt): aqui, um dublê.
  app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho', 'decorativo', 'simbolo'], setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma }) })
  app.mount(el)
  await esperar()
  const a = ajudantes(el)
  const gravadas = () => a.$$('tbody tr[data-linha-tarefa]').filter((tr) => tr.getAttribute('data-linha-tarefa') !== 'nova')
  const nomeDa = (tr) => texto(tr.querySelector('[data-coluna="tarefa"] [data-texto-tarefa] > div') || tr.querySelector('[data-coluna="tarefa"]'))
  const linha = (nome) => gravadas().find((tr) => nomeDa(tr) === nome)
  return {
    el, ...a, gravadas, linha,
    nomes: () => gravadas().map(nomeDa),
    celula: (nome, c) => texto(linha(nome)?.querySelector(`[data-celula="${c}"], [data-leitura="${c}"]`)),
    menu: (c) => document.querySelector(`[data-menu-celula="${c}"]`),
    fechar: () => { app.unmount(); el.remove() },
  }
}
// A página. Com o GerenteArea dublê (a área e a sub-aba que recebeu; os botões trocam a sub-aba, v-model:aba) ou o
// de verdade (com as listas e o ChamadosPainel dublês).
const montados = []
async function montarPagina(w, { gerenteDeVerdade = false } = {}) {
  G = w
  montados.length = 0
  centrosLidos.length = 0
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Juridico) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', { 'data-page-header': '' }, this.title) } })
  app.component('JuridicoPainel', { setup: () => { montados.push('processos'); return () => Vue.h('div', { 'data-juridico-painel': '' }, 'Processos judiciais') } })
  if (gerenteDeVerdade) {
    app.component('GerenteArea', GerenteArea)
    const lista = (qual) => ({
      props: ['area', 'departamentos', 'vazio'],
      setup: (p) => { montados.push(qual); return () => Vue.h('div', { 'data-stub': qual, 'data-area': p.area, 'data-vazio': p.vazio }) },
    })
    app.component('PrecosTarefas', lista('tarefas'))
    app.component('PrecosResumo', lista('resumo'))
    app.component('ChamadosPainel', {
      props: ['origens', 'modo', 'origensAbrir'],
      setup: (p) => {
        montados.push('chamados')
        return () => Vue.h('div', { 'data-stub': 'chamados', 'data-props': JSON.stringify({ origens: p.origens, modo: p.modo, origensAbrir: p.origensAbrir }) })
      },
    })
  } else {
    app.component('GerenteArea', {
      props: ['area', 'aba'],
      emits: ['update:aba'],
      setup: (p, { emit }) => {
        montados.push('gerente')
        return () => Vue.h('div', { 'data-gerente': '', 'data-area': p.area, 'data-sub': p.aba }, ['tarefas', 'resumo', 'chamados'].map((s) =>
          Vue.h('button', { 'data-subaba': s, onClick: () => emit('update:aba', s) }, s)))
      },
    })
  }
  app.mount(el)
  await esperar()
  const a = ajudantes(el)
  return {
    el, ...a,
    abas: () => a.$$('[data-abas-juridico] button').map((b) => texto(b) + (b.classList.contains('aba-ativa') ? '*' : '')),
    titulo: () => texto(a.$('[data-page-header]')) || null,
    gerente: () => { const g = a.$('[data-gerente]'); return g ? { area: g.dataset.area, sub: g.dataset.sub } : null },
    painel: () => !!a.$('[data-juridico-painel]'),
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ---------- lib/gerentes.ts: o Jurídico
  {
    assert.ok(LIB.ehAreaGerente('juridico'))
    assert.deepEqual(LIB.REGRAS_GERENTE.juridico, { doNome: 'do Jurídico' })
    assert.ok(LIB.AREAS_SEM_CENTRO_WEB.includes('juridico'), 'sem centro')
    assert.ok(LIB.AREAS_SO_TAREFA_WEB.includes('juridico'), 'só Tarefa, Frequência e Observação')
    // M-823: só o administrador; quem acompanha o jurídico (a denúncia) não vê o Gerente.
    const ADMIN = { role: 'admin', permissions: {} }
    for (const p of [
      { role: 'user', permissions: { denuncia: { view: true, edit: true, delete: true } } },
      { role: 'user', permissions: { denuncia: { view: true }, ouvidoria: { view: true }, chamados: { view: true } } },
      null,
    ]) {
      assert.equal(LIB.podeVerTarefas(p, 'juridico'), false)
      assert.equal(LIB.podeVerResumo(p, 'juridico'), false)
      assert.equal(LIB.podeVerGerente(p, 'juridico'), false)
    }
    assert.equal(LIB.podeVerGerente(ADMIN, 'juridico'), true)
    assert.equal(LIB.fraseTarefasVazia('juridico'), 'Nenhuma tarefa do Jurídico ainda. Use Incluir para criar a primeira.')
    assert.equal(LIB.fraseResumoVazio('juridico'), 'Nenhuma linha. O resumo aparece quando as tarefas do Jurídico forem feitas.')
    assert.equal(LIB.temChamados('juridico'), true)
    assert.deepEqual(LIB.origensDoGerente('juridico'), ['juridico'])
    assert.deepEqual(LIB.origensParaAbrir('juridico'), ['juridico'])
    // A Resumo e a lista tratam o Jurídico como a Valuation e a Compras (por extenso, sem nome novo no import).
    for (const rel of ['../components/PrecosTarefas.vue', '../components/PrecosResumo.vue']) {
      assert.match(ler(rel), /const ehSoTarefa = areaDaTela === 'valuation' \|\| areaDaTela === 'compras' \|\| areaDaTela === 'juridico'/, rel)
    }
    console.log('PASS lib/gerentes: o Jurídico, só do administrador, sem centro e só tarefa, Chamados de origem juridico')
  }

  // ---------- a página: o administrador abre no Gerente
  const ADMIN = { role: 'admin', permissions: {} }
  const DENUNCIA = { role: 'user', permissions: { denuncia: { view: true, edit: true, delete: true } } }
  {
    const w = mundo()
    const t = await montarPagina(w)
    // A permissão da página não muda (a da Denúncia).
    assert.deepEqual(w.meta, { middleware: ['permission'], permission: { resource: 'denuncia', action: 'view' } })
    assert.ok(t.$('[data-pagina-juridico]'))
    assert.equal(t.titulo(), 'Jurídico', 'o PageHeader no Gerente')
    assert.deepEqual(t.abas(), ['Gerente*', 'Processos'])
    assert.ok(t.$('[data-abas-juridico]').classList.contains('abas-padrao'))
    assert.deepEqual(t.gerente(), { area: 'juridico', sub: 'tarefas' })
    assert.equal(t.painel(), false, 'a Processos não monta no Gerente')
    assert.deepEqual(w.trocas, [], 'abrir não mexe no endereço')
    // Processos: o JuridicoPainel, sem o PageHeader (o título é o do painel), e o ?aba=processos no endereço.
    await t.clicar('[data-aba-processos]')
    assert.deepEqual(t.abas(), ['Gerente', 'Processos*'])
    assert.equal(t.painel(), true)
    assert.equal(t.gerente(), null)
    assert.equal(t.titulo(), null)
    assert.deepEqual(w.trocas, [{ aba: 'processos' }])
    // De volta ao Gerente, e a sub-aba do GerenteArea (v-model:aba) vai ao endereço.
    await t.clicar('[data-aba-gerente]')
    assert.deepEqual(t.abas(), ['Gerente*', 'Processos'])
    assert.deepEqual(w.trocas.at(-1), { aba: 'gerente', gerente: 'tarefas' })
    await t.clicar('[data-subaba="chamados"]')
    assert.deepEqual(t.gerente(), { area: 'juridico', sub: 'chamados' })
    assert.deepEqual(w.trocas.at(-1), { aba: 'gerente', gerente: 'chamados' })
    await t.clicar('[data-subaba="resumo"]')
    assert.deepEqual(w.trocas.at(-1), { aba: 'gerente', gerente: 'resumo' })
    // Na Processos, o ?gerente= sai.
    await t.clicar('[data-aba-processos]')
    assert.deepEqual(w.trocas.at(-1), { aba: 'processos' })
    // O endereço mudando com a página aberta (o sino do Resumo do Jurídico): a aba e a sub-aba.
    w.rota.query = { aba: 'gerente', gerente: 'chamados' }
    await esperar()
    assert.deepEqual(t.abas(), ['Gerente*', 'Processos'])
    assert.deepEqual(t.gerente(), { area: 'juridico', sub: 'chamados' })
    w.rota.query = { aba: 'processos' }
    await esperar()
    assert.equal(t.painel(), true)
    t.fechar()
  }
  // O link (o F5 e o sino): ?aba=gerente&gerente=resumo|chamados abre direto; ?aba=processos também; o resto, o Gerente.
  for (const [query, abas, sub] of [
    [{ aba: 'gerente', gerente: 'resumo' }, ['Gerente*', 'Processos'], 'resumo'],
    [{ aba: 'gerente', gerente: 'chamados' }, ['Gerente*', 'Processos'], 'chamados'],
    [{ aba: 'gerente', gerente: 'xyz' }, ['Gerente*', 'Processos'], 'tarefas'],
    [{ gerente: 'resumo' }, ['Gerente*', 'Processos'], 'resumo'],
    [{ aba: 'xyz' }, ['Gerente*', 'Processos'], 'tarefas'],
    [{ aba: 'processos' }, ['Gerente', 'Processos*'], null],
  ]) {
    const w = mundo({ query })
    const t = await montarPagina(w)
    assert.deepEqual(t.abas(), abas, JSON.stringify(query))
    assert.deepEqual(t.gerente(), sub ? { area: 'juridico', sub } : null, JSON.stringify(query))
    assert.equal(t.painel(), !sub)
    assert.deepEqual(w.trocas, [])
    t.fechar()
  }
  console.log('PASS página (administrador): Gerente | Processos, abre no Gerente; ?aba= e ?gerente= no endereço')

  // ---------- a página: quem não é administrador (a denúncia "ver"), só a Processos
  for (const query of [{}, { aba: 'gerente' }, { aba: 'gerente', gerente: 'resumo' }, { aba: 'gerente', gerente: 'chamados' }, { aba: 'processos' }]) {
    const w = mundo({ user: DENUNCIA, query })
    const t = await montarPagina(w)
    assert.equal(t.$('[data-abas-juridico]'), null, `${JSON.stringify(query)}: sem a fileira`)
    assert.equal(t.titulo(), null, 'sem o PageHeader (o título é o do painel, como antes)')
    assert.equal(t.gerente(), null)
    assert.equal(t.painel(), true)
    assert.deepEqual(montados, ['processos'], 'o Gerente não monta')
    // O endereço fica como chegou, mesmo se mudar com a página aberta.
    w.rota.query = { aba: 'gerente', gerente: 'resumo' }
    await esperar()
    assert.equal(t.gerente(), null)
    assert.equal(t.painel(), true)
    assert.deepEqual(w.trocas, [])
    t.fechar()
  }
  console.log('PASS página (quem não é administrador): sem a fileira, só o JuridicoPainel, mesmo com ?aba=gerente')

  // ---------- o GerenteArea de verdade na página: Tarefas | Resumo | Chamados
  {
    const w = mundo()
    const t = await montarPagina(w, { gerenteDeVerdade: true })
    const subabas = () => t.$$('[data-subabas-gerente] button').map((b) => texto(b) + (b.classList.contains('aba-ativa') ? '*' : ''))
    assert.deepEqual(subabas(), ['Tarefas*', 'Resumo', 'Chamados'])
    assert.equal(t.$('[data-gerente]').dataset.area, 'juridico')
    assert.equal(t.$('[data-stub="tarefas"]').dataset.vazio, 'Nenhuma tarefa do Jurídico ainda. Use Incluir para criar a primeira.')
    assert.deepEqual(centrosLidos, [false], 'o Jurídico não lê os centros')
    await t.clicar('[data-subaba-chamados]')
    assert.deepEqual(subabas(), ['Tarefas', 'Resumo', 'Chamados*'])
    assert.deepEqual(JSON.parse(t.$('[data-stub="chamados"]').dataset.props), { origens: ['juridico'], modo: 'gerente', origensAbrir: ['juridico'] })
    assert.deepEqual(w.trocas.at(-1), { aba: 'gerente', gerente: 'chamados' }, 'a sub-aba vai ao endereço')
    await t.clicar('[data-subaba-resumo]')
    assert.ok(t.$('[data-stub="resumo"]'))
    assert.deepEqual(w.trocas.at(-1), { aba: 'gerente', gerente: 'resumo' })
    t.fechar()
    // ?aba=gerente&gerente=chamados com o de verdade: abre nos Chamados.
    const w2 = mundo({ query: { aba: 'gerente', gerente: 'chamados' } })
    const t2 = await montarPagina(w2, { gerenteDeVerdade: true })
    assert.ok(t2.$('[data-stub="chamados"]'))
    assert.deepEqual(w2.trocas, [])
    t2.fechar()
    console.log('PASS GerenteArea na página: Tarefas | Resumo | Chamados (origens juridico), sem centros')
  }

  // ---------- o PrecosTarefas de verdade com area="juridico" (o molde do m801)
  {
    const w = mundo()
    const t = await montarTarefas(w, { area: AREA, vazio: LIB.fraseTarefasVazia(AREA) })
    assert.deepEqual(w.chamadas.map((c) => `${c[0]} ${c[1]}`), [`GET /api/pricing/tarefas?area=${AREA}`, `GET /api/pricing/tarefas/opcoes?area=${AREA}`],
      'só as duas leituras do Jurídico (sem centro, sem /api/segments)')
    assert.deepEqual(t.$$('thead th').map((th) => th.getAttribute('data-coluna')), ['selecao', 'tarefa', 'frequencia', 'cobranca'])
    assert.deepEqual(t.$$('thead th').map(texto), ['', 'Tarefa', 'Frequência', 'Observação'])
    for (const fora of ['[data-filtro-plataforma]', '[data-filtro-contas]', '[data-filtro-departamento]', '[data-filtro-barra]',
      '[data-coluna="plataforma"]', '[data-coluna="conta"]', '[data-coluna="centro"]', '[data-coluna="agente"]', '[data-coluna="marcas"]', '[data-coluna="redes"]']) {
      assert.equal(t.$(fora), null, `sem ${fora}`)
    }
    assert.equal(texto(t.$('[data-contador]').firstChild), '3 tarefas · 0 selecionadas')
    assert.deepEqual(t.nomes(), ['Conferir os prazos dos processos', 'Falar com o advogado', 'Revisar as audiências da semana'])
    assert.equal(t.celula('Conferir os prazos dos processos', 'frequencia'), '2x ao dia')
    const obs = (nome) => [...t.linha(nome).querySelectorAll('[data-observacao]')].map(texto)
    assert.deepEqual(obs('Conferir os prazos dos processos'), ['Cobrança: londres', 'Informativo: —'])
    assert.deepEqual(obs('Falar com o advogado'), ['Cobrança: —', 'Informativo: londres'])
    // O Excel: tarefas-juridico-<data>.xlsx, só Tarefa, Frequência, Cobrança e Informativo.
    await t.clicar('[data-acao="excel-tarefas"]')
    assert.deepEqual(planilhas.at(-1).linhas[0], ['Tarefa', 'Frequência', 'Cobrança', 'Informativo'])
    assert.equal(planilhas.at(-1).linhas.length, 4)
    assert.equal(baixados.at(-1), 'tarefas-juridico-2026-12-10.xlsx')
    // + Incluir: o POST exato, com area 'juridico'.
    await t.clicar('[data-acao="incluir"]')
    const nova = () => t.$('tr[data-linha-tarefa="nova"]')
    assert.ok(nova(), 'a linha nova no alto')
    assert.equal(nova().querySelector('[data-celula="centro"]'), null)
    assert.equal(nova().querySelector('[data-celula="agente"]'), null)
    const naCelula = async (c, sel) => {
      await t.clicar(nova().querySelector(`[data-celula="${c}"]`))
      await t.clicar(t.menu(c).querySelector(sel))
    }
    const fecharCelula = (c) => t.clicar(nova().querySelector(`[data-celula="${c}"]`))
    await naCelula('frequencia', '[data-vezes="1"]')
    await fecharCelula('frequencia')
    await t.digitar(nova().querySelector('textarea[data-campo="nova-tarefa"]'), 'TESTE juridico')
    await naCelula('cobranca', '[data-cobranca-usuario="u-lon"]')
    await t.clicar(t.menu('cobranca').querySelector('[data-informativo-usuario="u-isr"]'))
    await fecharCelula('cobranca')
    await t.clicar(nova().querySelector('[data-acao="salvar-tarefa"]'))
    assert.deepEqual(w.chamadas.at(-1), ['POST', '/api/pricing/tarefas', {
      tarefa: 'TESTE juridico', vezes_por_dia: 1, fim_de_semana: false, cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-lon',
      informativo_tipo: 'usuario', informativo_usuario_id: 'u-isr', area: 'juridico', dia_da_semana: null,
    }])
    assert.equal(nova(), null, 'a linha nova fechou')
    assert.equal(texto(t.$('[data-contador]').firstChild), '4 tarefas · 0 selecionadas')
    t.fechar()
    // Quem não é administrador só lê (o servidor dá 403 admin_only a ele mesmo assim).
    const w2 = mundo({ user: { role: 'user', permissions: { denuncia: { view: true } } } })
    const t2 = await montarTarefas(w2, { area: AREA, vazio: 'x' })
    assert.equal(t2.$('[data-acao="incluir"]')?.disabled ?? true, true)
    assert.ok(w2.chamadas.every((c) => c[0] === 'GET'))
    t2.fechar()
    console.log('PASS Jurídico › Gerente › Tarefas: ?area=juridico, Tarefa | Frequência | Observação, POST exato, Excel')
  }

  console.log('OK juridico-gerente-m825')
})().catch((e) => { console.error(e); process.exit(1) })
