// Run from apps/web: node tests/store-info-restricao-m676.cjs
// M-676 (Harry 09/12/2026): Cadastros › Contas — a Restrição numa janela só. A página de verdade
// (pages/store-info.vue) com o topo de Cadastros de verdade e um DUBLÊ do servidor (as contas na
// memória; o PATCH grava o que vier, como o servidor). Só dados FALSOS, nenhuma rede; os cliques de
// verdade rodam num DOM do jsdom. Os testes do pedido:
//  (a) a célula da Restrição em texto simples 12px, sem botão colorido: "RS · Celular, Eletro ·
//      6 exceções" (ml / atlas), "RJ · Celular, Eletro · 1 exceção" (shopee / injox), a parte vazia
//      sai ("RS · 6 exceções", "RS · Celular") e nada marcado = "—";
//  (b) a coluna Exceções saiu do cabeçalho, das células e do menu Layout (a Restrição fica);
//  (c) clicar no texto abre UMA janela: "Restrição — ml / atlas", o X no canto, o texto de ajuda e
//      os 3 blocos na ordem — CENTRO DE CUSTO (Celular, Eletro, Mala), ESTADOS (27 UFs com "Marcar
//      todas · Limpar" no alto) e EXCEÇÕES (a lista com "Excluir", o seletor dos 3 tipos, o campo e
//      "Incluir"); o padrão visual (16px/600, 11px/700 cinza maiúsculas, caixinhas 16px e Incluir
//      28px na cor do tema);
//  (d) marcar Mala manda o PATCH de restricao_centros ['celular','eletro','mala']; desmarcar todos
//      manda null;
//  (e) marcar/desmarcar UF, "Marcar todas · Limpar", incluir e excluir exceção mandam o PATCH de hoje
//      (uf_restrictions e excecoes);
//  (f) o X e o clique fora fecham; quem não é administrador vê o texto e não abre nada.
const assert = require('node:assert/strict')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
// Document e ShadowRoot: o v-model dos campos da janela confere o foco ao redesenhar.
for (const nome of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const REL = 'pages/store-info.vue'
const FONTE = ler(REL)
const { descriptor, errors } = parse(FONTE, { filename: REL })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'store-m676' })
const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'store-m676', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])

// ═══════════════════════════════════════════════ os módulos (a peça de verdade)
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// O menu do Layout ▾ desenhado aberto, no lugar (popover-root, popover-content…).
const reka = new Proxy({}, { get: (_, nome) => ({ inheritAttrs: false, setup: (_p, { slots }) => () => Vue.h(nome.replace(/[A-Z]/g, (l, i) => (i ? '-' : '') + l.toLowerCase()), slots.default?.()) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome === '~/lib/menuCelula') return { vMenuCelula: {} }
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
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
const conta = (id, platform, extra = {}) => ({
  id, platform, account_name: id, user_id: null, departments: ['celular'], has_password: false, has_pricing: true, has_integration: false,
  integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id: null,
  nf_impressao_id: null, nf_impressao_extra_ids: [], etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null,
  uf_restrictions: null, excecoes: null, restricao_centros: null, commercial_team: 1, flex_tag: null, cpf_name: null, server: null, cnpj: null,
  email: null, phone: null, shipping_address: null, return_address: null, observation: null, bling_store_id: null, upseseller: null,
  archived_at: null, sort_order: 0, ...extra,
})
const PALAVRAS = ['mala', 'airfryer', 'balança', 'fritadeira', 'slush', 'chaleira']
const BASE = () => [
  // Os 2 exemplos do pedido (depois da carga inicial do servidor).
  conta('atlas', 'ml', { uf_restrictions: ['RS'], restricao_centros: ['celular', 'eletro'], excecoes: PALAVRAS.map((p) => ({ tipo: 'palavra', termos: [p] })) }),
  conta('injox', 'shopee', { uf_restrictions: ['RJ'], restricao_centros: ['eletro', 'celular'], excecoes: [{ tipo: 'valor', valor: 1500 }] }),
  // A parte vazia sai; nada marcado = "—".
  conta('so-uf', 'ml', { uf_restrictions: ['RS'], excecoes: PALAVRAS.map((p) => ({ tipo: 'palavra', termos: [p] })) }),
  conta('sem-exc', 'ml', { uf_restrictions: ['RS'], restricao_centros: ['celular'], excecoes: [] }),
  conta('livre', 'shopee'),
]

function dubleApi() {
  const banco = BASE()
  const calls = []
  // O corpo vai como JSON, como no $fetch (as regras de antes chegam como objetos reativos da tela).
  const json = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)))
  const api = async (url, options = {}) => {
    const metodo = options.method ?? 'GET'
    const corpo = json(options.body)
    calls.push([metodo, url, corpo])
    if (metodo === 'PATCH') {
      const c = banco.find((x) => url === `/api/pricing/store-info/${x.id}`)
      return json(Object.assign(c, corpo))
    }
    if (url.startsWith('/api/pricing/store-info')) {
      const arquivadas = url.includes('archived=true')
      return structuredClone(banco.filter((c) => !!c.archived_at === arquivadas))
    }
    if (url === '/api/produto-cadastros/listas') return { tags_envio: ['.sp'] }
    return []
  }
  return { api, banco, calls }
}

