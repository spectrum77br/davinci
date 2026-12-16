// Run from apps/web: node tests/pricing-contas-selecao-m572.cjs
// M-572 (Harry 07/12/2026, pedido do dono; regra 18, a peça da M-550): Vendas › Contas
// incluir/excluir "como no Estoque". A página de verdade (pages/pricing/[tab].vue, sub-aba Contas),
// a peça de seleção de verdade (composables/useSelecaoLote.ts e components/SelecaoLote*.vue) e um
// DUBLÊ do servidor (as contas na memória; a rota de lote faz em CADA conta o que o DELETE de hoje
// faz: sai a linha, a irmã do par do ML e o Catálogo ML; a que não existe mais é recusada). Só
// dados FALSOS, nenhuma rede; os cliques de verdade rodam num DOM do jsdom. Os testes do pedido
// que dá para fazer sem a produção:
//  (a) sem a coluna Ações; a caixinha é a 1ª coluna (sem título); "N contas · 0 selecionadas";
//      a barra: busca | Plataforma | Contas | Equipes | Layout | Excel | Vincular | + Incluir | peça;
//  (b) filtro Plataforma: o N e o Selecionar todos só das visíveis; × limpa;
//  (c) a busca, um filtro e trocar Celular/Eletro/Mala limpam a seleção;
//  (d) + Incluir cria (Shopee TESTE-A); a célula continua editando; a caixinha não edita nem abre;
//  (e) marcar 2 e lixeira: a janela lista as 2 (plataforma + conta); Excluir ligado na hora;
//      Cancelar não exclui; Excluir: "2 excluídas" e saem da lista;
//  (f) ML com Catálogo: "ML teste-ml: saem o Clássico e o Premium e o Catálogo ML"; vai 1 id só
//      (o do Clássico); "1 excluída"; saem as 3 linhas;
//  (g) sem a permissão de excluir: caixinhas, Selecionar todos e lixeira desligados com a dica;
//      sem a de editar: + Incluir desligado com a dica; o administrador tem tudo;
//  (i) Eletro e Mala: o mesmo, cada aba com as suas contas;
//  (j) Ajuda: "+ Incluir" nos 3 lugares e a frase das caixinhas e da lixeira.
// E o contrato da peça: sem detalhe do servidor, a tela nunca pede o "só conferir" e nada vai como
// confirmado; a conta recusada (já excluída "em outra aba", ou que falhou) volta marcada com o
// motivo se ainda está na tela; a recusa da rota inteira (sem permissão) deixa todas marcadas; a
// janela aberta fecha se a seleção perde uma conta; nenhum texto novo cita o sistema de hoje.
// (h) (Histórico) e o visual de verdade ficam para a produção; a parte do servidor está em
// apps/api/tests/test_pricing_contas_excluir_varios_m572.py.
const assert = require('node:assert/strict')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0)
globalThis.cancelAnimationFrame = (h) => clearTimeout(h)
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const REL = 'pages/pricing/[tab].vue'
const FONTE = ler(REL)
const { descriptor, errors } = parse(FONTE, { filename: REL })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'pricing-m572' })
const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'pricing-m572', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])

