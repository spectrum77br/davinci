// Run from apps/web: node tests/importacao-tag-lote-m680.cjs
// M-680 (09/12/2026) — pedido do dono: "Coloque dentro do lote para qual estoque (tag) será direcionado
// os produtos. Não haverá mais opção de escolha individual para qual lote vai o produto." O servidor é o
// da M-679 (tag em todo lote, tags_envio no GET /api/importacao/config, PATCH {tag}, recusa tag_vazia ao
// fechar sem Tag e a entrada de estoque em todo departamento); aqui ele é de mentira, com essas regras.
// Duas partes:
//  1. a aba Lote (components/ImportacaoLotes.vue) montada DE VERDADE no jsdom, com o painel do lote
//     (ImportacaoLotePainel.vue) e as janelas de verdade:
//     - a coluna "Tag" depois de "Adicional" ("—" ou a tag), no Layout (guardada neste navegador) e no
//       Excel;
//     - o painel: a linha "Tag" depois de "Adicional", com "—" e as tags do config (GET /config lido ao
//       abrir); escolher .ci manda PATCH {tag: ".ci"}; falhou, o menu volta à Tag gravada; lote fechado,
//       com item lançado (bling_stock_sent > 0) ou quem só vê: só o texto;
//     - fechar (o botão ou a data digitada) com Tag null: a frase, sem a pergunta nem PATCH {fechamento},
//       a data volta; Tag escolhida e ainda gravando conta; Tag .pi: a pergunta e o PATCH {fechamento};
//       a recusa do servidor mostra o detail.message (senão "Falha ao fechar lote: " e o código);
//     - Entrada de estoque em todo departamento: EL02 (Eletro, fechado, 2 de 2) "2 produtos lançados";
//       fechar o EL05 (Eletro) pelo painel liga a vigia, que relê GET /lotes?categoria=eletro e, com
//       sent 2, avisa "Lote EL05: entrada de estoque lançada ✓";
//  2. a página (pages/importacao.vue) montada no jsdom: a grade do Celular com quantidade sem a setinha
//     de destino (nem quant-dest-overlay, nem sku-variants, nem quant-input-cel; a Quant grava como
//     antes); o painel recebe as tags_envio do config (e o PATCH do prazo sem elas não as apaga); na
//     grade Compras › Eletro, fechar o EL05 avisa o mesmo "Lote EL05: entrada de estoque lançada ✓".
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
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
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
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem({ onMounted: Vue.onMounted, localStorage }),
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
const espera = (ms) => new Promise((r) => setTimeout(r, ms))
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await espera(0) } }
const copia = (x) => JSON.parse(JSON.stringify(x))
const segura = () => {
  let soltar
  const promessa = new Promise((r) => { soltar = r })
  return { promessa, soltar }
}

// As tags de Cadastros › Tag de envio (tags_envio do GET /api/importacao/config).
const TAGS = ['.cd', '.ci', '.dv', '.pi', '.sp']
const SEM_TAG = 'Escolha a Tag do lote antes de fechar.'
const PERGUNTA_FECHAR = (nome) => `Fechar o lote ${nome} hoje? Isso cria um lançamento no Resumo.`

