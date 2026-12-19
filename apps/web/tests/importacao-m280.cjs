// Run from apps/web: node tests/importacao-m280.cjs
// M-280 (02/12/2026) — Importação: aba "Lote" ao lado de Mala, com o resumo de todos os lotes
// (Celular, Eletro e Mala), filtros, Layout, Excel, Total e a coluna lateral do lote. Três partes:
//  1. as regras soltas (lib/importacaoAbaLote.ts): colunas e Layout, formatos (Prazo só o número,
//     valores sem R$, sem realizado 0,00, Taxa 5,64, Frete % 14, Adicional 12,00, vazio "—"),
//     filtros (busca sem maiúscula nem acento, Centro de custo com "(em branco)" no fim e lote com
//     dois, Situação, nada marcado = nenhuma linha), Total (soma dos saldos), Excel e o aviso do fim
//     da entrada de estoque;
//  2. a aba (components/ImportacaoLotes.vue) montada DE VERDADE no jsdom (API falsa), com o painel, a
//     janela do PDF e a do pagamento de verdade: título, barra, colunas, formatos, o EXEMPLO (EL02,
//     EL04, Total 7.363.816,00 / 4.695.900,65 / 275.615,35 / 39.344; só Fechado: 8 lotes, saldo
//     242.787,18), filtros, Layout guardado (busca e filtros não), Total com filtro, Excel, painel
//     (abre, fecha, troca; o que muda nele aparece na linha e no Total; excluir), botões do PDF (com
//     e sem arquivo, só ver; abrem a janela, não o painel; inserida a DUIMP, a oferta do pagamento),
//     a releitura de 60 s e cada pulo, e os avisos (Carregando…, falhou, vazio, filtro); e a ordem das
//     colunas arrastando a linha no Layout (M-474, 04/12/2026; com a peça comum de verdade,
//     composables/useOrdemColunas.ts; as regras dela em tests/ordem-colunas.cjs);
//  3. a página (pages/importacao.vue, Vue SSR): a aba "Lote" à direita de Mala, ?cat=lote sem
//     ser departamento (nenhuma chamada com categoria=lote), o resumo lido com os contadores (M-409:
//     sem número na aba), a volta para os departamentos e a releitura da página com a aba aberta.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

// O DOM antes do Vue: o runtime-dom pega o `document` quando carrega.
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement',
  'HTMLAnchorElement', 'HTMLIFrameElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent',
  'FocusEvent', 'FormData', 'File', 'Blob', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
for (const n of ['getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) globalThis[n] = window[n].bind(window)
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')
const BlobNode = require('node:buffer').Blob

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function lib(rel, deps = {}) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, (n) => deps[n] || require(n))
  return mod.exports
}
const L = lib('../lib/importacaoLote.ts')
const F = lib('../lib/importacaoFiltros.ts')
const PLANILHA = lib('../lib/planilhaXlsx.ts')
const DATA = lib('../lib/date.ts')
const A = lib('../lib/importacaoAbaLote.ts', { './importacaoLote': L, './importacaoFiltros': F })
const HOJE = DATA.isoToday()
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': DATA,
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': lib('../lib/tituloLimpo.ts'),
  '~/lib/planilhaXlsx': PLANILHA,
  '~/lib/importacaoFiltros': F,
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem({ onMounted: Vue.onMounted, localStorage }), // M-473 e M-474
  '~/lib/importacaoLote': L,
  '~/lib/importacaoAbaLote': A,
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}
const icone = { render: () => Vue.h('i') }
// O Popover do reka-ui como dublê: o menu aparece no lugar (sempre aberto).
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const REKA = {
  PopoverRoot: passa,
  PopoverTrigger: passa,
  PopoverPortal: passa,
  PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', { ...attrs }, slots.default?.()) },
}
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await new Promise((r) => setTimeout(r, 0)) } }
const copia = (x) => JSON.parse(JSON.stringify(x))

// ─── Os lotes do EXEMPLO (02/12), na ordem da rota (centro A–Z, nome em ordem numérica; sem centro
// por último). 14 lotes; Total: previsto 7.363.816,00, realizado 4.695.900,65, saldo 275.615,35 (a
// soma dos saldos) e quantidade 39.344; Fechado: 8 lotes, saldo 242.787,18.
const loteBase = (o) => ({
  categoria: 'celular', abertura: '2026-05-11', fechamento: null, realizado: '0.00', previsto: '0.00', previsto_manual: null,
  saldo: '0.00', prazo: null, transportadora: null, obs: null, taxa: null, frete_pct: null, adicional: null,
  bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0, di_numero: null,
  tem_simulacao_pdf: false, tem_di_pdf: false, di_pagamento: null, centros_custo: [], produtos: 0, quantidade: 0,
  company_id: null, empresa: null, // M-1106: a Empresa compradora (o apelido)
  ...o, is_aberto: !o.fechamento,
})
const LOTES = () => [
  loteBase({ id: 'ag232', nome: 'ag232', abertura: '2026-03-02', fechamento: '2026-09-01', prazo: 183, previsto: '700000.00', realizado: '650000.00', saldo: '50000.00', centros_custo: ['Celular'], produtos: 5, quantidade: 2500, transportadora: 'king', taxa: '5.2000', frete_pct: '0.1600', adicional: '12.00', bling_stock_total: 5, bling_stock_sent: 5 }),
  // AG299: saldo 18.086,40; king; 5,6; 18; 12,00.
  loteBase({ id: 'ag299', nome: 'ag299', previsto: '390480.00', realizado: '372393.60', saldo: '18086.40', centros_custo: ['Celular'], produtos: 7, quantidade: 636, transportadora: 'king', taxa: '5.6000', frete_pct: '0.1800', adicional: '12.00', tem_simulacao_pdf: true }),
  // Taxa 5,64; Frete % 14 (guardado 0,14); Adicional 12,00.
  loteBase({ id: 'ag300', nome: 'AG300', previsto: '489036.00', realizado: '480000.00', saldo: '9036.00', centros_custo: ['Celular'], produtos: 4, quantidade: 2000, transportadora: 'fedex', taxa: '5.6400', frete_pct: '0.1400', adicional: '12.0000', company_id: 'c-1', empresa: 'alfa-inventada' }),
  // Dois centros: "Celular, Mala".
  loteBase({ id: 'ag250', nome: 'AG250', fechamento: '2026-10-01', prazo: 143, previsto: '800000.00', realizado: '760000.00', saldo: '40000.00', centros_custo: ['Celular', 'Mala'], produtos: 6, quantidade: 3500 }),
  loteBase({ id: 'el01', categoria: 'eletro', nome: 'el01', fechamento: '2026-08-01', prazo: 82, previsto: '300000.00', realizado: '270000.00', saldo: '30000.00', centros_custo: ['Eletro'], produtos: 3, quantidade: 1200 }),
  // EL02 | Eletro | Fechado | 22/04/2026 | 02/11/2026 | 194 | 392.000,00 | 384.286,53 | 7.713,47 | 2 | 800 | — | — | — | — | 26BR0002129910-3 + "PDF" | "+ PDF".
  loteBase({ id: 'el02', categoria: 'eletro', nome: 'EL02', abertura: '2026-04-22', fechamento: '2026-11-02', prazo: 194, previsto: '392000.00', realizado: '384286.53', saldo: '7713.47', centros_custo: ['Eletro'], produtos: 2, quantidade: 800, di_numero: '26BR0002129910-3', tem_di_pdf: true, di_pagamento: { status: 'ok' } }),
  // EL04: 0,00 e 0,00 (sem realizado).
  loteBase({ id: 'el04', categoria: 'eletro', nome: 'EL04', previsto: '1034000.00', realizado: '0.00', saldo: '0.00', centros_custo: ['Eletro'], produtos: 3, quantidade: 1000 }),
  loteBase({ id: 'el05', categoria: 'eletro', nome: 'el05', previsto: '515800.00', realizado: '0.00', saldo: '0.00', centros_custo: ['Eletro'], produtos: 2, quantidade: 1428 }),
  // ML25: saldo 0,00 (hoje 442.500,00).
  loteBase({ id: 'ml25', categoria: 'mala', nome: 'ML25', abertura: '2026-03-01', fechamento: '2026-06-01', prazo: 92, previsto: '442500.00', realizado: '0.00', saldo: '0.00', centros_custo: ['Mala'], produtos: 22, quantidade: 10280, tem_simulacao_pdf: true, bling_stock_total: 22, bling_stock_sent: 22 }),
  loteBase({ id: 'ml26', categoria: 'mala', nome: 'ml26', fechamento: '2026-07-01', prazo: 51, previsto: '500000.00', realizado: '450000.00', saldo: '50000.00', centros_custo: ['Mala'], produtos: 8, quantidade: 3000 }),
  loteBase({ id: 'ml27', categoria: 'mala', nome: 'ml27', fechamento: '2026-08-15', prazo: 96, previsto: '600000.00', realizado: '560000.00', saldo: '40000.00', centros_custo: ['Mala'], produtos: 9, quantidade: 4000 }),
  loteBase({ id: 'ml28', categoria: 'mala', nome: 'ml28', previsto: '400000.00', realizado: '394294.23', saldo: '5705.77', centros_custo: ['Mala'], produtos: 7, quantidade: 3000 }),
  // Sem centro de custo: por último ("(em branco)").
  loteBase({ id: 'i48', nome: 'i48', fechamento: '2026-09-20', prazo: 132, previsto: '400000.00', realizado: '374926.29', saldo: '25073.71', centros_custo: [], produtos: 10, quantidade: 5000 }),
  loteBase({ id: 'ml29', categoria: 'mala', nome: 'ml29', previsto: '400000.00', realizado: '0.00', saldo: '0.00', centros_custo: [], produtos: 4, quantidade: 1000 }),
]
const ORDEM = ['ag232', 'ag299', 'ag300', 'ag250', 'el01', 'el02', 'el04', 'el05', 'ml25', 'ml26', 'ml27', 'ml28', 'i48', 'ml29']
const FECHADOS = ['ag232', 'ag250', 'el01', 'el02', 'ml25', 'ml26', 'ml27', 'i48']
// M-1106: a Empresa compradora depois do Centro de custo.
const ROTULOS = ['Lote', 'Centro de custo', 'Empresa compradora', 'Situação', 'Abertura', 'Fechamento', 'Prazo', 'Valor previsto', 'Valor realizado', 'Saldo', 'Produtos', 'Quantidade', 'Transportadora', 'Taxa', 'Frete %', 'Adicional', 'DUIMP', 'Simulação']

