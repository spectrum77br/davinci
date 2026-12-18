// Run from apps/web: node tests/logistica-casos-selecao-m580.cjs
// M-580 (07/12/2026, pedido do dono; regra 18, a peça da M-550): Logística › Casos (abas Mercado
// Livre, Shopee, Amazon, TikTok, Temu e Flex) sem o "remover" da janela do caso; caixinha na frente
// de cada caso (1ª coluna da tabela, cabeçalho vazio, e cartões do celular); "+ Incluir" branco na
// barra depois do Atualizar (no lugar do "novo caso"); à direita dos filtros a peça comum
// (Selecionar todos | lixeira | "6 casos · 0 selecionados" ×). A lixeira remove do acompanhamento
// os marcados pela rota nova (POST /api/logistica/excluir-varios), cada um pela remoção de hoje; a
// janela mostra o chamado ligado a cada caso (o "só conferir" da mesma rota).
//
// Monta a pages/logistica.vue DE VERDADE num DOM do jsdom (com a peça de verdade), aberta na aba
// Mercado Livre, com um servidor dublê (casos de mentira, nada de rede). Os testes do pedido que dão
// para cobrir sem produção:
//  (a) a barra do item 2; a janela do caso sem "remover"; "6 casos · 0 selecionados" sem "×"; chip
//      Sem regra (decidir): "2 casos"; a 1ª coluna é a caixinha, com o cabeçalho vazio;
//  (b) + Incluir abre o mesmo "Novo caso"; criar TESTE-0001…0003: A acompanhar sobe de 6 para 9;
//  (c) a linha abre o Raio-X (e o cartão do celular, o "Editar caso"); a caixinha não;
//  (d) marcar TESTE-0001 e -0002: "2 selecionados" e "×"; a janela com data, Nº, conta, "sem
//      chamado", a pergunta de hoje e a linha do pedido/chamado; Remover só liga com o detalhe;
//      "2 removidos."; volta a 7 (N+1);
//  (e) com TESTE-0003 marcado, trocar o chip, a busca, um filtro, a aba, a página ou o Atualizar
//      limpa;
//  (f) TESTE-0003 e um caso que já saiu em outra aba: "1 removido; 1 recusado:" com o motivo; volta
//      a 6 (N); o recusado pelo servidor segue marcado;
//  (g) Selecionar todos (A acompanhar): "6 selecionados" e o × limpa; nada vai ao servidor;
//  (h) não há permissão própria de remover: sem logistica:edit, + Incluir, caixinhas, Selecionar
//      todos e lixeira desligados com a dica de hoje; o servidor recusa; quem edita sem ser
//      administrador inclui e remove;
//  (j) Correios, Excel, Informar (e Avisos Amazon / Mensagens ao cliente na Amazon) como hoje.
// E o contrato da peça: o que vai ao servidor é só o marcado E listado; o "só conferir" só pede o
// detalhe; a janela fecha se a seleção perde um caso; detalhe que falha não deixa remover; erro da
// rota inteira = todos recusados e marcados; o chamado aparece na janela ("com chamado N").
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
  // M-1087: os avisos ficam guardados para conferir o texto ("Situação alterada · ML MLB-1 → …")
  useToasts: () => ({
    push() {},
    success: (t, m) => G.avisos?.push(['success', t, m]),
    error: (t, m) => G.avisos?.push(['error', t, m]),
    warning() {},
    info: (t, m) => G.avisos?.push(['info', t, m]),
  }),
  useAuthStore: () => ({ user: G.user }),
  useCan: (r, a) => Vue.computed(() => G.user?.role === 'admin' || G.user?.permissions?.[r]?.[a] === true),
  useIsAdmin: () => Vue.computed(() => G.user?.role === 'admin'),
  useRoute: () => ({ query: {} }),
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
const NAO_ENCONTRADO = 'Caso não encontrado (já foi removido?).'
const FALHA = 'Não deu para concluir agora. Tente de novo.'
const ABA_DA_PLATAFORMA = { 'Mercado Livre': 'ml', Shopee: 'shopee', Amazon: 'amazon', TikTok: 'tiktok', Temu: 'temu' }
const caso = (id, numero, o = {}) => ({
  id, data: '2026-12-05', pedido_bling: `B-${numero}`, pedido_marketplace: numero, plataforma: 'Mercado Livre', conta: 'atlas',
  produtos: [], meli_status: {}, status_plataforma: '', status_detalhe: [], rastreio: null, localizacao: null,
  divergencia: null, status_bling: 'Em aberto', chamado: null, chamado_auto_at: null, chamado_auto_erro: null,
  chamado_aba: null, observacao: null, acao_match: true, acao_status_id: null, acao_resumo: [], acao_monitorar: false,
  acao_resolvido: false, created_by: null, created_at: '2026-12-05T10:00:00Z', updated_at: '2026-12-05T10:00:00Z', ...o,
})
// Aba Mercado Livre: 6 a acompanhar (2 sem regra) e 2 já resolvidos (escondidos em "A acompanhar");
// mais 1 da Shopee e 1 da Amazon.
const BASE = () => [
  caso('c1', 'MLB-1'),
  caso('c2', 'MLB-2', { status_plataforma: 'Pago | Enviado', acao_match: false }),
  caso('c3', 'MLB-3', { conta: 'fiore', status_plataforma: 'Entregue | Reclamação', acao_match: false, chamado: 'PROT-9' }),
  caso('c4', 'MLB-4', { conta: 'fiore', chamado_aba: { id: 'ch1', chamado: '777', canal: 'api', origem: 'logistica', resolvido: false, data: null, created_at: '2026-12-05T10:00:00Z' } }),
  caso('c5', 'MLB-5', { conta: 'inova', status_bling: 'Problemas', chamado: 'PROT-5' }),
  caso('c6', 'MLB-6', { conta: 'inova', acao_monitorar: true }),
  caso('c7', 'MLB-7', { status_bling: 'Entregue', acao_resolvido: true }),
  caso('c8', 'MLB-8', { status_bling: 'Entregue', acao_resolvido: true }),
  caso('s1', 'SHP-1', { plataforma: 'Shopee', conta: 'vortan' }),
  caso('a1', 'AMZ-1', { plataforma: 'Amazon', conta: 'kfa' }),
]
function detalheDe(c) {
  const numero = (c.chamado || '').trim() || (c.chamado_aba?.chamado || '').trim()
  if (numero) return `com chamado ${numero}`
  return c.chamado_aba ? 'com chamado (sem número)' : 'sem chamado'
}
function mundo({ user, casos = BASE() }) {
  const w = {
    user,
    casos,
    chamadas: [], // [método, url, corpo]
    lotes: [], // o corpo de cada POST da lixeira (sem o "só conferir")
    conferencias: [], // o corpo de cada "só conferir"
    confirmacoes: [], // as perguntas do confirm() de hoje
    falharNoMeio: new Set(), // os casos que o servidor recusa (erro no meio: voltam inteiros)
    quebrar: false, // a próxima lixeira cai inteira (erro de rede)
    quebrarConferir: 0, // quantos "só conferir" seguidos caem (erro de rede)
    segurar: null, // o "só conferir" espera a vez (Remover só liga quando o detalhe chega)
    novos: 0,
    avisos: [], // M-1087: [tipo, título, texto] de cada aviso da tela
  }
  const pode = () => user.role === 'admin' || user.permissions?.logistica?.edit === true
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  const nomeDe = (c) => `${c.data ? c.data.split('-').reverse().join('/') : '—'} · ${c.pedido_marketplace || '—'} · ${c.conta || '—'}`
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))
    w.chamadas.push([metodo, url, corpo])
    await new Promise((r) => esperaDeVerdade(r, 0))
    const lista = /^\/api\/logistica\?plataforma=([a-z]+)$/.exec(url)
    if (lista && metodo === 'GET') return structuredClone(w.casos.filter((c) => ABA_DA_PLATAFORMA[c.plataforma] === lista[1]))
    if (url === '/api/logistica' && metodo === 'POST') {
      if (!pode()) throw recusa(403, { code: 'forbidden' })
      // M-1086: a janela não manda mais o nº antigo; o servidor (M-1074) acha pelo nº da plataforma,
      // e os TESTE-000x não existem em pedido nenhum: nascem sem ele.
      const novo = caso(`novo-${++w.novos}`, corpo.pedido_marketplace, { ...corpo, pedido_bling: corpo.pedido_bling ?? null, status_bling: corpo.status_bling || null, meli_status: {} })
      w.casos.push(novo)
      return structuredClone(novo)
    }
    // M-1087: o "Aplicar situação" do Raio-X (prévia e aplicar), como o servidor de hoje
    const situacao = /^\/api\/logistica\/([^/]+)\/alterar-status-bling(\/preview)?$/.exec(url)
    if (situacao && metodo === 'POST') {
      const c = w.casos.find((x) => x.id === situacao[1])
      if (situacao[2]) return { situacao_de: 'Em aberto', situacao_alvo: 'Em andamento', situacao_atual_nome: c.status_bling, ja_no_alvo: false, override_humano: false, aplicavel: true }
      c.status_bling = 'Em andamento'
      return { ok: true }
    }
    const umCaso = /^\/api\/logistica\/([^/?]+)$/.exec(url)
    if (umCaso && metodo === 'PATCH') {
      const c = w.casos.find((x) => x.id === umCaso[1])
      if (!c) throw recusa(404, { code: 'logistica_not_found' })
      Object.assign(c, corpo) // exclude_unset: só o que veio muda
      return structuredClone(c)
    }
    if (url === '/api/logistica/excluir-varios' && metodo === 'POST') {
      if (!pode()) throw recusa(403, { code: 'forbidden' })
      if (corpo.so_conferir) {
        w.conferencias.push(corpo)
        if (w.segurar) await w.segurar
        if (w.quebrarConferir > 0) { w.quebrarConferir--; throw new TypeError('fetch failed') }
        const detalhes = {}, recusados = []
        for (const id of corpo.ids) {
          const c = w.casos.find((x) => x.id === id)
          if (c) detalhes[id] = detalheDe(c)
          else recusados.push({ id, nome: id, motivo: NAO_ENCONTRADO })
        }
        return { detalhes, recusados }
      }
      w.lotes.push(corpo)
      if (w.quebrar) { w.quebrar = false; throw new TypeError('fetch failed') }
      const excluidos = [], recusados = []
      for (const id of corpo.ids) {
        const c = w.casos.find((x) => x.id === id)
        if (!c) recusados.push({ id, nome: id, motivo: NAO_ENCONTRADO })
        else if (w.falharNoMeio.has(id)) recusados.push({ id, nome: nomeDe(c), motivo: FALHA })
        else { w.casos = w.casos.filter((x) => x.id !== id); excluidos.push(id) }
      }
      return { excluidos, recusados, notas: [] }
    }
    if (url === '/api/logistica/recarregar' && metodo === 'POST') {
      if (!pode()) throw recusa(403, { code: 'forbidden' })
      return { enqueued: true, job_id: 'job-1' }
    }
    if (url === '/api/logistica/recarregar/job-1') return { status: 'complete', resumo: null }
    if (url === '/api/logistica/status' && metodo === 'GET') return []
    if (url === '/api/logistica/opcoes') return { field_order: [], field_labels: {}, field_options: {}, status_bling_options: ['Em aberto', 'Problemas'] }
    if (url === '/api/logistica/17track/status') return { sem_quota: false }
    if (url === '/api/flex/acesso') throw recusa(403, { code: 'forbidden' })
    if (url.startsWith('/api/threema/envios/')) throw recusa(404, 'not_found')
    if (metodo === 'GET') return []
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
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
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null
const tituloModal = () => [...document.querySelectorAll('h2')].map(texto).find((t) => /caso$/.test(t)) || null

