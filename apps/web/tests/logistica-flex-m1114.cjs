// Run from apps/web: node tests/logistica-flex-m1114.cjs
// M-1114 (18/12/2026): a Logística › Flex perde a sub-aba "Anúncios Flex" (a lista dos anúncios, o Aprovar e o
// Ligar/Desligar selecionados). O Flex só desliga no botão Flex de Estoque › Anúncios, por tag (M-1113).
//  (a) components/LogisticaFlexAjustes.vue (o que ficou: Sincronizar Flex, andamento da emergência, Contas com o Local
//      de saída e "Como o sistema decide") compilado DE VERDADE e montado num DOM do jsdom com um servidor dublê;
//  (b) pages/logistica.vue DE VERDADE: a aba Flex abre sem a sub-aba e com o painel embaixo; o link antigo
//      ?tab=flex&sub=anuncios leva para /erp-produtos?aba=anuncios; quem não vê o Flex fica onde estava;
//  (c) components/ErpTelas.vue: /erp-produtos?aba=anuncios chega ao quadro do Estoque (nasce com o ?aba= ou recebe
//      a mensagem erp-abrir-anuncios) e o ?aba= sai do endereço do DaVinci.
// Nada de rede e nenhum dado real: só nomes de conta fictícios, números e códigos.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/logistica?tab=flex' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
// As esperas longas (o andamento da emergência a cada 2 s, as releituras do Sincronizar) passam logo.
const esperaDeVerdade = globalThis.setTimeout
globalThis.setTimeout = (fn, ms, ...a) => esperaDeVerdade(fn, ms >= 2000 ? 5 : ms, ...a)
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
const PLATAFORMAS = [['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['temu', 'Temu'], ['tiktok', 'TikTok']].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' }))
const codigoDaPlataforma = (v) => { const k = String(v ?? '').toLowerCase().replace(/\s+/g, ''); return k === 'mercadolivre' ? 'ml' : k }
const PLATAFORMAS_FALSO = {
  codigoDaPlataforma,
  usePlataformas: () => {
    const achar = (c) => PLATAFORMAS.find((p) => p.codigo === codigoDaPlataforma(c))
    return {
      lista: () => PLATAFORMAS,
      nome: (c, padrao) => achar(c)?.nome ?? (padrao ?? String(c ?? '')),
      ordem: (c) => achar(c)?.ordem ?? 9999,
      simbolo: () => '',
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

// O mundo de cada montagem: as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  definePageMeta: () => {},
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useToasts: () => ({
    push() {},
    success: (t, x) => G.toasts.push(['success', t, x]),
    error: (t, x) => G.toasts.push(['error', t, x]),
    warning: (t, x) => G.toasts.push(['warning', t, x]),
    info: (t, x) => G.toasts.push(['info', t, x]),
  }),
  useAuthStore: () => ({ user: G.user }),
  useCan: (r, a) => Vue.computed(() => G.user?.role === 'admin' || G.user?.permissions?.[r]?.[a] === true),
  useIsAdmin: () => Vue.computed(() => G.user?.role === 'admin'),
  useRoute: () => ({ query: G.query || {} }),
  navigateTo: (...a) => { G.navegacoes.push(JSON.parse(JSON.stringify(a))); return Promise.resolve() },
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

const esperar = async (n = 12) => {
  for (let i = 0; i < n; i++) {
    await new Promise((r) => esperaDeVerdade(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const NuxtLink = { props: ['to'], setup: (p, { slots, attrs }) => () => Vue.h('a', { ...attrs, href: p.to }, slots.default?.()) }

// ---------------------------------------------------------------- (a) LogisticaFlexAjustes
const { comp: Ajustes, fonte: fonteAjustes } = componente('../components/LogisticaFlexAjustes.vue')

const conta = (o) => ({
  id: 'c', nome: 'conta-teste', plataforma: 'ml', existe: true, loja_id: null, flex_ativo: true, flex_status: 'in', flex_motivo: null,
  flex_origem_cep: '09750000', flex_origem_cidade: 'Cidade Teste', flex_origem_ok: true, flex_lido_em: '2026-12-18T10:00:00Z', flex_erro: null,
  descoberta_em: null, descoberta_ok: null, descoberta_total: null, descoberta_novos: null, descoberta_erro: null, ...o,
})
const CONFIG = () => ({
  modo: 'ativo', pode_escrever: true, n_liga: 3, n_desliga: 1, kits: false, aprovar_sozinho: true, max_anuncios_por_familia: 0,
  teto_escritas_por_rodada: 50, shopee_canais: ['90022'], shopee_escrita: true, intervalo_min: 15, pedido_no_sp: true,
  local: { cidade: 'Cidade Teste', lote: 'sp', atualizado_em: null, atualizado_por: null },
  pode_alterar_local: true, cidades_vistas: ['Cidade Teste'], lotes: ['sp', 'pi'], ajustes: null, pode_ajustar: true, contas_opcoes: [],
  contas: [
    conta({ id: 'c1', nome: 'conta-a' }),
    conta({ id: 'c2', nome: 'conta-b', plataforma: 'shopee', flex_ativo: false, flex_status: 'out', flex_motivo: 'Entrega Direta desligada na loja', flex_origem_ok: null }),
  ],
})
const EMERGENCIA = (status, resumo) => ({ id: 7, status, modo: 'ativo', escreve: true, erro: null, ja_em_andamento: false, resumo: { botao_flex: true, ...resumo } })

async function montarAjustes({ canEdit = true, emergencia = null, config = {} } = {}) {
  const w = { chamadas: [], toasts: [], navegacoes: [], confirmacoes: [], mudou: 0, emergencia }
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url])
    await new Promise((r) => esperaDeVerdade(r, 0))
    if (url === '/api/flex/config') return { ...CONFIG(), ...config }
    if (url === '/api/flex/emergencia/ultima') return w.emergencia
    if (url === '/api/flex/emergencia/7') return w.emergencia
    if (url === '/api/flex/sincronizar' && metodo === 'POST') return { enfileirado: true, modo: 'ativo', motivo: null }
    throw Object.assign(new Error('404'), { data: { detail: { code: 'rota_nao_prevista' } } })
  }
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Ajustes, { canEdit, onMudou: () => { w.mudou++ } }) })
  app.config.warnHandler = () => {}
  app.component('NuxtLink', NuxtLink)
  app.mount(el)
  await esperar()
  return { w, el, $: (s) => el.querySelector(s), $$: (s) => [...el.querySelectorAll(s)], fechar: () => { app.unmount(); el.remove() } }
}

// ---------------------------------------------------------------- (b) pages/logistica.vue
const { comp: Pagina, fonte: fontePagina, descriptor: descPagina } = componente('../pages/logistica.vue')
const PECA = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((n) => [n, componente(`../components/${n}.vue`).comp]))
const nada = { inheritAttrs: false, render: () => null }
const STUBS = {
  Button: { inheritAttrs: false, props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { class: attrs.class, type: 'button', disabled: p.disabled, onClick: attrs.onClick }, slots.default?.()) },
  Label: { setup: (_p, { slots }) => () => Vue.h('label', slots.default?.()) },
  Input: { inheritAttrs: false, props: ['modelValue'], setup: (p) => () => Vue.h('input', { value: p.modelValue ?? '' }) },
  NuxtLink,
  // O painel do Flex do robô: um marcador com o que a página passa (o componente em si é o (a) acima).
  LogisticaFlexAjustes: { props: ['canEdit'], setup: (p) => () => Vue.h('section', { 'data-stub-ajustes': '', 'data-can-edit': String(p.canEdit) }) },
  ...PECA,
}
for (const nome of new Set([...descPagina.template.content.matchAll(/<([A-Z][A-Za-z0-9]+)/g)].map((m) => m[1]))) {
  if (!STUBS[nome] && nome !== 'Teleport' && nome !== 'Transition') STUBS[nome] = nada
}