;(async () => {
  // ═══════════════════════════════════════════════════════════════ fonte
  {
    const pagina = parse(ler('../pages/importacao.vue')).descriptor
    const TPL = semComentario(pagina.template.content)
    const SCRIPT = semComentario(pagina.scriptSetup.content)
    const ESTILO = semComentario(pagina.styles.map((s) => s.content).join('\n'))
    assert.doesNotMatch(TPL + SCRIPT + ESTILO, /quant-dest-overlay|quant-input-cel/, 'a setinha do destino e o recuo dela saíram')
    assert.doesNotMatch(SCRIPT, /sku-variants|bling_stock_target_sku|setLoteItemTargetSku|loadSkuVariants|pendingItemTargetPatches|drenarDestinos/,
      'sem a leitura das variantes, a gravação do destino e a espera dela')
    assert.doesNotMatch(TPL, /antes-de-fechar/, 'o painel sem a espera das setinhas')
    assert.match(TPL, /:tags-envio="tagsEnvio"/, 'o painel recebe as tags_envio do config')
    const painel = semComentario(parse(ler('../components/ImportacaoLotePainel.vue')).descriptor.scriptSetup.content)
    assert.doesNotMatch(painel, /antesDeFechar/, 'o painel sem o antesDeFechar')
    // Os quatro lugares que só valiam para Celular e Mala.
    const aba = semComentario(parse(ler('../components/ImportacaoLotes.vue')).descriptor.scriptSetup.content)
    for (const [nome, fonte] of [['página', SCRIPT], ['aba Lote', aba], ['painel', painel]]) {
      assert.doesNotMatch(fonte, /'celular' \|\| dep === 'mala'|dep === 'mala' \|\| dep === 'celular'/, `${nome}: sem o teste Celular/Mala`)
    }
    assert.doesNotMatch(painel, /\bentradaEstoque\(/, 'o painel não usa mais a regra da lib que filtra Celular e Mala')
    assert.match(SCRIPT, /if \(atualizado\.fechamento\) watchStockPush\(atualizado\.id, atualizado\.nome\)/, 'a página vigia ao fechar qualquer lote')
  }

  // ═══════════════════════════════════════════════════════════════ 1. a aba Lote e o painel
  function componenteDe(rel) {
    const file = path.resolve(__dirname, rel)
    const { descriptor, errors } = parse(fs.readFileSync(file, 'utf8'), { filename: file })
    assert.deepEqual(errors, [], `${rel}: parse`)
    const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
    const mod = { exports: {} }
    const requerer = (nome) => {
      if (nome === 'vue') return Vue
      if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
      if (nome === 'reka-ui') return REKA
      if (LIBS[nome]) return LIBS[nome]
      throw new Error(`import inesperado em ${rel}: ${nome}`)
    }
    new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
    return { C: mod.exports.default }
  }
  const ABA = componenteDe('../components/ImportacaoLotes.vue')
  const CAIXAS = componenteDe('../components/ImportacaoCaixas.vue')
  const PAINEL = componenteDe('../components/ImportacaoLotePainel.vue')
  const PDF = componenteDe('../components/ImportacaoLotePdf.vue')
  const PAGAMENTO = componenteDe('../components/ImportacaoLotePagamento.vue')

  const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }
  const LEITOR = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } }
  let auth = ADMIN
  let perguntas = []
  let respostas = []
  let avisos = []
  const chamadas = []
  const servidor = { lotes: [], segurar: {}, falhar: {} }
  const loteBase = (o) => ({
    categoria: 'celular', abertura: '2026-11-01', fechamento: null, realizado: '0.00', previsto: '0.00', previsto_manual: null,
    saldo: '0.00', prazo: null, transportadora: 'king', taxa: '5.6000', frete_pct: '0.1800', adicional: '12.00', tag: null,
    bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0, di_numero: null,
    tem_simulacao_pdf: false, tem_di_pdf: false, di_pagamento: null, centros_custo: [], produtos: 2, quantidade: 10,
    ...o, is_aberto: !o.fechamento,
  })
  const LOTES = () => [
    loteBase({ id: 'ag299', nome: 'AG299', centros_custo: ['Celular'] }),
    loteBase({ id: 'ag300', nome: 'AG300', centros_custo: ['Celular'], tag: '.pi' }),
    loteBase({ id: 'el02', categoria: 'eletro', nome: 'EL02', fechamento: '2026-11-02', centros_custo: ['Eletro'], tag: '.ci', bling_stock_total: 2, bling_stock_sent: 2 }),
    loteBase({ id: 'el05', categoria: 'eletro', nome: 'EL05', centros_custo: ['Eletro'] }),
    // Reaberto depois de lançar: com item lançado, a Tag não muda.
    loteBase({ id: 'ml25', categoria: 'mala', nome: 'ML25', centros_custo: ['Mala'], tag: '.ci', bling_stock_total: 3, bling_stock_sent: 3 }),
  ]
  const saida = (l) => {
    const { centros_custo, produtos, quantidade, ...resto } = copia(l)
    return resto
  }
  const recusa = (detail) => Object.assign(new Error('recusado'), { status: 400, data: { detail } })
  const apiFalsa = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body === undefined ? undefined : copia(opts.body)
    chamadas.push({ url, metodo, corpo })
    const chave = `${metodo} ${url}`
    if (servidor.segurar[chave]) await servidor.segurar[chave].promessa
    if (servidor.falhar[chave]) throw recusa(servidor.falhar[chave])
    assert.doesNotMatch(url, /categoria=lote/)
    if (url === '/api/importacao/lotes/resumo' && metodo === 'GET') {
      return { items: copia(servidor.lotes), totais: { lotes: servidor.lotes.length, previsto: '0', realizado: '0', saldo: '0', quantidade: 0 } }
    }
    const cfg = /^\/api\/importacao\/config\?categoria=(celular|eletro|mala)$/.exec(url)
    if (cfg && metodo === 'GET') return { categoria: cfg[1], tempo_reposicao: 30, tempo_estoque: 30, tags_envio: [...TAGS] }
    const dep = /^\/api\/importacao\/lotes\?categoria=(celular|eletro|mala)$/.exec(url)
    if (dep && metodo === 'GET') return servidor.lotes.filter((l) => l.categoria === dep[1]).map(saida)
    const m = /^\/api\/importacao\/lotes\/([^/?]+)$/.exec(url)
    assert.ok(m && metodo === 'PATCH', `rota inesperada: ${chave}`)
    const l = servidor.lotes.find((x) => x.id === m[1])
    assert.ok(l, `lote ${m[1]}`)
    // As regras da M-679.
    if ('tag' in corpo) {
      if (!TAGS.includes(corpo.tag)) throw recusa({ code: 'tag_invalida' })
      if (l.fechamento) throw recusa({ code: 'lote_fechado' })
      if ((l.bling_stock_sent ?? 0) > 0) throw recusa({ code: 'tag_com_item_lancado' })
      l.tag = corpo.tag
    }
    if ('fechamento' in corpo) {
      if (corpo.fechamento && !l.fechamento && !l.tag) throw recusa({ code: 'tag_vazia', message: SEM_TAG })
      l.fechamento = corpo.fechamento
      l.is_aberto = !corpo.fechamento
      // Fechou: a entrada de estoque começa (em todo departamento), um por produto do lote.
      if (corpo.fechamento) Object.assign(l, { bling_stock_total: l.produtos, bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0 })
    }
    return saida(l)
  }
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
  })

  let aberta = null
  const todosAvisosVue = []
  function montar({ comoQuem = ADMIN, lotes = LOTES() } = {}) {
    if (aberta) aberta.desmontar()
    for (const n of [...document.body.childNodes]) n.remove()
    auth = comoQuem
    servidor.lotes = copia(lotes)
    const abaRef = Vue.ref(null)
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const app = Vue.createApp({ setup: () => () => Vue.h(ABA.C, { ref: abaRef }) })
    app.component('ImportacaoCaixas', CAIXAS.C)
    app.component('ImportacaoLotePainel', PAINEL.C)
    app.component('ImportacaoLotePdf', PDF.C)
    app.component('ImportacaoLotePagamento', PAGAMENTO.C)
    app.config.warnHandler = (m) => todosAvisosVue.push(m)
    app.mount(raiz)
    aberta = { raiz, aba: abaRef, desmontar: () => { app.unmount(); raiz.remove(); aberta = null } }
    return aberta
  }
  const tabela = () => document.querySelector('table.tabela-lotes')
  const cabecalho = () => [...tabela().querySelectorAll('thead > tr > th')].map(texto)
  const linhaDe = (id) => tabela().querySelector(`tbody > tr[data-lote="${id}"]`)
  const celulaTag = (id) => texto(linhaDe(id).querySelector('[data-celula-tag]'))
  const acao = (nome, raiz = document) => raiz.querySelector(`[data-acao="${nome}"]`)
  const painel = () => document.querySelector('aside.painel-lote')
  const rotulos = () => [...painel().querySelectorAll('.painel-linha')].map((l) => texto(l.querySelector('.painel-rotulo')))
  const linha = (nome) => painel().querySelector(`[data-linha="${nome}"]`)
  const campo = (nome) => painel().querySelector(`[data-campo="${nome}"]`)
  const avisoAba = () => texto(document.querySelector('[data-aviso-lotes]'))
  const clicar = (el) => el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }))
  const digitar = (el, valor) => { el.value = valor; el.dispatchEvent(new window.Event('input', { bubbles: true })) }
  const escolher = (el, valor) => { el.value = valor; el.dispatchEvent(new window.Event('change', { bubbles: true })) }
  const sairDoCampo = (el) => el.dispatchEvent(new window.FocusEvent('blur'))
  const abrir = async (id) => { clicar(linhaDe(id).querySelector('button.lote-link')); await tick() }
  const fecharAviso = async () => { const x = acao('fechar-aviso-lotes'); if (x) { clicar(x); await tick() } }
  const patches = (desde) => chamadas.slice(desde).filter((c) => c.metodo === 'PATCH').map((c) => [c.url.split('/').pop(), c.corpo])
  const opcoes = (sel) => [...sel.options].map((o) => texto(o))
  // As linhas que o Excel recebe (a planilha de verdade é feita da mesma lista).
  const excel = () => {
    const { gerarXlsx } = PLANILHA
    const clickOriginal = window.HTMLAnchorElement.prototype.click
    let linhasDele
    PLANILHA.gerarXlsx = (ls) => { linhasDele = ls; return '' }
    window.HTMLAnchorElement.prototype.click = () => {}
    const criar = URL.createObjectURL
    URL.createObjectURL = () => 'blob:m680'
    try { clicar(acao('excel-lotes')) } finally {
      PLANILHA.gerarXlsx = gerarXlsx
      window.HTMLAnchorElement.prototype.click = clickOriginal
      URL.createObjectURL = criar
    }
    return linhasDele
  }

  // ── a aba: a coluna Tag depois de Adicional; Layout (guardado) e Excel ──
  {
    localStorage.clear()
    montar()
    await tick()
    const ROTULOS = A.COLUNAS_LOTE.map((c) => c.rotulo)
    const ROTULOS_ABA = [...ROTULOS.slice(0, ROTULOS.indexOf('Adicional') + 1), 'Tag', ...ROTULOS.slice(ROTULOS.indexOf('Adicional') + 1)]
    assert.deepEqual(cabecalho(), ROTULOS_ABA, 'Tag logo depois de Adicional')
    assert.equal(tabela().querySelector('thead th[data-coluna="tag"]').style.width, '56px', 'com largura')
    assert.deepEqual(['ag299', 'ag300', 'el02', 'el05', 'ml25'].map(celulaTag), ['—', '.pi', '.ci', '—', '.ci'], '"—" ou a tag')
    const iTag = cabecalho().indexOf('Tag')
    assert.equal(texto(tabela().querySelector('tfoot [data-total="tag"]')), '', 'sem total')
    assert.equal(texto(linhaDe('ag300').children[iTag]), '.pi', 'a célula embaixo do título')
    // Layout: a caixinha "Tag" depois de "Adicional"; desmarcada, some e fica guardada neste navegador.
    const menu = document.querySelector('[data-menu-layout-lotes]')
    assert.deepEqual([...menu.querySelectorAll('label')].map(texto), ROTULOS_ABA.slice(1), 'no Layout, na ordem da tela')
    document.querySelector('[data-campo="layout-lotes-tag"]').click()
    await tick()
    assert.ok(!cabecalho().includes('Tag'), 'desmarcada, a coluna sai')
    assert.equal(linhaDe('ag300').querySelector('[data-celula-tag]'), null)
    assert.equal(localStorage.getItem('importacao.lotes.colunasOcultas'), 'tag', 'fica neste navegador')
    montar()
    await tick()
    assert.ok(!cabecalho().includes('Tag'), 'relida a página, continua escondida')
    assert.equal(document.querySelector('[data-campo="layout-lotes-tag"]').checked, false)
    // Excel sem a Tag (escondida) e com ela (marcada): "—" ou a tag; no Total, vazio.
    assert.ok(!excel()[0].includes('Tag'), 'Excel: só as colunas à vista')
    clicar(acao('layout-lotes-marcar-todas'))
    await tick()
    assert.deepEqual(cabecalho(), ROTULOS_ABA)
    const planilha = excel()
    assert.deepEqual(planilha[0], ROTULOS_ABA, 'Excel: a Tag depois de Adicional')
    const iEx = planilha[0].indexOf('Tag')
    assert.deepEqual(planilha.slice(1, -1).map((l) => [l[0], l[iEx]]), [['AG299', '—'], ['AG300', '.pi'], ['EL02', '.ci'], ['EL05', '—'], ['ML25', '.ci']])
    assert.deepEqual([planilha.at(-1)[0], planilha.at(-1)[iEx]], ['Total', ''])
    // O arquivo de verdade tem a coluna.
    const blobs = new Map()
    const criar = URL.createObjectURL
    const clickOriginal = window.HTMLAnchorElement.prototype.click
    const BlobJsdom = globalThis.Blob
    let href = null
    URL.createObjectURL = (b) => { blobs.set('blob:m680-arquivo', b); return 'blob:m680-arquivo' }
    URL.revokeObjectURL = () => {}
    window.HTMLAnchorElement.prototype.click = function () { href = this.getAttribute('href') }
    globalThis.Blob = BlobNode
    try { clicar(acao('excel-lotes')) } finally {
      globalThis.Blob = BlobJsdom
      URL.createObjectURL = criar
      window.HTMLAnchorElement.prototype.click = clickOriginal
    }
    const xml = Buffer.from(await blobs.get(href).arrayBuffer()).toString('utf8')
    assert.match(xml, /<t xml:space="preserve">Tag<\/t>/)
    assert.match(xml, /<t xml:space="preserve">\.pi<\/t>/)
    localStorage.clear()
  }

  // ── o painel: a linha Tag, "—" e as tags do config; escolher .ci; falhou, volta ──
  {
    montar()
    await tick()
    let n = chamadas.length
    await abrir('ag299')
    assert.deepEqual(chamadas.slice(n).map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/config?categoria=celular'], 'as tags_envio do config, ao abrir')
    const rs = rotulos()
    assert.equal(rs[rs.indexOf('Adicional') + 1], 'Tag', 'Tag logo depois de Adicional')
    assert.deepEqual(rs.slice(-2), ['Adicional', 'Tag'])
    const menu = campo('tag')
    assert.equal(menu.tagName, 'SELECT', 'quem edita, lote aberto, nada lançado: o menu')
    assert.equal(menu.value, '', 'Tag null')
    assert.deepEqual(opcoes(menu), ['—', ...TAGS], '"—" e as tags do config')
    assert.equal(texto(menu.selectedOptions[0]), '—')
    // Outro lote: o config não é lido de novo.
    n = chamadas.length
    await abrir('el05')
    await abrir('ag299')
    assert.ok(!chamadas.slice(n).some((c) => c.url.startsWith('/api/importacao/config')), 'lido uma vez')

    // Escolher .ci: PATCH {tag: ".ci"}, pela fila; a linha da aba e o menu mostram .ci (sem o "—").
    n = chamadas.length
    escolher(campo('tag'), '.ci')
    await tick()
    assert.deepEqual(patches(n), [['ag299', { tag: '.ci' }]])
    assert.equal(celulaTag('ag299'), '.ci')
    assert.equal(campo('tag').value, '.ci')
    assert.deepEqual(opcoes(campo('tag')), TAGS, 'escolhida, sem o "—"')
    // Falhou: o menu volta à Tag gravada e o aviso diz por quê.
    servidor.falhar['PATCH /api/importacao/lotes/ag299'] = { code: 'tag_invalida' }
    n = chamadas.length
    escolher(campo('tag'), '.sp')
    await tick()
    assert.deepEqual(patches(n), [['ag299', { tag: '.sp' }]])
    assert.equal(campo('tag').value, '.ci', 'voltou à Tag gravada')
    assert.equal(celulaTag('ag299'), '.ci')
    assert.equal(avisoAba(), 'Falha ao salvar lote: tag_invalida')
    delete servidor.falhar['PATCH /api/importacao/lotes/ag299']
    await fecharAviso()
    // A mesma Tag: nada.
    n = chamadas.length
    escolher(campo('tag'), '.ci')
    await tick()
    assert.deepEqual(patches(n), [], 'a mesma Tag não grava')
  }

  // ── fechar sem Tag (botão e data digitada): a frase, sem pergunta nem PATCH {fechamento} ──
  {
    montar()
    await tick()
    await abrir('el05')
    assert.equal(campo('tag').value, '')
    let n = chamadas.length
    perguntas = []
    clicar(acao('fechar-lote', painel()))
    await tick()
    assert.deepEqual(perguntas, [], 'sem a pergunta')
    assert.deepEqual(patches(n), [], 'sem PATCH {fechamento}')
    assert.equal(avisoAba(), SEM_TAG)
    assert.equal(campo('fechamento').value, '', 'a data fica vazia')
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Eletro · aberto')
    await fecharAviso()
    // A data digitada em Fechamento: o mesmo, e a data volta ao que estava.
    digitar(campo('fechamento'), '2026-12-05')
    sairDoCampo(campo('fechamento'))
    await tick()
    assert.deepEqual(perguntas, [])
    assert.deepEqual(patches(n), [])
    assert.equal(avisoAba(), SEM_TAG)
    assert.equal(campo('fechamento').value, '', 'a data volta ao que estava')
    assert.equal(celulaTag('el05'), '—')
    assert.equal(texto(linhaDe('el05').children[2]), 'Aberto')
    await fecharAviso()
  }

  // ── Tag escolhida e ainda gravando conta; fechar o EL05 (Eletro) liga a vigia; "2 produtos lançados" ──
  {
    const { aba } = montar()
    await tick()
    await abrir('el05')
    servidor.segurar['PATCH /api/importacao/lotes/el05'] = segura()
    let n = chamadas.length
    escolher(campo('tag'), '.ci')
    await tick()
    assert.equal(campo('tag').value, '.ci', 'gravando: o menu mostra a escolhida')
    perguntas = []
    respostas = [true]
    clicar(acao('fechar-lote', painel()))
    await tick()
    assert.deepEqual(perguntas, [PERGUNTA_FECHAR('EL05')], 'gravando conta como escolhida: a pergunta')
    servidor.segurar['PATCH /api/importacao/lotes/el05'].soltar()
    delete servidor.segurar['PATCH /api/importacao/lotes/el05']
    await tick()
    assert.deepEqual(patches(n), [['el05', { tag: '.ci' }], ['el05', { fechamento: HOJE }]], 'a Tag antes do fechamento (a fila)')
    assert.equal(document.querySelector('[data-aviso-lotes]'), null, 'sem aviso')
    assert.equal(texto(linhaDe('el05').children[2]), 'Fechado')
    assert.equal(celulaTag('el05'), '.ci')
    // Fechado: a Tag só texto; a entrada de estoque vigiada (Eletro também): "lançando 0 de 2".
    assert.equal(campo('tag'), null)
    assert.equal(texto(linha('tag').querySelector('[data-tag-texto]')), '.ci')
    assert.ok(linha('estoque'), 'a linha Entrada de estoque também no Eletro (vigiado)')
    assert.equal(texto(linha('estoque').querySelector('.painel-texto')), 'lançando 0 de 2', 'a vigia ligada no Eletro')
    // A vigia relê GET /lotes?categoria=eletro; com sent 2, o aviso do fim.
    const el05 = servidor.lotes.find((l) => l.id === 'el05')
    Object.assign(el05, { bling_stock_sent: 1 })
    avisos = []
    n = chamadas.length
    await aba.value.passoVigia()
    await tick()
    assert.deepEqual(chamadas.slice(n).map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/lotes?categoria=eletro'], 'a vigia: o departamento do lote')
    assert.equal(texto(linha('estoque').querySelector('.painel-texto')), 'lançando 1 de 2')
    assert.deepEqual(avisos, [])
    Object.assign(el05, { bling_stock_sent: 2 })
    await aba.value.passoVigia()
    await tick()
    assert.equal(texto(linha('estoque').querySelector('.painel-texto')), '2 produtos lançados')
    assert.deepEqual(avisos, [['success', 'Lote EL05: entrada de estoque lançada ✓', '2 itens enviados.']])
    n = chamadas.length
    await aba.value.passoVigia()
    assert.equal(chamadas.length, n, 'parou: nada mais lido')

    // EL02 (Eletro, fechado, 2 de 2, sem vigia): "2 produtos lançados".
    await abrir('el02')
    assert.ok(linha('estoque'), 'Eletro fechado com itens lançados: a linha Entrada de estoque')
    assert.equal(texto(linha('estoque').querySelector('.painel-texto')), '2 produtos lançados')
    assert.equal(linha('estoque').querySelector('.painel-texto').title, '2 enviados, 0 pulados, 0 erros')
  }

  // ── Tag .pi: a pergunta e o PATCH {fechamento}; a recusa do servidor (message ou código) ──
  {
    montar()
    await tick()
    await abrir('ag300')
    assert.equal(campo('tag').value, '.pi')
    // Recusa com message (tag_vazia): a frase do servidor; o lote fica aberto.
    servidor.falhar['PATCH /api/importacao/lotes/ag300'] = { code: 'tag_vazia', message: SEM_TAG }
    let n = chamadas.length
    perguntas = []
    respostas = [true]
    clicar(acao('fechar-lote', painel()))
    await tick()
    assert.deepEqual(perguntas, [PERGUNTA_FECHAR('AG300')])
    assert.deepEqual(patches(n), [['ag300', { fechamento: HOJE }]])
    assert.equal(avisoAba(), SEM_TAG, 'detail.message')
    assert.equal(campo('fechamento').value, '')
    assert.equal(texto(linhaDe('ag300').children[2]), 'Aberto')
    await fecharAviso()
    // Recusa só com o código: "Falha ao fechar lote: " e o código (como antes).
    servidor.falhar['PATCH /api/importacao/lotes/ag300'] = { code: 'lote_x' }
    respostas = [true]
    clicar(acao('fechar-lote', painel()))
    await tick()
    assert.equal(avisoAba(), 'Falha ao fechar lote: lote_x')
    delete servidor.falhar['PATCH /api/importacao/lotes/ag300']
    await fecharAviso()
    // Aceito: a pergunta e o PATCH {fechamento}.
    n = chamadas.length
    perguntas = []
    respostas = [true]
    clicar(acao('fechar-lote', painel()))
    await tick()
    assert.deepEqual(perguntas, [PERGUNTA_FECHAR('AG300')])
    assert.deepEqual(patches(n), [['ag300', { fechamento: HOJE }]])
    assert.equal(document.querySelector('[data-aviso-lotes]'), null)
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Celular · fechado')
    // Cancelou a pergunta (outro lote com Tag): nada.
    await abrir('ag299')
    escolher(campo('tag'), '.dv')
    await tick()
    n = chamadas.length
    perguntas = []
    respostas = [false]
    clicar(acao('fechar-lote', painel()))
    await tick()
    assert.deepEqual(perguntas, [PERGUNTA_FECHAR('AG299')])
    assert.deepEqual(patches(n), [], 'cancelou: nada')
  }

  // ── só texto: lote fechado, com item lançado (bling_stock_sent > 0) e quem só vê ──
  {
    montar()
    await tick()
    await abrir('el02')
    assert.equal(campo('tag'), null, 'fechado: sem o menu')
    assert.equal(texto(linha('tag').querySelector('[data-tag-texto]')), '.ci')
    await abrir('ml25')
    assert.equal(texto(painel().querySelector('[data-sub-painel]')), 'Mala · aberto')
    assert.equal(campo('tag'), null, 'com item lançado: sem o menu')
    assert.equal(texto(linha('tag').querySelector('[data-tag-texto]')), '.ci')
    montar({ comoQuem: LEITOR })
    await tick()
    await abrir('ag299')
    assert.equal(campo('tag'), null, 'quem só vê: sem o menu')
    assert.equal(texto(linha('tag').querySelector('[data-tag-texto]')), '—', 'Tag null: "—"')
    await abrir('ag300')
    assert.equal(texto(linha('tag').querySelector('[data-tag-texto]')), '.pi')
    aberta.desmontar()
  }
  assert.deepEqual(todosAvisosVue, [], 'nenhum aviso do Vue')

  // ═══════════════════════════════════════════════════════════════ 2. a página
  {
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
      // No navegador (a vigia da entrada de estoque só roda nele).
      return { codigo: transpile(script.content).replace(/import\.meta\.client/g, 'true'), render: render.render }
    }
    const PAGINA = sfc('../pages/importacao.vue', 'importacao')
    const CAIXAS_P = sfc('../components/ImportacaoCaixas.vue', 'caixas')
    const produto = (id, o = {}) => ({
      id, sku: id, modelo_bling: id, custo_bling: '630.00', estoque_bling: 7, vendas_30d: 3, estoque_partes: null, cor: null,
      lote_quantidades: {}, lote_valores_usd: {}, lote_custos_manuais: {}, lote_target_skus: {}, lote_item_ids: {},
      valor_usd: null, frete_type: 'regular', codigo_estoque: id, nome_estoque: `Produto ${id}`, china: null, produto_modelo: null,
      produto_modelo_fabricante: null, centro_custo: null, ...o,
    })
    const lotePag = (id, nome, o = {}) => ({
      id, nome, abertura: '2026-11-30', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0, prazo: null,
      taxa: 5.6, frete_pct: 0.18, adicional: 12, tag: null, bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0,
      bling_stock_errors: 0, ...o, is_aberto: !o.fechamento,
    })
    const montadas = []
    async function abrirPagina(cat, { semTagsNoPatch = false } = {}) {
      for (const a of montadas.splice(0)) a.unmount()
      document.body.innerHTML = ''
      localStorage.clear()
      const srv = {
        celular: {
          lotes: [lotePag('ag299', 'AG299', { categoria: 'celular' })],
          // O caso da setinha: quantidade no lote e o id do item (antes, a setinha aparecia).
          produtos: [produto('dg053.ci', { lote_quantidades: { ag299: 93 }, lote_item_ids: { ag299: 'i-dg053' }, lote_target_skus: { ag299: 'dg053.sp' } })],
        },
        eletro: {
          lotes: [lotePag('el05', 'EL05', { categoria: 'eletro', tag: '.ci' })],
          produtos: [produto('uaf001', { custo_bling: '120.00', lote_quantidades: { el05: 5 }, lote_item_ids: { el05: 'i-uaf001' } })],
        },
      }
      const lidas = []
      const gravacoes = []
      const toasts = []
      const api = async (url, opts = {}) => {
        const metodo = opts.method || 'GET'
        const [rota, qs] = url.split('?')
        const dep = new URLSearchParams(qs).get('categoria') || cat
        if (metodo !== 'GET') {
          gravacoes.push({ rota: `${metodo} ${rota}`, body: copia(opts.body) })
          if (rota === '/api/importacao/config') return { categoria: dep, tempo_reposicao: 45, tempo_estoque: 30, ...(semTagsNoPatch ? {} : { tags_envio: [...TAGS] }) }
          if (/^\/api\/importacao\/lotes\/[^/]+\/items$/.test(rota)) return { ok: true, item_id: 'i-novo', quantidade: opts.body.quantidade }
          return { ok: true }
        }
        lidas.push(url)
        assert.doesNotMatch(rota, /sku-variants/, 'a grade não lê as variantes')
        if (rota === '/api/importacao/config') return { categoria: dep, tempo_reposicao: 30, tempo_estoque: 30, tags_envio: [...TAGS] }
        if (rota === '/api/importacao/products') return copia(srv[dep].produtos)
        if (rota === '/api/importacao/lotes') return copia(srv[dep].lotes)
        if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
        if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
        if (rota === '/api/importacao/categoria-counts') return { celular: 1, eletro: 1, mala: 0 }
        if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 2 } }
        if (rota === '/api/importacao/cotacao/params') return { categoria: dep, taxa_cambio: 5.7, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
        if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
        throw new Error(`rota inesperada: ${metodo} ${url}`)
      }
      const REKA_P = {
        PopoverRoot: passa, PopoverTrigger: passa,
        PopoverPortal: { setup: (_, { slots }) => () => Vue.h(Vue.Teleport, { to: 'body' }, slots.default?.()) },
        PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', { ...attrs }, slots.default?.()) },
      }
      const requerer = (nome) => nome === 'lucide-vue-next' ? new Proxy({}, { get: () => icone }) : nome === 'reka-ui' ? REKA_P : LIBS[nome] || require(nome)
      const auto = {
        definePageMeta: () => {},
        useApi: () => ({ api, url: (u) => u }),
        useAuthStore: () => ADMIN,
        useRoute: () => ({ query: { cat } }),
        useRouter: () => ({ replace: async () => {} }),
        useToasts: () => ({
          success: (t, x) => toasts.push(['success', t, x]),
          error: (t, x) => toasts.push(['error', t, x]),
          warning: (t, x) => toasts.push(['warning', t, x]),
          info: (t, x) => toasts.push(['info', t, x]),
        }),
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
      const recebido = []
      const raiz = document.createElement('main')
      document.body.appendChild(raiz)
      const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
      app.component('ImportacaoCaixas', carregar(CAIXAS_P))
      app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
      app.component('CertificacoesPainel', { render: () => null })
      app.component('ImportacaoLotes', { emits: ['total'], render: () => null })
      app.component('ImportacaoLotePainel', {
        props: ['lote', 'tagsEnvio'],
        setup(p) { recebido.push(p); return () => Vue.h('aside', { 'data-painel': p.lote.id }) },
      })
      const avisosVue = []
      app.config.warnHandler = (m) => avisosVue.push(m)
      app.mount(raiz)
      montadas.push(app)
      await tick()
      assert.equal(estado.categoria, cat)
      assert.equal(estado.errorText, null, `${cat}: abriu sem erro`)
      return { estado, srv, lidas, gravacoes, toasts, recebido, avisosVue, desmontar: () => { for (const a of montadas.splice(0)) a.unmount() } }
    }

    // ── Celular: a célula da Quant só com a quantidade; sem sku-variants; a Quant grava como antes ──
    {
      const { estado, lidas, gravacoes, recebido, avisosVue } = await abrirPagina('celular')
      const tr = document.querySelector('.estoque-grid tr[data-produto="dg053.ci"]')
      const quant = tr.querySelector('td.lote-quant-cell')
      assert.ok(quant, 'a célula da Quant do AG299')
      assert.equal(document.querySelector('.quant-dest-overlay'), null, 'sem a setinha do destino')
      assert.equal(quant.querySelector('select'), null)
      assert.deepEqual([...quant.querySelectorAll('input')].map((i) => [i.type, i.className, i.value]), [['number', 'cell-input', '93']], 'só a quantidade (sem quant-input-cel)')
      assert.ok(![...document.querySelectorAll('[title]')].some((e) => /^Destino:/.test(e.title)), 'sem a dica do destino')
      // Digitar igual a hoje: o PUT da quantidade, 0,4 s depois; nada de variantes nem de destino.
      const campo = quant.querySelector('input')
      campo.focus()
      campo.dispatchEvent(new window.FocusEvent('focus'))
      campo.value = '95'
      campo.dispatchEvent(new window.Event('input', { bubbles: true }))
      campo.blur()
      await espera(600)
      await tick()
      assert.deepEqual(gravacoes, [{ rota: 'PUT /api/importacao/lotes/ag299/items', body: { product_id: 'dg053.ci', quantidade: 95 } }])
      assert.ok(!lidas.some((u) => /sku-variants/.test(u)), 'nenhuma leitura de sku-variants')
      assert.ok(!gravacoes.some((g) => /lote_item/.test(g.rota) || 'bling_stock_target_sku' in (g.body || {})), 'nenhuma gravação do destino')
      // O painel recebe as tags_envio do config.
      estado.alternarPainelLote(estado.lotes.find((l) => l.id === 'ag299'))
      await tick()
      assert.ok(document.querySelector('aside[data-painel="ag299"]'))
      assert.deepEqual(recebido.at(-1).tagsEnvio, TAGS, 'as tags do config')
      assert.deepEqual(avisosVue, [])
    }
    // O PATCH do prazo (a resposta sem tags_envio) não apaga as tags do painel.
    {
      const { estado, recebido, gravacoes } = await abrirPagina('celular', { semTagsNoPatch: true })
      estado.config.tempo_reposicao = 45
      await estado.saveConfig('tempo_reposicao')
      assert.deepEqual(gravacoes.map((g) => g.rota), ['PATCH /api/importacao/config'])
      assert.equal(estado.config.tempo_reposicao, 45)
      assert.deepEqual(estado.tagsEnvio, TAGS, 'ficam as do GET')
      estado.alternarPainelLote(estado.lotes.find((l) => l.id === 'ag299'))
      await tick()
      assert.deepEqual(recebido.at(-1).tagsEnvio, TAGS)
    }

    // ── Compras › Eletro: fechar o EL05 liga a vigia; com sent 2, o mesmo aviso da aba Lote ──
    {
      const { estado, srv, lidas, toasts, desmontar } = await abrirPagina('eletro')
      const el05 = srv.eletro.lotes[0]
      Object.assign(el05, { fechamento: HOJE, is_aberto: false, bling_stock_total: 2, bling_stock_sent: 2 })
      const n = lidas.length
      estado.aoMudarFechamento({ ...estado.lotes.find((l) => l.id === 'el05'), fechamento: HOJE, is_aberto: false, bling_stock_total: 2 })
      await tick()
      assert.deepEqual(estado.stockWatchSet, { el05: true }, 'Eletro também é vigiado')
      await espera(2700)
      await tick()
      assert.ok(lidas.slice(n).includes('/api/importacao/lotes?categoria=eletro'), 'relê os lotes do Eletro')
      assert.deepEqual(toasts, [['success', 'Lote EL05: entrada de estoque lançada ✓', '2 itens enviados.']])
      assert.deepEqual(estado.stockWatchSet, {}, 'parou')
      desmontar()
    }
  }

  console.log('importacao-tag-lote-m680: Tag no painel (— e tags do config, PATCH {tag}, volta se falhar, só texto), fechar sem Tag (botão e data), Tag .pi fecha, recusa do servidor, coluna Tag na aba Lote (Layout e Excel), grade sem a setinha e sem sku-variants, entrada de estoque e vigia no Eletro (aba Lote e grade) ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