async function montar(w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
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
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  // A tabela (desktop) e os cartões (celular): os dois estão no DOM (o CSS escolhe qual aparece).
  const linhas = () => $$('table tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  // Pelo nome da caixinha ("Selecionar 05/12/2026 · MLB-1 · atlas").
  const nomeDaCaixa = (no) => no?.querySelector('input[data-selecionar]')?.getAttribute('aria-label') || ''
  const linha = (numero) => linhas().find((tr) => nomeDaCaixa(tr).includes(` · ${numero} · `))
  const caixa = (numero) => linha(numero)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const cartoes = () => $$('.md\\:hidden > div.border').filter((c) => c.querySelector('input[data-selecionar]'))
  const cartao = (numero) => cartoes().find((c) => nomeDaCaixa(c).includes(` · ${numero} · `))
  const marcados = () => linhas().filter((tr) => tr.querySelector('input[data-selecionar]').checked).map((tr) => nomeDaCaixa(tr).split(' · ')[1])
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const xLimpar = () => $('[data-acao="limpar-selecao"]')
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const chip = (rotulo) => $$('button').find((b) => texto(b.querySelector('span'))?.toLowerCase() === rotulo.toLowerCase() && b.querySelector('span.text-xl'))
  const aba = (rotulo) => $$('button').find((b) => texto(b).startsWith(rotulo) && b.classList.contains('border-b-2'))
  const digitar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  const escolher = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  const busca = () => $('input[placeholder^="buscar pedido"]')
  const filtro = (rotulo) => $$('label').find((l) => texto(l).startsWith(rotulo))?.querySelector('select')
  const raioX = () => $$('span').map(texto).find((t) => t.startsWith('Raio-X · ')) || null
  // Os botões da barra de cima (à direita das abas), na ordem.
  const barra = () => [...$('.ml-auto.flex.flex-wrap').children].filter((b) => b.tagName === 'BUTTON').map(texto)
  return {
    el, $, $$, clicar, linhas, linha, caixa, cartoes, cartao, marcados, contador, xLimpar, lixeira, chip, aba, digitar, escolher,
    busca, filtro, raioX, barra,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, ...numeros) => { for (const n of numeros) await t.clicar(t.caixa(n)) }
const posts = (w) => w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/logistica/excluir-varios')
const deletes = (w) => w.chamadas.filter(([m]) => m === 'DELETE')

const ADMIN = { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} }
const EDITA = { id: 'u2', role: 'user', email: 'equipe@x', permissions: { logistica: { view: true, edit: true } } }
const SO_VE = { id: 'u3', role: 'user', email: 'vendedor@x', permissions: { logistica: { view: true } } }
const DICA = 'Sem permissão para editar a Logística'
const EFEITO = 'O pedido do cliente e o chamado ligado não mudam. Se o pedido é dos últimos 60 dias e não está Cancelado, Resolvido ou Perdimento, o robô o põe de volta na lista na próxima rodada, sem as anotações do caso.'

// Cria um caso pelo "+ Incluir" (o mesmo "Novo caso" de hoje), na aba Mercado Livre.
async function incluir(t, numero) {
  await t.clicar('[data-acao="incluir"]')
  assert.equal(tituloModal(), 'Novo caso', 'o "Novo caso" abriu')
  const modal = [...document.querySelectorAll('h2')].find((h) => texto(h) === 'Novo caso').closest('.fixed')
  const campos = modal.querySelectorAll('input')
  await t.digitar(campos[0], '2026-12-05') // Data
  await t.digitar(campos[1], numero) // Pedido Marketplace (M-1086: o "Pedido Bling" saiu)
  // M-767: a Plataforma do caso é lista; a opção "ML" grava "Mercado Livre", como hoje.
  await t.escolher(modal.querySelector('[data-campo="caso-plataforma"]'), 'Mercado Livre') // Plataforma
  await t.digitar(campos[2], 'teste') // Conta
  await t.clicar([...modal.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
  assert.equal(tituloModal(), null, 'o "Novo caso" fechou')
}
async function incluirOsTres(t) {
  for (const n of ['TESTE-0001', 'TESTE-0002', 'TESTE-0003']) await incluir(t, n)
}

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  assert.doesNotMatch(fontePagina, /async function remove\(\)|novo caso<|'Remover este caso\?'\)\) return/, 'o "remover" da janela e o "novo caso" saíram')
  assert.doesNotMatch(fontePagina, /@click="remove"/)
  assert.equal(fontePagina.match(/<SelecaoLoteCaixa :selecao="selecaoCasos" :item="c" \/>/g)?.length, 2, 'caixinha na tabela e no cartão')
  const blocoNovo = fontePagina.slice(fontePagina.indexOf('// ---- Incluir e remover vários casos (M-580)'), fontePagina.indexOf('// ---- Anexos de imagem na "Mensagem do Chamado"'))
  assert.ok(blocoNovo.length > 500, 'o bloco da M-580')
  // Os textos novos (as frases entre aspas do bloco; o nome do filtro statusBlingFilter não conta).
  const textosNovos = blocoNovo.replace(/\/\/.*$/gm, '').match(/'[^'\n]*'|`[^`\n]*`/g) || []
  assert.ok(textosNovos.some((x) => x.includes('serão removidos do acompanhamento')), 'as frases do bloco')
  assert.ok(!textosNovos.some((x) => /Bling/.test(x)), 'nenhum texto novo cita o Bling')

  // (a) a barra; o contador; o chip Sem regra; a 1ª coluna; a janela do caso sem "remover".
  // (j) os outros botões como hoje.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.deepEqual(t.barra(), ['Atualizar', 'Incluir', 'Correios', 'Excel', 'Informar'], 'a barra: + Incluir depois do Atualizar; o "novo caso" saiu')
    const inc = t.$('[data-acao="incluir"]')
    assert.equal(inc.className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da barra')
    assert.ok(inc.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(inc.disabled, false)
    assert.ok(!/novo caso/i.test(texto(t.el)), 'sem "novo caso"')
    assert.equal(t.linhas().length, 6, 'A acompanhar: os 6 (os 2 resolvidos escondidos)')
    const ths = t.$$('table thead th')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção', 'a 1ª coluna é a da caixinha')
    assert.equal(ths[0].getAttribute('rowspan'), '2')
    assert.equal(texto(ths[0]), '', 'cabeçalho vazio')
    // M-1086 (Prévia 185): saem as colunas "Bling" (nº antigo) e "Status Bling"
    assert.equal(t.$$('table thead tr:last-child th').length, 9, 'as 9 colunas (aba Mercado Livre)')
    assert.equal(t.linhas()[0].children.length, 10, 'caixinha + as 9 colunas')
    assert.deepEqual(t.$$('table thead tr:first-child th').map(texto), ['', 'Pedido', 'Plataforma', 'Caso'], 'sem o grupo "Bling"')
    assert.equal(t.$$('table thead tr:first-child th')[1].getAttribute('colspan'), '5', 'Pedido: Data · Nº na plataforma · Conta · SKU · Produto')
    assert.deepEqual(t.$$('table thead tr:last-child th').slice(0, 3).map(texto), ['Data', 'Nº na plataforma', 'Conta'])
    assert.equal(t.filtro('Status Bling'), undefined, 'sem o filtro "Status Bling"')
    assert.ok(!/Status Bling/.test(texto(t.el)), 'sem "Status Bling" na tela (filtro, etiquetas, coluna, Raio-X)')
    assert.ok(!/Pedido Bling/.test(texto(t.el)), 'sem "Pedido Bling"')
    assert.equal(t.$('table colgroup col').getAttribute('data-coluna'), 'selecao')
    assert.equal(t.cartoes().length, 6, 'os cartões do celular, cada um com a caixinha')
    assert.equal(t.contador(), '6 casos · 0 selecionados')
    assert.equal(t.xLimpar(), null, 'sem "×" sem marcados')
    assert.ok(t.lixeira().disabled, 'lixeira desligada sem marcados')
    assert.equal(t.lixeira().title, 'Remover selecionados')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, false)
    assert.ok(!/\bde \d+ pedidos\b/.test(texto(t.el)), 'o "N de M pedidos" virou o contador da peça')
    await t.clicar(t.chip('Sem regra (decidir)'))
    assert.equal(t.contador(), '2 casos · 0 selecionados', 'chip Sem regra (decidir): "2 casos"')
    await t.clicar(t.chip('Monitorar'))
    assert.equal(t.contador(), '1 caso · 0 selecionados', '1: "caso" no singular')
    await t.clicar(t.chip('A acompanhar'))
    // a janela do caso (Raio-X › Editar caso) sem o "remover"
    await t.clicar(t.linha('MLB-1').children[2])
    assert.equal(t.raioX(), 'Raio-X · MLB-1', 'M-1087: o título do Raio-X com o nº da plataforma')
    await t.clicar(t.$$('button').find((b) => texto(b) === 'Editar caso'))
    assert.equal(tituloModal(), 'Editar caso')
    const modal = [...document.querySelectorAll('h2')].find((h) => texto(h) === 'Editar caso').closest('.fixed')
    assert.deepEqual([...modal.querySelectorAll('button')].map(texto).filter(Boolean), ['cancelar', 'Salvar'], 'sem o "remover"')
    assert.ok(!modal.querySelector('[data-icone="Trash2"]'))
    await t.clicar([...modal.querySelectorAll('button')].find((b) => texto(b) === 'cancelar'))
    assert.equal(tituloModal(), null)
    // na aba Amazon, os botões dela como hoje
    await t.clicar(t.aba('Amazon'))
    assert.deepEqual(t.barra(), ['Atualizar', 'Incluir', 'Correios', 'Excel', 'Avisos Amazon', 'Mensagens ao cliente', 'Informar'])
    assert.equal(t.contador(), '1 caso · 0 selecionados', 'a peça em toda aba de casos')
    assert.equal(deletes(w).length, 0)
    t.fechar()
  }

  // (b) + Incluir abre o mesmo "Novo caso"; criar os 3: A acompanhar sobe de 6 para 9.
  // (c) a linha abre o Raio-X; a caixinha (e em volta dela) não; o cartão abre o "Editar caso".
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await incluirOsTres(t)
    const criados = w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/logistica').map(([, , c]) => [c.data, c.pedido_marketplace, c.plataforma, c.conta])
    assert.deepEqual(criados, ['TESTE-0001', 'TESTE-0002', 'TESTE-0003'].map((n) => ['2026-12-05', n, 'Mercado Livre', 'teste']), 'o POST de hoje')
    assert.equal(t.contador(), '9 casos · 0 selecionados', 'N+3')
    for (const n of ['TESTE-0001', 'TESTE-0002', 'TESTE-0003']) assert.ok(t.linha(n), `${n} na lista`)
    // (c)
    await t.clicar(t.caixa('TESTE-0001'))
    assert.deepEqual(t.marcados(), ['TESTE-0001'])
    assert.equal(t.raioX(), null, 'a caixinha não abre o Raio-X')
    await t.clicar(t.linha('TESTE-0001').children[0])
    assert.equal(t.raioX(), null, 'em volta da caixinha também não')
    assert.deepEqual(t.marcados(), ['TESTE-0001'], 'e não desmarca')
    await t.clicar(t.linha('TESTE-0001').children[3])
    assert.equal(t.raioX(), 'Raio-X · TESTE-0001', 'a linha abre o Raio-X, como hoje (o caso de teste não tem nº no Bling)')
    assert.deepEqual(t.marcados(), ['TESTE-0001'], 'abrir a linha não mexe na seleção')
    // o cartão do celular: a caixinha marca o mesmo caso e não abre nada; o cartão abre o "Editar caso"
    assert.equal(t.cartao('TESTE-0001').querySelector('input[data-selecionar]').checked, true)
    await t.clicar(t.cartao('TESTE-0001').querySelector('input[data-selecionar]'))
    assert.deepEqual(t.marcados(), [], 'desmarcou pelo cartão')
    assert.equal(tituloModal(), null, 'a caixinha do cartão não abre o caso')
    await t.clicar(t.cartao('TESTE-0002'))
    assert.equal(tituloModal(), 'Editar caso', 'o cartão abre o caso, como hoje')
    t.fechar()
    document.querySelectorAll('.fixed').forEach((n) => n.remove())
  }

  // (d) marcar 2: a janela com o detalhe do servidor; Remover só liga quando ele chega; "2 removidos".
  // (f) TESTE-0003 e um caso que já saiu: "1 removido; 1 recusado:"; volta a N.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await incluirOsTres(t)
    await marcar(t, 'TESTE-0001', 'TESTE-0002')
    assert.equal(t.contador(), '9 casos · 2 selecionados')
    assert.ok(t.xLimpar(), 'o ×')
    assert.equal(t.lixeira().disabled, false)
    let soltar
    w.segurar = new Promise((r) => { soltar = r })
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Remover selecionados')
    assert.equal(texto(naJanela('[data-texto="frase"]')), '2 casos serão removidos do acompanhamento:')
    assert.ok(naJanela('[data-aviso="detalhe-carregando"]'), '"Conferindo…" até o detalhe chegar')
    const botao = () => naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(botao()), 'Remover')
    assert.equal(botao().disabled, true, 'Remover só liga com o detalhe')
    assert.deepEqual(w.conferencias.map((c) => c.ids), [['novo-1', 'novo-2']], 'o "só conferir" só dos marcados')
    assert.equal(w.lotes.length, 0, 'conferir não remove')
    soltar()
    w.segurar = null
    await esperar()
    assert.equal(botao().disabled, false, 'o detalhe chegou: Remover liga')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), [
      '05/12/2026 · TESTE-0001 · teste — sem chamado',
      '05/12/2026 · TESTE-0002 · teste — sem chamado',
    ], 'data · Nº na plataforma · conta e o chamado')
    assert.equal(texto(naJanela('[data-texto="pergunta"]')), 'Remover estes casos?', 'a confirmação de hoje')
    assert.equal(texto(naJanela('[data-texto="efeito"]')), EFEITO, 'o que acontece com o pedido e o chamado')
    // Cancelar não muda nada
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(t.contador(), '9 casos · 2 selecionados')
    assert.equal(w.lotes.length, 0)
    // Remover
    await t.clicar(t.lixeira())
    await t.clicar(botao())
    assert.equal(janela(), null, 'a janela fechou')
    assert.deepEqual(w.lotes, [{ ids: ['novo-1', 'novo-2'], confirmados: ['novo-1', 'novo-2'], vistos: { 'novo-1': 'sem chamado', 'novo-2': 'sem chamado' } }], 'só os marcados')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 removidos.')
    assert.equal(t.linha('TESTE-0001'), undefined, 'saíram da lista')
    assert.equal(t.linha('TESTE-0002'), undefined)
    assert.equal(t.contador(), '7 casos · 0 selecionados', 'N+1')
    // (f) TESTE-0003 e um caso que outra aba já removeu
    w.casos.push(caso('x9', 'TESTE-OUTRA', { conta: 'teste' }))
    await t.clicar(t.$$('button').find((b) => texto(b) === 'Atualizar'))
    assert.equal(t.contador(), '8 casos · 0 selecionados')
    await marcar(t, 'TESTE-0003', 'TESTE-OUTRA')
    w.casos = w.casos.filter((c) => c.id !== 'x9') // a outra aba removeu
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), '2 casos serão removidos do acompanhamento:')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), [
      '05/12/2026 · TESTE-0003 · teste — sem chamado',
      `05/12/2026 · TESTE-OUTRA · teste — ${NAO_ENCONTRADO}`,
    ], 'o que já saiu aparece com o motivo')
    await t.clicar(botao())
    assert.deepEqual(w.lotes[1], { ids: ['novo-3', 'x9'], confirmados: ['novo-3'], vistos: { 'novo-3': 'sem chamado' } }, 'o que falhou na conferência não vai confirmado')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 removido; 1 recusado:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(texto), [`05/12/2026 · TESTE-OUTRA · teste: ${NAO_ENCONTRADO}`])
    assert.equal(t.linha('TESTE-OUTRA'), undefined, 'a releitura tirou o que já tinha saído')
    assert.equal(t.contador(), '6 casos · 0 selecionados', 'volta a N')
    // 1 marcado com chamado: o singular, "com chamado N"; o recusado pelo servidor segue marcado
    w.falharNoMeio.add('c5')
    await marcar(t, 'MLB-5')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), '1 caso será removido do acompanhamento:')
    assert.equal(texto(naJanela('[data-texto="pergunta"]')), 'Remover este caso?')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), ['05/12/2026 · MLB-5 · inova — com chamado PROT-5'])
    await t.clicar(botao())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 removidos; 1 recusado:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(texto), [`05/12/2026 · MLB-5 · inova: ${FALHA}`])
    assert.deepEqual(t.marcados(), ['MLB-5'], 'o recusado segue marcado e na lista')
    assert.equal(t.contador(), '6 casos · 1 selecionado')
    // o × do resultado fecha o aviso
    await t.clicar(t.$('[data-acao="fechar-resultado"]'))
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    assert.equal(deletes(w).length, 0, 'o DELETE de um não é mais usado pela tela')
    t.fechar()
  }

  // (e) com TESTE-0003 marcado: o chip, a busca, os filtros, a aba, a página e o Atualizar limpam.
  // (g) Selecionar todos: os da tela, e o × logo depois; nada vai ao servidor.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await incluirOsTres(t)
    const limpa = async (como, fazer, esperado = '0 selecionados') => {
      await marcar(t, 'TESTE-0003')
      assert.match(t.contador(), / · 1 selecionado$/)
      await fazer()
      assert.ok(t.contador().endsWith(` · ${esperado}`), `${como} limpa (${t.contador()})`)
    }
    await limpa('trocar o chip', () => t.clicar(t.chip('Com chamado')))
    await t.clicar(t.chip('A acompanhar'))
    await limpa('a busca', () => t.digitar(t.busca(), 'TESTE'))
    assert.equal(t.contador(), '3 casos · 0 selecionados', 'a busca filtra como hoje e o número acompanha')
    await t.digitar(t.busca(), '')
    await limpa('a Conta', () => t.escolher(t.filtro('Conta'), 'teste'))
    await t.escolher(t.filtro('Conta'), 'all')
    await limpa('o Mostrar', () => t.escolher(t.filtro('Mostrar'), 'tudo'))
    assert.equal(t.contador(), '11 casos · 0 selecionados', 'Mostrar tudo: os resolvidos também')
    await t.escolher(t.filtro('Mostrar'), 'acompanhar')
    const periodo = t.$$('label').find((l) => texto(l).startsWith('Período')).querySelector('input')
    await limpa('o Período', () => t.digitar(periodo, '2026-12-01'))
    await t.digitar(periodo, '')
    // M-1086: as etiquetas do Status Bling saíram; o cartão "Problemas" filtra no lugar delas
    await limpa('o cartão Problemas', () => t.clicar(t.chip('Problemas')))
    await t.clicar(t.$$('button').find((b) => texto(b) === 'limpar'))
    const leituras = () => w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/logistica?plataforma=ml').length
    const antes = leituras()
    await limpa('o Atualizar', () => t.clicar(t.$$('button').find((b) => texto(b) === 'Atualizar')))
    assert.ok(leituras() > antes, 'releu')
    assert.ok(w.chamadas.some(([m, u]) => m === 'POST' && u === '/api/logistica/recarregar'), 'o Atualizar de hoje (o recarregar) continua')
    assert.equal(w.confirmacoes.length, 1, 'com a pergunta de hoje')
    await marcar(t, 'TESTE-0003')
    await t.clicar(t.aba('Shopee'))
    assert.equal(t.contador(), '1 caso · 0 selecionados', 'trocar de aba limpa')
    await t.clicar(t.aba('ML')  /* M-766: a aba tem o Nome do cadastro */)
    assert.equal(t.contador(), '9 casos · 0 selecionados')
    assert.deepEqual(t.marcados(), [], 'nada volta marcado')
    // (g) Selecionar todos (A acompanhar) e o × logo depois
    await t.clicar(t.$('[data-acao="selecionar-todos"]'))
    assert.equal(t.contador(), '9 casos · 9 selecionados')
    await t.clicar(t.xLimpar())
    assert.equal(t.contador(), '9 casos · 0 selecionados', 'o × limpa')
    assert.equal(posts(w).length, 0, 'nada foi ao servidor')
    t.fechar()
  }
  // (g) com os 6 de hoje: "6 selecionados"; com mais de uma página, só os da página, e trocar de
  // página limpa (nunca remove caso escondido).
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar(t.$('[data-acao="selecionar-todos"]'))
    assert.equal(t.contador(), '6 casos · 6 selecionados')
    await t.clicar(t.xLimpar())
    assert.equal(t.contador(), '6 casos · 0 selecionados')
    t.fechar()
    const muitos = Array.from({ length: 55 }, (_, i) => caso(`m${i + 1}`, `MLB-${100 + i}`))
    const w2 = mundo({ user: ADMIN, casos: muitos })
    const t2 = await montar(w2)
    assert.equal(t2.linhas().length, 50, 'a 1ª página')
    await t2.clicar(t2.$('[data-acao="selecionar-todos"]'))
    assert.equal(t2.contador(), '55 casos · 50 selecionados', 'só os da página')
    await t2.clicar(t2.$$('button').find((b) => b.querySelector('[data-icone="ChevronRight"]')))
    assert.equal(t2.linhas().length, 5, 'a 2ª página')
    assert.equal(t2.contador(), '55 casos · 0 selecionados', 'trocar de página limpa')
    assert.equal(posts(w2).length, 0)
    t2.fechar()
  }

  // O contrato da peça: a janela fecha se a seleção perde um caso; o detalhe que falha não deixa
  // remover (e "Tentar de novo"); erro da rota inteira = todos recusados, marcados e na lista.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await marcar(t, 'MLB-1', 'MLB-4')
    await t.clicar(t.lixeira())
    assert.ok(janela())
    await t.digitar(t.busca(), 'MLB-1')
    assert.equal(janela(), null, 'a busca limpou a seleção e a janela fechou')
    assert.equal(w.lotes.length, 0, 'nada foi removido')
    await t.digitar(t.busca(), '')
    await marcar(t, 'MLB-1', 'MLB-4')
    w.quebrarConferir = 1
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-aviso="detalhe-erro"] span')), FALHA)
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true, 'sem o detalhe, não remove')
    await t.clicar(naJanela('[data-acao="detalhe-de-novo"]'))
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false)
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), [
      '05/12/2026 · MLB-1 · atlas — sem chamado',
      '05/12/2026 · MLB-4 · fiore — com chamado 777',
    ], 'o chamado da aba Chamados também aparece')
    w.quebrar = true
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 removidos; 2 recusados:')
    assert.deepEqual(t.marcados().sort(), ['MLB-1', 'MLB-4'], 'seguem marcados')
    assert.equal(t.contador(), '6 casos · 2 selecionados')
    assert.equal(w.casos.length, 10, 'nada saiu')
    t.fechar()
  }

  // (h) sem logistica:edit (não há permissão própria de remover): + Incluir, caixinhas,
  //     Selecionar todos e lixeira desligados com a dica; sem Correios e Informar (como hoje); o
  //     servidor recusa.
  {
    const w = mundo({ user: SO_VE })
    const t = await montar(w)
    assert.equal(t.linhas().length, 6, 'vê os casos')
    const inc = t.$('[data-acao="incluir"]')
    assert.ok(inc.disabled, '+ Incluir desligado')
    assert.equal(inc.title, DICA)
    assert.deepEqual(t.barra(), ['Atualizar', 'Incluir', 'Excel'], 'Correios e Informar não aparecem para ele (como hoje)')
    assert.ok(t.linhas().every((tr) => tr.querySelector('input[data-selecionar]').disabled), 'caixinhas desligadas')
    assert.equal(t.linha('MLB-1').querySelector('[data-caixa-selecao]').title, DICA)
    assert.ok(t.cartoes().every((c) => c.querySelector('input[data-selecionar]').disabled))
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    assert.ok(t.lixeira().disabled)
    assert.equal(t.lixeira().title, DICA)
    await t.clicar(t.caixa('MLB-1'))
    assert.equal(t.contador(), '6 casos · 0 selecionados', 'não marca')
    await assert.rejects(w.api('/api/logistica/excluir-varios', { method: 'POST', body: { ids: ['c1'] } }), (e) => e.statusCode === 403, 'o servidor recusa')
    assert.equal(w.casos.length, 10)
    // a linha continua abrindo o Raio-X e o caso só para ver
    await t.clicar(t.linha('MLB-1').children[2])
    assert.equal(t.raioX(), 'Raio-X · MLB-1')
    assert.ok(t.$$('button').some((b) => texto(b) === 'Ver caso'))
    t.fechar()
  }
  // quem edita sem ser administrador: inclui e remove (a permissão de hoje é logistica:edit)
  {
    const w = mundo({ user: EDITA })
    const t = await montar(w)
    assert.deepEqual(t.barra(), ['Atualizar', 'Incluir', 'Correios', 'Excel'], 'sem o Informar (só admin, como hoje)')
    await incluir(t, 'TESTE-0001')
    assert.equal(t.contador(), '7 casos · 0 selecionados')
    await marcar(t, 'TESTE-0001')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 removido.')
    assert.equal(t.contador(), '6 casos · 0 selecionados')
    assert.equal(w.casos.length, 10)
    t.fechar()
  }

  // M-1086 (Prévia 185): a janela do caso sem os campos do Bling; o POST e o PATCH sem as chaves
  // pedido_bling e status_bling (o servidor acha o nº antigo; o gravado fica); o caso feito à mão sem o
  // nº da plataforma mostra o nº que tem na coluna "Nº na plataforma".
  {
    const w = mundo({ user: ADMIN, casos: [...BASE(), caso('m1', 'X', { pedido_marketplace: null, pedido_bling: '9107401', conta: 'manual' })] })
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    const modal = [...document.querySelectorAll('h2')].find((h) => texto(h) === 'Novo caso').closest('.fixed')
    assert.ok(!/Bling/.test(texto(modal)), 'a janela "Novo caso" sem "Bling" (nem o campo, nem a sugestão)')
    assert.deepEqual([...modal.querySelectorAll('label')].map(texto).slice(0, 3), ['Data', 'Pedido Marketplace', 'Plataforma'])
    await t.clicar([...modal.querySelectorAll('button')].find((b) => texto(b) === 'cancelar'))
    await incluir(t, 'TESTE-0009')
    const post = w.chamadas.find(([m, u]) => m === 'POST' && u === '/api/logistica')[2]
    assert.ok(!('pedido_bling' in post) && !('status_bling' in post), 'o POST sem pedido_bling e sem status_bling')
    assert.equal(post.pedido_marketplace, 'TESTE-0009')
    // Editar caso: o PATCH também não manda as chaves (o nº e a situação gravados ficam)
    await t.clicar(t.cartao('MLB-5'))
    assert.equal(tituloModal(), 'Editar caso')
    const me = [...document.querySelectorAll('h2')].find((h) => texto(h) === 'Editar caso').closest('.fixed')
    assert.ok(!/Bling/.test(texto(me)), 'a janela "Editar caso" sem "Bling"')
    await t.clicar([...me.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
    const patch = w.chamadas.find(([m, u]) => m === 'PATCH' && u === '/api/logistica/c5')
    assert.ok(patch, 'o PATCH saiu')
    assert.ok(!('pedido_bling' in patch[2]) && !('status_bling' in patch[2]), 'o PATCH sem pedido_bling e sem status_bling')
    const c5 = w.casos.find((x) => x.id === 'c5')
    assert.equal(c5.pedido_bling, 'B-MLB-5', 'o nº antigo gravado fica')
    assert.equal(c5.status_bling, 'Problemas', 'a situação gravada fica')
    // o caso sem nº da plataforma: a coluna mostra o nº que ele tem, com o mesmo "selecionar para copiar"
    const tr = t.linhas().find((l) => texto(l).includes('9107401'))
    assert.ok(tr, 'a linha do caso feito à mão')
    const cel = tr.children[2]
    assert.equal(texto(cel), '9107401')
    assert.ok(cel.querySelector('span.select-all'), 'clique seleciona para copiar')
    assert.equal(texto(t.linha('MLB-1').children[2]), 'MLB-1', 'com o nº da plataforma, ele')
    t.fechar()
  }

  // M-1087 (Prévia 185): Raio-X, cartão do celular, Onde agir, link do Chamados e avisos com o nº da
  // plataforma e sem a palavra Bling (fora a aba Status); os botões continuam (mesmas rotas).
  {
    const casos = BASE()
    Object.assign(casos.find((c) => c.id === 'c1'), { acao_resumo: ['Status Bling → Em andamento', 'Mensagem Bling'] })
    Object.assign(casos.find((c) => c.id === 'c5'), { chamado: null }) // Problemas sem chamado aberto
    const w = mundo({ user: ADMIN, casos })
    const t = await montar(w)
    const semBling = (no, onde) => {
      assert.ok(!/Bling/.test(texto(no)), `${onde}: sem "Bling" no texto`)
      for (const el of no.querySelectorAll('[title], [placeholder]')) {
        assert.ok(!/Bling/.test(el.getAttribute('title') || ''), `${onde}: sem "Bling" na dica ${el.getAttribute('title')}`)
        assert.ok(!/Bling/.test(el.getAttribute('placeholder') || ''), `${onde}: sem "Bling" no campo`)
      }
    }
    assert.equal(t.cartao('MLB-1').querySelector('.font-medium.truncate').textContent.trim(), 'MLB-1', 'o cartão do celular com o nº da plataforma')
    assert.ok(t.chip('Problemas'), 'o cartão "Problemas" (era "Problemas no Bling")')
    assert.ok(!t.chip('Problemas no Bling'))
    // Onde agir: "Problemas sem chamado" com o nº da plataforma
    const onde = t.$$('button, div').map(texto).find((x) => x.startsWith('Problemas sem chamado · 1'))
    assert.ok(onde && onde.includes('MLB-5') && !onde.includes('B-MLB-5'), `Onde agir com o nº da plataforma (${onde})`)
    semBling(t.el, 'a tela')
    // Raio-X: os botões com os nomes novos e a regra traduzida só na exibição
    await t.clicar(t.linha('MLB-1').children[2])
    assert.equal(t.raioX(), 'Raio-X · MLB-1')
    const botoes = t.$$('button').map(texto)
    assert.ok(botoes.includes('Aplicar situação') && botoes.includes('Mensagem no pedido'), 'os botões continuam, com os nomes novos')
    assert.ok(texto(t.el).includes('Regra da aba Status: Situação → Em andamento · Mensagem no pedido'), 'a regra sem "Bling" na exibição')
    semBling(t.el, 'a tela com o Raio-X')
    await t.clicar(t.$$('button').find((b) => texto(b) === 'Aplicar situação'))
    assert.ok(w.chamadas.some(([m, u]) => m === 'POST' && u === '/api/logistica/c1/alterar-status-bling'), 'a mesma rota de hoje')
    assert.ok(w.confirmacoes.some((m) => m.startsWith('Vai mudar a situação do pedido:\n')), 'a pergunta sem "no Bling"')
    assert.deepEqual(w.avisos.at(-1), ['success', 'Situação alterada', 'ML MLB-1 → Em andamento'], 'o aviso com a plataforma e o nº dela')
    assert.ok(!w.confirmacoes.some((m) => /Bling/.test(m)), 'nenhuma pergunta cita o Bling')
    // o link "Ver na aba Chamados" procura pelo nº da plataforma
    await t.clicar(t.linha('MLB-4').children[2])
    const link = t.$$('a').find((a) => texto(a) === 'Ver na aba Chamados')
    assert.ok(link, 'o link do Chamados')
    assert.equal(link.getAttribute('href'), '/chamados?search=MLB-4')
    t.fechar()
  }

  console.log('ok — logistica-casos-selecao-m580')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
