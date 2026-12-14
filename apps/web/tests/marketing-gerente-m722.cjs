// Run from apps/web: node tests/marketing-gerente-m722.cjs
// M-722 (10/12/2026, Prévia 134; pedido do dono): a aba "Gerente" da Marketing (Tarefas e Resumo, a
// mesma tela da Vendas › Gerente) com a lista PRÓPRIA (area = 'marketing'), SEM centro de custo.
// O que estas travas protegem:
//  - lib/gerentes.ts: quem vê é quem abre os Criativos (`marketing_criativos`); quem só tem as Lives
//    não vê; as frases da lista vazia; M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem abre
//    os Criativos não vê mais e a tela abre na 1ª aba que ele vê (os Criativos ou as Lives);
//  - a página: a aba Gerente primeiro e é nela que a tela abre (M-796; as demais em A–Z);
//    ?aba=gerente&gerente=tarefas|resumo (o F5 e o link do
//    sino); fora do Gerente o ?gerente= sai;
//  - Tarefas (o PrecosTarefas DE VERDADE num DOM do jsdom, servidor dublê): as rotas só com
//    ?area=marketing (sem centro); a barra sem Plataforma/Contas e com Marcas ▾ | Redes sociais ▾;
//    as colunas Marcas | Redes sociais | Tarefa | Frequência | Observação (só o Informativo); a
//    tarefa nova manda marcas e redes (sem centro, plataforma, conta e cobrança); a célula grava;
//    o filtro da barra; o Excel;
//  - Resumo (o PrecosResumo DE VERDADE): ?area=marketing sem centro; a barra Marcas ▾ | Redes
//    sociais ▾ | Equipes ▾ | Data ▾ | Layout ▾ | Excel | Atualizar; as colunas Marcas | Redes
//    sociais | Equipe | Tarefa | Data e hora | Resumo | Erro | Melhoria; vazio, a frase.
// Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/marketing',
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

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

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
const Tarefas = componente('../components/PrecosTarefas.vue')
const Resumo = componente('../components/PrecosResumo.vue')
const Barra = componente('../components/SelecaoLoteBarra.vue')
const Caixa = componente('../components/SelecaoLoteCaixa.vue')
const Resultado = componente('../components/SelecaoLoteResultado.vue')
const GERENTES = requerer('~/lib/gerentes')

