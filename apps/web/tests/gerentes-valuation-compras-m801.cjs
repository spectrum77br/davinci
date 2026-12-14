// Run from apps/web: node tests/gerentes-valuation-compras-m801.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-801 (11/12/2026; pedido do dono): o Gerente da Valuation e o da Compras — o PrecosTarefas DE VERDADE
// (`area="valuation"` e `area="compras"`) num DOM do jsdom, com o servidor dublê (o molde do m728). As
// tarefas funcionam como as da Contas, SEM o Centro de custo e SEM o Agente. O que estas travas protegem:
//  - as leituras: só GET /api/pricing/tarefas?area=<área> e /tarefas/opcoes?area=<área> (sem centro);
//  - as colunas: caixinha | Tarefa | Frequência | Observação (sem Centro de custo, Agente, Plataforma,
//    Conta, Marcas e Redes sociais);
//  - a barra: Buscar tarefa... | Layout ▾ | Excel | + Incluir … a peça (sem filtros de centro/agente);
//  - a Observação: Cobrança Nenhuma ou um usuário; Informativo Nenhum ou um usuário (sem "Plataforma",
//    sem Equipes, sem o rodapé das equipes);
//  - o POST da linha nova com o corpo exato (sem centros, plataformas, contas, marcas, redes e Agente);
//  - o Excel só com Tarefa, Frequência, Cobrança e Informativo;
//  - lib/gerentes.ts: as áreas novas, quem vê (Valuation só o administrador; Compras, o ver de importacao)
//    e as listas sem centro / só tarefa.
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — a Compras também (o ver de importacao não abre mais);
// a Compras e a Valuation não têm a sub-aba Chamados. M-825: o Jurídico entra nas listas (tests/juridico-gerente-m825.cjs).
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
const Barra = componente('../components/SelecaoLoteBarra.vue')
const Caixa = componente('../components/SelecaoLoteCaixa.vue')
const Resultado = componente('../components/SelecaoLoteResultado.vue')

// ---------------------------------------------------------------- o servidor dublê
const USUARIOS = [{ id: 'u-lon', nome: 'londres' }, { id: 'u-isr', nome: 'israel' }]
const usuario = (id) => USUARIOS.find((u) => u.id === id) ?? null

