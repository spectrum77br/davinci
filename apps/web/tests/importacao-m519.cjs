// Run from apps/web: node tests/importacao-m519.cjs
// M-519 (06/12/2026) — tela Compras (Celular, Eletro e Mala) só com os Simples de Compras = Sim. A
// regra é do servidor (GET /api/importacao/products e /categoria-counts; apps/api/tests/
// test_importacao_compras_m519.py). Aqui roda o <script setup> de verdade (API falsa) e renderiza a
// página (Vue SSR + jsdom):
//  - a linha de Compras desligado que fica pelo lote aberto (dica_compras) tem o ícone âmbar antes da
//    Descrição e a dica "Compras desligado; fica até o lote fechar" (com o nome inteiro em cima); as
//    outras, sem ícone, com a dica de antes (só o nome; sem nome, sem dica);
//  - a contagem da barra, o Excel da lista e a Cotação do Celular saem das linhas que o servidor
//    manda: com a linha desligada fora da resposta (lote fechado), ela sai das três na releitura;
//  - Mala e Eletro iguais (a dica e a contagem); nada é apagado pela tela (nenhum DELETE).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { JSDOM } = require('jsdom')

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
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem(),
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}

// ─── a página ──────────────────────────────────────────────────────────────────
const filename = path.resolve(__dirname, '../pages/importacao.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [], 'SFC parse')
const script = compileScript(descriptor, { id: 'importacao', inlineTemplate: false })
const tpl = compileTemplate({
  source: descriptor.template.content, filename, id: 'importacao',
  compilerOptions: { isTS: true, bindingMetadata: script.bindings },
})
assert.deepEqual(tpl.errors, [], 'template compila')
const render = {}
new Function('exports', 'require', transpile(tpl.code))(render, require)
const codigo = transpile(script.content).replace(/import\.meta\.client/g, 'false')

const icone = { render: () => Vue.h('i') }
const VUE_DA_PAGINA = { ...Vue, onMounted: () => {} }
function requerer(nome) {
  if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
  if (nome === 'vue') return VUE_DA_PAGINA
  return LIBS[nome] || require(nome)
}
const AUTO = ['definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'useRouter', 'useToasts', 'onBeforeUnmount']
function componente(g) {
  const valores = {
    definePageMeta: () => {},
    useApi: () => ({ api: g.api, url: (u) => u }),
    useAuthStore: () => g.auth,
    useRoute: () => ({ query: { cat: g.cat } }),
    useRouter: () => ({ replace: async () => {} }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    onBeforeUnmount: () => {},
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...AUTO, codigo)(requerer, mod, mod.exports, ...AUTO.map((n) => valores[n]))
  return { ...mod.exports.default, render: render.render }
}

// ─── API falsa ───────────────────────────────────────────────────────────────────
const DICA = 'Compras desligado; fica até o lote fechar'
const produto = (id, o = {}) => ({
  id, sku: o.codigo_estoque || id, modelo_bling: `Produto ${id}`, categoria: 'celular', fornecedor: null, modelo_china: null,
  cor_china: null, fechamento: null, tsa: null, cor: null, custo_bling: '560.00', estoque_bling: 0, vendas_30d: 0,
  estoque_partes: null, duimp: null, ncm: null, nome_gerado: '', bling_sync_status: null, bling_sync_marked_at: null,
  bling_product_id: null, bling_sync_error: null, bling_sync_attempted_at: null, bling_sync_done_at: null,
  lote_quantidades: {}, valor_usd: null, valor_brl_realizado: null, frete_type: 'regular', lote_valores_usd: {},
  lote_custos_manuais: {}, lote_target_skus: {}, lote_item_ids: {}, codigo_estoque: null, nome_estoque: null,
  china: null, produto_modelo: null, produto_modelo_fabricante: null, centro_custo: null, dica_compras: null, ...o,
})
const lote = (id, nome, o = {}) => ({
  id, nome, abertura: '2026-11-01', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0,
  prazo: 113, is_aberto: true, transportadora: 'king', taxa: 5.6, frete_pct: 0.18, adicional: 12,
  bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0,
  di_numero: null, tem_simulacao_pdf: false, tem_di_pdf: false, di_pagamento: null, ...o,
})

function apiFalsa(cat, servidor, chamadas) {
  return async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    chamadas.push(`${metodo} ${url}`)
    const rota = url.split('?')[0]
    if (rota === '/api/importacao/config') return { categoria: cat, tempo_reposicao: 30, tempo_estoque: 30 }
    if (rota === '/api/importacao/products' && metodo === 'GET') return servidor.produtos.map((p) => JSON.parse(JSON.stringify(p)))
    if (rota === '/api/importacao/lotes' && metodo === 'GET') return servidor.lotes.map((l) => ({ ...l }))
    if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
    if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
    if (rota === '/api/importacao/categoria-counts') return { ...servidor.contagem }
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 7, previsto: '0', realizado: '0', saldo: '0', quantidade: 0 } }
    if (rota === '/api/importacao/cotacao/params') return { categoria: cat, taxa_cambio: 5.1, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
    if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
    throw new Error(`API não esperada: ${metodo} ${url}`)
  }
}
const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }

function app(C, setup) {
  const a = Vue.createSSRApp({ ...C, ...(setup ? { setup } : {}) })
  a.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
  // M-803 (11/12/2026): + o Gerente da Compras (a 1ª aba de cima), só o dublê.
  for (const nome of ['CertificacoesPainel', 'ImportacaoCaixas', 'ImportacaoLotePainel', 'ImportacaoLotes', 'GerenteArea']) {
    a.component(nome, { render: () => null })
  }
  return a
}
async function abrir({ cat, produtos, lotes }) {
  const chamadas = []
  const servidor = { produtos, lotes, contagem: { celular: 0, eletro: 0, mala: 0, [cat]: produtos.length } }
  const C = componente({ cat, auth: ADMIN, api: apiFalsa(cat, servidor, chamadas) })
  const caixa = { estado: null }
  const avisos = []
  const a = app(C, async (p, ctx) => {
    const s = await C.setup(p, ctx)
    caixa.estado = Vue.proxyRefs(s)
    return s
  })
  a.config.warnHandler = (msg) => avisos.push(msg)
  await renderToString(a)
  assert.deepEqual(avisos, [], `${cat}: render sem aviso do Vue`)
  assert.equal(caixa.estado.errorText, null, `${cat}: loadAll sem erro`)
  const desenhar = async () => new JSDOM(await renderToString(app(C, () => caixa.estado)), { pretendToBeVisual: true }).window.document
  return { estado: caixa.estado, servidor, chamadas, desenhar }
}

const texto = (el) => el.textContent.replace(/\s+/g, ' ').trim()
function linhas(doc) {
  const tabela = doc.querySelector('table.estoque-grid')
  assert.ok(tabela, 'grade da sub-aba Compras')
  const cab = [...tabela.querySelector('thead > tr').children].map(texto)
  const iCodigo = cab.indexOf('Código')
  assert.ok(iCodigo > 0, 'coluna Código')
  const porCodigo = {}
  for (const tr of tabela.querySelectorAll('tbody > tr')) porCodigo[texto(tr.children[iCodigo])] = tr
  return porCodigo
}
function excelPorCodigo(estado) {
  const [cab, ...corpo] = estado.linhasExcelLista()
  const i = cab.indexOf('Código')
  return corpo.map((l) => l[i])
}

