// Run from apps/web: node tests/importacao-m520.cjs
// M-520 (06/12/2026) — Compras (ex-Importação), sub-aba Compras: as colunas DUIMP e NCM (digitadas por
// produto, import_products.duimp e .ncm) saíram da tabela e do Excel "A lista como está na tela", nos 3
// departamentos; a tela não manda mais duimp nem ncm em gravação nenhuma (a DUIMP e o NCM do produto se
// digitam só no Estoque). O servidor não mudou: a API falsa devolve duimp e ncm em todo produto.
// A página montada DE VERDADE no jsdom (as caixas do Layout de verdade, os menus sempre abertos):
//  - fonte: sem os campos, os exemplos (26BR…, 4202…), o scheduleSave/persistProduct e o PATCH
//    /api/importacao/products/{id} 0,5 s depois de digitar;
//  - Celular, Eletro e Mala: 9 colunas antes dos lotes, o 1º lote logo depois da Reposição (16px), a
//    duimp e o ncm da API em lugar nenhum da grade; o Excel da lista (as linhas e o arquivo) sem as duas;
//  - Quant, Valor e Custo digitado gravam como antes (mesmas rotas e corpos, esperando 0,4 s), e nenhuma
//    gravação leva duimp ou ncm; a setinha do destino saiu na M-740 (10/12/2026): a célula da quantidade
//    fica só com o número e a tela não lê sku-variants nem grava bling_stock_target_sku;
//  - o mesmo com o filtro por lote ligado (menu Lotes da barra, M-668; antes, Layout › Lote) e com colunas
//    escondidas no Layout;
//  - EXEMPLO (03/12): Celular com AG001, AG299, AG300 e i30 (de 11 colunas antes dos lotes para 9);
//    dg053.ci 630,00 | 74 | 316 | −242 e, no AG299, 93, 90,00 e R$ 606,72.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

// O DOM antes do Vue: o runtime-dom pega o `document` quando carrega.
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement',
  'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'FocusEvent', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
for (const n of ['getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) globalThis[n] = window[n].bind(window)
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function lib(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, require)
  return mod.exports
}
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': lib('../lib/date.ts'),
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': lib('../lib/tituloLimpo.ts'),
  '~/lib/planilhaXlsx': lib('../lib/planilhaXlsx.ts'),
  '~/lib/importacaoFiltros': lib('../lib/importacaoFiltros.ts'),
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem({ onMounted: Vue.onMounted, localStorage }), // M-473
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const espera = (ms) => new Promise((r) => setTimeout(r, ms))
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await espera(0) } }

function sfc(rel, id) {
  const filename = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], rel)
  const script = compileScript(descriptor, { id, inlineTemplate: false })
  const tpl = compileTemplate({
    source: descriptor.template.content, filename, id, compilerOptions: { isTS: true, bindingMetadata: script.bindings },
  })
  assert.deepEqual(tpl.errors, [], rel)
  const render = {}
  new Function('exports', 'require', transpile(tpl.code))(render, require)
  return { descriptor, codigo: transpile(script.content).replace(/import\.meta\.client/g, 'true'), render: render.render }
}
const PAGINA = sfc('../pages/importacao.vue', 'importacao')
const CAIXAS = sfc('../components/ImportacaoCaixas.vue', 'caixas')