function gravada(area, id, texto, o = {}) {
  return {
    id, area, segment_id: null, segment_ids: [], plataformas: [], contas: [], tarefa: texto,
    centro_custo_ids: [], agente_tipo: 'todos', agente_ids: [], marca_ids: [], redes: [],
    vezes_por_dia: 1, fim_de_semana: false, dia_da_semana: null,
    cobranca_tipo: 'nenhuma', cobranca_usuario_id: null,
    informativo_tipo: 'nenhum', informativo_usuario_id: null,
    ativo: true, criado_em: '2026-12-11T12:00:00Z', criado_por_nome: 'heisenberg', ultimo_disparo_em: null, ...o,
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
const HOJE = (area) => [
  gravada(area, 't-conferir', 'Conferir o estoque\n1. Bling\n2. físico', { vezes_por_dia: 2, cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-lon' }),
  gravada(area, 't-avisar', 'Avisar o dono', { informativo_tipo: 'usuario', informativo_usuario_id: 'u-lon' }),
  gravada(area, 't-semana', 'Revisar a semana', { dia_da_semana: 0 }),
]

function mundo(area, { user = { role: 'admin' } } = {}) {
  const w = { user, chamadas: [], tarefas: HOJE(area), novas: 0 }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    const admin = w.user.role === 'admin'
    if (url === `/api/pricing/tarefas?area=${area}` && metodo === 'GET') return w.tarefas.map(saida)
    if (url === `/api/pricing/tarefas/opcoes?area=${area}` && metodo === 'GET') {
      return {
        plataformas: [], contas: [], usuarios: admin ? USUARIOS : [], equipes: [], marcas: [], redes: [],
        centros_custo: [], agentes: [],
      }
    }
    if (url === '/api/pricing/tarefas' && metodo === 'POST') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const b = opts.body
      const t = gravada(area, `nova-${++w.novas}`, b.tarefa, {
        vezes_por_dia: b.vezes_por_dia, dia_da_semana: b.dia_da_semana ?? null,
        cobranca_tipo: b.cobranca_tipo, cobranca_usuario_id: b.cobranca_usuario_id ?? null,
        informativo_tipo: b.informativo_tipo, informativo_usuario_id: b.informativo_usuario_id ?? null,
      })
      w.tarefas.push(t)
      return saida(t)
    }
    const uma = /^\/api\/pricing\/tarefas\/([^/?]+)$/.exec(url)
    if (uma && metodo === 'PATCH') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const t = w.tarefas.find((x) => x.id === uma[1])
      for (const k of ['cobranca_tipo', 'cobranca_usuario_id', 'informativo_tipo', 'informativo_usuario_id', 'tarefa', 'vezes_por_dia', 'dia_da_semana', 'fim_de_semana']) {
        if (k in opts.body) t[k] = opts.body[k]
      }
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
async function montar(w, props) {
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
  // As linhas gravadas, pelo nome (o 1º pedaço da célula Tarefa).
  const gravadas = () => $$('tbody tr[data-linha-tarefa]').filter((tr) => tr.getAttribute('data-linha-tarefa') !== 'nova')
  const nomeDa = (tr) => texto(tr.querySelector('[data-coluna="tarefa"] [data-texto-tarefa] > div') || tr.querySelector('[data-coluna="tarefa"]'))
  const nomes = () => gravadas().map(nomeDa)
  const linha = (nome) => gravadas().find((tr) => nomeDa(tr) === nome)
  const celula = (nome, c) => texto(linha(nome)?.querySelector(`[data-celula="${c}"], [data-leitura="${c}"]`))
  const menu = (c) => document.querySelector(`[data-menu-celula="${c}"]`)
  const menuBarra = (c) => document.querySelector(`[data-menu-filtro-barra="${c}"]`)
  const caixasDe = (raiz, attr) => [...raiz.querySelectorAll(`input[${attr}]`)].map((i) => [i.getAttribute(attr), i.checked])
  return { el, $, $$, clicar, digitar, gravadas, nomes, linha, celula, menu, menuBarra, caixasDe, fechar: () => { app.unmount(); el.remove() } }
}
const ultimaChamada = (w) => w.chamadas.at(-1)

;(async () => {
  for (const [area, nomeDaArea] of [['valuation', 'Valuation'], ['compras', 'Compras']]) {
    // ---------- leituras, barra, colunas e células
    {
      const w = mundo(area)
      const t = await montar(w, { area, vazio: `Nenhuma tarefa da ${nomeDaArea} ainda.` })
      assert.deepEqual(w.chamadas.map((c) => `${c[0]} ${c[1]}`), [`GET /api/pricing/tarefas?area=${area}`, `GET /api/pricing/tarefas/opcoes?area=${area}`],
        'só as duas leituras da área (sem centro, sem /api/segments)')
      assert.deepEqual(t.$$('thead th').map((th) => th.getAttribute('data-coluna')), ['selecao', 'tarefa', 'frequencia', 'cobranca'])
      assert.deepEqual(t.$$('thead th').map(texto), ['', 'Tarefa', 'Frequência', 'Observação'])
      for (const fora of ['[data-filtro-plataforma]', '[data-filtro-contas]', '[data-filtro-departamento]', '[data-filtro-barra]',
        '[data-coluna="plataforma"]', '[data-coluna="conta"]', '[data-coluna="centro"]', '[data-coluna="agente"]', '[data-coluna="marcas"]', '[data-coluna="redes"]']) {
        assert.equal(t.$(fora), null, `${area}: sem ${fora}`)
      }
      const barra = t.$('[data-barra-tarefas]')
      const filhos = [...barra.children].map((c) => {
        if (c.querySelector('[data-campo="busca-tarefas"]')) return 'busca'
        if (c.matches('[data-selecao]')) return 'peça'
        return texto(c)
      })
      assert.deepEqual(filhos, ['busca', 'Layout', 'Excel', 'Incluir', 'peça'])
      assert.equal(texto(t.$('[data-contador]').firstChild), '3 tarefas · 0 selecionadas')
      // Só pela tarefa (A–Z).
      assert.deepEqual(t.nomes(), ['Avisar o dono', 'Conferir o estoque', 'Revisar a semana'])
      assert.equal(t.celula('Conferir o estoque', 'frequencia'), '2x ao dia')
      assert.equal(t.celula('Revisar a semana', 'frequencia'), '1x por semana · segunda')
      const obs = (nome) => [...t.linha(nome).querySelectorAll('[data-observacao]')].map(texto)
      assert.deepEqual(obs('Conferir o estoque'), ['Cobrança: londres', 'Informativo: —'])
      assert.deepEqual(obs('Avisar o dono'), ['Cobrança: —', 'Informativo: londres'])

      // ---- O menu da Observação: Cobrança Nenhuma | usuários; Informativo Nenhum | usuários.
      await t.clicar(t.linha('Avisar o dono').querySelector('[data-celula="cobranca"]'))
      const mo = t.menu('cobranca')
      assert.equal(texto(mo.querySelector('[data-nota-cobranca]')),
        'Cobrança: quem faz ou cobra a tarefa (pelo Threema cobra o usuário). Informativo: quem só recebe o aviso pelo Threema, sem cobrança.')
      assert.deepEqual(t.caixasDe(mo, 'data-cobranca'), [['nenhuma', true]], 'sem "Plataforma" e sem Equipes')
      assert.deepEqual(t.caixasDe(mo, 'data-cobranca-usuario'), [['u-isr', false], ['u-lon', false]])
      assert.deepEqual(t.caixasDe(mo, 'data-informativo'), [['nenhum', false]], 'sem Equipes no Informativo')
      assert.equal(mo.querySelector('[data-rodape-cobranca]'), null, 'sem o rodapé das equipes')
      assert.ok(!texto(mo).includes('Plataforma') && !texto(mo).includes('Equipes'))
      await t.clicar(mo.querySelector('[data-cobranca-usuario="u-isr"]'))
      assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-avisar', { cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-isr' }])
      assert.deepEqual(obs('Avisar o dono'), ['Cobrança: israel', 'Informativo: londres'])
      await t.clicar(t.linha('Avisar o dono').querySelector('[data-celula="cobranca"]'))

      // ---- O Excel: só Tarefa, Frequência, Cobrança e Informativo.
      await t.clicar('[data-acao="excel-tarefas"]')
      assert.deepEqual(planilhas.at(-1).linhas[0], ['Tarefa', 'Frequência', 'Cobrança', 'Informativo'])
      assert.equal(planilhas.at(-1).linhas.length, 4)
      assert.equal(baixados.at(-1), `tarefas-${area}-2026-12-10.xlsx`)
      t.fechar()
    }

    // ---------- + Incluir: o POST exato (sem centro, plataforma, conta, marcas, redes e Agente)
    {
      const w = mundo(area)
      const t = await montar(w, { area, vazio: 'x' })
      await t.clicar('[data-acao="incluir"]')
      const nova = () => t.$('tr[data-linha-tarefa="nova"]')
      assert.ok(nova(), 'a linha nova no alto')
      assert.deepEqual([...nova().querySelectorAll('[data-celula]')].map((c) => c.getAttribute('data-celula')), ['tarefa', 'frequencia', 'cobranca'].filter((c) => nova().querySelector(`[data-celula="${c}"]`)))
      assert.equal(nova().querySelector('[data-celula="centro"]'), null)
      assert.equal(nova().querySelector('[data-celula="agente"]'), null)
      const salvar = () => nova().querySelector('[data-acao="salvar-tarefa"]')
      const naCelula = async (c, sel) => {
        await t.clicar(nova().querySelector(`[data-celula="${c}"]`))
        await t.clicar(t.menu(c).querySelector(sel))
      }
      const fecharCelula = (c) => t.clicar(nova().querySelector(`[data-celula="${c}"]`))
      await naCelula('frequencia', '[data-vezes="1"]')
      await fecharCelula('frequencia')
      await t.digitar(nova().querySelector('textarea[data-campo="nova-tarefa"]'), `TESTE ${area}`)
      assert.equal(salvar().disabled, true, 'sem a Cobrança, o ✓ não liga (como na Contas)')
      await naCelula('cobranca', '[data-cobranca-usuario="u-lon"]')
      await t.clicar(t.menu('cobranca').querySelector('[data-informativo-usuario="u-isr"]'))
      await fecharCelula('cobranca')
      assert.equal(salvar().disabled, false)
      await t.clicar(salvar())
      assert.deepEqual(ultimaChamada(w), ['POST', '/api/pricing/tarefas', {
        tarefa: `TESTE ${area}`, vezes_por_dia: 1, fim_de_semana: false, cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-lon',
        informativo_tipo: 'usuario', informativo_usuario_id: 'u-isr', area, dia_da_semana: null,
      }])
      assert.equal(nova(), null, 'a linha nova fechou')
      // A mais simples: Cobrança "Nenhuma", Informativo "Nenhum".
      await t.clicar('[data-acao="incluir"]')
      await naCelula('frequencia', '[data-vezes="2"]')
      await fecharCelula('frequencia')
      await naCelula('cobranca', '[data-cobranca="nenhuma"]')
      await fecharCelula('cobranca')
      await t.digitar(nova().querySelector('textarea[data-campo="nova-tarefa"]'), 'TESTE simples')
      await t.clicar(salvar())
      assert.deepEqual(ultimaChamada(w), ['POST', '/api/pricing/tarefas', {
        tarefa: 'TESTE simples', vezes_por_dia: 2, fim_de_semana: false, cobranca_tipo: 'nenhuma', informativo_tipo: 'nenhum', area, dia_da_semana: null,
      }])
      assert.equal(texto(t.$('[data-contador]').firstChild), '5 tarefas · 0 selecionadas')
      t.fechar()
    }

    // ---------- quem não é administrador só lê (sem Incluir que grave)
    {
      const w = mundo(area, { user: { role: 'user' } })
      const t = await montar(w, { area, vazio: 'x' })
      assert.equal(t.$('[data-acao="incluir"]')?.disabled ?? true, true)
      assert.ok(w.chamadas.every((c) => c[0] === 'GET'))
      t.fechar()
    }
    console.log(`PASS ${nomeDaArea} › Gerente › Tarefas: Tarefa | Frequência | Observação (Nenhuma/usuário), POST exato, Excel`)
  }

  // ---------- lib/gerentes.ts: as áreas novas e quem vê
  {
    const L = requerer('~/lib/gerentes')
    // M-825: + o Jurídico (sem centro e só tarefa, como a Valuation e a Compras).
    // M-830 (13/12/2026): + a Chamados.
    assert.deepEqual(Object.keys(L.REGRAS_GERENTE), ['estoque', 'pedidos', 'conciliacao', 'marketing', 'atendimento', 'contas', 'valuation', 'compras', 'juridico', 'chamados'])
    assert.deepEqual([...L.AREAS_SEM_CENTRO_WEB], ['marketing', 'contas', 'valuation', 'compras', 'juridico'])
    assert.deepEqual([...L.AREAS_SO_TAREFA_WEB], ['valuation', 'compras', 'juridico'])
    const admin = { role: 'admin', permissions: {} }
    const comprador = { role: 'user', permissions: { importacao: { view: true } } }
    const financeiro = { role: 'user', permissions: { financeiro_valuation: { view: true }, valuation: { view: true } } }
    for (const f of [L.podeVerTarefas, L.podeVerResumo]) {
      assert.equal(f(admin, 'valuation'), true)
      assert.equal(f(financeiro, 'valuation'), false, 'a Valuation é só do administrador')
      assert.equal(f(comprador, 'valuation'), false)
      assert.equal(f(admin, 'compras'), true)
      // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, o ver de importacao abria a Compras).
      assert.equal(f(comprador, 'compras'), false, 'a Compras: o ver de importacao não abre mais')
      assert.equal(f(financeiro, 'compras'), false)
      assert.equal(f(null, 'compras'), false)
    }
    // M-823: a Compras e a Valuation sem a sub-aba Chamados (fora do mapa das origens).
    for (const area of ['valuation', 'compras']) {
      assert.equal(L.temChamados(area), false, area)
      assert.deepEqual(L.origensDoGerente(area), [], area)
    }
    assert.equal(L.ehAreaGerente('valuation'), true)
    assert.equal(L.ehAreaGerente('compras'), true)
    assert.equal(L.fraseTarefasVazia('compras'), 'Nenhuma tarefa da Compras ainda. Use Incluir para criar a primeira.')
    assert.equal(L.fraseTarefasVazia('valuation'), 'Nenhuma tarefa da Valuation ainda. Use Incluir para criar a primeira.')
    // Os componentes escrevem as listas por extenso (os testes das telas dublam a lib): têm de bater.
    const fonte = (rel) => ler(rel).replace(/\/\/[^\n]*\n/g, '\n')
    // M-825: + o Jurídico nas três.
    assert.match(fonte('../components/PrecosTarefas.vue'), /const ehSoTarefa = areaDaTela === 'valuation' \|\| areaDaTela === 'compras' \|\| areaDaTela === 'juridico'\n/)
    assert.match(fonte('../components/PrecosResumo.vue'), /const ehSoTarefa = areaDaTela === 'valuation' \|\| areaDaTela === 'compras' \|\| areaDaTela === 'juridico'\nconst semCentro = ehMkt \|\| ehContas \|\| ehSoTarefa\n/)
    assert.match(fonte('../components/GerenteArea.vue'), /props\.area !== 'marketing' && props\.area !== 'contas' && props\.area !== 'valuation' && props\.area !== 'compras'\n\s*&& props\.area !== 'juridico',/)
    console.log('PASS lib/gerentes: Valuation e Compras (M-823: só o administrador) sem centro e só tarefa, sem Chamados')
  }
  console.log('OK gerentes-valuation-compras-m801')
})().catch((e) => { console.error(e); process.exit(1) })