async function montarPagina({ user, flex = true, query = {} }) {
  const w = { user, query, chamadas: [], toasts: [], navegacoes: [], confirmacoes: [] }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url])
    await new Promise((r) => esperaDeVerdade(r, 0))
    if (url === '/api/logistica/opcoes') return { field_order: [], field_labels: {}, field_options: {}, status_bling_options: [] }
    if (url === '/api/logistica/17track/status') return { sem_quota: false }
    if (url === '/api/flex/acesso') { if (flex) return { cidade: 'Cidade Teste', lote: 'sp' }; throw recusa(404, 'Not Found') }
    if (url.startsWith('/api/threema/envios/')) throw recusa(404, 'not_found')
    if (metodo === 'GET') return []
    return {}
  }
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
  const abas = () => [...el.querySelectorAll('button.border-b-2')].map((b) => texto(b.childNodes[0]) || texto(b).replace(/\s+\d+$/, ''))
  const abaAtiva = () => [...el.querySelectorAll('button.border-b-2')].find((b) => b.className.includes('border-primary'))
  return { w, el, abas, abaAtiva, fechar: () => { app.unmount(); el.remove() } }
}
const ADMIN = { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} }
const EQUIPE = { id: 'u2', role: 'user', email: 'equipe@x', permissions: { logistica: { view: true, edit: true } } }