// ---------------------------------------------------------------- o servidor dublê
const MARCAS = [{ id: 'm-cha', nome: 'Charlots' }, { id: 'm-ino', nome: 'inova' }, { id: 'm-poo', nome: 'Poofy' }]
const REDES = [
  { valor: 'instagram', rotulo: 'Instagram' }, { valor: 'facebook', rotulo: 'Facebook' }, { valor: 'twitter', rotulo: 'X (Twitter)' },
  { valor: 'tiktok', rotulo: 'TikTok' }, { valor: 'youtube', rotulo: 'YouTube' }, { valor: 'shopee', rotulo: 'Shopee Vídeo' },
]
const USUARIOS = [{ id: 'u-lon', nome: 'londres' }]
const marcasDe = (ids) => MARCAS.filter((m) => ids.includes(m.id))
function tarefaMkt(id, marcaIds, redes, texto, o = {}) {
  return {
    id, area: 'marketing', segment_id: null, segment_ids: [], plataformas: [], contas: [], tarefa: texto,
    marcas: marcasDe(marcaIds), redes,
    vezes_por_dia: 1, fim_de_semana: false, dia_da_semana: null,
    cobranca_tipo: 'nenhuma', cobranca_usuario: null,
    informativo_tipo: 'nenhum', informativo_usuario_id: null, informativo_usuario: null,
    ativo: true, criado_em: '2026-12-10T12:00:00Z', criado_por_nome: 'heisenberg', ultimo_disparo_em: null, ...o,
  }
}
function mundo({ user = { role: 'admin' }, tarefas = null, resumo = [] } = {}) {
  const w = {
    user,
    chamadas: [],
    tarefas: tarefas ?? [
      tarefaMkt('t-reels', ['m-poo', 'm-ino'], ['tiktok', 'instagram'], 'Postar 1 reels'),
      tarefaMkt('t-stories', ['m-cha'], ['facebook'], 'Stories da semana', {
        informativo_tipo: 'usuario', informativo_usuario_id: 'u-lon', informativo_usuario: USUARIOS[0],
      }),
    ],
    resumo,
    novas: 0,
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    const admin = w.user.role === 'admin'
    if (url === '/api/pricing/tarefas?area=marketing' && metodo === 'GET') return JSON.parse(JSON.stringify(w.tarefas))
    if (url === '/api/pricing/tarefas/opcoes?area=marketing' && metodo === 'GET') {
      return { plataformas: [], contas: [], usuarios: admin ? USUARIOS : [], equipes: [], marcas: MARCAS, redes: REDES }
    }
    if (url === '/api/pricing/tarefas' && metodo === 'POST') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const b = opts.body
      const t = tarefaMkt(`nova-${++w.novas}`, b.marca_ids, b.redes, b.tarefa, { vezes_por_dia: b.vezes_por_dia })
      w.tarefas.push(t)
      return JSON.parse(JSON.stringify(t))
    }
    const uma = /^\/api\/pricing\/tarefas\/([^/?]+)$/.exec(url)
    if (uma && metodo === 'PATCH') {
      const t = w.tarefas.find((x) => x.id === uma[1])
      if (opts.body.marca_ids) t.marcas = marcasDe(opts.body.marca_ids)
      if (opts.body.redes) t.redes = opts.body.redes
      return JSON.parse(JSON.stringify(t))
    }
    if (url.startsWith('/api/pricing/resumo?') && metodo === 'GET') return { linhas: JSON.parse(JSON.stringify(w.resumo)), cortado: false }
    // Gravar a melhoria: o servidor devolve a linha sem as marcas e as redes (o padrão [] do ResumoOut).
    // M-828 (13/12/2026): a rota nova da Melhoria da equipe (o campo `melhoria_equipe`).
    const melhoria = /^\/api\/pricing\/resumo\/([^/]+)\/melhoria-equipe$/.exec(url)
    if (melhoria && metodo === 'PATCH') {
      const l = JSON.parse(JSON.stringify(w.resumo.find((x) => x.id === melhoria[1])))
      return { ...l, marcas: [], redes: [], melhoria_equipe: opts.body.melhoria_equipe || null, melhoria_equipe_por_nome: 'adm', melhoria_equipe_em: '2026-12-10T13:00:00-03:00' }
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
const VAZIO_TAREFAS = GERENTES.fraseTarefasVazia('marketing')
const VAZIO_RESUMO = GERENTES.fraseResumoVazio('marketing')

;(async () => {
  // ---------- lib/gerentes.ts: quem vê e as frases
  {
    const p = (permissions, role = 'user') => ({ role, permissions })
    assert.equal(GERENTES.ehAreaGerente('marketing'), true)
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, quem abria os Criativos via).
    assert.equal(GERENTES.podeVerGerente(p({ marketing_criativos: { view: true } }), 'marketing'), false)
    assert.equal(GERENTES.podeVerGerente(p({ marketing_criativos: { view: true, edit: true, delete: true }, marketing_lives: { view: true }, marketing: { view: true } }), 'marketing'), false)
    assert.equal(GERENTES.podeVerGerente(p({ marketing_lives: { view: true } }), 'marketing'), false, 'só as Lives: não vê')
    assert.equal(GERENTES.podeVerGerente(p({ marketing: { view: true } }), 'marketing'), false, 'a Conferência não abre')
    assert.equal(GERENTES.podeVerGerente(p({ tabela_precos_tarefas: { view: true }, tabela_precos: { view: true } }), 'marketing'), false)
    assert.equal(GERENTES.podeVerGerente(p({ marketing_criativos: { view: false, edit: true } }), 'marketing'), false)
    assert.equal(GERENTES.podeVerGerente(p({}, 'admin'), 'marketing'), true)
    assert.equal(GERENTES.podeVerGerente(null, 'marketing'), false)
    assert.equal(VAZIO_TAREFAS, 'Nenhuma tarefa da Marketing ainda. Use Incluir para criar a primeira.')
    assert.equal(VAZIO_RESUMO, 'Nenhuma linha. O resumo aparece quando as tarefas da Marketing forem feitas.')
    // M-823: a sub-aba Chamados da Marketing: os chamados de origem Marketing.
    assert.deepEqual(GERENTES.origensDoGerente('marketing'), ['marketing'])
    console.log('PASS lib/gerentes: Marketing = só o administrador (M-823); frases')
  }

  // ---------- a página: a aba Gerente primeiro (M-796: abre nela; as demais em A–Z); o endereço
  {
    const filename = path.resolve(__dirname, '../pages/marketing.vue')
    const { descriptor } = parse(ler('../pages/marketing.vue'), { filename })
    const compiled = compileTemplate({ source: descriptor.template.content, filename, id: 'mkt', compilerOptions: { isTS: true } })
    assert.deepEqual(compiled.errors, [])
    const script = compileScript(descriptor, { id: 'mkt' })
    const render = (() => { const c = {}; new Function('exports', 'require', transpile(compiled.code))(c, require); return c.render })()
    const nomes = Object.keys(script.bindings).filter((n) => new RegExp(`^(?:const|let|function|async function) ${n}\\b`, 'm').test(descriptor.scriptSetup.content))
    const fonte = descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
    const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
    async function pagina(user, query = {}) {
      const enderecos = []
      const perms = user.role === 'admin' ? null : user.permissions
      const params = {
        computed: Vue.computed, nextTick: Vue.nextTick, onMounted: () => {}, ref: Vue.ref, watch: Vue.watch,
        podeVerGerente: GERENTES.podeVerGerente,
        useCan: (r, a) => Vue.ref(perms === null ? true : !!perms?.[r]?.[a]),
        useAuthStore: () => ({ user }),
        useRoute: () => ({ query }),
        useRouter: () => ({ replace: async (r) => { enderecos.push(r.query) } }),
        navigateTo: async () => {}, definePageMeta: () => {},
      }
      const estado = await new AsyncFunction(...Object.keys(params), `${transpile(fonte, ts.ModuleKind.ESNext)}\nreturn { ${nomes.join(', ')} }`)(...Object.values(params))
      const html = async () => {
        const app = Vue.createSSRApp({ setup: () => estado, render })
        app.config.warnHandler = () => {}
        for (const n of new Set([...descriptor.template.content.matchAll(/<([A-Z][A-Za-z0-9]*)/g)].map((m) => m[1]))) {
          app.component(n, n === 'GerenteArea'
            ? { props: ['area', 'aba'], setup: (p) => () => Vue.h('div', { 'data-stub-gerente': p.area, 'data-aba': p.aba }) }
            : { setup: () => () => Vue.h('i', { 'data-comp': n }) })
        }
        return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
      }
      const abas = async () => [...(await html()).matchAll(/<button[^>]*class="aba-padrao( aba-ativa)?"[^>]*>\s*([^<]*?)\s*<\/button>/g)].map((b) => `${b[2]}${b[1] ? '*' : ''}`)
      return { estado, enderecos, html, abas }
    }
    const criativos = { role: 'user', permissions: { marketing_criativos: { view: true } } }
    const soLives = { role: 'user', permissions: { marketing_lives: { view: true } } }
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem abre os Criativos fica sem a aba e abre nos
    // Criativos (até aqui, abria no Gerente). O que era dele (o Gerente) passa a ser conferido com o administrador.
    const admin = { role: 'admin', permissions: {} }
    assert.deepEqual(await (await pagina(criativos)).abas(), ['Criativos*', 'Desempenho', 'Lives', 'Roteiros'])
    assert.doesNotMatch(await (await pagina(criativos)).html(), /data-stub-gerente/)
    assert.deepEqual(await (await pagina(admin)).abas(), ['Gerente*', 'Criativos', 'Desempenho', 'Lives', 'Roteiros'])
    // M-796: abre no Gerente (Tarefas); ?aba= válido continua abrindo direto; inválido ou antigo cai no Gerente.
    assert.match(await (await pagina(admin)).html(), /<div data-stub-gerente="marketing" data-aba="tarefas"><\/div>/)
    assert.deepEqual(await (await pagina(admin, { aba: 'roteiros' })).abas(), ['Gerente', 'Criativos', 'Desempenho', 'Lives', 'Roteiros*'])
    assert.deepEqual(await (await pagina(admin, { aba: 'criativos' })).abas(), ['Gerente', 'Criativos*', 'Desempenho', 'Lives', 'Roteiros'])
    assert.deepEqual(await (await pagina(criativos, { aba: 'roteiros' })).abas(), ['Criativos', 'Desempenho', 'Lives', 'Roteiros*'])
    for (const q of ['xyz', 'conferencia', 'ml', 'shopee']) {
      assert.equal((await pagina(admin, { aba: q })).estado.aba.value, 'gerente', `?aba=${q} cai no Gerente`)
      // M-823: quem não é administrador cai na 1ª aba que vê (os Criativos).
      assert.equal((await pagina(criativos, { aba: q })).estado.aba.value, 'criativos', `?aba=${q} cai nos Criativos`)
    }
    assert.deepEqual(await (await pagina(soLives)).abas(), ['Lives*'], 'só as Lives: abre nelas')
    const lives = await pagina(soLives, { aba: 'gerente', gerente: 'resumo' })
    assert.deepEqual(await lives.abas(), ['Lives*'], 'só as Lives: sem Gerente, nem pelo endereço')
    assert.doesNotMatch(await lives.html(), /data-stub-gerente/)
    // O link do sino (?aba=gerente&gerente=resumo) e o F5.
    const sino = await pagina(admin, { aba: 'gerente', gerente: 'resumo' })
    assert.deepEqual(await sino.abas(), ['Gerente*', 'Criativos', 'Desempenho', 'Lives', 'Roteiros'])
    assert.match(await sino.html(), /<div data-stub-gerente="marketing" data-aba="resumo"><\/div>/)
    assert.doesNotMatch(await sino.html(), /data-comp="Marketing/, 'só o Gerente embaixo')
    assert.equal((await pagina(admin, { aba: 'gerente', gerente: 'xyz' })).estado.gerenteAba.value, 'tarefas')
    // M-823: + a sub-aba Chamados (?gerente=chamados).
    const ch = await pagina(admin, { aba: 'gerente', gerente: 'chamados' })
    assert.equal(ch.estado.gerenteAba.value, 'chamados')
    assert.match(await ch.html(), /<div data-stub-gerente="marketing" data-aba="chamados"><\/div>/)
    // M-823: o link do sino de quem não é administrador abre os Criativos, sem o Gerente.
    const sinoCriativos = await pagina(criativos, { aba: 'gerente', gerente: 'resumo' })
    assert.deepEqual(await sinoCriativos.abas(), ['Criativos*', 'Desempenho', 'Lives', 'Roteiros'])
    assert.doesNotMatch(await sinoCriativos.html(), /data-stub-gerente/)
    // A sub-aba e a aba vão ao endereço; fora do Gerente, o ?gerente= sai.
    const m = await pagina(admin, { aba: 'criativos' })
    m.estado.aba.value = 'gerente'
    await esperar()
    assert.deepEqual(m.enderecos.at(-1), { aba: 'gerente', gerente: 'tarefas' })
    m.estado.gerenteAba.value = 'resumo'
    await esperar()
    assert.deepEqual(m.enderecos.at(-1), { aba: 'gerente', gerente: 'resumo' })
    m.estado.aba.value = 'lives'
    await esperar()
    assert.deepEqual(m.enderecos.at(-1), { aba: 'lives' })
    assert.match(descriptor.template.content, /<GerenteArea v-else-if="aba === 'gerente' && canGerente" v-model:aba="gerenteAba" area="marketing" \/>/)
    console.log('PASS página: Gerente primeiro e abre nele (M-823: só o administrador), as demais em A–Z; ?aba=gerente&gerente=…')
  }

  // ---------- Tarefas: só ?area=marketing; barra, colunas e células
  {
    const w = mundo()
    const t = await montar(w, Tarefas, { area: 'marketing', vazio: VAZIO_TAREFAS })
    assert.deepEqual(w.chamadas.map((c) => `${c[0]} ${c[1]}`), ['GET /api/pricing/tarefas?area=marketing', 'GET /api/pricing/tarefas/opcoes?area=marketing'], 'sem centro')
    const cab = t.$$('thead th').map(texto).filter(Boolean)
    assert.deepEqual(cab, ['Marcas', 'Redes sociais', 'Tarefa', 'Frequência', 'Observação'])
    for (const fora of ['[data-filtro-plataforma]', '[data-filtro-contas]', '[data-filtro-departamento]']) assert.equal(t.$(fora), null, `sem ${fora}`)
    assert.deepEqual(t.$$('[data-filtro-barra]').map(texto), ['Marcas', 'Redes sociais'])
    // A linha: as marcas A–Z e as redes na ordem das colunas; a Observação só com o Informativo.
    const linha = (nome) => t.$$('tbody tr[data-linha-tarefa]').find((tr) => texto(tr.querySelector('[data-coluna="tarefa"]')).startsWith(nome))
    const reels = linha('Postar 1 reels')
    assert.equal(texto(reels.querySelector('[data-celula="marcas"]')), 'inova, Poofy')
    assert.equal(texto(reels.querySelector('[data-celula="redes"]')), 'Instagram, TikTok')
    assert.equal(reels.querySelector('[data-observacao="cobranca"]'), null, 'sem a linha da Cobrança')
    assert.equal(texto(reels.querySelector('[data-observacao="informativo"]')), 'Informativo: —', 'Nenhum = "—", como na Vendas')
    assert.equal(texto(linha('Stories da semana').querySelector('[data-observacao="informativo"]')), 'Informativo: londres')
    // O menu da Observação: sem o bloco da Cobrança e sem a Equipe no Informativo.
    await t.clicar(reels.querySelector('[data-celula="cobranca"]'))
    const menuObs = document.querySelector('[data-menu-celula="cobranca"]')
    assert.ok(menuObs.querySelector('[data-informativo="nenhum"]'))
    assert.equal(menuObs.querySelector('[data-informativo="equipe"]'), null, 'sem Equipe no Informativo')
    assert.equal(menuObs.querySelector('[data-cobranca]'), null, 'sem as opções da Cobrança')
    assert.equal(menuObs.querySelector('[data-rodape-cobranca]'), null)
    await t.clicar(reels.querySelector('[data-celula="cobranca"]'))
    // A célula Marcas grava na hora (as marcas inteiras; a Charlots entra).
    await t.clicar(reels.querySelector('[data-celula="marcas"]'))
    await t.clicar(document.querySelector('[data-menu-celula="marcas"] [data-marca="m-cha"]'))
    assert.deepEqual(w.chamadas.at(-1), ['PATCH', '/api/pricing/tarefas/t-reels', { marca_ids: ['m-ino', 'm-poo', 'm-cha'] }])
    assert.equal(texto(linha('Postar 1 reels').querySelector('[data-celula="marcas"]')), 'Todas (3)', 'todas marcadas: "Todas (N)", como a Plataforma')
    // A célula Redes sociais: grava na ordem das colunas.
    await t.clicar(linha('Postar 1 reels').querySelector('[data-celula="redes"]'))
    await t.clicar(document.querySelector('[data-menu-celula="redes"] [data-rede="facebook"]'))
    assert.deepEqual(w.chamadas.at(-1), ['PATCH', '/api/pricing/tarefas/t-reels', { redes: ['instagram', 'facebook', 'tiktok'] }])
    await t.clicar(linha('Postar 1 reels').querySelector('[data-celula="redes"]'))

    // + Incluir: marca, rede, frequência e a tarefa → POST sem centro, plataforma, conta e cobrança.
    await t.clicar('[data-acao="incluir"]')
    const nova = () => t.$('tr[data-linha-tarefa="nova"]')
    const salvar = () => nova().querySelector('[data-acao="salvar-tarefa"]')
    const naCelula = async (celula, sel) => {
      await t.clicar(nova().querySelector(`[data-celula="${celula}"]`))
      await t.clicar(document.querySelector(`[data-menu-celula="${celula}"] ${sel}`))
    }
    await naCelula('marcas', '[data-marca="m-poo"]')
    await naCelula('redes', '[data-rede="youtube"]')
    await naCelula('frequencia', '[data-vezes="1"]')
    const area = nova().querySelector('textarea[data-campo="nova-tarefa"]')
    area.value = 'TESTE marketing'
    area.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(salvar().disabled, false, 'com marca, rede, frequência e tarefa, o ✓ liga')
    await t.clicar(salvar())
    const post = w.chamadas.find((c) => c[0] === 'POST')
    assert.deepEqual(post, ['POST', '/api/pricing/tarefas', {
      marca_ids: ['m-poo'], redes: ['youtube'], tarefa: 'TESTE marketing', vezes_por_dia: 1, fim_de_semana: false,
      informativo_tipo: 'nenhum', area: 'marketing', dia_da_semana: null,
    }])
    assert.ok(linha('TESTE marketing'), 'a nova entra na lista')

    // O filtro da barra (Redes sociais ▾): só YouTube → só a nova.
    await t.clicar('[data-filtro-barra="redes"]')
    const op = (v) => document.querySelector(`[data-menu-filtro-barra="redes"] [data-opcao-barra="redes:${v}"]`)
    for (const r of ['instagram', 'facebook', 'tiktok']) await t.clicar(op(r))
    assert.deepEqual(t.$$('tbody tr[data-linha-tarefa]').map((tr) => texto(tr.querySelector('[data-coluna="tarefa"]'))), ['TESTE marketing'])
    assert.match(texto(t.$('[data-filtro-barra="redes"]')), /^Redes sociais \(1\)$/)
    for (const r of ['instagram', 'facebook', 'tiktok']) await t.clicar(op(r))
    await t.clicar('[data-filtro-barra="redes"]')
    assert.equal(t.$$('tbody tr[data-linha-tarefa]').length, 3)

    // O Excel: as colunas da Marketing.
    await t.clicar('[data-acao="excel-tarefas"]')
    const xl = planilhas.at(-1).linhas
    assert.deepEqual(xl[0], ['Marcas', 'Redes sociais', 'Tarefa', 'Frequência', 'Informativo'])
    assert.ok(xl.some((l) => l[0] === 'Charlots, inova, Poofy' && l[1] === 'Instagram, Facebook, TikTok' && l[2] === 'Postar 1 reels'))
    assert.match(baixados.at(-1), /marketing/)
    // Nada de Threema, sino ou Resumo.
    assert.ok(w.chamadas.every((c) => c[1].startsWith('/api/pricing/tarefas')))
    t.fechar()

    // A lista vazia: a frase da Marketing.
    const v = await montar(mundo({ tarefas: [] }), Tarefas, { area: 'marketing', vazio: VAZIO_TAREFAS })
    assert.ok(texto(v.el).includes(VAZIO_TAREFAS))
    v.fechar()
    console.log('PASS Tarefas: ?area=marketing; Marcas | Redes sociais | Tarefa | Frequência | Observação; incluir; células; filtro; Excel')
  }

  // ---------- Resumo: ?area=marketing sem centro; barra e colunas
  {
    const linhaR = (id, marcas, redes, o = {}) => ({
      id, lote_id: id, tarefa_id: 't', conta_id: null, plataforma: '', conta: '', equipe: null, tarefa: `Tarefa ${id}`,
      executada_em: '2026-12-10T12:00:00-03:00', modo: 'usuario', resumo: `Resumo ${id}`, erro: true, erro_detalhe: null,
      melhoria: null, melhoria_por_nome: null, melhoria_em: null, marcas, redes, ...o,
    })
    const w = mundo({ resumo: [linhaR('r1', ['Poofy', 'inova'], ['tiktok', 'instagram']), linhaR('r2', [], [])] })
    const r = await montar(w, Resumo, { area: 'marketing', vazio: VAZIO_RESUMO })
    const leituras = w.chamadas.map((c) => c[1])
    assert.equal(leituras.length, 1)
    const qs = new URLSearchParams(leituras[0].split('?')[1])
    assert.equal(qs.get('area'), 'marketing')
    assert.equal(qs.get('dept'), null)
    assert.equal(qs.get('segment_id'), null)
    const barra = r.$('[data-barra-resumo]')
    const botoes = [...barra.querySelectorAll('[data-filtro-barra], [data-filtro-plataforma], [data-filtro-contas], [data-filtro-equipe], [data-filtro-data], [data-acao]')]
      .map((b) => b.getAttribute('data-filtro-barra') ?? b.getAttribute('data-acao') ?? b.getAttributeNames().find((n) => n.startsWith('data-filtro')))
    // M-828 (13/12/2026): à direita, a peça do excluir em massa; a 1ª coluna é a caixinha; "Resumo" virou
    // "Erro" e a coluna Erro (Sim/Não) saiu.
    assert.deepEqual(botoes, ['marcas', 'redes', 'data-filtro-equipe', 'data-filtro-data', 'layout-resumo', 'excel-resumo', 'atualizar-resumo', 'selecionar-todos', 'excluir-selecionados'])
    const cab = [...r.$('thead tr').cells].map(texto)
    assert.deepEqual(cab, ['', 'Marcas', 'Redes sociais', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    const corpo = (n) => [...r.$$('[data-linha-resumo]')[n].cells].slice(1).map(texto)
    assert.deepEqual(corpo(0).slice(0, 3), ['inova, Poofy', 'Instagram, TikTok', '—'])
    assert.deepEqual(corpo(1).slice(0, 3), ['—', '—', '—'], 'sem marca nem rede: "—" (e a linha fica)')
    // Marcas ▾: só a Poofy → a linha sem marca sai.
    await r.clicar('[data-filtro-barra="marcas"]')
    const opM = (v) => document.querySelector(`[data-menu-filtro-barra="marcas"] [data-opcao-barra="marcas:${v}"]`)
    assert.deepEqual([...document.querySelectorAll('[data-menu-filtro-barra="marcas"] label')].map(texto), ['inova', 'Poofy', '—'])
    await r.clicar(opM('—'))
    assert.equal(r.$$('[data-linha-resumo]').length, 1)
    assert.equal(texto(r.$('[data-filtro-barra="marcas"]')), 'Marcas (2)')
    await r.clicar(opM('—'))
    await r.clicar('[data-filtro-barra="marcas"]')
    // Redes sociais ▾: na ordem das colunas.
    await r.clicar('[data-filtro-barra="redes"]')
    assert.deepEqual([...document.querySelectorAll('[data-menu-filtro-barra="redes"] label')].map(texto), ['Instagram', 'TikTok', '—'])
    await r.clicar('[data-filtro-barra="redes"]')
    // O Layout: as colunas da Marketing (sem Centro de custo, Plataforma e Conta).
    await r.clicar('[data-acao="layout-resumo"]')
    assert.deepEqual([...document.querySelectorAll('[data-layout-fixa]')].map((x) => x.getAttribute('data-layout-fixa')), ['marcas', 'redes', 'equipe', 'tarefa', 'data'])
    await r.clicar('[data-acao="layout-resumo"]')
    // O Excel.
    await r.clicar('[data-acao="excel-resumo"]')
    assert.deepEqual(planilhas.at(-1).linhas[0].slice(0, 5), ['Marcas', 'Redes sociais', 'Equipe', 'Tarefa', 'Data e hora'])
    assert.deepEqual(planilhas.at(-1).linhas[1].slice(0, 2), ['inova, Poofy', 'Instagram, TikTok'])
    assert.equal(baixados.at(-1), 'resumo-marketing-2026-12-10.xlsx')
    // Gravar a melhoria (a resposta vem sem marcas e redes): a linha fica com as dela.
    // M-828: o campo já está na linha (data-campo="melhoria-equipe"); o Enter tira o foco e grava.
    const campo = r.$$('[data-linha-resumo]')[0].querySelector('input[data-campo="melhoria-equipe"]')
    const Jan = campo.ownerDocument.defaultView
    campo.focus()
    campo.value = 'Pedir o vídeo antes'
    campo.dispatchEvent(new Jan.Event('input'))
    campo.dispatchEvent(new Jan.KeyboardEvent('keydown', { key: 'Enter' }))
    await esperar()
    assert.deepEqual(w.chamadas.at(-1), ['PATCH', '/api/pricing/resumo/r1/melhoria-equipe', { melhoria_equipe: 'Pedir o vídeo antes' }])
    assert.deepEqual(corpo(0).slice(0, 3), ['inova, Poofy', 'Instagram, TikTok', '—'])
    assert.equal(r.$$('[data-linha-resumo]')[0].querySelector('input[data-campo="melhoria-equipe"]').value, 'Pedir o vídeo antes')
    r.fechar()
    // Vazio: a frase da Marketing ("Resumo da Marketing nasce vazio").
    const v = await montar(mundo(), Resumo, { area: 'marketing', vazio: VAZIO_RESUMO })
    assert.equal(texto(v.$('[data-resumo-vazio]')), VAZIO_RESUMO)
    assert.equal(v.$('[data-filtro-equipe]') !== null, true, 'Equipes fica mesmo vazio')
    v.fechar()
    console.log('PASS Resumo: ?area=marketing; Marcas | Redes sociais | Equipes | Data …; colunas; filtros; Excel; vazio')
  }
  console.log('marketing-gerente-m722: ok')
})().catch((e) => { console.error(e); process.exit(1) })
