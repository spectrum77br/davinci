// Run from apps/web: node tests/importacao-m410.cjs
// M-410 (03/12/2026) — Importação: o Layout ganha "Lote", com "Filtrar" pelos lotes em aberto. A página
// montada DE VERDADE no jsdom (API falsa, as caixas de verdade, os menus sempre abertos no fim do body):
//  - a linha "Lote": a caixinha só esconde as colunas dos lotes em aberto; o nome e o "Filtrar" abrem e
//    fecham a caixa; só os lotes em aberto, pelo id, em maiúsculas, na ordem das colunas;
//  - um, dois, todos e nenhum marcado; a contagem; o Layout cheio; a tabela que não estica;
//  - Mala sem lote em aberto: Limpar e Marcar todas não mudam nada;
//  - nomes iguais; renomear, criar, fechar, reabrir e excluir com o filtro ligado;
//  - com a busca e a Reposição; "Limpar filtro"; trocar de departamento zera;
//  - zerar a Quant digitando: a linha não some (nem com o lote mudando por fora); some na releitura;
//  - a coluna que sai da tela com gravação pendente grava antes;
//  - os dois Excel; o painel do lote continua, com o cursor no campo dele;
//  - M-473 (04/12/2026): arrastar a linha do Layout com o ponteiro, com os lotes relidos no meio.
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
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function lib(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, require)
  return mod.exports
}
const F = lib('../lib/importacaoFiltros.ts')
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': lib('../lib/date.ts'),
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': lib('../lib/tituloLimpo.ts'),
  '~/lib/planilhaXlsx': lib('../lib/planilhaXlsx.ts'),
  '~/lib/importacaoFiltros': F,
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem({ onMounted: Vue.onMounted, localStorage }), // M-473
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}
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

// ═══════════════════════════════════════════ as regras e o estilo
{
  const lotes = [{ id: 'a', nome: 'ag299', is_aberto: true }, { id: 'b', nome: 'EL03', is_aberto: false }, { id: 'c', nome: 'ag299', is_aberto: true }]
  assert.deepEqual(F.opcoesDeLotes(lotes), [{ valor: 'a', rotulo: 'AG299' }, { valor: 'c', rotulo: 'AG299' }], 'só os em aberto, pelo id')
  assert.equal(F.SEM_LOTE_ABERTO, 'Nenhum lote em aberto')
  const css = compileStyle({ source: PAGINA.descriptor.styles.map((s) => s.content).join('\n'), filename: 'x.vue', id: 'data-v-x', scoped: true })
  assert.match(css.code, /\.estoque-grid\.grade-justa\[data-v-x\] \{\s*min-width: 0;\s*\}/, 'a tabela fica na largura das colunas')
  // Em janela baixa, o menu Layout rola por dentro até "Lotes fechados": a altura é a que cabe embaixo do botão.
  assert.match(PAGINA.descriptor.template.content, /data-menu-layout\s[^>]*overflow-y-auto[^>]*style="max-height: max\(240px, var\(--reka-popover-content-available-height\)\)"/)
}

