// Run from apps/web: node tests/importacao-m754.cjs
// M-754 (Prévia 143, aprovada pelo dono com fotos, 11/12/2026) — Compras (tela): o campo Fornecedor
// no painel do lote e a seção Pagamento na janela Fechar lote. O servidor é o da M-753. Partes:
//  1. as regras soltas (lib/importacaoPagamento.ts): os textos do AG299 e do EL06, o que falta, o
//     corpo do envio, a prévia;
//  2. a lista do Fornecedor DE VERDADE (components/ImportacaoFornecedor.vue): vazio, abrir, buscar sem
//     acento, escolher, Esc, erro, lista vazia;
//  3. a janela DE VERDADE (components/ImportacaoFecharLote.vue) com uma API falsa: AG299 (Planilha de
//     frete; Contas à vista e em 3x), sem fornecedor, EL06 sem Valor realizado, a recusa do servidor,
//     o lote que já lançou as contas;
//  4. o painel DE VERDADE: a linha Fornecedor acima da DUIMP, escolher grava pelo PATCH, a recusa,
//     quem só vê;
//  e as fontes: sem "Bling" em texto de tela.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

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
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, (nome) => LIBS[nome] || require(nome))
  return mod.exports
}
LIBS['~/lib/categorias'] = lib('../lib/categorias.ts')
LIBS['~/lib/date'] = lib('../lib/date.ts')
LIBS['~/lib/number'] = lib('../lib/number.ts')
LIBS['~/lib/importacaoLote'] = lib('../lib/importacaoLote.ts')
const P = LIBS['~/lib/importacaoPagamento'] = lib('../lib/importacaoPagamento.ts')
LIBS['~/lib/importacaoFecharLote'] = lib('../lib/importacaoFecharLote.ts')

const icone = { render: () => Vue.h('i') }
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const espera = (ms) => new Promise((r) => setTimeout(r, ms))
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await espera(0) } }
// A prévia das contas espera 250 ms depois da última mudança.
const depoisDaPrevia = async () => { await espera(300); await tick() }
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
  return { C: mod.exports.default, descriptor, fonte: fs.readFileSync(file, 'utf8') }
}

// Os casos do pedido.
const KING = { id: 'f-king', nome: 'King Trading' }
const FORNECEDORES = [{ id: 'f-alfa', nome: 'Alfa Malas' }, KING, { id: 'f-sao', nome: 'São Jorge Importação' }, { id: 'f-zeta', nome: 'zeta importados' }]
const PAG_AG299 = {
  fornecedor_id: 'f-king', fornecedor: 'King Trading', frete_pct: '0.1800', tem_frete: true, transportadora: 'king',
  realizado: '59359.92', frete_usd: '1595.70', total_usd: '8865.00', centro_custo: 'Celular', observacao: 'Lote AG299',
  conta_lancada: false, pagamento_destino: null,
}
const PAG_EL06 = {
  fornecedor_id: null, fornecedor: null, frete_pct: null, tem_frete: false, transportadora: null, realizado: '0.00',
  frete_usd: null, total_usd: '0.00', centro_custo: 'Eletro', observacao: 'Lote EL06', conta_lancada: false, pagamento_destino: null,
}
const TEXTO_PLANILHA = 'O frete do lote, US$ 1.595,70 (18% de US$ 8.865,00), entra no Saldo a pagar da aba Frete, na transportadora king.'
const TEXTO_CONTAS = 'R$ 59.359,92 (Valor realizado) para o fornecedor, centro de custo Celular, observação "Lote AG299". O lote sai da aba Frete.'
const ESTADO = (o) => ({ fornecedor: KING, destino: null, modo: 'avista', vencimento: '2026-12-11', parcelas: '2', ...o })

