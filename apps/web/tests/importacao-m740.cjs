// Run from apps/web: node tests/importacao-m740.cjs
// M-740 (10/12/2026) — Compras › Fechar lote (tela): a janela "Fechar lote AG001" com as caixinhas dos
// armazéns; com mais de um marcado, a quantidade de cada produto é dividida entre eles; a setinha da
// grade sai; a Entrada de estoque em todo departamento. Três partes:
//  1. as regras soltas (lib/importacaoFecharLote.ts): título, subtítulo, marcar e desmarcar, somas,
//     botão, o corpo do envio, a recusa;
//  2. a janela DE VERDADE (components/ImportacaoFecharLote.vue) montada no jsdom com uma API falsa: os
//     casos do pedido (sem caixinha, só .sp, .pi depois .sp, .sp depois .pi, 20/40, soma 50, Cancelar,
//     400, 403, lote sem peças, lote reaberto com o que já lançou);
//  3. o painel DE VERDADE com a janela de verdade: abre no "Fechar lote" e na data digitada, Cancelar
//     volta a data, fechado mostra a Entrada de estoque (Eletro também) e o "Lançar de novo";
//  e as fontes: sem o teste de Celular/Mala, sem a setinha, sem "Bling" em texto de tela.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

// O DOM antes do Vue: o runtime-dom pega o `document` quando carrega.
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement',
  'HTMLIFrameElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'FormData', 'File', 'Blob']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileStyle } = require('vue/compiler-sfc')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const LIBS = {}
function lib(rel) {
  const mod = { exports: {} }
  const requerer = (nome) => {
    if (LIBS[nome]) return LIBS[nome]
    return require(nome)
  }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, requerer)
  return mod.exports
}
LIBS['~/lib/categorias'] = lib('../lib/categorias.ts')
LIBS['~/lib/date'] = lib('../lib/date.ts')
LIBS['~/lib/number'] = lib('../lib/number.ts')
const L = LIBS['~/lib/importacaoLote'] = lib('../lib/importacaoLote.ts')
LIBS['~/lib/importacaoPagamento'] = lib('../lib/importacaoPagamento.ts') // M-754
const F = LIBS['~/lib/importacaoFecharLote'] = lib('../lib/importacaoFecharLote.ts')
const HOJE = LIBS['~/lib/date'].isoToday()

const icone = { render: () => Vue.h('i') }
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const espera = (ms) => new Promise((r) => setTimeout(r, ms))
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await espera(0) } }
const copia = (x) => JSON.parse(JSON.stringify(x))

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
    if (LIBS[nome]) return LIBS[nome]
    throw new Error(`import inesperado em ${rel}: ${nome}`)
  }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return { C: mod.exports.default, descriptor, fonte: fs.readFileSync(file, 'utf8'), estilo: descriptor.styles.map((s) => s.content).join('\n') }
}

// Os produtos do pedido: AG001 (Celular) com dg090 60 e dg091 80.
const ITENS = [
  { item_id: 'i90', descricao: 'Uranyx A17 Pro Max 12.128', cor: 'Laranja', codigo: 'dg090', quantidade: 60 },
  { item_id: 'i91', descricao: 'Uranyx A17 Pro Max 12.256', cor: 'Preto', codigo: 'dg091', quantidade: 80 },
]
const ARMAZENS = ['.sp', '.cd', '.pi', '.ci'] // fora de ordem de propósito: a tela mostra A–Z
const loteBase = (o) => ({
  abertura: '2026-12-01', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0, prazo: null,
  is_aberto: true, transportadora: null, taxa: null, frete_pct: null, adicional: null, bling_stock_total: 0,
  bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0, di_numero: null, tem_simulacao_pdf: false,
  tem_di_pdf: false, di_pagamento: null, ...o,
})