// ═══════════════════════════════════════════ o servidor de mentira
const produto = (id, o = {}) => ({
  id, sku: `${id}.ci`, modelo_bling: id, custo_bling: '630.00', estoque_bling: 74, vendas_30d: 10, estoque_partes: null, cor: null,
  duimp: null, ncm: null, lote_quantidades: {}, lote_valores_usd: {}, lote_custos_manuais: {}, lote_target_skus: {}, lote_item_ids: {},
  valor_usd: null, frete_type: 'regular', codigo_estoque: `${id}.ci`, nome_estoque: `Celular ${id}`, china: null, produto_modelo: null,
  produto_modelo_fabricante: null, centro_custo: null, ...o,
})
const lote = (id, nome, o = {}) => ({
  id, nome, abertura: '2026-11-30', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0, prazo: null,
  taxa: 5.6, frete_pct: 0.18, adicional: 12, ...o, is_aberto: !o.fechamento,
})
const FECHADO = { fechamento: '2026-09-01' }
// EXEMPLO (03/12): Celular com AG001, AG299, AG300 e I30; só AG300 = 7 produtos e 223 peças.
const DO_AG300 = [93, 40, 30, 25, 20, 10, 5]
function novoServidor() {
  return {
    celular: {
      lotes: [lote('l001', 'AG001'), lote('l232', 'AG232', FECHADO), lote('l299', 'AG299'), lote('l300', 'ag300'), lote('i30', 'I30', { taxa: null, frete_pct: null })],
      produtos: Array.from({ length: 68 }, (_, i) => produto(`c${String(i).padStart(2, '0')}`, {
        // c00…c06 no AG300 (o c00 vende mais do que tem: Reposição em falta); c05…c14 no AG299; c20 no AG001 (−3); o resto, no AG232.
        vendas_30d: i === 0 ? 316 : 10,
        lote_quantidades: i < 7 ? { l300: DO_AG300[i], ...(i > 4 ? { l299: 2 } : { l299: 0 }) } : i < 15 ? { l299: 4 } : i === 20 ? { l001: -3 } : { l232: 1 },
      })),
    },
    eletro: {
      lotes: ['EL01', 'EL02', 'EL03'].map((n) => lote(n, n, FECHADO)).concat(['EL04', 'EL05', 'EL06'].map((n) => lote(n, n))),
      produtos: [produto('e1', { lote_quantidades: { EL04: 5 } }), produto('e2', { lote_quantidades: { EL01: 5 } })],
    },
    mala: { lotes: [lote('ml25', 'ML25', FECHADO), lote('ml26', 'ML26', FECHADO)], produtos: [produto('m1', { lote_quantidades: { ml25: 5 } }), produto('m2')] },
  }
}
const copia = (x) => JSON.parse(JSON.stringify(x))
const montadas = []
async function abrir() {
  for (const a of montadas.splice(0)) a.unmount()
  document.body.innerHTML = ''
  const servidor = novoServidor()
  const chamadas = []
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const [rota, qs] = url.split('?')
    const cat = new URLSearchParams(qs).get('categoria')
    if (metodo !== 'GET') chamadas.push({ rota: `${metodo} ${rota}`, body: opts.body, colunas: colunas() })
    if (/^\/api\/importacao\/lotes\/[^/]+\/items$/.test(rota)) {
      const id = rota.split('/')[4]
      const p = Object.values(servidor).flatMap((s) => s.produtos).find((x) => x.id === opts.body.product_id)
      if ('valor_usd' in opts.body) p.lote_valores_usd[id] = opts.body.valor_usd
      p.lote_quantidades[id] = opts.body.quantidade
      if (!opts.body.quantidade) { delete p.lote_quantidades[id]; return { quantidade: 0 } }
      return { item_id: `i-${p.id}-${id}`, quantidade: opts.body.quantidade }
    }
    if (rota === '/api/importacao/lotes' && metodo === 'POST') {
      const l = lote(`n-${opts.body.nome}`, opts.body.nome)
      servidor[opts.body.categoria].lotes.unshift(l)
      return copia(l)
    }
    assert.equal(metodo, 'GET', url)
    if (rota === '/api/importacao/config') return { categoria: cat, tempo_reposicao: 30, tempo_estoque: 30 }
    if (rota === '/api/importacao/products') return copia(servidor[cat].produtos)
    if (rota === '/api/importacao/lotes') return copia(servidor[cat].lotes)
    if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
    if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
    if (rota === '/api/importacao/categoria-counts') return { celular: 68, eletro: 19, mala: 371 }
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 15 } }
    if (rota === '/api/importacao/cotacao/params') return { categoria: cat, taxa_cambio: 5.7, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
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
    useRoute: () => ({ query: {} }),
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
  app.component('ImportacaoLotePainel', { props: ['lote', 'produtos', 'pecas'], render() { return Vue.h('aside', { 'data-painel': this.lote.id }, [`${this.produtos} produtos ${this.pecas} peças`, Vue.h('input', { 'data-lote': this.lote.id })]) } })
  const avisos = []
  app.config.warnHandler = (m) => avisos.push(m)
  app.mount(raiz)
  montadas.push(app)
  await tick()
  return { raiz, estado, servidor, chamadas, avisos }
}

