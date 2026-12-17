// Run from apps/web: node tests/centros-abas-vendas-m984.cjs
// M-984 (Prévia 173, Parte C3; 16/12/2026): a Vendas mostra só os botões dos departamentos que os
// centros de custo da pessoa abrem (o /me manda `centros_departamentos`; null = todos). O dono: "ele so
// conseguira ver os produtos do centro de custo que ele tiver acesso" (a marrocos, só Mala). O ?dept= de
// fora abre o 1º permitido (o Celular, se ela o tem). O Faturamento segue a permissão de hoje.
// A página DE VERDADE (pages/pricing/[tab].vue, sub-aba Contas), no molde do pricing-contas-selecao-m572
// (copiado de lá: a montagem e o dublê do servidor). A cerca do servidor é a M-982
// (apps/api/tests/test_centros_custo_usuario_m982.py). Só dados FALSOS.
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

// M-984 (correção): `aba` = a sub-aba do endereço (/pricing/contas, /pricing/tabela…); `precos`,
// `faturamento` e `marketing` = as permissões tabela_precos, faturamento e marketing (Ads) da pessoa.
async function montar({ admin = true, contas = TUDO, dept = 'celular', centros, aba = 'contas', precos = true, faturamento = true, marketing = false } = {}) {
  const podeExcluir = admin || contas.delete === true
  const { api, banco, calls, falhaEm, rota } = dubleApi({ podeExcluir })
  const armazenado = new Map()
  const localStorage = { getItem: (k) => (armazenado.has(k) ? armazenado.get(k) : null), setItem: (k, v) => { armazenado.set(k, String(v)) }, removeItem: (k) => { armazenado.delete(k) } }
  const permissions = { tabela_precos_contas: contas }
  if (precos) permissions.tabela_precos = { view: true }
  if (faturamento) permissions.faturamento = { view: true }
  if (marketing) permissions.marketing = { view: true }
  const user = { role: admin ? 'admin' : 'user', status: 'active', centros_departamentos: centros, permissions }
  const auth = Vue.reactive({ user })
  const route = Vue.reactive({ params: { tab: aba }, query: dept ? { dept } : {}, path: `/pricing/${aba}`, hash: '' })
  const router = {
    push: async (r) => { Object.assign(route, { path: r.path, query: { ...(r.query ?? {}) }, params: { tab: r.path.split('/').pop() } }) },
    replace: async (r) => { Object.assign(route, { path: r.path ?? route.path, query: { ...(r.query ?? {}) } }) },
  }
  const ajuda = { fn: null }
  const toasts = []
  // M-984 (correção): o definePageMeta guarda o meta da página (o middleware dela roda no teste) e o
  // navigateTo devolve para onde iria.
  const meta = { valor: null }
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick, readonly: Vue.readonly,
    onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount,
    definePageMeta: (m) => { meta.valor = m },
    navigateTo: (destino, opcoes) => ({ navegou: destino, opcoes }),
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
  for (const n of ['PageHeader', 'PrecosResumo', 'PrecosTarefas']) app.component(n, soSlot)
  // M-984 (correção): o Faturamento e os Ads com uma marca, para saber se montaram.
  app.component('FaturamentoPainel', { inheritAttrs: false, setup: () => () => Vue.h('div', { 'data-faturamento-painel': '' }) })
  app.component('PrecosConferencia', { inheritAttrs: false, props: ['departamento', 'centros'], setup: (p) => () => Vue.h('div', { 'data-precos-conferencia': p.departamento }) })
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
    // O middleware principal da página (o último do definePageMeta), com a pessoa desta montagem.
    middleware: (to) => meta.valor.middleware.filter((f) => typeof f === 'function').at(-1)(to),
    fechar: () => { app.unmount(); el.remove(); for (const j of document.querySelectorAll('[data-janela]')) j.remove() },
  }
}


const acima = (t) => [...t.el.querySelectorAll('.abas-padrao')][0]
const botoesDeCima = (t) => [...acima(t).querySelectorAll('button')].map(t.texto)
const acesoDeCima = (t) => [...acima(t).querySelectorAll('button.aba-ativa')].map(t.texto)
const pedidosDeDepartamento = (t) => t.calls.map(([, u]) => u).filter((u) => /department=/.test(u)).map((u) => /department=([^&]+)/.exec(u)[1])