;(async () => {
  // ═══════════════════════════════════════════════════════════════ 1. as regras
  {
    assert.equal(F.tituloDoFechar({ nome: 'ag001' }), 'Fechar lote AG001')
    assert.equal(F.subtituloDoFechar({ categoria: 'celular' }, '2026-12-10', ITENS), 'Celular · fechamento 10/12/2026 · 2 produtos · 140 peças')
    assert.equal(F.subtituloDoFechar({ categoria: 'eletro' }, '2026-12-10', [{ ...ITENS[0], quantidade: 1 }]), 'Eletro · fechamento 10/12/2026 · 1 produto · 1 peça')
    assert.equal(F.textoDoBotao(ITENS), 'Fechar lote e lançar 140 peças')
    assert.equal(F.textoDoBotao([{ ...ITENS[0], quantidade: 1 }]), 'Fechar lote e lançar 1 peça')
    assert.equal(F.textoDoBotao([{ ...ITENS[0], quantidade: 39344 }]), 'Fechar lote e lançar 39.344 peças')
    assert.equal(F.textoDoBotao([]), 'Fechar lote')
    assert.equal(F.TEXTO_UM_ARMAZEM, 'Todos os produtos do lote entram no armazém marcado.')
    assert.equal(F.TEXTO_VARIOS, 'Mais de um armazém marcado: escreva quanto de cada produto vai para cada um. A soma tem de dar a quantidade do lote.')
    assert.equal(F.TEXTO_SO_DAVINCI, 'A entrada vai só para o Estoque do DaVinci.')

    // Marcar: o 1º fica com tudo; cada um marcado depois entra com 0. As colunas saem A–Z.
    let e = F.marcar(ITENS, [], {}, '.pi')
    assert.deepEqual(e, { marcados: ['.pi'], divisao: { i90: { '.pi': 60 }, i91: { '.pi': 80 } } })
    e = F.marcar(ITENS, e.marcados, e.divisao, '.sp')
    assert.deepEqual(e.divisao, { i90: { '.pi': 60, '.sp': 0 }, i91: { '.pi': 80, '.sp': 0 } })
    assert.deepEqual(F.colunas(e.marcados), ['.pi', '.sp'])
    let o = F.marcar(ITENS, [], {}, '.sp')
    o = F.marcar(ITENS, o.marcados, o.divisao, '.pi')
    assert.deepEqual(o.divisao, { i90: { '.sp': 60, '.pi': 0 }, i91: { '.sp': 80, '.pi': 0 } }, '.sp primeiro: tudo no .sp')
    assert.deepEqual(F.colunas(o.marcados), ['.pi', '.sp'], 'a coluna é A–Z, quem marcou primeiro não muda a ordem')
    assert.deepEqual(F.marcar(ITENS, o.marcados, o.divisao, '.pi').marcados, ['.sp', '.pi'], 'marcar de novo não repete')
    // Desmarcar: a quantidade volta para a primeira coluna que sobrou (A–Z).
    const tres = { marcados: ['.sp', '.pi', '.ci'], divisao: { i90: { '.sp': 30, '.pi': 20, '.ci': 10 }, i91: { '.sp': 80, '.pi': 0, '.ci': 0 } } }
    assert.deepEqual(F.desmarcar(ITENS, tres.marcados, tres.divisao, '.sp'),
      { marcados: ['.pi', '.ci'], divisao: { i90: { '.pi': 20, '.ci': 40 }, i91: { '.pi': 0, '.ci': 80 } } }, 'o .sp volta para o .ci (o 1º A–Z)')
    assert.deepEqual(F.desmarcar(ITENS, ['.sp'], { i90: { '.sp': 60 }, i91: { '.sp': 80 } }, '.sp'), { marcados: [], divisao: { i90: {}, i91: {} } })

    // Um armazém: tudo nele, sem conta; mais de um: a soma.
    assert.equal(F.quantidadeNo(ITENS[0], ['.sp'], {}, '.sp'), 60)
    assert.deepEqual(F.somasErradas(ITENS, ['.sp'], {}), [])
    assert.deepEqual(F.somasErradas(ITENS, ['.pi', '.sp'], { i90: { '.pi': 20, '.sp': 30 }, i91: { '.pi': 80, '.sp': 0 } }), ['A soma do dg090 dá 50; o lote tem 60.'])
    assert.deepEqual(F.somasErradas(ITENS, ['.pi', '.sp'], { i90: { '.pi': 20, '.sp': 40 }, i91: { '.pi': 80, '.sp': 0 } }), [])
    assert.deepEqual(F.somasErradas(ITENS, ['.pi', '.sp'], { i90: { '.pi': Number.NaN, '.sp': 40 }, i91: { '.pi': 80, '.sp': 0 } }), ['Quantidade inválida no dg090.'])
    assert.equal(F.lerQuantidade(' 20 '), 20)
    assert.equal(F.lerQuantidade(''), 0)
    for (const ruim of ['-1', '1,5', '1.5', 'abc', '1e2']) assert.ok(Number.isNaN(F.lerQuantidade(ruim)), ruim)
    assert.equal(F.podeFechar(ITENS, [], {}), false, 'sem armazém marcado')
    assert.equal(F.podeFechar(ITENS, ['.sp'], {}), true)
    assert.equal(F.podeFechar(ITENS, ['.pi', '.sp'], { i90: { '.pi': 20, '.sp': 30 }, i91: { '.pi': 80, '.sp': 0 } }), false)
    assert.equal(F.podeFechar([], [], {}), true, 'lote sem peças fecha')

    // O corpo do envio: só as partes com quantidade.
    assert.deepEqual(F.corpoDoFechar('2026-12-10', ITENS, ['.sp'], {}), {
      fechamento: '2026-12-10',
      divisao: [{ item_id: 'i90', armazem: '.sp', quantidade: 60 }, { item_id: 'i91', armazem: '.sp', quantidade: 80 }],
    })
    assert.deepEqual(F.corpoDoFechar('2026-12-10', ITENS, ['.sp', '.pi'], { i90: { '.pi': 20, '.sp': 40 }, i91: { '.pi': 0, '.sp': 80 } }).divisao, [
      { item_id: 'i90', armazem: '.pi', quantidade: 20 },
      { item_id: 'i90', armazem: '.sp', quantidade: 40 },
      { item_id: 'i91', armazem: '.sp', quantidade: 80 },
    ])
    assert.deepEqual(F.corpoDoFechar('2026-12-10', [], [], {}), { fechamento: '2026-12-10', divisao: [] })

    // A recusa: o texto do servidor; 403: sem permissão.
    assert.equal(F.textoDaRecusa({ data: { detail: { code: 'soma', message: 'A soma do dg090 dá 50; o lote tem 60.' } } }), 'A soma do dg090 dá 50; o lote tem 60.')
    assert.equal(F.textoDaRecusa({ status: 403, data: { detail: { code: 'forbidden' } } }), 'Sem permissão para fechar o lote.')
    assert.equal(F.textoDaRecusa({ response: { status: 403 } }), 'Sem permissão para fechar o lote.')
    assert.equal(F.textoDaRecusa(new Error('rede')), 'Não foi possível fechar o lote. Tente de novo.')
    assert.equal(F.textoDasFalhas([{ codigo: 'dg091', armazem: '.ci', motivo: 'O Estoque não respondeu. Tente de novo.' }]), 'dg091 no .ci: O Estoque não respondeu. Tente de novo.')
    assert.equal(F.textoDasFalhas([]), '')

    // Lote reaberto: o que já lançou vem marcado e escrito.
    assert.deepEqual(F.daPrevia({ armazens: ['.pi', '.sp'], itens: ITENS, lancadas: [{ item_id: 'i90', armazem: '.sp', quantidade: 60 }] }),
      { marcados: ['.sp'], divisao: { i90: { '.sp': 60 }, i91: { '.sp': 0 } } })
    assert.deepEqual(F.daPrevia({ armazens: ['.pi', '.sp'], itens: ITENS }), { marcados: [], divisao: { i90: {}, i91: {} } }, 'nenhuma pré-marcada')

    // Nenhum texto das regras com "Bling".
    for (const rel of ['../lib/importacaoFecharLote.ts', '../lib/importacaoLote.ts']) {
      const literais = [...ler(rel).matchAll(/(['`])((?:\\.|(?!\1).)*)\1/g)].map((m) => m[2])
      for (const t of literais) assert.doesNotMatch(t, /Bling/, `texto da lib: ${t}`)
    }
  }

  // ═══════════════════════════════════════════════════════════════ 2. a janela de verdade
  const JANELA = componenteDe('../components/ImportacaoFecharLote.vue')
  const PAINEL = componenteDe('../components/ImportacaoLotePainel.vue')
  // M-754: a lista do Fornecedor (painel e janela; os casos dela em tests/importacao-m754.cjs).
  const FORNECEDOR = componenteDe('../components/ImportacaoFornecedor.vue')
  const servidor = { previa: {}, lotes: {}, recusa: null, aoFechar: {}, falhas: [] }
  const chamadas = []
  const apiFalsa = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body === undefined ? undefined : copia(opts.body)
    chamadas.push({ url, metodo, corpo })
    const m = /^\/api\/importacao\/lotes\/([^/]+)(?:\/(.+))?$/.exec(url)
    assert.ok(m, `rota inesperada: ${metodo} ${url}`)
    const [, id, resto] = m
    if (resto === 'fechar' && metodo === 'GET') {
      if (servidor.previa[id] === 'erro') throw Object.assign(new Error('403'), { status: 403, data: { detail: { code: 'forbidden' } } })
      return copia(servidor.previa[id])
    }
    if ((resto === 'fechar' || resto === 'fechar/retentar') && metodo === 'POST') {
      if (servidor.recusa) throw Object.assign(new Error('recusa'), servidor.recusa)
      const l = servidor.lotes[id]
      if (resto === 'fechar') Object.assign(l, { fechamento: corpo.fechamento, is_aberto: false })
      Object.assign(l, servidor.aoFechar)
      return { ...copia(l), falhas: copia(servidor.falhas) }
    }
    if (!resto && metodo === 'PATCH') {
      const l = servidor.lotes[id]
      Object.assign(l, corpo)
      if ('fechamento' in corpo) l.is_aberto = !corpo.fechamento
      return copia(l)
    }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  const perguntas = []
  Object.assign(globalThis, {
    useApi: () => ({ api: async () => { throw new Error('a janela usa o api de quem abriu') }, url: (p) => `https://davinci.invalid${p}` }),
    useAuthStore: () => ({ isAdmin: true, user: { role: 'admin', permissions: {} } }),
    useToasts: () => ({ success() {}, error() {}, warning() {}, info() {} }),
    confirm: (t) => { perguntas.push(t); return true },
  })

  const janela = () => document.querySelector('[data-janela-fechar]')
  const acao = (nome, raiz = document) => raiz.querySelector(`[data-acao="${nome}"]`)
  const clicar = (el) => el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }))
  const caixinha = (a) => janela().querySelector(`input[data-armazem="${a}"]`)
  const marcarCaixa = async (a, ligado = true) => {
    const c = caixinha(a)
    c.checked = ligado
    c.dispatchEvent(new window.Event('change', { bubbles: true }))
    await tick()
  }
  const campoDa = (item, a) => janela().querySelector(`tr[data-item="${item}"] input[data-parte="${a}"]`)
  const digitar = async (el, valor) => {
    el.value = valor
    el.dispatchEvent(new window.Event('input', { bubbles: true }))
    await tick()
  }
  const cabecalho = () => [...janela().querySelectorAll('thead th')].map(texto)
  const linhas = () => [...janela().querySelectorAll('tbody tr')].map((tr) => [...tr.children].map((td) => td.querySelector('input')?.value ?? texto(td)))
  const confirmar = () => acao('confirmar-fechar', janela())
  const avisosDaSoma = () => [...janela().querySelectorAll('[data-aviso-soma]')].map(texto)

  let montada = null
  async function abrirJanela({ lote, iso = '2026-12-10', previa }) {
    if (montada) montada.desmontar()
    for (const n of [...document.body.childNodes]) n.remove()
    servidor.lotes = { [lote.id]: copia(lote) }
    servidor.previa = { [lote.id]: previa }
    servidor.recusa = null
    servidor.aoFechar = {}
    servidor.falhas = []
    chamadas.length = 0
    const registro = { cancelou: 0, fechados: [] }
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const avisosVue = []
    const app = Vue.createApp({
      render: () => Vue.h(JANELA.C, { lote, iso, api: apiFalsa, onCancelar: () => { registro.cancelou++ }, onFechado: (l) => { registro.fechados.push(l) } }),
    })
    app.component('ImportacaoFornecedor', FORNECEDOR.C)
    app.config.warnHandler = (m) => { avisosVue.push(m) }
    app.mount(raiz)
    await tick()
    montada = { registro, avisosVue, desmontar: () => { app.unmount(); raiz.remove(); montada = null } }
    return montada
  }
  const AG001 = loteBase({ id: 'ag001', categoria: 'celular', nome: 'ag001' })
  const PREVIA = { armazens: ARMAZENS, itens: ITENS, lancadas: [], lancados_antes: 0 }

  // ── abre: título, subtítulo, caixinhas A–Z sem nenhuma marcada, a tabela, o botão desligado ──
  {
    const { registro, avisosVue } = await abrirJanela({ lote: AG001, previa: PREVIA })
    assert.deepEqual(chamadas.map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/lotes/ag001/fechar'])
    assert.equal(janela().getAttribute('role'), 'dialog')
    assert.equal(texto(janela().querySelector('[data-titulo-janela]')), 'Fechar lote AG001')
    assert.equal(texto(janela().querySelector('[data-sub-janela]')), 'Celular · fechamento 10/12/2026 · 2 produtos · 140 peças')
    assert.equal(texto(janela().querySelector('.fechar-rotulo')), 'Armazém de entrada *')
    const caixas = [...janela().querySelectorAll('[data-armazens] input[type="checkbox"]')]
    assert.deepEqual(caixas.map((c) => c.dataset.armazem), ['.cd', '.ci', '.pi', '.sp'], 'A–Z')
    assert.deepEqual(caixas.map((c) => c.checked), [false, false, false, false], 'nenhuma pré-marcada')
    assert.deepEqual(cabecalho(), ['Descrição', 'Cor', 'Código', 'Quant.'])
    assert.deepEqual(linhas(), [
      ['Uranyx A17 Pro Max 12.128', 'Laranja', 'dg090', '60'],
      ['Uranyx A17 Pro Max 12.256', 'Preto', 'dg091', '80'],
    ], 'o código sem armazém')
    assert.equal(janela().querySelector('[data-texto-armazens]'), null, 'sem armazém marcado: sem o texto')
    assert.equal(texto(janela().querySelector('[data-so-davinci]')), 'A entrada vai só para o Estoque do DaVinci.')
    assert.equal(texto(confirmar()), 'Fechar lote e lançar 140 peças')
    assert.equal(confirmar().disabled, true, 'sem caixinha: botão desligado')
    assert.equal(texto(acao('cancelar-fechar', janela())), 'Cancelar')
    assert.ok(acao('x-janela', janela()), 'o Fechar (X) no alto')
    clicar(confirmar())
    await tick()
    assert.equal(chamadas.length, 1, 'desligado não envia')

    // ── só .sp: coluna "Armazém" com ".sp"; envia as 2 partes .sp 60/80 ──
    await marcarCaixa('.sp')
    assert.deepEqual(cabecalho(), ['Descrição', 'Cor', 'Código', 'Quant.', 'Armazém'])
    assert.deepEqual(linhas().map((l) => l.slice(2)), [['dg090', '60', '.sp'], ['dg091', '80', '.sp']])
    assert.equal(janela().querySelectorAll('input[data-parte]').length, 0, 'um armazém: sem campo')
    assert.equal(texto(janela().querySelector('[data-texto-armazens]')), 'Todos os produtos do lote entram no armazém marcado.')
    assert.equal(confirmar().disabled, false)
    clicar(confirmar())
    await tick()
    assert.deepEqual(chamadas.at(-1), {
      url: '/api/importacao/lotes/ag001/fechar',
      metodo: 'POST',
      corpo: { fechamento: '2026-12-10', divisao: [{ item_id: 'i90', armazem: '.sp', quantidade: 60 }, { item_id: 'i91', armazem: '.sp', quantidade: 80 }] },
    })
    assert.equal(registro.fechados.length, 1)
    assert.equal(registro.fechados[0].fechamento, '2026-12-10')
    assert.deepEqual(registro.fechados[0].falhas, [])
    assert.deepEqual(avisosVue, [], 'sem aviso do Vue')
  }

  // ── .pi e depois .sp: 60 no .pi, 0 no .sp; 20/40 envia as duas; soma 50: aviso e botão desligado ──
  {
    const { registro } = await abrirJanela({ lote: AG001, previa: PREVIA })
    await marcarCaixa('.pi')
    await marcarCaixa('.sp')
    assert.deepEqual(cabecalho(), ['Descrição', 'Cor', 'Código', 'Quant.', '.pi', '.sp'])
    assert.deepEqual(linhas().map((l) => l.slice(2)), [['dg090', '60', '60', '0'], ['dg091', '80', '80', '0']])
    assert.equal(texto(janela().querySelector('[data-texto-armazens]')),
      'Mais de um armazém marcado: escreva quanto de cada produto vai para cada um. A soma tem de dar a quantidade do lote.')
    assert.equal(confirmar().disabled, false, 'a soma já fecha (tudo no 1º marcado)')
    // Soma 50: o aviso embaixo da tabela e o botão desligado.
    await digitar(campoDa('i90', '.pi'), '20')
    await digitar(campoDa('i90', '.sp'), '30')
    assert.deepEqual(avisosDaSoma(), ['A soma do dg090 dá 50; o lote tem 60.'])
    assert.equal(confirmar().disabled, true)
    clicar(confirmar())
    await tick()
    assert.equal(chamadas.filter((c) => c.metodo === 'POST').length, 0)
    // Letra no campo: não fecha.
    await digitar(campoDa('i90', '.sp'), '4x')
    assert.deepEqual(avisosDaSoma(), ['Quantidade inválida no dg090.'])
    assert.equal(confirmar().disabled, true)
    // 20/40: envia as duas partes do dg090 (e o dg091 inteiro no .pi).
    await digitar(campoDa('i90', '.sp'), '40')
    assert.deepEqual(avisosDaSoma(), [])
    assert.equal(confirmar().disabled, false)
    clicar(confirmar())
    await tick()
    assert.deepEqual(chamadas.at(-1).corpo, {
      fechamento: '2026-12-10',
      divisao: [
        { item_id: 'i90', armazem: '.pi', quantidade: 20 },
        { item_id: 'i90', armazem: '.sp', quantidade: 40 },
        { item_id: 'i91', armazem: '.pi', quantidade: 80 },
      ],
    })
    assert.equal(registro.fechados.length, 1)
  }

  // ── .sp e depois .pi: 60 no .sp; desmarcar devolve a quantidade para a 1ª coluna que sobrou ──
  {
    await abrirJanela({ lote: AG001, previa: PREVIA })
    await marcarCaixa('.sp')
    await marcarCaixa('.pi')
    assert.deepEqual(cabecalho().slice(4), ['.pi', '.sp'], 'as colunas A–Z')
    assert.deepEqual(linhas().map((l) => l.slice(2)), [['dg090', '60', '0', '60'], ['dg091', '80', '0', '80']], '60 no .sp')
    await marcarCaixa('.ci')
    await digitar(campoDa('i90', '.sp'), '30')
    await digitar(campoDa('i90', '.pi'), '20')
    await digitar(campoDa('i90', '.ci'), '10')
    assert.deepEqual(cabecalho().slice(4), ['.ci', '.pi', '.sp'])
    // Desmarca o .sp: os 30 dele vão para o .ci (o 1º A–Z que sobrou).
    await marcarCaixa('.sp', false)
    assert.deepEqual(cabecalho().slice(4), ['.ci', '.pi'])
    assert.deepEqual(linhas().map((l) => l.slice(2)), [['dg090', '60', '40', '20'], ['dg091', '80', '80', '0']])
    assert.equal(confirmar().disabled, false)
    // Desmarca tudo: volta ao começo (botão desligado).
    await marcarCaixa('.ci', false)
    assert.deepEqual(cabecalho(), ['Descrição', 'Cor', 'Código', 'Quant.', 'Armazém'])
    assert.deepEqual(linhas().map((l) => l.slice(2)), [['dg090', '60', '.pi'], ['dg091', '80', '.pi']])
    await marcarCaixa('.pi', false)
    assert.equal(confirmar().disabled, true)
  }

  // ── Cancelar e o X: nada enviado; a recusa fica na janela (400 com o texto, 403 sem permissão) ──
  {
    const { registro } = await abrirJanela({ lote: AG001, previa: PREVIA })
    await marcarCaixa('.sp')
    clicar(acao('cancelar-fechar', janela()))
    await tick()
    assert.equal(registro.cancelou, 1)
    clicar(acao('x-janela', janela()))
    await tick()
    assert.equal(registro.cancelou, 2)
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await tick()
    assert.equal(registro.cancelou, 3, 'Esc também')
    assert.equal(chamadas.filter((c) => c.metodo === 'POST').length, 0, 'Cancelar: nada enviado')
    // 400: a janela fica aberta com o detail.message.
    servidor.recusa = { status: 400, data: { detail: { code: 'ja_lancou', message: 'Este lote já lançou 60 do dg090 no .sp; acerte pelo Estoque.' } } }
    clicar(confirmar())
    await tick()
    assert.equal(registro.fechados.length, 0)
    assert.ok(janela(), 'a janela fica aberta')
    assert.equal(texto(janela().querySelector('[data-erro-janela]')), 'Este lote já lançou 60 do dg090 no .sp; acerte pelo Estoque.')
    assert.equal(confirmar().disabled, false, 'dá para tentar de novo')
    // Mexeu na divisão: a recusa some.
    await marcarCaixa('.pi')
    assert.equal(janela().querySelector('[data-erro-janela]'), null)
    // 403.
    servidor.recusa = { status: 403, data: { detail: { code: 'forbidden' } } }
    clicar(confirmar())
    await tick()
    assert.equal(texto(janela().querySelector('[data-erro-janela]')), 'Sem permissão para fechar o lote.')
    assert.equal(registro.fechados.length, 0)
  }

  // ── lote sem peças: sem caixinhas e sem tabela; "Fechar lote" ligado; divisão vazia ──
  {
    const el = loteBase({ id: 'el09', categoria: 'eletro', nome: 'EL09' })
    const { registro } = await abrirJanela({ lote: el, previa: { armazens: ARMAZENS, itens: [], lancadas: [] } })
    assert.equal(texto(janela().querySelector('[data-titulo-janela]')), 'Fechar lote EL09')
    assert.equal(texto(janela().querySelector('[data-sub-janela]')), 'Eletro · fechamento 10/12/2026 · 0 produtos · 0 peças')
    assert.equal(janela().querySelector('[data-armazens]'), null, 'sem caixinhas')
    assert.equal(janela().querySelector('table'), null, 'sem tabela')
    assert.equal(texto(confirmar()), 'Fechar lote')
    assert.equal(confirmar().disabled, false)
    clicar(confirmar())
    await tick()
    assert.deepEqual(chamadas.at(-1).corpo, { fechamento: '2026-12-10', divisao: [] })
    assert.equal(registro.fechados.length, 1)
  }

  // ── lote reaberto: o que já lançou vem marcado; prévia recusada (403): só o Cancelar ──
  {
    await abrirJanela({ lote: AG001, previa: { ...PREVIA, lancadas: [{ item_id: 'i90', armazem: '.sp', quantidade: 60 }, { item_id: 'i91', armazem: '.sp', quantidade: 80 }] } })
    assert.equal(caixinha('.sp').checked, true)
    assert.deepEqual(linhas().map((l) => l.slice(2)), [['dg090', '60', '.sp'], ['dg091', '80', '.sp']])
    assert.equal(confirmar().disabled, false)
    await abrirJanela({ lote: AG001, previa: 'erro' })
    assert.equal(texto(janela().querySelector('[data-erro-janela]')), 'Sem permissão para fechar o lote.')
    assert.equal(confirmar(), null, 'sem o botão de fechar')
    assert.ok(acao('cancelar-fechar', janela()))
  }

  // ── o desenho pedido (as medidas) e nenhum texto com "Bling" ──
  {
    const estilo = JANELA.estilo
    assert.match(estilo, /\.fechar-cinza \{[^}]*font-size: 12px;[^}]*color: hsl\(var\(--muted-foreground\)\);/)
    assert.match(estilo, /\.fechar-rotulo \{[^}]*font-size: 11px;[^}]*font-weight: 600;/)
    assert.match(estilo, /\.fechar-caixinha input \{[^}]*width: 16px;[^}]*height: 16px;[^}]*accent-color: hsl\(var\(--primary\)\);/)
    assert.match(estilo, /\.fechar-tabela th \{[^}]*font-size: 11px;[^}]*font-weight: 700;[^}]*height: 34px;/)
    assert.match(estilo, /\.fechar-tabela td \{[^}]*font-size: 12px;[^}]*height: 34px;/)
    assert.doesNotMatch(estilo, /border-(left|right)/, 'sem traço vertical')
    assert.match(estilo, /\.fechar-campo \{[^}]*height: 24px;[^}]*font-size: 12px;/)
    assert.match(estilo, /\.fechar-principal \{[^}]*background-color: hsl\(var\(--primary\)\);/)
    for (const c of [JANELA, PAINEL]) assert.doesNotMatch(semComentario(c.descriptor.template.content), /Bling/, 'tela sem "Bling"')
    assert.doesNotMatch(semComentario(JANELA.descriptor.scriptSetup.content), /['`][^'`\n]*Bling/, 'texto sem "Bling"')
  }
  if (montada) montada.desmontar()

  // ═══════════════════════════════════════════════════════════════ 3. o painel com a janela
  {
    for (const n of [...document.body.childNodes]) n.remove()
    const lotes = Vue.reactive([loteBase({ id: 'el09', categoria: 'eletro', nome: 'EL09' })])
    servidor.lotes = { el09: copia(lotes[0]) }
    servidor.previa = { el09: { armazens: ['.cd', '.sp'], itens: [{ item_id: 'u1', descricao: 'Air Fryer', cor: 'Preto', codigo: 'uaf001', quantidade: 320 }], lancadas: [] } }
    servidor.recusa = null
    servidor.aoFechar = { bling_stock_total: 1, bling_stock_sent: 1 }
    servidor.falhas = []
    chamadas.length = 0
    perguntas.length = 0
    const registro = { atualizados: [], fechamentos: [], erros: [], fechar: 0 }
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const avisosVue = []
    const app = Vue.createApp({
      render: () => Vue.h(PAINEL.C, {
        lote: lotes[0], produtos: 1, pecas: 320, vigiando: false, api: apiFalsa,
        onAtualizado: (l) => { registro.atualizados.push(l); lotes[0] = l },
        onFechamento: (l) => { registro.fechamentos.push(l) },
        onErro: (m) => { registro.erros.push(m) },
        onFechar: () => { registro.fechar++ },
      }),
    })
    app.component('ImportacaoFecharLote', JANELA.C)
    app.component('ImportacaoFornecedor', FORNECEDOR.C)
    app.component('ImportacaoLotePdf', { render: () => null })
    app.component('ImportacaoLotePagamento', { render: () => null })
    app.config.warnHandler = (m) => { avisosVue.push(m) }
    app.mount(raiz)
    await tick()
    const painel = () => document.querySelector('aside.painel-lote')
    const campoData = () => painel().querySelector('input[data-campo="fechamento"]')
    const linhaEstoque = () => painel().querySelector('[data-linha="estoque"]')

    // "Fechar lote": abre a janela (com a data de hoje), sem pergunta e sem gravar nada.
    assert.equal(janela(), null)
    assert.equal(linhaEstoque(), null, 'aberto: sem a Entrada de estoque')
    clicar(acao('fechar-lote', painel()))
    await tick()
    assert.equal(texto(janela().querySelector('[data-titulo-janela]')), 'Fechar lote EL09')
    assert.equal(texto(janela().querySelector('[data-sub-janela]')), `Eletro · fechamento ${L.textoData(HOJE)} · 1 produto · 320 peças`)
    assert.deepEqual(perguntas, [], 'sem a pergunta de antes')
    assert.deepEqual(chamadas.map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/lotes/el09/fechar'])
    // Cancelar: a janela fecha, nada enviado, o lote segue aberto.
    clicar(acao('cancelar-fechar', janela()))
    await tick()
    assert.equal(janela(), null)
    assert.equal(chamadas.filter((c) => c.metodo !== 'GET').length, 0)

    // A data digitada no Fechamento abre a mesma janela com ela; Cancelar: a data volta.
    const fe = campoData()
    fe.value = '2026-12-08'
    fe.dispatchEvent(new window.Event('input', { bubbles: true }))
    fe.dispatchEvent(new window.FocusEvent('blur'))
    await tick()
    assert.equal(texto(janela().querySelector('[data-sub-janela]')), 'Eletro · fechamento 08/12/2026 · 1 produto · 320 peças')
    clicar(acao('x-janela', janela()))
    await tick()
    assert.equal(janela(), null)
    assert.equal(campoData().value, '', 'Cancelar: a data volta')
    assert.equal(chamadas.filter((c) => c.metodo !== 'GET').length, 0, 'nada enviado')

    // Eletro no .cd 320: fecha pelo POST da janela; o painel mostra a Entrada de estoque (Eletro também).
    fe.value = '2026-12-08'
    fe.dispatchEvent(new window.Event('input', { bubbles: true }))
    fe.dispatchEvent(new window.FocusEvent('blur'))
    await tick()
    await marcarCaixa('.cd')
    clicar(confirmar())
    await tick()
    assert.deepEqual(chamadas.at(-1), {
      url: '/api/importacao/lotes/el09/fechar', metodo: 'POST',
      corpo: { fechamento: '2026-12-08', divisao: [{ item_id: 'u1', armazem: '.cd', quantidade: 320 }] },
    })
    assert.equal(janela(), null, 'fechou: a janela some')
    assert.equal(chamadas.filter((c) => c.metodo === 'PATCH').length, 0, 'o painel não fecha pelo PATCH')
    assert.equal(registro.fechamentos.length, 1)
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Eletro · fechado')
    assert.equal(texto(linhaEstoque().querySelector('.painel-rotulo')), 'Entrada de estoque')
    assert.equal(texto(linhaEstoque().querySelector('.painel-texto')), '1 lançamento feito')
    assert.equal(acao('lancar-de-novo', painel()), null, 'tudo lançado: sem o Lançar de novo')
    assert.deepEqual(registro.erros, [])

    // Uma parte com erro: "1 com erro" e o Lançar de novo (POST .../fechar/retentar).
    lotes[0] = { ...lotes[0], bling_stock_total: 2, bling_stock_sent: 1, bling_stock_errors: 1 }
    await tick()
    assert.equal(texto(linhaEstoque().querySelector('.painel-texto')), '1 com erro')
    servidor.lotes.el09 = copia(lotes[0])
    servidor.aoFechar = { bling_stock_total: 2, bling_stock_sent: 2, bling_stock_errors: 0 }
    const de_novo = acao('lancar-de-novo', painel())
    assert.equal(texto(de_novo), 'Lançar de novo')
    clicar(de_novo)
    await tick()
    assert.deepEqual(chamadas.at(-1), { url: '/api/importacao/lotes/el09/fechar/retentar', metodo: 'POST', corpo: undefined })
    assert.equal(texto(linhaEstoque().querySelector('.painel-texto')), '2 lançamentos feitos')
    assert.equal(acao('lancar-de-novo', painel()), null)
    // Lote fechado antes da mudança: a recusa do servidor vai para o aviso do alto.
    lotes[0] = { ...lotes[0], bling_stock_total: 2, bling_stock_sent: 1, bling_stock_errors: 1 }
    await tick()
    servidor.recusa = { status: 400, data: { detail: { code: 'sem_divisao', message: 'Lote fechado antes da mudança; lance pelo Estoque.' } } }
    clicar(acao('lancar-de-novo', painel()))
    await tick()
    assert.equal(registro.erros.at(-1), 'Lote fechado antes da mudança; lance pelo Estoque.')
    assert.deepEqual(avisosVue, [], 'sem aviso do Vue')
    app.unmount()
  }

  // ═══════════════════════════════════════════════════════════════ as fontes
  {
    const libLote = semComentario(ler('../lib/importacaoLote.ts'))
    const abaLote = semComentario(ler('../components/ImportacaoLotes.vue'))
    const pagina = semComentario(ler('../pages/importacao.vue'))
    // 7. Entrada de estoque em todo departamento: sem o teste de Celular/Mala nos 4 lugares.
    const entrada = libLote.slice(libLote.indexOf('export function entradaEstoque'), libLote.indexOf('export const SEM_PERMISSAO_FECHAR'))
    assert.doesNotMatch(entrada, /celular|mala/)
    assert.doesNotMatch(libLote, /perguntaFechar/)
    assert.doesNotMatch(abaLote, /dep === 'celular' \|\| dep === 'mala'/)
    assert.doesNotMatch(pagina, /dep === 'celular' \|\| dep === 'mala'/)
    // 8. A grade do Celular sem a setinha: nem o menu, nem a leitura dos destinos, nem a gravação, nem a classe.
    assert.doesNotMatch(pagina, /quant-dest-overlay|quant-input-cel|sku-variants|bling_stock_target_sku|setLoteItemTargetSku|drenarDestinos/)
    assert.doesNotMatch(ler('../components/ImportacaoLotePainel.vue'), /antesDeFechar|perguntaFechar/)
    // O painel abre a janela e só ela fecha (POST .../fechar).
    const painelFonte = ler('../components/ImportacaoLotePainel.vue')
    assert.match(painelFonte, /<ImportacaoFecharLote\s+v-if="fechando"/)
    assert.match(JANELA.fonte, /`\/api\/importacao\/lotes\/\$\{props\.lote\.id\}\/fechar`, \{\s*method: 'POST'/)
  }

  console.log('importacao-m740: regras; a janela (abre, só .sp, .pi e .sp, .sp e .pi, 20/40, soma 50, Cancelar, 400, 403, sem peças, reaberto); o painel com a janela (botão, data, Eletro, Lançar de novo); fontes sem setinha e sem Celular/Mala ok')
})().catch((e) => { console.error(e); process.exit(1) })