// ---------------------------------------------------------------- (c) ErpTelas
function montarErpTelas(rota, carregados = []) {
  const { descriptor, errors } = parse(ler('../components/ErpTelas.vue'), { filename: path.join(__dirname, '../components/ErpTelas.vue') })
  assert.deepEqual(errors, [])
  compileScript(descriptor, { id: 'erp-telas-m1114' })
  const enviados = []
  const navegacoes = []
  const win = { location: { origin: 'https://app.exemplo.test' }, addEventListener() {}, removeEventListener() {} }
  const corpo = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
    'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver', 'useRequestURL',
    transpile(descriptor.scriptSetup.content.replace(/^import .*$/gm, '')) + '\nreturn { abertas, quadros, origem }')
  const m = corpo(Vue.ref, Vue.computed, Vue.watch, () => {}, () => {}, () => rota, () => ({ user: { status: 'active', role: 'admin', permissions: {}, erp: true } }),
    (...a) => navegacoes.push(JSON.parse(JSON.stringify(a))), () => ({ api: async () => ({}) }), () => ({ error() {} }), win,
    () => Vue.ref('lista'), () => 'lista', class {}, () => new URL('https://app.exemplo.test/'))
  for (const c of carregados) m.quadros[c] = { contentWindow: { postMessage: (...a) => enviados.push([c, ...a]) } }
  return { m, enviados, navegacoes }
}