;(async () => {
  // ══════════════════════════════ Celular: a dica, a contagem, o Excel e a Cotação
  {
    const ag299 = lote('ag299', 'AG299')
    const produtos = [
      produto('p53', { nome_estoque: 'Uranyx A17 Pro Max 12.128 - Laranja', cor: 'Laranja', codigo_estoque: 'dg053.ci', lote_quantidades: { ag299: 93 } }),
      // Compras desligado, com 40 no AG299 aberto: fica, com a dica.
      produto('p57', { nome_estoque: 'Uranyx A57 8.256 - Preto', cor: 'Preto', codigo_estoque: 'dg057.ci', lote_quantidades: { ag299: 40 }, dica_compras: DICA }),
      produto('p60', { nome_estoque: 'Uranyx A60 6.128 - Azul', cor: 'Azul', codigo_estoque: 'dg060.ci' }),
      // Sem nome no Estoque e com a dica: a dica sozinha.
      produto('p61', { nome_estoque: null, codigo_estoque: 'dg061.ci', lote_quantidades: { ag299: 5 }, dica_compras: DICA }),
    ]
    const { estado, servidor, chamadas, desenhar } = await abrir({ cat: 'celular', produtos, lotes: [ag299] })
    let doc = await desenhar()
    let grade = linhas(doc)
    assert.deepEqual(Object.keys(grade).sort(), ['dg053.ci', 'dg057.ci', 'dg060.ci', 'dg061.ci'])

    // A dica: ícone âmbar antes da Descrição e o texto na dica da célula (com o nome inteiro em cima).
    const desc57 = grade['dg057.ci'].children[0]
    const icone57 = desc57.querySelector('[data-dica-compras]')
    assert.ok(icone57, 'ícone na linha desligada')
    assert.equal(icone57.getAttribute('aria-label'), DICA)
    assert.equal(icone57.getAttribute('role'), 'img')
    assert.match(icone57.className, /text-amber-600/)
    assert.equal(desc57.title, `Uranyx A57 8.256 - Preto\n${DICA}`)
    assert.equal(texto(desc57), 'Uranyx A57 8.256', 'a Descrição continua a mesma')
    assert.equal(grade['dg061.ci'].children[0].title, DICA, 'sem nome: só a dica')
    for (const c of ['dg053.ci', 'dg060.ci']) {
      assert.equal(grade[c].children[0].querySelector('[data-dica-compras]'), null, `${c}: sem ícone`)
    }
    assert.equal(grade['dg053.ci'].children[0].title, 'Uranyx A17 Pro Max 12.128 - Laranja', 'a dica de antes')
    assert.doesNotMatch(texto(doc.querySelector('table.estoque-grid')), /Bling|Tabela de Preços/)

    // Contagem da barra, Excel da lista e Cotação do Celular: as 4 linhas que o servidor mandou.
    assert.equal(texto(doc.querySelector('[data-contagem]')), '4 produtos · 1 lote')
    assert.deepEqual(excelPorCodigo(estado).sort(), ['dg053.ci', 'dg057.ci', 'dg060.ci', 'dg061.ci'])
    estado.tab = 'cotacao'
    await Vue.nextTick()
    doc = await desenhar()
    const skusCotacao = () => [...doc.querySelectorAll('table.tabela-padrao tbody > tr')].map((tr) => texto(tr.children[1]))
    assert.deepEqual(skusCotacao().sort(), ['dg053.ci', 'dg057.ci', 'dg060.ci', 'dg061.ci'])

    // O AG299 fecha: o servidor não manda mais as desligadas — saem da contagem, do Excel e da Cotação.
    servidor.produtos = servidor.produtos.filter((p) => !p.dica_compras)
    servidor.lotes = [lote('ag299', 'AG299', { fechamento: '2026-12-06', is_aberto: false })]
    servidor.contagem.celular = 2
    // A releitura olha o documento (aba à vista, cursor, janela aberta): o da tela desenhada.
    globalThis.document = doc
    assert.equal(await estado.releituraAutomatica(), 'relida', 'Cotação relê')
    doc = await desenhar()
    assert.deepEqual(skusCotacao().sort(), ['dg053.ci', 'dg060.ci'])
    estado.tab = 'mala'
    await Vue.nextTick()
    assert.equal(await estado.releituraAutomatica(), 'relida', 'Compras relê')
    delete globalThis.document
    doc = await desenhar()
    assert.deepEqual(Object.keys(linhas(doc)).sort(), ['dg053.ci', 'dg060.ci'])
    // O AG299 fechado continua na grade (sem filtro de lote); só os produtos mudam.
    assert.equal(texto(doc.querySelector('[data-contagem]')), '2 produtos · 1 lote')
    assert.deepEqual(excelPorCodigo(estado).sort(), ['dg053.ci', 'dg060.ci'])
    assert.equal(estado.countByCategoria.celular, 2)
    // A tela nunca apaga linha: nenhum DELETE (nem outra gravação) foi pedido.
    assert.deepEqual(chamadas.filter((c) => !c.startsWith('GET ')), [])
  }

  // ══════════════════════════════ Mala e Eletro: iguais
  for (const cat of ['mala', 'eletro']) {
    const el = lote(`${cat}1`, cat === 'mala' ? 'MA12' : 'EL06')
    const produtos = [
      produto(`${cat}-a`, { categoria: cat, nome_estoque: cat === 'mala' ? 'Mala Listrada 20' : 'Airfryer 110V', codigo_estoque: cat === 'mala' ? 'b113.20.ci' : 'uaf001m1.110' }),
      produto(`${cat}-b`, {
        categoria: cat, nome_estoque: cat === 'mala' ? 'Mala Trio 115' : 'Cafeteira 220V', codigo_estoque: cat === 'mala' ? 'b115.20.ci' : 'uco001m1.220',
        lote_quantidades: { [el.id]: 12 }, dica_compras: DICA,
      }),
    ]
    const { estado, desenhar } = await abrir({ cat, produtos, lotes: [el] })
    const doc = await desenhar()
    const grade = linhas(doc)
    const [comDica] = Object.values(grade).filter((tr) => tr.querySelector('[data-dica-compras]'))
    assert.ok(comDica, `${cat}: a linha desligada tem o ícone`)
    assert.ok(comDica.children[0].title.endsWith(`\n${DICA}`), `${cat}: a dica`)
    assert.equal(Object.values(grade).filter((tr) => tr.querySelector('[data-dica-compras]')).length, 1, `${cat}: só nela`)
    assert.equal(texto(doc.querySelector('[data-contagem]')), '2 produtos · 1 lote', `${cat}: contagem`)
    assert.equal(estado.linhasExcelLista().length, 3, `${cat}: Excel com as 2 linhas`)
  }

  console.log('PASS: M-519 — dica de Compras desligado na Descrição; contagem, Excel e Cotação só com as linhas à vista')
})().catch((e) => { console.error(e); process.exitCode = 1 })