;(async () => {
  // ═══════════════════════════════════════════════════════════════ 1. as regras soltas
  {
    assert.deepEqual(A.COLUNAS_LOTE.map((c) => c.rotulo), ROTULOS, 'as colunas, nesta ordem')
    assert.deepEqual(A.COLUNAS_LAYOUT_LOTE.map((c) => c.rotulo), ROTULOS.slice(1), 'Layout: as colunas na ordem da tela, menos Lote')
    assert.equal(A.CHAVE_COLUNAS_OCULTAS_LOTE, 'importacao.lotes.colunasOcultas')
    assert.notEqual(A.CHAVE_COLUNAS_OCULTAS_LOTE, F.CHAVE_COLUNAS_OCULTAS, 'outra chave que a da sub-aba Importação')
    assert.deepEqual(A.lerColunasOcultasLote('saldo, lote,xyz,saldo,duimp'), ['saldo', 'duimp'], 'só as do Layout (Lote nunca sai)')
    assert.deepEqual(A.lerColunasOcultasLote(null), [])
    assert.deepEqual(A.OPCOES_SITUACAO.map((o) => o.rotulo), ['Aberto', 'Fechado'])

    const ls = LOTES()
    const por = (id) => ls.find((l) => l.id === id)
    // Formatos.
    assert.equal(A.textoCentros(por('ag250')), 'Celular, Mala', 'vários centros separados por vírgula')
    assert.equal(A.textoCentros(por('i48')), '—')
    assert.equal(A.textoCentros({ centros_custo: [' Mala ', 'Mala', ''] }), 'Mala', 'sem repetir nem vazio')
    assert.equal(A.textoSituacao(por('el02')), 'Fechado')
    assert.equal(A.textoSituacao(por('ag299')), 'Aberto')
    assert.equal(A.textoPrazoLote(por('el02')), '194', 'prazo só o número')
    assert.equal(A.textoPrazoLote(por('ag299')), '—')
    assert.equal(A.textoDataLote('2026-04-22'), '22/04/2026')
    assert.equal(A.textoDataLote(null), '—')
    assert.equal(L.textoValor(por('el02').previsto), '392.000,00', 'sem R$')
    assert.equal(A.textoRealizadoLote(por('el02')), '384.286,53')
    assert.equal(A.textoSaldoLote(por('el02')), '7.713,47')
    assert.equal(A.textoRealizadoLote(por('el04')), '0,00', 'EL04: sem realizado, 0,00')
    assert.equal(A.textoSaldoLote(por('el04')), '0,00')
    assert.equal(A.textoRealizadoLote({ realizado: null }), '0,00')
    assert.equal(A.textoSaldoLote({ realizado: null, saldo: '442500.00' }), '0,00', 'saldo sem realizado: 0,00 (hoje 442.500,00)')
    assert.equal(A.textoSaldoLote({ realizado: '10.00', saldo: '-5.50' }), '-5,50')
    assert.equal(A.textoTaxaLote(por('ag300')), '5,64')
    assert.equal(A.textoTaxaLote(por('ag299')), '5,6')
    assert.equal(A.textoFreteLote(por('ag300')), '14', 'Frete % 14 (guardado 0,14)')
    assert.equal(A.textoAdicionalLote(por('ag300')), '12,00')
    assert.deepEqual([A.textoTaxaLote(por('el02')), A.textoFreteLote(por('el02')), A.textoAdicionalLote(por('el02')), A.textoTransportadora(por('el02'))], ['—', '—', '—', '—'], 'vazio "—"')
    assert.equal(A.textoDuimp(por('el02')), '26BR0002129910-3')
    assert.equal(A.textoDuimp(por('el04')), '—')
    assert.equal(A.textoInteiro(39344), '39.344')
    assert.equal(A.textoInteiro(null), '—')
    assert.equal(A.textoContagemLotes(14), '14 lotes')
    assert.equal(A.textoContagemLotes(1), '1 lote')
    assert.equal(A.textoContagemLotes(0), '0 lotes')

    // Filtros. Centro de custo: os dos lotes A–Z e "(em branco)" no fim.
    const opcoes = A.opcoesCentros(ls)
    assert.deepEqual(opcoes.map((o) => o.rotulo), ['Celular', 'Eletro', 'Mala', '(em branco)'])
    assert.deepEqual(A.opcoesCentros(ls.filter((l) => l.centros_custo.length)).map((o) => o.rotulo), ['Celular', 'Eletro', 'Mala'], 'sem lote sem centro, sem "(em branco)"')
    const filtra = (f) => A.filtrarLotes(ls, { busca: '', centros: [], situacao: [], ...f }).map((l) => l.id)
    assert.deepEqual(filtra({}), ORDEM, 'sem filtro: todos, na ordem da rota')
    assert.deepEqual(filtra({ situacao: ['aberto'] }), FECHADOS, 'só Fechado')
    assert.deepEqual(filtra({ situacao: ['aberto', 'fechado'] }), [], 'nada marcado = nenhuma linha')
    assert.deepEqual(filtra({ centros: ['Celular'] }), ORDEM.filter((id) => !['ag232', 'ag299', 'ag300'].includes(id)), 'lote com dois centros aparece se um estiver marcado')
    assert.deepEqual(filtra({ centros: ['Celular', 'Eletro', 'Mala'] }), ['i48', 'ml29'], 'só "(em branco)"')
    assert.deepEqual(filtra({ centros: ['Celular', 'Eletro', 'Mala', ''] }), [], 'nada marcado = nenhuma linha')
    assert.deepEqual(filtra({ centros: ['Inexistente'] }), ORDEM, 'só centro que não existe: desligado')
    assert.deepEqual(filtra({ busca: 'el0' }), ['el01', 'el02', 'el04', 'el05'], 'parte do nome, sem maiúscula')
    assert.deepEqual(filtra({ busca: ' ÉL02 ' }), ['el02'], 'sem acento')
    assert.deepEqual(filtra({ busca: 'mala' }), [], 'só o nome (não o centro)')
    assert.deepEqual(filtra({ busca: 'ag', situacao: ['aberto'], centros: ['Mala'] }), ['ag232', 'ag250'], 'busca e filtros juntos (e)')
    assert.equal(A.filtroDosLotesLigado(ls, { busca: '', centros: [], situacao: [] }), false)
    assert.equal(A.filtroDosLotesLigado(ls, { busca: ' ', centros: ['x'], situacao: [] }), false)
    assert.equal(A.filtroDosLotesLigado(ls, { busca: '', centros: [''], situacao: [] }), true)

    // Total: as linhas da tela; o saldo é a soma dos saldos (não previsto − realizado dos totais).
    assert.deepEqual(A.totalDaTela(ls), { previsto: 7363816, realizado: 4695900.65, saldo: 275615.35, quantidade: 39344 })
    assert.notEqual(A.totalDaTela(ls).saldo, 7363816 - 4695900.65)
    const fechados = A.filtrarLotes(ls, { busca: '', centros: [], situacao: ['aberto'] })
    assert.equal(fechados.length, 8)
    assert.equal(A.totalDaTela(fechados).saldo, 242787.18, 'só Fechado: saldo 242.787,18')
    assert.deepEqual(A.totalDaTela([]), { previsto: 0, realizado: 0, saldo: 0, quantidade: 0 })
    assert.equal(A.totalDaTela([{ previsto: '0.10', realizado: '0.10', saldo: '0.00', quantidade: 1 }, { previsto: '0.20', realizado: null, saldo: '9', quantidade: 2 }]).previsto, 0.3, 'em centavos')
    assert.equal(A.totalDaTela([{ previsto: '1', realizado: '0', saldo: '1', quantidade: 0 }]).saldo, 0, 'saldo sem realizado não entra')

    // Excel: a lista da tela com o Total; números e datas de verdade; DUIMP só o número; Simulação
    // "PDF" ou vazio; Frete % como a tela (14).
    assert.equal(A.nomeArquivoLotes('2026-12-02'), 'lotes-2026-12-02.xlsx')
    const linhas = A.linhasExcelLotes([por('el02'), por('ag300'), por('ml25')], A.COLUNAS_LOTE)
    assert.deepEqual(linhas[0], ROTULOS)
    // M-1106: a Empresa compradora depois do Centro de custo (sem empresa, em branco).
    assert.deepEqual(linhas[1], ['EL02', 'Eletro', '', 'Fechado', { data: '2026-04-22' }, { data: '2026-11-02' }, 194, 392000, 384286.53, 7713.47, 2, 800, '', '', '', '', '26BR0002129910-3', ''])
    assert.deepEqual(linhas[2], ['AG300', 'Celular', 'alfa-inventada', 'Aberto', { data: '2026-05-11' }, '', '', 489036, 480000, 9036, 4, 2000, 'fedex', 5.64, 14, 12, '', ''])
    assert.deepEqual(linhas[3].slice(7, 10), [442500, 0, 0], 'ML25: realizado e saldo 0')
    assert.equal(linhas[3][17], 'PDF', 'Simulação "PDF"')
    assert.deepEqual(linhas[4], ['Total', '', '', '', '', '', '', 1323536, 864286.53, 16749.47, '', 13080, '', '', '', '', '', ''], 'o Total no fim (Produtos sem total)')
    assert.equal(A.textoEmpresaLote({ empresa: 'alfa-inventada' }), 'alfa-inventada')
    assert.equal(A.textoEmpresaLote({ empresa: null }), '—', 'vazia: "—"')
    assert.equal(A.textoEmpresaLote({}), '—')
    assert.equal(linhas.length, 5)
    const poucas = A.linhasExcelLotes([por('el02')], A.COLUNAS_LOTE.filter((c) => ['lote', 'saldo', 'simulacao'].includes(c.chave)))
    assert.deepEqual(poucas, [['Lote', 'Saldo', 'Simulação'], ['EL02', 7713.47, ''], ['Total', 7713.47, '']], 'só as colunas à vista')
    assert.deepEqual(A.linhasExcelLotes([], A.COLUNAS_LOTE), [ROTULOS], 'sem linhas, sem Total')

    // O fim da entrada de estoque (os textos da grade).
    assert.equal(A.avisoFimDaEntrada('AG300', { bling_stock_total: 3, bling_stock_sent: 1 }), null, 'ainda lançando')
    assert.equal(A.avisoFimDaEntrada('AG300', { bling_stock_total: 0 }), null, 'nada a lançar')
    assert.deepEqual(A.avisoFimDaEntrada('AG300', { bling_stock_total: 3, bling_stock_sent: 3 }), { tipo: 'success', titulo: 'Lote AG300: entrada de estoque lançada ✓', texto: '3 lançamentos feitos.' })
    assert.equal(A.avisoFimDaEntrada('AG300', { bling_stock_total: 3, bling_stock_sent: 2, bling_stock_skipped: 1 }).titulo, 'Lote AG300: entrada de estoque (parcial)')
    assert.equal(A.avisoFimDaEntrada('AG300', { bling_stock_total: 3, bling_stock_sent: 1, bling_stock_errors: 2 }).titulo, 'Lote AG300: entrada de estoque com 2 erros')

    // Nenhum texto da lib com "Bling" ou "DI".
    const literais = [...ler('../lib/importacaoAbaLote.ts').matchAll(/(['`])((?:\\.|(?!\1).)*)\1/g)].map((m) => m[2])
    for (const t of literais) assert.doesNotMatch(t, /Bling|\bDI\b/, `texto da lib: ${t}`)
  }

  // ═══════════════════════════════════════════════════════════════ 2. a aba, montada no jsdom
  function componenteDe(rel) {
    const file = path.resolve(__dirname, rel)
    const { descriptor, errors } = parse(fs.readFileSync(file, 'utf8'), { filename: file })
    assert.deepEqual(errors, [], `${rel}: parse`)
    const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
    const css = compileStyle({ source: descriptor.styles.map((s) => s.content).join('\n'), filename: file, id: 'data-v-x', scoped: true })
    assert.deepEqual(css.errors, [], `${rel}: CSS`)
    const mod = { exports: {} }
    const requerer = (nome) => {
      if (nome === 'vue') return Vue
      if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
      if (nome === 'reka-ui') return REKA
      if (LIBS[nome]) return LIBS[nome]
      throw new Error(`import inesperado em ${rel}: ${nome}`)
    }
    new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
    return { C: mod.exports.default, descriptor, css: css.code }
  }
  const ABA = componenteDe('../components/ImportacaoLotes.vue')
  const CAIXAS = componenteDe('../components/ImportacaoCaixas.vue')
  const PAINEL = componenteDe('../components/ImportacaoLotePainel.vue')
  const PDF = componenteDe('../components/ImportacaoLotePdf.vue')
  const PAGAMENTO = componenteDe('../components/ImportacaoLotePagamento.vue')

  // ── ambiente falso ──
  const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }
  const LEITOR = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } }
  let auth = ADMIN
  let perguntas = []
  let respostas = []
  let janelas = [] // M-740: as janelas Fechar lote abertas pelo painel ({ lote, iso, emit })
  let avisos = []
  const chamadas = []
  const servidor = { lotes: [], segurar: {}, falhar: {} }
  const segura = () => {
    let soltar
    const promessa = new Promise((r) => { soltar = r })
    return { promessa, soltar }
  }
  const soma = (ls, campo) => ls.reduce((s, l) => s + Math.round(Number(l[campo] || 0) * 100), 0) / 100
  // O lote como as rotas de um lote respondem (ImportLoteOut: sem centros, produtos e quantidade).
  const saida = (l) => {
    const { centros_custo, produtos, quantidade, ...resto } = copia(l)
    return resto
  }
  const apiFalsa = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body instanceof window.FormData
      ? { arquivo: opts.body.get('file').name }
      : opts.body === undefined ? undefined : copia(opts.body)
    chamadas.push({ url, metodo, corpo })
    const chave = `${metodo} ${url}`
    if (servidor.segurar[chave]) await servidor.segurar[chave].promessa
    if (servidor.falhar[chave]) {
      const e = new Error('falhou')
      e.data = { detail: { code: servidor.falhar[chave] } }
      throw e
    }
    if (url === '/api/importacao/lotes/resumo' && metodo === 'GET') {
      const ls = servidor.lotes
      return {
        items: copia(ls),
        totais: { lotes: ls.length, previsto: soma(ls, 'previsto').toFixed(2), realizado: soma(ls, 'realizado').toFixed(2), saldo: soma(ls, 'saldo').toFixed(2), quantidade: ls.reduce((s, l) => s + l.quantidade, 0) },
      }
    }
    assert.doesNotMatch(url, /categoria=lote/)
    // 02/12/2026: a vigia da entrada de estoque lê só os lotes do departamento (ImportLoteOut).
    const dep = /^\/api\/importacao\/lotes\?categoria=(celular|eletro|mala)$/.exec(url)
    if (dep && metodo === 'GET') return servidor.lotes.filter((l) => l.categoria === dep[1]).map(saida)
    const m = /^\/api\/importacao\/lotes\/([^/?]+)(?:\/(.+))?$/.exec(url)
    assert.ok(m, `rota inesperada: ${chave}`)
    const [, id, resto] = m
    const l = servidor.lotes.find((x) => x.id === id)
    assert.ok(l, `lote ${id}`)
    if (!resto && metodo === 'PATCH') {
      Object.assign(l, corpo)
      if ('fechamento' in corpo) l.is_aberto = !corpo.fechamento
      if ('realizado' in corpo) {
        const r = Number(l.realizado || 0)
        l.realizado = r.toFixed(2)
        l.saldo = r ? (Number(l.previsto) - r).toFixed(2) : '0.00'
      }
      return saida(l)
    }
    if (!resto && metodo === 'DELETE') { servidor.lotes = servidor.lotes.filter((x) => x.id !== id); return null }
    // M-740: o POST da janela Fechar lote (a contagem da entrada de estoque vem em servidor.aoFechar).
    if (resto === 'fechar' && metodo === 'POST') {
      Object.assign(l, { fechamento: corpo.fechamento, is_aberto: false }, servidor.aoFechar || {})
      return { ...saida(l), falhas: [] }
    }
    if (resto === 'di' && metodo === 'POST') { l.tem_di_pdf = true; return saida(l) }
    if (resto === 'simulacao' && metodo === 'POST') { l.tem_simulacao_pdf = true; return saida(l) }
    if (resto === 'di-pdf' && metodo === 'DELETE') { l.tem_di_pdf = false; return saida(l) }
    if (resto === 'simulacao-pdf' && metodo === 'DELETE') { l.tem_simulacao_pdf = false; return saida(l) }
    if (resto === 'di-pagamento' && metodo === 'POST') { l.di_pagamento = { status: 'ok' }; return saida(l) }
    // M-1109: a prévia da janela do pagamento (dados falsos; M-1121: sem parceiro nem categoria).
    if (resto === 'di-pagamento' && metodo === 'GET') {
      return { empresa: null, centro_custo: null, numero_documento: l.nome, origem: `DUIMP · ${l.nome}`, lancado: false }
    }
    throw new Error(`rota inesperada: ${chave}`)
  }
  const buscas = []
  Object.assign(globalThis, {
    useApi: () => ({ api: apiFalsa, url: (p) => `https://davinci.invalid${p}` }),
    useAuthStore: () => auth,
    useToasts: () => ({
      success: (t, x) => avisos.push(['success', t, x]),
      error: (t, x) => avisos.push(['error', t, x]),
      warning: (t, x) => avisos.push(['warning', t, x]),
      info: (t, x) => avisos.push(['info', t, x]),
    }),
    confirm: (t) => { perguntas.push(t); return respostas.length ? respostas.shift() : true },
    fetch: async (url) => {
      buscas.push(url)
      return { ok: true, status: 200, blob: async () => new window.Blob(['%PDF-1.4'], { type: 'application/pdf' }) }
    },
  })
  let blobs = 0
  const blobsPorUrl = new Map()
  globalThis.URL.createObjectURL = (b) => { const u = `blob:https://davinci.invalid/${++blobs}`; blobsPorUrl.set(u, b); return u }
  globalThis.URL.revokeObjectURL = () => {}

  let aberta = null
  const todosAvisosVue = []
  function montar({ comoQuem = ADMIN, lotes = LOTES() } = {}) {
    if (aberta) aberta.desmontar()
    for (const n of [...document.body.childNodes]) n.remove()
    auth = comoQuem
    servidor.lotes = copia(lotes)
    const totais = []
    const abaRef = Vue.ref(null)
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const app = Vue.createApp({ setup: () => () => Vue.h(ABA.C, { ref: abaRef, onTotal: (n) => totais.push(n) }) })
    app.component('ImportacaoCaixas', CAIXAS.C)
    app.component('ImportacaoLotePainel', PAINEL.C)
    app.component('ImportacaoLotePdf', PDF.C)
    app.component('ImportacaoLotePagamento', PAGAMENTO.C)
    // M-754: a lista do Fornecedor do painel (a de verdade é testada em tests/importacao-m754.cjs).
    app.component('ImportacaoFornecedor', { props: ['valor', 'nome', 'api', 'desligado', 'rotulo', 'compacto', 'pelaEsquerda'], emits: ['escolher'], render() { return Vue.h('button', { type: 'button', 'data-fornecedor-lista': '', onClick: () => this.$emit('escolher', { id: 'p-duimp', nome: 'parceiro da duimp' }) }, this.nome || 'Escolher fornecedor') } })
    // M-740: a janela Fechar lote (a de verdade é testada em tests/importacao-m740.cjs).
    app.component('ImportacaoFecharLote', {
      props: ['lote', 'iso', 'api'],
      emits: ['cancelar', 'fechado'],
      setup(props, { emit }) {
        // fechar(): o que a janela de verdade faz — o POST pela api de quem abriu (a aba conta as
        // gravações no ar) e a resposta para o painel.
        const fechar = async () => emit('fechado', await props.api(`/api/importacao/lotes/${props.lote.id}/fechar`, { method: 'POST', body: { fechamento: props.iso, divisao: [] } }))
        janelas.push({ lote: props.lote.id, iso: props.iso, emit, fechar })
        return () => Vue.h('div', { 'data-janela-fechar': '' })
      },
    })
    const vueAvisos = []
    app.config.warnHandler = (m) => { vueAvisos.push(m); todosAvisosVue.push(m) }
    app.mount(raiz)
    aberta = { raiz, totais, aba: abaRef, vueAvisos, desmontar: () => { app.unmount(); raiz.remove(); aberta = null } }
    return aberta
  }
  const tabela = () => document.querySelector('table.tabela-lotes')
  const cabecalho = () => [...tabela().querySelectorAll('thead > tr > th')].map(texto)
  const linhasTela = () => [...tabela().querySelectorAll('tbody > tr[data-lote]')]
  const ids = () => linhasTela().map((tr) => tr.getAttribute('data-lote'))
  const linhaDe = (id) => tabela().querySelector(`tbody > tr[data-lote="${id}"]`)
  const celulas = (tr) => [...tr.children].map(texto)
  const total = () => tabela().querySelector('tfoot > tr[data-linha-total]')
  const mensagem = () => texto(tabela().querySelector('[data-mensagem-lotes]'))
  const acao = (nome, raiz = document) => raiz.querySelector(`[data-acao="${nome}"]`)
  const painel = () => document.querySelector('aside.painel-lote')
  const janela = () => document.querySelector('[role="dialog"]')
  const clicar = (el) => el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }))
  const digitar = (el, valor) => { el.value = valor; el.dispatchEvent(new window.Event('input', { bubbles: true })) }
  const trocar = (el, valor) => { digitar(el, valor); el.dispatchEvent(new window.Event('change', { bubbles: true })) }
  const caixa = (chave, valor) => document.querySelector(`[data-opcao-filtro="${chave}:${valor}"]`)
  const contagem = () => texto(document.querySelector('[data-contagem-lotes]'))
  const cheio = (b) => b.classList.contains('bg-primary') && b.classList.contains('border-primary') && b.classList.contains('text-primary-foreground')
  const semBlingNemDi = (onde, raiz) => {
    const t = [texto(raiz), ...[...raiz.querySelectorAll('[title],[aria-label],[placeholder]')].flatMap((e) => [e.getAttribute('title'), e.getAttribute('aria-label'), e.getAttribute('placeholder')])].filter(Boolean).join(' | ')
    assert.doesNotMatch(t, /Bling|\bDI\b/, `${onde}: sem "Bling" nem "DI"`)
  }

  // ── avisos: Carregando…, a leitura que falhou (sem número) e Nenhum lote ──
  {
    servidor.segurar['GET /api/importacao/lotes/resumo'] = segura()
    const { totais } = montar()
    await tick()
    assert.equal(mensagem(), 'Carregando…')
    assert.equal(total(), null, 'sem Total')
    assert.equal(await aberta.aba.value.releituraAutomatica(), 'lendo', 'lendo: a releitura pula')
    servidor.segurar['GET /api/importacao/lotes/resumo'].soltar()
    delete servidor.segurar['GET /api/importacao/lotes/resumo']
    await tick()
    assert.equal(linhasTela().length, 14)
    assert.deepEqual(totais, [14], 'o número da aba: totais.lotes')

    servidor.falhar['GET /api/importacao/lotes/resumo'] = 'erro_teste'
    const falha = montar()
    await tick()
    assert.equal(mensagem(), 'Não foi possível ler os lotes.')
    assert.deepEqual(falha.totais, [null], 'sem número se falhar')
    assert.equal(total(), null)
    delete servidor.falhar['GET /api/importacao/lotes/resumo']

    const vazio = montar({ lotes: [] })
    await tick()
    assert.equal(mensagem(), 'Nenhum lote.')
    assert.deepEqual(vazio.totais, [0])
    assert.equal(total(), null)
    assert.equal(contagem(), '0 lotes')
  }

  // ── a aba: título, barra, colunas, formatos, o EXEMPLO e o Total ──
  {
    const { raiz, vueAvisos } = montar()
    await tick()
    assert.deepEqual(vueAvisos, [], 'sem aviso do Vue')
    assert.deepEqual(chamadas.slice(-1).map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/lotes/resumo'])
    assert.equal(raiz.querySelector('h1'), null, 'M-409: sem título próprio (o da página, "Compras", vale)')
    // Barra: [Buscar lote...] [Centro de custo ▾] [Situação ▾] [Layout ▾] [Excel] "14 lotes".
    const barra = raiz.querySelector('[data-barra-lotes]')
    const pecas = [...barra.children].filter((el) => ![...el.attributes].some((a) => a.name.startsWith('data-menu-')))
    assert.deepEqual(pecas.map((el) => el.getAttribute('data-acao') || (el.hasAttribute('data-contagem-lotes') && 'contagem') || (el.querySelector('input[type="search"]') && 'busca')),
      ['busca', 'centro-custo', 'situacao', 'layout-lotes', 'excel-lotes', 'contagem'])
    assert.equal(barra.querySelector('input[type="search"]').placeholder, 'Buscar lote...')
    assert.deepEqual(pecas.slice(1, 5).map(texto), ['Centro de custo', 'Situação', 'Layout', 'Excel'])
    assert.equal(contagem(), '14 lotes')
    assert.ok(!barra.querySelector('.ml-auto'), 'M-412: tudo da esquerda, a contagem logo depois do Excel')
    assert.ok(barra.classList.contains('flex-wrap'))
    // Sem sub-abas, sem "+ Criar lote", sem Exportar lote…, Recarregar.
    assert.doesNotMatch(texto(raiz), /Criar lote|Exportar lote|Recarregar|Importação|Compras|Resumo|Cotação|Certificações|Frete\b(?! %)/)
    // Tabela .tabela-padrao, cabeçalho de uma linha.
    assert.ok(tabela().classList.contains('tabela-padrao'))
    assert.equal(tabela().querySelectorAll('thead > tr').length, 1, 'cabeçalho de uma linha')
    assert.deepEqual(cabecalho(), ROTULOS)
    assert.deepEqual(ids(), ORDEM, 'na ordem da rota')
    // EL02 | Eletro | Fechado | 22/04/2026 | 02/11/2026 | 194 | 392.000,00 | 384.286,53 | 7.713,47 | 2 | 800 | — | — | — | — | 26BR0002129910-3 + "PDF" | "+ PDF".
    const el02 = linhaDe('el02')
    // M-1106: a Empresa compradora logo depois do Centro de custo ("—" vazia).
    assert.deepEqual(celulas(el02).slice(0, 16), ['EL02', 'Eletro', '—', 'Fechado', '22/04/2026', '02/11/2026', '194', '392.000,00', '384.286,53', '7.713,47', '2', '800', '—', '—', '—', '—'])
    assert.equal(texto(el02.querySelector('[data-duimp-numero]')), '26BR0002129910-3')
    assert.equal(texto(el02.querySelector('[data-pdf="duimp"]')), 'PDF')
    assert.ok(el02.querySelector('[data-pdf="duimp"]').classList.contains('selo-pdf'))
    assert.equal(texto(el02.querySelector('[data-pdf="simulacao"]')), '+ PDF')
    assert.ok(el02.querySelector('[data-pdf="simulacao"]').classList.contains('selo-pdf-vazio'))
    // EL04: 0,00 e 0,00 (sem realizado); DUIMP "—" e "+ PDF".
    assert.deepEqual(celulas(linhaDe('el04')).slice(7, 10), ['1.034.000,00', '0,00', '0,00'])
    assert.equal(texto(linhaDe('el04').querySelector('[data-duimp-numero]')), '—')
    // AG299: maiúsculas, aberto, sem fechamento e prazo; king; 5,6; 18; 12,00; Simulação "PDF".
    const ag299 = celulas(linhaDe('ag299'))
    assert.deepEqual(ag299.slice(0, 16), ['AG299', 'Celular', '—', 'Aberto', '11/05/2026', '—', '—', '390.480,00', '372.393,60', '18.086,40', '7', '636', 'king', '5,6', '18', '12,00'])
    assert.equal(ag299[17], 'PDF')
    assert.deepEqual(celulas(linhaDe('ag300')).slice(13, 16), ['5,64', '14', '12,00'], 'Taxa 5,64; Frete % 14; Adicional 12,00')
    assert.equal(celulas(linhaDe('ag300'))[2], 'alfa-inventada', 'M-1106: o apelido da Empresa compradora')
    assert.equal(linhaDe('ag300').querySelector('[data-empresa-lote]').title, 'alfa-inventada')
    assert.equal(celulas(linhaDe('ag250'))[1], 'Celular, Mala')
    assert.equal(celulas(linhaDe('i48'))[1], '—')
    assert.deepEqual(celulas(linhaDe('ml25')).slice(7, 12), ['442.500,00', '0,00', '0,00', '22', '10.280'], 'ML25: saldo 0,00')
    // Lote: maiúsculas, link sublinhado, à esquerda (1ª coluna).
    const link = linhaDe('ag232').querySelector('button.lote-link')
    assert.ok(link.classList.contains('uppercase') && link.classList.contains('underline'))
    assert.equal(texto(link), 'AG232')
    assert.equal(link.getAttribute('aria-expanded'), 'false')
    // Total: Valor previsto, Valor realizado, Saldo (soma dos saldos) e Quantidade; Produtos sem total.
    assert.deepEqual(celulas(total()), ['Total', '', '', '', '', '', '', '7.363.816,00', '4.695.900,65', '275.615,35', '', '39.344', '', '', '', '', '', ''])
    assert.ok(total().closest('tfoot'), 'a última linha (tfoot)')
    // Nada se edita na tabela.
    assert.equal(tabela().querySelectorAll('input, select, textarea').length, 0)
    semBlingNemDi('aba Lote', raiz)
    // Estilo: Total em negrito e na cor do cabeçalho; linha aberta em --tema-cabecalho; a tabela e
    // o painel lado a lado; selo do PDF como o do painel.
    const css = ABA.css.replace(/\s+/g, ' ')
    assert.match(css, /\.tabela-lotes > tfoot > tr\.linha-total > td\[data-v-x\] \{[^}]*font-weight: 700;[^}]*background-color: hsl\(var\(--tema-cabecalho\)\);/)
    assert.match(css, /\.tabela-lotes > tbody > tr\.linha-aberta > td\[data-v-x\] \{ background-color: hsl\(var\(--tema-cabecalho\)\); \}/)
    assert.match(css, /\.lotes-e-painel\[data-v-x\] \{ position: relative; display: flex; align-items: flex-start; gap: 12px; \}/)
    assert.match(css, /\.lotes-e-painel\[data-v-x\] > :first-child \{ flex: 1 1 0%; min-width: 0; \}/, 'a tabela encolhe')
    assert.match(css, /\.thead-fixo\[data-v-x\] \{ position: sticky; top: 0;/, 'cabeçalho parado ao rolar')
  }

  // ── filtros: Situação, Centro de custo, busca, juntos, nada marcado, Limpar filtro ──
  {
    montar()
    await tick()
    // Só Fechado: 8 lotes, saldo 242.787,18; botão cheio na cor do tema.
    caixa('situacao', 'aberto').click()
    await tick()
    assert.deepEqual(ids(), FECHADOS)
    assert.equal(contagem(), '8 lotes', 'os que estão na tela')
    assert.equal(celulas(total())[9], '242.787,18', 'Total com filtro')
    assert.ok(cheio(acao('situacao')), 'Situação ligada: botão cheio')
    assert.ok(!cheio(acao('centro-custo')))
    assert.ok(!cheio(acao('layout-lotes')))
    // Centro de custo: os dos lotes A–Z e "(em branco)" no fim, com "Marcar todas · Limpar".
    const menuCentro = document.querySelector('[data-menu-centro-custo]')
    assert.deepEqual([...menuCentro.querySelectorAll('label')].map(texto), ['Celular', 'Eletro', 'Mala', '(em branco)'])
    assert.ok(acao('centro_custo-marcar-todas', menuCentro) && acao('centro_custo-limpar', menuCentro), '"Marcar todas · Limpar"')
    assert.deepEqual([...document.querySelector('[data-menu-situacao]').querySelectorAll('label')].map(texto), ['Aberto', 'Fechado'])
    // Só Celular (+ Fechado): o lote com dois centros aparece; o sem centro não.
    for (const c of ['Eletro', 'Mala', '']) {
      caixa('centro_custo', c).click()
      await tick()
    }
    assert.deepEqual(ids(), ['ag232', 'ag250'])
    assert.ok(cheio(acao('centro-custo')))
    assert.equal(celulas(total())[9], '90.000,00')
    // Nada marcado = nenhuma linha: o aviso, sem Total; "Limpar filtro" limpa busca e filtros.
    clicar(acao('centro_custo-limpar', menuCentro))
    await tick()
    assert.deepEqual(ids(), [])
    assert.equal(mensagem(), 'Nenhum lote com esse filtro. Limpar filtro')
    assert.equal(total(), null, 'sem Total')
    assert.equal(contagem(), '0 lotes')
    const busca = document.querySelector('[data-campo="busca-lote"]')
    digitar(busca, 'zzz')
    await tick()
    clicar(acao('limpar-filtro-lotes'))
    await tick()
    assert.deepEqual(ids(), ORDEM)
    assert.equal(busca.value, '')
    assert.ok(!cheio(acao('situacao')) && !cheio(acao('centro-custo')), 'filtros desligados')
    assert.equal(celulas(total())[9], '275.615,35')
    // Busca: parte do nome, sem maiúscula nem acento; com filtro, juntos.
    digitar(busca, 'ÉL0')
    await tick()
    assert.deepEqual(ids(), ['el01', 'el02', 'el04', 'el05'])
    caixa('situacao', 'fechado').click()
    await tick()
    assert.deepEqual(ids(), ['el04', 'el05'], 'busca e Situação juntas')
    assert.deepEqual(celulas(total()).slice(7, 12), ['1.549.800,00', '0,00', '0,00', '', '2.428'])
    clicar(acao('situacao-marcar-todas'))
    digitar(busca, '')
    await tick()
    assert.deepEqual(ids(), ORDEM)
  }

  // ── Layout: as colunas (menos Lote), "Marcar todas · Limpar", guardado neste navegador ──
  {
    localStorage.removeItem('importacao.lotes.colunasOcultas')
    montar()
    await tick()
    const menu = document.querySelector('[data-menu-layout-lotes]')
    assert.deepEqual([...menu.querySelectorAll('label')].map(texto), ROTULOS.slice(1), 'as colunas na ordem da tela, menos Lote')
    assert.ok([...menu.querySelectorAll('input[type="checkbox"]')].every((c) => c.checked), 'começam marcadas')
    document.querySelector('[data-campo="layout-lotes-centro_custo"]').click()
    document.querySelector('[data-campo="layout-lotes-saldo"]').click()
    await tick()
    assert.deepEqual(cabecalho(), ROTULOS.filter((r) => r !== 'Centro de custo' && r !== 'Saldo'))
    assert.equal(linhaDe('el02').children.length, 16)
    assert.deepEqual(celulas(total()).slice(0, 9), ['Total', '', '', '', '', '', '7.363.816,00', '4.695.900,65', ''], 'o Total acompanha as colunas')
    assert.equal(localStorage.getItem('importacao.lotes.colunasOcultas'), 'centro_custo,saldo', 'fica neste navegador')
    // Busca e filtros não ficam guardados; o Layout fica.
    digitar(document.querySelector('[data-campo="busca-lote"]'), 'ml')
    caixa('situacao', 'aberto').click()
    await tick()
    assert.deepEqual(ids(), ['ml25', 'ml26', 'ml27'])
    montar()
    await tick()
    assert.deepEqual(cabecalho(), ROTULOS.filter((r) => r !== 'Centro de custo' && r !== 'Saldo'), 'o Layout volta')
    assert.equal(document.querySelector('[data-campo="busca-lote"]').value, '', 'a busca não')
    assert.deepEqual(ids(), ORDEM, 'os filtros não')
    clicar(acao('layout-lotes-limpar'))
    await tick()
    assert.deepEqual(cabecalho(), ['Lote'], 'Lote nunca sai')
    assert.deepEqual(celulas(total()), ['Total'])
    clicar(acao('layout-lotes-marcar-todas'))
    await tick()
    assert.deepEqual(cabecalho(), ROTULOS)
    assert.equal(localStorage.getItem('importacao.lotes.colunasOcultas'), '')
  }

  // ── Excel: a lista da tela com o Total ("lotes-<hoje>.xlsx") ──
  {
    montar()
    await tick()
    caixa('situacao', 'aberto').click()
    document.querySelector('[data-campo="layout-lotes-transportadora"]').click()
    await tick()
    const baixados = []
    const clickOriginal = window.HTMLAnchorElement.prototype.click
    window.HTMLAnchorElement.prototype.click = function () { baixados.push({ nome: this.download, href: this.getAttribute('href') }) }
    const BlobJsdom = globalThis.Blob
    globalThis.Blob = BlobNode
    try {
      clicar(acao('excel-lotes'))
    } finally {
      globalThis.Blob = BlobJsdom
      window.HTMLAnchorElement.prototype.click = clickOriginal
    }
    assert.equal(baixados.length, 1)
    assert.equal(baixados[0].nome, `lotes-${HOJE}.xlsx`)
    const blob = blobsPorUrl.get(baixados[0].href)
    assert.equal(blob.type, PLANILHA.TIPO_XLSX)
    const conteudo = Buffer.from(await blob.arrayBuffer()).toString('utf8')
    assert.match(conteudo, /<sheet name="Lotes"/)
    assert.match(conteudo, /<t xml:space="preserve">Total<\/t>/)
    assert.match(conteudo, /<v>242787\.18<\/v>/, 'o saldo do Total (só Fechado) como número')
    assert.match(conteudo, /<v>384286\.53<\/v>/)
    assert.match(conteudo, /<t xml:space="preserve">26BR0002129910-3<\/t>/, 'DUIMP só o número')
    assert.doesNotMatch(conteudo, /Transportadora/, 'só as colunas à vista')
    assert.doesNotMatch(conteudo, /AG299/, 'só as linhas à vista')
    clicar(acao('layout-lotes-marcar-todas'))
    await tick()
  }

  // ── M-474: a ordem das colunas, arrastando a linha no Layout ▾ ──
  {
    const CHAVE = 'importacao.lotes.colunasOrdem'
    const OCULTAS = 'importacao.lotes.colunasOcultas'
    const FABRICA = A.COLUNAS_LOTE.slice(1).map((c) => c.chave)
    const antesDe = (chave, alvo, ordem = FABRICA) => ordem.filter((c) => c !== chave).flatMap((c) => (c === alvo ? [chave, c] : [c]))
    const guardada = () => localStorage.getItem(CHAVE)
    const menu = () => document.querySelector('[data-menu-layout-lotes]')
    const noMenu = () => [...menu().querySelectorAll('[data-ordem-item]')].map((b) => b.dataset.ordemItem)
    const bloco = (c) => menu().querySelector(`[data-ordem-item="${c}"]`)
    const alca = (c) => bloco(c).querySelector('.ordem-alca')
    const nome = (c) => bloco(c).querySelector('label > span')
    const caixinha = (c) => document.querySelector(`[data-campo="layout-lotes-${c}"]`)
    // As linhas que o Excel recebe.
    const excel = () => {
      const { gerarXlsx } = PLANILHA
      const clickOriginal = window.HTMLAnchorElement.prototype.click
      let linhasDele
      PLANILHA.gerarXlsx = (ls) => { linhasDele = ls; return '' }
      window.HTMLAnchorElement.prototype.click = () => {}
      try { clicar(acao('excel-lotes')) } finally {
        PLANILHA.gerarXlsx = gerarXlsx
        window.HTMLAnchorElement.prototype.click = clickOriginal
      }
      return linhasDele
    }
    // Cada coluna da tela: o título, as células e o Total (inteiros: largura, classes, dicas e botões) e
    // a coluna do Excel, pelo nome do título.
    const retrato = () => {
      const linhasDele = excel()
      return Object.fromEntries([...tabela().querySelectorAll('thead th')].map((th, i) => [th.dataset.coluna, [
        th.outerHTML, ...linhasTela().map((tr) => tr.children[i].outerHTML), total().children[i].outerHTML, ...linhasDele.map((l) => l[i]),
      ]]))
    }
    let deFabrica
    // A tela inteira numa ordem: menu, título, célula, Total e Excel, 1 para 1; o Lote sempre na frente.
    const confere = (ordem, visiveis = ordem) => {
      assert.deepEqual(noMenu(), ordem)
      const agora = retrato()
      assert.deepEqual(Object.keys(agora), ['lote', ...visiveis])
      for (const c of Object.keys(agora)) assert.deepEqual(agora[c], deFabrica[c], c)
      assert.ok([...linhasTela(), total()].every((tr) => tr.children.length === visiveis.length + 1))
      assert.ok(linhasTela().every((tr) => tr.firstElementChild.querySelector('button.lote-link')), 'o link do Lote na 1ª')
      assert.equal(texto(total().firstElementChild), 'Total')
      if (visiveis.includes('duimp')) assert.ok(linhasTela().every((tr) => tr.children[visiveis.indexOf('duimp') + 1].querySelector('[data-pdf="duimp"]')))
      if (visiveis.includes('simulacao')) assert.ok(linhasTela().every((tr) => tr.children[visiveis.indexOf('simulacao') + 1].querySelector('[data-pdf="simulacao"]')))
    }
    // Cada linha do menu com 24px, na ordem em que está; `solta` põe o ponteiro logo acima do meio do alvo.
    const medida = window.Element.prototype.getBoundingClientRect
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
    const levantada = () => menu().querySelector('.ordem-levantada')?.dataset.ordemItem
    const traco = () => menu().querySelector('.ordem-traco-antes')?.dataset.ordemItem

    localStorage.removeItem(CHAVE)
    localStorage.removeItem(OCULTAS)
    montar()
    await tick()
    deFabrica = retrato()
    assert.equal(Object.keys(deFabrica).length, 18)
    confere(FABRICA)
    assert.equal(guardada(), null, 'abrir não grava')

    // O menu: 256px; no alto, numa linha, 6px entre eles; cada coluna num div de 24px, com a alça e, ao
    // lado, o label da caixinha. O Lote fica fora.
    assert.ok(menu().classList.contains('w-64'))
    const alto = menu().firstElementChild
    assert.equal(alto.className, 'flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs')
    assert.deepEqual([...alto.children].map(texto), ['Marcar todas', '·', 'Limpar', '·', 'Ordem original'])
    assert.deepEqual([acao('layout-lotes-ordem-original').type, acao('layout-lotes-ordem-original').className], ['button', acao('layout-lotes-limpar').className])
    for (const c of FABRICA) {
      assert.equal(bloco(c).children.length, 1)
      const linha = bloco(c).firstElementChild
      assert.ok(linha.classList.contains('ordem-linha') && linha.classList.contains('h-6'))
      assert.deepEqual([...linha.children].map((el) => el.tagName), ['SPAN', 'LABEL'])
      assert.deepEqual([linha.firstElementChild.className, linha.firstElementChild.title], ['ordem-alca', 'Arraste para mudar a ordem'])
      assert.ok(linha.lastElementChild.contains(caixinha(c)))
    }

    // EXEMPLO: Saldo para antes de Centro de custo, pela alça (na hora). Só muda ao soltar, sem reler o
    // servidor; ficam a busca, o filtro, o painel e as linhas da tabela.
    digitar(document.querySelector('[data-campo="busca-lote"]'), 'l')
    caixa('situacao', 'aberto').click()
    clicar(linhaDe('el02').querySelector('button.lote-link'))
    await tick()
    const [lidas, naTela, trDe] = [chamadas.length, ids(), linhaDe('el02')]
    assert.deepEqual(naTela, ['el01', 'el02', 'ml25', 'ml26', 'ml27'])
    await ponteiro(alca('saldo'), 'pointerdown', meio('saldo'))
    assert.equal(levantada(), 'saldo')
    await ponteiro(window, 'pointermove', meio('centro_custo') - 4)
    assert.deepEqual([traco(), noMenu(), guardada()], ['centro_custo', FABRICA, null])
    await ponteiro(window, 'pointerup', meio('centro_custo') - 4)
    const NOVA = antesDe('saldo', 'centro_custo')
    assert.deepEqual([noMenu(), guardada(), localStorage.getItem(OCULTAS)], [NOVA, JSON.stringify(NOVA), null])
    assert.deepEqual(cabecalho(), ['Lote', 'Saldo', ...ROTULOS.slice(1).filter((r) => r !== 'Saldo')])
    assert.deepEqual(celulas(linhaDe('el02')).slice(0, 5), ['EL02', '7.713,47', 'Eletro', '—', 'Fechado'])
    assert.deepEqual(celulas(total()).slice(0, 3), ['Total', '127.713,47', ''], 'a soma vai junto')
    const planilha = excel()
    assert.deepEqual([planilha[0], planilha.at(-1).slice(0, 3)], [cabecalho(), ['Total', 127713.47, '']], 'Excel igual')
    assert.deepEqual([chamadas.length, ids(), linhaDe('el02') === trDe, painel().getAttribute('data-painel-lote')], [lidas, naTela, true, 'el02'])
    clicar(acao('fechar-painel'))
    digitar(document.querySelector('[data-campo="busca-lote"]'), '')
    clicar(acao('situacao-marcar-todas'))
    await tick()
    confere(NOVA)

    // Pelo nome: só depois de 4px, e o clique que vem ao soltar não marca; o clique simples marca, e a
    // caixinha não arrasta.
    await ponteiro(nome('duimp'), 'pointerdown', meio('duimp'))
    await ponteiro(window, 'pointermove', meio('duimp') - 3)
    assert.equal(levantada(), undefined)
    await ponteiro(window, 'pointermove', meio('duimp') - 10)
    assert.equal(levantada(), 'duimp')
    await ponteiro(window, 'pointermove', meio('prazo') - 4)
    const solto = ponteiro(window, 'pointerup', meio('prazo') - 4)
    nome('duimp').click()
    await solto
    const DUAS = antesDe('duimp', 'prazo', NOVA)
    assert.equal(caixinha('duimp').checked, true)
    confere(DUAS)
    await ponteiro(caixinha('taxa'), 'pointerdown', meio('taxa'))
    await ponteiro(window, 'pointermove', 2)
    assert.equal(levantada(), undefined)
    await ponteiro(window, 'pointerup', 2)
    await ponteiro(nome('taxa'), 'pointerdown', meio('taxa'))
    await ponteiro(window, 'pointerup', meio('taxa'))
    nome('taxa').click()
    await tick()
    assert.equal(caixinha('taxa').checked, false)
    confere(DUAS, DUAS.filter((c) => c !== 'taxa'))

    // Esc e o toque cancelado: nada muda.
    for (const cancelar of [
      () => window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })),
      () => ponteiro(window, 'pointercancel', 2),
    ]) {
      await ponteiro(alca('prazo'), 'pointerdown', meio('prazo'))
      await ponteiro(window, 'pointermove', 2)
      assert.equal(traco(), 'saldo')
      await cancelar()
      await ponteiro(window, 'pointerup', 2)
      assert.deepEqual([levantada(), noMenu(), guardada()], [undefined, DUAS, JSON.stringify(DUAS)])
    }

    // Caixinhas, Limpar e Marcar todas não mudam a ordem: a escondida guarda o lugar.
    caixinha('taxa').click()
    caixinha('saldo').click()
    await tick()
    confere(DUAS, DUAS.filter((c) => c !== 'saldo'))
    caixinha('saldo').click()
    await tick()
    confere(DUAS)
    clicar(acao('layout-lotes-limpar'))
    await tick()
    assert.deepEqual([cabecalho(), celulas(total()), noMenu()], [['Lote'], ['Total'], DUAS])
    clicar(acao('layout-lotes-marcar-todas'))
    await tick()
    confere(DUAS)

    // Recarregar: igual. O menu some no meio do arrasto: nada muda.
    montar()
    await tick()
    confere(DUAS)
    await ponteiro(alca('prazo'), 'pointerdown', meio('prazo'))
    await ponteiro(window, 'pointermove', 2)
    montar()
    await ponteiro(window, 'pointerup', 2)
    assert.equal(guardada(), JSON.stringify(DUAS))
    confere(DUAS)

    // Ordem original: a de fábrica, sem a chave; as caixinhas e os filtros ficam.
    caixinha('saldo').click()
    caixa('situacao', 'aberto').click()
    await tick()
    clicar(acao('layout-lotes-ordem-original'))
    await tick()
    assert.deepEqual([noMenu(), cabecalho()], [FABRICA, ROTULOS.filter((r) => r !== 'Saldo')])
    assert.deepEqual([guardada(), localStorage.getItem(OCULTAS), ids()], [null, 'saldo', FECHADOS])
    localStorage.removeItem(OCULTAS)

    // Guardada estragada, com "lote", desconhecida, repetida ou faltando (EXEMPLO: só Simulação e
    // DUIMP). Ler não grava.
    for (const [valor, esperada] of [
      ['{{{', FABRICA], ['', FABRICA], ['saldo,duimp', FABRICA], ['{"saldo":1}', FABRICA],
      [JSON.stringify(['lote', 'coluna_velha', ...DUAS, 'saldo']), DUAS],
      [JSON.stringify(DUAS.filter((c) => c !== 'centro_custo')), antesDe('centro_custo', 'saldo', DUAS)],
      ['["simulacao","duimp"]', antesDe('simulacao', 'duimp')],
    ]) {
      localStorage.setItem(CHAVE, valor)
      montar()
      await tick()
      confere(esperada)
      assert.equal(guardada(), valor)
    }
    localStorage.removeItem(CHAVE)
    window.Element.prototype.getBoundingClientRect = medida

    // A peça é a comum: nada dela copiado na aba. As cores dela são do tema (Amarelo e Azul têm as suas).
    assert.doesNotMatch(ler('../components/ImportacaoLotes.vue'), /draggable|@drag|pointermove|pointerup|Arraste para|\.ordem-/)
    const temas = ler('../assets/css/globals.css')
    for (const cor of ['--primary', '--tema-cabecalho']) {
      assert.ok(ler('../assets/css/ordemColunas.css').includes(`hsl(var(${cor}))`), cor)
      for (const tema of ['amarelo', 'azul']) assert.match(temas, new RegExp(`\\[data-tema="${tema}"\\] \\{[^}]*${cor}: `), `${tema}: ${cor}`)
    }
  }

  // ── painel: abre, fecha e troca; a linha aberta; o que muda nele aparece na linha e no Total ──
  {
    montar()
    await tick()
    avisos = []
    perguntas = []
    const abrir = (id) => clicar(linhaDe(id).querySelector('button.lote-link'))
    abrir('el02')
    await tick()
    assert.ok(painel(), 'abre')
    assert.equal(painel().getAttribute('data-painel-lote'), 'el02')
    assert.equal(texto(painel().querySelector('[data-nome-painel]')), 'EL02')
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Eletro · fechado', 'pelo departamento do lote')
    assert.equal(texto(painel().querySelector('[data-rodape]')), '2 produtos · 800 peças', 'rodapé com produtos e quantidade da rota')
    assert.equal(linhaDe('el02').getAttribute('aria-selected'), 'true')
    assert.ok(linhaDe('el02').classList.contains('linha-aberta'), 'a linha aberta em --tema-cabecalho')
    assert.equal(linhaDe('el02').querySelector('button.lote-link').getAttribute('aria-expanded'), 'true')
    assert.ok(painel().parentElement.classList.contains('lotes-e-painel'), 'ao lado da tabela (que encolhe)')
    assert.equal(await aberta.aba.value.releituraAutomatica(), 'janela', 'painel aberto: a releitura pula')
    abrir('el02')
    await tick()
    assert.equal(painel(), null, 'de novo, fecha')
    assert.equal(linhaDe('el02').getAttribute('aria-selected'), null)
    abrir('el02')
    await tick()
    abrir('ml25')
    await tick()
    assert.equal(painel().getAttribute('data-painel-lote'), 'ml25', 'outro, troca')
    assert.equal(texto(painel().querySelector('[data-rodape]')), '22 produtos · 10.280 peças')
    assert.ok(!linhaDe('el02').classList.contains('linha-aberta'))
    clicar(acao('fechar-painel'))
    await tick()
    assert.equal(painel(), null, 'o X fecha')

    // Valor realizado do EL04 (Eletro: digitado) → a linha e o Total; centros, produtos e quantidade ficam.
    abrir('el04')
    await tick()
    let n = chamadas.length
    trocar(painel().querySelector('[data-campo="realizado"]'), '1.000,00')
    await tick()
    assert.deepEqual(chamadas.slice(n).map((c) => [c.metodo, c.url, c.corpo]), [['PATCH', '/api/importacao/lotes/el04', { realizado: 1000 }]])
    assert.deepEqual(celulas(linhaDe('el04')).slice(0, 12), ['EL04', 'Eletro', '—', 'Aberto', '11/05/2026', '—', '—', '1.034.000,00', '1.000,00', '1.033.000,00', '3', '1.000'])
    assert.deepEqual(celulas(total()).slice(7, 10), ['7.363.816,00', '4.696.900,65', '1.308.615,35'], 'o Total muda')
    assert.equal(texto(painel().querySelector('[data-saldo]')), 'R$ 1.033.000,00')
    // Transportadora, Taxa e Frete % (os 3 departamentos) → a linha.
    trocar(painel().querySelector('[data-campo="transportadora"]'), 'king')
    trocar(painel().querySelector('[data-campo="frete_pct"]'), '14')
    await tick()
    assert.deepEqual(celulas(linhaDe('el04')).slice(12, 15), ['king', '—', '14'])
    assert.equal(servidor.lotes.find((l) => l.id === 'el04').frete_pct, 0.14, 'guarda 0,14')
    // Erro de gravação: o aviso acima da tabela.
    servidor.falhar['PATCH /api/importacao/lotes/el04'] = 'erro_teste'
    trocar(painel().querySelector('[data-campo="transportadora"]'), 'fedex')
    await tick()
    assert.equal(texto(document.querySelector('[data-aviso-lotes]')), 'Falha ao salvar lote: erro_teste')
    // 02/12/2026: o X fecha o aviso; a lista relida inteira também (antes, ficava até sair da aba).
    clicar(acao('fechar-aviso-lotes'))
    await tick()
    assert.equal(document.querySelector('[data-aviso-lotes]'), null, 'o X fecha o aviso')
    trocar(painel().querySelector('[data-campo="transportadora"]'), 'tnt')
    await tick()
    assert.equal(texto(document.querySelector('[data-aviso-lotes]')), 'Falha ao salvar lote: erro_teste')
    delete servidor.falhar['PATCH /api/importacao/lotes/el04']
    clicar(acao('fechar-painel'))
    await tick()
    assert.equal(await aberta.aba.value.releituraAutomatica(), 'relida')
    await tick()
    assert.equal(document.querySelector('[data-aviso-lotes]'), null, 'relida inteira: o aviso some')
    abrir('el04')
    await tick()

    // Fechar lote (Celular): M-740 — a janela Fechar lote (sem pergunta); a linha "Fechado"; a entrada
    // de estoque vigiada até o fim (aqui, como se outra parte ainda estivesse sendo lançada).
    abrir('ag300')
    await tick()
    perguntas = []
    janelas = []
    clicar(acao('fechar-lote', painel()))
    await tick()
    assert.deepEqual(perguntas, [], 'sem a pergunta de antes')
    assert.deepEqual(janelas.map((j) => [j.lote, j.iso]), [['ag300', HOJE]])
    const ag300 = servidor.lotes.find((l) => l.id === 'ag300')
    servidor.aoFechar = { bling_stock_total: 4, bling_stock_sent: 1 }
    await janelas.at(-1).fechar()
    await tick()
    assert.deepEqual(chamadas.at(-1), { url: '/api/importacao/lotes/ag300/fechar', metodo: 'POST', corpo: { fechamento: HOJE, divisao: [] } })
    assert.equal(celulas(linhaDe('ag300'))[3], 'Fechado')
    assert.equal(celulas(linhaDe('ag300'))[5], L.textoData(HOJE))
    let nVigia = chamadas.length
    await aberta.aba.value.passoVigia()
    await tick()
    assert.equal(texto(painel().querySelector('[data-linha="estoque"] .painel-texto')), 'lançando 1 de 4')
    // 02/12/2026: a vigia lê só os lotes do departamento do lote (a leitura leve da grade), não o
    // resumo inteiro; com a aba do navegador escondida, pula a vez.
    assert.deepEqual(chamadas.slice(nVigia).map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/lotes?categoria=celular'], 'a vigia: só o departamento')
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true })
    nVigia = chamadas.length
    await aberta.aba.value.passoVigia()
    assert.equal(chamadas.length, nVigia, 'aba escondida: a vigia não lê')
    delete document.visibilityState
    Object.assign(ag300, { bling_stock_sent: 4 })
    await aberta.aba.value.passoVigia()
    await tick()
    assert.equal(texto(painel().querySelector('[data-linha="estoque"] .painel-texto')), '4 lançamentos feitos')
    assert.deepEqual(avisos.filter((a) => a[0] === 'success'), [['success', 'Lote AG300: entrada de estoque lançada ✓', '4 lançamentos feitos.']])
    // 02/12/2026: o lote vigiado excluído em outro lugar (o departamento lido e ele não veio): a vigia
    // para em silêncio.
    abrir('ag299')
    await tick()
    janelas = []
    clicar(acao('fechar-lote', painel()))
    await tick()
    servidor.aoFechar = { bling_stock_total: 2, bling_stock_sent: 1 }
    await janelas.at(-1).fechar()
    await tick()
    servidor.lotes = servidor.lotes.filter((l) => l.id !== 'ag299')
    avisos = []
    nVigia = chamadas.length
    await aberta.aba.value.passoVigia()
    assert.deepEqual(chamadas.slice(nVigia).map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/lotes?categoria=celular'])
    nVigia = chamadas.length
    await aberta.aba.value.passoVigia()
    assert.equal(chamadas.length, nVigia, 'parou: nada mais lido')
    assert.deepEqual(avisos, [], 'em silêncio')
    servidor.lotes.push(copia(LOTES().find((l) => l.id === 'ag299')))

    // Excluir lote: a pergunta de antes; a linha sai, o painel fecha, o número da aba muda.
    abrir('ml29')
    await tick()
    perguntas = []
    respostas = [true]
    clicar(acao('excluir-lote', painel()))
    await tick()
    assert.deepEqual(perguntas, ['Excluir lote ML29? Isso apaga TODAS as quantidades pedidas dele.'])
    assert.equal(linhaDe('ml29'), null)
    assert.equal(painel(), null)
    assert.equal(aberta.totais.at(-1), 13)
    assert.equal(contagem(), '13 lotes')
  }

  // ── botões do PDF: abrem a janela (não o painel); com e sem arquivo; inserida a DUIMP, o pagamento ──
  {
    const lotes = LOTES()
    lotes.find((l) => l.id === 'ag232').di_numero = '26BR0000000001-1'
    montar({ lotes })
    await tick()
    buscas.length = 0
    clicar(linhaDe('el02').querySelector('[data-pdf="duimp"]'))
    await tick()
    assert.equal(painel(), null, 'não abre o painel')
    assert.ok(document.querySelector('[data-janela-pdf="duimp"]'))
    assert.equal(texto(document.querySelector('[data-titulo-janela]')), 'DUIMP do lote EL02 · 26BR0002129910-3')
    assert.deepEqual(buscas, ['https://davinci.invalid/api/importacao/lotes/el02/di-pdf'], 'o PDF abre dentro')
    assert.equal(await aberta.aba.value.releituraAutomatica(), 'janela', 'janela aberta: a releitura pula')
    semBlingNemDi('janela do PDF', janela())
    clicar(acao('fechar-janela'))
    await tick()
    assert.equal(janela(), null)
    // Simulação do ML25 (tem arquivo).
    clicar(linhaDe('ml25').querySelector('[data-pdf="simulacao"]'))
    await tick()
    assert.equal(texto(document.querySelector('[data-titulo-janela]')), 'Simulação do lote ML25')
    clicar(acao('fechar-janela'))
    await tick()
    // "+ PDF" da Simulação do EL02: inserir → a linha mostra "PDF"; sem oferta de pagamento.
    clicar(linhaDe('el02').querySelector('[data-pdf="simulacao"]'))
    await tick()
    assert.equal(texto(acao('inserir-pdf')), 'Inserir PDF')
    assert.equal(acao('apagar-pdf').disabled, true, 'Apagar apagado sem arquivo')
    perguntas = []
    let seletor = janela().querySelector('input[type="file"]')
    Object.defineProperty(seletor, 'files', { value: [new window.File(['%PDF'], 's.pdf', { type: 'application/pdf' })], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(chamadas.at(-1), { url: '/api/importacao/lotes/el02/simulacao', metodo: 'POST', corpo: { arquivo: 's.pdf' } })
    assert.equal(texto(linhaDe('el02').querySelector('[data-pdf="simulacao"]')), 'PDF', 'aparece na linha')
    assert.deepEqual(perguntas, [])
    clicar(acao('fechar-janela'))
    await tick()
    // "+ PDF" da DUIMP do EL04 (sem número): o aviso "Falta o nº da DUIMP".
    avisos = []
    clicar(linhaDe('el04').querySelector('[data-pdf="duimp"]'))
    await tick()
    seletor = janela().querySelector('input[type="file"]')
    Object.defineProperty(seletor, 'files', { value: [new window.File(['%PDF'], 'd.pdf', { type: 'application/pdf' })], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.equal(texto(linhaDe('el04').querySelector('[data-pdf="duimp"]')), 'PDF')
    assert.deepEqual(avisos, [['warning', 'Falta o nº da DUIMP', 'Preencha o nº da DUIMP no lote para poder lançar o pagamento.']])
    clicar(acao('fechar-janela'))
    await tick()
    // DUIMP do AG232 (com número, sem pagamento): a oferta e a janela do pagamento.
    perguntas = []
    respostas = [true]
    clicar(linhaDe('ag232').querySelector('[data-pdf="duimp"]'))
    await tick()
    seletor = janela().querySelector('input[type="file"]')
    Object.defineProperty(seletor, 'files', { value: [new window.File(['%PDF'], 'd.pdf', { type: 'application/pdf' })], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(perguntas, ['Inserir o pagamento da DUIMP para o lote AG232?'])
    assert.equal(document.querySelector('[data-janela-pdf]'), null, 'a do PDF fecha')
    assert.ok(document.querySelector('[data-janela-pagamento]'), 'a do pagamento abre')
    assert.equal(texto(document.querySelector('[data-janela-pagamento] [data-titulo-janela]')), 'Pagamento da DUIMP — AG232')
    assert.equal(await aberta.aba.value.releituraAutomatica(), 'janela')
    clicar(document.querySelector('[data-janela-pagamento] button[aria-label="Fechar"]'))
    await tick()
    assert.equal(janela(), null)
  }

  // ── 02/12/2026: a oferta do pagamento depois do PDF da DUIMP inserido pelo painel é do lote do envio,
  // mesmo com o painel já em outro lote (antes, a janela abria com o lote à vista e o "Lançar
  // pagamento" gravava as parcelas no lote errado) ──
  {
    const lotes = LOTES()
    lotes.find((l) => l.id === 'ag232').di_numero = '26BR0000000001-1'
    Object.assign(lotes.find((l) => l.id === 'ag299'), { di_numero: '26BR0000000002-2', tem_di_pdf: true })
    montar({ lotes })
    await tick()
    const abrir = (id) => clicar(linhaDe(id).querySelector('button.lote-link'))
    const tituloPagamento = () => texto(document.querySelector('[data-janela-pagamento] [data-titulo-janela]'))
    abrir('ag232')
    await tick()
    clicar(painel().querySelector('[data-pdf="duimp"]'))
    await tick()
    // O envio demora (PDF grande ou rede lenta): a pessoa fecha a janela do PDF e abre o AG299.
    servidor.segurar['POST /api/importacao/lotes/ag232/di'] = segura()
    const seletor = janela().querySelector('input[type="file"]')
    Object.defineProperty(seletor, 'files', { value: [new window.File(['%PDF'], 'd.pdf', { type: 'application/pdf' })], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    clicar(acao('fechar-janela'))
    await tick()
    assert.equal(janela(), null)
    abrir('ag299')
    await tick()
    assert.equal(painel().getAttribute('data-painel-lote'), 'ag299')
    perguntas = []
    respostas = [true]
    servidor.segurar['POST /api/importacao/lotes/ag232/di'].soltar()
    delete servidor.segurar['POST /api/importacao/lotes/ag232/di']
    await tick()
    assert.deepEqual(perguntas, ['Inserir o pagamento da DUIMP para o lote AG232?'])
    assert.equal(tituloPagamento(), 'Pagamento da DUIMP — AG232', 'a janela é a do lote do envio')
    assert.equal(painel().getAttribute('data-painel-lote'), 'ag299', 'o painel continua no AG299')
    assert.equal(texto(linhaDe('ag232').querySelector('[data-pdf="duimp"]')), 'PDF', 'o PDF entrou no AG232')
    let n = chamadas.length
    clicar(document.querySelector('[data-janela-pagamento] [data-fornecedor-lista]'))
    trocar(document.querySelector('[data-janela-pagamento] [data-campo="valor_total"]'), '208.500,00')
    await tick()
    clicar(document.querySelector('[data-janela-pagamento] [data-acao="lancar"]'))
    await tick()
    assert.deepEqual(chamadas.slice(n).filter((c) => c.metodo !== 'GET').map((c) => `${c.metodo} ${c.url}`),
      ['POST /api/importacao/lotes/ag232/di-pagamento'], 'lança no lote do envio')
    // M-1109: a prévia lida é a do lote do envio, e o corpo leva o parceiro escolhido.
    assert.ok(chamadas.some((c) => c.metodo === 'GET' && c.url === '/api/importacao/lotes/ag232/di-pagamento'))
    assert.equal(chamadas.slice(n).find((c) => c.metodo === 'POST').corpo.parceiro_id, 'p-duimp')
    assert.deepEqual(servidor.lotes.find((l) => l.id === 'ag232').di_pagamento, { status: 'ok' })
    assert.equal(servidor.lotes.find((l) => l.id === 'ag299').di_pagamento, null, 'o AG299 fica sem pagamento')
    assert.equal(document.querySelector('[data-janela-pagamento]'), null, 'a janela fecha')
    // O "Lançar pagamento" do painel continua com o lote do painel.
    clicar(acao('lancar-pagamento', painel()))
    await tick()
    assert.equal(tituloPagamento(), 'Pagamento da DUIMP — AG299')
    n = chamadas.length
    clicar(document.querySelector('[data-janela-pagamento] [data-fornecedor-lista]'))
    trocar(document.querySelector('[data-janela-pagamento] [data-campo="valor_total"]'), '1.000,00')
    await tick()
    clicar(document.querySelector('[data-janela-pagamento] [data-acao="lancar"]'))
    await tick()
    assert.deepEqual(chamadas.slice(n).filter((c) => c.metodo !== 'GET').map((c) => `${c.metodo} ${c.url}`),
      ['POST /api/importacao/lotes/ag299/di-pagamento'])
    assert.equal(texto(painel().querySelector('[data-linha="pagamento"] .painel-texto')), 'lançado', 'o painel mostra o lote novo')
    aberta.desmontar()
  }

  // ── só ver: sem "+ PDF" (sem arquivo, "—"); o PDF abre sem Inserir; o painel só lê ──
  {
    montar({ comoQuem: LEITOR })
    await tick()
    const el04 = linhaDe('el04')
    assert.equal(el04.querySelector('.selo-pdf-vazio'), null)
    assert.equal(texto(el04.querySelector('[data-pdf-vazio="duimp"]')), '—')
    assert.equal(texto(el04.querySelector('[data-pdf-vazio="simulacao"]')), '—')
    assert.equal(document.querySelectorAll('.selo-pdf-vazio').length, 0)
    clicar(linhaDe('el02').querySelector('[data-pdf="duimp"]'))
    await tick()
    assert.ok(document.querySelector('[data-janela-pdf="duimp"]'), 'abre o PDF')
    assert.equal(acao('inserir-pdf'), null, 'sem Inserir')
    clicar(acao('fechar-janela'))
    await tick()
    clicar(linhaDe('el02').querySelector('button.lote-link'))
    await tick()
    assert.ok(painel(), 'o painel abre (só leitura)')
    assert.equal(painel().querySelectorAll('input').length, 0)
    assert.equal(acao('excluir-lote', painel()), null)
  }

  // ── a releitura de 60 s e cada pulo ──
  {
    montar()
    await tick()
    const aba = aberta.aba.value
    const antes = linhaDe('ag232')
    servidor.lotes.find((l) => l.id === 'ag232').transportadora = 'dhl'
    servidor.lotes.push(loteBase({ id: 'ml30', categoria: 'mala', nome: 'ml30', centros_custo: [], produtos: 1, quantidade: 10 }))
    digitar(document.querySelector('[data-campo="busca-lote"]'), '')
    document.activeElement?.blur?.()
    assert.equal(await aba.releituraAutomatica(), 'relida')
    await tick()
    assert.equal(celulas(linhaDe('ag232'))[12], 'dhl', 'leu de novo')
    assert.equal(linhaDe('ag232'), antes, 'a mesma linha (sem perder a rolagem)')
    assert.equal(ids().at(-1), 'ml30')
    assert.equal(aberta.totais.at(-1), 15)
    // Cada pulo: nada lido.
    const pula = async (motivo, nome) => {
      const n = chamadas.length
      assert.equal(await aba.releituraAutomatica(), motivo, nome)
      assert.equal(chamadas.length, n, `${nome}: nada lido`)
    }
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true })
    await pula('aba escondida', 'aba do navegador escondida')
    delete document.visibilityState
    acao('centro-custo').setAttribute('aria-expanded', 'true')
    await pula('janela', 'menu aberto')
    acao('centro-custo').removeAttribute('aria-expanded')
    const busca = document.querySelector('[data-campo="busca-lote"]')
    busca.focus()
    await pula('campo', 'cursor num campo')
    busca.blur()
    // Gravação no ar (o painel já fechou): espera.
    servidor.segurar['PATCH /api/importacao/lotes/ag299'] = segura()
    clicar(linhaDe('ag299').querySelector('button.lote-link'))
    await tick()
    trocar(painel().querySelector('[data-campo="transportadora"]'), 'ups')
    clicar(acao('fechar-painel'))
    await tick()
    await pula('gravando', 'gravação no ar')
    servidor.segurar['PATCH /api/importacao/lotes/ag299'].soltar()
    delete servidor.segurar['PATCH /api/importacao/lotes/ag299']
    await tick()
    assert.equal(celulas(linhaDe('ag299'))[12], 'ups')
    // Alguém digitou enquanto lia: a resposta vai fora.
    servidor.segurar['GET /api/importacao/lotes/resumo'] = segura()
    servidor.lotes.find((l) => l.id === 'ag232').transportadora = 'tnt'
    const lendo = aba.releituraAutomatica()
    await tick()
    assert.equal(await aba.releituraAutomatica(), 'lendo')
    digitar(busca, 'ag')
    servidor.segurar['GET /api/importacao/lotes/resumo'].soltar()
    delete servidor.segurar['GET /api/importacao/lotes/resumo']
    assert.equal(await lendo, 'descartada')
    await tick()
    assert.equal(celulas(linhaDe('ag232'))[12], 'dhl', 'nada mudou')
    assert.equal(busca.value, 'ag', 'o digitado fica')
    digitar(busca, '')
    busca.blur()
    // 02/12/2026: uma gravação que começou e terminou durante a leitura (Excluir lote no painel, com a
    // rota do resumo lenta): a resposta velha vai fora (antes, o lote excluído voltava à tabela e à
    // aba, e editar dava lote_not_found).
    servidor.segurar['GET /api/importacao/lotes/resumo'] = segura()
    const lendoAntesDeExcluir = aba.releituraAutomatica()
    await tick()
    clicar(linhaDe('ag299').querySelector('button.lote-link'))
    await tick()
    respostas = [true]
    clicar(acao('excluir-lote', painel()))
    await tick()
    assert.equal(painel(), null, 'o painel fecha')
    assert.equal(linhaDe('ag299'), null)
    const depoisDeExcluir = linhasTela().length
    assert.equal(aberta.totais.at(-1), depoisDeExcluir)
    // A leitura viu o servidor de antes da exclusão (a API falsa responde ao soltar: o AG299 é posto de
    // volta só para ela).
    const ag299 = copia(LOTES().find((l) => l.id === 'ag299'))
    servidor.lotes.push(ag299)
    servidor.segurar['GET /api/importacao/lotes/resumo'].soltar()
    delete servidor.segurar['GET /api/importacao/lotes/resumo']
    assert.equal(await lendoAntesDeExcluir, 'descartada')
    servidor.lotes = servidor.lotes.filter((l) => l !== ag299)
    await tick()
    assert.equal(linhaDe('ag299'), null, 'o lote excluído não volta')
    assert.equal(linhasTela().length, depoisDeExcluir)
    assert.equal(aberta.totais.at(-1), depoisDeExcluir, 'nem o número da aba')
    // Fechar lote durante a leitura: a linha não volta a "Aberto".
    servidor.segurar['GET /api/importacao/lotes/resumo'] = segura()
    const lendoAntesDeFechar = aba.releituraAutomatica()
    await tick()
    clicar(linhaDe('el04').querySelector('button.lote-link'))
    await tick()
    janelas = []
    clicar(acao('fechar-lote', painel()))
    await tick()
    const el04 = servidor.lotes.find((l) => l.id === 'el04')
    servidor.aoFechar = {}
    await janelas.at(-1).fechar()
    await tick()
    clicar(acao('fechar-painel'))
    await tick()
    assert.equal(celulas(linhaDe('el04'))[3], 'Fechado')
    const fechamentoGravado = el04.fechamento
    Object.assign(el04, { fechamento: null, is_aberto: true })
    servidor.segurar['GET /api/importacao/lotes/resumo'].soltar()
    delete servidor.segurar['GET /api/importacao/lotes/resumo']
    assert.equal(await lendoAntesDeFechar, 'descartada')
    Object.assign(el04, { fechamento: fechamentoGravado, is_aberto: false })
    await tick()
    assert.equal(celulas(linhaDe('el04'))[3], 'Fechado', 'a linha fica "Fechado"')
    assert.equal(await aba.releituraAutomatica(), 'relida', 'a vez seguinte lê')
    await tick()
    assert.equal(celulas(linhaDe('el04'))[3], 'Fechado')
    // Erro calado.
    servidor.falhar['GET /api/importacao/lotes/resumo'] = 'erro_teste'
    assert.equal(await aba.releituraAutomatica(), 'erro')
    await tick()
    assert.equal(document.querySelector('[data-aviso-lotes]'), null, 'erro calado')
    assert.equal(linhasTela().length, depoisDeExcluir, 'a lista fica')
    delete servidor.falhar['GET /api/importacao/lotes/resumo']
    aberta.desmontar()
  }
  assert.deepEqual(todosAvisosVue, [], 'nenhum aviso do Vue')

  // Fonte da aba: os menus pelo estado (seguram a releitura); o intervalo de 60 s; só o Layout vai ao
  // navegador; textos sem "Bling" nem "DI"; só a rota do resumo para ler (nada com categoria).
  {
    const TPL = semComentario(ABA.descriptor.template.content)
    const SCRIPT = semComentario(ABA.descriptor.scriptSetup.content)
    assert.match(TPL, /<PopoverRoot :open="menuCentroAberto"/)
    assert.match(TPL, /<PopoverRoot :open="menuSituacaoAberto"/)
    assert.match(TPL, /<PopoverRoot :open="menuLayoutAberto"/)
    assert.match(SCRIPT, /if \(menuCentroAberto\.value \|\| menuSituacaoAberto\.value \|\| menuLayoutAberto\.value\) return true/)
    assert.match(SCRIPT, /const RELEITURA_MS = 60_000/)
    assert.equal((SCRIPT.match(/localStorage\./g) || []).length, 2, 'só o Layout vai ao navegador')
    // 02/12/2026: só a vigia da entrada de estoque lê com categoria (o departamento do lote vigiado;
    // M-740: todo departamento; nunca categoria=lote).
    assert.deepEqual((TPL + SCRIPT).match(/categoria=[^\s`'"]*/g), ['categoria=${dep}'], 'só a vigia, pelo departamento')
    assert.match(SCRIPT, /if \(dep\) deps\.add\(dep\)/)
    assert.doesNotMatch(SCRIPT, /dep === 'celular' \|\| dep === 'mala'/, 'M-740: a entrada de estoque em todo departamento')
    assert.doesNotMatch(TPL, /Bling|\bDI\b/)
    assert.doesNotMatch(TPL, /(bg|text|border|accent)-(blue|gray|slate|zinc|neutral|sky|indigo)-\d/, 'a barra e a tabela só com as cores do tema')
    // Na tabela nada se edita: o painel e a janela são os da grade (mesmos componentes).
    assert.match(TPL, /<ImportacaoLotePainel\s/)
    assert.match(TPL, /<ImportacaoLotePdf\s/)
    assert.match(TPL, /<ImportacaoLotePagamento\s/)
  }

  // ═══════════════════════════════════════════════════════════════ 3. a página
  {
    const filename = path.resolve(__dirname, '../pages/importacao.vue')
    const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
    assert.deepEqual(errors, [])
    const script = compileScript(descriptor, { id: 'importacao', inlineTemplate: false })
    const tpl = compileTemplate({ source: descriptor.template.content, filename, id: 'importacao', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
    assert.deepEqual(tpl.errors, [])
    const render = {}
    new Function('exports', 'require', transpile(tpl.code))(render, require)
    const codigo = transpile(script.content).replace(/import\.meta\.client/g, 'false')
    const TPL = semComentario(descriptor.template.content)
    const SCRIPT = semComentario(descriptor.scriptSetup.content)
    const AUTO = ['definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'useRouter', 'useToasts', 'onBeforeUnmount']
    const VUE_DA_PAGINA = { ...Vue, onMounted: () => {} }

    async function abrirPagina({ cat, falharResumo = false }) {
      const chamadasPagina = []
      const trocas = []
      const api = async (url, opts = {}) => {
        const metodo = opts.method || 'GET'
        chamadasPagina.push(`${metodo} ${url}`)
        const rota = url.split('?')[0]
        if (rota === '/api/importacao/config') return { categoria: 'celular', tempo_reposicao: 30, tempo_estoque: 30 }
        if (rota === '/api/importacao/products') return []
        if (rota === '/api/importacao/lotes') return []
        if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
        if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
        if (rota === '/api/importacao/categoria-counts') return { celular: 68, eletro: 19, mala: 371 }
        if (rota === '/api/importacao/lotes/resumo') {
          if (falharResumo) throw new Error('500')
          return { items: [], totais: { lotes: 14 } }
        }
        if (rota === '/api/importacao/cotacao/params') return { categoria: 'celular', taxa_cambio: 5.1, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
        if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
        throw new Error(`API não esperada: ${metodo} ${url}`)
      }
      const valores = {
        definePageMeta: () => {},
        useApi: () => ({ api, url: (u) => u }),
        useAuthStore: () => ADMIN,
        useRoute: () => ({ query: cat ? { cat } : {} }),
        useRouter: () => ({ replace: async (r) => { trocas.push(r.query.cat) } }),
        useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
        onBeforeUnmount: () => {},
      }
      const requerer = (nome) => {
        if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
        if (nome === 'reka-ui') return REKA
        if (nome === 'vue') return VUE_DA_PAGINA
        return LIBS[nome] || require(nome)
      }
      const mod = { exports: {} }
      new Function('require', 'module', 'exports', ...AUTO, codigo)(requerer, mod, mod.exports, ...AUTO.map((nm) => valores[nm]))
      const C = { ...mod.exports.default, render: render.render }
      const caixaEstado = {}
      const vueAvisos = []
      const aba = { emitir: null, montagens: 0 }
      const registrar = (app) => {
        app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
        app.component('CertificacoesPainel', { render: () => null })
        app.component('ImportacaoCaixas', { render: () => null })
        app.component('ImportacaoLotePainel', { render: () => null })
        // M-803: o Gerente da Compras (a 1ª aba de cima); aqui só o dublê.
        app.component('GerenteArea', { props: ['area', 'aba'], emits: ['update:aba'], render: () => Vue.h('div', { 'data-gerente': '' }) })
        app.component('ImportacaoLotes', {
          emits: ['total'],
          setup(_, { emit }) { aba.emitir = emit; aba.montagens++; return () => Vue.h('div', { 'data-aba-lote': '' }) },
        })
        // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês.
        for (const n of ['ImportacaoCotacao', 'ImportacaoSimulador']) app.component(n, { render: () => null })
        app.config.warnHandler = (m) => vueAvisos.push(m)
      }
      const app = Vue.createSSRApp({ ...C, async setup(p, ctx) { const s = await C.setup(p, ctx); caixaEstado.estado = Vue.proxyRefs(s); return s } })
      registrar(app)
      const html = await renderToString(app)
      assert.deepEqual(vueAvisos, [])
      const deNovo = async () => {
        const app2 = Vue.createSSRApp({ ...C, setup: () => caixaEstado.estado })
        registrar(app2)
        return new JSDOM(await renderToString(app2)).window.document
      }
      return { doc: new JSDOM(html).window.document, estado: caixaEstado.estado, chamadasPagina, trocas, deNovo, aba }
    }
    const abas = (doc) => [...doc.querySelector('.abas-padrao').children]

    // ?cat=lote: a aba Lote aberta; nada do departamento é lido; nenhuma chamada com categoria=lote.
    {
      const { doc, estado, chamadasPagina, trocas, deNovo, aba } = await abrirPagina({ cat: 'lote' })
      assert.equal(estado.abaLote, true)
      assert.equal(estado.categoria, 'celular', 'não é departamento: categoria fica num departamento')
      assert.deepEqual(chamadasPagina, ['GET /api/importacao/categoria-counts'], 'só o contador dos departamentos')
      assert.ok(doc.querySelector('[data-aba-lote]'), 'a aba Lote')
      assert.equal(aba.montagens, 1)
      // As abas: M-803 (11/12/2026) o Gerente na frente e Celular, Eletro, Lote e Mala em A–Z, iguais;
      // só a Lote acesa.
      const bs = abas(doc)
      assert.deepEqual(bs.map(texto), ['Gerente', 'Celular', 'Eletro', 'Lote', 'Mala'], 'M-409: sem contagem')
      assert.ok(bs.every((b) => b.classList.contains('aba-padrao')))
      assert.deepEqual(bs.map((b) => b.classList.contains('aba-ativa')), [false, false, false, true, false])
      assert.equal(bs[3].getAttribute('data-aba'), 'lote')
      assert.equal(doc.querySelectorAll('.abas-padrao i').length, 0, 'M-409: sem símbolo')
      // Sem sub-abas, sem "+ Criar lote" nem nada do departamento; o título é o da página (M-409).
      assert.equal(doc.querySelectorAll('.abas-padrao').length, 1, 'sem sub-abas')
      assert.deepEqual([...doc.querySelectorAll('h1')].map(texto), ['Compras'], 'M-517: o título é "Compras"')
      assert.equal(doc.querySelector('[data-barra-importacao]'), null)
      assert.equal(doc.querySelector('table'), null)
      // Quantos lotes há vem da aba (totais.lotes); M-409: não aparece no nome dela.
      aba.emitir('total', 14)
      assert.equal(estado.totalLotes, 14)
      let d = await deNovo()
      assert.equal(texto(abas(d)[3]), 'Lote')
      // A releitura da página com a aba aberta: só o contador dos departamentos.
      let n = chamadasPagina.length
      assert.equal(await estado.releituraAutomatica(), 'relida')
      assert.deepEqual(chamadasPagina.slice(n), ['GET /api/importacao/categoria-counts'])
      // Volta para o departamento de antes (Celular): lê tudo dele, com o número da aba Lote.
      n = chamadasPagina.length
      estado.setCategoria('celular')
      await tick()
      assert.equal(estado.abaLote, false)
      assert.deepEqual(trocas, ['celular'], '?cat=celular')
      assert.ok(chamadasPagina.slice(n).includes('GET /api/importacao/products?categoria=celular'), 'o departamento é lido')
      assert.ok(chamadasPagina.slice(n).includes('GET /api/importacao/lotes/resumo'), 'o resumo dos lotes, com os contadores')
      assert.equal(estado.totalLotes, 14)
      d = await deNovo()
      assert.deepEqual(abas(d).map((b) => b.classList.contains('aba-ativa')), [false, true, false, false, false])
      assert.equal(texto(abas(d)[3]), 'Lote')
      assert.deepEqual([...d.querySelectorAll('h1')].map(texto), ['Compras'])
      assert.equal(d.querySelector('[data-aba-lote]'), null)
      // De novo para a aba Lote: ?cat=lote; o painel do lote da grade fecha.
      estado.painelLoteId = 'x'
      estado.abrirAbaLote()
      assert.equal(estado.abaLote, true)
      assert.equal(estado.painelLoteId, null)
      assert.deepEqual(trocas, ['celular', 'lote'])
      // Para outro departamento: muda a categoria (o watch lê e troca o endereço; conferido no fonte).
      estado.setCategoria('mala')
      assert.equal(estado.abaLote, false)
      assert.equal(estado.categoria, 'mala')
      assert.ok(chamadasPagina.every((c) => !/categoria=lote/.test(c)), 'nenhuma chamada com categoria=lote')
    }
    // Pelo departamento: o resumo dos lotes é lido com os contadores; falhou, o resto segue.
    {
      const { doc, estado, chamadasPagina } = await abrirPagina({ cat: 'eletro' })
      assert.ok(chamadasPagina.includes('GET /api/importacao/lotes/resumo'))
      assert.equal(texto(abas(doc)[3]), 'Lote')
      assert.equal(estado.totalLotes, 14)
      assert.equal(estado.abaLote, false)
      const falhou = await abrirPagina({ cat: 'mala', falharResumo: true })
      assert.equal(falhou.estado.totalLotes, null)
      assert.equal(texto(abas(falhou.doc)[3]), 'Lote')
      assert.equal(falhou.estado.errorText, null, 'o resto segue')
      assert.ok(falhou.doc.querySelector('table.estoque-grid'))
      // Na releitura, também com os contadores (falhou: fica o de antes).
      const n = falhou.chamadasPagina.length
      assert.equal(await falhou.estado.releituraAutomatica(), 'relida em parte')
      assert.ok(falhou.chamadasPagina.slice(n).includes('GET /api/importacao/lotes/resumo'))
      assert.equal(falhou.estado.totalLotes, null)
    }
    // Fonte: a aba Lote fora da lista dos departamentos (CATEGORIAS: Celular, Eletro, Mala); o botão
    // dela depois do v-for, na mesma fileira; a página só com ela aberta (v-if/v-else); o watch do
    // departamento não muda; nenhuma rota com categoria=lote.
    {
      const blocoCat = SCRIPT.slice(SCRIPT.indexOf('const CATEGORIAS ='), SCRIPT.indexOf('], (c) => c.key)'))
      assert.doesNotMatch(blocoCat, /lote/i, 'Lote não é departamento')
      // M-803: a fileira sai de ABAS_DE_CIMA (o Gerente na frente; os departamentos + Lote em A–Z).
      const fileira = TPL.slice(TPL.indexOf('<div class="abas-padrao">'), TPL.indexOf('<ImportacaoLotes'))
      assert.match(fileira, /v-for="a in ABAS_DE_CIMA"/)
      assert.match(SCRIPT, /\{ key: 'lote', label: 'Lote', abrir: abrirAbaLote, ativa: \(\) => abaLote\.value \},\s*\]\.sort\(\(a, b\) => a\.label\.localeCompare\(b\.label, 'pt-BR'\)\)/)
      assert.match(TPL, /<ImportacaoLotes v-if="abaLote" @total="\(n: number \| null\) => \(totalLotes = n\)" \/>\s*<GerenteArea v-else-if="abaGerente" v-model:aba="gerenteAba" area="compras" \/>\s*<template v-else>/)
      assert.match(SCRIPT, /function catQs\(\): string \{\s*return `categoria=\$\{categoria\.value\}`/)
      // M-984 (16/12/2026): só um departamento dos centros de custo da pessoa.
      assert.match(SCRIPT, /const categoria = ref<Categoria>\(categoriaDeEntrada\(route\.query\.cat\)\)/, 'categoria só departamento')
      assert.match(SCRIPT, /const minhas = CATEGORIAS_DA_PESSOA\.value\.map\(\(c\) => c\.key\)/, 'categoria só departamento')
      assert.match(SCRIPT, /const abaLote = ref\(route\.query\.cat === 'lote'\)/)
      assert.match(SCRIPT, /watch\(categoria, \(c\) => \{\s*fecharPainelLote\(\)\s*zerarFiltros\(\)\s*void router\.replace\(\{ query: \{ \.\.\.semGerente\(route\.query\), cat: c \} \}\)\s*void loadAll\(\)/)
      assert.match(SCRIPT, /if \(abaLote\.value \|\| abaGerente\.value\) await loadContadores\(\)\s*else await loadAll\(\)/)
    }
  }

  console.log('importacao-m280: regras, aba (título, barra, colunas, formatos, exemplo, Total), filtros, Layout guardado, Total com filtro, Excel, painel, botões do PDF, só ver, releitura e cada pulo, avisos e a página (?cat=lote) ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
