// Run from apps/web: node tests/importacao-duimp-m1109.cjs
// M-1108 + M-1109 (Financeiro passo 3, 18/12/2026) — a janela "Pagamento da DUIMP"
// (components/ImportacaoLotePagamento.vue) lança em Contas › Pagar no nome do PARCEIRO escolhido.
// Montada DE VERDADE no jsdom, com a API falsa (nada sai daqui). Cobre:
//  1. as regras soltas (lib/importacaoLote.ts): o texto do topo, o rótulo "Parceiro *", a frase
//     "Escolha o parceiro.", o Nº do documento (X; X/1, X/2; X/1, X/2…), a linha só de ler e o
//     aviso de sucesso;
//  2. a janela: lê a prévia (GET …/di-pagamento) ao abrir; o Parceiro vem VAZIO (M-1121: a Regra de
//     lançamento saiu e não sugere mais); o resumo só de ler (Empresa, Nº do documento, Centro de
//     custo, Origem; vazios = "—"; SEM a linha da Categoria desde a M-1121); sem parceiro, "Escolha
//     o parceiro." e nada vai; com ele, o corpo leva `parceiro_id`; a prévia que
//     falha não impede de lançar; o "+" só do administrador (o nome em minúsculas, POST
//     /api/financeiro/parceiros, o novo fica escolhido; a recusa do servidor na janelinha; nome
//     vazio); Esc fecha primeiro a janelinha do "+", depois a janela; `ja_lancado` = "Já lançado";
//  3. sem "Bling" nem "Sem integração" no componente; sem o "Lançamento parcial" (o servidor lança tudo
//     ou nada). O parceiro vem da janela, nunca de um nome fixo (os itens 1 e 2).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement',
  'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'FormData', 'File', 'Blob']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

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
  '~/lib/importacaoLote': L,
}
const icone = { render: () => Vue.h('i') }
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await new Promise((r) => setTimeout(r, 0)) } }
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')

function componenteDe(rel) {
  const file = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(file, 'utf8'), { filename: file })
  assert.deepEqual(errors, [], `${rel}: parse`)
  const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const requerer = (nome) => {
    if (nome === 'vue') return Vue
    if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
    if (LIBS[nome]) return LIBS[nome]
    throw new Error(`import inesperado em ${rel}: ${nome}`)
  }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return { C: mod.exports.default, descriptor }
}