// ═══════════════════════════════════════════ fonte
{
  const TPL = semComentario(PAGINA.descriptor.template.content)
  const SCRIPT = semComentario(PAGINA.descriptor.scriptSetup.content)
  assert.doesNotMatch(TPL + SCRIPT, /\bduimp\b|\bncm\b/i, 'nem a duimp nem o ncm do produto na página (a DUIMP do lote é do painel e da aba Lote)')
  assert.doesNotMatch(TPL, /26BR0000000000-0|4202\.12\.10/, 'sem os exemplos das duas colunas')
  assert.doesNotMatch(SCRIPT, /\bscheduleSave\(|persistProduct|ROTULO_CAMPO|COLUNAS_DUIMP_NCM/, 'sem a gravação da linha do produto')
  assert.doesNotMatch(SCRIPT, /\/api\/importacao\/products\/\$\{/, 'sem o PATCH /api/importacao/products/{id}')
  // O tipo do produto não traz mais as duas (a API ainda devolve).
  assert.doesNotMatch(SCRIPT.slice(SCRIPT.indexOf('type Product = {'), SCRIPT.indexOf('type Product = {') + 3000), /^\s*(duimp|ncm)\??:/m)
}

// ═══════════════════════════════════════════ o servidor de mentira (como o de hoje: devolve e aceita as duas)
const DUIMP = 'produto importado duimp 26BR0001329175-1 e 26BR0001193241-5'
const NCM = '8517.13.00'
const produto = (id, o = {}) => ({
  id, sku: id, modelo_bling: id, custo_bling: '630.00', estoque_bling: 74, vendas_30d: 316, estoque_partes: null, cor: null,
  duimp: DUIMP, ncm: NCM, lote_quantidades: {}, lote_valores_usd: {}, lote_custos_manuais: {}, lote_target_skus: {}, lote_item_ids: {},
  valor_usd: null, frete_type: 'regular', codigo_estoque: id, nome_estoque: `Produto ${id}`, china: null, produto_modelo: null,
  produto_modelo_fabricante: null, centro_custo: null, ...o,
})
const lote = (id, nome, o = {}) => ({
  id, nome, abertura: '2026-11-30', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0, prazo: null,
  taxa: 5.6, frete_pct: 0.18, adicional: 12, ...o, is_aberto: !o.fechamento,
})
function novoServidor() {
  return {
    celular: {
      // EXEMPLO (03/12): AG001, AG299, AG300 e i30 (o i30 sem taxa nem frete: Custo digitado).
      lotes: [lote('l001', 'AG001'), lote('ag299', 'AG299'), lote('ag300', 'AG300'), lote('i30', 'i30', { taxa: null, frete_pct: null })],
      produtos: [
        produto('dg053.ci', {
          nome_estoque: 'Uranyx A17 Pro Max 12.128 - Laranja', cor: 'Laranja',
          lote_quantidades: { ag299: 93 }, lote_valores_usd: { ag299: '90.00' }, lote_item_ids: { ag299: 'i-dg053' },
        }),
        produto('dg054.ci', { estoque_bling: 10, vendas_30d: 3, lote_quantidades: { ag300: 5, i30: 2 } }),
        produto('dg055.ci', { estoque_bling: 0, vendas_30d: 0 }),
      ],
    },
    eletro: {
      lotes: [lote('el04', 'EL04')],
      produtos: [produto('uaf001', { custo_bling: '120.00', lote_quantidades: { el04: 5 } }), produto('uaf002', { custo_bling: '90.00' })],
    },
    mala: {
      lotes: [lote('ml25', 'ML25'), lote('ml27', 'ML27')],
      produtos: [produto('b067.14', { custo_bling: '59.00', lote_quantidades: { ml25: 3 } }), produto('b045.18', { custo_bling: '59.00' })],
    },
  }
}
const PRAZO = { celular: 30, eletro: 60, mala: 120 }
const copia = (x) => JSON.parse(JSON.stringify(x))
const montadas = []
async function abrir(cat) {
  for (const a of montadas.splice(0)) a.unmount()
  document.body.innerHTML = ''
  localStorage.clear() // o Layout e a ordem guardados de um caso não passam para o outro
  const servidor = novoServidor()
  const gravacoes = []
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const [rota, qs] = url.split('?')
    const dep = new URLSearchParams(qs).get('categoria')
    if (metodo !== 'GET') gravacoes.push({ rota: `${metodo} ${rota}`, body: copia(opts.body ?? null) })
    const todos = Object.values(servidor).flatMap((s) => s.produtos)
    if (/^\/api\/importacao\/lotes\/[^/]+\/items$/.test(rota) && metodo === 'PUT') {
      const id = rota.split('/')[4]
      const p = todos.find((x) => x.id === opts.body.product_id)
      if ('valor_usd' in opts.body) p.lote_valores_usd[id] = opts.body.valor_usd
      p.lote_quantidades[id] = opts.body.quantidade
      if (!opts.body.quantidade && opts.body.valor_usd == null) return { ok: true, quantidade: 0 }
      return { ok: true, item_id: p.lote_item_ids[id] || `i-${p.id}-${id}`, quantidade: opts.body.quantidade }
    }
    if (/^\/api\/importacao\/lote_item\/[^/]+$/.test(rota) && metodo === 'PATCH') return { ok: true }
    // O servidor continua aceitando (só para a conta de quem chamou; a tela não pode chamar).
    if (/^\/api\/importacao\/products\/[^/]+$/.test(rota) && metodo === 'PATCH') return { ok: true }
    assert.equal(metodo, 'GET', url)
    assert.doesNotMatch(rota, /sku-variants/, 'M-740: a tela não lê mais os destinos')
    if (rota === '/api/importacao/config') return { categoria: dep, tempo_reposicao: PRAZO[dep], tempo_estoque: 30 }
    if (rota === '/api/importacao/products') return copia(servidor[dep].produtos)
    if (rota === '/api/importacao/lotes') return copia(servidor[dep].lotes)
    if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
    if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
    if (rota === '/api/importacao/categoria-counts') return { celular: 3, eletro: 2, mala: 2 }
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 7 } }
    if (rota === '/api/importacao/cotacao/params') return { categoria: dep, taxa_cambio: 5.7, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
    if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  // Os menus sempre abertos, no fim do body (como o portal de verdade).
  const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
  const REKA = {
    PopoverRoot: passa, PopoverTrigger: passa,
    PopoverPortal: { setup: (_, { slots }) => () => Vue.h(Vue.Teleport, { to: 'body' }, slots.default?.()) },
    PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', { ...attrs }, slots.default?.()) },
  }
  const icone = { render: () => Vue.h('i') }
  const requerer = (nome) => nome === 'lucide-vue-next' ? new Proxy({}, { get: () => icone }) : nome === 'reka-ui' ? REKA : LIBS[nome] || require(nome)
  const auto = {
    definePageMeta: () => {},
    useApi: () => ({ api, url: (u) => u }),
    useAuthStore: () => ({ isAdmin: true, user: { role: 'admin', permissions: {} } }),
    useRoute: () => ({ query: { cat } }),
    useRouter: () => ({ replace: async () => {} }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    onBeforeUnmount: Vue.onBeforeUnmount,
  }
  const carregar = (f) => {
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', ...Object.keys(auto), f.codigo)(requerer, mod, mod.exports, ...Object.values(auto))
    return { ...mod.exports.default, render: f.render }
  }
  const C = carregar(PAGINA)
  let estado
  const Pagina = { ...C, async setup(p, ctx) { const s = await C.setup(p, ctx); estado = Vue.proxyRefs(s); return s } }
  const raiz = document.createElement('main')
  document.body.appendChild(raiz)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  app.component('ImportacaoCaixas', carregar(CAIXAS))
  app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
  app.component('CertificacoesPainel', { render: () => null })
  app.component('ImportacaoLotes', { emits: ['total'], render: () => null })
  // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês.
  for (const n of ['ImportacaoCotacao', 'ImportacaoSimulador']) app.component(n, { render: () => null })
  // M-803 (11/12/2026): o Gerente da Compras (a 1ª aba de cima); aqui só o dublê.
  app.component('GerenteArea', { render: () => null })
  app.component('ImportacaoLotePainel', { props: ['lote'], render() { return Vue.h('aside', { 'data-painel': this.lote.id }) } })
  const avisos = []
  app.config.warnHandler = (m) => avisos.push(m)
  app.mount(raiz)
  montadas.push(app)
  await tick()
  assert.equal(estado.categoria, cat)
  assert.equal(estado.errorText, null, `${cat}: abriu sem erro`)
  return { estado, servidor, gravacoes, avisos }
}

// ─── o que está na tela ───────────────────────────────────────────────────────
const $ = (s) => document.querySelector(s)
const ROTULOS = ['Descrição', 'Produto modelo', 'Produto modelo fabricante', 'Cor', 'Código', 'Custo', 'Estoque', '30d', 'Reposição']
const cabecalho = () => [...document.querySelectorAll('.estoque-grid thead tr:first-child > th:not(.lote-nome)')]
const titulos = () => cabecalho().map(texto)
const colunasLote = () => [...document.querySelectorAll('.estoque-grid th.lote-nome')].map(texto)
const linhas = () => [...document.querySelectorAll('.estoque-grid tr[data-produto]')]
const linha = (id) => $(`.estoque-grid tr[data-produto="${id}"]`)
const clicar = async (el) => { el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const digitar = async (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }
const sair = async (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new window.Event('change', { bubbles: true })); el.blur(); await tick() }
const quant = (prod, loteId) => {
  const i = [...document.querySelectorAll('.estoque-grid th.lote-nome [data-lote-nome]')].findIndex((b) => b.dataset.loteNome === loteId)
  return linha(prod).querySelectorAll('.lote-quant-cell input')[i]
}
const camposDoLote = (prod, loteId) => linha(prod).querySelectorAll(`input[data-lote="${loteId}"]`) // [Valor, Custo digitado]
const somaColunas = () => [...$('.estoque-grid thead tr').children].reduce((n, c) => n + c.colSpan, 0)
// Nenhuma chave duimp nem ncm em corpo nenhum (em qualquer nível), nenhuma gravação na linha do produto.
function semDuimpNcm(gravacoes, nome) {
  const chaves = (x) => (x && typeof x === 'object' ? Object.entries(x).flatMap(([k, v]) => [k, ...chaves(v)]) : [])
  for (const g of gravacoes) {
    assert.ok(!chaves(g.body).some((k) => /^(duimp|ncm)$/i.test(k)), `${nome}: ${g.rota} sem duimp nem ncm`)
    assert.doesNotMatch(JSON.stringify(g.body), /26BR|8517/, `${nome}: ${g.rota} sem os valores`)
    assert.doesNotMatch(g.rota, /^PATCH \/api\/importacao\/products\//, `${nome}: nada gravado na linha do produto`)
  }
}
// A grade e o Excel da lista sem as duas: nem título, nem valor, nem campo.
function gradeSemDuimpNcm(estado, nome) {
  const tabela = $('.estoque-grid')
  assert.doesNotMatch(texto(tabela.querySelector('thead')), /DUIMP|NCM/, `${nome}: cabeçalho`)
  assert.doesNotMatch(texto(tabela), /26BR|8517\.13/, `${nome}: células`)
  for (const i of tabela.querySelectorAll('input, select')) {
    assert.ok(i.closest('td.lote-quant-cell') || i.dataset.lote, `${nome}: só campos dos lotes`)
    assert.doesNotMatch(`${i.value} ${i.getAttribute('placeholder') || ''}`, /26BR|8517|4202/, `${nome}: sem a duimp, o ncm e os exemplos`)
  }
  const [cab, ...corpo] = estado.linhasExcelLista()
  assert.ok(!cab.some((c) => /DUIMP|NCM/.test(String(c))), `${nome}: Excel sem as duas colunas`)
  assert.ok(!corpo.flat().some((c) => /26BR|8517/.test(String(c))), `${nome}: Excel sem os valores`)
  return { cab, corpo }
}
// O arquivo de verdade do "A lista como está na tela" (o .xlsx feito na tela): o texto das células.
async function baixarLista(estado) {
  const blobs = new Map()
  const baixados = []
  const URLOriginal = { criar: URL.createObjectURL, soltar: URL.revokeObjectURL }
  const clickOriginal = window.HTMLAnchorElement.prototype.click
  URL.createObjectURL = (b) => { const u = `blob:m520-${blobs.size}`; blobs.set(u, b); return u }
  URL.revokeObjectURL = () => {}
  window.HTMLAnchorElement.prototype.click = function () { baixados.push(this.getAttribute('href')) }
  try {
    assert.equal(estado.excelModo, 'lista', '"A lista como está na tela" marcada')
    await clicar($('[data-acao="excel-baixar"]'))
    assert.equal(baixados.length, 1, 'um arquivo')
    return Buffer.from(await blobs.get(baixados[0]).arrayBuffer()).toString('utf8')
  } finally {
    URL.createObjectURL = URLOriginal.criar
    URL.revokeObjectURL = URLOriginal.soltar
    window.HTMLAnchorElement.prototype.click = clickOriginal
  }
}
const celulasXlsx = (xml) => [...xml.matchAll(/<t xml:space="preserve">([^<]*)<\/t>/g)].map((m) => m[1])
// Digitar a Quant: espera os 0,4 s de sempre (a releitura pula enquanto espera) e grava o PUT de sempre.
async function quantGrava(estado, gravacoes, prod, loteId, valor) {
  const n = gravacoes.length
  const campo = quant(prod, loteId)
  await digitar(campo, String(valor))
  campo.blur()
  assert.equal(gravacoes.length, n, 'ainda não gravou (espera)')
  assert.ok(Object.keys(estado.saveTimers).includes(`item_${prod}_${loteId}`), 'a espera da Quant, a de sempre')
  assert.equal(await estado.releituraAutomatica(), 'gravando', 'a releitura pula com a gravação pendente')
  await espera(600)
  await tick()
  assert.deepEqual(gravacoes.slice(n), [{ rota: `PUT /api/importacao/lotes/${loteId}/items`, body: { product_id: prod, quantidade: valor } }])
  assert.equal(quant(prod, loteId), campo, 'a linha não foi remontada')
  assert.equal(campo.value, String(valor))
}

;(async () => {
  // ══════════════════════════════════ Celular: EXEMPLO, grade, Excel e as 4 gravações de sempre
  {
    const { estado, gravacoes, avisos } = await abrir('celular')
    assert.deepEqual(titulos(), ROTULOS, 'de 11 colunas antes dos lotes para 9')
    assert.deepEqual(colunasLote(), ['AG001', 'AG299', 'AG300', 'i30'], 'os 4 lotes à vista')
    assert.equal(cabecalho().at(-1).nextElementSibling.className, 'lote-nome lote-inicio', 'o AG001 logo depois da Reposição, com os 16px')
    assert.deepEqual(cabecalho().map((th) => th.rowSpan), ROTULOS.map(() => 2), 'cabeçalho de 2 linhas')
    assert.ok(cabecalho()[0].classList.contains('sticky') && cabecalho()[0].classList.contains('left-0'), 'a Descrição parada')
    assert.equal(estado.colunasGrade, 9 + 4 * 3)
    assert.equal(somaColunas(), 9 + 4 * 3)
    // EXEMPLO: dg053.ci 630,00 | 74 | 316 | −242; AG299 93, 90,00 e R$ 606,72 (90 × 5,6 × 1,18 + 12).
    const a17 = [...linha('dg053.ci').children]
    assert.deepEqual(a17.slice(0, 9).map(texto), ['Uranyx A17 Pro Max 12.128', '—', '—', 'Laranja', 'dg053.ci', '630,00', '74', '316', '−242'])
    assert.equal(a17.length, 9 + 4 * 3)
    assert.equal(a17[9].className, 'lote-quant-cell lote-inicio', 'a Quant do AG001 logo depois da Reposição')
    const [q299, v299, c299] = a17.slice(12, 15)
    assert.deepEqual([q299.querySelector('input').value, v299.querySelector('input').value, texto(c299)], ['93', '90,00', 'R$ 606,72'])
    const { cab, corpo } = gradeSemDuimpNcm(estado, 'celular')
    assert.deepEqual(cab, [...ROTULOS, ...['AG001', 'AG299', 'AG300', 'I30'].flatMap((l) => [`${l} Quant`, `${l} Valor`, `${l} Custo`])])
    assert.deepEqual(corpo.find((l) => l[4] === 'dg053.ci').slice(0, 9 + 6), ['Uranyx A17 Pro Max 12.128', '', '', 'Laranja', 'dg053.ci', 630, 74, 316, -242, '', '', '', 93, 90, 606.72])
    const xlsx = celulasXlsx(await baixarLista(estado))
    assert.ok(xlsx.includes('Reposição') && xlsx.includes('AG299 Quant'), 'o arquivo tem a lista')
    assert.ok(!xlsx.some((t) => /DUIMP|NCM|26BR|8517/.test(t)), 'o arquivo sem DUIMP e NCM')
    assert.equal(xlsx.indexOf('AG001 Quant'), xlsx.indexOf('Reposição') + 1, 'no arquivo, o 1º lote logo depois da Reposição')

    // Quant: PUT /lotes/{id}/items { product_id, quantidade }, 0,4 s depois.
    await quantGrava(estado, gravacoes, 'dg055.ci', 'ag300', 12)
    // Valor (US$), ao sair: PUT com a quantidade de agora e o valor_usd, 0,4 s depois.
    let n = gravacoes.length
    await sair(camposDoLote('dg053.ci', 'ag299')[0], '91,50')
    assert.equal(gravacoes.length, n, 'o Valor também espera')
    await espera(600)
    await tick()
    assert.deepEqual(gravacoes.slice(n), [{ rota: 'PUT /api/importacao/lotes/ag299/items', body: { product_id: 'dg053.ci', quantidade: 93, valor_usd: 91.5 } }])
    // Custo digitado (i30, sem taxa nem frete): PUT do item e PATCH do custo_manual, 0,4 s depois.
    n = gravacoes.length
    await sair(camposDoLote('dg054.ci', 'i30')[1], '700,50')
    await espera(600)
    await tick()
    assert.deepEqual(gravacoes.slice(n), [
      { rota: 'PUT /api/importacao/lotes/i30/items', body: { product_id: 'dg054.ci', quantidade: 2 } },
      { rota: 'PATCH /api/importacao/lote_item/i-dg054.ci-i30', body: { custo_manual: 700.5 } },
    ])
    // M-740: a setinha do destino saiu — a célula fica só com a quantidade, sem menu nem classe.
    assert.equal(document.querySelectorAll('select.quant-dest-overlay, .quant-input-cel').length, 0, 'Celular: sem setinha')
    assert.equal(q299.querySelectorAll('select').length, 0)
    assert.equal(gravacoes.length, 4, 'Quant, Valor e Custo (2): nada mais')
    semDuimpNcm(gravacoes, 'celular')
    assert.equal(estado.errorText, null)
    assert.deepEqual(avisos, [], 'sem aviso do Vue')
  }

  // ══════════════════════════════════ Eletro e Mala: grade, Excel e a Quant
  for (const [cat, prod, loteId, nomes] of [['eletro', 'uaf002', 'el04', ['EL04']], ['mala', 'b045.18', 'ml27', ['ML25', 'ML27']]]) {
    const { estado, gravacoes, avisos } = await abrir(cat)
    assert.deepEqual(titulos(), ROTULOS, `${cat}: 9 colunas antes dos lotes`)
    assert.deepEqual(colunasLote(), nomes)
    assert.equal(cabecalho().at(-1).nextElementSibling.className, 'lote-nome lote-inicio', `${cat}: o 1º lote logo depois da Reposição`)
    assert.equal(estado.colunasGrade, 9 + nomes.length * 2)
    for (const tr of linhas()) {
      assert.equal(tr.children.length, 9 + nomes.length * 2)
      assert.equal(tr.children[9].className, 'lote-quant-cell lote-inicio')
    }
    const { cab } = gradeSemDuimpNcm(estado, cat)
    assert.deepEqual(cab, [...ROTULOS, ...nomes.flatMap((l) => [`${l} Quant`, `${l} Total`])])
    const xlsx = celulasXlsx(await baixarLista(estado))
    assert.ok(xlsx.includes(`${nomes[0]} Total`) && !xlsx.some((t) => /DUIMP|NCM|26BR|8517/.test(t)), `${cat}: o arquivo sem DUIMP e NCM`)
    await quantGrava(estado, gravacoes, prod, loteId, 4)
    assert.equal(gravacoes.length, 1)
    semDuimpNcm(gravacoes, cat)
    assert.deepEqual(avisos, [], `${cat}: sem aviso do Vue`)
  }

  // ══════════════════════════════════ com o filtro por lote ligado (M-668: menu Lotes da barra; só o AG299)
  {
    const { estado, gravacoes, avisos } = await abrir('celular')
    const caixasDosLotes = [...document.querySelectorAll('[data-menu-lotes] input[data-opcao-filtro^="lote:"]')]
    assert.equal(caixasDosLotes.length, 4)
    for (const c of caixasDosLotes) {
      if (c.checked !== (c.dataset.opcaoFiltro === 'lote:ag299')) await clicar(c)
    }
    assert.equal(estado.filtroLigado('lote'), true)
    assert.deepEqual([colunasLote(), linhas().map((tr) => tr.dataset.produto)], [['AG299'], ['dg053.ci']], 'só o AG299 e as linhas dele')
    assert.deepEqual(titulos(), ROTULOS)
    assert.equal(cabecalho().at(-1).nextElementSibling.className, 'lote-nome lote-inicio')
    assert.deepEqual([estado.colunasGrade, somaColunas(), linha('dg053.ci').children.length], [12, 12, 12])
    const { cab, corpo } = gradeSemDuimpNcm(estado, 'filtro por lote')
    assert.deepEqual(cab, [...ROTULOS, 'AG299 Quant', 'AG299 Valor', 'AG299 Custo'])
    assert.deepEqual(corpo.length, 1)
    // A Quant e o Valor gravam como antes (a linha fica: tem quantidade no lote marcado).
    await quantGrava(estado, gravacoes, 'dg053.ci', 'ag299', 94)
    const n = gravacoes.length
    await sair(camposDoLote('dg053.ci', 'ag299')[0], '92')
    await espera(600)
    await tick()
    assert.deepEqual(gravacoes.slice(n), [{ rota: 'PUT /api/importacao/lotes/ag299/items', body: { product_id: 'dg053.ci', quantidade: 94, valor_usd: 92 } }])
    // Nenhuma linha: a linha vazia ocupa as colunas de agora (9 + o AG299).
    estado.search = 'nao-existe'
    await tick()
    assert.deepEqual([$('.estoque-grid tbody td').colSpan, somaColunas()], [12, 12])
    estado.search = ''
    await tick()
    semDuimpNcm(gravacoes, 'filtro por lote')
    assert.deepEqual(avisos, [])
  }

  // ══════════════════════════════════ com colunas escondidas no Layout (Cor, Custo e Reposição; depois, todas)
  {
    const { estado, gravacoes, avisos } = await abrir('celular')
    for (const c of ['cor', 'custo', 'reposicao']) await clicar($(`[data-campo="layout-${c}"]`))
    const VISIVEIS = ['Descrição', 'Produto modelo', 'Produto modelo fabricante', 'Código', 'Estoque', '30d']
    assert.deepEqual(titulos(), VISIVEIS)
    assert.equal(cabecalho().at(-1).nextElementSibling.className, 'lote-nome lote-inicio', 'o 1º lote logo depois da última à vista (30d)')
    assert.deepEqual([estado.colunasGrade, somaColunas()], [6 + 12, 6 + 12])
    for (const tr of linhas()) {
      assert.equal(tr.children.length, 6 + 12)
      assert.equal(tr.children[6].className, 'lote-quant-cell lote-inicio')
    }
    const { cab } = gradeSemDuimpNcm(estado, 'colunas escondidas')
    assert.deepEqual(cab.slice(0, 7), [...VISIVEIS, 'AG001 Quant'])
    await quantGrava(estado, gravacoes, 'dg054.ci', 'ag300', 6)
    // A linha vazia com as colunas de agora.
    estado.search = 'nao-existe'
    await tick()
    assert.deepEqual([$('.estoque-grid tbody td').colSpan, somaColunas()], [18, 18])
    estado.search = ''
    await tick()
    // Limpar (Layout): só a Descrição nas da esquerda. M-668 (08/12/2026): não esconde lote (os 4 continuam).
    await clicar($('[data-acao="layout-limpar"]'))
    const LOTES = ['AG001', 'AG299', 'AG300', 'i30']
    assert.deepEqual([titulos(), colunasLote(), document.querySelectorAll('.estoque-grid thead tr').length], [['Descrição'], LOTES, 2])
    assert.deepEqual([estado.colunasGrade, linhas()[0].children.length], [1 + 12, 1 + 12])
    assert.deepEqual(gradeSemDuimpNcm(estado, 'Layout limpo').cab.slice(0, 2), ['Descrição', 'AG001 Quant'])
    // Sem lote à vista (menu Lotes: a Situação "Aberto" desmarcada; todos estão em aberto): uma linha só no cabeçalho.
    await clicar($('[data-menu-lotes] [data-opcao-filtro="situacao:aberto"]'))
    assert.deepEqual([titulos(), colunasLote(), document.querySelectorAll('.estoque-grid thead tr').length], [['Descrição'], [], 1])
    assert.deepEqual([estado.colunasGrade, linhas()[0].children.length], [1, 1])
    assert.deepEqual(gradeSemDuimpNcm(estado, 'Layout limpo, sem lote').cab, ['Descrição'])
    await clicar($('[data-menu-lotes] [data-opcao-filtro="situacao:aberto"]'))
    // Marcar todas: volta tudo, e a Quant grava como antes.
    await clicar($('[data-acao="layout-marcar-todas"]'))
    assert.deepEqual([titulos(), colunasLote()], [ROTULOS, ['AG001', 'AG299', 'AG300', 'i30']])
    await quantGrava(estado, gravacoes, 'dg055.ci', 'l001', 1)
    assert.equal(gravacoes.length, 2)
    semDuimpNcm(gravacoes, 'colunas escondidas')
    assert.deepEqual(avisos, [])
  }

  for (const a of montadas.splice(0)) a.unmount()
  console.log('importacao-m520: sem DUIMP e NCM (fonte, 3 departamentos, cabeçalho, células, Excel e arquivo); Quant, Valor e Custo gravam como antes, sem duimp nem ncm (a setinha saiu na M-740); filtro por lote e colunas escondidas ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
