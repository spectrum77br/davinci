// Run from apps/web: node tests/importacao-m410.cjs
// M-668 (08/12/2026) — Compras: o botão "Lotes ▾" da barra (logo depois do Estoque), com os grupos LOTE (qualquer
// lote do departamento, aberto ou fechado) e SITUAÇÃO (Aberto, Fechado); "Lote" e "Lotes fechados" saem do Layout
// (antes: M-410, 03/12/2026, "Lote" no Layout com "Filtrar" só pelos lotes em aberto). A página montada DE VERDADE
// no jsdom (API falsa, as caixas de verdade, os menus sempre abertos no fim do body):
//  - o botão (igual ao Estoque) e o menu: um só "Marcar todas · Limpar", LOTE em A–Z com a Situação em cinza, SITUAÇÃO;
//  - regras 3a–3h: os lotes à vista; só a Situação esconde só colunas; lote desmarcado pelo nome (mesmo escondido
//    pela Situação) filtra os produtos; a Situação nunca apaga a escolha; Marcar todas, Limpar e "Limpar filtro";
//    a Situação guardada no navegador (fica ao recarregar e ao trocar de departamento; a escolha por nome zera);
//    contagem, linha vazia, grade-justa e os dois Excel; o painel fecha quando o lote dele sai da vista; o menu
//    aberto pausa a releitura;
//  - os exemplos do pedido (Celular, Eletro e Mala), com os dados daqui;
//  - o Layout sem Lote e sem Lotes fechados (chaves velhas ignoradas; Limpar não esconde lote; não acende);
//  - nomes iguais; renomear, criar, fechar, reabrir e excluir com o filtro ligado;
//  - zerar a Quant digitando: a linha não some (nem com o lote mudando por fora); some na releitura;
//  - a coluna que sai da tela com gravação pendente grava antes;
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
const TPL = PAGINA.descriptor.template.content
const SCRIPT = PAGINA.descriptor.scriptSetup.content
const CHAVE_SITUACAO = 'importacao.situacoesLoteOcultas'
const CHAVE_COLUNAS = 'importacao.colunasOcultas'
const AS_8 = ['produto_modelo', 'produto_modelo_fabricante', 'cor', 'codigo', 'custo', 'estoque', 'vendas_30d', 'reposicao']