;(async () => {
  // ═══════════════════════════════════════════════════════════════ 1. as regras soltas
  {
    assert.equal(L.TEXTO_DUIMP, 'Lança as contas a pagar em Contas › Pagar, no nome do parceiro escolhido, dividindo o valor total nas parcelas escolhidas.')
    assert.equal(L.ROTULO_PARCEIRO_DUIMP, 'Parceiro *')
    assert.equal(L.MSG_ESCOLHA_PARCEIRO, 'Escolha o parceiro.')
    assert.equal(L.documentosDaDuimp('mala04', 1), 'mala04')
    assert.equal(L.documentosDaDuimp('mala04', 2), 'mala04/1, mala04/2')
    assert.equal(L.documentosDaDuimp('mala04', 3), 'mala04/1, mala04/2…')
    assert.equal(L.documentosDaDuimp('mala04', 0), 'mala04', 'parcelas vazias: como uma')
    assert.equal(
      L.linhaDaDuimp({ numero_documento: 'mala04', centro_custo: 'Mala', origem: 'DUIMP · mala04' }, 3),
      'Nº do documento: mala04/1, mala04/2… · Centro de custo: Mala · Origem: DUIMP · mala04',
    )
    assert.equal(
      L.linhaDaDuimp({ numero_documento: 'EL06', centro_custo: null, origem: 'DUIMP · EL06' }, 1),
      'Nº do documento: EL06 · Centro de custo: — · Origem: DUIMP · EL06',
    )
    assert.equal(L.avisoDuimpLancada(3, 'mensal', 'parceiro um'), '3x (mensal) em nome de parceiro um.')
    assert.equal(L.avisoDuimpLancada(2, 'semanal', 'parceiro um'), '2x (semanal) em nome de parceiro um.')
    assert.equal(L.perguntaPagamento({ nome: 'mala04' }), 'Inserir o pagamento da DUIMP para o lote MALA04?')
  }

  // ═══════════════════════════════════════════════════════════════ 2. a janela
  const PAGAMENTO = componenteDe('../components/ImportacaoLotePagamento.vue')
  const ADMIN = { isAdmin: true }
  const EDITOR = { isAdmin: false }
  let auth = ADMIN
  let avisos = []
  const chamadas = []
  const servidor = { previa: null, falharPrevia: false, falhar: {}, novo: { id: 'p-novo', nome: 'parceiro novo' } }
  const PREVIA = () => ({
    empresa: 'empresa um', centro_custo: 'Mala', numero_documento: 'mala04', origem: 'DUIMP · mala04', lancado: false,
  })
  const apiFalsa = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    chamadas.push({ metodo, url, corpo: opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body)) })
    const chave = `${metodo} ${url}`
    if (servidor.falhar[chave]) {
      const e = new Error('falhou')
      e.data = { detail: servidor.falhar[chave] }
      throw e
    }
    if (chave === 'GET /api/importacao/lotes/l-mala04/di-pagamento') {
      if (servidor.falharPrevia) throw new Error('fora do ar')
      return servidor.previa
    }
    if (chave === 'POST /api/importacao/lotes/l-mala04/di-pagamento') return { id: 'l-mala04', nome: 'mala04', di_pagamento: { status: 'ok' } }
    if (chave === 'POST /api/financeiro/parceiros') return { ...servidor.novo, nome: opts.body.nome }
    throw new Error(`rota inesperada: ${chave}`)
  }
  Object.assign(globalThis, {
    useApi: () => ({ api: async () => { throw new Error('a janela usa o api de quem abriu') } }),
    useAuthStore: () => auth,
    useToasts: () => ({
      success: (t, l) => avisos.push(['success', t, l]),
      error: (t, l) => avisos.push(['error', t, l]),
      warning: (t, l) => avisos.push(['warning', t, l]),
      info: (t, l) => avisos.push(['info', t, l]),
    }),
  })

  // A lista do Parceiro (a de verdade é testada em tests/importacao-m754.cjs): mostra o nome; o
  // clique escolhe "parceiro outro".
  const FORNECEDOR = {
    props: ['valor', 'nome', 'api', 'desligado', 'rotulo', 'compacto', 'pelaEsquerda'],
    emits: ['escolher'],
    render() {
      return Vue.h('button', {
        type: 'button', 'data-fornecedor-lista': '', 'data-valor': this.valor ?? '', 'data-rotulo': this.rotulo,
        onClick: () => this.$emit('escolher', { id: 'p-outro', nome: 'parceiro outro' }),
      }, this.nome || 'Escolher')
    },
  }
  let app = null
  let registro = null
  async function abrir({ previa = PREVIA(), falharPrevia = false } = {}) {
    if (app) app.unmount()
    for (const n of [...document.body.childNodes]) n.remove()
    servidor.previa = previa
    servidor.falharPrevia = falharPrevia
    registro = { atualizados: [], fechou: 0 }
    const raiz = document.createElement('div')
    document.body.appendChild(raiz)
    app = Vue.createApp({
      render: () => Vue.h(PAGAMENTO.C, {
        lote: { id: 'l-mala04', nome: 'mala04', categoria: 'mala', di_numero: '26/0000001-0' },
        api: apiFalsa,
        onAtualizado: (l) => registro.atualizados.push(l),
        onFechar: () => { registro.fechou++ },
      }),
    })
    app.component('ImportacaoFornecedor', FORNECEDOR)
    app.mount(raiz)
    await tick()
    return document.querySelector('[data-janela-pagamento]')
  }
  const clicar = (el) => el.dispatchEvent(new window.MouseEvent('click', { bubbles: true }))
  const digitar = (el, v) => { el.value = v; el.dispatchEvent(new window.Event('input', { bubbles: true })) }
  const tecla = (k) => document.dispatchEvent(new window.KeyboardEvent('keydown', { key: k, bubbles: true }))
  const posts = (n) => chamadas.slice(n).filter((c) => c.metodo === 'POST')

  // ── abre: a prévia, o Parceiro vazio e o resumo só de ler (M-1121: sem Categoria) ──
  {
    let n = chamadas.length
    const j = await abrir()
    assert.deepEqual(chamadas.slice(n).map((c) => `${c.metodo} ${c.url}`), ['GET /api/importacao/lotes/l-mala04/di-pagamento'])
    assert.equal(texto(j.querySelector('[data-titulo-janela]')), 'Pagamento da DUIMP — MALA04')
    assert.equal(texto(j.querySelector('[data-texto-topo]')), L.TEXTO_DUIMP)
    const campo = j.querySelector('[data-campo="parceiro"]')
    assert.equal(texto(campo.querySelector('span')), 'Parceiro *')
    assert.ok(campo.compareDocumentPosition(j.querySelector('[data-campo="valor_total"]')) & window.Node.DOCUMENT_POSITION_FOLLOWING, 'o Parceiro vem no topo')
    const lista = j.querySelector('[data-fornecedor-lista]')
    assert.equal(texto(lista), 'Escolher', 'M-1121: nada sugerido')
    assert.equal(lista.getAttribute('data-valor'), '')
    assert.equal(lista.getAttribute('data-rotulo'), 'Parceiro')
    assert.equal(texto(j.querySelector('[data-resumo="empresa"]')), 'empresa um')
    assert.equal(j.querySelector('[data-resumo="categoria"]'), null, 'M-1121: sem a linha da Categoria')
    assert.doesNotMatch(texto(j), /Categoria/)
    assert.equal(texto(j.querySelector('[data-resumo="linha"]')), 'Nº do documento: mala04 · Centro de custo: Mala · Origem: DUIMP · mala04')
    // 3 parcelas: o Nº do documento acompanha.
    const parcelas = j.querySelector('[data-campo="parcelas"]')
    parcelas.value = '3'
    parcelas.dispatchEvent(new window.Event('input', { bubbles: true }))
    await tick()
    assert.equal(texto(j.querySelector('[data-resumo="linha"]')), 'Nº do documento: mala04/1, mala04/2… · Centro de custo: Mala · Origem: DUIMP · mala04')
    // Lança no nome do escolhido na lista.
    clicar(lista)
    digitar(j.querySelector('[data-campo="valor_total"]'), '30.000,00')
    await tick()
    n = chamadas.length
    avisos = []
    clicar(j.querySelector('[data-acao="lancar"]'))
    await tick()
    assert.deepEqual(posts(n).map((c) => [c.url, c.corpo]), [[
      '/api/importacao/lotes/l-mala04/di-pagamento',
      { parceiro_id: 'p-outro', valor_total: 30000, parcelas: 3, periodo: 'mensal', primeiro_vencimento: HOJE },
    ]])
    assert.deepEqual(avisos, [['success', 'Pagamento lançado', '3x (mensal) em nome de parceiro outro.']])
    assert.equal(registro.atualizados.length, 1)
    assert.equal(registro.fechou, 1)
  }

  // ── sem parceiro: a frase e nada vai; escolhido outro na lista, vai o dele (semanal) ──
  {
    const j = await abrir({ previa: { ...PREVIA(), empresa: null, centro_custo: null } })
    assert.equal(texto(j.querySelector('[data-fornecedor-lista]')), 'Escolher')
    assert.equal(texto(j.querySelector('[data-resumo="empresa"]')), '—')
    assert.match(texto(j.querySelector('[data-resumo="linha"]')), /Centro de custo: — ·/)
    digitar(j.querySelector('[data-campo="valor_total"]'), '200')
    const periodo = j.querySelector('[data-campo="periodo"]')
    periodo.value = 'semanal'
    periodo.dispatchEvent(new window.Event('change', { bubbles: true }))
    await tick()
    let n = chamadas.length
    avisos = []
    clicar(j.querySelector('[data-acao="lancar"]'))
    await tick()
    assert.equal(texto(j.querySelector('[data-erro-parceiro]')), 'Escolha o parceiro.')
    assert.deepEqual(posts(n), [], 'sem parceiro, nada vai')
    assert.deepEqual(avisos, [])
    clicar(j.querySelector('[data-fornecedor-lista]'))
    await tick()
    assert.equal(j.querySelector('[data-erro-parceiro]'), null)
    assert.equal(texto(j.querySelector('[data-fornecedor-lista]')), 'parceiro outro')
    n = chamadas.length
    clicar(j.querySelector('[data-acao="lancar"]'))
    await tick()
    assert.deepEqual(posts(n).map((c) => [c.corpo.parceiro_id, c.corpo.periodo]), [['p-outro', 'semanal']])
    assert.deepEqual(avisos, [['success', 'Pagamento lançado', '1x (semanal) em nome de parceiro outro.']])
  }

  // ── a prévia que falha: a janela abre e lança igual ──
  {
    const j = await abrir({ falharPrevia: true })
    assert.ok(j)
    assert.equal(texto(j.querySelector('[data-fornecedor-lista]')), 'Escolher')
    assert.equal(texto(j.querySelector('[data-resumo="linha"]')), 'Nº do documento: mala04 · Centro de custo: — · Origem: DUIMP · mala04')
    clicar(j.querySelector('[data-fornecedor-lista]'))
    digitar(j.querySelector('[data-campo="valor_total"]'), '10')
    await tick()
    const n = chamadas.length
    clicar(j.querySelector('[data-acao="lancar"]'))
    await tick()
    assert.equal(posts(n).length, 1)
  }

  // ── as recusas do servidor: o parceiro que saiu (no campo, a janela fica) e o já lançado ──
  {
    const j = await abrir()
    clicar(j.querySelector('[data-fornecedor-lista]'))
    digitar(j.querySelector('[data-campo="valor_total"]'), '10')
    await tick()
    const rota = 'POST /api/importacao/lotes/l-mala04/di-pagamento'
    servidor.falhar[rota] = { code: 'agente_invalido', message: 'Parceiro não encontrado. Atualize e escolha de novo.' }
    avisos = []
    clicar(j.querySelector('[data-acao="lancar"]'))
    await tick()
    assert.equal(texto(j.querySelector('[data-erro-parceiro]')), 'Parceiro não encontrado. Atualize e escolha de novo.')
    assert.deepEqual(avisos, [])
    assert.equal(registro.fechou, 0, 'a janela fica')
    for (const code of ['ja_lancado', 'di_pagamento_ja_lancado']) {
      servidor.falhar[rota] = { code }
      avisos = []
      clicar(document.querySelector('[data-acao="lancar"]'))
      await tick()
      assert.deepEqual(avisos, [['warning', 'Já lançado', 'O pagamento desta DUIMP já foi lançado.']], code)
    }
    servidor.falhar[rota] = { code: 'outro', message: 'A frase do servidor.' }
    await abrir()
    clicar(document.querySelector('[data-fornecedor-lista]'))
    digitar(document.querySelector('[data-campo="valor_total"]'), '10')
    await tick()
    avisos = []
    clicar(document.querySelector('[data-acao="lancar"]'))
    await tick()
    assert.deepEqual(avisos, [['error', 'Falha no lançamento', 'A frase do servidor.']])
    delete servidor.falhar[rota]
  }

  // ── o "+" do Parceiro: só o administrador; o nome em minúsculas; o novo fica escolhido ──
  {
    auth = EDITOR
    let j = await abrir()
    assert.equal(j.querySelector('[data-acao="incluir-parceiro"]'), null, 'quem não é administrador não vê o "+"')
    auth = ADMIN
    j = await abrir()
    const mais = j.querySelector('[data-acao="incluir-parceiro"]')
    assert.equal(mais.getAttribute('title'), 'Incluir parceiro')
    clicar(mais)
    await tick()
    let pj = document.querySelector('[data-janela="parceiro"]')
    assert.ok(pj)
    assert.equal(texto(pj.querySelector('h3')), 'Incluir parceiro')
    // Nome vazio.
    pj.querySelector('form').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))
    await tick()
    assert.equal(texto(pj.querySelector('[data-erro-novo]')), 'Digite o nome do parceiro.')
    // A recusa do servidor fica na janelinha.
    const campo = pj.querySelector('[data-campo="nome-parceiro"]')
    digitar(campo, 'Despachante Novo')
    await tick()
    assert.equal(campo.value, 'despachante novo', 'em minúsculas')
    servidor.falhar['POST /api/financeiro/parceiros'] = { code: 'nome_repetido', mensagem: 'Já existe um parceiro com este nome.' }
    pj.querySelector('form').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))
    await tick()
    assert.equal(texto(pj.querySelector('[data-erro-novo]')), 'Já existe um parceiro com este nome.')
    delete servidor.falhar['POST /api/financeiro/parceiros']
    let n = chamadas.length
    pj.querySelector('form').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))
    await tick()
    assert.deepEqual(posts(n).map((c) => [c.url, c.corpo]), [['/api/financeiro/parceiros', { nome: 'despachante novo' }]])
    assert.equal(document.querySelector('[data-janela="parceiro"]'), null, 'a janelinha fecha')
    assert.equal(texto(j.querySelector('[data-fornecedor-lista]')), 'despachante novo')
    assert.equal(j.querySelector('[data-fornecedor-lista]').getAttribute('data-valor'), 'p-novo')
    // Esc: primeiro a janelinha, depois a janela.
    clicar(j.querySelector('[data-acao="incluir-parceiro"]'))
    await tick()
    tecla('Escape')
    await tick()
    assert.equal(document.querySelector('[data-janela="parceiro"]'), null)
    assert.equal(registro.fechou, 0, 'a janela do pagamento fica')
    tecla('Escape')
    await tick()
    assert.equal(registro.fechou, 1)
    // O lançamento leva o novo.
    j = await abrir()
    clicar(j.querySelector('[data-acao="incluir-parceiro"]'))
    await tick()
    pj = document.querySelector('[data-janela="parceiro"]')
    digitar(pj.querySelector('[data-campo="nome-parceiro"]'), 'outro novo')
    pj.querySelector('form').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))
    await tick()
    digitar(j.querySelector('[data-campo="valor_total"]'), '10')
    await tick()
    n = chamadas.length
    clicar(j.querySelector('[data-acao="lancar"]'))
    await tick()
    assert.deepEqual(posts(n).map((c) => c.corpo.parceiro_id), ['p-novo'])
  }

  // ═══════════════════════════════════════════════════════════════ 3. nada de fora
  {
    const fonte = semComentario(ler('../components/ImportacaoLotePagamento.vue'))
    assert.doesNotMatch(fonte, /Bling|Sem integração|bling_sem_integracao|di_pagamento_parcial|Lançamento parcial|onRecarregar/)
    // M-1121: a janela não lê mais parceiro nem categoria da prévia (a Regra de lançamento saiu).
    assert.doesNotMatch(fonte, /parceiro_id\b(?!:)|\.categoria\b|data-resumo="categoria"|mexeu/)
    const tipos = ler('../lib/importacaoLote.ts')
    assert.match(tipos, /export type PreviaDuimp = \{\s*empresa: string \| null\s*centro_custo: string \| null/)
    assert.doesNotMatch(tipos.split('export type PreviaDuimp')[1].split('}')[0], /parceiro|categoria/)
  }

  if (app) app.unmount()
  console.log('importacao-duimp-m1109: regras, prévia, Parceiro vazio e sem Categoria (M-1121), resumo só de ler, sem parceiro, prévia fora, recusas, "+" do administrador, Esc e nada de fora ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