// ─── o que está na tela ───────────────────────────────────────────────────────
const $ = (s) => document.querySelector(s)
const colunas = () => [...document.querySelectorAll('.estoque-grid th.lote-nome')].map((th) => texto(th).toUpperCase())
const linhas = () => [...document.querySelectorAll('.estoque-grid tr[data-produto]')].map((tr) => tr.dataset.produto)
const contagem = () => texto($('[data-contagem]'))
const layoutCheio = () => $('[data-acao="layout"]').classList.contains('bg-primary')
const clicar = async (el) => { el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const caixa = () => $('[data-caixa-filtro="lote"]')
const opcoes = () => [...caixa().querySelectorAll('input[type="checkbox"]')]
const nomes = () => opcoes().map((c) => texto(c.closest('label')))
const marcadas = () => opcoes().filter((c) => c.checked).map((c) => texto(c.closest('label')))
const marcar = async (...ids) => { // deixa marcados só estes lotes
  for (const c of opcoes()) if (c.checked !== ids.includes(c.dataset.opcaoFiltro.slice(5))) await clicar(c)
}
const quant = (prod, loteId) => {
  const i = [...document.querySelectorAll('.estoque-grid th.lote-nome [data-lote-nome]')].findIndex((b) => b.dataset.loteNome === loteId)
  return document.querySelectorAll(`tr[data-produto="${prod}"] .lote-quant-cell input`)[i]
}
const digitar = async (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }
const aba = (nome) => [...document.querySelectorAll('.abas-padrao')[0].children].find((b) => texto(b) === nome)
const VAZIA = 'Nenhum produto com esse filtro. Limpar filtro'
const TODAS = ['AG001', 'AG232', 'AG299', 'AG300', 'I30']

;(async () => {
  // ══════════════════════════════════ a linha "Lote", a caixa e os exemplos do Celular
  {
    const { estado, avisos } = await abrir()
    const linha = $('[data-layout-item="lote"]')
    assert.deepEqual([...document.querySelectorAll('[data-layout-item]')].map((l) => l.dataset.layoutItem).slice(-3), ['reposicao', 'lote', 'lotes_fechados'])
    const marca = linha.querySelector('[data-campo="layout-lote"]')
    const [nome, filtrar] = linha.querySelectorAll('button')
    assert.deepEqual([marca.checked, texto(nome), texto(filtrar), linha.classList.contains('h-6')], [true, 'Lote', 'Filtrar', true])
    assert.ok($('[data-menu-layout]').classList.contains('w-64'), 'menu de 256px')
    assert.deepEqual([colunas(), contagem(), layoutCheio()], [TODAS, '68 produtos · 5 lotes', false], 'nasce marcada: a tela como hoje')
    // O nome e o "Filtrar" abrem e fecham a caixa, logo abaixo; a caixinha não muda.
    assert.equal(caixa(), null)
    await clicar(nome)
    assert.equal(caixa().previousElementSibling, linha)
    await clicar(nome)
    assert.equal(caixa(), null, 'o nome fecha')
    await clicar(filtrar)
    assert.ok(caixa())
    await clicar(nome)
    assert.equal(caixa(), null)
    await clicar(nome)
    assert.equal(marca.checked, true, 'só a caixinha marca e desmarca')
    assert.deepEqual([...caixa().querySelectorAll('button')].map(texto), ['Marcar todas', 'Limpar'])
    assert.deepEqual(nomes(), ['AG001', 'AG299', 'AG300', 'I30'], 'só os em aberto, em maiúsculas, na ordem das colunas')
    assert.equal(opcoes().every((c) => c.checked), true)

    // ── um: só a coluna e os produtos dele; os fechados também saem; a tabela não estica.
    await marcar('l300')
    assert.deepEqual([colunas(), contagem()], [['AG300'], '7 produtos · 1 lote'], 'EXEMPLO: só AG300')
    assert.deepEqual(linhas(), ['c00', 'c01', 'c02', 'c03', 'c04', 'c05', 'c06'])
    assert.equal(linhas().reduce((s, p) => s + Number(quant(p, 'l300').value), 0), 223, 'EXEMPLO: 223 peças')
    assert.deepEqual([texto(filtrar), filtrar.classList.contains('font-bold'), layoutCheio()], ['Filtro ligado', true, true])
    assert.ok($('.estoque-grid').classList.contains('grade-justa'))
    assert.equal($('[data-campo="layout-lotes_fechados"]').checked, true, '"Lotes fechados" continua marcada')
    // ── dois: em algum dos dois; volta a esticar.
    await marcar('l299', 'l300')
    assert.deepEqual([colunas(), contagem(), $('.estoque-grid').classList.contains('grade-justa')], [['AG299', 'AG300'], '15 produtos · 2 lotes', false])
    // Quant negativa também é diferente de zero.
    await marcar('l001')
    assert.deepEqual([linhas(), contagem()], [['c20'], '1 produto · 1 lote'])
    // ── nenhum: nenhuma coluna de lote e a mensagem (o colspan conta as colunas à vista); limpa este também.
    await clicar($('[data-acao="lote-limpar"]'))
    assert.deepEqual([colunas(), linhas(), contagem()], [[], [], '0 produtos · 0 lotes'])
    const td = $('.estoque-grid tbody td')
    assert.deepEqual([texto(td), td.colSpan], [VAZIA, $('.estoque-grid thead tr').children.length])
    assert.ok($('.estoque-grid').classList.contains('grade-justa'))
    await clicar(td.querySelector('button'))
    assert.deepEqual([colunas(), contagem(), layoutCheio(), caixa()], [TODAS, '68 produtos · 5 lotes', false, null])
    // ── todos: como sem filtro, com os fechados.
    await clicar(nome)
    await marcar('l300')
    await clicar($('[data-acao="lote-marcar-todas"]'))
    assert.deepEqual([colunas(), contagem(), texto(filtrar)], [TODAS, '68 produtos · 5 lotes', 'Filtrar'])
    // ── soma com a busca e com a Reposição (e).
    await marcar('l300')
    estado.definirDesmarcadas('reposicao', ['sobra', 'sem_dado'])
    await tick()
    assert.deepEqual(linhas(), ['c00'], 'AG300 e em falta')
    estado.definirDesmarcadas('reposicao', [])
    estado.search = 'c03'
    await tick()
    assert.deepEqual(linhas(), ['c03'])
    estado.search = 'c30'
    await tick()
    assert.deepEqual([linhas(), texto($('.estoque-grid tbody td'))], [[], VAZIA], 'c30 não está no AG300')
    estado.search = ''
    await tick()

    // ── a caixinha "Lote" esconde as colunas dos em aberto; o filtro das linhas continua.
    await clicar(marca)
    assert.deepEqual([colunas(), contagem()], [[], '7 produtos · 0 lotes'])
    await clicar($('[data-acao="lote-marcar-todas"]'))
    assert.deepEqual([colunas(), contagem()], [['AG232'], '68 produtos · 1 lote'], 'sem filtro: os fechados à vista')
    await clicar($('[data-campo="layout-lotes_fechados"]'))
    assert.deepEqual([colunas(), contagem()], [[], '68 produtos · 0 lotes'])
    assert.equal(localStorage.getItem('importacao.colunasOcultas'), 'lote,lotes_fechados', 'chave própria, na de sempre')
    // Vale nos 3 departamentos; "Marcar todas" traz de volta.
    await clicar(aba('Eletro'))
    assert.deepEqual(colunas(), [])
    await clicar($('[data-acao="layout-marcar-todas"]'))
    assert.deepEqual([colunas(), localStorage.getItem('importacao.colunasOcultas')], [['EL01', 'EL02', 'EL03', 'EL04', 'EL05', 'EL06'], ''])
    assert.deepEqual(avisos, [], 'sem aviso do Vue')
  }

  // ══════════════════════════════════ Eletro e Mala; trocar de departamento zera
  {
    await abrir()
    const abreCaixa = () => clicar($('[data-layout-item="lote"] [data-nome-lote]'))
    await abreCaixa()
    await marcar('l300')
    await clicar(aba('Eletro'))
    assert.deepEqual([caixa(), layoutCheio(), contagem()], [null, false, '2 produtos · 6 lotes'], 'zerou')
    await abreCaixa()
    assert.deepEqual(nomes(), ['EL04', 'EL05', 'EL06'], 'EXEMPLO: EL01 a EL03 são fechados')
    await clicar(aba('Mala'))
    await abreCaixa()
    // EXEMPLO: Mala sem lote em aberto.
    const vazio = () => [[...caixa().querySelectorAll('button')].map(texto), opcoes().length, texto(caixa()).includes('Nenhum lote em aberto'), contagem(), colunas(), layoutCheio(), texto($('[data-filtrar="lote"]'))]
    const antes = vazio()
    assert.deepEqual(antes, [['Marcar todas', 'Limpar'], 0, true, '2 produtos · 2 lotes', ['ML25', 'ML26'], false, 'Filtrar'])
    assert.ok([...caixa().querySelectorAll('.text-muted-foreground')].some((e) => texto(e) === 'Nenhum lote em aberto'), 'cinza')
    for (const a of ['lote-limpar', 'lote-marcar-todas', 'lote-limpar']) {
      await clicar($(`[data-acao="${a}"]`))
      assert.deepEqual(vazio(), antes, `${a}: nada muda`)
    }
    await clicar(aba('Celular'))
    assert.deepEqual([contagem(), layoutCheio()], ['68 produtos · 5 lotes', false])
  }

  // ══════════════════════════════════ nomes iguais, renomear, criar, fechar, reabrir e excluir com o filtro ligado
  {
    const { estado, servidor } = await abrir()
    await clicar($('[data-nome-lote]'))
    const servidorLote = (id) => servidor.celular.lotes.find((l) => l.id === id)
    // O que o painel devolve (a resposta do servidor).
    const muda = async (id, o) => {
      Object.assign(servidorLote(id), o, 'fechamento' in o ? { is_aberto: !o.fechamento } : {})
      if ('fechamento' in o) estado.aoMudarFechamento(copia(servidorLote(id)))
      else estado.aoAtualizarLote(copia(servidorLote(id)))
      await tick()
    }
    await marcar('l300')
    // Renomear: a marca é do lote (pelo id), mesmo com o nome igual ao de outro.
    await muda('l300', { nome: 'ag299' })
    assert.deepEqual([nomes(), marcadas(), contagem()], [['AG001', 'AG299', 'AG299', 'I30'], ['AG299'], '7 produtos · 1 lote'])
    await muda('l300', { nome: 'AG300' })
    // Criar: entra marcado; as linhas não mudam.
    globalThis.prompt = () => 'ag301'
    await estado.addLote()
    await tick()
    assert.deepEqual([marcadas(), colunas(), contagem()], [['AG301', 'AG300'], ['AG301', 'AG300'], '7 produtos · 2 lotes'])
    // Fechar um marcado: sai da lista, das colunas e das linhas; o outro marcado fica.
    await muda('l300', FECHADO)
    assert.deepEqual([nomes(), colunas(), linhas()], [['AG301', 'AG001', 'AG299', 'I30'], ['AG301'], []])
    // Fechar o último marcado: o filtro zera (os fechados voltam à vista).
    await muda('n-ag301', FECHADO)
    assert.deepEqual([marcadas(), layoutCheio(), contagem()], [['AG001', 'AG299', 'I30'], false, '68 produtos · 6 lotes'])
    // Reabrir: entra marcado.
    await muda('l300', { fechamento: null })
    assert.deepEqual([marcadas(), layoutCheio()], [['AG001', 'AG299', 'AG300', 'I30'], false])
    // Fechar um desmarcado: o filtro continua; aberto de novo, continua desmarcado.
    await marcar('l300')
    await muda('l299', FECHADO)
    assert.deepEqual([nomes(), colunas(), contagem()], [['AG001', 'AG300', 'I30'], ['AG300'], '7 produtos · 1 lote'])
    await muda('l299', { fechamento: null })
    assert.deepEqual([marcadas(), contagem()], [['AG300'], '7 produtos · 1 lote'])
    // Excluir o único marcado: zera. Com nada marcado por escolha, excluir outro não zera.
    servidor.celular.lotes = servidor.celular.lotes.filter((l) => l.id !== 'l300')
    estado.aoExcluirLote({ id: 'l300' })
    await tick()
    assert.deepEqual([marcadas(), layoutCheio(), contagem()], [['AG001', 'AG299', 'I30'], false, '68 produtos · 5 lotes'])
    await clicar($('[data-acao="lote-limpar"]'))
    servidor.celular.lotes = servidor.celular.lotes.filter((l) => l.id !== 'i30')
    estado.aoExcluirLote({ id: 'i30' })
    await tick()
    assert.deepEqual([marcadas(), contagem()], [[], '0 produtos · 0 lotes'])
    // Sem nenhum lote em aberto, o filtro nunca fica ligado (nem volta depois).
    await muda('l001', FECHADO)
    await muda('l299', FECHADO)
    assert.deepEqual([opcoes().length, layoutCheio(), contagem()], [0, false, '68 produtos · 4 lotes'])
    await muda('l299', { fechamento: null })
    assert.deepEqual([marcadas(), layoutCheio()], [['AG299'], false])
  }

  // ══════════════════════════════════ digitando com o filtro ligado
  {
    const { estado, servidor, chamadas } = await abrir()
    await clicar($('[data-nome-lote]'))
    await marcar('l300')
    await clicar($('[data-nome-lote]'))
    // Zerar a Quant do AG300 (letra a letra): a linha e o campo ficam, gravam, e a linha sai na releitura.
    const campo = quant('c01', 'l300')
    await digitar(campo, '4')
    await digitar(campo, '')
    assert.ok(quant('c01', 'l300') === campo && linhas().length === 7, 'a linha não some')
    await espera(500)
    await tick()
    assert.deepEqual(chamadas.map((c) => [c.rota, c.body]), [['PUT /api/importacao/lotes/l300/items', { product_id: 'c01', quantidade: 0 }]])
    assert.ok(quant('c01', 'l300') === campo && document.activeElement === campo, 'gravou, e a linha continua')
    assert.equal(await estado.releituraAutomatica(), 'campo', 'com o cursor, a releitura pula')
    // Um lote novo (de outra pessoa) com o cursor no campo: refaz o filtro sem tirar a linha do cursor.
    servidor.celular.lotes.push(lote('i31', 'I31'))
    await estado.loadLotesOnly()
    await tick()
    assert.deepEqual([colunas(), linhas().includes('c01'), quant('c01', 'l300') === campo, document.activeElement === campo], [['AG300', 'I31'], true, true, true])
    await digitar(campo, '9')
    await digitar(campo, '0')
    await digitar(quant('c02', 'l300'), '29')
    quant('c02', 'l300').blur()
    await espera(500)
    await tick()
    assert.equal(linhas().length, 7, 'foi para outra linha e digitou: até a releitura, a zerada fica')
    assert.equal(await estado.releituraAutomatica(), 'relida')
    await tick()
    assert.deepEqual(linhas(), ['c00', 'c02', 'c03', 'c04', 'c05', 'c06'], 'na releitura, sai')

    // A coluna que sai da tela com gravação pendente grava antes (a coluna ainda está lá quando grava).
    await clicar($('[data-nome-lote]'))
    const grava = async (esconder) => {
      const n = chamadas.length
      await digitar(quant('c02', 'l300'), '31')
      quant('c02', 'l300').blur()
      assert.equal(chamadas.length, n, 'ainda não gravou')
      await esconder()
      assert.deepEqual(chamadas.slice(n).map((c) => [c.rota, c.body.quantidade, c.colunas.includes('AG300')]), [['PUT /api/importacao/lotes/l300/items', 31, true]])
      assert.ok(!colunas().includes('AG300'))
      await espera(500)
      assert.equal(chamadas.length, n + 1, 'uma vez só')
      assert.equal(Object.keys(estado.saveTimers).length, 0)
    }
    await grava(() => clicar(opcoes().find((c) => c.dataset.opcaoFiltro === 'lote:l300')))
    await marcar('l300')
    await grava(() => clicar($('[data-campo="layout-lote"]')))
    await clicar($('[data-campo="layout-lote"]'))
    // Um lote que fecha por fora com o cursor no Valor: sai do campo (o navegador grava ao sair) antes de a coluna sumir.
    const valor = document.querySelector('tr[data-produto="c02"] input[data-lote="l300"]')
    await marcar('l300', 'i31')
    valor.focus()
    valor.value = '91,5'
    valor.addEventListener('blur', () => valor.dispatchEvent(new window.Event('change', { bubbles: true })), { once: true }) // o jsdom não dispara
    Object.assign(servidor.celular.lotes.find((l) => l.id === 'l300'), { fechamento: '2026-12-03', is_aberto: false })
    await estado.loadLotesOnly()
    await tick()
    assert.deepEqual(colunas(), ['I31'])
    assert.deepEqual(chamadas.at(-1).body, { product_id: 'c02', quantidade: 31, valor_usd: 91.5 })
  }

  // ══════════════════════════════════ os dois Excel e o painel do lote
  {
    const { estado } = await abrir()
    await clicar($('[data-nome-lote]'))
    await clicar($('[data-lote-nome="l299"]'))
    await marcar('l300')
    assert.equal(estado.painelLote.id, 'l299', 'lote aberto no painel que sai da vista: o painel continua')
    assert.equal($('[data-painel]').dataset.painel, 'l299')
    await clicar($('[data-lote-nome="l300"]'))
    assert.equal(texto($('[data-painel="l300"]')), '7 produtos 223 peças', 'igual à aba Lote')
    // Digitando no painel (os campos dele têm o data-lote dos da grade), a coluna do lote sai da tela: o cursor fica.
    const doPainel = $('[data-painel="l300"] input')
    doPainel.focus()
    await marcar('l299')
    assert.deepEqual([colunas(), document.activeElement === doPainel], [['AG299'], true])
    await marcar('l300')
    await clicar($('[data-lote-nome="l300"]'))
    const excel = () => [...document.querySelectorAll('[data-excel-lote]')].map((r) => r.value)
    let lista = estado.linhasExcelLista()
    // M-520 (06/12/2026): sem DUIMP e NCM, o lote vem logo depois da Reposição.
    assert.deepEqual(lista[0].slice(-4), ['Reposição', 'AG300 Quant', 'AG300 Valor', 'AG300 Custo'])
    assert.deepEqual([lista.length, lista[1].at(-3)], [8, 93], 'as linhas e os lotes à vista')
    assert.deepEqual(excel(), ['l300'], '"Um lote": os lotes à vista')
    estado.escolherLoteExcel('l300')
    assert.equal(estado.podeBaixarExcel, true)
    await marcar('l299')
    assert.equal(estado.podeBaixarExcel, false, 'o lote escolhido saiu da vista')
    await clicar($('[data-acao="lote-limpar"]'))
    lista = estado.linhasExcelLista()
    assert.deepEqual([lista.length, lista[0].at(-1), excel(), $('[data-excel-modo="lote"]').disabled], [1, 'Reposição', [], true])
    await clicar($('[data-acao="lote-marcar-todas"]'))
    assert.deepEqual(excel(), ['l001', 'l232', 'l299', 'l300', 'i30'])
  }

  // ══════════════════════════════════ M-473: arrastar a linha do Layout, com os lotes relidos no meio
  {
    const { estado, servidor, chamadas, avisos } = await abrir()
    const CHAVE = 'importacao.colunasOrdem'
    const noMenu = () => [...document.querySelectorAll('[data-layout-item]')].map((l) => l.dataset.layoutItem)
    const titulos = () => [...document.querySelectorAll('.estoque-grid thead tr:first-child > th:not(.lote-nome)')].map(texto)
    const FABRICA = noMenu()
    const linha = (c) => $(`[data-layout-item="${c}"]`)
    // Cada linha do menu com 24px, na ordem em que estão.
    window.Element.prototype.getBoundingClientRect = function () {
      const i = [...(this.parentElement?.children ?? [])].indexOf(this)
      return { top: i * 24, height: 24, bottom: i * 24 + 24, left: 0, right: 240, width: 240 }
    }
    const meio = (c) => noMenu().indexOf(c) * 24 + 12
    const ponteiro = async (alvo, tipo, y) => {
      const e = new window.MouseEvent(tipo, { bubbles: true, cancelable: true, clientX: 10, clientY: y, button: 0 })
      alvo.dispatchEvent(Object.assign(e, { pointerId: 1, isPrimary: true }))
      await tick()
    }
    const traco = () => document.querySelector('.ordem-traco-antes')?.dataset.ordemItem

    estado.search = 'c0'
    await clicar($('[data-lote-nome="l299"]'))
    await clicar(linha('custo').querySelector('[data-filtrar]'))
    const digitada = quant('c00', 'l300')
    assert.ok(digitada)
    const [busca, antes] = [linhas(), linha('custo')]
    // Pela alça, na hora; o traço mostra onde entra; até soltar, nada muda nem grava.
    await ponteiro(linha('custo').querySelector('.ordem-alca'), 'pointerdown', meio('custo'))
    await ponteiro(window, 'pointermove', meio('produto_modelo_fabricante') - 4)
    assert.deepEqual([traco(), noMenu(), localStorage.getItem(CHAVE)], ['produto_modelo_fabricante', FABRICA, null])
    // Um lote fecha e a lista dos lotes é relida (a cada 4 s): o arrasto segue, na mesma linha.
    Object.assign(servidor.celular.lotes[0], { is_aberto: false, fechamento: '2026-12-04' })
    await estado.loadLotesOnly()
    await tick()
    assert.deepEqual([estado.lotes[0].is_aberto, linha('custo') === antes, traco()], [false, true, 'produto_modelo_fabricante'])
    await ponteiro(window, 'pointerup', meio('produto_modelo_fabricante') - 4)
    const NOVA = ['produto_modelo', 'custo', 'produto_modelo_fabricante', 'cor', 'codigo', 'estoque', 'vendas_30d', 'reposicao']
    assert.deepEqual([noMenu(), localStorage.getItem(CHAVE)], [[...NOVA, 'lote', 'lotes_fechados'], JSON.stringify(NOVA)])
    assert.deepEqual(titulos(), ['Descrição', 'Produto modelo', 'Custo', 'Produto modelo fabricante', 'Cor', 'Código', 'Estoque', '30d', 'Reposição'])
    // A caixa do Filtrar foi junto; as linhas da tabela são as mesmas, com a busca, o painel e as caixinhas.
    assert.equal($('[data-caixa-filtro="custo"]').previousElementSibling, linha('custo'))
    assert.deepEqual([quant('c00', 'l300') === digitada, linhas(), estado.painelLoteId, estado.colunasOcultas, chamadas], [true, busca, 'l299', [], []])

    // Esc no meio: nada muda. Lote e Lotes fechados não arrastam, e soltar embaixo deles põe no fim das 8.
    await ponteiro(linha('cor').querySelector('.ordem-alca'), 'pointerdown', meio('cor'))
    await ponteiro(window, 'pointermove', 2)
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await ponteiro(window, 'pointerup', 2)
    for (const c of ['lote', 'lotes_fechados']) {
      await ponteiro(linha(c), 'pointerdown', meio(c))
      await ponteiro(window, 'pointermove', 2)
      assert.equal(document.querySelector('.ordem-levantada'), null)
      await ponteiro(window, 'pointerup', 2)
    }
    assert.equal(localStorage.getItem(CHAVE), JSON.stringify(NOVA))
    await ponteiro(linha('produto_modelo').querySelector('label span'), 'pointerdown', meio('produto_modelo'))
    await ponteiro(window, 'pointermove', meio('lotes_fechados'))
    await ponteiro(window, 'pointermove', meio('lotes_fechados') + 1)
    await ponteiro(window, 'pointerup', meio('lotes_fechados') + 1)
    assert.deepEqual(noMenu(), [...NOVA.slice(1), 'produto_modelo', 'lote', 'lotes_fechados'])
    assert.deepEqual(titulos().slice(-2), ['Reposição', 'Produto modelo'], 'M-520: no fim das 8, sem DUIMP e NCM depois')
    await clicar($('[data-acao="layout-ordem-original"]'))
    assert.deepEqual([noMenu(), localStorage.getItem(CHAVE), avisos], [FABRICA, null, []])
  }

  console.log('importacao-m410: Layout › Lote, filtro pelos lotes em aberto (um, dois, todos, nenhum, Mala), renomear, criar, fechar, excluir, digitar, gravar antes, Excel e painel ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
