// Run from apps/web: node tests/logistica-status-selecao-m560.cjs
// M-560 (06/12/2026, pedido do dono; regra 18, a peça da M-550): Logística › Status sem a coluna
// Ações; caixinha na frente de cada regra (tabela e cartões do celular); "+ Incluir" branco na barra
// depois do Atualizar (no lugar do "novo status"); à direita dos filtros a peça comum (Selecionar
// todos | lixeira | "7 regras · 0 selecionadas" ×). A lixeira remove as marcadas pela rota nova
// (POST /api/logistica/status/excluir-varios), cada uma pela remoção de hoje.
//
// Monta a pages/logistica.vue DE VERDADE num DOM do jsdom (com a peça de verdade), aberta na aba
// Status (?tab=status), com um servidor dublê (regras de mentira, nada de rede). Os testes do pedido
// que dão para cobrir sem produção:
//  (a) sem coluna Ações (nenhuma lixeira na linha nem no cartão); a 1ª coluna é a caixinha, com o
//      cabeçalho vazio; "7 regras · 0 selecionadas" sem "×"; chip Shopee: "3 regras";
//  (b) + Incluir (branco, logo depois do Atualizar) abre o mesmo "Novo status"; criar TESTE-XYZ-1 e
//      TESTE-XYZ-2: "9 regras"; o "novo status" não existe mais;
//  (c) editar uma célula da XYZ-1 grava (como hoje); clicar na Plataforma dela abre a lista da
//      célula (hoje não há lápis: a edição de hoje é a da célula);
//  (d) marcar a XYZ-1: "1 selecionada" e "×"; trocar o chip limpa; a busca, a Plataforma, a aba e o
//      Atualizar também; o × limpa;
//  (e) marcar as 2: a janela "Excluir selecionadas" com "2 regras serão removidas:", "Shopee ·
//      TESTE-XYZ-…" e "Remover estes status?"; Remover liga logo (sem detalhe por regra: a remoção
//      de hoje não confere uso; o "só conferir" nunca é pedido); a XYZ-2 recusada pelo servidor:
//      "1 removida; 1 recusada:" com o motivo, e ela segue marcada e na lista; 1 marcada: "1 regra
//      será removida:" e "Remover este status?"; "1 removida.";
//  (f) volta a "7 regras"; a regra removida em outra aba é recusada com o motivo e some na releitura;
//  (g) clicar na caixinha (ou em volta dela) não abre nem edita nada;
//  (h) sem a permissão de hoje (logistica:edit): + Incluir, caixinhas, Selecionar todos e lixeira
//      desligados com a dica; o servidor recusa. Quem edita sem ser administrador inclui e remove;
//  (i) Informar continua na barra, no mesmo lugar e com o mesmo texto (o "Juntar repetidas" saiu na
//      M-793: o servidor junta sozinho ao gravar); a busca filtra como hoje e atualiza o contador.
// M-793: depois de incluir/editar a tela relê a lista e mostra os avisos do servidor; o 409 da
//      regra que contradiz outra mostra a frase do servidor (no "Novo status" e na edição da célula).
// E o contrato da peça: o que vai ao servidor é só o marcado E listado; a janela fecha se a seleção
// perde uma regra (o chip mudou) e nada vai; erro da rota inteira = todas recusadas e marcadas.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/logistica?tab=status' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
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
  useToasts: () => ({ push() {}, success() {}, error() {}, warning() {}, info: (titulo, msg) => G.toasts.push([titulo, msg]) }),
  useAuthStore: () => ({ user: G.user }),
  useCan: (r, a) => Vue.computed(() => G.user?.role === 'admin' || G.user?.permissions?.[r]?.[a] === true),
  useIsAdmin: () => Vue.computed(() => G.user?.role === 'admin'),
  useRoute: () => ({ query: { tab: 'status' } }),
  confirm: () => true,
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
    setup: (p, { emit, attrs }) => () => Vue.h('input', { value: p.modelValue ?? '', placeholder: attrs.placeholder, 'data-campo': attrs['data-campo'], onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
  NuxtLink: { props: ['to'], setup: (_p, { slots, attrs }) => () => Vue.h('a', attrs, slots.default?.()) },
  ...PECA,
}
for (const nome of new Set([...descPagina.template.content.matchAll(/<([A-Z][A-Za-z0-9]+)/g)].map((m) => m[1]))) {
  if (!STUBS[nome] && nome !== 'Teleport' && nome !== 'Transition') STUBS[nome] = nada
}

// ---------------------------------------------------------------- o servidor dublê
const NAO_ENCONTRADA = 'Regra não encontrada (já foi removida?).'
const FALHA = 'Não deu para concluir agora. Tente de novo.'
const SEM_CONFERIR = 'Esta tela não tem a conferência por item.'
const regra = (id, plataforma, status, o = {}) => ({
  id, plataforma, status_plataforma: status, status_atual: null, localizacao_contem: null, alterar_status_bling: null,
  monitoramento: false, abrir_chamado: false, abrir_reembolso: false, mensagem_chamado: null, mensagem_bling: null,
  mensagem_threema: null, threema_recipients: null, anexos: [], avisos: [], ...o,
})
// 7 regras de mentira: Shopee 3, Mercado Livre 2, Amazon 1 e 1 geral (sem plataforma).
const BASE = () => [
  regra('r1', 'Shopee', 'CANCELLED'), regra('r2', 'Shopee', 'SHIPPED'), regra('r3', 'Shopee', 'TO_RETURN'),
  regra('r4', 'Mercado Livre', 'Pago | Enviado'), regra('r5', 'Mercado Livre', 'Entregue'),
  regra('r6', 'Amazon', 'Shipped'), regra('r7', null, 'Extraviado'),
]
function mundo({ user }) {
  const w = {
    user,
    regras: BASE(),
    chamadas: [], // [método, url, corpo]
    lotes: [], // o corpo de cada POST da lixeira
    falharNoMeio: new Set(), // as regras que o servidor recusa (erro no meio: voltam inteiras)
    quebrar: false, // a próxima lixeira cai inteira (erro de rede)
    novas: 0,
    toasts: [], // os avisos (toasts.info) que a tela mostrou
    aoIncluir: null, // M-793: o que o servidor faz no POST (junta ou recusa); null = cria
    aoEditar: null, // M-793: idem no PATCH
  }
  const pode = () => user.role === 'admin' || user.permissions?.logistica?.edit === true
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  const ordenadas = () => [...w.regras].sort((a, b) => String(a.status_plataforma).localeCompare(String(b.status_plataforma)))
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))
    w.chamadas.push([metodo, url, corpo])
    await new Promise((r) => setTimeout(r, 0))
    if (url === '/api/logistica/status' && metodo === 'GET') {
      w.aoLer?.() // M-793: espia a tela no meio (antes da releitura chegar)
      return structuredClone(ordenadas())
    }
    if (url === '/api/logistica/status' && metodo === 'POST') {
      if (!pode()) throw recusa(403, { code: 'forbidden' })
      if (w.aoIncluir) return w.aoIncluir(corpo)
      const nova = regra(`nova-${++w.novas}`, corpo.plataforma, corpo.status_plataforma, { ...corpo, status_atual: null })
      w.regras.push(nova)
      return structuredClone(nova)
    }
    const um = /^\/api\/logistica\/status\/([^/]+)$/.exec(url)
    if (um && metodo === 'PATCH') {
      if (!pode()) throw recusa(403, { code: 'forbidden' })
      const r = w.regras.find((x) => x.id === um[1])
      if (!r) throw recusa(404, { code: 'logistica_status_not_found' })
      if (w.aoEditar) return w.aoEditar(r, corpo)
      Object.assign(r, corpo)
      return structuredClone(r)
    }
    if (url === '/api/logistica/status/excluir-varios' && metodo === 'POST') {
      if (!pode()) throw recusa(403, { code: 'forbidden' })
      // Como o servidor (responder_lote sem `conferir_um`): o "só conferir" é recusado sem mexer.
      if (corpo.so_conferir) throw recusa(400, SEM_CONFERIR)
      w.lotes.push(corpo)
      if (w.quebrar) { w.quebrar = false; throw new TypeError('fetch failed') }
      const excluidos = [], recusados = []
      for (const id of corpo.ids) {
        const r = w.regras.find((x) => x.id === id)
        const nome = r ? `${r.plataforma || 'Geral'} · ${r.status_plataforma || '—'}` : id
        if (!r) recusados.push({ id, nome, motivo: NAO_ENCONTRADA })
        else if (w.falharNoMeio.has(id)) recusados.push({ id, nome, motivo: FALHA })
        else { w.regras = w.regras.filter((x) => x.id !== id); excluidos.push(id) }
      }
      return { excluidos, recusados, notas: [] }
    }
    if (url.startsWith('/api/logistica?')) return []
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
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null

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
  // Pelo nome da caixinha ("Selecionar Shopee · TESTE-XYZ-1"): a célula em edição não tem texto.
  const linha = (status) => linhas().find((tr) => tr.querySelector('input[data-selecionar]').getAttribute('aria-label').endsWith(` · ${status}`))
  const caixa = (status) => linha(status)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const cartoes = () => $$('.md\\:hidden > div.border')
  const cartao = (status) => cartoes().find((c) => c.querySelector('input[data-selecionar]')?.getAttribute('aria-label')?.endsWith(` · ${status}`))
  const marcados = () => linhas().filter((tr) => tr.querySelector('input[data-selecionar]').checked).map((tr) => texto(tr.children[2]))
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const xLimpar = () => $('[data-acao="limpar-selecao"]')
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const chip = (rotulo) => $$('button').find((b) => texto(b.querySelector('span'))?.toLowerCase() === rotulo.toLowerCase() && b.querySelector('span.text-xl'))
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
  const busca = () => $('input[placeholder^="buscar status"]')
  const filtroPlataforma = () => $$('label').find((l) => texto(l).startsWith('Plataforma'))?.querySelector('select')
  // Os botões da barra de cima (à direita das abas), na ordem.
  const barra = () => [...$('.ml-auto.flex.flex-wrap').children].filter((b) => b.tagName === 'BUTTON').map(texto)
  return {
    el, $, $$, clicar, linhas, linha, caixa, cartoes, cartao, marcados, contador, xLimpar, lixeira, chip, digitar, escolher,
    busca, filtroPlataforma, barra,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, ...nomes) => { for (const n of nomes) await t.clicar(t.caixa(n)) }