;(async () => {
  // ═══════════════════════════════════════════════════════════════ 1. as regras
  {
    assert.equal(P.rotuloPagamento(PAG_AG299), 'Pagamento * — o lote tem Frete % (18%)')
    assert.equal(P.rotuloPagamento(PAG_EL06), 'Pagamento — o lote não tem Frete %: o fornecedor recebe ao finalizar a entrega')
    assert.equal(P.textoPlanilha(PAG_AG299), TEXTO_PLANILHA)
    assert.equal(P.textoPlanilha({ ...PAG_AG299, transportadora: '' }),
      'O frete do lote, US$ 1.595,70 (18% de US$ 8.865,00), entra no Saldo a pagar da aba Frete.')
    assert.equal(P.textoContas(PAG_AG299), TEXTO_CONTAS)
    assert.equal(P.textoContas({ ...PAG_EL06, realizado: '12345.6' }),
      'R$ 12.345,60 (Valor realizado) para o fornecedor, centro de custo Eletro, observação "Lote EL06".')
    assert.equal(P.avisoSemRealizado(PAG_EL06), 'Preencha o Valor realizado do lote antes de fechar. Hoje está vazio (R$ 0,00).')
    assert.equal(P.avisoSemRealizado({ realizado: null }), 'Preencha o Valor realizado do lote antes de fechar. Hoje está vazio (R$ 0,00).')
    assert.equal(P.semRealizado(PAG_EL06), true)
    assert.equal(P.semRealizado(PAG_AG299), false)
    assert.equal(P.textoParcela('—'), 'Só conta')
    assert.equal(P.textoParcela('1/3'), '1/3')
    assert.equal(P.textoReais('19786.64'), 'R$ 19.786,64')
    assert.equal(P.textoDataBr('2027-01-10'), '10/01/2027')
    assert.equal(P.TEXTO_JA_LANCADAS, 'As contas deste lote já foram lançadas na Contas › Pagar.')
    assert.equal(P.VAZIO_FORNECEDOR, 'Escolher fornecedor')
    assert.equal(P.DICA_FORNECEDOR, '(vem do campo Fornecedor do lote)')
    // A busca: sem acento e sem maiúscula.
    assert.deepEqual(P.filtrarFornecedores(FORNECEDORES, 'sao').map((f) => f.nome), ['São Jorge Importação'])
    assert.deepEqual(P.filtrarFornecedores(FORNECEDORES, 'IMPORT').map((f) => f.nome), ['São Jorge Importação', 'zeta importados'])
    assert.equal(P.filtrarFornecedores(FORNECEDORES, '  ').length, 4)

    // Quando abre: o Fornecedor do lote; com Frete %, nada escolhido; sem, a Contas; À vista no fechamento.
    assert.deepEqual(P.estadoInicial(PAG_AG299, '2026-12-11'), ESTADO())
    assert.deepEqual(P.estadoInicial(PAG_EL06, '2026-12-11'), ESTADO({ fornecedor: null, destino: 'contas' }))
    assert.equal(P.estadoInicial({ ...PAG_AG299, pagamento_destino: 'frete' }, '2026-12-11').destino, 'frete', 'reaberto: o de antes')

    // O que falta.
    assert.equal(P.faltaPagamento(PAG_AG299, ESTADO({ fornecedor: null })), 'Escolha o fornecedor do lote.')
    assert.equal(P.faltaPagamento(PAG_AG299, ESTADO()), 'Escolha o pagamento: Planilha de frete ou Contas › Pagar.')
    assert.equal(P.faltaPagamento(PAG_AG299, ESTADO({ destino: 'frete' })), '')
    assert.equal(P.faltaPagamento(PAG_AG299, ESTADO({ destino: 'contas' })), '')
    assert.equal(P.faltaPagamento(PAG_AG299, ESTADO({ destino: 'contas', vencimento: '' })), 'Informe o vencimento.')
    for (const n of ['1', '121', '', 'x', '2,5']) {
      assert.equal(P.faltaPagamento(PAG_AG299, ESTADO({ destino: 'contas', modo: 'parcelado', parcelas: n })), 'Parcelas: de 2 a 120.', n)
    }
    assert.equal(P.faltaPagamento(PAG_AG299, ESTADO({ destino: 'contas', modo: 'parcelado', parcelas: '120' })), '')
    assert.equal(P.faltaPagamento(PAG_EL06, ESTADO({ destino: 'contas' })), 'Preencha o Valor realizado do lote antes de fechar.')
    assert.equal(P.faltaPagamento({ ...PAG_EL06, conta_lancada: true }, ESTADO({ fornecedor: null })), '', 'já lançado: nada a pedir')
    assert.equal(P.faltaPagamento(null, ESTADO({ fornecedor: null })), '', 'sem a seção (servidor de antes): nada a pedir')

    // O corpo do envio.
    assert.deepEqual(P.corpoPagamento(PAG_AG299, ESTADO({ destino: 'frete' })), { fornecedor_id: 'f-king', destino: 'frete' })
    assert.deepEqual(P.corpoPagamento(PAG_AG299, ESTADO({ destino: 'contas' })),
      { fornecedor_id: 'f-king', destino: 'contas', prazo: { parcelas: 1, vencimento: '2026-12-11' } })
    assert.deepEqual(P.corpoPagamento(PAG_AG299, ESTADO({ destino: 'contas', modo: 'parcelado', parcelas: ' 3 ', vencimento: '2027-01-10' })),
      { fornecedor_id: 'f-king', destino: 'contas', prazo: { parcelas: 3, vencimento: '2027-01-10' } })
    assert.deepEqual(P.corpoPagamento(PAG_EL06, ESTADO({ fornecedor: { id: 'f-alfa', nome: 'Alfa' }, destino: null })),
      { fornecedor_id: 'f-alfa', destino: 'contas', prazo: { parcelas: 1, vencimento: '2026-12-11' } }, 'sem Frete %: sempre a Contas')
    assert.equal(P.corpoPagamento({ ...PAG_AG299, conta_lancada: true }, ESTADO()), undefined)
    // A prévia só quando dá.
    assert.equal(P.pedirPrevia(PAG_AG299, ESTADO({ destino: 'frete' })), null)
    assert.deepEqual(P.pedirPrevia(PAG_AG299, ESTADO({ destino: 'contas' })), { parcelas: 1, vencimento: '2026-12-11' })
    assert.equal(P.pedirPrevia(PAG_EL06, ESTADO({ destino: 'contas' })), null, 'sem realizado')
    assert.equal(P.pedirPrevia(PAG_AG299, ESTADO({ destino: 'contas', modo: 'parcelado', parcelas: '1' })), null)
    // A recusa: o texto do servidor (message ou mensagem).
    assert.equal(P.mensagemDoServidor({ data: { detail: { code: 'x', message: 'Texto' } } }, 'p'), 'Texto')
    assert.equal(P.mensagemDoServidor({ data: { detail: { code: 'x', mensagem: 'Outro' } } }, 'p'), 'Outro')
    assert.equal(P.mensagemDoServidor(new Error('rede'), 'padrão'), 'padrão')
    const literais = [...ler('../lib/importacaoPagamento.ts').matchAll(/(['`])((?:\\.|(?!\1).)*)\1/g)].map((m) => m[2])
    for (const t of literais) assert.doesNotMatch(t, /Bling/, `texto da lib: ${t}`)
  }

  // ═══════════════════════════════════════════════════════════════ a API falsa
  const FORN = componenteDe('../components/ImportacaoFornecedor.vue')
  const JANELA = componenteDe('../components/ImportacaoFecharLote.vue')
  const PAINEL = componenteDe('../components/ImportacaoLotePainel.vue')
  const servidor = { fornecedores: FORNECEDORES, erroLista: null, previa: {}, lotes: {}, recusa: null, recusaPatch: null, contasRecusa: null }
  const chamadas = []
  const parcelasDe = (valor, parcelas, venc) => {
    const total = Math.round(Number(valor) * 100)
    const cada = Math.floor(total / parcelas)
    const [a, m, d] = venc.split('-').map(Number)
    return Array.from({ length: parcelas }, (_, i) => {
      const mes = m - 1 + i
      const data = `${a + Math.floor(mes / 12)}-${String((mes % 12) + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`
      const centavos = i === parcelas - 1 ? total - cada * (parcelas - 1) : cada
      return { parcela: parcelas === 1 ? '—' : `${i + 1}/${parcelas}`, vencimento: data, valor: (centavos / 100).toFixed(2) }
    })
  }
  const apiFalsa = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body === undefined ? undefined : copia(opts.body)
    chamadas.push({ url, metodo, corpo })
    if (url === '/api/importacao/fornecedores' && metodo === 'GET') {
      if (servidor.erroLista) throw servidor.erroLista
      return copia(servidor.fornecedores)
    }
    const m = /^\/api\/importacao\/lotes\/([^/]+)(?:\/(.+))?$/.exec(url)
    assert.ok(m, `rota inesperada: ${metodo} ${url}`)
    const [, id, resto] = m
    if (resto === 'fechar' && metodo === 'GET') return copia(servidor.previa[id])
    if (resto === 'fechar/contas-previa' && metodo === 'POST') {
      if (servidor.contasRecusa) throw servidor.contasRecusa
      return parcelasDe(servidor.previa[id].pagamento.realizado, corpo.parcelas, corpo.vencimento)
    }
    if (resto === 'fechar' && metodo === 'POST') {
      if (servidor.recusa) throw Object.assign(new Error('recusa'), servidor.recusa)
      const l = servidor.lotes[id]
      Object.assign(l, { fechamento: corpo.fechamento, is_aberto: false })
      if (corpo.pagamento) Object.assign(l, { fornecedor_id: corpo.pagamento.fornecedor_id, pagamento_destino: corpo.pagamento.destino })
      return { ...copia(l), falhas: [] }
    }
    if (!resto && metodo === 'PATCH') {
      if (servidor.recusaPatch) throw Object.assign(new Error('recusa'), servidor.recusaPatch)
      const l = servidor.lotes[id]
      Object.assign(l, corpo)
      if ('fornecedor_id' in corpo) l.fornecedor = servidor.fornecedores.find((f) => f.id === corpo.fornecedor_id)?.nome ?? null
      return copia(l)
    }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  const auth = { isAdmin: true, user: { role: 'admin', permissions: {} } }
  Object.assign(globalThis, {
    useApi: () => ({ api: async () => { throw new Error('usa o api de quem abriu') }, url: (p) => `https://davinci.invalid${p}` }),
    useAuthStore: () => auth,
    useToasts: () => ({ success() {}, error() {}, warning() {}, info() {} }),
    confirm: () => true,
  })
  const acao = (nome, raiz = document) => raiz.querySelector(`[data-acao="${nome}"]`)
  const clicar = (el) => el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }))
  const digitar = async (el, valor) => {
    el.value = valor
    el.dispatchEvent(new window.Event('input', { bubbles: true }))
    await tick()
  }
  const limpar = () => { for (const n of [...document.body.childNodes]) n.remove() }

  // ═══════════════════════════════════════════════════════════════ 2. a lista do Fornecedor
  {
    limpar()
    chamadas.length = 0
    const escolhidos = []
    const valor = Vue.ref(null)
    const nome = Vue.ref(null)
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const avisos = []
    const app = Vue.createApp({ render: () => Vue.h(FORN.C, { valor: valor.value, nome: nome.value, api: apiFalsa, onEscolher: (f) => { escolhidos.push(f); valor.value = f.id; nome.value = f.nome } }) })
    app.config.warnHandler = (m) => { avisos.push(m) }
    app.mount(raiz)
    await tick()
    const botao = () => acao('abrir-fornecedores', raiz)
    const caixa = () => raiz.querySelector('[data-fornecedor-caixa]')
    const opcoes = () => [...raiz.querySelectorAll('[data-fornecedor]')].map(texto)
    assert.equal(texto(botao()), 'Escolher fornecedor')
    assert.equal(caixa(), null)
    assert.equal(chamadas.length, 0, 'a lista só é lida ao abrir')
    clicar(botao())
    await tick()
    assert.deepEqual(chamadas.map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/fornecedores'])
    assert.equal(raiz.querySelector('[data-campo="busca-fornecedor"]').getAttribute('placeholder'), 'Buscar fornecedor…')
    assert.deepEqual(opcoes(), ['Alfa Malas', 'King Trading', 'São Jorge Importação', 'zeta importados'])
    await digitar(raiz.querySelector('[data-campo="busca-fornecedor"]'), 'sao')
    assert.deepEqual(opcoes(), ['São Jorge Importação'], 'sem acento')
    await digitar(raiz.querySelector('[data-campo="busca-fornecedor"]'), 'xyz')
    assert.equal(texto(raiz.querySelector('[data-fornecedor-nenhum]')), 'Nenhum fornecedor com "xyz".')
    await digitar(raiz.querySelector('[data-campo="busca-fornecedor"]'), 'king')
    clicar(raiz.querySelector('[data-fornecedor="f-king"]'))
    await tick()
    assert.deepEqual(escolhidos, [KING])
    assert.equal(caixa(), null, 'escolheu: fecha')
    assert.equal(texto(botao()), 'King Trading')
    // Abrir de novo não lê de novo; Esc fecha sem escolher e sem chegar à janela de baixo.
    let escPassou = 0
    const vigia = (ev) => { if (ev.key === 'Escape') escPassou++ }
    window.addEventListener('keydown', vigia)
    clicar(botao())
    await tick()
    assert.equal(chamadas.length, 1)
    assert.equal(raiz.querySelector('[data-fornecedor="f-king"]').getAttribute('aria-selected'), 'true')
    raiz.querySelector('[data-campo="busca-fornecedor"]').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await tick()
    assert.equal(caixa(), null)
    assert.equal(escPassou, 0, 'o Esc da lista não fecha a janela')
    window.removeEventListener('keydown', vigia)
    // Enter escolhe o primeiro da busca.
    clicar(botao())
    await tick()
    await digitar(raiz.querySelector('[data-campo="busca-fornecedor"]'), 'zeta')
    raiz.querySelector('[data-campo="busca-fornecedor"]').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await tick()
    assert.deepEqual(escolhidos.at(-1), { id: 'f-zeta', nome: 'zeta importados' })
    // Enter numa opção (chegou nela pelo Tab) não escolhe o primeiro da busca: fica com o clique dela.
    clicar(botao())
    await tick()
    const naOpcao = raiz.querySelector('[data-fornecedor="f-sao"]')
    const enter = new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
    naOpcao.dispatchEvent(enter)
    await tick()
    assert.equal(enter.defaultPrevented, false, 'o Enter da opção segue para o botão dela')
    assert.ok(caixa(), 'nada escolhido pelo Enter da opção')
    assert.deepEqual(escolhidos.at(-1), { id: 'f-zeta', nome: 'zeta importados' })
    clicar(naOpcao)
    await tick()
    assert.deepEqual(escolhidos.at(-1), { id: 'f-sao', nome: 'São Jorge Importação' })
    // Clicar fora fecha.
    clicar(botao())
    await tick()
    document.body.dispatchEvent(new window.MouseEvent('mousedown', { bubbles: true }))
    await tick()
    assert.equal(caixa(), null)
    // A caixa fica presa à tela (não é cortada pela janela que rola): alinhada pela direita do
    // campo, com pelo menos 220px, embaixo dele; sem espaço embaixo, em cima.
    const lugar = (r) => { botao().getBoundingClientRect = () => ({ ...r, width: r.right - r.left, height: r.bottom - r.top, x: r.left, y: r.top }) }
    lugar({ left: 500, right: 600, top: 100, bottom: 124 })
    clicar(botao())
    await tick()
    assert.equal(caixa().style.left, '380px', 'presa pela direita: 600 − 220')
    assert.equal(caixa().style.width, '220px')
    assert.equal(caixa().style.top, '128px')
    assert.equal(caixa().style.bottom, '')
    assert.match(FORN.descriptor.styles.map((s) => s.content).join('\n'), /\.forn-caixa \{\s*position: fixed;/)
    // Rolar a lista de dentro não fecha; rolar o resto da tela fecha.
    raiz.querySelector('.forn-opcoes').dispatchEvent(new window.Event('scroll'))
    await tick()
    assert.ok(caixa(), 'rolar a lista não fecha')
    document.dispatchEvent(new window.Event('scroll'))
    await tick()
    assert.equal(caixa(), null, 'rolar a janela fecha')
    lugar({ left: 100, right: 500, top: window.innerHeight - 60, bottom: window.innerHeight - 36 })
    clicar(botao())
    await tick()
    assert.equal(caixa().style.top, '', 'sem espaço embaixo: abre para cima')
    assert.equal(caixa().style.bottom, '64px')
    assert.equal(caixa().style.width, '400px', 'o campo é mais largo que 220px: a largura dele')
    // Mudar o tamanho da janela (no tablet, o teclado que abre) só reposiciona.
    lugar({ left: 100, right: 500, top: 100, bottom: 124 })
    window.dispatchEvent(new window.Event('resize'))
    await tick()
    assert.ok(caixa(), 'mudar o tamanho da janela não fecha')
    assert.equal(caixa().style.top, '128px')
    assert.equal(caixa().style.bottom, '')
    document.body.dispatchEvent(new window.MouseEvent('mousedown', { bubbles: true }))
    await tick()
    assert.equal(caixa(), null)
    assert.deepEqual(avisos, [])
    app.unmount()

    // Erro ao ler e lista vazia.
    for (const [erro, lista, esperado, sel] of [
      [Object.assign(new Error('403'), { status: 403, data: { detail: { code: 'forbidden' } } }), FORNECEDORES, 'Não foi possível ler os fornecedores. Tente de novo.', '[data-fornecedor-erro]'],
      [null, [], 'Nenhum fornecedor cadastrado. Cadastre em Cadastros › Financeiro › Fornecedor.', '[data-fornecedor-vazio]'],
    ]) {
      servidor.erroLista = erro
      servidor.fornecedores = lista
      const r2 = document.createElement('div')
      document.body.appendChild(r2)
      const a2 = Vue.createApp({ render: () => Vue.h(FORN.C, { valor: null, nome: null, api: apiFalsa }) })
      a2.mount(r2)
      await tick()
      clicar(acao('abrir-fornecedores', r2))
      await tick()
      assert.equal(texto(r2.querySelector(sel)), esperado)
      a2.unmount()
    }
    servidor.erroLista = null
    servidor.fornecedores = FORNECEDORES
  }

  // ═══════════════════════════════════════════════════════════════ 3. a janela
  const janela = () => document.querySelector('[data-janela-fechar]')
  const confirmar = () => acao('confirmar-fechar', janela())
  const secao = () => janela().querySelector('[data-pagamento]')
  const falta = () => texto(janela().querySelector('[data-falta-pagamento]'))
  const linhasContas = () => [...janela().querySelectorAll('[data-contas-previstas] tbody tr')].map((tr) => [...tr.children].map(texto).join(' · '))
  const marcarCaixa = async (a) => {
    const c = janela().querySelector(`input[data-armazem="${a}"]`)
    c.checked = true
    c.dispatchEvent(new window.Event('change', { bubbles: true }))
    await tick()
  }
  const radio = async (d) => {
    const r = janela().querySelector(`input[data-destino="${d}"]`)
    r.checked = true
    r.dispatchEvent(new window.Event('change', { bubbles: true }))
    await tick()
  }
  const ITENS = [
    { item_id: 'i87', descricao: 'Uranyx A17 Pro Max', cor: 'Preto', codigo: 'dg087', quantidade: 40 },
    { item_id: 'i101', descricao: 'Uranyx B10', cor: 'Azul', codigo: 'dg101', quantidade: 25 },
  ]
  const loteDe = (o) => ({
    abertura: '2026-11-26', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0, prazo: null, is_aberto: true,
    transportadora: null, taxa: null, frete_pct: null, adicional: null, bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0,
    bling_stock_errors: 0, di_numero: null, tem_simulacao_pdf: false, tem_di_pdf: false, di_pagamento: null, fornecedor_id: null,
    fornecedor: null, pagamento_destino: null, ...o,
  })
  let montada = null
  async function abrirJanela({ lote, pagamento, itens = ITENS, iso = '2026-12-11' }) {
    if (montada) montada.desmontar()
    limpar()
    servidor.lotes = { [lote.id]: copia(lote) }
    servidor.previa = { [lote.id]: { armazens: ['.cd', '.ci', '.pi', '.sp'], itens, lancadas: [], lancados_antes: 0, pagamento } }
    servidor.recusa = null
    servidor.contasRecusa = null
    chamadas.length = 0
    const registro = { fechados: [], cancelou: 0 }
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const avisos = []
    const app = Vue.createApp({ render: () => Vue.h(JANELA.C, { lote, iso, api: apiFalsa, onCancelar: () => { registro.cancelou++ }, onFechado: (l) => { registro.fechados.push(l) } }) })
    app.component('ImportacaoFornecedor', FORN.C)
    app.config.warnHandler = (m) => { avisos.push(m) }
    app.mount(raiz)
    await tick()
    montada = { registro, avisos, desmontar: () => { app.unmount(); raiz.remove(); montada = null } }
    return montada
  }
  const AG299 = loteDe({ id: 'ag299', categoria: 'celular', nome: 'AG299', transportadora: 'king', frete_pct: '0.18', realizado: '59359.92', fornecedor_id: 'f-king', fornecedor: 'King Trading' })

  // ── AG299: a seção depois do "A entrada vai só…", Fornecedor do lote, as duas opções, nenhuma escolhida ──
  {
    const { registro, avisos } = await abrirJanela({ lote: AG299, pagamento: PAG_AG299 })
    const corpoTexto = texto(janela().querySelector('.janela-corpo'))
    assert.ok(corpoTexto.indexOf('A entrada vai só para o Estoque do DaVinci.') < corpoTexto.indexOf('Fornecedor *'), 'a seção vem depois do texto')
    assert.ok(secao().classList.contains('fechar-pagamento'), 'separada por uma linha')
    assert.equal(texto(secao().querySelector('[data-rotulo-fornecedor]')), 'Fornecedor * (vem do campo Fornecedor do lote)')
    assert.ok(secao().querySelector('[data-rotulo-fornecedor]').classList.contains('text-[10px]'))
    assert.equal(texto(secao().querySelector('[data-fornecedor-nome]')), 'King Trading', 'já preenchido com o do lote')
    assert.ok(acao('abrir-fornecedores', secao()).classList.contains('h-8'))
    assert.equal(texto(secao().querySelector('[data-rotulo-pagamento]')), 'Pagamento * — o lote tem Frete % (18%)')
    assert.equal(texto(secao().querySelector('[data-texto-planilha]')), TEXTO_PLANILHA)
    assert.equal(texto(secao().querySelector('[data-opcao="frete"] .font-semibold')), 'Planilha de frete')
    assert.equal(texto(secao().querySelector('[data-titulo-contas]')), 'Contas › Pagar')
    assert.equal(texto(secao().querySelector('[data-texto-contas]')), TEXTO_CONTAS)
    assert.equal(secao().querySelector('[data-prazo]'), null, 'nenhuma escolhida: sem o prazo')
    await marcarCaixa('.sp')
    assert.equal(confirmar().disabled, true, 'com Frete %, sem escolher o destino: desligado')
    assert.equal(falta(), 'Escolha o pagamento: Planilha de frete ou Contas › Pagar.')
    assert.deepEqual(chamadas.map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/lotes/ag299/fechar'])

    // Planilha de frete: liga; envia {fornecedor_id, destino: 'frete'}; nada de prévia de contas.
    await radio('frete')
    assert.ok(secao().querySelector('[data-opcao="frete"]').classList.contains('fechar-opcao-marcada'))
    assert.equal(secao().querySelector('[data-prazo]'), null)
    assert.equal(janela().querySelector('[data-falta-pagamento]'), null)
    assert.equal(confirmar().disabled, false)
    assert.equal(texto(confirmar()), 'Fechar lote e lançar 65 peças')
    clicar(confirmar())
    await tick()
    assert.deepEqual(chamadas.at(-1), {
      url: '/api/importacao/lotes/ag299/fechar',
      metodo: 'POST',
      corpo: {
        fechamento: '2026-12-11',
        divisao: [{ item_id: 'i87', armazem: '.sp', quantidade: 40 }, { item_id: 'i101', armazem: '.sp', quantidade: 25 }],
        pagamento: { fornecedor_id: 'f-king', destino: 'frete' },
      },
    })
    assert.equal(registro.fechados.length, 1)
    assert.equal(chamadas.filter((c) => c.url.endsWith('contas-previa')).length, 0)
    assert.deepEqual(avisos, [], 'sem aviso do Vue')
  }

  // ── AG299 na Contas: À vista (amarelo), vencimento no fechamento, "Só conta"; depois 3x a partir de 10/01/2027 ──
  {
    const { registro } = await abrirJanela({ lote: AG299, pagamento: PAG_AG299 })
    await marcarCaixa('.sp')
    await radio('contas')
    const prazo = () => secao().querySelector('[data-prazo]')
    assert.ok(prazo(), 'a caixa cinza do prazo, dentro da opção')
    assert.ok(secao().querySelector('[data-opcao="contas"]').contains(prazo()))
    assert.match(texto(prazo()), /^Prazo de pagamento \*/)
    const avista = () => prazo().querySelector('[data-prazo-modo="avista"]')
    const parcelado = () => prazo().querySelector('[data-prazo-modo="parcelado"]')
    assert.deepEqual([texto(avista()), texto(parcelado())], ['À vista (uma conta)', 'Parcelado (mensal)'])
    assert.ok(avista().classList.contains('bg-primary'), 'o escolhido fica amarelo')
    assert.ok(!parcelado().classList.contains('bg-primary'))
    const venc = () => prazo().querySelector('[data-campo="vencimento"]')
    assert.equal(venc().value, '2026-12-11', 'o vencimento começa na data do fechamento')
    assert.equal(texto(venc().previousElementSibling), 'Vencimento *')
    assert.ok(venc().classList.contains('h-8') && venc().classList.contains('rounded') && venc().classList.contains('border'))
    await depoisDaPrevia()
    assert.deepEqual(chamadas.filter((c) => c.url.endsWith('contas-previa')).map((c) => c.corpo), [{ parcelas: 1, vencimento: '2026-12-11' }])
    assert.match(texto(prazo()), /Contas que serão lançadas:/)
    assert.deepEqual(linhasContas(), ['Só conta · 11/12/2026 · R$ 59.359,92'])
    assert.equal(confirmar().disabled, false)

    // Parcelado: "Parcelas *" e "1º vencimento *"; 3x a partir de 10/01/2027.
    clicar(parcelado())
    await tick()
    assert.ok(parcelado().classList.contains('bg-primary'))
    const campoParcelas = prazo().querySelector('[data-campo="parcelas"]')
    assert.equal(texto(campoParcelas.previousElementSibling), 'Parcelas *')
    assert.equal(texto(venc().previousElementSibling), '1º vencimento *')
    await digitar(campoParcelas, '1')
    assert.equal(texto(prazo().querySelector('[data-falta-prazo]')), 'Parcelas: de 2 a 120.')
    assert.equal(confirmar().disabled, true)
    assert.equal(falta(), 'Parcelas: de 2 a 120.')
    await digitar(campoParcelas, '3')
    await digitar(venc(), '2027-01-10')
    await depoisDaPrevia()
    assert.deepEqual(linhasContas(), [
      '1/3 · 10/01/2027 · R$ 19.786,64',
      '2/3 · 10/02/2027 · R$ 19.786,64',
      '3/3 · 10/03/2027 · R$ 19.786,64',
    ])
    assert.deepEqual(chamadas.filter((c) => c.url.endsWith('contas-previa')).at(-1).corpo, { parcelas: 3, vencimento: '2027-01-10' })
    clicar(confirmar())
    await tick()
    assert.deepEqual(chamadas.at(-1).corpo.pagamento, { fornecedor_id: 'f-king', destino: 'contas', prazo: { parcelas: 3, vencimento: '2027-01-10' } })
    assert.equal(registro.fechados.length, 1)

    // A recusa da prévia aparece no lugar da tabela.
    await abrirJanela({ lote: AG299, pagamento: PAG_AG299 })
    servidor.contasRecusa = Object.assign(new Error('400'), { status: 400, data: { detail: { code: 'valor_pequeno', message: 'O valor não dá para dividir em 120 parcelas (menos de 1 centavo).' } } })
    await radio('contas')
    await depoisDaPrevia()
    assert.equal(texto(secao().querySelector('[data-erro-previa]')), 'O valor não dá para dividir em 120 parcelas (menos de 1 centavo).')
    // A prévia recusada segura o botão (o servidor recusaria com a mesma frase).
    await marcarCaixa('.sp')
    assert.equal(confirmar().disabled, true, 'prévia recusada: desligado')
    servidor.contasRecusa = null
    await janela().querySelector('[data-prazo-modo="parcelado"]').dispatchEvent(new window.MouseEvent('click', { bubbles: true }))
    await depoisDaPrevia()
    assert.equal(secao().querySelector('[data-erro-previa]'), null)
    assert.equal(confirmar().disabled, false, 'prévia certa: liga')
  }

  // ── sem fornecedor: botão desligado com a frase; escolhido na lista, liga e vai no envio ──
  {
    const sem = loteDe({ id: 'ml30', categoria: 'mala', nome: 'ML30', realizado: '500' })
    const pag = { ...PAG_EL06, realizado: '500.00', centro_custo: 'Mala', observacao: 'Lote ML30' }
    await abrirJanela({ lote: sem, pagamento: pag })
    await marcarCaixa('.cd')
    assert.equal(texto(secao().querySelector('[data-fornecedor-nome]')), 'Escolher fornecedor')
    assert.equal(confirmar().disabled, true)
    assert.equal(falta(), 'Escolha o fornecedor do lote.')
    clicar(acao('abrir-fornecedores', secao()))
    await tick()
    clicar(secao().querySelector('[data-fornecedor="f-alfa"]'))
    await tick()
    assert.equal(texto(secao().querySelector('[data-fornecedor-nome]')), 'Alfa Malas')
    assert.equal(janela().querySelector('[data-falta-pagamento]'), null)
    assert.equal(confirmar().disabled, false)
    // Sem Frete %: a caixa fixa, sem as opções.
    assert.equal(texto(secao().querySelector('[data-rotulo-pagamento]')), 'Pagamento — o lote não tem Frete %: o fornecedor recebe ao finalizar a entrega')
    assert.equal(secao().querySelectorAll('input[type="radio"]').length, 0)
    assert.equal(texto(secao().querySelector('[data-titulo-contas]')), 'Vai para Contas › Pagar')
    assert.equal(texto(secao().querySelector('[data-texto-contas]')), 'R$ 500,00 (Valor realizado) para o fornecedor, centro de custo Mala, observação "Lote ML30".')
    await depoisDaPrevia()
    clicar(confirmar())
    await tick()
    assert.deepEqual(chamadas.at(-1).corpo.pagamento, { fornecedor_id: 'f-alfa', destino: 'contas', prazo: { parcelas: 1, vencimento: '2026-12-11' } })
  }

  // ── EL06 (Eletro, 2 produtos, 2.045 peças, realizado 0): aviso vermelho e botão desligado; a recusa do servidor ──
  {
    const el06 = loteDe({ id: 'el06', categoria: 'eletro', nome: 'EL06' })
    const itens = [
      { item_id: 'u1', descricao: 'Air Fryer', cor: 'Preto', codigo: 'uaf001', quantidade: 1535 },
      { item_id: 'u2', descricao: 'Liquidificador', cor: 'Branco', codigo: 'uaf002', quantidade: 510 },
    ]
    const { registro } = await abrirJanela({ lote: el06, pagamento: { ...PAG_EL06, fornecedor_id: 'f-alfa', fornecedor: 'Alfa Malas' }, itens })
    await marcarCaixa('.cd')
    assert.equal(texto(secao().querySelector('[data-sem-realizado]')), 'Preencha o Valor realizado do lote antes de fechar. Hoje está vazio (R$ 0,00).')
    assert.equal(secao().querySelector('[data-prazo-modo]'), null, 'o aviso no lugar do prazo')
    assert.equal(texto(confirmar()), 'Fechar lote e lançar 2.045 peças')
    assert.equal(confirmar().disabled, true)
    assert.equal(janela().querySelector('[data-falta-pagamento]'), null, 'o aviso vermelho já diz o que falta')
    clicar(confirmar())
    await tick()
    assert.equal(chamadas.filter((c) => c.metodo === 'POST').length, 0)
    await depoisDaPrevia()
    assert.equal(chamadas.filter((c) => c.url.endsWith('contas-previa')).length, 0, 'sem realizado: sem prévia')
    // A recusa do servidor (outra aba gravou algo): a mensagem dele na janela.
    const outra = await abrirJanela({ lote: AG299, pagamento: PAG_AG299 })
    await marcarCaixa('.sp')
    await radio('frete')
    servidor.recusa = { status: 400, data: { detail: { code: 'sem_realizado', message: 'Preencha o Valor realizado do lote antes de fechar.' } } }
    clicar(confirmar())
    await tick()
    assert.equal(texto(janela().querySelector('[data-erro-janela]')), 'Preencha o Valor realizado do lote antes de fechar.')
    assert.equal(outra.registro.fechados.length, 0)
    assert.ok(janela(), 'a janela fica aberta')
    assert.equal(registro.fechados.length, 0)
  }

  // ── o lote que já lançou as contas (reaberto): só o aviso; não pede nem manda o pagamento ──
  {
    const { registro } = await abrirJanela({ lote: AG299, pagamento: { ...PAG_AG299, conta_lancada: true, pagamento_destino: 'contas' } })
    assert.equal(texto(secao()), 'As contas deste lote já foram lançadas na Contas › Pagar.')
    assert.equal(secao().querySelector('[data-fornecedor-lista]'), null)
    await marcarCaixa('.sp')
    assert.equal(confirmar().disabled, false)
    clicar(confirmar())
    await tick()
    assert.equal('pagamento' in chamadas.at(-1).corpo, false)
    assert.equal(registro.fechados.length, 1)
  }
  if (montada) montada.desmontar()

  // ═══════════════════════════════════════════════════════════════ 4. o painel
  async function abrirPainel(lote, permissoes) {
    limpar()
    Object.assign(auth, permissoes)
    servidor.lotes = { [lote.id]: copia(lote) }
    servidor.recusaPatch = null
    chamadas.length = 0
    const atual = Vue.reactive({ lote: copia(lote) })
    const registro = { atualizados: [], erros: [] }
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    const avisos = []
    const app = Vue.createApp({
      render: () => Vue.h(PAINEL.C, {
        lote: atual.lote, produtos: 2, pecas: 65, vigiando: false, api: apiFalsa,
        onAtualizado: (l) => { registro.atualizados.push(l); atual.lote = l },
        onErro: (m) => { registro.erros.push(m) },
      }),
    })
    app.component('ImportacaoFornecedor', FORN.C)
    app.component('ImportacaoFecharLote', { render: () => null })
    app.component('ImportacaoLotePdf', { render: () => null })
    app.component('ImportacaoLotePagamento', { render: () => null })
    app.config.warnHandler = (m) => { avisos.push(m) }
    app.mount(raiz)
    await tick()
    return { raiz, registro, avisos, desmontar: () => app.unmount() }
  }
  {
    const sem = { ...AG299, fornecedor_id: null, fornecedor: null }
    const p = await abrirPainel(sem, { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true, edit: true } } } })
    const rotulos = [...p.raiz.querySelectorAll('.painel-linha .painel-rotulo')].map(texto)
    assert.deepEqual(rotulos.slice(0, 2), ['Fornecedor', 'DUIMP'], 'logo acima da DUIMP')
    const linha = p.raiz.querySelector('[data-linha="fornecedor"]')
    assert.equal(texto(linha.querySelector('[data-fornecedor-nome]')), 'Escolher fornecedor')
    assert.ok(acao('abrir-fornecedores', linha).classList.contains('forn-compacto'), 'da altura dos campos do painel')
    // A Transportadora continua como está.
    assert.equal(p.raiz.querySelector('[data-campo="transportadora"]').value, 'king')
    clicar(acao('abrir-fornecedores', linha))
    await tick()
    clicar(linha.querySelector('[data-fornecedor="f-king"]'))
    await tick()
    assert.deepEqual(chamadas.filter((c) => c.metodo === 'PATCH').map((c) => [c.url, c.corpo]), [['/api/importacao/lotes/ag299', { fornecedor_id: 'f-king' }]])
    assert.equal(texto(p.raiz.querySelector('[data-linha="fornecedor"] [data-fornecedor-nome]')), 'King Trading')
    assert.equal(p.registro.atualizados.at(-1).fornecedor, 'King Trading')
    // A recusa do servidor: o aviso e o nome de antes volta.
    servidor.recusaPatch = { status: 400, data: { detail: { code: 'fornecedor', message: 'Escolha um fornecedor de Cadastros › Financeiro › Fornecedor.' } } }
    clicar(acao('abrir-fornecedores', p.raiz.querySelector('[data-linha="fornecedor"]')))
    await tick()
    clicar(p.raiz.querySelector('[data-linha="fornecedor"] [data-fornecedor="f-zeta"]'))
    await tick()
    assert.deepEqual(p.registro.erros, ['Fornecedor: Escolha um fornecedor de Cadastros › Financeiro › Fornecedor.'])
    assert.equal(texto(p.raiz.querySelector('[data-linha="fornecedor"] [data-fornecedor-nome]')), 'King Trading')
    assert.deepEqual(p.avisos, [])
    p.desmontar()

    // Quem só vê: o nome, sem a lista.
    const v = await abrirPainel(AG299, { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } })
    const l2 = v.raiz.querySelector('[data-linha="fornecedor"]')
    assert.equal(texto(l2.querySelector('[data-fornecedor-texto]')), 'King Trading')
    assert.equal(l2.querySelector('[data-fornecedor-lista]'), null)
    v.desmontar()
    const v2 = await abrirPainel({ ...AG299, fornecedor_id: null, fornecedor: null }, { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } })
    assert.equal(texto(v2.raiz.querySelector('[data-linha="fornecedor"] [data-fornecedor-texto]')), '—')
    v2.desmontar()
    // O lote que já lançou as contas: quem edita também só vê o nome (as contas são dele).
    const t = await abrirPainel({ ...AG299, pagamento_destino: 'contas' }, { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true, edit: true } } } })
    const l3 = t.raiz.querySelector('[data-linha="fornecedor"]')
    assert.equal(texto(l3.querySelector('[data-fornecedor-texto]')), 'King Trading')
    assert.equal(l3.querySelector('[data-fornecedor-lista]'), null)
    t.desmontar()
    // Na Planilha de frete (sem conta), quem edita ainda troca.
    const f = await abrirPainel({ ...AG299, pagamento_destino: 'frete' }, { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true, edit: true } } } })
    assert.ok(f.raiz.querySelector('[data-linha="fornecedor"] [data-fornecedor-lista]'))
    f.desmontar()
  }

  // ═══════════════════════════════════════════════════════════════ as fontes
  {
    for (const c of [FORN, JANELA, PAINEL]) {
      assert.doesNotMatch(semComentario(c.descriptor.template.content), /Bling/, 'tela sem "Bling"')
      assert.doesNotMatch(semComentario(c.descriptor.scriptSetup.content), /['`][^'`\n]*Bling/, 'texto sem "Bling"')
    }
    // A lista vem da rota da Compras (a do Financeiro é só do administrador).
    assert.match(FORN.fonte, /\/api\/importacao\/fornecedores/)
    assert.doesNotMatch(FORN.fonte, /\/api\/financeiro\/agentes/)
    // O "Lançar pagamento" da DUIMP continua no painel.
    assert.match(PAINEL.fonte, /data-acao="lancar-pagamento"/)
  }

  console.log('importacao-m754: regras (AG299, EL06, o que falta, envio, prévia); a lista do Fornecedor (abrir, buscar, escolher, Esc, Enter, fora, Enter na opção, presa à tela, rolar, para cima, reposiciona, erro, vazia); a janela (Planilha de frete, Contas à vista e 3x, sem fornecedor, sem Frete %, EL06 sem realizado, recusa, prévia recusada segura o botão, já lançadas); o painel (acima da DUIMP, grava, recusa, só ver, travado com as contas lançadas); fontes ok')
})().catch((e) => { console.error(e); process.exit(1) })