// ═══════════════════════════════════════════ as regras e o estilo
{
  const lotes = [
    { id: 'a', nome: 'ag299', is_aberto: true }, { id: 'b', nome: 'EL03', is_aberto: false }, { id: 'c', nome: 'ag299', is_aberto: true },
    { id: 'd', nome: 'AG30', is_aberto: true }, { id: 'e', nome: 'Ág2', is_aberto: false },
  ]
  // Todos (abertos e fechados), A–Z com o número na ordem (AG2, AG30, AG299), em maiúsculas, pelo id.
  assert.deepEqual(F.opcoesDeLotes(lotes), [
    { valor: 'e', rotulo: 'ÁG2', situacao: 'Fechado' }, { valor: 'd', rotulo: 'AG30', situacao: 'Aberto' },
    { valor: 'a', rotulo: 'AG299', situacao: 'Aberto' }, { valor: 'c', rotulo: 'AG299', situacao: 'Aberto' },
    { valor: 'b', rotulo: 'EL03', situacao: 'Fechado' },
  ])
  assert.deepEqual(F.opcoesDeLotes(lotes, ['fechado']).map((o) => o.valor), ['d', 'a', 'c'], 'só os da Situação marcada')
  assert.deepEqual(F.opcoesDeLotes(lotes, ['aberto']).map((o) => o.valor), ['e', 'b'])
  assert.deepEqual(F.opcoesDeLotes(lotes, ['aberto', 'fechado']), [])
  assert.deepEqual(lotes.map((l) => l.id), ['a', 'b', 'c', 'd', 'e'], 'a lista da página não muda de ordem')
  assert.deepEqual(F.OPCOES_SITUACAO_LOTE, [{ valor: 'aberto', rotulo: 'Aberto' }, { valor: 'fechado', rotulo: 'Fechado' }])
  assert.deepEqual([F.situacaoDoLote({ is_aberto: true }), F.situacaoDoLote({ is_aberto: false })], ['aberto', 'fechado'])
  assert.deepEqual([F.textoSemLote(['fechado']), F.textoSemLote(['aberto']), F.textoSemLote([]), F.textoSemLote(['aberto', 'fechado'])],
    ['Nenhum lote em aberto', 'Nenhum lote fechado', 'Nenhum lote', 'Nenhum lote'])
  // A Situação guardada: chave nova, só os dois valores, sem repetir.
  assert.equal(F.CHAVE_SITUACOES_LOTE_OCULTAS, CHAVE_SITUACAO)
  assert.deepEqual(F.lerSituacoesLoteOcultas('fechado, aberto,xyz,fechado'), ['fechado', 'aberto'])
  assert.deepEqual([F.lerSituacoesLoteOcultas(null), F.lerSituacoesLoteOcultas('')], [[], []])
  // O Layout: as 8 colunas; "lote" segue nos filtros; as chaves velhas guardadas são ignoradas.
  assert.deepEqual(F.COLUNAS_LAYOUT.map((c) => c.chave), AS_8)
  assert.ok(F.FILTROS_CAIXAS.includes('lote'), '"lote" fica em FILTROS')
  assert.deepEqual(F.lerColunasOcultas('lote,lotes_fechados,cor'), ['cor'])
  const css = compileStyle({ source: PAGINA.descriptor.styles.map((s) => s.content).join('\n'), filename: 'x.vue', id: 'data-v-x', scoped: true })
  assert.match(css.code, /\.estoque-grid\.grade-justa\[data-v-x\] \{\s*min-width: 0;\s*\}/, 'a tabela fica na largura das colunas')
  // Em janela baixa, o menu Layout rola por dentro: a altura é a que cabe embaixo do botão.
  assert.match(TPL, /data-menu-layout\s[^>]*overflow-y-auto[^>]*style="max-height: max\(240px, var\(--reka-popover-content-available-height\)\)"/)
  // O Popover do Lotes é o do Estoque (as mesmas props), logo depois dele e antes do Layout; aberto, pausa a releitura.
  const popover = (nome, estado) => new RegExp(`<PopoverRoot :open="${estado}" @update:open="\\(v: boolean\\) => \\(${estado} = v\\)">\\s*<PopoverTrigger as-child>[\\s\\S]*?`
    + `<PopoverPortal>\\s*<PopoverContent\\s+side="bottom"\\s+align="start"\\s+:side-offset="4"\\s+:collision-padding="8"\\s+data-menu-${nome}\\s+`
    + 'class="z-\\[70\\] w-64 max-w-\\[calc\\(100vw-16px\\)\\] rounded-md border bg-background p-2 shadow-lg"\\s*>')
  assert.match(TPL, popover('estoque', 'menuEstoqueAberto'), 'M-668 item 5: o do Estoque com w-64')
  assert.match(TPL, popover('lotes', 'menuLotesAberto'))
  assert.ok(TPL.indexOf('data-menu-estoque') < TPL.indexOf('data-acao="lotes"') && TPL.indexOf('data-menu-lotes') < TPL.indexOf('data-acao="layout"'))
  assert.match(SCRIPT, /if \(menuEstoqueAberto\.value \|\| menuLotesAberto\.value \|\| menuLayoutAberto\.value \|\| menuExcelAberto\.value\) return true/)
  // Do Layout saiu o caso especial do lote.
  for (const velho of ['data-nome-lote', 'SEM_LOTE_ABERTO', "mostraColuna('lote", 'lotes_fechados']) assert.ok(!TPL.includes(velho) && !SCRIPT.includes(velho), velho)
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
// Os lotes na ordem da rota (a das colunas), que não é a A–Z do menu.
//  - Celular: I30, AG300, AG299, AG232 (fechado) e AG30. 68 produtos: c00…c06 no AG300 (7 produtos, 223 peças; o c00
//    vende mais do que tem: Reposição em falta); c05…c14 no AG299 (10); c20 no AG30 (−3); os outros 52, no AG232.
//  - Eletro: EL06, EL05, EL04 (abertos), EL03, EL02 e EL01 (fechados). 8 produtos: e1 e e2 no EL04, e2 e e3 no EL05,
//    e4 e e5 no EL06; e6, e7 e e8 sem quantidade (o e8 com 0 no EL05).
//  - Mala: 5 lotes, todos fechados; 3 produtos, o m1 no ML25.
const DO_AG300 = [93, 40, 30, 25, 20, 10, 5]
function novoServidor() {
  return {
    celular: {
      lotes: [lote('i30', 'I30', { taxa: null, frete_pct: null }), lote('l300', 'ag300'), lote('l299', 'AG299'), lote('l232', 'AG232', FECHADO), lote('l30', 'AG30')],
      produtos: Array.from({ length: 68 }, (_, i) => produto(`c${String(i).padStart(2, '0')}`, {
        vendas_30d: i === 0 ? 316 : 10,
        lote_quantidades: i < 7 ? { l300: DO_AG300[i], ...(i > 4 ? { l299: 2 } : { l299: 0 }) } : i < 15 ? { l299: 4 } : i === 20 ? { l30: -3 } : { l232: 1 },
      })),
    },
    eletro: {
      lotes: ['EL06', 'EL05', 'EL04'].map((n) => lote(n, n)).concat(['EL03', 'EL02', 'EL01'].map((n) => lote(n, n, FECHADO))),
      produtos: [
        produto('e1', { lote_quantidades: { EL04: 5 } }), produto('e2', { lote_quantidades: { EL04: 2, EL05: 1 } }),
        produto('e3', { lote_quantidades: { EL05: 3 } }), produto('e4', { lote_quantidades: { EL06: 1 } }),
        produto('e5', { lote_quantidades: { EL06: 2 } }), produto('e6'), produto('e7'), produto('e8', { lote_quantidades: { EL05: 0 } }),
      ],
    },
    mala: {
      lotes: ['ML29.ML30.ML31', 'ML28', 'ML27', 'ML26', 'ML25'].map((n) => lote(n.toLowerCase(), n, FECHADO)),
      produtos: [produto('m1', { lote_quantidades: { ml25: 5 } }), produto('m2'), produto('m3')],
    },
  }
}
const copia = (x) => JSON.parse(JSON.stringify(x))
const montadas = []
// `guardado`: o que já está no navegador; `manter`: o navegador como ficou (recarregar a página).
async function abrir({ guardado = {}, manter = false } = {}) {
  for (const a of montadas.splice(0)) a.unmount()
  document.body.innerHTML = ''
  if (!manter) localStorage.clear()
  for (const [k, v] of Object.entries(guardado)) localStorage.setItem(k, v)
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
    if (rota === '/api/importacao/categoria-counts') return { celular: 68, eletro: 8, mala: 3 }
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 16 } }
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
    // M-803 (11/12/2026): sem ?cat= a tela abre no Gerente; aqui o assunto é o Celular (o link direto).
    useRoute: () => ({ query: { cat: 'celular' } }),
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
  // M-803: o Gerente da Compras (a aba de cima); aqui só o dublê.
  app.component('GerenteArea', { props: ['area', 'aba'], emits: ['update:aba'], render: () => null })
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
const acao = (a) => $(`[data-acao="${a}"]`)
const colunas = () => [...document.querySelectorAll('.estoque-grid th.lote-nome')].map((th) => texto(th).toUpperCase())
const linhas = () => [...document.querySelectorAll('.estoque-grid tr[data-produto]')].map((tr) => tr.dataset.produto)
const titulos = () => [...document.querySelectorAll('.estoque-grid thead tr:first-child > th:not(.lote-nome)')].map(texto)
const contagem = () => texto($('[data-contagem]'))
const CHEIO = ['border-primary', 'bg-primary', 'text-primary-foreground', 'hover:bg-primary', 'hover:text-primary-foreground']
const cheio = (a) => {
  const b = acao(a)
  const sim = CHEIO.every((c) => b.classList.contains(c))
  assert.ok(sim || !CHEIO.some((c) => b.classList.contains(c)), `${a}: cheio por inteiro ou nada`)
  assert.equal(b.dataset.filtroLigado, sim ? '1' : undefined, `${a}: data-filtro-ligado`)
  return sim
}
const justa = () => $('.estoque-grid').classList.contains('grade-justa')
const clicar = async (el) => { el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const menu = () => $('[data-menu-lotes]')
const opcoes = () => [...menu().querySelectorAll('input[data-opcao-filtro^="lote:"]')]
const idDe = (c) => c.dataset.opcaoFiltro.slice(5)
const rotulo = (c) => [...c.closest('label').querySelectorAll('span')].map(texto).join(' ') // "AG299 Aberto" (nome e, à direita, a Situação)
const nomes = () => opcoes().map(rotulo)
const marcadas = () => opcoes().filter((c) => c.checked).map(idDe)
const caixaDoLote = (id) => menu().querySelector(`[data-opcao-filtro="lote:${id}"]`)
const situacao = (s) => menu().querySelector(`[data-opcao-filtro="situacao:${s}"]`)
const situacoes = () => ['aberto', 'fechado'].filter((s) => situacao(s).checked)
const vazioDoMenu = () => texto([...menu().querySelectorAll('.max-h-\\[168px\\] > div')].find((d) => !d.querySelector('input')))
const marcar = async (...ids) => { // das caixas do menu, deixa marcadas só estas
  for (const c of opcoes()) if (c.checked !== ids.includes(idDe(c))) await clicar(c)
}
const so = async (...ids) => { // "só estes": Limpar e marcar um a um
  await clicar(acao('lotes-limpar'))
  for (const id of ids) await clicar(caixaDoLote(id))
}
const quant = (prod, loteId) => {
  const i = [...document.querySelectorAll('.estoque-grid th.lote-nome [data-lote-nome]')].findIndex((b) => b.dataset.loteNome === loteId)
  return document.querySelectorAll(`tr[data-produto="${prod}"] .lote-quant-cell input`)[i]
}
const digitar = async (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }
const aba = (nome) => [...document.querySelectorAll('.abas-padrao')[0].children].find((b) => texto(b) === nome)
const linhaVazia = () => { const td = $('.estoque-grid tbody td'); return td && !td.closest('tr[data-produto]') ? texto(td) : null }
const VAZIA = 'Nenhum produto com esse filtro. Limpar filtro'
const TODAS = ['I30', 'AG300', 'AG299', 'AG232', 'AG30'] // as colunas, na ordem da rota
const NO_MENU = ['AG30 Aberto', 'AG232 Fechado', 'AG299 Aberto', 'AG300 Aberto', 'I30 Aberto'] // A–Z, o número na ordem
const ELETRO = ['EL06', 'EL05', 'EL04', 'EL03', 'EL02', 'EL01']
const MALA = ['ML29.ML30.ML31', 'ML28', 'ML27', 'ML26', 'ML25']

;(async () => {
  // ══════════════════════════════════ o botão, o menu e a escolha pelo nome (Celular)
  {
    const { estado, avisos } = await abrir()
    // ── item 1: o botão, logo depois do Estoque e igual a ele (desligado e ligado).
    const [bEstoque, bLotes] = [acao('estoque'), acao('lotes')]
    assert.deepEqual([...$('[data-barra-importacao]').querySelectorAll('[data-acao]')].map((b) => b.dataset.acao), ['estoque', 'lotes', 'layout', 'excel', 'criar-lote'])
    assert.ok(bEstoque.nextElementSibling === bLotes && bLotes.nextElementSibling === acao('layout'))
    assert.deepEqual([bLotes.tagName, bLotes.type, texto(bLotes), bLotes.title, bLotes.querySelectorAll('i').length],
      ['BUTTON', 'button', 'Lotes', 'Filtrar os lotes pela Situação ou pelo nome', bEstoque.querySelectorAll('i').length])
    assert.equal(bLotes.className, bEstoque.className, 'desligado: as classes do Estoque')
    assert.deepEqual([cheio('lotes'), cheio('estoque'), cheio('layout')], [false, false, false])
    assert.deepEqual([colunas(), contagem(), justa()], [TODAS, '68 produtos · 5 lotes', false], 'sem filtro: a tela como hoje')

    // ── item 2: o menu, como o do Estoque (w-64, p-2), nesta ordem.
    const m = menu()
    assert.equal(m.className, $('[data-menu-estoque]').className)
    assert.ok(m.classList.contains('w-64') && m.classList.contains('p-2') && !m.classList.contains('w-56'))
    const [alto, gLote, gSituacao] = m.children
    assert.equal(m.children.length, 3)
    assert.deepEqual([...alto.children].map(texto), ['Marcar todas', '·', 'Limpar'])
    assert.deepEqual([...m.querySelectorAll('button')].map((b) => [texto(b), b.dataset.acao, b.parentElement === alto]),
      [['Marcar todas', 'lotes-marcar-todas', true], ['Limpar', 'lotes-limpar', true]], 'um só "Marcar todas · Limpar", no alto')
    assert.equal(alto.className, $('[data-menu-estoque] [data-acao="estoque-marcar-todas"]').parentElement.className, 'como o do Estoque')
    const TITULO = ['h-6', 'px-1', 'text-[11px]', 'font-bold', 'uppercase', 'tracking-[0.55px]', 'text-muted-foreground']
    for (const [g, nome] of [[gLote, 'Lote'], [gSituacao, 'Situação']]) {
      assert.ok(g.classList.contains('border-t'), `border-t antes do grupo ${nome}`)
      const t = g.firstElementChild
      assert.equal(texto(t), nome)
      assert.deepEqual(TITULO.filter((c) => !t.classList.contains(c)), [], `o título do grupo ${nome}`)
    }
    // LOTE: todos os lotes (abertos e fechados), A–Z, em maiúsculas, com a Situação em cinza à direita; rola em 168px.
    const lista = gLote.children[1]
    assert.ok(lista.classList.contains('max-h-[168px]') && lista.classList.contains('overflow-y-auto'))
    assert.deepEqual(nomes(), NO_MENU)
    assert.deepEqual(opcoes().map((c) => [c.dataset.opcaoFiltro, c.type, c.checked, c.closest('.max-h-\\[168px\\]') === lista]),
      ['l30', 'l232', 'l299', 'l300', 'i30'].map((id) => [`lote:${id}`, 'checkbox', true, true]))
    for (const c of opcoes()) {
      const [nome, sit] = c.closest('label').querySelectorAll('span')
      assert.equal(texto(nome), texto(nome).toUpperCase())
      assert.ok(['Aberto', 'Fechado'].includes(texto(sit)) && sit.classList.contains('text-muted-foreground') && sit === c.closest('label').lastElementChild)
    }
    assert.equal(caixaDoLote('l300').closest('label').className, $('[data-menu-estoque] label').className, 'a linha da caixinha, como a do Estoque')
    // SITUAÇÃO: Aberto, Fechado.
    assert.deepEqual([...gSituacao.querySelectorAll('input')].map((c) => [c.dataset.opcaoFiltro, c.type, texto(c.closest('label')), c.checked]),
      [['situacao:aberto', 'checkbox', 'Aberto', true], ['situacao:fechado', 'checkbox', 'Fechado', true]])
    assert.equal(m.querySelectorAll('input').length, 7)

    // ── item 4: o Layout sem "Lote" e sem "Lotes fechados" (as 8 colunas).
    assert.deepEqual([...document.querySelectorAll('[data-layout-item]')].map((l) => l.dataset.layoutItem), AS_8)
    for (const s of ['[data-campo="layout-lote"]', '[data-campo="layout-lotes_fechados"]', '[data-nome-lote]', '[data-filtrar="lote"]', '[data-caixa-filtro="lote"]']) {
      assert.equal($(s), null, s)
    }
    assert.ok(!texto($('[data-menu-layout]')).includes('Lote') && !document.body.textContent.includes('Lotes fechados'))
    assert.ok($('[data-menu-layout]').classList.contains('w-64'), 'menu de 256px')

    // ── 3c/3g: um lote pelo nome: só a coluna e os produtos dele; a tabela não estica; o Layout não acende.
    await so('l299')
    assert.deepEqual([colunas(), contagem(), justa()], [['AG299'], '10 produtos · 1 lote', true], 'EXEMPLO: Limpar + AG299')
    assert.deepEqual(linhas(), ['c05', 'c06', 'c07', 'c08', 'c09', 'c10', 'c11', 'c12', 'c13', 'c14'])
    assert.deepEqual([cheio('lotes'), cheio('layout'), cheio('estoque')], [true, false, false], 'o botão Layout não acende pelo filtro de lotes')
    assert.deepEqual(situacoes(), ['aberto', 'fechado'], 'a Situação não muda')
    // Ligado: as classes cheias do Estoque ligado.
    estado.definirDesmarcadas('estoque', ['zerado'])
    await tick()
    assert.ok(cheio('estoque'))
    assert.equal(acao('lotes').className, acao('estoque').className, 'ligado: as classes do Estoque ligado')
    estado.definirDesmarcadas('estoque', [])
    await tick()
    // ── dois: em algum dos dois; na ordem das colunas (a da rota); volta a esticar.
    await clicar(caixaDoLote('l300'))
    assert.deepEqual([colunas(), contagem(), justa()], [['AG300', 'AG299'], '15 produtos · 2 lotes', false], 'EXEMPLO: + AG300')
    assert.deepEqual(marcadas(), ['l299', 'l300'])
    await marcar('l300')
    assert.deepEqual([colunas(), contagem()], [['AG300'], '7 produtos · 1 lote'])
    assert.equal(linhas().reduce((s, p) => s + Number(quant(p, 'l300').value), 0), 223, '223 peças')
    // Lote fechado também se escolhe (qualquer lote); Quant negativa também é diferente de zero.
    await marcar('l232')
    assert.deepEqual([colunas(), contagem(), linhas().includes('c15'), linhas().includes('c20')], [['AG232'], '52 produtos · 1 lote', true, false])
    await marcar('l30')
    assert.deepEqual([linhas(), contagem()], [['c20'], '1 produto · 1 lote'])
    // ── nenhum (Limpar): nenhuma coluna de lote e a linha vazia (o colspan conta as colunas à vista).
    await clicar(acao('lotes-limpar'))
    assert.deepEqual([colunas(), linhas(), contagem(), marcadas(), situacoes(), justa()], [[], [], '0 produtos · 0 lotes', [], ['aberto', 'fechado'], true])
    assert.deepEqual(nomes(), NO_MENU, 'as caixas continuam (a Situação fica)')
    assert.equal(estado.desmarcadasDe('lote').length, 5, 'guarda os ids desmarcados')
    const td = $('.estoque-grid tbody td')
    assert.deepEqual([texto(td), td.colSpan], [VAZIA, $('.estoque-grid thead tr').children.length])
    // ── 3e: "Limpar filtro" da linha vazia faz o Marcar todas.
    await clicar(td.querySelector('button'))
    assert.deepEqual([colunas(), contagem(), cheio('lotes'), marcadas().length, justa()], [TODAS, '68 produtos · 5 lotes', false, 5, false])
    // ── Marcar todas: como sem filtro.
    await marcar('l300')
    await clicar(acao('lotes-marcar-todas'))
    assert.deepEqual([colunas(), contagem(), cheio('lotes'), estado.desmarcadasDe('lote')], [TODAS, '68 produtos · 5 lotes', false, []])
    // ── soma com a busca e com a Reposição (e).
    await marcar('l300')
    estado.definirDesmarcadas('reposicao', ['sobra', 'sem_dado'])
    await tick()
    assert.deepEqual([linhas(), cheio('layout')], [['c00'], true], 'AG300 e em falta (o Layout acende pela Reposição)')
    estado.definirDesmarcadas('reposicao', [])
    estado.search = 'c03'
    await tick()
    assert.deepEqual(linhas(), ['c03'])
    estado.search = 'c30'
    await tick()
    assert.deepEqual([linhas(), linhaVazia()], [[], VAZIA], 'c30 não está no AG300')
    estado.search = ''
    await tick()

    // ── item 4: Layout › Limpar não esconde lotes (só as 8 colunas); Marcar todas traz de volta.
    await clicar(acao('layout-limpar'))
    assert.deepEqual([colunas(), titulos(), contagem(), localStorage.getItem(CHAVE_COLUNAS)], [['AG300'], ['Descrição'], '7 produtos · 1 lote', AS_8.join(',')])
    await clicar(acao('lotes-marcar-todas'))
    assert.deepEqual([colunas(), contagem()], [TODAS, '68 produtos · 5 lotes'])
    await clicar(acao('layout-marcar-todas'))
    assert.deepEqual([titulos().length, localStorage.getItem(CHAVE_COLUNAS), situacoes(), estado.situacoesLoteOcultas], [9, '', ['aberto', 'fechado'], []], 'o Layout não mexe na Situação')
    assert.deepEqual(avisos, [], 'sem aviso do Vue')
  }

  // ══════════════════════════════════ a Situação (3a, 3b, 3c, 3d, 3e, 3g) e os exemplos do Eletro
  {
    const { estado, avisos } = await abrir()
    await clicar(aba('Eletro'))
    assert.deepEqual([colunas(), contagem(), cheio('lotes')], [ELETRO, '8 produtos · 6 lotes', false], 'EXEMPLO: sem filtro')
    assert.deepEqual(nomes(), ['EL01 Fechado', 'EL02 Fechado', 'EL03 Fechado', 'EL04 Aberto', 'EL05 Aberto', 'EL06 Aberto'])
    // ── 3b: só Aberto: a Situação só esconde colunas; os produtos continuam todos; a tabela estica.
    await clicar(situacao('fechado'))
    assert.deepEqual([colunas(), contagem(), linhas().length, justa()], [['EL06', 'EL05', 'EL04'], '8 produtos · 3 lotes', 8, false], 'EXEMPLO: só Aberto (EL04–EL06)')
    assert.deepEqual([nomes(), marcadas(), situacoes()], [['EL04 Aberto', 'EL05 Aberto', 'EL06 Aberto'], ['EL04', 'EL05', 'EL06'], ['aberto']], 'no grupo LOTE, só os da Situação marcada')
    assert.deepEqual([cheio('lotes'), cheio('layout'), estado.filtroLigado('lote'), localStorage.getItem(CHAVE_SITUACAO)], [true, false, false, 'fechado'])
    // Só Fechado; nenhuma das duas: nenhuma coluna e todos os produtos ("Nenhum lote").
    await clicar(situacao('aberto'))
    assert.deepEqual([colunas(), contagem(), nomes(), justa(), localStorage.getItem(CHAVE_SITUACAO)], [[], '8 produtos · 0 lotes', [], false, 'fechado,aberto'])
    assert.equal(vazioDoMenu(), 'Nenhum lote')
    await clicar(situacao('fechado'))
    assert.deepEqual([colunas(), contagem(), nomes()], [['EL03', 'EL02', 'EL01'], '8 produtos · 3 lotes', ['EL01 Fechado', 'EL02 Fechado', 'EL03 Fechado']])
    await clicar(situacao('aberto'))
    assert.deepEqual([colunas(), contagem(), cheio('lotes'), localStorage.getItem(CHAVE_SITUACAO)], [ELETRO, '8 produtos · 6 lotes', false, ''])

    // ── 3a/3c: EXEMPLO: sem EL05 (pelo nome): 5 lotes e só os produtos com quantidade neles; depois sem Aberto.
    await clicar(caixaDoLote('EL05'))
    assert.deepEqual([colunas(), contagem(), linhas()], [['EL06', 'EL04', 'EL03', 'EL02', 'EL01'], '4 produtos · 5 lotes', ['e1', 'e2', 'e4', 'e5']])
    await clicar(situacao('aberto'))
    assert.deepEqual([colunas(), contagem(), linhaVazia(), justa()], [['EL03', 'EL02', 'EL01'], '0 produtos · 3 lotes', VAZIA, false], 'EL05 desmarcado, mesmo escondido pela Situação, filtra os produtos')
    assert.ok(estado.filtroLigado('lote') && !caixaDoLote('EL05'))
    // ── 3e: "Limpar filtro" da linha vazia faz o Marcar todas: os lotes e as duas Situações.
    await clicar($('.estoque-grid tbody td button'))
    assert.deepEqual([colunas(), contagem(), situacoes(), marcadas().length, cheio('lotes'), localStorage.getItem(CHAVE_SITUACAO)], [ELETRO, '8 produtos · 6 lotes', ['aberto', 'fechado'], 6, false, ''])

    // ── 3d: EXEMPLO: só EL04; sem Aberto; Aberto de volta: a Situação nunca apaga a escolha pelo nome.
    await so('EL04')
    assert.deepEqual([colunas(), contagem(), linhas(), justa()], [['EL04'], '2 produtos · 1 lote', ['e1', 'e2'], true])
    await clicar(situacao('aberto'))
    assert.deepEqual([colunas(), contagem(), linhaVazia(), justa()], [[], '0 produtos · 0 lotes', VAZIA, true])
    assert.deepEqual([nomes(), marcadas()], [['EL01 Fechado', 'EL02 Fechado', 'EL03 Fechado'], []])
    await clicar(situacao('aberto'))
    assert.deepEqual([colunas(), contagem(), marcadas()], [['EL04'], '2 produtos · 1 lote', ['EL04']])
    // ── 3e: Marcar todas com a Situação desmarcada: os lotes e as duas Situações.
    await clicar(situacao('fechado'))
    assert.deepEqual([contagem(), cheio('lotes')], ['2 produtos · 1 lote', true])
    await clicar(acao('lotes-marcar-todas'))
    assert.deepEqual([colunas(), contagem(), situacoes(), cheio('lotes'), estado.desmarcadasDe('lote'), localStorage.getItem(CHAVE_SITUACAO)], [ELETRO, '8 produtos · 6 lotes', ['aberto', 'fechado'], false, [], ''])
    // ── 3e: Limpar com um grupo escondido pela Situação: desmarca todos os do departamento; a Situação fica.
    await clicar(situacao('fechado'))
    await clicar(acao('lotes-limpar'))
    assert.deepEqual([colunas(), contagem(), situacoes(), marcadas()], [[], '0 produtos · 0 lotes', ['aberto'], []])
    assert.deepEqual([...estado.desmarcadasDe('lote')].sort(), [...ELETRO].sort(), 'os fechados (escondidos) também')
    await clicar(situacao('fechado'))
    assert.deepEqual([colunas(), contagem(), marcadas(), nomes().length], [[], '0 produtos · 0 lotes', [], 6])
    // Um fechado marcado pelo nome e escondido pela Situação: não está à vista (3a), e o filtro segue (3c).
    await clicar(caixaDoLote('EL01'))
    await clicar(caixaDoLote('EL06'))
    assert.deepEqual([colunas(), contagem()], [['EL06', 'EL01'], '2 produtos · 2 lotes'])
    await clicar(situacao('fechado'))
    assert.deepEqual([colunas(), contagem(), linhas(), justa()], [['EL06'], '2 produtos · 1 lote', ['e4', 'e5'], true])
    assert.deepEqual(avisos, [], 'sem aviso do Vue')
  }

  // ══════════════════════════════════ os exemplos da Mala (todos fechados) e os textos do grupo vazio
  {
    const { estado, servidor } = await abrir()
    await clicar(aba('Mala'))
    assert.deepEqual([colunas(), contagem(), cheio('lotes')], [MALA, '3 produtos · 5 lotes', false], 'EXEMPLO: sem filtro')
    assert.deepEqual(nomes(), ['ML25 Fechado', 'ML26 Fechado', 'ML27 Fechado', 'ML28 Fechado', 'ML29.ML30.ML31 Fechado'])
    // EXEMPLO: só Aberto: todos os produtos, nenhum lote e "Nenhum lote em aberto" (em cinza) no grupo LOTE.
    await clicar(situacao('fechado'))
    assert.deepEqual([colunas(), contagem(), linhas(), nomes(), justa(), cheio('lotes')], [[], '3 produtos · 0 lotes', ['m1', 'm2', 'm3'], [], false, true])
    assert.equal(vazioDoMenu(), 'Nenhum lote em aberto')
    assert.ok([...menu().querySelectorAll('.text-muted-foreground')].some((e) => texto(e) === 'Nenhum lote em aberto'), 'cinza')
    assert.equal($('.estoque-grid thead').querySelectorAll('tr').length, 1, 'sem lote à vista, cabeçalho de uma linha')
    // Limpar e Marcar todas sem nenhuma caixa: Limpar desmarca os 5 (escondidos) e liga o filtro; Marcar todas volta tudo.
    await clicar(acao('lotes-limpar'))
    assert.deepEqual([contagem(), linhaVazia(), vazioDoMenu(), situacoes()], ['0 produtos · 0 lotes', VAZIA, 'Nenhum lote em aberto', ['aberto']])
    await clicar(acao('lotes-marcar-todas'))
    assert.deepEqual([colunas(), contagem(), situacoes(), cheio('lotes')], [MALA, '3 produtos · 5 lotes', ['aberto', 'fechado'], false])
    // EXEMPLO: só ML29.ML30.ML31: nenhum produto (com a linha vazia) e 1 lote.
    await so('ml29.ml30.ml31')
    assert.deepEqual([colunas(), contagem(), linhas(), linhaVazia(), justa()], [['ML29.ML30.ML31'], '0 produtos · 1 lote', [], VAZIA, true])
    await so('ml25')
    assert.deepEqual([colunas(), contagem(), linhas()], [['ML25'], '1 produto · 1 lote', ['m1']])
    await clicar(acao('lotes-marcar-todas'))
    // "Nenhum lote fechado": só Fechado marcado e nenhum lote fechado (Celular com o AG232 reaberto).
    await clicar(aba('Celular'))
    Object.assign(servidor.celular.lotes.find((l) => l.id === 'l232'), { fechamento: null, is_aberto: true })
    await estado.loadLotesOnly()
    await tick()
    await clicar(situacao('aberto'))
    assert.deepEqual([colunas(), contagem(), nomes(), vazioDoMenu()], [[], '68 produtos · 0 lotes', [], 'Nenhum lote fechado'])
    // Departamento sem lote nenhum: "Nenhum lote", com as duas marcadas.
    await clicar(situacao('aberto'))
    servidor.celular.lotes = []
    await estado.loadLotesOnly()
    await tick()
    assert.deepEqual([colunas(), contagem(), vazioDoMenu(), cheio('lotes')], [[], '68 produtos · 0 lotes', 'Nenhum lote', false])
  }

  // ══════════════════════════════════ 3f: a Situação fica (recarregar, trocar de departamento); a escolha por nome zera
  {
    await abrir()
    await clicar(situacao('fechado'))
    await clicar(caixaDoLote('l299'))
    assert.deepEqual([colunas(), contagem(), localStorage.getItem(CHAVE_SITUACAO)], [['I30', 'AG300', 'AG30'], '8 produtos · 3 lotes', 'fechado'])
    // Trocar de departamento: a Situação continua; a escolha por nome zera (com os outros filtros).
    await clicar(aba('Eletro'))
    assert.deepEqual([colunas(), contagem(), situacoes(), marcadas(), cheio('lotes')], [['EL06', 'EL05', 'EL04'], '8 produtos · 3 lotes', ['aberto'], ['EL04', 'EL05', 'EL06'], true])
    await clicar(caixaDoLote('EL05'))
    await clicar(aba('Mala'))
    assert.deepEqual([colunas(), contagem(), situacoes(), vazioDoMenu()], [[], '3 produtos · 0 lotes', ['aberto'], 'Nenhum lote em aberto'])
    await clicar(aba('Celular'))
    assert.deepEqual([colunas(), contagem(), situacoes(), marcadas()], [['I30', 'AG300', 'AG299', 'AG30'], '68 produtos · 4 lotes', ['aberto'], ['l30', 'l299', 'l300', 'i30']], 'o AG299 voltou marcado')
    assert.equal(localStorage.getItem(CHAVE_SITUACAO), 'fechado', 'uma chave só para os 3 departamentos')
    // Recarregar a página: a Situação continua (lida do navegador); a escolha por nome, não.
    await clicar(caixaDoLote('l299'))
    assert.equal(contagem(), '8 produtos · 3 lotes')
    const { estado } = await abrir({ manter: true })
    assert.deepEqual([colunas(), contagem(), situacoes(), marcadas(), cheio('lotes')], [['I30', 'AG300', 'AG299', 'AG30'], '68 produtos · 4 lotes', ['aberto'], ['l30', 'l299', 'l300', 'i30'], true])
    assert.deepEqual([estado.situacoesLoteOcultas, estado.desmarcadasDe('lote')], [['fechado'], []])
    // Valor estranho guardado: ignorado.
    await abrir({ guardado: { [CHAVE_SITUACAO]: 'xyz,aberto,aberto' } })
    assert.deepEqual([colunas(), situacoes()], [['AG232'], ['fechado']])
    await abrir({ guardado: { [CHAVE_SITUACAO]: 'lote,lotes_fechados' } })
    assert.deepEqual([colunas(), situacoes(), cheio('lotes')], [TODAS, ['aberto', 'fechado'], false])
  }

  // ══════════════════════════════════ item 4: as chaves velhas de importacao.colunasOcultas são ignoradas
  {
    const { estado } = await abrir({ guardado: { [CHAVE_COLUNAS]: 'lote,lotes_fechados,cor' } })
    assert.deepEqual([colunas(), contagem(), cheio('lotes')], [TODAS, '68 produtos · 5 lotes', false], 'os lotes aparecem')
    assert.deepEqual([titulos().includes('Cor'), titulos().length, estado.colunasOcultas, $('[data-campo="layout-cor"]').checked], [false, 8, ['cor'], false], 'a Cor segue escondida')
    await clicar($('[data-campo="layout-custo"]'))
    assert.equal(localStorage.getItem(CHAVE_COLUNAS), 'cor,custo', 'ao gravar de novo, as velhas somem')
    assert.equal(localStorage.getItem(CHAVE_SITUACAO), null)
  }

  // ══════════════════════════════════ nomes iguais, renomear, criar, fechar, reabrir e excluir com o filtro ligado (3d)
  {
    const { estado, servidor } = await abrir()
    const servidorLote = (id) => servidor.celular.lotes.find((l) => l.id === id)
    // O que o painel devolve (a resposta do servidor).
    const muda = async (id, o) => {
      Object.assign(servidorLote(id), o, 'fechamento' in o ? { is_aberto: !o.fechamento } : {})
      if ('fechamento' in o) estado.aoMudarFechamento(copia(servidorLote(id)))
      else estado.aoAtualizarLote(copia(servidorLote(id)))
      await tick()
    }
    await so('l300')
    // Renomear: a marca é do lote (pelo id), mesmo com o nome igual ao de outro; o menu segue em A–Z.
    await muda('l300', { nome: 'ag299' })
    assert.deepEqual([nomes(), marcadas(), colunas(), contagem()], [['AG30 Aberto', 'AG232 Fechado', 'AG299 Aberto', 'AG299 Aberto', 'I30 Aberto'], ['l300'], ['AG299'], '7 produtos · 1 lote'])
    await muda('l300', { nome: 'AG300' })
    // "+ Criar lote" com o filtro ligado: o lote novo entra marcado e aparece (coluna e menu); as linhas não mudam.
    globalThis.prompt = () => 'ag301'
    await estado.addLote()
    await tick()
    assert.deepEqual([marcadas(), colunas(), contagem()], [['l300', 'n-ag301'], ['AG301', 'AG300'], '7 produtos · 2 lotes'])
    assert.deepEqual(nomes(), ['AG30 Aberto', 'AG232 Fechado', 'AG299 Aberto', 'AG300 Aberto', 'AG301 Aberto', 'I30 Aberto'])
    assert.ok(!estado.desmarcadasDe('lote').includes('n-ag301') && estado.filtroLigado('lote'))
    // Com a Situação "Aberto" desmarcada, o lote novo (aberto) não está à vista; marcada de volta, aparece.
    await clicar(situacao('aberto'))
    globalThis.prompt = () => 'ag302'
    await estado.addLote()
    await tick()
    assert.deepEqual([colunas(), contagem()], [[], '0 produtos · 0 lotes'])
    await clicar(situacao('aberto'))
    assert.deepEqual([colunas(), marcadas()], [['AG302', 'AG301', 'AG300'], ['l300', 'n-ag301', 'n-ag302']])
    // Fechar um marcado: continua marcado e à vista ("Fechado" está marcado), agora como Fechado.
    await muda('n-ag302', FECHADO)
    assert.deepEqual([colunas(), marcadas(), rotulo(caixaDoLote('n-ag302'))], [['AG302', 'AG301', 'AG300'], ['l300', 'n-ag301', 'n-ag302'], 'AG302 Fechado'])
    // O filtro não zera mais sozinho quando o último marcado fecha: com "Fechado" desmarcado, nada à vista e nenhum produto.
    await so('l300')
    await clicar(situacao('fechado'))
    assert.deepEqual([colunas(), contagem()], [['AG300'], '7 produtos · 1 lote'])
    await muda('l300', FECHADO)
    assert.deepEqual([colunas(), contagem(), linhaVazia(), cheio('lotes'), estado.filtroLigado('lote')], [[], '0 produtos · 0 lotes', VAZIA, true, true])
    assert.ok(!estado.desmarcadasDe('lote').includes('l300'), 'a escolha não mudou: o AG300 segue marcado')
    // Reabrir: volta à vista, marcado como estava.
    await muda('l300', { fechamento: null })
    assert.deepEqual([colunas(), contagem(), marcadas()], [['AG300'], '7 produtos · 1 lote', ['l300']])
    await clicar(situacao('fechado'))
    // Fechar um desmarcado: continua desmarcado; aberto de novo, também.
    await muda('l299', FECHADO)
    assert.deepEqual([colunas(), contagem(), marcadas()], [['AG300'], '7 produtos · 1 lote', ['l300']])
    await muda('l299', { fechamento: null })
    assert.deepEqual([marcadas(), contagem()], [['l300'], '7 produtos · 1 lote'])
    // Excluir: o watch só tira da escolha o lote apagado (os outros desmarcados ficam).
    const antes = [...estado.desmarcadasDe('lote')]
    assert.ok(antes.includes('i30') && antes.includes('l299'))
    servidor.celular.lotes = servidor.celular.lotes.filter((l) => l.id !== 'i30')
    estado.aoExcluirLote({ id: 'i30' })
    await tick()
    assert.deepEqual([...estado.desmarcadasDe('lote')].sort(), antes.filter((id) => id !== 'i30').sort())
    assert.deepEqual([colunas(), contagem(), cheio('lotes')], [['AG300'], '7 produtos · 1 lote', true])
    // Excluir o marcado: nada à vista; o filtro continua (não zera sozinho).
    servidor.celular.lotes = servidor.celular.lotes.filter((l) => l.id !== 'l300')
    estado.aoExcluirLote({ id: 'l300' })
    await tick()
    assert.deepEqual([colunas(), contagem(), marcadas(), cheio('lotes')], [[], '0 produtos · 0 lotes', [], true])
    // Excluídos todos os desmarcados menos um; excluído o último, o filtro desliga (não há mais lote desmarcado).
    await clicar(acao('lotes-marcar-todas'))
    await clicar(caixaDoLote('l30'))
    assert.deepEqual([estado.desmarcadasDe('lote'), cheio('lotes')], [['l30'], true])
    servidor.celular.lotes = servidor.celular.lotes.filter((l) => l.id !== 'l30')
    estado.aoExcluirLote({ id: 'l30' })
    await tick()
    assert.deepEqual([estado.desmarcadasDe('lote'), cheio('lotes'), contagem(), colunas()], [[], false, '68 produtos · 4 lotes', ['AG302', 'AG301', 'AG299', 'AG232']])
  }

  // ══════════════════════════════════ digitando com o filtro ligado; a coluna que sai grava antes
  {
    const { estado, servidor, chamadas } = await abrir()
    await so('l300')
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
    // Um lote novo (de outra pessoa) com o cursor no campo: entra marcado e refaz o filtro sem tirar a linha do cursor.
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
    // ── 3h: o menu Lotes aberto pausa a releitura de 60 s, como o do Estoque.
    for (const m of ['menuLotesAberto', 'menuEstoqueAberto']) {
      estado[m] = true
      assert.equal(await estado.releituraAutomatica(), 'janela', m)
      estado[m] = false
    }
    assert.equal(await estado.releituraAutomatica(), 'relida')
    await tick()
    assert.deepEqual(linhas(), ['c00', 'c02', 'c03', 'c04', 'c05', 'c06'], 'na releitura, sai')

    // ── 3d: a quantidade digitada e o lote escondido logo depois: grava na hora (a coluna ainda está lá quando grava).
    const grava = async (n31, esconder) => {
      const n = chamadas.length
      await digitar(quant('c02', 'l300'), String(n31))
      quant('c02', 'l300').blur()
      assert.equal(chamadas.length, n, 'ainda não gravou')
      await esconder()
      assert.deepEqual(chamadas.slice(n).map((c) => [c.rota, c.body, c.colunas.includes('AG300')]),
        [['PUT /api/importacao/lotes/l300/items', { product_id: 'c02', quantidade: n31 }, true]])
      assert.ok(!colunas().includes('AG300'))
      await espera(500)
      assert.equal(chamadas.length, n + 1, 'uma vez só')
      assert.equal(Object.keys(estado.saveTimers).length, 0)
      assert.equal(servidor.celular.produtos.find((p) => p.id === 'c02').lote_quantidades.l300, n31, 'valor gravado')
    }
    await grava(31, () => clicar(caixaDoLote('l300'))) // desmarcado pelo nome
    await clicar(caixaDoLote('l300'))
    await grava(32, () => clicar(situacao('aberto'))) // escondido pela Situação
    await clicar(situacao('aberto'))
    await grava(33, () => clicar(acao('lotes-limpar'))) // Limpar
    await so('l300', 'i31')
    // Um lote que fecha por fora com o cursor no Valor e "Fechado" desmarcado: sai do campo (o navegador grava ao sair)
    // antes de a coluna sumir.
    await clicar(situacao('fechado'))
    const valor = document.querySelector('tr[data-produto="c02"] input[data-lote="l300"]')
    valor.focus()
    valor.value = '91,5'
    valor.addEventListener('blur', () => valor.dispatchEvent(new window.Event('change', { bubbles: true })), { once: true }) // o jsdom não dispara
    Object.assign(servidor.celular.lotes.find((l) => l.id === 'l300'), { fechamento: '2026-12-03', is_aberto: false })
    await estado.loadLotesOnly()
    await tick()
    assert.deepEqual(colunas(), ['I31'])
    assert.deepEqual(chamadas.at(-1).body, { product_id: 'c02', quantidade: 33, valor_usd: 91.5 })
  }

  // ══════════════════════════════════ 3g: os dois Excel; 3h: o painel do lote fecha quando o lote dele sai da vista
  {
    const { estado, servidor } = await abrir()
    const excel = () => [...document.querySelectorAll('[data-excel-lote]')].map((r) => r.value)
    const colunasDoExcel = (lista) => lista[0].filter((c) => / (Quant|Valor|Custo|Total)$/.test(c))
    // Sem filtro: todos os lotes e todas as linhas.
    let lista = estado.linhasExcelLista()
    assert.deepEqual([lista.length, colunasDoExcel(lista).length, excel()], [69, 15, ['i30', 'l300', 'l299', 'l232', 'l30']])
    // EXEMPLO: Excel com só AG299: só as colunas dele e as 10 linhas.
    await so('l299')
    lista = estado.linhasExcelLista()
    // M-520 (06/12/2026): sem DUIMP e NCM, o lote vem logo depois da Reposição.
    assert.deepEqual(lista[0].slice(-4), ['Reposição', 'AG299 Quant', 'AG299 Valor', 'AG299 Custo'])
    assert.deepEqual([colunasDoExcel(lista), lista.length, lista[1].at(-3), lista.at(-1).at(-3)], [['AG299 Quant', 'AG299 Valor', 'AG299 Custo'], 11, 2, 4], '"A lista como está na tela": as linhas e os lotes à vista')
    assert.deepEqual(excel(), ['l299'], '"Um lote": os lotes à vista')
    estado.escolherLoteExcel('l299')
    assert.equal(estado.podeBaixarExcel, true)
    await marcar('l300')
    assert.equal(estado.podeBaixarExcel, false, 'o lote escolhido saiu da vista')
    // Só a Situação: as colunas dos fechados saem do Excel; as linhas, todas.
    await clicar(acao('lotes-marcar-todas'))
    await clicar(situacao('fechado'))
    lista = estado.linhasExcelLista()
    assert.deepEqual([lista.length, colunasDoExcel(lista).some((c) => c.startsWith('AG232')), colunasDoExcel(lista).length, excel()], [69, false, 12, ['i30', 'l300', 'l299', 'l30']])
    await clicar(acao('lotes-limpar'))
    lista = estado.linhasExcelLista()
    assert.deepEqual([lista.length, lista[0].at(-1), excel(), $('[data-excel-modo="lote"]').disabled], [1, 'Reposição', [], true])
    await clicar(acao('lotes-marcar-todas'))
    assert.deepEqual(excel(), ['i30', 'l300', 'l299', 'l232', 'l30'])

    // ── o painel: continua com o lote dele à vista; fecha quando ele sai (pelo nome ou pela Situação).
    const painel = () => $('[data-painel]')?.dataset.painel ?? null
    await clicar($('[data-lote-nome="l300"]'))
    assert.equal(texto($('[data-painel="l300"]')), '7 produtos 223 peças', 'igual à aba Lote')
    await clicar(caixaDoLote('l299'))
    assert.deepEqual([painel(), estado.painelLoteId, colunas().includes('AG300')], ['l300', 'l300', true], 'outro lote saiu: o painel continua')
    await clicar(caixaDoLote('l300'))
    assert.deepEqual([painel(), estado.painelLoteId, colunas().includes('AG300')], [null, null, false], 'desmarcado pelo nome: o painel fecha')
    await clicar(acao('lotes-marcar-todas'))
    assert.equal(painel(), null, 'não reabre sozinho')
    await clicar($('[data-lote-nome="l232"]'))
    assert.equal(painel(), 'l232')
    await clicar(situacao('aberto'))
    assert.equal(painel(), 'l232', 'a Situação dos outros: o painel continua')
    await clicar(situacao('fechado'))
    assert.deepEqual([painel(), estado.painelLoteId, colunas()], [null, null, []], 'a Situação dele desmarcada: o painel fecha')
    await clicar(situacao('aberto'))
    // Fechado pelo próprio painel com "Fechado" desmarcado: o painel fecha na hora.
    await clicar($('[data-lote-nome="l300"]'))
    assert.deepEqual([painel(), situacoes()], ['l300', ['aberto']])
    Object.assign(servidor.celular.lotes.find((l) => l.id === 'l300'), FECHADO, { is_aberto: false })
    estado.aoMudarFechamento(copia(servidor.celular.lotes.find((l) => l.id === 'l300')))
    await tick()
    assert.deepEqual([painel(), estado.painelLoteId, colunas()], [null, null, ['I30', 'AG299', 'AG30']])
    // Com "Fechado" marcado, fechar pelo painel não fecha o painel (o lote segue à vista).
    await clicar(situacao('fechado'))
    await clicar($('[data-lote-nome="l299"]'))
    Object.assign(servidor.celular.lotes.find((l) => l.id === 'l299'), FECHADO, { is_aberto: false })
    estado.aoMudarFechamento(copia(servidor.celular.lotes.find((l) => l.id === 'l299')))
    await tick()
    assert.deepEqual([painel(), colunas()], ['l299', TODAS])
    // "Limpar" com o painel aberto: fecha.
    await clicar(acao('lotes-limpar'))
    assert.deepEqual([painel(), estado.painelLoteId], [null, null])
  }

  // ══════════════════════════════════ M-473: arrastar a linha do Layout, com os lotes relidos no meio
  {
    const { estado, servidor, chamadas, avisos } = await abrir()
    const CHAVE = 'importacao.colunasOrdem'
    const noMenu = () => [...document.querySelectorAll('[data-layout-item]')].map((l) => l.dataset.layoutItem)
    const FABRICA = noMenu()
    assert.deepEqual(FABRICA, AS_8)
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

    // Todas as linhas do menu arrastam (M-668: as duas paradas, Lote e Lotes fechados, saíram).
    for (const c of FABRICA) {
      assert.ok(linha(c).classList.contains('ordem-linha') && linha(c).parentElement.dataset.ordemItem === c && linha(c).querySelector('.ordem-alca'), c)
    }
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
    assert.deepEqual([noMenu(), localStorage.getItem(CHAVE)], [NOVA, JSON.stringify(NOVA)])
    assert.deepEqual(titulos(), ['Descrição', 'Produto modelo', 'Custo', 'Produto modelo fabricante', 'Cor', 'Código', 'Estoque', '30d', 'Reposição'])
    // A caixa do Filtrar foi junto; as linhas da tabela são as mesmas, com a busca, o painel, os lotes e as caixinhas.
    assert.equal($('[data-caixa-filtro="custo"]').previousElementSibling, linha('custo'))
    assert.deepEqual([quant('c00', 'l300') === digitada, linhas(), estado.painelLoteId, estado.colunasOcultas, chamadas, colunas()], [true, busca, 'l299', [], [], TODAS])

    // Esc no meio: nada muda. Soltar embaixo da última põe no fim das 8.
    await ponteiro(linha('cor').querySelector('.ordem-alca'), 'pointerdown', meio('cor'))
    await ponteiro(window, 'pointermove', 2)
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await ponteiro(window, 'pointerup', 2)
    assert.equal(localStorage.getItem(CHAVE), JSON.stringify(NOVA))
    await ponteiro(linha('produto_modelo').querySelector('label span'), 'pointerdown', meio('produto_modelo'))
    await ponteiro(window, 'pointermove', meio('reposicao') + 16)
    await ponteiro(window, 'pointermove', meio('reposicao') + 17)
    await ponteiro(window, 'pointerup', meio('reposicao') + 17)
    assert.deepEqual(noMenu(), [...NOVA.slice(1), 'produto_modelo'])
    assert.deepEqual(titulos().slice(-2), ['Reposição', 'Produto modelo'], 'M-520: no fim das 8, sem DUIMP e NCM depois')
    await clicar(acao('layout-ordem-original'))
    assert.deepEqual([noMenu(), localStorage.getItem(CHAVE), avisos], [FABRICA, null, []])
  }

  console.log('importacao-m410: M-668 botão Lotes (menu, LOTE e SITUAÇÃO), regras 3a–3h, exemplos (Celular, Eletro, Mala), Situação guardada, Layout sem Lote, criar, fechar, excluir, digitar, gravar antes, Excel e painel ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
