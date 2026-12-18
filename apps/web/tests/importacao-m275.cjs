// Run from apps/web: node tests/importacao-m275.cjs
// M-275 (02/12/2026) — Importação: o nome do lote (cabeçalho da grade) abre e fecha a coluna lateral
// com os dados do lote (components/ImportacaoLotePainel.vue), com o botão do PDF da DUIMP e da
// Simulação (ImportacaoLotePdf.vue: abre, insere e apaga) e a janela do pagamento
// (ImportacaoLotePagamento.vue). Três partes:
//  1. as regras soltas (lib/importacaoLote.ts): formatos, leitura do que se digita, perguntas, linhas
//     de Pagamento e Entrada de estoque, rodapé, títulos e erros do PDF;
//  2. o painel e as janelas montados DE VERDADE no jsdom (API falsa), dentro de um "pai" que faz o
//     que a página faz (abre, fecha, troca e põe na lista o que o painel devolve): abre, fecha e
//     troca; as linhas e a ordem; os 3 departamentos (pelo departamento do lote); saldo; grava campo
//     a campo (Frete % 18 → 0,18; realizado 384.286,53; datas ao sair ou no Enter; data pela metade
//     não fecha o lote); Fechar lote / Reabrir com as perguntas (cancelou, a data volta); o pendente
//     grava ao fechar, trocar e sair; a fila; Excluir lote; botão do PDF com e sem arquivo; a janela
//     (título, Fechar, Inserir PDF/Inserir outro, Apagar, PDF dentro, sem arquivo, erro em vermelho e
//     o de antes fica, trocar e apagar perguntam, arrastar, Esc); inserida a DUIMP, a oferta do
//     pagamento; a janela do pagamento; só ver; só excluir; nenhum "Bling" nem "DI" nos textos;
//  3. a página (pages/importacao.vue, Vue SSR): o painel ao lado da grade com as ligações, o rodapé
//     (produtos e peças do lote), o que volta do painel entra na lista, o Resumo relido ao fechar,
//     excluir fecha, as setinhas de destino esperadas antes de fechar.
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
const { renderToString } = require('vue/server-renderer')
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
const L = lib('../lib/importacaoLote.ts')
const DATA = lib('../lib/date.ts')
const HOJE = DATA.isoToday()
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': DATA,
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': lib('../lib/tituloLimpo.ts'),
  '~/lib/planilhaXlsx': lib('../lib/planilhaXlsx.ts'),
  '~/lib/importacaoFiltros': lib('../lib/importacaoFiltros.ts'),
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem(), // M-473
  '~/lib/importacaoLote': L,
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}
const icone = { render: () => Vue.h('i') }
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await new Promise((r) => setTimeout(r, 0)) } }