;(async () => {
  // ================================================================ o que saiu
  assert.ok(!fs.existsSync(path.resolve(__dirname, '../components/LogisticaFlexAnuncios.vue')), 'a sub-aba Anúncios Flex saiu')
  for (const fora of ['LogisticaFlexAnuncios', 'flexSub', 'flexAnuncios', 'flexAguardando', '/api/flex/anuncios', 'flex-acoes-topo', 'Anúncios Flex\n']) {
    assert.ok(!fontePagina.includes(fora), `logistica.vue sem ${JSON.stringify(fora)}`)
  }
  for (const fora of [/\/api\/flex\/anuncios/, /\/(aprovar|desligar)[`'"]/, /'\/api\/flex\/emergencia', \{/, /Desligar selecionados/, /Ligar selecionados/]) {
    // (os comentários contam a história: ficam fora da conta)
    const semComentarios = fonteAjustes.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '')
    assert.doesNotMatch(semComentarios, fora, 'LogisticaFlexAjustes sem as rotas e os botões que saíram')
  }

  // ================================================================ (a) o painel do Flex do robô
  {
    const t = await montarAjustes({ emergencia: EMERGENCIA('rodando', { total: 15000, processados: 120, desligados: 100 }) })
    const painel = t.$('[data-flex-painel]')
    assert.ok(painel, 'o painel')
    assert.match(texto(painel), /^Flex do robô ?Ativo ?Ligar e desligar/)
    // Onde liga e desliga: o botão Flex de Estoque › Anúncios.
    const onde = t.$('[data-flex-onde-desliga]')
    assert.equal(texto(onde), 'Ligar e desligar o Flex por tag: Estoque › Anúncios › Flex (só administrador).')
    assert.equal(onde.querySelector('a').getAttribute('href'), '/erp-produtos?aba=anuncios')
    // A emergência em andamento (pedida pelo Gerentão: só administrador): o andamento de até 15.000 por vez.
    assert.equal(texto(t.$('[data-flex-emergencia]')), 'Emergência em andamento. Desligando: 120 de 15000 anúncio(s) · 100 desligados')
    // Contas e Como o sistema decide.
    assert.match(texto(t.$('[data-flex-grupos]')), /^Contas — 1 de 2 prontas ?Saída do Flex: Cidade Teste · estoque \.sp/)
    const regras = [...t.$$('[data-flex-regras] li')].map(texto)
    assert.ok(regras.includes('Para desligar antes: no botão Flex de Estoque › Anúncios, por tag (.sp, .cd) — só administrador. Enquanto a tag estiver desligada, nada volta a ligar nela.'), regras.join('\n'))
    assert.ok(!regras.some((r) => /aprova|Desligar selecionados/i.test(r)), 'nenhuma regra fala do Aprovar de uma pessoa')
    // Sem o Aprovar nem o Ligar/Desligar selecionados (nem o botão da emergência).
    const botoes = t.$$('button').map(texto)
    assert.ok(!botoes.some((b) => /^Aprovar$|selecionados|Desligar tudo|emergência/i.test(b)), botoes.join(' | '))

    // A emergência termina: o aviso diz que as tags ficam desligadas; a página relê (mudou).
    t.w.emergencia = EMERGENCIA('concluida', { total: 15000, processados: 4500, desligados: 4500, restantes: 0 })
    await esperar(20)
    assert.equal(t.$('[data-flex-emergencia]'), null, 'o andamento some')
    const [tipo, titulo, linhas] = t.w.toasts.at(-1)
    assert.deepEqual([tipo, titulo], ['success', 'Emergência: Flex desligado'])
    assert.deepEqual(linhas, ['4500 anúncio(s) desligados.', 'O Flex de todas as tags fica desligado até ser ligado de novo em Estoque › Anúncios › Flex.'])
    assert.equal(t.w.mudou, 1)

    // Sincronizar Flex: pede a conferência ao servidor (nada vai às plataformas daqui).
    t.$('[data-flex-sincronizar]').click()
    await esperar()
    assert.ok(t.w.chamadas.some(([m, u]) => m === 'POST' && u === '/api/flex/sincronizar'))
    assert.deepEqual(t.w.toasts.at(-1).slice(0, 2), ['info', 'Conferência pedida'])
    // Nada da lista de anúncios, do Aprovar, do Desligar nem da emergência sai daqui.
    assert.ok(!t.w.chamadas.some(([m, u]) => u.startsWith('/api/flex/anuncios') || (m === 'POST' && u === '/api/flex/emergencia')), JSON.stringify(t.w.chamadas))
    t.fechar()
  }
  {
    // Quem não edita a Logística: o painel sem o Sincronizar; sem emergência, sem a faixa.
    const t = await montarAjustes({ canEdit: false })
    assert.equal(t.$('[data-flex-sincronizar]'), null)
    assert.equal(t.$('[data-flex-emergencia]'), null)
    assert.ok(t.$('[data-flex-grupos]') && t.$('[data-flex-regra]'))
    t.fechar()
  }

  // ================================================================ (a2) os textos seguem a chave do Flex pelo Estoque
  // Revisão de 18/12/2026 (print_flex_1812_6): as Regras diziam "ligando até 50 anúncios por vez" e o "Aprovar
  // sozinho" falava de "conferidas no Bling" — com a chave FLEX_PELO_ESTOQUE (M-1110/M-1111) não é assim.
  const trocarAprovar = async (t) => {
    t.$('[data-flex-ajustes-alterar]').click()
    await esperar()
    const caixa = t.$('[data-flex-ajustes-aprovar-sozinho-form] input')
    caixa.checked = true
    caixa.dispatchEvent(new window.Event('change', { bubbles: true }))
    await esperar()
    ;[...t.$$('[data-flex-ajustes-form] button')].find((b) => texto(b) === 'Salvar').click()
    await esperar()
    return t.w.confirmacoes.at(-1) || ''
  }
  {
    const t = await montarAjustes({ config: { flex_pelo_estoque: true, teto_ligar_por_conta: 500, aprovar_sozinho: false } })
    const regras = [...t.$$('[data-flex-regras] li')].map(texto)
    assert.ok(regras.includes('Confere sozinho a cada 15 min (ou no Sincronizar Flex), desligando o que for preciso e ligando até 500 anúncios por conta de cada vez. A cada 1 hora confere de novo os que devem estar ligados e liga de novo o que estiver desligado.'), regras.join('\n'))
    assert.ok(!regras.some((r) => /50 anúncios por vez/.test(r)))
    const dica = t.$('[data-flex-ajustes-aprovar-sozinho]').getAttribute('title')
    assert.doesNotMatch(dica, /conferidas no Bling/)
    assert.match(dica, /pelo Estoque do DaVinci, sem Bling e sem aprovação/)
    const aviso = await trocarAprovar(t)
    assert.match(aviso, /Aprovar sozinho: com o Flex pelo Estoque ligado, o sistema já liga sozinho \(sem Bling e sem aprovação\)/)
    assert.doesNotMatch(aviso, /conferidas no Bling/)
    t.fechar()
  }
  {
    // A chave desligada (a volta ao de antes): os textos de antes.
    const t = await montarAjustes({ config: { flex_pelo_estoque: false, aprovar_sozinho: false } })
    const regras = [...t.$$('[data-flex-regras] li')].map(texto)
    assert.ok(regras.includes('Confere sozinho a cada 15 min (ou no Sincronizar Flex), desligando o que for preciso e ligando até 50 anúncios por vez.'), regras.join('\n'))
    assert.match(t.$('[data-flex-ajustes-aprovar-sozinho]').getAttribute('title'), /conferidas no Bling/)
    assert.match(await trocarAprovar(t), /peças em Cidade Teste conferidas no Bling/)
    t.fechar()
  }

  // ================================================================ (b) a página
  {
    // A aba Flex abre sem a sub-aba: a lista dos Pedidos Flex e, embaixo, o painel do robô.
    const t = await montarPagina({ user: ADMIN, query: { tab: 'flex' } })
    assert.equal(texto(t.abaAtiva()?.childNodes[0]) || texto(t.abaAtiva()), 'Flex')
    assert.ok(!texto(t.el).includes('Anúncios Flex'), 'sem a sub-aba Anúncios Flex')
    assert.equal(t.el.querySelector('[role="tablist"]'), null, 'sem Pedidos × Anúncios')
    const ajustes = t.el.querySelector('[data-stub-ajustes]')
    assert.ok(ajustes, 'o painel do Flex do robô embaixo da lista')
    assert.equal(ajustes.dataset.canEdit, 'true')
    assert.deepEqual(t.w.navegacoes, [])
    assert.ok(!t.w.chamadas.some(([, u]) => u.startsWith('/api/flex/anuncios')), 'a contagem "esperando aprovação" saiu')
    t.fechar()
  }
  {
    // O link antigo da sub-aba leva para Estoque › Anúncios (onde mora o botão Flex).
    const t = await montarPagina({ user: ADMIN, query: { tab: 'flex', sub: 'anuncios' } })
    assert.deepEqual(t.w.navegacoes[0], ['/erp-produtos?aba=anuncios', { replace: true }])
    assert.ok(t.w.navegacoes.every((n) => n[0] === '/erp-produtos?aba=anuncios'))
    t.fechar()
  }
  {
    // Quem não vê o Flex: nem a aba, nem o painel, nem o desvio.
    const t = await montarPagina({ user: EQUIPE, flex: false, query: { tab: 'flex', sub: 'anuncios' } })
    assert.ok(!t.abas().includes('Flex'))
    assert.equal(t.el.querySelector('[data-stub-ajustes]'), null)
    assert.deepEqual(t.w.navegacoes, [])
    t.fechar()
  }
  {
    // Nas outras abas o painel não aparece.
    const t = await montarPagina({ user: ADMIN })
    assert.equal(texto(t.abaAtiva()?.childNodes[0]) || texto(t.abaAtiva()), 'ML')
    assert.equal(t.el.querySelector('[data-stub-ajustes]'), null)
    t.fechar()
  }

  // ================================================================ (c) ErpTelas: /erp-produtos?aba=anuncios
  {
    // 1ª visita: o quadro do Estoque nasce com o ?aba=anuncios e o ?aba= sai do endereço do DaVinci.
    const rota = Vue.reactive({ path: '/erp-produtos', query: { aba: 'anuncios', outro: '1' }, hash: '' })
    const r = montarErpTelas(rota)
    assert.equal(r.m.origem('/erp-produtos'), '/erp?embed=1&aba=anuncios#products')
    assert.deepEqual(r.enviados, [])
    assert.deepEqual(r.navegacoes, [[{ path: '/erp-produtos', query: { outro: '1' }, hash: '' }, { replace: true }]])
  }
  {
    // Com o Estoque já carregado: a mensagem, sem recarregar o quadro; outro valor, nada.
    const rota = Vue.reactive({ path: '/erp-produtos', query: {}, hash: '' })
    const r = montarErpTelas(rota, ['/erp-produtos'])
    rota.query = { aba: 'anuncios' }
    await Vue.nextTick()
    assert.deepEqual(r.enviados.filter(([, m]) => m?.tipo === 'erp-abrir-anuncios'), [['/erp-produtos', { tipo: 'erp-abrir-anuncios' }, 'https://app.exemplo.test']])
    assert.equal(r.m.origem('/erp-produtos'), '/erp?embed=1#products')
    rota.query = { aba: 'outra' }
    await Vue.nextTick()
    assert.equal(r.enviados.filter(([, m]) => m?.tipo === 'erp-abrir-anuncios').length, 1)
  }
  {
    // Na Pedidos o ?aba= não vale.
    const rota = Vue.reactive({ path: '/erp-pedidos', query: { aba: 'anuncios' }, hash: '' })
    const r = montarErpTelas(rota)
    assert.equal(r.m.origem('/erp-produtos'), '/erp?embed=1#products')
    assert.ok(!r.navegacoes.some(([d]) => d?.path === '/erp-produtos'))
  }
  // O ERP atende a mesma mensagem e o mesmo ?aba= (erp_local_tests/anuncios.cjs e anuncios_equipes.cjs).
  const erp = fs.readFileSync(path.resolve(__dirname, '../../api/app/erp_local/static/listings-tab.js'), 'utf8')
  assert.match(erp, /e\.data\?\.tipo!=='erp-abrir-anuncios'/)
  assert.match(erp, /URLSearchParams\(location\.search\)\.get\('aba'\)==='anuncios'/)

  console.log('ok: logistica-flex-m1114')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
