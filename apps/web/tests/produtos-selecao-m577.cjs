// Run from apps/web: node tests/produtos-selecao-m577.cjs
// M-577 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Operação › Produtos incluir
// e excluir "como Estoque › Produtos". A página de verdade (pages/produtos.vue), a peça de seleção
// de verdade (composables/useSelecaoLote.ts e components/SelecaoLote*.vue) e um DUBLÊ do servidor
// (os produtos na memória; a rota de lote faz em cada um o que o servidor faz: o que não existe e o
// que outra tabela segura são recusados com o motivo, o resto sai com os vínculos). Só dados
// FALSOS, nenhuma rede; os cliques de verdade rodam num DOM do jsdom. Os testes do pedido:
//  (a) "1.620 produtos · 0 selecionados"; muda com o filtro, a busca e o departamento;
//  (b) o "+ Incluir" só manda o POST /api/products de hoje (SKU, nome, custo, estoque, mínimo) e
//      relê a lista — nada mais (o que o servidor faz com ele: R2 do resumo da M-577);
//  (c) sem a coluna Ações nem "excluir N"/"Excluir N"; os 2 botões no painel da seta (mesma
//      função); a barra Atualizar | Incluir | Vincular | Sincronizar | Organizar | Importar do
//      Bling | Importar CSV; "+ Incluir" cria TESTE-P1 e TESTE-P2; contador +2;
//  (d) Selecionar todos: só o contador; o × limpa;
//  (e) TESTE-P1 marcado segue ao trocar a página, o filtro e a busca; trocar o departamento, ir a
//      Anúncios, o Atualizar e o Limpar limpam;
//  (f) TESTE-P1 marcado + TESTE-P2 achado pela busca: "2 selecionados" (P1 escondido); a lixeira:
//      a janela lista os 2 com "sem vínculos" e o aviso dos vínculos; Cancelar não apaga; Excluir
//      apaga só os 2, "2 excluídos"; o contador volta;
//  (g) TESTE-P3 que o servidor recusa (dependência) + TESTE-P4: P4 sai, P3 fica marcado com o
//      motivo; depois sai;
//  (h) 1.001 marcados: a janela avisa e o botão não liga; nada vai ao servidor (a rota recusa os
//      1.001: tests/test_produtos_excluir_varios_m577.py);
//  (i) quem edita mas não exclui: caixinhas, segmento (N), Sincronizar Selecionados e + Incluir
//      como hoje; a lixeira desligada com a dica; quem só vê: caixinhas desligadas, sem + Incluir;
//      quem só exclui: caixinhas e lixeira ligadas;
//  (k) SKU, nome e selos não abrem nada.
// E o contrato da peça: o "só conferir" vai à MESMA URL (bulk-delete) e só depois dele o Excluir
// liga; o Excluir manda só os ids da janela.
const assert = require('node:assert/strict')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { pretendToBeVisual: true })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { ler, transpile } = require('./topo-cadastros.cjs')

const REL = 'pages/produtos.vue'
const FONTE = ler(REL)
const PAGINA = (() => {
  const { descriptor, errors } = parse(FONTE, { filename: REL })
  assert.deepEqual(errors, [], REL)
  const compiled = compileScript(descriptor, { id: 'produtos-m577' })
  const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'produtos-m577', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
  assert.deepEqual(template.errors, [], REL)
  return { compiled, template }
})()

// ═══════════════════════════════════════════════ os módulos (a peça de verdade)
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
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
const AVISO = 'Os vínculos destes produtos com os anúncios também serão apagados e os anúncios deixam de receber estoque por eles.'
const NAO_ENCONTRADO = 'Produto não encontrado (já foi excluído?).'
const LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const DICA = 'Sem permissão para excluir produtos'
const dependencia = (sku) => `Produto '${sku}' possui dependências que impedem exclusão. Erro: (teste)`
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })

let ordem = 0
function produto(id, sku, name, dep, extra = {}) {
  return {
    id, user_id: 'u', sku, name, category: null, segment_id: null, segment_name: null, segment_path: null,
    cost_price: null, bling_cost_price: null, price: null, stock: 3, min_stock: 0, bling_product_id: null,
    integration_id: null, image_url: null, observation: null, observation2: null, observation3: null,
    last_imported_at: null, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
    links: [], dep, ordem: ++ordem, ...extra,
  }
}
const vinculo = (pid, n) => ({
  id: `${pid}-v${n}`, product_id: pid, integration_id: 'shopee-1', store_id: null, platform: 'shopee',
  external_id: `${pid}-anuncio-${n}`, variation_id: null, external_sku: null, listing_title: null,
  listing_type: null, stock: 3, price: null, last_sync_status: 'ok', last_sync_at: null, last_error: null,
})
// 1.620 no Celular (CEL0001 com 2 vínculos; um em cada 7 sem estoque) e 30 na Mala.
function BASE() {
  ordem = 0
  const b = []
  for (let i = 1; i <= 1650; i++) {
    const cel = i <= 1620
    const id = cel ? `cel-${i}` : `mala-${i}`
    b.push(produto(id, cel ? `CEL${String(i).padStart(4, '0')}` : `MALA${i}`, cel ? `Celular ${i}` : `Mala ${i}`, cel ? 'celular' : 'mala', {
      stock: i % 7 === 0 ? 0 : 3,
      links: i === 1 ? [vinculo(id, 1), vinculo(id, 2)] : [],
    }))
  }
  return b
}

function dubleApi(estado) {
  const { banco } = estado
  const calls = []
  const pode = (acao) => estado.admin || !!estado.perms[acao]
  const publico = (p) => { const { dep, ordem: _o, ...resto } = p; return structuredClone(resto) }
  const nome = (p) => `${p.sku} · ${p.name}`
  const api = async (url, options = {}) => {
    const metodo = options.method ?? 'GET'
    calls.push([metodo, url, options.body === undefined ? undefined : structuredClone(options.body)])
    if (metodo === 'GET' && url === '/api/products/departamentos') {
      const c = { celular: 0, mala: 0, eletro: 0, sem: 0 }
      for (const p of banco) c[p.dep]++
      return { produtos: c, anuncios: { celular: 0, mala: 0, eletro: 0, sem: 0 } }
    }
    if (metodo === 'GET' && url.startsWith('/api/products?')) {
      const q = new URLSearchParams(url.split('?')[1])
      const busca = (q.get('search') || '').toLowerCase()
      const lista = banco
        .filter((p) => p.dep === q.get('departamento'))
        .filter((p) => !busca || p.sku.toLowerCase().includes(busca) || p.name.toLowerCase().includes(busca))
        .filter((p) => q.get('zero_stock') !== 'true' || p.stock === 0)
        .sort((a, b) => b.ordem - a.ordem)
      const pagina = Number(q.get('page')), tam = Number(q.get('page_size'))
      return {
        items: lista.slice((pagina - 1) * tam, pagina * tam).map(publico), total: lista.length, page: pagina, page_size: tam,
        saude: { mortos: 0, sku_divergente: 0, erro: 0 },
      }
    }
    if (metodo === 'POST' && url === '/api/products') {
      if (!pode('edit')) throw erro(403, { code: 'forbidden', resource: 'produtos', action: 'edit' })
      // A janela não pede departamento: no dublê, o produto novo cai no Celular.
      const p = produto(`novo-${ordem + 1}`, options.body.sku, options.body.name, 'celular', { stock: options.body.stock, min_stock: options.body.min_stock })
      banco.push(p)
      return publico(p)
    }
    if (metodo === 'POST' && url === '/api/products/bulk-delete') {
      if (!pode('delete')) throw erro(403, { code: 'forbidden', resource: 'produtos', action: 'delete' })
      const { ids } = options.body
      if (options.body.so_conferir) {
        if (estado.travaConferir) await estado.travaConferir
        if (ids.length > 1000) return { detalhes: {}, recusados: ids.map((id) => ({ id, nome: id, motivo: LIMITE })) }
        const detalhes = {}, recusados = []
        for (const id of ids) {
          const p = banco.find((x) => x.id === id)
          if (!p) { recusados.push({ id, nome: id, motivo: NAO_ENCONTRADO }); continue }
          const n = p.links.length
          detalhes[id] = n ? (n === 1 ? '1 vínculo com anúncio' : `${n} vínculos com anúncios`) : 'sem vínculos'
        }
        return { detalhes, recusados }
      }
      if (ids.length > 1000) return { excluidos: [], recusados: ids.map((id) => ({ id, nome: id, motivo: LIMITE })), notas: [] }
      const excluidos = [], recusados = []
      for (const id of ids) {
        const i = banco.findIndex((x) => x.id === id)
        if (i < 0) { recusados.push({ id, nome: id, motivo: NAO_ENCONTRADO }); continue }
        if (estado.travados.has(id)) { recusados.push({ id, nome: nome(banco[i]), motivo: dependencia(banco[i].sku) }); continue }
        banco.splice(i, 1)
        excluidos.push(id)
      }
      return { excluidos, recusados, notas: [] }
    }
    if (metodo === 'POST' && url === '/api/products/bulk-segment') {
      if (!pode('edit')) throw erro(403, { code: 'forbidden' })
      return { updated: options.body.product_ids.length }
    }
    const recarregar = /^\/api\/sync\/product\/([^/]+)\/reload-links$/.exec(url)
    if (metodo === 'POST' && recarregar) return { moved: 0, checked: 0, unreadable: 0, warnings: 0, moves: [], warnings_detail: [] }
    if (metodo === 'GET' && url === '/api/integrations') return []
    if (metodo === 'GET' && url === '/api/settings') return { daily_sync_enabled: false }
    if (metodo === 'GET' && url === '/api/segments') return []
    if (metodo === 'GET' && url === '/api/sync/active') return { active: false }
    throw new Error(`rota inesperada no dublê: ${metodo} ${url}`)
  }
  return { api, calls }
}