// ═══════════════════════════════════════════════ a página no jsdom
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}

async function montar({ admin = true } = {}) {
  const { api, banco, calls } = dubleApi()
  const armazenado = new Map()
  const localStorage = { getItem: (k) => (armazenado.has(k) ? armazenado.get(k) : null), setItem: (k, v) => { armazenado.set(k, String(v)) }, removeItem: (k) => { armazenado.delete(k) } }
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', status: 'active', permissions: { lojas_info: { view: true } } } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth,
    useApi: () => ({ api }),
    confirm: () => true, navigator: { clipboard: { writeText: async () => {} } }, localStorage,
  }
  const requireMock = (nome) => {
    if (nome === '~/composables/useOrdemColunas') return pecaDaOrdem({ onMounted: Vue.onMounted, localStorage })
    return requerer(nome)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, mod, mod.exports, ...Object.values(globals))
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
  const comp = { ...mod.exports.default, render: t.exports.render }

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  registrarTopo(app, { user: auth.user, rota: '/store-info' })
  // O <Button> da página. Registrado aqui, ele também pega o `<component :is="'button'">` da célula
  // (no Nuxt não: os componentes não são globais e o 'button' é o nativo); por isso passa TODOS os
  // atributos adiante, para a célula sair como no navegador (classe, título, data-*).
  app.component('Button', { inheritAttrs: false, setup: (_p, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs }, slots.default?.()) })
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
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const texto = (no) => no.textContent.replace(/\s+/g, ' ').trim()
  const celula = (id) => $(`#store-row-${id} [data-restricao-celula]`)
  const janelas = () => [...document.querySelectorAll('[data-janela="restricao"]')]
  const janela = () => janelas()[0] || null
  const bloco = (nome) => janela().querySelector(`[data-bloco="${nome}"]`)
  const patches = () => calls.filter(([m]) => m === 'PATCH')
  const ultimoPatch = () => patches().at(-1)
  const digitar = async (campo, valor) => {
    campo.value = valor
    campo.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  const escolher = async (sel, valor) => {
    sel.value = valor
    sel.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  return {
    el, $, $$, clicar, texto, celula, janelas, janela, bloco, patches, ultimoPatch, digitar, escolher, banco, calls,
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ─────────────── o código: a coluna Exceções e a janela antiga saíram
  {
    const lista = FONTE.slice(FONTE.indexOf('const COLUNAS'), FONTE.indexOf(']\n', FONTE.indexOf('const COLUNAS')))
    assert.doesNotMatch(lista, /chave: 'excecoes'/, 'a Exceções saiu da lista de colunas')
    assert.match(lista, /\{ chave: 'uf_restrictions', rotulo: 'Restrição'/, 'a Restrição fica')
    assert.doesNotMatch(FONTE, /openExcRow|toggleExcPopover|openUfRow|toggleUfPopover/, 'as duas janelas de antes saíram')
    assert.doesNotMatch(FONTE, /vis\('excecoes'\)|c\.chave === 'excecoes'|case 'excecoes'/, 'nem célula, nem cartão, nem filtro da Exceções')
    assert.doesNotMatch(FONTE, /sem regra cadastrada a Restrição não barra nada/, 'o texto antigo saiu')
  }

  // ─────────────── (a), (b): a célula e as colunas
  {
    const t = await montar()
    assert.equal(t.texto(t.celula('atlas')), 'RS · Celular, Eletro · 6 exceções', 'ml / atlas')
    assert.equal(t.texto(t.celula('injox')), 'RJ · Celular, Eletro · 1 exceção', 'shopee / injox (os centros na ordem dos rótulos)')
    assert.equal(t.texto(t.celula('so-uf')), 'RS · 6 exceções', 'sem centro de custo')
    assert.equal(t.texto(t.celula('sem-exc')), 'RS · Celular', 'sem exceção')
    assert.equal(t.texto(t.celula('livre')), '—', 'sem restrição')
    // Texto simples: um botão sem cor, sem borda e sem a letra pequena do selo de antes.
    for (const id of ['atlas', 'livre']) {
      const c = t.celula(id)
      assert.equal(c.tagName, 'BUTTON', 'quem edita clica no texto')
      assert.doesNotMatch(c.className, /\bbg-|\bborder\b|border-|rounded|text-\[10px\]|font-semibold|text-blue|text-amber/, `${id}: sem botão colorido`)
    }
    assert.match(t.celula('livre').className, /text-muted-foreground/, 'o "—" cinza, como nas outras células')
    // 12px: a célula do corpo da .tabela-padrao (o botão herda a letra).
    assert.ok(t.celula('atlas').closest('table.tabela-padrao'), 'na tabela do padrão (12px)')
    assert.equal(t.celula('atlas').closest('td').querySelectorAll('*').length, 1, 'só o texto na célula')

    // A coluna Exceções saiu do cabeçalho, das linhas e do menu Layout; a Restrição é a última.
    const ths = t.$$('thead th').map((th) => t.texto(th))
    assert.ok(!ths.includes('Exceções'), 'sem o título Exceções')
    assert.equal(ths.at(-1), 'Restrição')
    assert.equal(ths.length, 25, '24 colunas + a da caixinha (M-996: sem o Bling ID)')
    assert.equal(t.$('#store-row-atlas').querySelectorAll('td').length, 25, 'uma célula por coluna')
    const itens = t.$$('popover-content [data-layout-item]').map((n) => n.dataset.layoutItem)
    assert.ok(itens.length > 0, 'o menu Layout está desenhado')
    assert.ok(!itens.includes('excecoes'), 'sem Exceções no Layout')
    assert.equal(itens.at(-1), 'uf_restrictions')
    assert.equal(t.texto(t.$('[data-layout-item="uf_restrictions"]')).replace(/\s*Filtrar$/, ''), 'Restrição')
    assert.equal(t.$('[data-layout-filtrar="excecoes"]'), null)
    // O cartão do celular: a Restrição com o texto da célula e as exceções; sem o item Exceções.
    const cartao = t.$('[data-cartao="atlas"]')
    assert.ok(cartao, 'o cartão da atlas')
    const dts = [...cartao.querySelectorAll('dt')].map((n) => t.texto(n))
    assert.ok(dts.includes('Restrição') && !dts.includes('Exceções') && !dts.includes('Restrições de UF'))
    assert.match(t.texto(cartao), /RS · Celular, Eletro · 6 exceções/)
    assert.match(t.texto(cartao), /Exceção: nome contém mala/)
    t.fechar()
  }

  // ─────────────── (c) a janela
  {
    const t = await montar()
    assert.equal(t.janelas().length, 0, 'fechada até clicar')
    await t.clicar(t.celula('atlas'))
    assert.equal(t.janelas().length, 1, 'UMA janela')
    const j = t.janela()
    assert.doesNotMatch(t.texto(t.el), /UF — ml|Exceções — ml/, 'sem as janelas de antes')
    assert.equal(j.getAttribute('role'), 'dialog')
    // O título (16px/600) e o X no canto superior direito (na mesma linha, depois do título).
    const titulo = j.querySelector('[data-restricao-titulo]')
    assert.equal(t.texto(titulo), 'Restrição — ml / atlas')
    assert.match(titulo.className, /\btext-\[16px\]/)
    assert.match(titulo.className, /\bfont-semibold\b/)
    const x = j.querySelector('[data-acao="fechar-restricao"]')
    assert.equal(x.getAttribute('aria-label'), 'Fechar')
    assert.ok(x.querySelector('[data-icone="X"]'), 'o X')
    assert.equal(x.parentElement, titulo.parentElement, 'o X na linha do título')
    assert.equal(titulo.parentElement.lastElementChild, x, 'o X à direita')
    assert.match(titulo.parentElement.className, /\bjustify-between\b/)
    assert.equal(titulo.parentElement, j.firstElementChild, 'no alto da janela')
    // O texto de ajuda, no alto (antes dos blocos).
    const ajuda = j.querySelector('[data-restricao-ajuda]')
    assert.equal(t.texto(ajuda), 'Pedido para um estado marcado, com produto de um centro de custo marcado, é barrado e vai para Aguardando Cancelamento. Só passa se casar com uma exceção.')
    assert.equal(titulo.parentElement.nextElementSibling, ajuda, 'logo abaixo do título')
    // Os 3 blocos, nesta ordem, com o título 11px/700 cinza em maiúsculas.
    const blocos = [...j.querySelectorAll('[data-bloco]')]
    assert.deepEqual(blocos.map((b) => b.dataset.bloco), ['centros', 'estados', 'excecoes'])
    assert.deepEqual(blocos.map((b) => t.texto(b.querySelector('h3'))), ['Centro de custo', 'Estados', 'Exceções'])
    for (const b of blocos) {
      const c = b.querySelector('h3').className
      for (const cls of ['text-[11px]', 'font-bold', 'uppercase', 'text-muted-foreground']) assert.ok(c.split(/\s+/).includes(cls), `${b.dataset.bloco}: ${cls}`)
    }
    assert.ok(ajuda.compareDocumentPosition(blocos[0]) & window.Node.DOCUMENT_POSITION_FOLLOWING, 'a ajuda antes dos blocos')
    // As opções 12px (a janela em text-xs) e as caixinhas 16px na cor do tema.
    assert.match(j.className, /\btext-xs\b/)
    const caixas = [...j.querySelectorAll('input[type="checkbox"]')]
    assert.equal(caixas.length, 3 + 27)
    assert.ok(caixas.every((c) => /\bsize-4\b/.test(c.className) && /\baccent-primary\b/.test(c.className)), 'caixinhas 16px na cor do tema')

    // a) CENTRO DE CUSTO: Celular, Eletro, Mala (A–Z), com o que a conta tem marcado.
    const centros = [...t.bloco('centros').querySelectorAll('label')]
    assert.deepEqual(centros.map((l) => t.texto(l)), ['Celular', 'Eletro', 'Mala'])
    assert.deepEqual(centros.map((l) => l.querySelector('input').checked), [true, true, false])
    // b) ESTADOS: "Marcar todas · Limpar" no alto e as 27 UFs; só RS marcada.
    const est = t.bloco('estados')
    const acoes = est.querySelector('[data-acao="ufs-marcar-todas"]').parentElement
    // (o espaço em volta do "·" é o gap da linha, como no Layout)
    assert.deepEqual([...acoes.children].map((n) => t.texto(n)), ['Marcar todas', '·', 'Limpar'])
    assert.deepEqual([...acoes.querySelectorAll('button')].map((b) => b.className), ['text-primary hover:underline', 'text-primary hover:underline'], 'na cor do tema')
    const ufs = [...est.querySelectorAll('input[data-uf]')]
    assert.equal(ufs.length, 27)
    assert.deepEqual(ufs.map((c) => c.dataset.uf), ['AC', 'AL', 'AM', 'AP', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MG', 'MS', 'MT', 'PA', 'PB', 'PE', 'PI', 'PR', 'RJ', 'RN', 'RO', 'RR', 'RS', 'SC', 'SE', 'SP', 'TO'])
    assert.deepEqual(ufs.filter((c) => c.checked).map((c) => c.dataset.uf), ['RS'])
    assert.ok(acoes.compareDocumentPosition(ufs[0]) & window.Node.DOCUMENT_POSITION_FOLLOWING, '"Marcar todas · Limpar" antes das UFs')
    // c) EXCEÇÕES: a lista (uma por linha, com Excluir) e, embaixo, o tipo, o campo e Incluir.
    const exc = t.bloco('excecoes')
    const regras = [...exc.querySelectorAll('[data-excecao]')]
    assert.deepEqual(regras.map((r) => t.texto(r.querySelector('span'))), PALAVRAS.map((p) => `nome contém ${p}`))
    assert.ok(regras.every((r) => t.texto(r.querySelector('button')) === 'Excluir'))
    const tipo = exc.querySelector('select')
    assert.deepEqual([...tipo.options].map((o) => [o.value, o.textContent.trim()]), [['palavra', 'Palavra no nome'], ['sku', 'SKU do item'], ['valor', 'Valor do pedido abaixo de']])
    assert.equal(tipo.value, 'palavra', 'começa no 1º tipo')
    const campo = exc.querySelector('[data-campo="valor-excecao"]')
    assert.ok(campo, 'o campo do valor')
    const incluir = exc.querySelector('[data-acao="incluir-excecao"]')
    assert.equal(t.texto(incluir), 'Incluir')
    for (const cls of ['h-7', 'bg-primary', 'text-primary-foreground']) assert.ok(incluir.className.split(/\s+/).includes(cls), `Incluir: ${cls} (28px na cor do tema)`)
    for (const n of [tipo, campo, incluir]) assert.ok(regras.at(-1).compareDocumentPosition(n) & window.Node.DOCUMENT_POSITION_FOLLOWING, 'embaixo da lista')
    assert.ok(tipo.compareDocumentPosition(campo) & window.Node.DOCUMENT_POSITION_FOLLOWING)
    assert.ok(campo.compareDocumentPosition(incluir) & window.Node.DOCUMENT_POSITION_FOLLOWING)
    assert.equal(t.patches().length, 0, 'abrir não grava')

    // ─────────────── (d) os centros de custo: marcar Mala; desmarcar todos = null
    await t.clicar(t.bloco('centros').querySelector('input[data-centro="mala"]'))
    assert.deepEqual(t.ultimoPatch(), ['PATCH', '/api/pricing/store-info/atlas', { restricao_centros: ['celular', 'eletro', 'mala'] }])
    assert.equal(t.texto(t.celula('atlas')), 'RS · Celular, Eletro, Mala · 6 exceções', 'a célula na hora')
    assert.equal(t.janelas().length, 1, 'a janela segue aberta')
    await t.clicar(t.bloco('centros').querySelector('input[data-centro="celular"]'))
    assert.deepEqual(t.ultimoPatch()[2], { restricao_centros: ['eletro', 'mala'] })
    await t.clicar(t.bloco('centros').querySelector('input[data-centro="eletro"]'))
    assert.deepEqual(t.ultimoPatch()[2], { restricao_centros: ['mala'] })
    await t.clicar(t.bloco('centros').querySelector('input[data-centro="mala"]'))
    assert.deepEqual(t.ultimoPatch(), ['PATCH', '/api/pricing/store-info/atlas', { restricao_centros: null }], 'nenhum marcado = null')
    assert.deepEqual([...t.bloco('centros').querySelectorAll('input')].map((c) => c.checked), [false, false, false])
    assert.equal(t.texto(t.celula('atlas')), 'RS · 6 exceções')
    // De volta: Celular e Eletro (a ordem dos rótulos, qualquer que seja a ordem do clique).
    await t.clicar(t.bloco('centros').querySelector('input[data-centro="eletro"]'))
    await t.clicar(t.bloco('centros').querySelector('input[data-centro="celular"]'))
    assert.deepEqual(t.ultimoPatch()[2], { restricao_centros: ['celular', 'eletro'] })

    // ─────────────── (e) os estados: o PATCH de hoje
    const uf = (sigla) => t.bloco('estados').querySelector(`input[data-uf="${sigla}"]`)
    await t.clicar(uf('SP'))
    assert.deepEqual(t.ultimoPatch(), ['PATCH', '/api/pricing/store-info/atlas', { uf_restrictions: ['RS', 'SP'] }])
    assert.equal(t.texto(t.celula('atlas')), 'RS, SP · Celular, Eletro · 6 exceções')
    await t.clicar(uf('SP'))
    assert.deepEqual(t.ultimoPatch()[2], { uf_restrictions: ['RS'] })
    await t.clicar('[data-acao="ufs-marcar-todas"]')
    assert.equal(t.ultimoPatch()[2].uf_restrictions.length, 27, 'Marcar todas: as 27')
    assert.ok([...t.bloco('estados').querySelectorAll('input[data-uf]')].every((c) => c.checked))
    await t.clicar('[data-acao="ufs-limpar"]')
    assert.deepEqual(t.ultimoPatch()[2], { uf_restrictions: null }, 'Limpar = null, como o "limpar tudo" de antes')
    assert.ok([...t.bloco('estados').querySelectorAll('input[data-uf]')].every((c) => !c.checked))
    assert.equal(t.janelas().length, 1, 'Limpar não fecha a janela')
    assert.equal(t.texto(t.celula('atlas')), 'Celular, Eletro · 6 exceções')
    await t.clicar(uf('RS'))
    assert.deepEqual(t.ultimoPatch()[2], { uf_restrictions: ['RS'] })

    // ─────────────── (e) as exceções: incluir (palavra, SKU, valor) e excluir — o PATCH de hoje
    const regrasAntes = structuredClone(t.banco.find((c) => c.id === 'atlas').excecoes)
    const campoExc = () => t.bloco('excecoes').querySelector('[data-campo="valor-excecao"]')
    await t.digitar(campoExc(), 'cafeteira, liquidificador')
    await t.clicar('[data-acao="incluir-excecao"]')
    assert.deepEqual(t.ultimoPatch(), ['PATCH', '/api/pricing/store-info/atlas', { excecoes: [...regrasAntes, { tipo: 'palavra', termos: ['cafeteira', 'liquidificador'] }] }])
    assert.equal(campoExc().value, '', 'o campo limpa')
    assert.equal(t.texto(t.celula('atlas')), 'RS · Celular, Eletro · 7 exceções')
    await t.escolher(t.bloco('excecoes').querySelector('select'), 'sku')
    await t.digitar(campoExc(), 'a001')
    await t.clicar('[data-acao="incluir-excecao"]')
    assert.deepEqual(t.ultimoPatch()[2].excecoes.at(-1), { tipo: 'sku', termos: ['a001'] })
    await t.escolher(t.bloco('excecoes').querySelector('select'), 'valor')
    await t.digitar(campoExc(), '1.500,00')
    await t.clicar('[data-acao="incluir-excecao"]')
    assert.deepEqual(t.ultimoPatch()[2].excecoes.at(-1), { tipo: 'valor', valor: 1500 }, 'valor como hoje')
    assert.equal(t.texto([...t.bloco('excecoes').querySelectorAll('[data-excecao] span')].at(-1)), 'valor abaixo de R$ 1.500,00')
    // Sem valor: não grava.
    const n = t.patches().length
    await t.clicar('[data-acao="incluir-excecao"]')
    assert.equal(t.patches().length, n, 'campo vazio não grava')
    // Excluir a 1ª.
    const antes = structuredClone(t.banco.find((c) => c.id === 'atlas').excecoes)
    await t.clicar(t.bloco('excecoes').querySelector('[data-excecao] [data-acao="excluir-excecao"]'))
    assert.deepEqual(t.ultimoPatch(), ['PATCH', '/api/pricing/store-info/atlas', { excecoes: antes.slice(1) }])
    assert.equal(t.texto(t.celula('atlas')), 'RS · Celular, Eletro · 8 exceções')
    // Excluir todas: null (como hoje).
    while (t.bloco('excecoes').querySelector('[data-excecao]')) {
      await t.clicar(t.bloco('excecoes').querySelector('[data-excecao] [data-acao="excluir-excecao"]'))
    }
    assert.deepEqual(t.ultimoPatch()[2], { excecoes: null })
    assert.equal(t.texto(t.celula('atlas')), 'RS · Celular, Eletro')
    assert.ok(t.patches().every(([, url]) => url === '/api/pricing/store-info/atlas'), 'só a conta da janela')

    // ─────────────── (f) o X e o clique fora fecham; outra conta abre a dela
    await t.clicar('[data-acao="fechar-restricao"]')
    assert.equal(t.janelas().length, 0, 'o X fecha')
    await t.clicar(t.celula('injox'))
    assert.equal(t.texto(t.janela().querySelector('[data-restricao-titulo]')), 'Restrição — shopee / injox')
    assert.deepEqual([...t.bloco('excecoes').querySelectorAll('[data-excecao] span')].map((s) => t.texto(s)), ['valor abaixo de R$ 1.500,00'])
    assert.deepEqual([...t.bloco('estados').querySelectorAll('input[data-uf]')].filter((c) => c.checked).map((c) => c.dataset.uf), ['RJ'])
    // Clicar dentro da janela não fecha; no fundo escuro, fecha.
    await t.clicar(t.janela().querySelector('[data-restricao-ajuda]'))
    assert.equal(t.janelas().length, 1, 'clicar dentro não fecha')
    const fundo = t.janela().parentElement
    await t.clicar(fundo)
    assert.equal(t.janelas().length, 0, 'o clique fora fecha')
    t.fechar()
  }

  // ─────────────── quem não é administrador: vê o texto, não abre nada
  {
    const t = await montar({ admin: false })
    const c = t.celula('atlas')
    assert.equal(c.tagName, 'SPAN', 'texto, sem botão')
    assert.equal(t.texto(c), 'RS · Celular, Eletro · 6 exceções')
    assert.equal(t.texto(t.celula('livre')), '—')
    c.click()
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
    assert.equal(t.janelas().length, 0, 'não abre a janela')
    assert.equal(t.patches().length, 0)
    t.fechar()
  }

  console.log('store-info-restricao-m676: célula "RS · Celular, Eletro · 6 exceções"/"—", sem a coluna Exceções, uma janela com os 3 blocos, os PATCHes de restricao_centros, uf_restrictions e excecoes; ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