;(async () => {
  // ── administrador e quem tem todos os centros (null): como hoje
  for (const [quem, opcoes] of [['administrador', { admin: true }], ['todos os centros', { admin: false, centros: null }], ['sem o campo', { admin: false }]]) {
    const t = await montar(opcoes)
    assert.deepEqual(botoesDeCima(t).filter((b) => b !== 'Gerente'), ['Celular', 'Eletro', 'Faturamento', 'Mala'], quem)
    assert.deepEqual(acesoDeCima(t), ['Celular'], quem)
    t.fechar()
  }
  console.log('PASS Vendas: administrador e todos os centros como hoje')

  // ── a marrocos (só Mala): Faturamento | Mala; o ?dept=celular abre a Mala; nada de Celular é lido
  {
    const t = await montar({ admin: false, centros: ['mala'], dept: 'celular' })
    assert.deepEqual(botoesDeCima(t), ['Faturamento', 'Mala'])
    assert.deepEqual(acesoDeCima(t), ['Mala'])
    assert.deepEqual(t.linhas(), ['Shopee mala-a'], 'as contas da Mala')
    assert.ok(!pedidosDeDepartamento(t).some((d) => d !== 'mala'), `só a Mala é lida: ${pedidosDeDepartamento(t)}`)
    t.fechar()
  }
  // Sem ?dept=: a Mala também (o 1º permitido).
  {
    const t = await montar({ admin: false, centros: ['mala'], dept: '' })
    assert.deepEqual(acesoDeCima(t), ['Mala'])
    t.fechar()
  }
  console.log('PASS Vendas: só Mala → Faturamento | Mala, o ?dept= de fora abre a Mala')

  // ── Celular + Eletro: sem a Mala; o ?dept=mala abre o Celular; clicar no Eletro troca
  {
    const t = await montar({ admin: false, centros: ['celular', 'eletro'], dept: 'mala' })
    assert.deepEqual(botoesDeCima(t), ['Celular', 'Eletro', 'Faturamento'])
    assert.deepEqual(acesoDeCima(t), ['Celular'])
    await t.departamento('Eletro')
    assert.deepEqual(acesoDeCima(t), ['Eletro'])
    assert.equal(t.route.query.dept, 'eletro')
    assert.deepEqual(t.linhas().sort(), ['Amazon eletro-a', 'Shopee eletro-b'])
    t.fechar()
  }
  console.log('PASS Vendas: Celular + Eletro, sem a Mala')

  // ── só Insumos (nenhum departamento): nenhum botão de departamento, só o Faturamento
  {
    const t = await montar({ admin: false, centros: [], dept: 'celular' })
    assert.deepEqual(botoesDeCima(t), ['Faturamento'])
    t.fechar()
  }
  console.log('PASS Vendas: centro sem departamento (Insumos) não abre botão')

  // ── M-984 (correção da revisão, 16/12/2026): só Insumos (o /me manda centros_departamentos = []). Antes
  // a tela caía no Celular: as sub-abas Vendas | Contas, as contas do Celular, o GET /api/pricing/ads?
  // department=celular e a grade em 403. Agora nenhuma sub-aba do departamento monta e nada com
  // ?department= é lido (só as leituras de entrada de hoje, sem departamento: Segmentos, contas, equipes).
  const leituras = (t) => t.calls.map(([m, u]) => `${m} ${u}`)
  const DO_DEPARTAMENTO = /department=|\/api\/pricing\/(grid|ads|conferencia|estoque-vendas|sales-map|reposicao-config|linhas|products)/
  // Com o Faturamento: o middleware leva ao Faturamento, venha de onde vier (Vendas, Contas, Ads, Gerente;
  // com ou sem ?dept=, que vai junto e não conta).
  {
    const t = await montar({ admin: false, centros: [], dept: 'celular' })
    for (const [aba, query] of [['contas', { dept: 'celular' }], ['tabela', {}], ['conferencia', { dept: 'mala' }], ['tarefas', {}]]) {
      const ida = t.middleware({ params: { tab: aba }, query })
      assert.deepEqual(ida?.navegou, { path: '/pricing/faturamento', query }, aba)
      assert.deepEqual(ida.opcoes, { replace: true }, aba)
    }
    // Já no Faturamento (ou na Comissão, que é dele): fica.
    assert.equal(t.middleware({ params: { tab: 'faturamento' }, query: {} }), undefined)
    assert.equal(t.middleware({ params: { tab: 'comissao' }, query: {} }), undefined)
    t.fechar()
  }
  // Quem tem departamento (ou todos, null) não é desviado: como hoje.
  for (const centros of [null, ['mala'], undefined]) {
    const t = await montar({ admin: false, centros, dept: '' })
    assert.equal(t.middleware({ params: { tab: 'contas' }, query: {} }), undefined, String(centros))
    assert.equal(t.middleware({ params: { tab: 'tabela' }, query: { dept: 'celular' } }), undefined, String(centros))
    t.fechar()
  }
  // A página: no /pricing/faturamento (o middleware) e também no /pricing/contas (o `tab` da página faz o
  // mesmo), o Faturamento aceso e o painel dele; nenhuma sub-aba, nada de departamento lido.
  for (const [aba, dept] of [['faturamento', 'celular'], ['faturamento', ''], ['contas', 'celular'], ['tabela', '']]) {
    const caso = `/pricing/${aba}?dept=${dept}`
    const t = await montar({ admin: false, centros: [], aba, dept })
    assert.deepEqual(botoesDeCima(t), ['Faturamento'], caso)
    assert.deepEqual(acesoDeCima(t), ['Faturamento'], caso)
    assert.ok(t.$('[data-faturamento-painel]'), `${caso}: o Faturamento abre`)
    assert.equal(t.$('[data-vendas-sem-centro]'), null, caso)
    assert.equal(t.$$('.abas-padrao').length, 1, `${caso}: sem a fileira das sub-abas`)
    assert.equal(t.barra(), null, caso)
    assert.equal(t.$('[data-precos-conferencia]'), null, caso)
    assert.deepEqual(leituras(t).filter((u) => DO_DEPARTAMENTO.test(u)), [], caso)
    assert.deepEqual(leituras(t), ['GET /api/segments', 'GET /api/pricing/accounts', 'GET /api/equipes'], caso)
    t.fechar()
  }
  console.log('PASS Vendas: só Insumos com o Faturamento → abre o Faturamento, nada do Celular é lido')

  // Sem o Faturamento: a frase de vazio no lugar das sub-abas e nenhuma seção embaixo, nas três sub-abas
  // e com qualquer ?dept= (o de fora não abre o Celular). Quem só vê os Ads (`marketing`) também.
  for (const [aba, dept, extra] of [
    ['contas', 'celular', {}], ['contas', '', {}], ['tabela', 'mala', {}], ['tabela', '', {}],
    ['conferencia', 'celular', { marketing: true }], ['conferencia', '', { marketing: true, precos: false }],
  ]) {
    const t = await montar({ admin: false, centros: [], aba, dept, faturamento: false, ...extra })
    const caso = `/pricing/${aba}?dept=${dept} ${JSON.stringify(extra)}`
    assert.equal(t.middleware({ params: { tab: aba }, query: dept ? { dept } : {} }), undefined, caso)
    assert.deepEqual(botoesDeCima(t), [], caso)
    assert.equal(t.texto(t.$('[data-vendas-sem-centro]')), 'Nenhum centro de custo seu tem tabela na Vendas.', caso)
    // A fileira das sub-abas fica vazia (nenhum botão Vendas | Contas | Ads).
    assert.deepEqual(t.$$('.abas-padrao').slice(1).flatMap((f) => [...f.querySelectorAll('button')].map(t.texto)), [], caso)
    assert.equal(t.$$('section').length, 0, `${caso}: nenhuma seção (Contas, Vendas, Ads)`)
    assert.equal(t.barra(), null, `${caso}: sem a barra das Contas`)
    assert.deepEqual(t.linhas(), [], `${caso}: nenhuma conta`)
    assert.equal(t.$('[data-precos-conferencia]'), null, `${caso}: sem os Ads`)
    assert.equal(t.$('[data-faturamento-painel]'), null, caso)
    assert.deepEqual(leituras(t).filter((u) => DO_DEPARTAMENTO.test(u)), [], caso)
    // Só as leituras de entrada de hoje, nenhuma com departamento (quem só vê os Ads: nenhuma).
    const deEntrada = ['GET /api/segments', 'GET /api/pricing/accounts', 'GET /api/equipes', 'GET /api/integrations']
    assert.deepEqual(leituras(t), extra.precos === false ? [] : deEntrada, caso)
    assert.ok(t.ajuda.fn() === null, `${caso}: sem a ajuda da Vendas`)
    t.fechar()
  }
  console.log('PASS Vendas: só Insumos sem o Faturamento → a frase de vazio, sem sub-abas e sem leituras do departamento')
  // Um centro cuja raiz não está na barra lida (centro novo, e a pessoa sem a permissão de Segmentos: a
  // lista é a de fábrica) não tem botão; o ?dept= de fora também não abre o Celular (o department fica '')
  // e nada do departamento é lido (sem ?department= a grade, os mapas e os Ads leriam todos).
  for (const aba of ['contas', 'tabela']) {
    const t = await montar({ admin: false, centros: ['brinquedos'], aba, dept: 'celular', faturamento: false })
    assert.deepEqual(botoesDeCima(t), [], aba)
    assert.deepEqual(t.linhas(), [], `${aba}: nenhuma conta do Celular`)
    assert.deepEqual(leituras(t).filter((u) => DO_DEPARTAMENTO.test(u)), [], aba)
    t.fechar()
  }
  // Quem tem departamento continua sem a frase (o v-if dela é só o tab null).
  {
    const t = await montar({ admin: false, centros: ['mala'], dept: '' })
    assert.equal(t.$('[data-vendas-sem-centro]'), null)
    t.fechar()
  }

  // ── a lista de todos fica guardada (DEPARTMENTS_TODOS) e os botões saem da filtrada
  assert.match(FONTE, /DEPARTMENTS_TODOS\.value = roots\.map\(/)
  assert.match(FONTE, /const DEPARTMENTS = computed\(\(\) => \{\s*const meus = auth\.user\?\.centros_departamentos/)
  console.log('centros-abas-vendas-m984: ok')
})().catch((e) => { console.error(e); process.exit(1) })