// ═══════════════════════════════════════════════ a página no jsdom
const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const Button = { inheritAttrs: false, setup: (_p, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs }, slots.default?.()) }
const Input = {
  inheritAttrs: false,
  props: ['modelValue'],
  emits: ['update:modelValue'],
  setup: (p, { attrs, emit }) => () => Vue.h('input', { ...attrs, value: p.modelValue ?? '', 'data-campo': 'busca', onInput: (e) => emit('update:modelValue', e.target.value) }),
}
const PageHeader = { props: ['title', 'description'], setup: (p, { slots }) => () => Vue.h('div', { class: 'page-header' }, [Vue.h('h1', p.title), slots.actions ? Vue.h('div', { 'data-acoes': '' }, slots.actions()) : null]) }
const Painel = { props: ['departamento'], setup: (p) => () => Vue.h('section', { 'data-painel-anuncios': p.departamento }) }

async function montar(estado) {
  const { api, calls } = dubleApi(estado)
  const route = Vue.reactive({ path: '/produtos', query: {} })
  const router = { replace: (to) => { route.query = { ...to.query } }, push: (to) => { route.query = { ...to.query } } }
  const globals = {
    definePageMeta: () => {},
    useApi: () => ({ api }),
    useRoute: () => route,
    useRouter: () => router,
    useCan: (recurso, acao) => Vue.computed(() => acao === 'view' || (recurso === 'produtos' && (estado.admin || !!estado.perms[acao]))),
    useIsAdmin: () => Vue.computed(() => !!estado.admin),
    shallowRef: Vue.shallowRef,
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(PAGINA.compiled.content))(requerer, mod, mod.exports, ...Object.values(globals))
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(PAGINA.template.code))(requerer, t, t.exports)
  const comp = { ...mod.exports.default, render: t.exports.render }

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  app.component('Button', Button)
  app.component('Input', Input)
  app.component('PageHeader', PageHeader)
  app.component('ProdutosAnunciosPainel', Painel)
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
  const botao = (rotulo, raiz = el) => [...raiz.querySelectorAll('button')].find((b) => texto(b) === rotulo)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  // As linhas da tabela (a 3ª célula é o SKU); o cartão do celular tem a sua caixinha.
  const linhas = () => $$('.table-card tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  const skus = () => linhas().map((tr) => texto(tr.children[2]))
  const linha = (sku) => linhas().find((tr) => texto(tr.children[2]) === sku)
  const caixa = (sku) => linha(sku)?.querySelector('input[data-selecionar]')
  const marcar = async (sku) => { await clicar(caixa(sku)) }
  const lotes = () => calls.filter(([m, u]) => m === 'POST' && u === '/api/products/bulk-delete')
  const escritas = () => calls.filter(([m, u]) => m !== 'GET' && u !== '/api/products/bulk-delete')
  const buscar = async (q) => {
    const campo = $('input[data-campo="busca"]')
    campo.value = q
    campo.dispatchEvent(new window.Event('input'))
    await esperar()
    campo.dispatchEvent(new window.KeyboardEvent('keyup', { key: 'Enter' }))
    await esperar()
  }
  const estoque = async (valor) => {
    const s = $$('select').find((x) => [...x.options].some((o) => o.value === 'zero'))
    s.value = valor
    s.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  const departamento = async (rotulo) => clicar(botao(rotulo, $('[aria-label="Departamentos"]')))
  const pagina = async (titulo) => clicar($(`button[title="${titulo}"]`))
  const incluir = async (sku, nomeProduto) => {
    await clicar('[data-acao="incluir"]')
    const h3 = $$('h3').find((h) => texto(h) === 'Novo Produto')
    assert.ok(h3, 'abriu a janela do produto novo')
    const modal = h3.closest('.fixed')
    const [campoSku, campoNome] = modal.querySelectorAll('input')
    campoSku.value = sku
    campoSku.dispatchEvent(new window.Event('input'))
    campoNome.value = nomeProduto
    campoNome.dispatchEvent(new window.Event('input'))
    await esperar()
    await clicar(botao('Criar', modal))
    assert.ok(!$$('h3').some((h) => texto(h) === 'Novo Produto'), 'a janela fechou')
  }
  const idDe = (sku) => estado.banco.find((p) => p.sku === sku)?.id
  return {
    el, $, $$, texto, clicar, botao, janela, contador, linhas, skus, linha, caixa, marcar, lotes, escritas, calls, route,
    buscar, estoque, departamento, pagina, incluir, idDe,
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ─────────────── o código: sem Ações, sem "excluir N", sem o excluir de um produto da linha
  assert.doesNotMatch(FONTE, />\s*Ações\s*</, 'sem a coluna Ações')
  assert.doesNotMatch(FONTE, /excluir \{\{ selected\.size \}\}|Excluir \{\{ selected\.size \}\}/, 'sem "excluir N" e "Excluir N"')
  assert.doesNotMatch(FONTE, /function bulkDelete\(|function deleteOne\(|title="Excluir produto"/, 'sem o excluir de hoje na tela')
  assert.doesNotMatch(FONTE, />\s*Novo Produto\s*<\/Button>/, 'sem o botão "Novo Produto"')
  assert.match(FONTE, /<h3 class="font-semibold">Novo Produto<\/h3>/, 'a janela é a mesma')

  const estado = { banco: BASE(), admin: true, perms: {}, travados: new Set(), travaConferir: null }

  // ─────────────── (a) e (c): o contador, as colunas, a barra, o painel da seta
  {
    const t = await montar(estado)
    assert.equal(t.contador(), '1.620 produtos · 0 selecionados')
    // A barra: Atualizar | Incluir | Vincular | Sincronizar | Organizar | Importar do Bling | Importar CSV.
    const barra = [...t.$('#product-tools').querySelectorAll('button')].map(t.texto)
    assert.deepEqual(barra, ['Atualizar', 'Incluir', 'Vincular', 'Sincronizar', 'Organizar', 'Importar do Bling', 'Importar CSV'])
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.getAttribute('variant'), 'outline', '+ Incluir branco')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), 'com o +')
    // À direita: Selecionar todos | lixeira | contador (sem extras), depois da barra.
    const acoes = t.$('[data-acoes]')
    const pecaNaBarra = [...acoes.querySelectorAll('[data-acao], [data-contador]')].map((n) => n.dataset.acao || 'contador')
    assert.deepEqual(pecaNaBarra.slice(-3), ['selecionar-todos', 'excluir-selecionados', 'contador'])
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true, 'lixeira desligada sem marcados')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').getAttribute('aria-label'), 'Excluir selecionados')
    // Colunas: caixinha (cabeçalho vazio), seta e as de hoje, sem Ações.
    const ths = t.$$('.table-card thead th').map(t.texto)
    // M-776: as colunas de vínculo na ordem do cadastro de Plataforma (sem conta: só as cinco de sempre).
    assert.deepEqual(ths, ['', '', 'SKU', 'Produto', 'Segmento', 'Bling', 'ML Clássico', 'ML Premium', 'Shopee', 'Amazon', 'TikTok', 'Magalu', 'Status'])
    assert.equal(t.$('.table-card thead th').getAttribute('data-coluna'), 'selecao')
    assert.equal(t.linhas().length, 50)
    for (const tr of t.linhas()) {
      assert.equal(tr.children.length, 13)
      assert.equal(tr.children[0].getAttribute('data-coluna'), 'selecao', 'a caixinha é a 1ª')
    }
    assert.equal(t.caixa('CEL1620').getAttribute('aria-label'), 'Selecionar CEL1620 · Celular 1620')
    assert.equal(t.$$('.product-mobile-card [data-coluna="selecao"] input[data-selecionar]').length, 50, 'e na frente do cartão do celular')
    assert.ok(!t.$$('button').some((b) => /^excluir \d|^Excluir \d/.test(t.texto(b))))

    // (a) muda com o filtro, a busca e o departamento.
    await t.estoque('zero')
    assert.equal(t.contador(), '231 produtos · 0 selecionados', 'sem estoque: 1 em cada 7')
    await t.estoque('')
    await t.buscar('CEL000')
    assert.equal(t.contador(), '9 produtos · 0 selecionados')
    await t.buscar('')
    assert.equal(t.contador(), '1.620 produtos · 0 selecionados')
    await t.departamento('Mala')
    assert.equal(t.contador(), '30 produtos · 0 selecionados')
    await t.departamento('Celular')
    assert.equal(t.contador(), '1.620 produtos · 0 selecionados')

    // (c) os 2 botões da coluna Ações que saiu, no topo do painel da seta (a mesma função).
    await t.pagina('Última página')
    assert.ok(t.linha('CEL0001'))
    await t.clicar(t.linha('CEL0001').children[1].querySelector('button'))
    const painel = t.linha('CEL0001').nextElementSibling
    const acoesSeta = painel.querySelector('[data-painel-acoes]')
    assert.ok(acoesSeta, 'o painel da seta abriu com os botões no topo')
    assert.equal(painel.querySelector('td').firstElementChild, acoesSeta, 'no topo do painel')
    assert.equal(painel.querySelector('td').getAttribute('colspan'), '13')
    assert.deepEqual([...acoesSeta.querySelectorAll('button')].map(t.texto), ['Sincronizar este SKU', 'Recarregar Vínculo'])
    await t.clicar(t.botao('Sincronizar este SKU', acoesSeta))
    const pop = document.getElementById('sync-popover-floating')
    assert.ok(pop && /Sincronizar: CEL0001/.test(t.texto(pop)), 'o Sincronizar deste SKU de hoje (escolher as contas)')
    await t.clicar(t.botao('Cancelar', pop))
    await t.clicar(t.botao('Recarregar Vínculo', acoesSeta))
    assert.ok(t.calls.some(([m, u]) => m === 'POST' && u === '/api/sync/product/cel-1/reload-links'), 'o Recarregar Vínculo de hoje')

    // (k) SKU, nome e selos não abrem nada.
    await t.pagina('Primeira página')
    const antes = t.calls.length
    const tr = t.linha('CEL1620')
    for (const td of [tr.children[2], tr.children[3], tr.children[12]]) {
      await t.clicar(td.querySelector('span') || td)
    }
    assert.equal(t.calls.length, antes, 'nada foi pedido ao servidor')
    assert.equal(tr.nextElementSibling?.querySelector('[data-painel-acoes]') ?? null, null, 'o painel não abriu')
    assert.equal(t.janela(), null)
    assert.equal(t.contador(), '1.620 produtos · 0 selecionados', 'clicar na linha não marca')
    t.fechar()
  }

  // ─────────────── (b), (c), (d), (e): + Incluir, Selecionar todos e a seleção que fica
  {
    const t = await montar(estado)
    // (b)/(c) + Incluir cria TESTE-P1 e TESTE-P2; só o POST de hoje; contador +2.
    const antes = t.escritas().length
    await t.incluir('TESTE-P1', 'Produto teste 1')
    await t.incluir('TESTE-P2', 'Produto teste 2')
    const novas = t.escritas().slice(antes)
    assert.deepEqual(novas.map(([m, u]) => `${m} ${u}`), ['POST /api/products', 'POST /api/products'], 'só o cadastro de hoje')
    assert.deepEqual(novas[0][2], { sku: 'TESTE-P1', name: 'Produto teste 1', cost_price: null, stock: 0, min_stock: 0 })
    assert.equal(t.contador(), '1.622 produtos · 0 selecionados')
    assert.deepEqual(t.skus().slice(0, 2), ['TESTE-P2', 'TESTE-P1'])

    // (d) Selecionar todos: só o contador; o × limpa.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.622 produtos · 50 selecionados')
    assert.ok(t.linhas().every((tr) => tr.querySelector('input[data-selecionar]').checked))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '1.622 produtos · 0 selecionados')
    assert.ok(t.linhas().every((tr) => !tr.querySelector('input[data-selecionar]').checked))

    // (e) TESTE-P1 marcado segue ao trocar a página, o filtro e a busca.
    await t.marcar('TESTE-P1')
    assert.equal(t.contador(), '1.622 produtos · 1 selecionado')
    await t.pagina('Próxima página')
    assert.ok(!t.linha('TESTE-P1'))
    assert.equal(t.contador(), '1.622 produtos · 1 selecionado', 'a página não limpa')
    await t.pagina('Página anterior')
    assert.equal(t.caixa('TESTE-P1').checked, true)
    await t.estoque('zero')
    assert.equal(t.contador(), '233 produtos · 1 selecionado', 'o filtro não limpa')
    await t.estoque('')
    await t.buscar('CEL0007')
    assert.deepEqual(t.skus(), ['CEL0007'])
    assert.equal(t.contador(), '1 produto · 1 selecionado', 'a busca não limpa (guarda como o filtro)')
    await t.buscar('')
    assert.equal(t.caixa('TESTE-P1').checked, true)
    // o "segmento (N)" e a barra de baixo veem a mesma seleção (a escondida também)
    assert.ok(t.botao('segmento (1)'))
    assert.ok(t.$('.product-selection-actions') && /1 produto\(s\) selecionado\(s\)/.test(t.texto(t.$('.product-selection-actions'))))
    assert.deepEqual([...t.$('.product-selection-actions').querySelectorAll('button')].map(t.texto), ['Sincronizar Selecionados', 'Limpar'], 'sem "Excluir N"')
    // trocar o departamento limpa
    await t.departamento('Mala')
    assert.equal(t.contador(), '30 produtos · 0 selecionados')
    await t.departamento('Celular')
    assert.equal(t.caixa('TESTE-P1').checked, false)
    // o Atualizar limpa
    await t.marcar('TESTE-P1')
    await t.clicar(t.botao('Atualizar', t.$('#product-tools')))
    assert.equal(t.contador(), '1.622 produtos · 0 selecionados', 'o Atualizar limpa')
    await t.clicar(t.botao('Cancelar', t.$$('h3').find((h) => /^Atualizar/.test(t.texto(h))).closest('.fixed')))
    // ir a Anúncios limpa
    await t.marcar('TESTE-P1')
    await t.clicar(t.botao('Anúncios (0)', t.$('[aria-label="Abas de Produtos"]')))
    assert.ok(t.$('[data-painel-anuncios]'))
    assert.equal(t.$('[data-contador]'), null, 'a peça é só da aba Produtos')
    assert.equal(t.$('[data-acao="incluir"]'), null, '+ Incluir só na aba Produtos')
    await t.clicar(t.botao('Produtos (1.622)', t.$('[aria-label="Abas de Produtos"]')))
    assert.equal(t.contador(), '1.622 produtos · 0 selecionados', 'ir a Anúncios limpa')
    // o Limpar da barra de baixo limpa
    await t.marcar('TESTE-P1')
    await t.clicar(t.botao('Limpar', t.$('.product-selection-actions')))
    assert.equal(t.contador(), '1.622 produtos · 0 selecionados')
    t.fechar()
  }

  // ─────────────── (f): o marcado escondido pela busca vai na janela e sai
  {
    const t = await montar(estado)
    await t.marcar('TESTE-P1')
    await t.buscar('TESTE-P2')
    assert.deepEqual(t.skus(), ['TESTE-P2'], 'TESTE-P1 escondido pela busca')
    await t.marcar('TESTE-P2')
    assert.equal(t.contador(), '1 produto · 2 selecionados')
    // A consulta da janela espera: "Conferindo…" e o Excluir desligado até o detalhe chegar.
    let soltar
    estado.travaConferir = new Promise((r) => { soltar = r })
    await t.clicar('[data-acao="excluir-selecionados"]')
    const j = t.janela()
    assert.ok(j)
    assert.ok(j.querySelector('[data-aviso="detalhe-carregando"]'))
    assert.equal(j.querySelector('[data-acao="confirmar-selecao"]').disabled, true, 'o botão espera o detalhe')
    soltar()
    estado.travaConferir = null
    await esperar()
    assert.equal(t.texto(j.querySelector('[data-texto="titulo"]')), 'Excluir selecionados')
    assert.equal(t.texto(j.querySelector('[data-texto="frase"]')), 'Excluir os 2 produtos marcados?')
    assert.deepEqual([...j.querySelectorAll('[data-lista-selecao] li')].map(t.texto),
      ['TESTE-P1 · Produto teste 1 — sem vínculos', 'TESTE-P2 · Produto teste 2 — sem vínculos'], 'os 2, também o escondido')
    assert.equal(t.texto(j.querySelector('[data-aviso="vinculos"]')), AVISO)
    const conferir = t.lotes().at(-1)[2]
    assert.equal(conferir.so_conferir, true, 'o detalhe é o "só conferir" da MESMA rota')
    assert.deepEqual(conferir.ids.sort(), [t.idDe('TESTE-P1'), t.idDe('TESTE-P2')].sort())
    assert.equal(t.texto(j.querySelector('[data-acao="confirmar-selecao"]')), 'Excluir')
    assert.equal(j.querySelector('[data-acao="confirmar-selecao"]').disabled, false)
    // Cancelar não apaga.
    await t.clicar(j.querySelector('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.ok(t.lotes().every(([, , b]) => b.so_conferir), 'nada foi apagado')
    assert.ok(t.idDe('TESTE-P1') && t.idDe('TESTE-P2'))
    // Excluir apaga só os 2.
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    const excluir = t.lotes().at(-1)[2]
    assert.equal(excluir.so_conferir, undefined)
    assert.deepEqual(excluir.ids.sort(), [conferir.ids[0], conferir.ids[1]].sort(), 'só os ids da janela')
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '2 excluídos.')
    assert.equal(t.idDe('TESTE-P1'), undefined)
    assert.equal(t.idDe('TESTE-P2'), undefined)
    await t.buscar('')
    assert.equal(t.contador(), '1.620 produtos · 0 selecionados', 'o contador volta')

    // O detalhe de um produto com vínculos (só abrir e Cancelar).
    await t.pagina('Última página')
    await t.marcar('CEL0001')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...t.janela().querySelectorAll('[data-lista-selecao] li')].map(t.texto), ['CEL0001 · Celular 1 — 2 vínculos com anúncios'])
    await t.clicar(t.janela().querySelector('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    t.fechar()
  }

  // ─────────────── (g): o recusado fica marcado com o motivo; depois sai
  {
    const t = await montar(estado)
    await t.incluir('TESTE-P3', 'Produto teste 3')
    await t.incluir('TESTE-P4', 'Produto teste 4')
    estado.travados.add(t.idDe('TESTE-P3'))
    await t.marcar('TESTE-P3')
    await t.marcar('TESTE-P4')
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '1 excluído; 1 recusado:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(t.texto), [`TESTE-P3 · Produto teste 3: ${dependencia('TESTE-P3')}`])
    assert.equal(t.idDe('TESTE-P4'), undefined)
    assert.equal(t.caixa('TESTE-P3').checked, true, 'o recusado segue marcado')
    assert.equal(t.contador(), '1.621 produtos · 1 selecionado')
    // apagar o P3 (sem a trava)
    estado.travados.clear()
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '1 excluído.')
    assert.equal(t.contador(), '1.620 produtos · 0 selecionados')
    t.fechar()
  }

  // ─────────────── (h): 1.001 marcados — a janela avisa e nada vai ao servidor
  {
    const t = await montar(estado)
    for (let i = 0; i < 21; i++) {
      await t.clicar('[data-acao="selecionar-todos"]')
      await t.pagina('Próxima página')
    }
    assert.equal(t.contador(), '1.620 produtos · 1.050 selecionados')
    const antes = t.lotes().length
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.janela().querySelector('[data-aviso="limite"]'))
    assert.equal(t.texto(t.janela().querySelector('[data-aviso="limite"]')), LIMITE)
    assert.equal(t.janela().querySelector('[data-acao="confirmar-selecao"]').disabled, true)
    assert.equal(t.lotes().length, antes, 'nem o "só conferir" vai')
    await t.clicar(t.janela().querySelector('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(estado.banco.length, 1650, 'nada saiu')
    t.fechar()
  }

  // ─────────────── (i): quem não é administrador
  {
    // Edita mas não exclui: caixinhas, segmento (N), Sincronizar Selecionados e + Incluir como hoje.
    estado.admin = false
    estado.perms = { edit: true }
    let t = await montar(estado)
    assert.ok(t.$('[data-acao="incluir"]'), '+ Incluir para quem edita')
    assert.ok(!t.botao('Organizar', t.$('#product-tools')), 'Organizar só do administrador (como hoje)')
    assert.equal(t.caixa('CEL1620').disabled, false)
    await t.marcar('CEL1620')
    assert.ok(t.botao('segmento (1)'))
    assert.deepEqual([...t.$('.product-selection-actions').querySelectorAll('button')].map(t.texto), ['Sincronizar Selecionados', 'Limpar'])
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    assert.equal(lixeira.disabled, true, 'só a lixeira desliga')
    assert.equal(lixeira.getAttribute('title'), DICA)
    await t.clicar(lixeira)
    assert.equal(t.janela(), null)
    t.fechar()

    // Só vê: caixinhas desligadas (com a dica), sem a barra (nem + Incluir), como hoje.
    estado.perms = {}
    t = await montar(estado)
    assert.equal(t.$('[data-acao="incluir"]'), null)
    assert.equal(t.caixa('CEL1620').disabled, true)
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    assert.equal(t.caixa('CEL1620').closest('[data-caixa-selecao]').getAttribute('title'), DICA)
    t.fechar()

    // Só exclui (sem editar): caixinhas e lixeira ligadas; sem segmento nem Sincronizar Selecionados.
    estado.perms = { delete: true }
    t = await montar(estado)
    assert.equal(t.$('[data-acao="incluir"]'), null)
    await t.marcar('CEL1620')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, false)
    assert.ok(!t.botao('segmento (1)'))
    assert.deepEqual([...t.$('.product-selection-actions').querySelectorAll('button')].map(t.texto), ['Limpar'])
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...t.janela().querySelectorAll('[data-lista-selecao] li')].map(t.texto), ['CEL1620 · Celular 1620 — sem vínculos'])
    await t.clicar(t.janela().querySelector('[data-acao="cancelar-selecao"]'))
    t.fechar()
    estado.admin = true
    estado.perms = {}
  }

  // A rota que recusa inteira (sem permissão): todos recusados com a frase e seguem marcados.
  {
    const t = await montar(estado)
    await t.marcar('CEL1620')
    await t.clicar('[data-acao="excluir-selecionados"]')
    estado.admin = false
    estado.perms = { delete: false }
    // (a permissão caiu entre a janela e o Excluir)
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '0 excluídos; 1 recusado:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(t.texto), ['CEL1620 · Celular 1620: Sem permissão.'])
    assert.ok(t.idDe('CEL1620'))
    estado.admin = true
    t.fechar()
  }

  assert.equal(estado.banco.length, 1650, 'só os de teste saíram')
  console.log('PASS: M-577 Produtos — sem Ações nem "excluir N"; caixinha na linha e no cartão; + Incluir no lugar do Novo Produto; 2 botões no painel da seta; contador com filtro/busca/departamento; seleção que fica na página/filtro/busca e limpa no departamento/Anúncios/Atualizar/×/Limpar; janela com os vínculos e o aviso; recusado marcado com o motivo; 1.001; permissões de hoje')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