const lotes = (w) => w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/logistica/status/excluir-varios')

const ADMIN = { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} }
const EDITA = { id: 'u2', role: 'user', email: 'equipe@x', permissions: { logistica: { view: true, edit: true } } }
const SO_VE = { id: 'u3', role: 'user', email: 'vendedor@x', permissions: { logistica: { view: true } } }
const DICA = 'Sem permissão para editar a Logística'

// Cria uma regra pelo "+ Incluir" (o mesmo "Novo status" de hoje).
async function incluir(t, plataforma, status) {
  await t.clicar('[data-acao="incluir"]')
  const modal = [...document.querySelectorAll('h2')].find((h) => texto(h) === 'Novo status')?.closest('.fixed')
  assert.ok(modal, 'o "Novo status" abriu')
  await t.escolher(modal.querySelector('select'), plataforma)
  await t.digitar(modal.querySelectorAll('input')[0], status)
  await t.clicar([...modal.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
}

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  assert.doesNotMatch(fontePagina, /removeStatusRow|novo status<|'Remover este status\?'\)\) return/, 'a lixeira por linha e o "novo status" saíram')
  assert.match(fontePagina, /<SelecaoLoteCaixa :selecao="selecaoStatus" :item="s" \/>/)
  const blocoNovo = fontePagina.slice(fontePagina.indexOf('// ---- Incluir e excluir várias regras (M-560)'), fontePagina.indexOf('// ---- Mensagem Threema (notifica'))
  assert.ok(blocoNovo.length > 500, 'o bloco da M-560')
  assert.doesNotMatch(blocoNovo.replace(/\/\/.*$/gm, ''), /Bling/, 'nenhum texto novo cita o Bling')

  // (a) sem coluna Ações; a caixinha na 1ª coluna (cabeçalho vazio); o contador; chip Shopee.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.equal(t.linhas().length, 7)
    const ths = t.$$('table thead th')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção', 'a 1ª coluna é a da caixinha')
    assert.equal(texto(ths[0]), '', 'cabeçalho vazio')
    assert.equal(t.$$('table thead tr:last-child th').length, 10, 'as 10 colunas de hoje, sem a de Ações')
    assert.equal(t.linhas()[0].children.length, 11, 'caixinha + as 10 colunas')
    assert.ok(!t.$$('[data-icone="Trash2"]').some((i) => !i.closest('[data-selecao]')), 'nenhuma lixeira fora da barra (linha nem cartão)')
    assert.equal(t.$$('button[title="Remover"]').length, 0)
    for (const s of ['CANCELLED', 'Entregue', 'Extraviado']) assert.ok(t.caixa(s), `caixinha na frente de ${s}`)
    assert.equal(t.cartoes().length, 7, 'os cartões do celular')
    assert.ok(t.cartoes().every((c) => c.querySelector('input[data-selecionar]')), 'cada cartão com a caixinha')
    assert.equal(t.contador(), '7 regras · 0 selecionadas')
    assert.equal(t.xLimpar(), null, 'sem "×" sem marcadas')
    assert.ok(t.lixeira().disabled, 'lixeira desligada sem marcadas')
    assert.equal(t.lixeira().title, 'Excluir selecionadas')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, false)
    assert.ok(!/\bde \d+ regras\b/.test(texto(t.el)), 'o "N de M regras" virou o contador da peça')
    await t.clicar(t.chip('Shopee'))
    assert.equal(t.contador(), '3 regras · 0 selecionadas', 'chip Shopee: o total com o filtro')
    assert.equal(t.linhas().length, 3)
    await t.clicar(t.chip('Geral (sem plataforma)'))
    assert.equal(t.contador(), '1 regra · 0 selecionadas', '1: "regra" no singular')
    t.fechar()
  }

  // (b) + Incluir: branco, logo depois do Atualizar; abre o mesmo "Novo status"; criar as 2.
  // (i) Informar no mesmo lugar e com o mesmo texto (o Juntar repetidas saiu: M-793); a busca e o contador.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.deepEqual(t.barra(), ['Atualizar', 'Incluir', 'Informar'], 'a barra: + Incluir depois do Atualizar; o "novo status" e o "Juntar repetidas" (M-793) saíram')
    const inc = t.$('[data-acao="incluir"]')
    assert.equal(inc.className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da barra')
    assert.ok(inc.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(inc.disabled, false)
    assert.ok(!/novo status/i.test(texto(t.el)), 'sem "novo status"')
    await incluir(t, 'Shopee', 'TESTE-XYZ-1')
    await incluir(t, 'Shopee', 'TESTE-XYZ-2')
    const criadas = w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/logistica/status').map(([, , c]) => [c.plataforma, c.status_plataforma, c.monitoramento, c.abrir_chamado])
    assert.deepEqual(criadas, [['Shopee', 'TESTE-XYZ-1', false, false], ['Shopee', 'TESTE-XYZ-2', false, false]], 'o POST de hoje')
    assert.equal(t.contador(), '9 regras · 0 selecionadas')
    assert.ok(t.linha('TESTE-XYZ-1') && t.linha('TESTE-XYZ-2'))
    // a busca filtra como hoje (pelo Status Plataforma) e atualiza o contador
    await t.digitar(t.busca(), 'xyz')
    assert.equal(t.contador(), '2 regras · 0 selecionadas')
    assert.deepEqual(t.linhas().map((tr) => texto(tr.children[2])).sort(), ['TESTE-XYZ-1', 'TESTE-XYZ-2'])
    await t.digitar(t.busca(), '')
    assert.equal(t.contador(), '9 regras · 0 selecionadas')
    t.fechar()
  }

  // (c) editar uma célula grava; a Plataforma abre a lista dela (como hoje — não há lápis).
  // (g) a caixinha não abre nem edita.
  {
    const w = mundo({ user: ADMIN })
    w.regras.push(regra('x1', 'Shopee', 'TESTE-XYZ-1'))
    const t = await montar(w)
    const tr = t.linha('TESTE-XYZ-1')
    // a Mensagem Bling (a 10ª coluna) vira campo ao clicar; sai do campo e grava
    await t.clicar(tr.children[9])
    const campo = t.linha('TESTE-XYZ-1').children[9].querySelector('textarea')
    assert.ok(campo, 'a célula virou campo')
    await t.digitar(campo, 'teste da célula')
    campo.dispatchEvent(new window.Event('blur'))
    await esperar()
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PATCH').map(([, u, c]) => [u, c]), [['/api/logistica/status/x1', { mensagem_bling: 'teste da célula' }]], 'gravou')
    assert.equal(texto(t.linha('TESTE-XYZ-1').children[9]), 'teste da célula')
    // a Plataforma: abre a lista da célula
    await t.clicar(t.linha('TESTE-XYZ-1').children[1])
    const lista = t.linha('TESTE-XYZ-1').children[1].querySelector('select')
    assert.ok(lista, 'a Plataforma abre a lista dela')
    lista.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await esperar()
    assert.equal(t.linha('TESTE-XYZ-1').children[1].querySelector('select'), null)
    // o Status Plataforma: abre o campo dela
    await t.clicar(t.linha('TESTE-XYZ-1').children[2])
    assert.ok(t.linha('TESTE-XYZ-1').children[2].querySelector('input'), 'o Status Plataforma abre o campo dele')
    t.linha('TESTE-XYZ-1').children[2].querySelector('input').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await esperar()
    // (g) a caixinha e a célula dela só marcam
    const patches = w.chamadas.filter(([m]) => m === 'PATCH').length
    await t.clicar(t.linha('TESTE-XYZ-1').children[0])
    assert.deepEqual(t.marcados(), [], 'clicar em volta da caixinha não marca nem edita')
    await t.clicar(t.caixa('TESTE-XYZ-1'))
    assert.deepEqual(t.marcados(), ['TESTE-XYZ-1'])
    assert.equal(t.linha('TESTE-XYZ-1').querySelector('select, textarea, input:not([type="checkbox"]):not([type="file"])'), null, 'nenhuma célula virou campo')
    assert.equal(w.chamadas.filter(([m]) => m === 'PATCH').length, patches, 'nada gravado')
    assert.ok(![...document.querySelectorAll('h2')].some((h) => texto(h) === 'Novo status'), 'nada abriu')
    // a caixinha do cartão (celular) marca a mesma regra
    assert.equal(t.cartao('TESTE-XYZ-1').querySelector('input[data-selecionar]').checked, true)
    await t.clicar(t.cartao('TESTE-XYZ-1').querySelector('input[data-selecionar]'))
    assert.deepEqual(t.marcados(), [], 'desmarcou pelo cartão')
    t.fechar()
  }

  // (d) marcar: "1 selecionada" e ×; o chip, a busca, a Plataforma, a aba e o Atualizar limpam.
  {
    const w = mundo({ user: ADMIN })
    w.regras.push(regra('x1', 'Shopee', 'TESTE-XYZ-1'), regra('x2', 'Shopee', 'TESTE-XYZ-2'))
    const t = await montar(w)
    await marcar(t, 'TESTE-XYZ-1')
    assert.equal(t.contador(), '9 regras · 1 selecionada')
    assert.ok(t.xLimpar(), 'o ×')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar(t.chip('Shopee'))
    assert.equal(t.contador(), '5 regras · 0 selecionadas', 'trocar o chip limpa')
    await marcar(t, 'TESTE-XYZ-1')
    await t.clicar(t.chip('Shopee')) // de novo: tira o filtro
    assert.equal(t.contador(), '9 regras · 0 selecionadas')
    await marcar(t, 'TESTE-XYZ-1')
    await t.digitar(t.busca(), 'TESTE')
    assert.equal(t.contador(), '2 regras · 0 selecionadas', 'a busca limpa')
    await marcar(t, 'TESTE-XYZ-1')
    await t.digitar(t.busca(), '')
    assert.equal(t.contador(), '9 regras · 0 selecionadas')
    await marcar(t, 'TESTE-XYZ-1')
    await t.escolher(t.filtroPlataforma(), 'shopee')
    assert.equal(t.contador(), '5 regras · 0 selecionadas', 'a Plataforma limpa')
    await t.clicar(t.$$('button').find((b) => texto(b) === 'limpar'))
    await marcar(t, 'TESTE-XYZ-1', 'TESTE-XYZ-2')
    assert.equal(t.contador(), '9 regras · 2 selecionadas')
    await t.clicar(t.xLimpar())
    assert.equal(t.contador(), '9 regras · 0 selecionadas', 'o × limpa')
    await marcar(t, 'TESTE-XYZ-1')
    const atualizar = t.$$('button').find((b) => texto(b) === 'Atualizar')
    const leituras = w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/logistica/status').length
    await t.clicar(atualizar)
    assert.equal(w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/logistica/status').length, leituras + 1, 'releu')
    assert.equal(t.contador(), '9 regras · 0 selecionadas', 'o Atualizar limpa')
    await marcar(t, 'TESTE-XYZ-1')
    await t.clicar(t.$$('button').find((b) => /^ML\b/.test(texto(b)) && b.classList.contains('border-b-2'))) // M-766: a aba tem o Nome do cadastro
    await t.clicar(t.$$('button').find((b) => texto(b) === 'Status'))
    assert.equal(t.contador(), '9 regras · 0 selecionadas', 'trocar de aba limpa')
    // Selecionar todos: as visíveis (com o chip Shopee, só as 5) e o × logo depois
    await t.clicar(t.chip('Shopee'))
    await t.clicar(t.$('[data-acao="selecionar-todos"]'))
    assert.equal(t.contador(), '5 regras · 5 selecionadas')
    await t.clicar(t.xLimpar())
    assert.equal(t.contador(), '5 regras · 0 selecionadas')
    assert.equal(lotes(w).length, 0, 'nada foi ao servidor')
    t.fechar()
  }

  // (e) a janela e o resultado: 2 marcadas, a XYZ-2 recusada pelo servidor e segue marcada.
  // (f) volta ao total; a regra removida em outra aba é recusada e some na releitura.
  {
    const w = mundo({ user: ADMIN })
    w.regras.push(regra('x1', 'Shopee', 'TESTE-XYZ-1'), regra('x2', 'Shopee', 'TESTE-XYZ-2'))
    const t = await montar(w)
    await marcar(t, 'TESTE-XYZ-1', 'TESTE-XYZ-2')
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), '2 regras serão removidas:')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), ['Shopee · TESTE-XYZ-1', 'Shopee · TESTE-XYZ-2'])
    assert.equal(texto(naJanela('[data-texto="pergunta"]')), 'Remover estes status?')
    assert.ok(!/em uso/i.test(texto(janela())), 'sem "em uso": a remoção de hoje não confere uso')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null, 'sem "Conferindo…"')
    const botao = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(botao), 'Remover')
    assert.equal(botao.disabled, false, 'Remover liga logo (sem detalhe por regra)')
    assert.ok(!w.chamadas.some(([, , c]) => c?.so_conferir), 'o "só conferir" nunca é pedido')
    // Cancelar não muda nada
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(t.contador(), '9 regras · 2 selecionadas')
    assert.equal(lotes(w).length, 0)
    // Remover: a XYZ-2 cai no meio no servidor
    w.falharNoMeio.add('x2')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(janela(), null, 'a janela fechou')
    assert.deepEqual(w.lotes, [{ ids: ['x1', 'x2'], confirmados: [], vistos: {} }], 'só as marcadas, nada confirmado')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 removida; 1 recusada:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(texto), [`Shopee · TESTE-XYZ-2: ${FALHA}`])
    assert.equal(t.linha('TESTE-XYZ-1'), undefined, 'a XYZ-1 saiu da lista')
    assert.deepEqual(t.marcados(), ['TESTE-XYZ-2'], 'a recusada segue marcada')
    assert.equal(t.contador(), '8 regras · 1 selecionada')
    // 1 marcada: o singular; agora passa
    w.falharNoMeio.clear()
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), '1 regra será removida:')
    assert.equal(texto(naJanela('[data-texto="pergunta"]')), 'Remover este status?')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 removida.')
    assert.equal(t.contador(), '7 regras · 0 selecionadas', '(f) volta ao total de antes')
    // A regra removida "em outra aba": recusada com o motivo; a releitura a tira da tela.
    w.regras.push(regra('x3', 'Shopee', 'TESTE-XYZ-3'))
    await t.clicar(t.$$('button').find((b) => texto(b) === 'Atualizar'))
    await marcar(t, 'TESTE-XYZ-3')
    w.regras = w.regras.filter((r) => r.id !== 'x3')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 removidas; 1 recusada:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(texto), [`Shopee · TESTE-XYZ-3: ${NAO_ENCONTRADA}`])
    assert.equal(t.linha('TESTE-XYZ-3'), undefined, 'a releitura tirou a regra que já tinha saído')
    assert.equal(t.contador(), '7 regras · 0 selecionadas')
    // o × do resultado fecha o aviso
    await t.clicar(t.$('[data-acao="fechar-resultado"]'))
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    t.fechar()
  }

  // O contrato da peça: a janela fecha se a seleção perde uma regra; erro da rota inteira = todas
  // recusadas, marcadas e na lista.
  {
    const w = mundo({ user: ADMIN })
    w.regras.push(regra('x1', 'Shopee', 'TESTE-XYZ-1'), regra('x2', 'Shopee', 'TESTE-XYZ-2'))
    const t = await montar(w)
    await marcar(t, 'TESTE-XYZ-1', 'TESTE-XYZ-2')
    await t.clicar(t.lixeira())
    assert.ok(janela())
    await t.digitar(t.busca(), 'XYZ-1')
    assert.equal(janela(), null, 'a busca limpou a seleção e a janela fechou')
    assert.equal(lotes(w).length, 0, 'nada foi ao servidor')
    await t.digitar(t.busca(), '')
    await marcar(t, 'TESTE-XYZ-1', 'TESTE-XYZ-2')
    w.quebrar = true
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 removidas; 2 recusadas:')
    assert.deepEqual(t.marcados().sort(), ['TESTE-XYZ-1', 'TESTE-XYZ-2'], 'seguem marcadas')
    assert.equal(t.contador(), '9 regras · 2 selecionadas')
    t.fechar()
  }

  // (h) sem logistica:edit: + Incluir, caixinhas, Selecionar todos e lixeira desligados com a dica;
  //     sem o Informar (como hoje); o servidor recusa.
  {
    const w = mundo({ user: SO_VE })
    const t = await montar(w)
    assert.equal(t.linhas().length, 7, 'vê as regras')
    const inc = t.$('[data-acao="incluir"]')
    assert.ok(inc.disabled, '+ Incluir desligado')
    assert.equal(inc.title, DICA)
    assert.deepEqual(t.barra(), ['Atualizar', 'Incluir'], 'o Informar não aparece para ele (como hoje)')
    assert.ok(t.linhas().every((tr) => tr.querySelector('input[data-selecionar]').disabled), 'caixinhas desligadas')
    assert.equal(t.linha('CANCELLED').querySelector('[data-caixa-selecao]').title, DICA)
    assert.ok(t.cartoes().every((c) => c.querySelector('input[data-selecionar]').disabled))
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    assert.ok(t.lixeira().disabled)
    assert.equal(t.lixeira().title, DICA)
    await t.clicar(t.caixa('CANCELLED'))
    assert.equal(t.contador(), '7 regras · 0 selecionadas', 'não marca')
    await assert.rejects(w.api('/api/logistica/status/excluir-varios', { method: 'POST', body: { ids: ['r1'] } }), (e) => e.statusCode === 403, 'o servidor recusa')
    assert.equal(w.regras.length, 7)
    t.fechar()
  }
  // quem edita sem ser administrador: inclui e remove (a permissão de hoje é logistica:edit)
  {
    const w = mundo({ user: EDITA })
    const t = await montar(w)
    assert.deepEqual(t.barra(), ['Atualizar', 'Incluir'], 'sem o Informar (só admin, como hoje)')
    await incluir(t, 'Shopee', 'TESTE-XYZ-1')
    assert.equal(t.contador(), '8 regras · 0 selecionadas')
    await marcar(t, 'TESTE-XYZ-1')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 removida.')
    assert.equal(t.contador(), '7 regras · 0 selecionadas')
    assert.equal(w.regras.length, 7)
    t.fechar()
  }

  // ---------------------------------------------------------------- M-793
  assert.doesNotMatch(fontePagina, /Juntar repetidas|status\/repetidas|status\/juntar|juntarModal|\bCombine\b/, 'o botão, a janela, o código e o ícone do Juntar saíram')
  // Incluir uma regra igual a outra: a resposta é a que ficou (r4), a tela relê e avisa.
  {
    const w = mundo({ user: ADMIN })
    const AVISO = 'Situação Em andamento acrescentada na regra existente (Mercado Livre · Pago | Enviado)'
    w.aoIncluir = () => {
      const r4 = w.regras.find((x) => x.id === 'r4')
      r4.status_atual = 'Em aberto; Em andamento'
      return { ...structuredClone(r4), removidas: ['nova-que-saiu'], avisos: [AVISO] }
    }
    const t = await montar(w)
    await incluir(t, 'Mercado Livre', 'Pago | Enviado')
    await esperar()
    const post = w.chamadas.findIndex(([m, u]) => m === 'POST' && u === '/api/logistica/status')
    assert.ok(w.chamadas.slice(post + 1).some(([m, u]) => m === 'GET' && u === '/api/logistica/status'), 'relê a lista depois de gravar')
    assert.equal(t.contador(), '7 regras · 0 selecionadas', 'nenhuma linha a mais: juntou na r4')
    assert.ok(![...document.querySelectorAll('h2')].some((h) => texto(h) === 'Novo status'), 'o "Novo status" fechou')
    assert.deepEqual(w.toasts, [['Regra gravada', AVISO]], 'mostra o aviso do servidor')
    t.fechar()
  }
  // Incluir uma regra que contradiz outra: 409 com a frase do servidor dentro do "Novo status".
  {
    const w = mundo({ user: ADMIN })
    const FRASE = 'Já existe regra para Mercado Livre · Pago | Enviado · Situação Em aberto que faz outra coisa. Ajuste a existente.'
    const recusa409 = () => Object.assign(new Error('409'), { statusCode: 409, data: { detail: { code: 'logistica_status_contradiz', message: FRASE, id: 'r4' } } })
    w.aoIncluir = () => { throw recusa409() }
    const t = await montar(w)
    await incluir(t, 'Mercado Livre', 'Pago | Enviado')
    await esperar()
    const modal = [...document.querySelectorAll('h2')].find((h) => texto(h) === 'Novo status')?.closest('.fixed')
    assert.ok(modal, 'o "Novo status" continua aberto')
    assert.equal(texto(modal.querySelector('[data-erro-nova-regra]')), FRASE, 'a frase do servidor, não o código')
    assert.equal(t.contador(), '7 regras · 0 selecionadas')
    // A edição da célula recusada: a frase aparece na aba e a regra fica como estava.
    w.aoEditar = () => { throw recusa409() }
    await t.clicar([...modal.querySelectorAll('button')].find((b) => texto(b) === 'Cancelar'))
    const tr = t.linha('CANCELLED')
    await t.clicar(tr.children[9])
    const campo = t.linha('CANCELLED').children[9].querySelector('textarea')
    await t.digitar(campo, 'outra coisa')
    campo.dispatchEvent(new window.Event('blur'))
    await esperar()
    assert.ok(texto(t.el).includes(`erro: ${FRASE}`), 'a frase do 409 na aba')
    assert.ok(!texto(t.el).includes('logistica_status_contradiz'), 'sem o código')
    assert.ok(!texto(t.linha('CANCELLED')).includes('outra coisa'), 'o texto recusado não fica na linha (nada gravou)')
    // A caixinha recusada (Monitoramento) volta desmarcada: a linha é redesenhada com o gravado.
    const monit = () => t.linha('SHIPPED').querySelector('input[type="checkbox"]:not([data-selecionar])')
    assert.equal(monit().checked, false)
    monit().click()
    await esperar()
    assert.equal(monit().checked, false, 'a caixinha não fica marcada sem ter gravado')
    assert.equal(w.regras.find((x) => x.id === 'r2').monitoramento, false)
    t.fechar()
  }
  // Editar e juntar em OUTRA regra (a mais antiga ficou): a linha editada sai na hora — nem por um
  // instante a mesma regra aparece duas vezes — e o aviso aparece.
  {
    const w = mundo({ user: ADMIN })
    const AVISO = 'Já havia regra igual (Shopee · CANCELLED): ficou só a existente.'
    w.aoEditar = (r) => {
      const r1 = w.regras.find((x) => x.id === 'r1')
      w.regras = w.regras.filter((x) => x.id !== r.id)
      return { ...structuredClone(r1), removidas: [r.id], avisos: [AVISO] }
    }
    const t = await montar(w)
    const ids = () => [...t.el.querySelectorAll('table tbody tr input[data-selecionar]')].map((x) => x.getAttribute('aria-label'))
    let noMeio = null
    w.aoLer = () => { noMeio = ids() }
    const monit = t.linha('SHIPPED').querySelector('input[type="checkbox"]:not([data-selecionar])')
    monit.click()
    await esperar()
    assert.ok(noMeio, 'releu a lista')
    assert.equal(noMeio.length, 6, 'antes da releitura: a editada já saiu')
    assert.equal(new Set(noMeio).size, noMeio.length, 'sem linha repetida')
    assert.equal(t.contador(), '6 regras · 0 selecionadas')
    assert.ok(!t.linha('SHIPPED'))
    assert.deepEqual(w.toasts, [['Regra gravada', AVISO]])
    t.fechar()
  }

  console.log('ok — logistica-status-selecao-m560')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