;(async () => {
  // ═══════════════════════════════════════════════════════════════ 1. as regras soltas
  {
    // Nome, departamento e situação.
    assert.equal(L.nomeDoLote({ nome: ' ag299 ' }), 'AG299')
    assert.equal(L.subtituloDoLote({ categoria: 'celular', fechamento: null }), 'Celular · aberto')
    assert.equal(L.subtituloDoLote({ categoria: 'eletro', fechamento: '2026-11-02' }), 'Eletro · fechado')
    assert.equal(L.subtituloDoLote({ categoria: 'mala', fechamento: null }), 'Mala · aberto')
    assert.equal(L.realizadoCalculado({ categoria: 'celular' }), true)
    assert.equal(L.realizadoCalculado({ categoria: 'mala' }), false)
    // Valores: sem R$; o Saldo com R$, o do servidor, 0 sem realizado; vermelho se maior que 0.
    assert.equal(L.textoValor(392000), '392.000,00')
    assert.equal(L.textoValor('384286.53'), '384.286,53')
    assert.equal(L.textoValor(null), '—')
    assert.equal(L.textoSaldo({ realizado: 384286.53, saldo: '7713.47' }), 'R$ 7.713,47')
    assert.equal(L.textoSaldo({ realizado: 0, saldo: 442500 }), 'R$ 0,00', 'ML25: hoje 442.500,00')
    assert.equal(L.textoSaldo({ realizado: null, saldo: 442500 }), 'R$ 0,00')
    assert.equal(L.textoSaldo({ realizado: '0.00', saldo: '442500.00' }), 'R$ 0,00')
    assert.equal(L.saldoVermelho({ realizado: 10, saldo: 18086.4 }), true)
    assert.equal(L.saldoVermelho({ realizado: 10, saldo: -5 }), false)
    assert.equal(L.saldoVermelho({ realizado: 0, saldo: 442500 }), false)
    assert.equal(L.saldoVermelho({ realizado: 10, saldo: 0 }), false)
    // Prazo só o número; datas dd/mm/aaaa.
    assert.equal(L.textoPrazo(194), '194')
    assert.equal(L.textoPrazo(null), '—')
    assert.equal(L.textoData('2026-04-22'), '22/04/2026')
    assert.equal(L.textoData(null), '—')
    // Taxa "5,6"; Frete % mostra 18 (guardado 0,18); Adicional "12,00".
    assert.equal(L.textoTaxa('5.6000'), '5,6')
    assert.equal(L.textoTaxa(5.64), '5,64')
    assert.equal(L.textoTaxa(null), '')
    assert.equal(L.textoFretePct('0.1800'), '18')
    assert.equal(L.textoFretePct(0.14), '14')
    assert.equal(L.textoFretePct(0.185), '18,5')
    assert.equal(L.textoAdicional(12), '12,00')
    assert.equal(L.textoAdicional('12.5000'), '12,50')
    assert.equal(L.textoRealizado('384286.53'), '384.286,53')
    // O que se digita.
    assert.equal(L.lerFretePct('18'), 0.18)
    assert.equal(L.lerFretePct('18,5'), 0.185)
    assert.equal(L.lerFretePct(''), null)
    assert.ok(Number.isNaN(L.lerFretePct('abc')))
    assert.equal(L.lerValor('384.286,53'), 384286.53, 'realizado aceita 384.286,53')
    assert.equal(L.lerValor('R$ 384.286,53'), 384286.53)
    assert.equal(L.lerValor('384286,53'), 384286.53)
    assert.equal(L.lerValor('384.286'), 384286, 'ponto de milhar')
    assert.equal(L.lerValor('1234.5'), 1234.5)
    // 03/12/2026: "0.350" é decimal (o 1º bloco começa com 0), nunca milhar.
    assert.equal(L.lerValor('0.350'), 0.35, '0.350 = 0,35')
    assert.equal(L.lerValor('0.125'), 0.125)
    assert.equal(L.lerValor('1.250'), 1250, '1.250 continua milhar')
    assert.equal(L.lerValor(''), null)
    assert.ok(Number.isNaN(L.lerValor('12a')))
    assert.equal(L.lerNumero('5,64'), 5.64)
    assert.equal(L.lerNumero('5.08'), 5.08)
    assert.equal(L.lerNumero('1.234,56'), 1234.56)
    assert.equal(L.lerNumero(''), null)
    assert.ok(Number.isNaN(L.lerNumero('x')))
    // Datas: inteira grava; pela metade não (o navegador diz badInput; o ano digitado passa por 0002…0202).
    assert.deepEqual(L.lerData('2026-11-02'), { tipo: 'data', iso: '2026-11-02' })
    assert.deepEqual(L.lerData(''), { tipo: 'vazia' })
    assert.deepEqual(L.lerData('', true), { tipo: 'incompleta' })
    assert.deepEqual(L.lerData('0202-11-02'), { tipo: 'incompleta' })
    assert.deepEqual(L.lerData('0002-11-02'), { tipo: 'incompleta' })
    assert.deepEqual(L.lerData('2026-02-30'), { tipo: 'incompleta' })
    assert.deepEqual(L.lerData('2026-13-01'), { tipo: 'incompleta' })
    // Perguntas.
    // M-740 (10/12/2026): fechar não pergunta mais (abre a janela Fechar lote).
    assert.equal(L.perguntaFechar, undefined)
    assert.equal(L.perguntaReabrir({ nome: 'EL02' }), 'Reabrir o lote EL02? Ao fechar de novo, entra outra linha no Resumo.')
    assert.equal(L.perguntaExcluir({ nome: 'ag299' }), 'Excluir lote AG299? Isso apaga TODAS as quantidades pedidas dele.')
    assert.equal(L.perguntaApagarPdf({ nome: 'EL02' }, 'duimp'), 'Apagar o PDF da DUIMP do lote EL02?')
    assert.equal(L.perguntaApagarPdf({ nome: 'AG299' }, 'simulacao'), 'Apagar o PDF da Simulação do lote AG299?')
    assert.equal(L.perguntaTrocarPdf({ nome: 'EL02' }, 'duimp'), 'Trocar o PDF da DUIMP do lote EL02?')
    // M-1109: o parceiro se escolhe na janela (não é mais fixo).
    assert.equal(L.perguntaPagamento({ nome: 'EL02' }), 'Inserir o pagamento da DUIMP para o lote EL02?')
    // Janela do PDF.
    assert.equal(L.tituloJanelaPdf({ nome: 'EL02', di_numero: '26BR0002129910-3' }, 'duimp'), 'DUIMP do lote EL02 · 26BR0002129910-3')
    assert.equal(L.tituloJanelaPdf({ nome: 'EL02', di_numero: '  ' }, 'duimp'), 'DUIMP do lote EL02', 'sem número, só até o lote')
    assert.equal(L.tituloJanelaPdf({ nome: 'AG299', di_numero: '26BR1' }, 'simulacao'), 'Simulação do lote AG299')
    assert.equal(L.TEXTO_SEM_PDF, 'Nenhum PDF ainda. Clique em Inserir PDF ou arraste o arquivo para cá.')
    assert.equal(L.problemaDoArquivo({ name: 'a.pdf', type: 'application/pdf', size: 10 }), null)
    assert.equal(L.problemaDoArquivo({ name: 'a.pdf', type: '', size: 10 }), null, 'arrastado sem tipo, pelo nome')
    assert.equal(L.problemaDoArquivo({ name: 'a.png', type: 'image/png', size: 10 }), 'O arquivo precisa ser um PDF.')
    assert.equal(L.problemaDoArquivo({ name: 'a.pdf', type: 'application/pdf', size: 8 * 1024 * 1024 + 1 }), 'O PDF pode ter até 8 MB.')
    assert.equal(L.problemaDoArquivo({ name: 'a.pdf', type: 'application/pdf', size: 8 * 1024 * 1024 }), null)
    assert.equal(L.problemaDoArquivo({ name: 'a.pdf', type: 'application/pdf', size: 0 }), 'O arquivo está vazio.')
    assert.equal(L.erroDoEnvio('di_pdf_grande'), 'O PDF pode ter até 8 MB.')
    assert.equal(L.erroDoEnvio('simulacao_pdf_grande'), 'O PDF pode ter até 8 MB.')
    assert.equal(L.erroDoEnvio('simulacao_pdf_tipo_invalido'), 'O arquivo precisa ser um PDF.')
    assert.equal(L.erroDoEnvio('di_pdf_vazio'), 'O arquivo está vazio.')
    assert.equal(L.erroDoEnvio(undefined), 'Não foi possível inserir o PDF.')
    // Pagamento, como antes.
    assert.equal(L.linhaPagamento({ di_pagamento: { status: 'ok' }, tem_di_pdf: true, di_numero: 'x' }, true), 'lancado')
    assert.equal(L.linhaPagamento({ di_pagamento: { status: 'ok' } }, false), 'lancado', 'quem só vê também vê o lançado')
    assert.equal(L.linhaPagamento({ di_pagamento: null, tem_di_pdf: true, di_numero: '26BR1' }, true), 'lancar')
    assert.equal(L.linhaPagamento({ di_pagamento: { status: 'erro' }, tem_di_pdf: true, di_numero: '26BR1' }, true), 'lancar', 'parcial: lança de novo')
    assert.equal(L.linhaPagamento({ tem_di_pdf: true, di_numero: ' ' }, true), 'falta_numero')
    assert.equal(L.linhaPagamento({ tem_di_pdf: false, di_numero: '26BR1' }, true), null, 'sem o PDF, sem a linha')
    assert.equal(L.linhaPagamento({ tem_di_pdf: true, di_numero: '26BR1' }, false), null, 'quem só vê: sem link')
    // Entrada de estoque: só quando havia o selo (Celular e Mala, fechado, com itens e algo feito ou vigiado).
    const ent = (o, vig) => L.entradaEstoque({ categoria: 'celular', fechamento: '2026-11-02', bling_stock_total: 22, ...o }, vig)
    assert.deepEqual(ent({ bling_stock_sent: 22 }), { texto: '22 lançamentos feitos', dica: '22 feitos, 0 pulados, 0 com erro', tom: 'ok' })
    assert.equal(ent({ bling_stock_total: 1, bling_stock_sent: 1 }).texto, '1 lançamento feito')
    assert.deepEqual(ent({ bling_stock_sent: 5 }), { texto: 'lançando 5 de 22', dica: '5 feitos, 0 pulados, 0 com erro, 17 por lançar', tom: 'lancando' })
    assert.equal(ent({}, true).texto, 'lançando 0 de 22', 'vigiado neste navegador: lançando desde o 0')
    // M-740: o lote fechado antes da mudança e nunca lançado vem do servidor com o total 0 (sem a
    // linha); total > 0 e nada feito = o lançamento parou antes da 1ª parte: "por lançar".
    assert.equal(ent({ bling_stock_total: 0 }), null, 'lote antigo, nada a lançar: sem a linha')
    assert.equal(ent({}).texto, '22 por lançar')
    assert.deepEqual(ent({ bling_stock_sent: 19, bling_stock_skipped: 3 }), { texto: '3 pulados', dica: '19 feitos, 3 pulados, 0 com erro', tom: 'pulado' })
    assert.equal(ent({ bling_stock_sent: 21, bling_stock_skipped: 1 }).texto, '1 pulado')
    assert.deepEqual(ent({ bling_stock_sent: 18, bling_stock_skipped: 2, bling_stock_errors: 2 }), { texto: '2 com erro', dica: '18 feitos, 2 pulados, 2 com erro', tom: 'erro' })
    assert.equal(L.entradaEstoque({ categoria: 'mala', fechamento: '2026-11-02', bling_stock_total: 3, bling_stock_sent: 3 }).texto, '3 lançamentos feitos')
    // M-740: a Entrada de estoque aparece em todo departamento.
    assert.equal(L.entradaEstoque({ categoria: 'eletro', fechamento: '2026-11-02', bling_stock_total: 3, bling_stock_sent: 3 }).texto, '3 lançamentos feitos', 'Eletro também')
    assert.equal(L.entradaEstoque({ categoria: 'eletro', fechamento: '2026-11-02', bling_stock_total: 0 }), null, 'nada a lançar: sem a linha')
    assert.deepEqual(ent({ bling_stock_total: 2 }), { texto: '2 por lançar', dica: '0 feitos, 0 pulados, 0 com erro, 2 por lançar', tom: 'erro' })
    assert.equal(L.entradaEstoque({ categoria: 'celular', fechamento: null, bling_stock_total: 3, bling_stock_sent: 3 }), null, 'aberto: sem a linha')
    // Rodapé.
    assert.equal(L.textoRodape(7, 636), '7 produtos · 636 peças')
    assert.equal(L.textoRodape(1, 1), '1 produto · 1 peça')
    assert.equal(L.textoRodape(2, 39344), '2 produtos · 39.344 peças')
    assert.equal(L.textoRodape(0, 0), '0 produtos · 0 peças')
    // Nenhum texto da lib com "Bling" ou "DI".
    const fonteLib = ler('../lib/importacaoLote.ts')
    const literais = [...fonteLib.matchAll(/(['`])((?:\\.|(?!\1).)*)\1/g)].map((m) => m[2])
    for (const t of literais) assert.doesNotMatch(t, /Bling|\bDI\b/, `texto da lib: ${t}`)
  }

  // ═══════════════════════════════════════════════════════════════ 2. o painel e as janelas
  // Compila os 3 componentes (script setup + template inline) para o navegador (jsdom).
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
    return { C: mod.exports.default, descriptor, css: css.code }
  }
  const PAINEL = componenteDe('../components/ImportacaoLotePainel.vue')
  const PDF = componenteDe('../components/ImportacaoLotePdf.vue')
  const PAGAMENTO = componenteDe('../components/ImportacaoLotePagamento.vue')

  // ── ambiente falso ──
  const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }
  const EDITOR = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true, edit: true } } } }
  const LEITOR = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } }
  const SO_EXCLUI = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true, delete: true } } } }
  let auth = ADMIN
  let perguntas = []
  let janelas = [] // as janelas Fechar lote abertas pelo painel: { lote, iso, emit }
  let respostas = [] // respostas do confirm, em ordem (vazio = true)
  let avisos = []
  const chamadas = []
  const buscas = []
  // M-1109: a prévia da janela do pagamento (dados falsos).
  const PREVIA_DUIMP = () => ({ parceiro_id: 'p-duimp', parceiro: 'parceiro da duimp', empresa: 'empresa um', categoria: 'Compras › IMPORTADO', centro_custo: 'Celular', lancado: false })
  const servidor = { lotes: {}, segurar: {}, falhar: {}, pdf: {}, previaDuimp: PREVIA_DUIMP() }
  const segura = () => {
    let soltar
    const promessa = new Promise((r) => { soltar = r })
    return { promessa, soltar }
  }
  const copia = (x) => JSON.parse(JSON.stringify(x))
  const apiFalsa = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body instanceof window.FormData
      ? { arquivo: { name: opts.body.get('file').name, type: opts.body.get('file').type, size: opts.body.get('file').size } }
      : opts.body === undefined ? undefined : copia(opts.body)
    chamadas.push({ url, metodo, corpo })
    const chave = `${metodo} ${url}`
    if (servidor.segurar[chave]) await servidor.segurar[chave].promessa
    if (servidor.falhar[chave]) {
      const e = new Error('falhou')
      e.data = { detail: { code: servidor.falhar[chave] } }
      throw e
    }
    const m = /^\/api\/importacao\/lotes\/([^/]+)(?:\/(.+))?$/.exec(url)
    assert.ok(m, `rota inesperada: ${chave}`)
    const [, id, resto] = m
    const l = servidor.lotes[id]
    if (!resto && metodo === 'PATCH') {
      Object.assign(l, corpo)
      if ('fechamento' in corpo) l.is_aberto = !corpo.fechamento
      return copia(l)
    }
    if (!resto && metodo === 'DELETE') { delete servidor.lotes[id]; return null }
    if (resto === 'di' && metodo === 'POST') { l.tem_di_pdf = true; return copia(l) }
    if (resto === 'simulacao' && metodo === 'POST') { l.tem_simulacao_pdf = true; return copia(l) }
    if (resto === 'di-pdf' && metodo === 'DELETE') { l.tem_di_pdf = false; return copia(l) }
    if (resto === 'simulacao-pdf' && metodo === 'DELETE') { l.tem_simulacao_pdf = false; return copia(l) }
    if (resto === 'di-pagamento' && metodo === 'POST') { l.di_pagamento = { status: 'ok' }; return copia(l) }
    // M-1109: a prévia da janela do pagamento (o parceiro sugerido e o que se mostra só para ler).
    if (resto === 'di-pagamento' && metodo === 'GET') return { ...servidor.previaDuimp, numero_documento: l.nome, origem: `DUIMP · ${l.nome}` }
    throw new Error(`rota inesperada: ${chave}`)
  }
  Object.assign(globalThis, {
    useApi: () => ({ api: async () => { throw new Error('o painel usa o api de quem abriu') }, url: (p) => `https://davinci.invalid${p}` }),
    useAuthStore: () => auth,
    useToasts: () => ({
      success: (t, l) => avisos.push(['success', t, l]),
      error: (t, l) => avisos.push(['error', t, l]),
      warning: (t, l) => avisos.push(['warning', t, l]),
      info: (t, l) => avisos.push(['info', t, l]),
    }),
    confirm: (t) => { perguntas.push(t); return respostas.length ? respostas.shift() : true },
    fetch: async (url, opts) => {
      buscas.push({ url, opts })
      const id = /lotes\/([^/]+)\//.exec(url)[1]
      if (servidor.pdf[id] === 'erro') return { ok: false, status: 404 }
      return { ok: true, status: 200, blob: async () => new window.Blob(['%PDF-1.4'], { type: 'application/pdf' }) }
    },
  })
  let blobs = 0
  const revogados = []
  globalThis.URL.createObjectURL = () => `blob:https://davinci.invalid/${++blobs}`
  globalThis.URL.revokeObjectURL = (u) => revogados.push(u)

  // Os exemplos do pedido (02/12).
  const loteBase = (o) => ({
    abertura: '2026-05-11', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0, prazo: null,
    is_aberto: true, transportadora: null, taxa: null, frete_pct: null, adicional: null, bling_stock_total: 0,
    bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0, di_numero: null, tem_simulacao_pdf: false,
    tem_di_pdf: false, di_pagamento: null, ...o,
  })
  const EXEMPLOS = () => [
    // AG299: saldo R$ 18.086,40; king; 5,6; 18; 12,00 (Celular, aberto).
    loteBase({ id: 'ag299', categoria: 'celular', nome: 'ag299', previsto: '624372.40', realizado: '606286.00', saldo: '18086.40', prazo: null, transportadora: 'king', taxa: '5.6000', frete_pct: '0.1800', adicional: '12.00' }),
    // EL02: prazo 194; saldo R$ 7.713,47; lançado (Eletro, fechado, DUIMP com número e PDF).
    loteBase({ id: 'el02', categoria: 'eletro', nome: 'EL02', abertura: '2026-04-22', fechamento: '2026-11-02', is_aberto: false, previsto: '392000.00', realizado: '384286.53', saldo: '7713.47', prazo: 194, di_numero: '26BR0002129910-3', tem_di_pdf: true, di_pagamento: { status: 'ok' } }),
    // ML25: saldo R$ 0,00 (hoje 442.500,00) — Mala, fechado, entrada de estoque lançada.
    loteBase({ id: 'ml25', categoria: 'mala', nome: 'ML25', abertura: '2026-03-01', fechamento: '2026-06-01', is_aberto: false, previsto: '442500.00', realizado: '0.00', saldo: '442500.00', prazo: 92, bling_stock_total: 22, bling_stock_sent: 22, tem_simulacao_pdf: true }),
  ]

  // O "pai": faz o que a página faz com o painel.
  let pai = null
  const todosAvisosVue = []
  function montar({ lotes = EXEMPLOS(), aberto = 'ag299', produtos = 7, pecas = 636, comApi = true } = {}) {
    if (pai) pai.desmontar()
    for (const n of [...document.body.childNodes]) n.remove()
    servidor.lotes = Object.fromEntries(lotes.map((l) => [l.id, copia(l)]))
    const estado = Vue.reactive({ lotes, aberto, produtos, pecas, vigiando: false })
    const registro = { atualizados: [], fechamentos: [], excluidos: [], erros: [], recarregar: 0, fechar: 0 }
    const painelRef = Vue.ref(null)
    const lote = Vue.computed(() => estado.lotes.find((l) => l.id === estado.aberto) || null)
    const troca = (l) => {
      const i = estado.lotes.findIndex((x) => x.id === l.id)
      if (i >= 0) estado.lotes[i] = l
    }
    const Pai = {
      setup() {
        return () => (lote.value ? Vue.h(PAINEL.C, {
          ref: painelRef,
          lote: lote.value,
          produtos: estado.produtos,
          pecas: estado.pecas,
          vigiando: estado.vigiando,
          api: comApi ? apiFalsa : undefined,
          onAtualizado: (l) => { registro.atualizados.push(l); troca(l) },
          onFechamento: (l) => { registro.fechamentos.push(l) },
          onExcluido: (l) => { registro.excluidos.push(l.id); estado.aberto = null; estado.lotes = estado.lotes.filter((x) => x.id !== l.id) },
          onErro: (m) => { registro.erros.push(m) },
          onRecarregar: () => { registro.recarregar++ },
          onFechar: () => { registro.fechar++; estado.aberto = null },
        }) : null)
      },
    }
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const app = Vue.createApp(Pai)
    app.component('ImportacaoLotePdf', PDF.C)
    app.component('ImportacaoLotePagamento', PAGAMENTO.C)
    // M-754: a lista do Fornecedor (a de verdade é testada em tests/importacao-m754.cjs).
    // M-1109: a janela do pagamento usa a mesma lista para o Parceiro; o clique escolhe "parceiro outro".
    app.component('ImportacaoFornecedor', { props: ['valor', 'nome', 'api', 'desligado', 'rotulo', 'compacto', 'pelaEsquerda'], emits: ['escolher'], render() { return Vue.h('button', { type: 'button', 'data-fornecedor-lista': '', onClick: () => this.$emit('escolher', { id: 'p-outro', nome: 'parceiro outro' }) }, this.nome || 'Escolher fornecedor') } })
    // M-740: a janela Fechar lote (a de verdade é testada em tests/importacao-m740.cjs); aqui, só
    // o que o painel passa para ela e o que faz com as respostas.
    app.component('ImportacaoFecharLote', {
      props: ['lote', 'iso', 'api'],
      emits: ['cancelar', 'fechado'],
      setup(props, { emit }) {
        janelas.push({ lote: props.lote.id, iso: props.iso, emit })
        return () => Vue.h('div', { 'data-janela-fechar': '' })
      },
    })
    const vueAvisos = []
    app.config.warnHandler = (m) => { vueAvisos.push(m); todosAvisosVue.push(m) }
    app.mount(raiz)
    pai = { estado, registro, painelRef, vueAvisos, desmontar: () => { app.unmount(); raiz.remove(); pai = null } }
    return pai
  }
  const painel = () => document.querySelector('aside.painel-lote')
  const linhas = () => [...painel().querySelectorAll('.painel-linha')]
  const rotulos = () => linhas().map((l) => texto(l.querySelector('.painel-rotulo')))
  const linha = (nome) => painel().querySelector(`[data-linha="${nome}"]`)
  const campo = (nome) => painel().querySelector(`[data-campo="${nome}"]`)
  const acao = (nome, raiz = document) => raiz.querySelector(`[data-acao="${nome}"]`)
  const janela = () => document.querySelector('[role="dialog"]')
  const digitar = (el, valor) => { el.value = valor; el.dispatchEvent(new window.Event('input', { bubbles: true })) }
  const trocar = (el, valor) => { digitar(el, valor); el.dispatchEvent(new window.Event('change', { bubbles: true })) }
  const sairDoCampo = (el) => el.dispatchEvent(new window.FocusEvent('blur'))
  const clicar = (el) => el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }))
  const ordenar = (a) => [...a].sort((x, y) => (JSON.stringify(x) < JSON.stringify(y) ? -1 : 1))
  const patches = (desde = 0) => chamadas.slice(desde).filter((c) => c.metodo === 'PATCH').map((c) => [c.url.split('/').pop(), c.corpo])
  // M-754 (11/12/2026): o Fornecedor entra logo acima da DUIMP (testado em tests/importacao-m754.cjs).
  // M-1103: a linha do Fornecedor diz "Parceiro". M-1106: a Empresa compradora logo acima dele.
  const ROTULOS = ['Empresa compradora', 'Parceiro', 'DUIMP', 'Abertura', 'Fechamento', 'Prazo do processo', 'Valor previsto', 'Valor realizado', 'Saldo', 'Simulação', 'Transportadora', 'Taxa', 'Frete %', 'Adicional']
  const semBlingNemDi = (onde, raiz) => {
    const t = [texto(raiz), ...[...raiz.querySelectorAll('[title],[aria-label],[placeholder]')].flatMap((e) => [e.getAttribute('title'), e.getAttribute('aria-label'), e.getAttribute('placeholder')])].filter(Boolean).join(' | ')
    assert.doesNotMatch(t, /Bling|\bDI\b/, `${onde}: sem "Bling" nem "DI"`)
  }

  // ── abre: AG299 (Celular, aberto), as linhas, a ordem, o alto e o rodapé ──
  {
    const { registro, vueAvisos } = montar()
    await tick()
    assert.ok(painel(), 'painel aberto')
    assert.equal(texto(painel().querySelector('[data-nome-painel]')), 'AG299', 'maiúsculas')
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Celular · aberto')
    assert.ok(acao('fechar-painel', painel()), 'o X')
    assert.deepEqual(rotulos(), ROTULOS, 'as linhas, nesta ordem (sem Pagamento nem Entrada de estoque)')
    assert.equal(campo('di_numero').value, '')
    assert.equal(campo('di_numero').placeholder, 'nº da DUIMP')
    assert.equal(texto(linha('duimp').querySelector('[data-pdf="duimp"]')), '+ PDF', 'sem arquivo: tracejado')
    assert.ok(linha('duimp').querySelector('[data-pdf="duimp"]').classList.contains('selo-pdf-vazio'))
    assert.equal(campo('abertura').type, 'date')
    assert.equal(campo('abertura').value, '2026-05-11')
    assert.equal(campo('fechamento').value, '', 'vazio (o navegador mostra dd/mm/aaaa)')
    assert.equal(campo('fechamento').getAttribute('placeholder'), 'dd/mm/aaaa')
    assert.equal(texto(acao('fechar-lote', painel())), 'Fechar lote')
    assert.equal(acao('reabrir', painel()), null)
    assert.equal(texto(linha('prazo').querySelector('.painel-valor')), '—', 'aberto: sem prazo (o servidor só conta fechado)')
    assert.equal(texto(linha('previsto').querySelector('.painel-valor')), '624.372,40')
    assert.equal(campo('realizado'), null, 'Celular: realizado calculado, só leitura')
    assert.equal(texto(linha('realizado').querySelector('.painel-valor')), '606.286,00')
    const saldo = linha('saldo').querySelector('[data-saldo]')
    assert.equal(texto(saldo), 'R$ 18.086,40')
    assert.ok(saldo.classList.contains('text-red-700'), 'maior que 0: vermelho')
    assert.equal(texto(linha('simulacao').querySelector('[data-pdf="simulacao"]')), '+ PDF')
    assert.equal(campo('transportadora').value, 'king')
    assert.equal(campo('taxa').value, '5,6')
    assert.equal(campo('frete_pct').value, '18')
    assert.equal(campo('adicional').value, '12,00')
    assert.equal(texto(painel().querySelector('[data-rodape]')), '7 produtos · 636 peças')
    assert.equal(texto(acao('excluir-lote', painel())), 'Excluir lote')
    // Previsto, saldo e prazo só leitura: nenhum campo nessas linhas.
    for (const n of ['prazo', 'previsto', 'saldo']) assert.equal(linha(n).querySelector('input'), null, `${n}: só leitura`)
    semBlingNemDi('painel AG299', painel())
    // Medidas: 318px, rótulo 11px/700, valor 12px, nome 16px/600, alto na cor do cabeçalho do tema.
    const css = PAINEL.css.replace(/\s+/g, ' ')
    assert.match(css, /\.painel-lote\[data-v-x\] \{[^}]*width: 318px;[^}]*overflow-y: auto;/)
    assert.match(css, /\.painel-topo\[data-v-x\] \{[^}]*background-color: hsl\(var\(--tema-cabecalho\)\);/)
    assert.match(css, /\.painel-nome\[data-v-x\] \{ font-size: 16px; font-weight: 600;[^}]*text-transform: uppercase;/)
    assert.match(css, /\.painel-rotulo\[data-v-x\] \{ font-size: 11px; font-weight: 700;/)
    assert.match(css, /\.painel-valor\[data-v-x\] \{[^}]*font-size: 12px;/)
    assert.match(css, /\.painel-linha\[data-v-x\] \{[^}]*border-bottom: 0\.75px solid rgb\(229, 231, 235\);/, 'traço horizontal')
    assert.doesNotMatch(css, /border-(left|right)/, 'nenhum traço vertical')
    assert.match(css, /@media \(max-width: 1023px\) \{ \.painel-lote\[data-v-x\] \{ position: absolute;/, 'tela estreita: por cima')
    // O X fecha.
    clicar(acao('fechar-painel'))
    await tick()
    assert.equal(registro.fechar, 1)
    assert.equal(painel(), null, 'X fecha')
    assert.deepEqual(vueAvisos, [], 'sem aviso do Vue')
  }

  // ── troca: EL02 (Eletro, fechado) e ML25 (Mala); 3 departamentos e o saldo ──
  {
    const { estado } = montar()
    await tick()
    estado.aberto = 'el02'
    await tick()
    assert.equal(texto(painel().querySelector('[data-nome-painel]')), 'EL02')
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Eletro · fechado')
    assert.deepEqual(rotulos(), [...ROTULOS, 'Pagamento'])
    assert.equal(campo('di_numero').value, '26BR0002129910-3')
    const pdf = linha('duimp').querySelector('[data-pdf="duimp"]')
    assert.equal(texto(pdf), 'PDF', 'tem arquivo: selo')
    assert.ok(pdf.classList.contains('selo-pdf'))
    assert.equal(campo('fechamento').value, '2026-11-02')
    assert.equal(texto(acao('reabrir', painel())), 'Reabrir')
    assert.equal(acao('fechar-lote', painel()), null)
    assert.equal(texto(linha('prazo').querySelector('.painel-valor')), '194')
    assert.equal(campo('realizado').value, '384.286,53', 'Eletro: realizado digitado')
    assert.equal(texto(linha('saldo').querySelector('[data-saldo]')), 'R$ 7.713,47')
    assert.equal(texto(linha('pagamento').querySelector('.painel-valor')), 'lançado')
    // Taxa, Frete % e Adicional também em Eletro (vazios).
    for (const n of ['transportadora', 'taxa', 'frete_pct', 'adicional']) {
      assert.equal(campo(n).value, '', `${n} em Eletro`)
      assert.equal(campo(n).placeholder, '—', `${n}: vazio "—"`)
    }
    estado.aberto = 'ml25'
    await tick()
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Mala · fechado')
    const saldo = linha('saldo').querySelector('[data-saldo]')
    assert.equal(texto(saldo), 'R$ 0,00', 'ML25: sem realizado, saldo 0 (hoje 442.500,00)')
    assert.ok(!saldo.classList.contains('text-red-700'))
    assert.equal(campo('realizado').value, '0,00')
    assert.deepEqual(rotulos(), [...ROTULOS, 'Entrada de estoque'])
    const est = linha('estoque').querySelector('.painel-texto')
    assert.equal(texto(est), '22 lançamentos feitos')
    assert.equal(est.getAttribute('title'), '22 feitos, 0 pulados, 0 com erro')
    assert.equal(texto(linha('simulacao').querySelector('[data-pdf="simulacao"]')), 'PDF')
    semBlingNemDi('painel ML25', painel())
    // Lançando (vigiado neste navegador): "lançando 5 de 22".
    servidor.lotes.ml25.bling_stock_sent = 5
    estado.lotes[2] = { ...estado.lotes[2], bling_stock_sent: 5 }
    await tick()
    assert.equal(texto(linha('estoque').querySelector('.painel-texto')), 'lançando 5 de 22')
  }

  // ── grava campo a campo; Frete % 18 → 0,18; realizado 384.286,53; o que não grava ──
  {
    const { registro } = montar()
    await tick()
    let n = chamadas.length
    digitar(campo('transportadora'), 'king 2')
    await tick()
    assert.deepEqual(patches(n), [], 'digitando não grava')
    campo('transportadora').dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(patches(n), [['ag299', { transportadora: 'king 2' }]], 'ao sair do campo grava')
    assert.equal(registro.atualizados.at(-1).transportadora, 'king 2', 'a resposta vai para a lista')
    assert.equal(campo('transportadora').value, 'king 2')
    n = chamadas.length
    trocar(campo('frete_pct'), '14')
    trocar(campo('taxa'), '5,64')
    trocar(campo('adicional'), '12,5')
    trocar(campo('di_numero'), ' 26BR0001 ')
    await tick()
    assert.deepEqual(patches(n), [
      ['ag299', { frete_pct: 0.14 }], ['ag299', { taxa: 5.64 }], ['ag299', { adicional: 12.5 }], ['ag299', { di_numero: '26BR0001' }],
    ])
    assert.equal(campo('frete_pct').value, '14', 'mostra 14')
    assert.equal(campo('adicional').value, '12,50')
    // Mesmo valor (ou só a forma diferente) não grava; apagar grava vazio.
    n = chamadas.length
    trocar(campo('taxa'), '5.64')
    trocar(campo('frete_pct'), '14,0')
    trocar(campo('transportadora'), ' king 2 ')
    await tick()
    assert.deepEqual(patches(n), [], 'nada mudou')
    trocar(campo('adicional'), '')
    await tick()
    assert.deepEqual(patches(n), [['ag299', { adicional: null }]])
    // O que não é número não grava, avisa e o campo volta.
    n = chamadas.length
    trocar(campo('taxa'), '5,6x')
    await tick()
    assert.deepEqual(patches(n), [])
    assert.equal(registro.erros.at(-1), 'Taxa: "5,6x" não é um número.')
    assert.equal(campo('taxa').value, '5,64', 'volta ao gravado')
    // Erro do servidor: o aviso de sempre e o campo volta.
    servidor.falhar['PATCH /api/importacao/lotes/ag299'] = 'lote_not_found'
    trocar(campo('transportadora'), 'outra')
    await tick()
    assert.equal(registro.erros.at(-1), 'Falha ao salvar lote: lote_not_found')
    assert.equal(campo('transportadora').value, 'king 2')
    delete servidor.falhar['PATCH /api/importacao/lotes/ag299']
    // Enter sai do campo (e o sair grava).
    n = chamadas.length
    const t = campo('transportadora')
    t.focus()
    digitar(t, 'king 3')
    t.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    assert.notEqual(document.activeElement, t, 'Enter tirou o cursor do campo')
    t.dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(patches(n), [['ag299', { transportadora: 'king 3' }]])
    // Eletro: realizado aceita 384.286,53 (e "R$"); apagado vale 0, como antes.
    pai.estado.aberto = 'el02'
    await tick()
    n = chamadas.length
    trocar(campo('realizado'), 'R$ 384.300,10')
    await tick()
    trocar(campo('realizado'), '')
    await tick()
    assert.deepEqual(patches(n), [['el02', { realizado: 384300.1 }], ['el02', { realizado: 0 }]])
  }

  // ── a fila: uma gravação de cada vez (a resposta de um campo não desfaz o outro) ──
  {
    montar()
    await tick()
    const n = chamadas.length
    servidor.segurar['PATCH /api/importacao/lotes/ag299'] = segura()
    trocar(campo('transportadora'), 'A')
    trocar(campo('taxa'), '6')
    await tick()
    assert.equal(patches(n).length, 1, 'a 2ª espera a 1ª')
    assert.equal(campo('taxa').value, '6', 'enquanto grava, o campo mostra o que foi enviado')
    const s = servidor.segurar['PATCH /api/importacao/lotes/ag299']
    delete servidor.segurar['PATCH /api/importacao/lotes/ag299']
    s.soltar()
    await tick()
    assert.deepEqual(patches(n), [['ag299', { transportadora: 'A' }], ['ag299', { taxa: 6 }]])
    assert.equal(campo('transportadora').value, 'A')
    assert.equal(campo('taxa').value, '6')
  }

  // ── datas: ao sair do campo ou no Enter; data pela metade não grava nem fecha ──
  {
    const { registro } = montar()
    await tick()
    let n = chamadas.length
    const ab = campo('abertura')
    digitar(ab, '2026-05-12')
    ab.dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(patches(n), [], 'data: o change (que o navegador dispara a cada ano digitado) não grava')
    sairDoCampo(ab)
    await tick()
    assert.deepEqual(patches(n), [['ag299', { abertura: '2026-05-12' }]], 'ao sair grava')
    // Enter.
    n = chamadas.length
    ab.focus()
    digitar(ab, '2026-05-13')
    ab.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await tick()
    assert.deepEqual(patches(n), [['ag299', { abertura: '2026-05-13' }]], 'Enter grava')
    // Pela metade (ano 0202 ou o navegador dizendo badInput): não grava, avisa e volta.
    n = chamadas.length
    const fe = campo('fechamento')
    digitar(fe, '0202-11-02')
    sairDoCampo(fe)
    await tick()
    assert.deepEqual(patches(n), [], 'data pela metade não fecha o lote')
    assert.deepEqual(perguntas.slice(-1).filter((p) => p.startsWith('Fechar')), [], 'nem pergunta')
    assert.equal(registro.erros.at(-1), 'Fechamento: data incompleta (dia, mês e ano). Nada foi gravado.')
    assert.equal(fe.value, '', 'volta ao vazio')
    Object.defineProperty(fe, 'validity', { value: { badInput: true }, configurable: true })
    digitar(fe, '')
    sairDoCampo(fe)
    await tick()
    assert.deepEqual(patches(n), [])
    delete fe.validity
    // Abertura apagada não grava (é obrigatória).
    digitar(ab, '')
    sairDoCampo(ab)
    await tick()
    assert.deepEqual(patches(n), [])
    assert.equal(registro.erros.at(-1), 'Abertura: a data não pode ficar vazia.')
    assert.equal(ab.value, '2026-05-13')
  }

  // ── Fechar lote, data digitada em lote aberto, Reabrir e apagar a data ──
  {
    const { registro } = montar()
    await tick()
    let n = chamadas.length
    const fechadoEm = (iso) => {
      Object.assign(servidor.lotes.ag299, { fechamento: iso, is_aberto: false })
      return { ...copia(servidor.lotes.ag299), falhas: [] }
    }
    // M-740 (10/12/2026): "Fechar lote" abre a janela (sem pergunta); quem fecha é ela.
    perguntas = []
    janelas = []
    clicar(acao('fechar-lote'))
    await tick()
    assert.deepEqual(perguntas, [], 'sem a pergunta de antes')
    assert.deepEqual(janelas.map((j) => [j.lote, j.iso]), [['ag299', HOJE]])
    assert.ok(document.querySelector('[data-janela-fechar]'), 'a janela Fechar lote aberta')
    janelas.at(-1).emit('cancelar')
    await tick()
    assert.equal(document.querySelector('[data-janela-fechar]'), null, 'cancelou: a janela fecha')
    assert.deepEqual(patches(n), [], 'cancelou: nada')
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Celular · aberto')
    clicar(acao('fechar-lote'))
    await tick()
    janelas.at(-1).emit('fechado', fechadoEm(HOJE))
    await tick()
    assert.equal(document.querySelector('[data-janela-fechar]'), null)
    assert.deepEqual(patches(n), [], 'o painel não grava a data: quem fecha é a janela (POST .../fechar)')
    assert.equal(registro.atualizados.at(-1).fechamento, HOJE)
    assert.equal(registro.fechamentos.length, 1, 'avisou a página (Resumo e entrada de estoque)')
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Celular · fechado')
    assert.equal(texto(acao('reabrir')), 'Reabrir')
    // Reabrir: a pergunta; cancelou, nada.
    n = chamadas.length
    perguntas = []
    respostas = [false]
    clicar(acao('reabrir'))
    await tick()
    assert.deepEqual(perguntas, ['Reabrir o lote AG299? Ao fechar de novo, entra outra linha no Resumo.'])
    assert.deepEqual(patches(n), [])
    // Apagar a data: a mesma pergunta; cancelou, a data volta.
    perguntas = []
    respostas = [false]
    digitar(campo('fechamento'), '')
    sairDoCampo(campo('fechamento'))
    await tick()
    assert.deepEqual(perguntas, ['Reabrir o lote AG299? Ao fechar de novo, entra outra linha no Resumo.'])
    assert.deepEqual(patches(n), [])
    assert.equal(campo('fechamento').value, HOJE, 'cancelou, a data volta')
    respostas = [true]
    digitar(campo('fechamento'), '')
    sairDoCampo(campo('fechamento'))
    await tick()
    assert.deepEqual(patches(n), [['ag299', { fechamento: null }]])
    assert.equal(registro.fechamentos.length, 2)
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Celular · aberto')
    // Data digitada em lote aberto: abre a mesma janela, com a data; cancelou, volta ao vazio.
    n = chamadas.length
    perguntas = []
    janelas = []
    digitar(campo('fechamento'), '2026-11-02')
    sairDoCampo(campo('fechamento'))
    await tick()
    assert.deepEqual(perguntas, [])
    assert.deepEqual(janelas.map((j) => [j.lote, j.iso]), [['ag299', '2026-11-02']])
    // Com a janela aberta, o X do painel não fecha o painel (a janela está por cima).
    clicar(acao('fechar-painel'))
    await tick()
    assert.equal(registro.fechar, 0)
    janelas.at(-1).emit('cancelar')
    await tick()
    assert.deepEqual(patches(n), [])
    assert.equal(campo('fechamento').value, '', 'cancelou: a data volta')
    digitar(campo('fechamento'), '2026-11-02')
    sairDoCampo(campo('fechamento'))
    await tick()
    // Fechou com uma parte que falhou: o lote fica fechado e o aviso diz produto, armazém e motivo.
    janelas.at(-1).emit('fechado', { ...fechadoEm('2026-11-02'), falhas: [{ codigo: 'dg091', armazem: '.ci', motivo: 'O Estoque não respondeu. Tente de novo.' }] })
    await tick()
    assert.deepEqual(patches(n), [])
    assert.equal(campo('fechamento').value, '2026-11-02')
    assert.equal(registro.erros.at(-1), 'Lote AG299 fechado; a entrada de estoque teve erro: dg091 no .ci: O Estoque não respondeu. Tente de novo.')
    // Lote já fechado: trocar a data grava sem perguntar (como antes).
    n = chamadas.length
    perguntas = []
    digitar(campo('fechamento'), '2026-11-03')
    sairDoCampo(campo('fechamento'))
    await tick()
    assert.deepEqual(perguntas, [])
    assert.deepEqual(patches(n), [['ag299', { fechamento: '2026-11-03' }]])
  }

  // ── o pendente grava ao fechar (X), ao trocar de lote e ao sair (o painel some) ──
  {
    let { estado } = montar()
    await tick()
    let n = chamadas.length
    digitar(campo('transportadora'), 'pendente 1')
    clicar(acao('fechar-painel'))
    await tick()
    assert.deepEqual(patches(n), [['ag299', { transportadora: 'pendente 1' }]], 'X grava o pendente')
    // Trocar de lote: vai para o lote em que foi digitado.
    estado.aberto = 'ag299'
    await tick()
    n = chamadas.length
    digitar(campo('taxa'), '7')
    digitar(campo('di_numero'), '26BR9')
    const taxaVelha = campo('taxa')
    const aberturaVelha = campo('abertura')
    estado.aberto = 'el02'
    await tick()
    assert.deepEqual(ordenar(patches(n)), ordenar([['ag299', { di_numero: '26BR9' }], ['ag299', { taxa: 7 }]]), 'trocar grava no lote de antes')
    assert.equal(campo('taxa').value, '', 'o EL02 não herda o digitado')
    assert.notEqual(campo('taxa'), taxaVelha, 'campos novos para o lote novo')
    // O "sair do campo" que o navegador dispara no campo do lote de antes (que sumiu) não grava no
    // lote novo (nem de novo no velho: o pendente já foi).
    await tick()
    n = chamadas.length
    taxaVelha.value = '8'
    taxaVelha.dispatchEvent(new window.Event('change'))
    aberturaVelha.value = '2026-01-01'
    sairDoCampo(aberturaVelha)
    await tick()
    assert.deepEqual(patches(n), [], 'o campo que sumiu não grava')
    sairDoCampo(campo('abertura'))
    await tick()
    assert.deepEqual(patches(n), [], 'sair sem mudar não grava')
    // Sair (a página fecha o painel: trocou de departamento ou de sub-aba).
    n = chamadas.length
    trocar(campo('fechamento'), '2026-11-02') // lote fechado: change não grava data
    digitar(campo('fechamento'), '2026-11-05')
    digitar(campo('transportadora'), 'pendente 3')
    estado.aberto = null
    await tick()
    assert.deepEqual(ordenar(patches(n)), ordenar([['el02', { fechamento: '2026-11-05' }], ['el02', { transportadora: 'pendente 3' }]]), 'sair grava o pendente')
    // Data pela metade pendente: não grava ao fechar.
    estado.aberto = 'ag299'
    await tick()
    n = chamadas.length
    perguntas = []
    Object.defineProperty(campo('fechamento'), 'validity', { value: { badInput: true }, configurable: true })
    digitar(campo('fechamento'), '')
    clicar(acao('fechar-painel'))
    await tick()
    assert.deepEqual(patches(n), [], 'data pela metade não fecha o lote, nem ao fechar o painel')
    assert.deepEqual(perguntas, [])
  }

  // ── Excluir lote ──
  {
    const { registro } = montar()
    await tick()
    const n = chamadas.length
    perguntas = []
    respostas = [false]
    clicar(acao('excluir-lote'))
    await tick()
    assert.deepEqual(perguntas, ['Excluir lote AG299? Isso apaga TODAS as quantidades pedidas dele.'])
    assert.equal(chamadas.length, n, 'cancelou')
    digitar(campo('transportadora'), 'não grava')
    respostas = [true]
    clicar(acao('excluir-lote'))
    await tick()
    assert.deepEqual(chamadas.slice(n).map((c) => `${c.metodo} ${c.url}`), ['DELETE /api/importacao/lotes/ag299'], 'só o DELETE (o digitado some com o lote)')
    assert.deepEqual(registro.excluidos, ['ag299'])
    assert.equal(painel(), null, 'excluir fecha')
    // Erro: o aviso de sempre.
    montar()
    await tick()
    servidor.falhar['DELETE /api/importacao/lotes/ag299'] = 'forbidden'
    clicar(acao('excluir-lote'))
    await tick()
    assert.equal(pai.registro.erros.at(-1), 'Falha ao excluir lote: forbidden')
    assert.ok(painel())
    delete servidor.falhar['DELETE /api/importacao/lotes/ag299']
  }

  // ── a janela do PDF: DUIMP com arquivo (EL02) ──
  {
    const { registro } = montar({ aberto: 'el02' })
    await tick()
    buscas.length = 0
    clicar(linha('duimp').querySelector('[data-pdf="duimp"]'))
    await tick()
    const j = janela()
    assert.ok(j, 'abriu a janela')
    assert.equal(j.getAttribute('aria-modal'), 'true')
    assert.ok(j.classList.contains('w-[640px]'), '640px')
    assert.equal(j.parentElement.parentElement, document.body, 'fora do painel (no <body>)')
    assert.equal(texto(j.querySelector('[data-titulo-janela]')), 'DUIMP do lote EL02 · 26BR0002129910-3')
    assert.equal(texto(acao('fechar-janela', j)), 'Fechar')
    assert.equal(texto(acao('inserir-pdf', j)), 'Inserir outro')
    assert.equal(acao('apagar-pdf', j).disabled, false)
    // O PDF dentro, sem baixar: lido com a sessão e mostrado no quadro.
    assert.deepEqual(buscas.map((b) => [b.url, b.opts.credentials]), [['https://davinci.invalid/api/importacao/lotes/el02/di-pdf', 'include']])
    const quadro = j.querySelector('iframe[data-quadro-pdf]')
    assert.ok(quadro && quadro.getAttribute('src').startsWith('blob:'), 'o PDF no quadro')
    const srcAntes = quadro.getAttribute('src')
    semBlingNemDi('janela do PDF', j)
    // Trocar pergunta; cancelou, nada.
    let n = chamadas.length
    perguntas = []
    respostas = [false]
    const seletor = j.querySelector('input[type="file"]')
    const pdfNovo = new window.File(['%PDF-1.4 novo'], 'duimp.pdf', { type: 'application/pdf' })
    Object.defineProperty(seletor, 'files', { value: [pdfNovo], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(perguntas, ['Trocar o PDF da DUIMP do lote EL02?'])
    assert.equal(chamadas.length, n)
    // Erro do servidor: em vermelho, e o de antes fica.
    respostas = [true]
    servidor.falhar['POST /api/importacao/lotes/el02/di'] = 'di_pdf_grande'
    Object.defineProperty(seletor, 'files', { value: [pdfNovo], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.equal(texto(j.querySelector('[data-erro-pdf]')), 'O PDF pode ter até 8 MB.')
    assert.ok(j.querySelector('[data-erro-pdf]').classList.contains('text-red-700'))
    assert.equal(j.querySelector('iframe[data-quadro-pdf]').getAttribute('src'), srcAntes, 'o de antes fica')
    delete servidor.falhar['POST /api/importacao/lotes/el02/di']
    // Arquivo grande demais nem vai.
    n = chamadas.length
    const grande = new window.File(['x'], 'grande.pdf', { type: 'application/pdf' })
    Object.defineProperty(grande, 'size', { value: 9 * 1024 * 1024 })
    Object.defineProperty(seletor, 'files', { value: [grande], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.equal(chamadas.length, n, 'nem enviou')
    assert.equal(texto(j.querySelector('[data-erro-pdf]')), 'O PDF pode ter até 8 MB.')
    // Já lançado: inserir outro não oferece o pagamento de novo.
    perguntas = []
    respostas = [true]
    Object.defineProperty(seletor, 'files', { value: [pdfNovo], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(chamadas.slice(n).map((c) => [c.metodo, c.url, c.corpo]), [['POST', '/api/importacao/lotes/el02/di', { arquivo: { name: 'duimp.pdf', type: 'application/pdf', size: 13 } }]])
    assert.deepEqual(perguntas, ['Trocar o PDF da DUIMP do lote EL02?'], 'sem oferta: o pagamento já foi lançado')
    assert.equal(j.querySelector('[data-erro-pdf]'), null, 'o erro some')
    assert.notEqual(j.querySelector('iframe[data-quadro-pdf]').getAttribute('src'), srcAntes, 'o novo no quadro')
    assert.ok(revogados.includes(srcAntes), 'a cópia velha é solta')
    // Apagar pergunta; apagado, sem arquivo.
    n = chamadas.length
    perguntas = []
    respostas = [true]
    clicar(acao('apagar-pdf', j))
    await tick()
    assert.deepEqual(perguntas, ['Apagar o PDF da DUIMP do lote EL02?'])
    assert.deepEqual(chamadas.slice(n).map((c) => `${c.metodo} ${c.url}`), ['DELETE /api/importacao/lotes/el02/di-pdf'])
    assert.equal(texto(j.querySelector('[data-sem-pdf]')), 'Nenhum PDF ainda. Clique em Inserir PDF ou arraste o arquivo para cá.')
    assert.equal(texto(acao('inserir-pdf', j)), 'Inserir PDF')
    assert.equal(acao('apagar-pdf', j).disabled, true, 'Apagar apagado sem arquivo')
    assert.equal(registro.atualizados.at(-1).tem_di_pdf, false, 'a lista sabe')
    assert.equal(texto(linha('duimp').querySelector('[data-pdf="duimp"]')), '+ PDF', 'o botão volta ao tracejado')
    // Fechar.
    clicar(acao('fechar-janela', j))
    await tick()
    assert.equal(janela(), null)
    // Esc fecha.
    clicar(linha('duimp').querySelector('[data-pdf="duimp"]'))
    await tick()
    assert.ok(janela())
    document.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await tick()
    assert.equal(janela(), null, 'Esc fecha')
    // Trocar de lote fecha a janela.
    clicar(linha('duimp').querySelector('[data-pdf="duimp"]'))
    await tick()
    pai.estado.aberto = 'ag299'
    await tick()
    assert.equal(janela(), null, 'trocou de lote: a janela fecha')
  }

  // ── inserida a DUIMP, a oferta do pagamento; e a janela do pagamento ──
  {
    const { estado, registro } = montar()
    await tick()
    // Sem número: o aviso.
    clicar(linha('duimp').querySelector('[data-pdf="duimp"]'))
    await tick()
    let j = janela()
    assert.equal(texto(j.querySelector('[data-titulo-janela]')), 'DUIMP do lote AG299', 'sem número, só até o lote')
    assert.equal(texto(j.querySelector('[data-sem-pdf]')), 'Nenhum PDF ainda. Clique em Inserir PDF ou arraste o arquivo para cá.')
    assert.equal(acao('apagar-pdf', j).disabled, true)
    assert.equal(j.querySelector('iframe'), null)
    avisos = []
    perguntas = []
    // Arrastar o arquivo para a janela (sem tipo: vai como PDF).
    const solto = new window.File(['%PDF-1.4'], 'solto.pdf', { type: '' })
    const drop = new window.Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(drop, 'dataTransfer', { value: { files: [solto] } })
    let n = chamadas.length
    j.dispatchEvent(drop)
    await tick()
    assert.deepEqual(chamadas.slice(n).map((c) => [c.url, c.corpo.arquivo.type]), [['/api/importacao/lotes/ag299/di', 'application/pdf']])
    assert.deepEqual(perguntas, [], 'sem arquivo antes: não pergunta')
    assert.deepEqual(avisos, [['warning', 'Falta o nº da DUIMP', 'Preencha o nº da DUIMP no lote para poder lançar o pagamento.']])
    assert.ok(janela().querySelector('iframe[data-quadro-pdf]'), 'o PDF inserido aparece')
    assert.equal(texto(linha('duimp').querySelector('[data-pdf="duimp"]')), 'PDF')
    assert.equal(texto(linha('pagamento').querySelector('.painel-valor')), 'falta o nº da DUIMP')
    clicar(acao('fechar-janela'))
    await tick()
    // Com número: a pergunta e a janela do pagamento.
    trocar(campo('di_numero'), '26BR0001')
    await tick()
    assert.equal(texto(acao('lancar-pagamento')), 'Lançar pagamento')
    clicar(linha('duimp').querySelector('[data-pdf="duimp"]'))
    await tick()
    j = janela()
    assert.equal(texto(j.querySelector('[data-titulo-janela]')), 'DUIMP do lote AG299 · 26BR0001')
    perguntas = []
    respostas = [true, true]
    const seletor = j.querySelector('input[type="file"]')
    Object.defineProperty(seletor, 'files', { value: [new window.File(['%PDF'], 'd.pdf', { type: 'application/pdf' })], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(perguntas, ['Trocar o PDF da DUIMP do lote AG299?', 'Inserir o pagamento da DUIMP para o lote AG299?'])
    j = janela()
    assert.ok(j.matches('[data-janela-pagamento]'), 'a janela do PDF fecha e a do pagamento abre')
    assert.equal(texto(j.querySelector('[data-titulo-janela]')), 'Pagamento da DUIMP — AG299')
    semBlingNemDi('janela do pagamento', j)
    assert.equal(texto(acao('lancar', j)), 'Lançar pagamento')
    // M-1109: o texto do topo, o Parceiro sugerido (a linha DUIMP) e o resumo só para ler.
    assert.equal(texto(j.querySelector('[data-texto-topo]')), 'Lança as contas a pagar em Contas › Pagar, no nome do parceiro escolhido, dividindo o valor total nas parcelas escolhidas.')
    assert.equal(texto(j.querySelector('[data-campo="parceiro"] span')), 'Parceiro *')
    assert.equal(texto(j.querySelector('[data-fornecedor-lista]')), 'parceiro da duimp')
    assert.equal(texto(j.querySelector('[data-resumo="empresa"]')), 'empresa um')
    assert.equal(texto(j.querySelector('[data-resumo="categoria"]')), 'Compras › IMPORTADO')
    assert.equal(texto(j.querySelector('[data-resumo="linha"]')), 'Nº do documento: ag299 · Centro de custo: Celular · Origem: DUIMP · ag299')
    assert.ok(j.querySelector('[data-acao="incluir-parceiro"]'), 'administrador: o "+" do Parceiro')
    // O valor como se digita e a conferência.
    const valor = j.querySelector('[data-campo="valor_total"]')
    digitar(valor, '208.500')
    await tick()
    assert.equal(texto(j.querySelector('[data-previa]')), 'R$ 208.500,00 em 1x de R$ 208.500,00')
    sairDoCampo(valor)
    await tick()
    assert.equal(valor.value, '208.500,00')
    trocar(j.querySelector('[data-campo="parcelas"]'), '3')
    await tick()
    assert.equal(texto(j.querySelector('[data-previa]')), 'R$ 208.500,00 em 3x de R$ 69.500,00')
    assert.equal(texto(j.querySelector('[data-resumo="linha"]')), 'Nº do documento: ag299/1, ag299/2… · Centro de custo: Celular · Origem: DUIMP · ag299')
    n = chamadas.length
    avisos = []
    clicar(acao('lancar', j))
    await tick()
    assert.deepEqual(chamadas.slice(n).map((c) => [c.metodo, c.url, c.corpo]), [['POST', '/api/importacao/lotes/ag299/di-pagamento', { parceiro_id: 'p-duimp', valor_total: 208500, parcelas: 3, periodo: 'mensal', primeiro_vencimento: HOJE }]])
    assert.deepEqual(avisos, [['success', 'Pagamento lançado', '3x (mensal) em nome de parceiro da duimp.']])
    assert.equal(janela(), null, 'fecha')
    assert.equal(texto(linha('pagamento').querySelector('.painel-valor')), 'lançado')
    assert.equal(registro.atualizados.at(-1).di_pagamento.status, 'ok')
    // Erros do lançamento: sem "Bling" nem "DI" nos avisos; parcial relê os lotes.
    for (const [codigo, aviso] of [
      ['di_pagamento_parcial', ['error', 'Lançamento parcial', 'Parte das parcelas falhou (0 lançadas). Confira as contas a pagar antes de tentar de novo.']],
      ['di_sem_numero', ['warning', 'Falta o nº da DUIMP', 'Preencha o nº da DUIMP no lote antes de lançar.']],
      ['di_pagamento_ja_lancado', ['warning', 'Já lançado', 'O pagamento desta DUIMP já foi lançado.']],
      ['ja_lancado', ['warning', 'Já lançado', 'O pagamento desta DUIMP já foi lançado.']],
      ['outro', ['error', 'Falha no lançamento', 'Erro ao lançar o pagamento.']],
    ]) {
      servidor.lotes.ag299.di_pagamento = null
      estado.lotes[0] = { ...estado.lotes[0], di_pagamento: null }
      await tick()
      clicar(acao('lancar-pagamento'))
      await tick()
      digitar(janela().querySelector('[data-campo="valor_total"]'), '10,00')
      servidor.falhar['POST /api/importacao/lotes/ag299/di-pagamento'] = codigo
      avisos = []
      const antes = registro.recarregar
      clicar(acao('lancar', janela()))
      await tick()
      assert.deepEqual(avisos, [aviso], codigo)
      assert.equal(registro.recarregar - antes, codigo === 'di_pagamento_parcial' ? 1 : 0, `${codigo}: relê os lotes`)
      if (janela()) clicar(acao('lancar', janela()).previousElementSibling)
      await tick()
      delete servidor.falhar['POST /api/importacao/lotes/ag299/di-pagamento']
    }
    assert.equal(janela(), null)
    // M-1109: sem parceiro sugerido, "Escolha o parceiro." e nada vai; escolhido outro, vai o dele.
    servidor.previaDuimp = { ...servidor.previaDuimp, parceiro_id: null, parceiro: null }
    servidor.lotes.ag299.di_pagamento = null
    estado.lotes[0] = { ...estado.lotes[0], di_pagamento: null }
    await tick()
    clicar(acao('lancar-pagamento'))
    await tick()
    j = janela()
    assert.equal(texto(j.querySelector('[data-fornecedor-lista]')), 'Escolher fornecedor')
    digitar(j.querySelector('[data-campo="valor_total"]'), '10,00')
    n = chamadas.length
    avisos = []
    clicar(acao('lancar', j))
    await tick()
    assert.equal(texto(j.querySelector('[data-erro-parceiro]')), 'Escolha o parceiro.')
    assert.deepEqual(chamadas.slice(n), [], 'sem parceiro, nada vai')
    assert.deepEqual(avisos, [])
    clicar(j.querySelector('[data-fornecedor-lista]'))
    await tick()
    assert.equal(j.querySelector('[data-erro-parceiro]'), null, 'escolheu: a frase sai')
    // O parceiro saiu do cadastro com a janela aberta: a frase do servidor, no campo; a janela fica.
    servidor.falhar['POST /api/importacao/lotes/ag299/di-pagamento'] = 'agente_invalido'
    clicar(acao('lancar', j))
    await tick()
    assert.equal(texto(j.querySelector('[data-erro-parceiro]')), 'Escolha o parceiro.')
    assert.deepEqual(avisos, [])
    assert.ok(janela(), 'a janela fica')
    delete servidor.falhar['POST /api/importacao/lotes/ag299/di-pagamento']
    n = chamadas.length
    clicar(acao('lancar', j))
    await tick()
    assert.deepEqual(chamadas.slice(n).map((c) => c.corpo.parceiro_id), ['p-outro'])
    assert.deepEqual(avisos, [['success', 'Pagamento lançado', '1x (mensal) em nome de parceiro outro.']])
    servidor.previaDuimp = PREVIA_DUIMP()
  }

  // ── Simulação: o mesmo botão; sem oferta do pagamento ──
  {
    montar()
    await tick()
    clicar(linha('simulacao').querySelector('[data-pdf="simulacao"]'))
    await tick()
    const j = janela()
    assert.equal(texto(j.querySelector('[data-titulo-janela]')), 'Simulação do lote AG299')
    perguntas = []
    avisos = []
    const n = chamadas.length
    const seletor = j.querySelector('input[type="file"]')
    Object.defineProperty(seletor, 'files', { value: [new window.File(['%PDF'], 's.pdf', { type: 'application/pdf' })], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.deepEqual(chamadas.slice(n).map((c) => `${c.metodo} ${c.url}`), ['POST /api/importacao/lotes/ag299/simulacao'])
    assert.deepEqual(perguntas, [])
    assert.deepEqual(avisos, [], 'Simulação não oferece pagamento')
    assert.equal(texto(linha('simulacao').querySelector('[data-pdf="simulacao"]')), 'PDF')
    // O erro da Simulação também em português.
    servidor.falhar['POST /api/importacao/lotes/ag299/simulacao'] = 'simulacao_pdf_tipo_invalido'
    respostas = [true]
    Object.defineProperty(seletor, 'files', { value: [new window.File(['%PDF'], 's.pdf', { type: 'application/pdf' })], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    assert.equal(texto(j.querySelector('[data-erro-pdf]')), 'O arquivo precisa ser um PDF.')
    delete servidor.falhar['POST /api/importacao/lotes/ag299/simulacao']
    // Apagar a Simulação.
    respostas = [true]
    perguntas = []
    clicar(acao('apagar-pdf', j))
    await tick()
    assert.deepEqual(perguntas, ['Apagar o PDF da Simulação do lote AG299?'])
    assert.deepEqual(chamadas.slice(-1).map((c) => `${c.metodo} ${c.url}`), ['DELETE /api/importacao/lotes/ag299/simulacao-pdf'])
    // Não abriu o PDF (servidor sem o arquivo): avisa na janela.
    servidor.pdf.ml25 = 'erro'
    pai.estado.aberto = 'ml25'
    await tick()
    clicar(linha('simulacao').querySelector('[data-pdf="simulacao"]'))
    await tick()
    assert.equal(texto(janela().querySelector('[data-erro-pdf]')), 'Não foi possível abrir o PDF.')
    delete servidor.pdf.ml25
  }

  // ── só ver: texto, sem links; abre o PDF; sem arquivo, "—" ──
  {
    auth = LEITOR
    const { estado } = montar({ aberto: 'el02' })
    await tick()
    assert.equal(painel().querySelectorAll('input').length, 0, 'nenhum campo')
    const botoes = [...painel().querySelectorAll('button')].map((b) => b.dataset.acao || b.dataset.pdf)
    assert.deepEqual(botoes, ['fechar-painel', 'duimp'], 'só o X e o PDF que existe')
    assert.deepEqual(rotulos(), [...ROTULOS, 'Pagamento'])
    assert.equal(texto(linha('duimp').querySelector('.painel-texto')), '26BR0002129910-3')
    assert.equal(texto(linha('abertura').querySelector('.painel-valor')), '22/04/2026')
    assert.equal(texto(linha('fechamento').querySelector('.painel-valor')), '02/11/2026')
    assert.equal(texto(linha('realizado').querySelector('.painel-valor')), '384.286,53')
    assert.equal(texto(linha('simulacao').querySelector('.painel-valor')), '—', 'sem arquivo, "—"')
    assert.equal(texto(linha('transportadora').querySelector('.painel-valor')), '—')
    assert.equal(texto(linha('pagamento').querySelector('.painel-valor')), 'lançado')
    assert.equal(acao('excluir-lote'), null)
    // O PDF abre, sem Inserir nem Apagar.
    clicar(linha('duimp').querySelector('[data-pdf="duimp"]'))
    await tick()
    assert.ok(janela().querySelector('iframe[data-quadro-pdf]'))
    assert.equal(acao('inserir-pdf', janela()), null)
    assert.equal(acao('apagar-pdf', janela()), null)
    // Soltar um arquivo não faz nada. 02/12/2026: e o navegador também não abre o arquivo na aba
    // (arrastar e soltar cancelados, sem enviar).
    const n = chamadas.length
    const sobre = new window.Event('dragover', { bubbles: true, cancelable: true })
    Object.defineProperty(sobre, 'dataTransfer', { value: { files: [], dropEffect: 'none' } })
    janela().dispatchEvent(sobre)
    assert.equal(sobre.defaultPrevented, true, 'só ver: arrastar cancelado')
    const drop = new window.Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(drop, 'dataTransfer', { value: { files: [new window.File(['%PDF'], 'x.pdf', { type: 'application/pdf' })] } })
    janela().dispatchEvent(drop)
    await tick()
    assert.equal(chamadas.length, n)
    assert.equal(drop.defaultPrevented, true, 'só ver: soltar cancelado (o PDF não abre na aba)')
    clicar(acao('fechar-janela'))
    await tick()
    // AG299 (Celular): DUIMP sem número nem arquivo; Taxa, Frete % e Adicional como texto.
    estado.aberto = 'ag299'
    await tick()
    assert.equal(texto(linha('duimp').querySelector('.painel-texto')), '—', 'sem número')
    assert.equal(texto(linha('duimp').querySelector('[data-pdf-vazio="duimp"]')), '—', 'sem arquivo')
    assert.equal(texto(linha('taxa').querySelector('.painel-valor')), '5,6')
    assert.equal(texto(linha('frete_pct').querySelector('.painel-valor')), '18')
    assert.equal(texto(linha('adicional').querySelector('.painel-valor')), '12,00')
    assert.equal(texto(linha('fechamento').querySelector('.painel-valor')), '—')
    assert.equal(acao('fechar-lote'), null)
    semBlingNemDi('painel só ver', painel())
    // Só excluir (delete sem edit): o Excluir lote, sem campos.
    auth = SO_EXCLUI
    montar()
    await tick()
    assert.equal(painel().querySelectorAll('input').length, 0)
    assert.ok(acao('excluir-lote'))
    assert.equal(acao('fechar-lote'), null)
    // Editor (edit sem delete): campos, sem Excluir lote.
    auth = EDITOR
    montar()
    await tick()
    assert.ok(campo('transportadora'))
    assert.equal(acao('excluir-lote'), null)
    auth = ADMIN
  }

  // ── 02/12/2026: soltar o arquivo no fundo escuro (fora da caixa) não abre o PDF na aba nem envia;
  // a janela fechada antes de o envio voltar não cria a cópia do PDF (ninguém a soltaria), e a
  // resposta ainda chega a quem abriu ──
  {
    const { registro } = montar({ aberto: 'el02' })
    await tick()
    clicar(linha('duimp').querySelector('[data-pdf="duimp"]'))
    await tick()
    const fundo = document.querySelector('[data-janela-pdf-fundo]')
    const evento = (tipo, files = []) => {
      const ev = new window.Event(tipo, { bubbles: true, cancelable: true })
      Object.defineProperty(ev, 'dataTransfer', { value: { files, dropEffect: 'none' } })
      return ev
    }
    const n = chamadas.length
    const sobre = evento('dragover')
    fundo.dispatchEvent(sobre)
    assert.equal(sobre.defaultPrevented, true, 'arrastar no fundo: cancelado')
    const solto = evento('drop', [new window.File(['%PDF'], 'fora.pdf', { type: 'application/pdf' })])
    fundo.dispatchEvent(solto)
    await tick()
    assert.equal(solto.defaultPrevented, true, 'soltar no fundo: o navegador não abre o arquivo')
    assert.equal(chamadas.length, n, 'e nada é enviado')
    assert.ok(janela(), 'a janela fica aberta')
    // O envio volta depois de a janela fechar.
    respostas = [true]
    servidor.segurar['POST /api/importacao/lotes/el02/di'] = segura()
    const seletor = janela().querySelector('input[type="file"]')
    Object.defineProperty(seletor, 'files', { value: [new window.File(['%PDF-1.4'], 'tarde.pdf', { type: 'application/pdf' })], configurable: true })
    seletor.dispatchEvent(new window.Event('change'))
    await tick()
    clicar(acao('fechar-janela'))
    await tick()
    assert.equal(janela(), null)
    const blobsAntes = blobs
    const atualizadosAntes = registro.atualizados.length
    servidor.segurar['POST /api/importacao/lotes/el02/di'].soltar()
    delete servidor.segurar['POST /api/importacao/lotes/el02/di']
    await tick()
    assert.equal(blobs, blobsAntes, 'sem cópia nova do PDF depois de a janela fechar')
    assert.equal(registro.atualizados.length, atualizadosAntes + 1, 'a resposta ainda chega a quem abriu')
    assert.equal(registro.atualizados.at(-1).tem_di_pdf, true)
    pai.desmontar()
  }

  // ── sem o `api` de quem abriu: o do useApi ──
  {
    const antes = globalThis.useApi
    const minhas = []
    globalThis.useApi = () => ({ api: async (u, o) => { minhas.push(`${o?.method} ${u}`); return apiFalsa(u, o) }, url: (p) => p })
    montar({ comApi: false })
    await tick()
    trocar(campo('transportadora'), 'pelo useApi')
    await tick()
    assert.deepEqual(minhas, ['PATCH /api/importacao/lotes/ag299'])
    pai.desmontar()
    globalThis.useApi = antes
  }

  assert.deepEqual(todosAvisosVue, [], 'nenhum aviso do Vue em todas as montagens')

  // Nenhum "Bling" nem "DI" nos textos dos 3 componentes (template, fora os comentários).
  for (const [nome, comp] of [['painel', PAINEL], ['PDF', PDF], ['pagamento', PAGAMENTO]]) {
    const tpl = semComentario(comp.descriptor.template.content).replace(/<[^>]*>/g, ' ')
    assert.doesNotMatch(tpl, /Bling|\bDI\b/, `${nome}: template sem "Bling" nem "DI"`)
    const strings = [...semComentario(comp.descriptor.scriptSetup.content).matchAll(/(['`])((?:\\.|(?!\1).)*)\1/g)].map((m) => m[2])
    for (const s of strings) assert.doesNotMatch(s, /Bling|\bDI\b/, `${nome}: "${s}"`)
  }

  // ═══════════════════════════════════════════════════════════════ 3. a página
  {
    const filename = path.resolve(__dirname, '../pages/importacao.vue')
    const fonte = fs.readFileSync(filename, 'utf8')
    const { descriptor, errors } = parse(fonte, { filename })
    assert.deepEqual(errors, [])
    const script = compileScript(descriptor, { id: 'importacao', inlineTemplate: false })
    const tpl = compileTemplate({ source: descriptor.template.content, filename, id: 'importacao', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
    assert.deepEqual(tpl.errors, [])
    const render = {}
    new Function('exports', 'require', transpile(tpl.code))(render, require)
    const codigo = transpile(script.content).replace(/import\.meta\.client/g, 'false')
    const TPL = semComentario(descriptor.template.content)
    const SCRIPT = semComentario(descriptor.scriptSetup.content)
    // As ligações do painel no template.
    const el = (function achar(no) {
      if (no.type === 1 && no.tag === 'ImportacaoLotePainel') return no
      for (const f of no.children || []) { const r = achar(f); if (r) return r }
      return null
    })(descriptor.template.ast)
    assert.ok(el, 'o painel na página')
    const liga = Object.fromEntries(el.props.filter((p) => p.type === 7).map((p) => [`${p.name}:${p.arg?.content ?? ''}`, p.exp?.content]))
    assert.deepEqual(liga, {
      'if:': 'painelLote',
      'bind:lote': 'painelLote',
      'bind:produtos': 'quantidadesDoPainel.produtos',
      'bind:pecas': 'quantidadesDoPainel.pecas',
      'bind:vigiando': '!!stockWatchSet[painelLote.id]',
      'bind:api': 'api',
      'on:atualizado': 'aoAtualizarLote',
      'on:fechamento': 'aoMudarFechamento',
      'on:excluido': 'aoExcluirLote',
      'on:erro': 'aoErroLote',
      'on:recarregar': 'loadLotesOnly',
      'on:fechar': 'fecharPainelLote',
    })
    // A grade e o painel lado a lado; o que saiu da página (janela do pagamento, anexar/baixar).
    assert.match(TPL, /<div class="grade-e-painel">\s*<div class="border-\[0\.75px\] rounded overflow-auto">/)
    assert.doesNotMatch(TPL + SCRIPT, /diPagModal|lancarDiPagamento|anexarDi|baixarPdfLote|schedulePatchLote|\bpersistLote\b|onFretePctChange|\bremoveLote\b|\bfecharLote\b/, 'as funções do lote estão no painel')
    assert.doesNotMatch(TPL, /Lançar no Bling|Pagamento da DI/)
    const estilo = semComentario(descriptor.styles.map((s) => s.content).join('\n')).replace(/\s+/g, ' ')
    assert.match(estilo, /\.grade-e-painel \{ position: relative; display: flex; align-items: flex-start; gap: 12px; \}/)
    assert.match(estilo, /\.grade-e-painel > :first-child \{ flex: 1 1 0%; min-width: 0; \}/, 'a grade encolhe')
    // O painel sumiu da lista: fecha (watch; o SSR não roda watch — conferido no fonte).
    assert.match(SCRIPT, /watch\(painelLote, \(l\) => \{\s*if \(!l && painelLoteId\.value && !loading\.value\) fecharPainelLote\(\)/)
    // Taxa, Frete % e Adicional de Eletro e Mala só informam: o Total do lote (Eletro e Mala) é
    // quantidade × custo, sem eles; o Custo pela taxa (custoBRL) só nas colunas do Celular; a aba
    // Frete só existe no Celular (e só lê no Celular). As contas do servidor (previsto, realizado e
    // saldo) usam taxa e frete só no Celular (services/importacao_lote_contas.contas_do_lote).
    assert.match(SCRIPT, /function loteTotal\(prod: Product, loteId: string\): number \{\s*const q = prod\.lote_quantidades\[loteId\] \|\| 0\s*return q \* Number\(prod\.custo_bling \|\| 0\)/)
    assert.match(TPL, /<template v-if="isCelular">[\s\S]*?custoBRL\(row, lote\)[\s\S]*?<td v-else class="whitespace-nowrap">\{\{ fmtMoney\(loteTotal\(row, lote\.id\)\) \}\}<\/td>/)
    assert.equal((TPL.match(/custoBRL\(/g) || []).length, 1, 'custoBRL só na coluna Custo do Celular')
    assert.match(SCRIPT, /async function reloadFrete\(\) \{\s*if \(categoria\.value !== 'celular'\) return/)
    // M-990 (16/12/2026): + o Simulador, o último nos três (tests/importacao-cotacao-m990.cjs).
    assert.match(SCRIPT, /celular: \['mala', 'resumo', 'cotacao', 'certificacoes', 'frete', 'simulador'\]/)
    assert.doesNotMatch(SCRIPT, /mala: \[[^\]]*'frete'|eletro: \[[^\]]*'frete'/, 'Eletro e Mala sem a aba Frete')
    const contas = fs.readFileSync(path.resolve(__dirname, '../../api/app/services/importacao_lote_contas.py'), 'utf8')
    assert.match(contas, /if categoria == "celular":\n[\s\S]*?if lote\.taxa is not None and lote\.frete_pct is not None:/, 'servidor: taxa e frete só no Celular')
    // Sem a janela do pagamento, a releitura não olha mais o diPagModal (o painel aberto já pula).
    assert.match(SCRIPT, /if \(painelLoteId\.value \|\| freteAjusteModalOpen\.value\) return true/)

    // Roda a página (SSR) com um painel dublê que guarda o que recebe.
    const recebido = []
    const montados = []
    const VUE_DA_PAGINA = { ...Vue, onMounted: (fn) => { montados.push(fn) } }
    const AUTO = ['definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'useRouter', 'useToasts', 'onBeforeUnmount']
    const chamadasPagina = []
    const pend = {}
    const lotesSrv = EXEMPLOS().filter((l) => l.categoria === 'celular').concat([loteBase({ id: 'ag300', categoria: 'celular', nome: 'AG300' })])
    const produto = (id, o = {}) => ({
      id, sku: o.codigo_estoque || id, modelo_bling: null, fornecedor: null, modelo_china: null, cor_china: null, fechamento: null,
      tsa: null, cor: null, custo_bling: '560.00', estoque_bling: 0, vendas_30d: 0, estoque_partes: null, duimp: null, ncm: null,
      nome_gerado: '', bling_sync_status: null, bling_sync_marked_at: null, bling_product_id: null, bling_sync_error: null,
      bling_sync_attempted_at: null, bling_sync_done_at: null, lote_quantidades: {}, valor_usd: null, valor_brl_realizado: null,
      frete_type: 'regular', lote_valores_usd: {}, lote_custos_manuais: {}, lote_target_skus: {}, lote_item_ids: {},
      codigo_estoque: null, nome_estoque: null, china: null, produto_modelo: null, produto_modelo_fabricante: null, centro_custo: null, ...o,
    })
    const produtos = [
      produto('p1', { codigo_estoque: 'dg053.ci', nome_estoque: 'Uranyx A17', lote_quantidades: { ag299: 93, ag300: 5 } }),
      produto('p2', { codigo_estoque: 'dg052.ci', nome_estoque: 'Uranyx A16', lote_quantidades: { ag299: 543 } }),
      produto('p3', { codigo_estoque: 'dg051.ci', nome_estoque: 'Uranyx A15', lote_quantidades: { ag299: 0 } }),
    ]
    const apiPagina = async (url, opts = {}) => {
      const metodo = opts.method || 'GET'
      chamadasPagina.push(`${metodo} ${url}`)
      if (pend[`${metodo} ${url.split('?')[0]}`]) await pend[`${metodo} ${url.split('?')[0]}`].promessa
      const rota = url.split('?')[0]
      if (rota === '/api/importacao/config') return { categoria: 'celular', tempo_reposicao: 30, tempo_estoque: 30 }
      if (rota === '/api/importacao/products') return copia(produtos)
      if (rota === '/api/importacao/lotes') return copia(lotesSrv)
      if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
      if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
      if (rota === '/api/importacao/categoria-counts') return { celular: 3, eletro: 0, mala: 0 }
      // M-280: o número da aba Lote (o resumo dos lotes, sem categoria).
      if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 3, previsto: '0', realizado: '0', saldo: '0', quantidade: 0 } }
      if (rota === '/api/importacao/cotacao/params') return { categoria: 'celular', taxa_cambio: 5.1, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
      if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
      if (metodo !== 'GET') return { ok: true }
      throw new Error(`API não esperada: ${metodo} ${url}`)
    }
    const valores = {
      definePageMeta: () => {},
      useApi: () => ({ api: apiPagina, url: (u) => u }),
      useAuthStore: () => ADMIN,
      useRoute: () => ({ query: { cat: 'celular' } }),
      useRouter: () => ({ replace: async () => {} }),
      useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
      onBeforeUnmount: () => {},
    }
    const requerer = (nome) => {
      if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
      if (nome === 'vue') return VUE_DA_PAGINA
      return LIBS[nome] || require(nome)
    }
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', ...AUTO, codigo)(requerer, mod, mod.exports, ...AUTO.map((n) => valores[n]))
    const C = { ...mod.exports.default, render: render.render }
    const caixa = {}
    const vueAvisos = []
    const registrar = (app) => {
      app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
      app.component('CertificacoesPainel', { render: () => null })
      app.component('ImportacaoCaixas', { render: () => null })
      // M-280: a aba Lote (testada em tests/importacao-m280.cjs).
      app.component('ImportacaoLotes', { render: () => null })
      // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês.
      for (const n of ['ImportacaoCotacao', 'ImportacaoSimulador']) app.component(n, { render: () => null })
      // M-803 (11/12/2026): o Gerente da Compras (a 1ª aba de cima); aqui só o dublê.
      app.component('GerenteArea', { render: () => null })
      app.component('ImportacaoLotePainel', {
        props: ['lote', 'produtos', 'pecas', 'vigiando', 'api', 'onAtualizado', 'onFechamento', 'onExcluido', 'onErro', 'onRecarregar'],
        emits: ['fechar'],
        setup(p) { recebido.push(p); return () => Vue.h('aside', { 'data-painel-lote': p.lote.id }) },
      })
      app.config.warnHandler = (m) => vueAvisos.push(m)
    }
    const app = Vue.createSSRApp({ ...C, async setup(p, ctx) { const s = await C.setup(p, ctx); caixa.estado = Vue.proxyRefs(s); return s } })
    registrar(app)
    let html = await renderToString(app)
    const estado = caixa.estado
    assert.deepEqual(vueAvisos, [])
    const doc0 = new JSDOM(html).window.document
    assert.equal(doc0.querySelector('[data-painel-lote]'), null, 'fechado: sem painel')
    assert.ok(doc0.querySelector('.grade-e-painel > .border-\\[0\\.75px\\] > table.estoque-grid'), 'a grade dentro do par')
    // Abre pelo nome do lote: o painel ao lado da grade, com o lote e o rodapé.
    estado.alternarPainelLote(estado.lotes.find((l) => l.id === 'ag299'))
    const deNovo = async () => {
      const app2 = Vue.createSSRApp({ ...C, setup: () => estado })
      registrar(app2)
      return new JSDOM(await renderToString(app2)).window.document
    }
    let doc = await deNovo()
    const par = doc.querySelector('.grade-e-painel')
    assert.deepEqual([...par.children].map((c) => c.tagName + (c.dataset.painelLote ? `:${c.dataset.painelLote}` : '')), ['DIV', 'ASIDE:ag299'], 'à direita da grade')
    const p = recebido.at(-1)
    assert.equal(p.lote.id, 'ag299')
    assert.equal(p.produtos, 2, 'produtos com quantidade no lote')
    assert.equal(p.pecas, 636, '93 + 543')
    assert.equal(p.vigiando, false)
    assert.equal(p.api, estado.api, 'o api da página (contado)')
    // O que o painel devolve entra na lista.
    estado.aoAtualizarLote({ ...estado.lotes.find((l) => l.id === 'ag299'), transportadora: 'nova' })
    assert.equal(estado.lotes.find((l) => l.id === 'ag299').transportadora, 'nova')
    assert.equal(estado.painelLote.transportadora, 'nova', 'o painel recebe o lote novo')
    estado.aoAtualizarLote({ id: 'outro', nome: 'X' })
    assert.ok(!estado.lotes.some((l) => l.id === 'outro'), 'lote de outro departamento não entra')
    // Mudou o fechamento: o Resumo é relido. 02/12/2026: e o resumo dos lotes (os números do rodapé
    // do painel), na hora; reabriu, a lista dos produtos também (as linhas que só tinham quantidade
    // em lote fechado voltam).
    let n = chamadasPagina.length
    estado.aoMudarFechamento({ ...estado.lotes.find((l) => l.id === 'ag299'), fechamento: HOJE, is_aberto: false })
    await tick()
    assert.deepEqual(chamadasPagina.slice(n), ['GET /api/importacao/resumo?categoria=celular', 'GET /api/importacao/lotes/resumo'])
    assert.equal(estado.lotes.find((l) => l.id === 'ag299').fechamento, HOJE)
    n = chamadasPagina.length
    estado.aoMudarFechamento({ ...estado.lotes.find((l) => l.id === 'ag299'), fechamento: null, is_aberto: true })
    await tick()
    assert.deepEqual(chamadasPagina.slice(n), [
      'GET /api/importacao/resumo?categoria=celular', 'GET /api/importacao/lotes/resumo', 'GET /api/importacao/products?categoria=celular',
    ], 'reabriu: os produtos também')
    assert.equal(estado.lotes.find((l) => l.id === 'ag299').fechamento, null)
    estado.aoMudarFechamento({ ...estado.lotes.find((l) => l.id === 'ag299'), fechamento: HOJE, is_aberto: false })
    await tick()
    // Erro: no aviso do alto.
    estado.aoErroLote('Falha ao salvar lote: erro')
    assert.equal(estado.errorText, 'Falha ao salvar lote: erro')
    estado.errorText = null
    // M-740: a setinha do destino saiu; não há mais o que esperar antes de fechar.
    assert.equal(estado.drenarDestinos, undefined)
    assert.equal(estado.pendingItemTargetPatches, undefined)
    // Excluído: sai da lista, o painel fecha e os produtos são relidos; 02/12/2026: e o número da
    // aba Lote (o resumo dos lotes) muda na hora.
    n = chamadasPagina.length
    estado.aoExcluirLote({ id: 'ag299' })
    await tick()
    assert.equal(estado.painelLoteId, null)
    assert.ok(!estado.lotes.some((l) => l.id === 'ag299'))
    assert.deepEqual(chamadasPagina.slice(n), ['GET /api/importacao/products?categoria=celular', 'GET /api/importacao/lotes/resumo'])
    doc = await deNovo()
    assert.equal(doc.querySelector('[data-painel-lote]'), null)
    // Outro lote (AG300): 1 produto, 5 peças.
    estado.alternarPainelLote(estado.lotes.find((l) => l.id === 'ag300'))
    await deNovo()
    assert.deepEqual([recebido.at(-1).lote.id, recebido.at(-1).produtos, recebido.at(-1).pecas], ['ag300', 1, 5])
    // A gravação do painel no ar (pelo api da página) segura a releitura automática.
    pend['PATCH /api/importacao/lotes/ag300'] = segura()
    const gravando = recebido.at(-1).api('/api/importacao/lotes/ag300', { method: 'PATCH', body: {} })
    estado.fecharPainelLote()
    assert.equal(estado.gravacaoPendente(), true)
    pend['PATCH /api/importacao/lotes/ag300'].soltar()
    await gravando
    assert.equal(estado.gravacaoPendente(), false)
  }

  if (pai) pai.desmontar()
  console.log('importacao-m275: regras, abre/fecha/troca, linhas, 3 departamentos, saldo, grava campo a campo, datas, Fechar/Reabrir, pendente, fila, Excluir, PDF (com e sem arquivo, inserir, trocar, apagar, erro, arrastar), pagamento, só ver e a página ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