// ═══════════════════════════════════════════════ os módulos (a peça de verdade)
// Um componente por nome, sempre o mesmo (o import vira `reka_ui_1.PopoverRoot` a cada leitura: um
// objeto novo a cada vez faria o Vue desmontar e montar o menu de novo).
const umPorNome = (fazer) => { const m = new Map(); return new Proxy({}, { get: (_, nome) => { if (!m.has(nome)) m.set(nome, fazer(nome)); return m.get(nome) } }) }
const icones = umPorNome((nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }))
// Os menus (Plataforma ▾, Contas ▾, Equipes ▾, Layout ▾) desenhados abertos, no lugar, com os data-*.
const tagDe = (nome) => String(nome).replace(/[A-Z]/g, (l, i) => (i ? '-' : '') + l.toLowerCase())
const reka = umPorNome((nome) => ({
  inheritAttrs: false,
  setup: (_p, { slots, attrs }) => () => Vue.h(tagDe(nome), Object.fromEntries(Object.entries(attrs).filter(([k]) => k.startsWith('data-'))), slots.default?.()),
}))
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  const m = /^~\/(lib|composables|utils)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    libs.set(nome, exp)
    new Function('exports', 'require', transpile(ler(`${m[1]}/${m[2]}.ts`)))(exp, requerer)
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
const conta = (id, platform, department, extra = {}) => {
  const c = {
    id, name: id, platform, department, canal: 'kit', par_id: null, listing_type: null, commission: '0.1500', sort_order: 0,
    kit_number: 1, email: null, observation: null, afiliado_pct: null, desconto_pct: null, custo_total_pct: null, margem_minima_pct: null,
    integration_id: null, segment_id: null, conta_base_id: null, conta_catalogo_id: null, margens_catalogo: null,
    equipes: [{ numero: 101, nome: 'Equipe 1' }], ...extra,
  }
  for (let i = 1; i <= 10; i++) {
    c[`margin${i}`] ??= i <= 5 ? '0.3000' : null
    c[`shipping${i}`] ??= i <= 5 ? '20' : null
    c[`slot${i}_segment_id`] ??= null
  }
  return c
}
// Celular: o ML teste-ml (Clássico + Premium, com o Catálogo ML ligado), Amazon kfa, Shopee bravo e
// loja-sh (Equipe 2). Eletro: Amazon eletro-a e Shopee eletro-b. Mala: Shopee mala-a.
const BASE = () => [
  conta('ml-c', 'mercadolivre', 'celular', { name: 'teste-ml', par_id: 'P1', listing_type: 'ml classico', commission: '0.1100' }),
  conta('ml-p', 'mercadolivre', 'celular', { name: 'teste-ml', par_id: 'P1', listing_type: 'ml premium', commission: '0.1600' }),
  conta('ml-cat', 'mercadolivre', 'celular', { name: 'teste-ml', canal: 'catalogo', conta_base_id: 'ml-c' }),
  conta('am-a', 'amazon', 'celular', { name: 'kfa' }),
  conta('sh-a', 'shopee', 'celular', { name: 'bravo' }),
  conta('sh-b', 'shopee', 'celular', { name: 'loja-sh', equipes: [{ numero: 102, nome: 'Equipe 2' }] }),
  conta('el-a', 'amazon', 'eletro', { name: 'eletro-a' }),
  conta('el-b', 'shopee', 'eletro', { name: 'eletro-b' }),
  conta('mala-a', 'shopee', 'mala', { name: 'mala-a' }),
]
const NAO_ENCONTRADA = 'Conta não encontrada (já foi excluída?).'
const FALHA = 'Não deu para concluir agora. Tente de novo.'
const SEM_CONFERIR = 'Esta tela não tem a conferência por item.'
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, status, data: { detail } })

function dubleApi({ podeExcluir }) {
  const banco = BASE()
  const calls = []
  // Contas que falham no servidor (a transação dela volta; continua lá); `rota.recusar`: a próxima
  // chamada da rota de lote é recusada inteira (o servidor diz "sem permissão").
  const falhaEm = new Set()
  const rota = { recusar: false }
  let novas = 0
  const excluirUma = (id) => {
    const row = banco.find((c) => c.id === id)
    if (!row) return NAO_ENCONTRADA
    if (falhaEm.has(id)) return FALHA
    // Como o DELETE de hoje: a linha, a irmã do par e (pelo cascade) o Catálogo ML das duas.
    const ids = new Set([row.id, ...banco.filter((c) => row.par_id && c.par_id === row.par_id && c.canal !== 'catalogo').map((c) => c.id)])
    for (const c of banco) if (c.conta_base_id && ids.has(c.conta_base_id)) ids.add(c.id)
    for (let i = banco.length - 1; i >= 0; i--) if (ids.has(banco[i].id)) banco.splice(i, 1)
    return null
  }
  const api = async (url, options = {}) => {
    const metodo = options.method ?? 'GET'
    calls.push([metodo, url, options.body === undefined ? undefined : structuredClone(Vue.toRaw(options.body))])
    if (url === '/api/pricing/accounts/excluir-varios') {
      if (!podeExcluir || rota.recusar) {
        rota.recusar = false
        throw erro(403, { code: 'forbidden' })
      }
      // Como o servidor (responder_lote sem `conferir_um`): o "só conferir" é recusado sem mexer em nada.
      if (options.body.so_conferir) throw erro(400, SEM_CONFERIR)
      const { ids } = options.body
      if (ids.length > 1000) return { excluidos: [], recusados: ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
      const excluidos = []
      const recusados = []
      for (const id of ids) {
        const motivo = excluirUma(id)
        if (motivo) recusados.push({ id, nome: id, motivo })
        else excluidos.push(id)
      }
      return { excluidos, recusados, notas: [] }
    }
    if (metodo === 'POST' && url === '/api/pricing/accounts') {
      const b = options.body
      const id = `nova-${++novas}`
      if (b.platform === 'mercadolivre') {
        banco.push(conta(`${id}-c`, 'mercadolivre', b.department, { name: b.name, par_id: id, listing_type: 'ml classico', equipes: [] }))
        banco.push(conta(`${id}-p`, 'mercadolivre', b.department, { name: b.name, par_id: id, listing_type: 'ml premium', equipes: [] }))
        return structuredClone(banco.at(-2))
      }
      banco.push(conta(id, b.platform, b.department, { name: b.name, equipes: [] }))
      return structuredClone(banco.at(-1))
    }
    const m = /^\/api\/pricing\/accounts\/([^/]+)$/.exec(url)
    if (metodo === 'PATCH' && m) {
      const c = banco.find((x) => x.id === m[1])
      if (!c) throw erro(404, { code: 'account_not_found' })
      return structuredClone(Object.assign(c, options.body))
    }
    if (metodo === 'DELETE') throw new Error(`DELETE de uma conta não existe mais na tela: ${url}`)
    if (url === '/api/pricing/accounts') return structuredClone(banco)
    if (url.startsWith('/api/pricing/ads')) return { department: 'celular', pode_editar: true, produtos: [], categorias: [], contas: {} }
    return []
  }
  return { api, banco, calls, falhaEm, rota }
}

// ═══════════════════════════════════════════════ a página no jsdom
const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const TUDO = { view: true, edit: true, delete: true }

async function montar({ admin = true, contas = TUDO, dept = 'celular' } = {}) {
  const podeExcluir = admin || contas.delete === true
  const { api, banco, calls, falhaEm, rota } = dubleApi({ podeExcluir })
  const armazenado = new Map()
  const localStorage = { getItem: (k) => (armazenado.has(k) ? armazenado.get(k) : null), setItem: (k, v) => { armazenado.set(k, String(v)) }, removeItem: (k) => { armazenado.delete(k) } }
  const user = { role: admin ? 'admin' : 'user', status: 'active', permissions: { tabela_precos: { view: true }, tabela_precos_contas: contas } }
  const auth = Vue.reactive({ user })
  const route = Vue.reactive({ params: { tab: 'contas' }, query: { dept }, path: '/pricing/contas', hash: '' })
  const router = {
    push: async (r) => { Object.assign(route, { path: r.path, query: { ...(r.query ?? {}) }, params: { tab: r.path.split('/').pop() } }) },
    replace: async (r) => { Object.assign(route, { path: r.path ?? route.path, query: { ...(r.query ?? {}) } }) },
  }
  const ajuda = { fn: null }
  const toasts = []
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick, readonly: Vue.readonly,
    onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount, definePageMeta: () => {}, navigateTo: () => {},
    useAuthStore: () => auth,
    useCan: (recurso, acao) => Vue.computed(() => auth.user.role === 'admin' || auth.user.permissions?.[recurso]?.[acao] === true),
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'),
    useApi: () => ({ api }), useRoute: () => route, useRouter: () => router,
    useAjuda: (fn) => { ajuda.fn = fn },
    useToasts: () => ({ success: (...a) => toasts.push(['ok', ...a]), error: (...a) => toasts.push(['erro', ...a]), warning: (...a) => toasts.push(['aviso', ...a]), info: () => {} }),
    confirm: () => { throw new Error('a tela não usa mais o confirm() para excluir') }, localStorage,
  }
  const requireMock = (nome) => {
    if (nome === '~/composables/useOrdemColunas') return pecaDaOrdem({ onMounted: Vue.onMounted, localStorage })
    return requerer(nome)
  }
  const mod = { exports: {} }
  // No navegador (o Nuxt troca o import.meta.client/server na hora de montar).
  globals.__importMeta = { client: true, server: false }
  const codigo = transpile(compiled.content).replace(/\bimport\.meta\b/g, '__importMeta')
  new Function('require', 'module', 'exports', ...Object.keys(globals), codigo)(requireMock, mod, mod.exports, ...Object.values(globals))
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
  const comp = { ...mod.exports.default, render: t.exports.render }

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  app.config.errorHandler = (e) => { throw e }
  const soSlot = { inheritAttrs: false, setup: (_p, { slots }) => () => Vue.h('div', slots.default?.()) }
  for (const n of ['PageHeader', 'PrecosConferencia', 'PrecosResumo', 'PrecosTarefas', 'FaturamentoPainel']) app.component(n, soSlot)
  for (const [n, c] of Object.entries(PECA)) app.component(n, c)
  const info = console.info
  console.info = () => {} // o aviso de "experimental" do <Suspense>
  try {
    app.mount(el)
    await esperar()
  } finally {
    console.info = info
  }

  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const texto = (no) => no.textContent.replace(/\s+/g, ' ').trim()
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (input, valor) => {
    input.value = valor
    input.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const barra = () => $('[data-barra-contas]')
  // As linhas das contas (na ordem da tela), pelo nome da caixinha ("ML teste-ml"), e as marcadas.
  const linhasTr = () => $$('tbody tr').filter((tr) => tr.querySelector('input[data-selecionar]'))
  const nomeDaLinha = (tr) => tr.querySelector('input[data-selecionar]').getAttribute('aria-label').replace(/^Selecionar /, '')
  const linhas = () => linhasTr().map(nomeDaLinha)
  const linhaDe = (nome) => linhasTr().find((tr) => nomeDaLinha(tr) === nome)
  const caixa = (nome) => linhaDe(nome)?.querySelector('input[data-selecionar]')
  const marcadas = () => linhasTr().filter((tr) => tr.querySelector('input[data-selecionar]').checked).map(nomeDaLinha)
  const lotes = () => calls.filter(([m, u]) => m === 'POST' && u === '/api/pricing/accounts/excluir-varios')
  const resultado = () => $('[data-aviso="resultado-selecao"]')
  const departamento = async (rotulo) => clicar($$('.abas-padrao button').find((b) => texto(b) === rotulo))
  const menu = (marca) => barra().querySelector(`[${marca}]`).closest('popover-root')
  return {
    el, $, $$, texto, clicar, digitar, janela, contador, barra, linhasTr, linhas, linhaDe, caixa, marcadas, lotes, resultado, departamento, menu,
    banco, calls, falhaEm, rota, ajuda, route, toasts, auth,
    fechar: () => { app.unmount(); el.remove(); for (const j of document.querySelectorAll('[data-janela]')) j.remove() },
  }
}

;(async () => {
  // ─────────────── o código: sem a coluna Ações nem a exclusão de uma por uma
  assert.doesNotMatch(FONTE, /function deleteAccount|Trash2|Adicionar Conta'/, 'saíram a lixeira de cada linha e o Adicionar Conta')
  const novo = FONTE.slice(FONTE.indexOf('// =========================================================== excluir várias (M-572)'), FONTE.indexOf('async function autoMatchAccounts'))
  assert.ok(novo.length > 500, 'achou o trecho novo')
  assert.doesNotMatch(novo, /bling/i, 'os textos novos não citam o sistema de hoje')
  assert.doesNotMatch(novo, /detalhe:|so_conferir|umPorUm/, 'sem detalhe do servidor: o Excluir liga na hora')

  // ─────────────── (a), (b), (c), (e): Celular com o administrador
  {
    const t = await montar()
    // (a) A barra: busca | Plataforma | Contas | Equipes | Layout | Excel | Vincular | + Incluir | a peça.
    const marcas = [...t.barra().querySelectorAll('input[placeholder="Buscar conta..."], [data-filtro-plataforma], [data-filtro-contas], [data-filtro-equipe], [data-acao], [data-contador]')]
      .filter((n) => !n.closest('popover-content'))
      .map((n) => (n.matches('input[placeholder]') ? 'busca' : n.matches('[data-filtro-plataforma]') ? 'plataforma'
        : n.matches('[data-filtro-contas]') ? 'contas' : n.matches('[data-filtro-equipe]') ? 'equipes' : n.dataset.acao || 'contador'))
    const iVincular = [...t.barra().querySelectorAll('button')].findIndex((b) => t.texto(b) === 'Vincular Integrações')
    assert.ok(iVincular > 0, 'Vincular Integrações na barra')
    assert.deepEqual(marcas, ['busca', 'plataforma', 'contas', 'equipes', 'layout-contas', 'excel-contas', 'incluir-conta',
      'selecionar-todos', 'excluir-selecionados', 'contador'])
    const botoes = [...t.barra().querySelectorAll('button')].filter((b) => !b.closest('popover-content')).map((b) => t.texto(b) || b.dataset.acao)
    assert.deepEqual(botoes.slice(-3), ['Vincular Integrações', 'Incluir', 'excluir-selecionados'], 'Vincular | + Incluir | lixeira')
    const incluir = t.$('[data-acao="incluir-conta"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', '+ Incluir branco')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), 'com o +')
    assert.doesNotMatch(t.texto(t.barra()), /Adicionar Conta|conta\(s\)|Atualizar/, 'sem Adicionar Conta, sem o N conta(s), sem Atualizar')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').getAttribute('aria-label'), 'Excluir selecionadas')
    // A 1ª coluna é a da caixinha (sem título); sem a coluna Ações (nem lixeira na linha).
    const ths = t.$$('thead th')
    assert.equal(ths[0].dataset.coluna, 'selecao')
    assert.equal(t.texto(ths[0]), '')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção')
    assert.deepEqual(ths.slice(1, 3).map(t.texto), ['Plataforma', 'Conta'])
    assert.equal(t.texto(ths.at(-1)), 'Obs', 'a última é a Obs (saiu a das ações)')
    assert.equal(t.$$('tbody [data-icone="Trash2"]').length, 0, 'sem lixeira nas linhas')
    // Uma linha por conta (o par do ML uma vez só; o Catálogo ML não é linha), na ordem do cadastro de
    // Plataforma (M-768: ML, Shopee, Amazon…).
    assert.deepEqual(t.linhas(), ['ML teste-ml', 'Shopee bravo', 'Shopee loja-sh', 'Amazon kfa'])
    for (const tr of t.linhasTr()) {
      const tds = [...tr.cells]
      assert.equal(tds[0].dataset.coluna, 'selecao', 'a caixinha é a 1ª')
      assert.equal(tds.reduce((n, c) => n + c.colSpan, 0), ths.reduce((n, c) => n + c.colSpan, 0), 'uma célula por coluna')
    }
    // "4 contas · 0 selecionadas"; lixeira desligada sem marcadas.
    assert.equal(t.contador(), '4 contas · 0 selecionadas')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true)
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'sem o × sem marcadas')

    // (b) Selecionar todos: as 4; × limpa.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '4 contas · 4 selecionadas')
    assert.deepEqual(t.marcadas(), t.linhas())
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '4 contas · 0 selecionadas', '× limpa')
    assert.deepEqual(t.marcadas(), [])
    // Filtro Plataforma só Shopee: o N e o Selecionar todos só das visíveis.
    await t.clicar(t.caixa('Amazon kfa'))
    assert.equal(t.contador(), '4 contas · 1 selecionada')
    const plat = t.menu('data-filtro-plataforma')
    await t.clicar([...plat.querySelectorAll('button')].find((b) => t.texto(b) === 'Limpar'))
    const caixaPlat = (rotulo) => [...plat.querySelectorAll('label')].find((l) => t.texto(l) === rotulo).querySelector('input')
    await t.clicar(caixaPlat('Shopee'))
    assert.deepEqual(t.linhas(), ['Shopee bravo', 'Shopee loja-sh'])
    assert.equal(t.contador(), '2 contas · 0 selecionadas', '(c) o filtro limpou a seleção')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '2 contas · 2 selecionadas')
    // Tirar o filtro (Marcar todas) limpa: nunca fica marcada conta escondida.
    await t.clicar([...plat.querySelectorAll('button')].find((b) => t.texto(b) === 'Marcar todas'))
    assert.equal(t.linhas().length, 4)
    assert.equal(t.contador(), '4 contas · 0 selecionadas', 'tirar o filtro limpou')

    // (c) A busca limpa; os filtros Contas ▾ e Equipes ▾ também.
    const busca = t.barra().querySelector('input[placeholder="Buscar conta..."]')
    await t.clicar(t.caixa('Shopee bravo'))
    await t.digitar(busca, 'loja')
    assert.deepEqual(t.linhas(), ['Shopee loja-sh'])
    assert.equal(t.contador(), '1 conta · 0 selecionadas', 'a busca limpou')
    await t.digitar(busca, '')
    await t.clicar(t.caixa('Shopee bravo'))
    const nomes = t.menu('data-filtro-contas')
    await t.clicar([...nomes.querySelectorAll('label')].find((l) => t.texto(l) === 'kfa').querySelector('input'))
    assert.equal(t.contador(), '3 contas · 0 selecionadas', 'o Contas ▾ limpou')
    await t.clicar([...nomes.querySelectorAll('button')].find((b) => t.texto(b) === 'Marcar todas'))
    await t.clicar(t.caixa('Shopee bravo'))
    const equipes = t.menu('data-filtro-equipe')
    await t.clicar([...equipes.querySelectorAll('label')].find((l) => t.texto(l) === 'Equipe 2').querySelector('input'))
    assert.equal(t.contador(), '3 contas · 0 selecionadas', 'o Equipes ▾ limpou')
    await t.clicar([...equipes.querySelectorAll('button')].find((b) => t.texto(b) === 'Marcar todas'))
    assert.equal(t.contador(), '4 contas · 0 selecionadas')

    // A caixinha não edita nem abre nada; nada foi ao servidor.
    const semCaixa = () => [...t.linhaDe('Amazon kfa').cells].slice(1).map((c) => c.outerHTML).join('')
    const antes = semCaixa()
    await t.clicar(t.caixa('Amazon kfa'))
    assert.equal(t.caixa('Amazon kfa').checked, true)
    assert.ok(semCaixa() === antes, 'fora a caixinha, a linha não mudou (nenhuma célula abriu)')
    assert.equal(t.$$('tbody .ring-blue-500').length, 0, 'nenhuma célula em edição')
    assert.equal(t.janela(), null)
    assert.equal(t.calls.filter(([m]) => m !== 'GET').length, 0, 'marcar não grava nada')
    await t.clicar('[data-acao="limpar-selecao"]')

    // (e) Marcar 2 e lixeira: a janela lista as 2 (plataforma + conta); Excluir ligado na hora.
    await t.clicar(t.caixa('Amazon kfa'))
    await t.clicar(t.caixa('Shopee bravo'))
    assert.equal(t.contador(), '4 contas · 2 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    let j = t.janela()
    assert.ok(j, 'a janela abriu')
    assert.equal(t.texto(j.querySelector('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.deepEqual([...j.querySelectorAll('[data-lista-contas-excluir] li')].map(t.texto), ['Shopee bravo', 'Amazon kfa'])
    assert.equal(j.querySelector('[data-lista-selecao]'), null, 'a lista é a da tela (com os avisos), não a padrão')
    assert.equal(j.querySelector('[data-aviso="detalhe-carregando"]'), null, 'sem "Conferindo…"')
    const excluir = j.querySelector('[data-acao="confirmar-selecao"]')
    assert.equal(t.texto(excluir), 'Excluir')
    assert.equal(excluir.disabled, false, 'Excluir ligado na hora (sem detalhe do servidor)')
    assert.ok(excluir.classList.contains('btn-destructive'), 'o botão padrão de excluir')
    assert.equal(t.texto(j.querySelector('[data-acao="cancelar-selecao"]')), 'Cancelar')
    assert.equal(t.lotes().length, 0, 'abrir a janela não pergunta nada ao servidor')
    // Cancelar não exclui.
    await t.clicar(j.querySelector('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.lotes().length, 0)
    assert.equal(t.banco.length, 9)
    assert.equal(t.contador(), '4 contas · 2 selecionadas', 'Cancelar não desmarca')
    // Excluir: "2 excluídas" e saem da lista.
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.lotes().length, 1)
    assert.deepEqual(t.lotes()[0][2], { ids: ['sh-a', 'am-a'], confirmados: [], vistos: {} }, '1 id por linha, nada confirmado, sem o "só conferir"')
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídas.')
    assert.deepEqual(t.linhas(), ['ML teste-ml', 'Shopee loja-sh'], 'saíram da lista (relida)')
    assert.equal(t.contador(), '2 contas · 0 selecionadas')
    assert.ok(!t.banco.some((c) => ['am-a', 'sh-a'].includes(c.id)))

    // (f) ML com o Catálogo ML: a linha da janela avisa; vai 1 id só (o do Clássico); "1 excluída".
    await t.clicar(t.caixa('ML teste-ml'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    j = t.janela()
    assert.deepEqual([...j.querySelectorAll('[data-lista-contas-excluir] li')].map(t.texto), ['ML teste-ml: saem o Clássico e o Premium e o Catálogo ML'])
    assert.equal(j.querySelector('[data-acao="confirmar-selecao"]').disabled, false)
    await t.clicar(j.querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.lotes()[1][2].ids, ['ml-c'], 'nunca os 2 ids do par')
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    assert.ok(!t.banco.some((c) => ['ml-c', 'ml-p', 'ml-cat'].includes(c.id)), 'saíram o Clássico, o Premium e o Catálogo ML')
    assert.deepEqual(t.linhas(), ['Shopee loja-sh'])
    // O × do aviso fecha.
    await t.clicar(t.resultado().querySelector('[data-acao="fechar-resultado"]'))
    assert.equal(t.resultado(), null)
    t.fechar()
  }

  // ─────────────── recusas: já excluída "em outra aba" (some da tela) e uma que falhou (fica marcada)
  {
    const t = await montar()
    await t.clicar(t.caixa('Amazon kfa'))
    await t.clicar(t.caixa('Shopee bravo'))
    await t.clicar(t.caixa('Shopee loja-sh'))
    t.banco.splice(t.banco.findIndex((c) => c.id === 'sh-a'), 1) // excluída noutra aba
    t.falhaEm.add('sh-b')
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    const r = t.resultado()
    assert.equal(t.texto(r.querySelector('[data-texto="resultado"]')), '1 excluída; 2 recusadas:')
    assert.deepEqual([...r.querySelectorAll('[data-lista-recusados] li')].map(t.texto),
      [`Shopee bravo: ${NAO_ENCONTRADA}`, `Shopee loja-sh: ${FALHA}`], 'o nome da tela e o motivo do servidor')
    assert.deepEqual(t.linhas(), ['ML teste-ml', 'Shopee loja-sh'])
    assert.deepEqual(t.marcadas(), ['Shopee loja-sh'], 'a recusada que continua na tela segue marcada')
    assert.equal(t.contador(), '2 contas · 1 selecionada')
    // A janela aberta fecha se a seleção perde uma conta (a busca mudou) e nada vai ao servidor.
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.janela())
    await t.digitar(t.barra().querySelector('input[placeholder="Buscar conta..."]'), 'teste')
    assert.equal(t.janela(), null, 'a janela fechou')
    assert.equal(t.lotes().length, 1)
    // A rota recusada inteira (o servidor diz "sem permissão"): nada sai, todas seguem marcadas.
    await t.digitar(t.barra().querySelector('input[placeholder="Buscar conta..."]'), '')
    await t.clicar('[data-acao="selecionar-todos"]')
    t.rota.recusar = true
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual([...t.resultado().querySelectorAll('[data-lista-recusados] li')].map(t.texto),
      ['ML teste-ml: Sem permissão.', 'Shopee loja-sh: Sem permissão.'])
    assert.deepEqual(t.marcadas(), ['ML teste-ml', 'Shopee loja-sh'], 'todas seguem marcadas')
    assert.ok(t.banco.some((c) => c.id === 'ml-c') && t.banco.some((c) => c.id === 'sh-b'), 'nada saiu')
    t.fechar()
  }

  // ─────────────── (d) + Incluir cria; a célula continua editando
  {
    const t = await montar()
    assert.equal(t.$('#new-acc-name'), null)
    await t.clicar('[data-acao="incluir-conta"]')
    const nome = t.$('#new-acc-name')
    assert.ok(nome, 'a linha nova (a mesma do Adicionar Conta)')
    assert.equal(t.$('[data-acao="incluir-conta"]').disabled, true, 'com a linha aberta, o + Incluir espera')
    const novaTr = nome.closest('tr')
    assert.equal(novaTr.cells[0].dataset.coluna, 'selecao')
    assert.equal(novaTr.cells[0].querySelector('input'), null, 'a linha nova não tem caixinha')
    const plataforma = novaTr.querySelector('select')
    plataforma.value = 'shopee'
    plataforma.dispatchEvent(new window.Event('change'))
    await t.digitar(nome, 'TESTE-A')
    await t.clicar(novaTr.querySelector('[data-acao="criar-conta"]'))
    const post = t.calls.find(([m, u]) => m === 'POST' && u === '/api/pricing/accounts')
    assert.deepEqual(post[2], { name: 'TESTE-A', platform: 'shopee', department: 'celular', kit_number: 1 })
    assert.equal(t.$('#new-acc-name'), null, 'a linha nova fechou')
    assert.ok(t.linhas().includes('Shopee TESTE-A'))
    assert.equal(t.contador(), '5 contas · 0 selecionadas')
    // Editar a célula da conta nova grava (PATCH), como hoje.
    const span = [...t.linhaDe('Shopee TESTE-A').querySelectorAll('[data-coluna-fixa="conta"] span')].find((s) => t.texto(s) === 'TESTE-A')
    await t.clicar(span)
    const edit = t.linhaDe('Shopee TESTE-A').querySelector('[data-coluna-fixa="conta"] input[type="text"]')
    assert.ok(edit, 'a célula abriu para editar')
    await t.digitar(edit, 'TESTE-A2')
    edit.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    const patch = t.calls.find(([m, u]) => m === 'PATCH' && u === '/api/pricing/accounts/nova-1')
    assert.deepEqual(patch?.[2], { name: 'TESTE-A2' }, 'a célula gravou')
    // Desistir (×) fecha a linha nova sem criar.
    await t.clicar('[data-acao="incluir-conta"]')
    await t.clicar(t.$('#new-acc-name').closest('tr').querySelector('[data-acao="desistir-conta"]'))
    assert.equal(t.$('#new-acc-name'), null)
    assert.equal(t.calls.filter(([m, u]) => m === 'POST' && u === '/api/pricing/accounts').length, 1)
    t.fechar()
  }

  // ─────────────── (g) permissões: ninguém ganha nem perde acesso
  {
    // Edita, mas não exclui: caixinhas, Selecionar todos e lixeira desligados com a dica; + Incluir ligado.
    const t = await montar({ admin: false, contas: { view: true, edit: true } })
    const dica = 'Sem a permissão de excluir Contas'
    assert.ok(t.linhas().length > 0)
    for (const tr of t.linhasTr()) {
      const c = tr.querySelector('input[data-selecionar]')
      assert.equal(c.disabled, true, 'caixinha desligada')
      assert.equal(c.closest('[data-caixa-selecao]').title, dica)
    }
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    assert.equal(t.$('[data-acao="selecionar-todos"]').closest('label').title, dica)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, dica)
    assert.equal(t.$('[data-acao="incluir-conta"]').disabled, false)
    assert.ok([...t.barra().querySelectorAll('button')].some((b) => t.texto(b) === 'Vincular Integrações'), 'Vincular como hoje')
    t.fechar()
  }
  {
    // Exclui, mas não edita: + Incluir desligado com a dica (e Vincular some, como hoje); caixinhas ligadas.
    const t = await montar({ admin: false, contas: { view: true, delete: true } })
    const incluir = t.$('[data-acao="incluir-conta"]')
    assert.equal(incluir.disabled, true)
    assert.equal(incluir.title, 'Sem a permissão de editar Contas')
    assert.ok(![...t.barra().querySelectorAll('button')].some((b) => t.texto(b) === 'Vincular Integrações'), 'Vincular só com editar (como hoje)')
    assert.equal(t.caixa('Amazon kfa').disabled, false)
    await t.clicar(t.caixa('Amazon kfa'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    t.fechar()
  }
  {
    // Só vê: + Incluir e caixinhas desligados.
    const t = await montar({ admin: false, contas: { view: true } })
    assert.equal(t.$('[data-acao="incluir-conta"]').disabled, true)
    assert.equal(t.caixa('Amazon kfa').disabled, true)
    t.fechar()
  }

  // ─────────────── (i) Eletro e Mala: cada aba com as suas contas; trocar limpa
  {
    const t = await montar()
    await t.clicar(t.caixa('Amazon kfa'))
    assert.equal(t.contador(), '4 contas · 1 selecionada')
    await t.departamento('Eletro')
    assert.equal(t.route.query.dept, 'eletro')
    assert.deepEqual(t.linhas(), ['Shopee eletro-b', 'Amazon eletro-a'])
    assert.equal(t.contador(), '2 contas · 0 selecionadas', 'trocar Celular → Eletro limpou')
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...t.janela().querySelectorAll('[data-lista-contas-excluir] li')].map(t.texto), ['Shopee eletro-b', 'Amazon eletro-a'])
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídas.')
    assert.deepEqual(t.lotes().at(-1)[2].ids, ['el-b', 'el-a'])
    assert.deepEqual(t.linhas(), [])
    assert.equal(t.contador(), '0 contas · 0 selecionadas')
    await t.departamento('Mala')
    assert.deepEqual(t.linhas(), ['Shopee mala-a'])
    assert.equal(t.contador(), '1 conta · 0 selecionadas')
    await t.clicar(t.caixa('Shopee mala-a'))
    assert.equal(t.contador(), '1 conta · 1 selecionada')
    await t.departamento('Celular')
    assert.equal(t.contador(), '4 contas · 0 selecionadas', 'Mala → Celular limpou')
    assert.ok(t.banco.some((c) => c.id === 'mala-a'), 'a Mala não foi tocada')
    t.fechar()
  }

  // ─────────────── (j) Ajuda · Contas
  {
    const t = await montar()
    const ajuda = t.ajuda.fn()
    assert.equal(ajuda.titulo, 'Contas')
    const tudo = JSON.stringify(ajuda)
    assert.doesNotMatch(tudo, /Adicionar Conta/)
    assert.equal(tudo.split('+ Incluir').length - 1, 3, '"+ Incluir" nos 3 lugares')
    const barra = ajuda.conteudo.find((s) => s.titulo === 'Barra de botões').itens
    assert.ok(barra.some((i) => i.termo === '+ Incluir'))
    const cx = barra.find((i) => i.termo === 'Caixinhas e lixeira')
    assert.match(cx.texto, /excluem várias contas de uma vez/)
    assert.match(cx.texto, /saem o Clássico e o Premium/)
    assert.doesNotMatch(cx.texto, /bling/i)
    t.fechar()
  }

  console.log('pricing-contas-selecao-m572: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
