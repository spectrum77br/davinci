// Run from apps/web: node tests/cadastro-centro-custo-compras-m674.cjs
// Cadastros › Centro de custo, M-674 (Harry 09/12/2026, pedido do dono): coluna "Compras" entre
// Vendas e Tabela de contas, cópia da Vendas — a caixinha escolhe quais centros têm aba na Compras.
// A tela montada de verdade (o mesmo arranjo do cadastro-centro-custo-lote-m552.cjs), com os testes
// do pedido:
//  (a) a coluna Compras aparece entre Vendas e Tabela de contas (144px, data-coluna "compras");
//  (b) Celular, Eletro e Mala marcados e cinza, com a dica dos fixos;
//  (c) o admin marca Insumos e a tela manda PATCH /api/centros-custo/{id}/compras {compras: true};
//  (d) quem não é admin vê a caixinha cinza com a dica de só administrador;
//  (e) a falha no PATCH volta a caixinha e mostra a mensagem;
//  (f) enquanto grava, as outras caixinhas Compras esperam (a mesma trava da Vendas);
//  (g) "carregando…" e "Nenhum centro de custo." ocupam as 5 colunas.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- os módulos e componentes
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) throw new Error(`import inesperado: ${nome}`)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
function componente(rel) {
  const arq = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(arq, 'utf8'), { filename: arq })
  assert.deepEqual(errors, [])
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content))(requerer, mod, mod.exports)
  return mod.exports.default
}
const PECAS = {
  CadastrosTopo: componente('../components/CadastrosTopo.vue'),
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue'),
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue'),
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue'),
}
const vazio = (nome) => ({ name: nome, setup: () => () => Vue.h('span', { 'data-stub': nome }) })
const Button = {
  name: 'Button',
  props: ['size', 'variant', 'disabled'],
  setup: (p, { slots }) => () => Vue.h('button', { type: 'button', disabled: p.disabled }, slots.default?.()),
}

// A página: o setup (com os globais do Nuxt passados à mão) e o template, compilados.
const arqPagina = path.join(__dirname, '../pages/cadastro-centro-custo.vue')
const fontePagina = fs.readFileSync(arqPagina, 'utf8')
const pagina = (() => {
  const { descriptor, errors } = parse(fontePagina, { filename: arqPagina })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id: 'cad-cc-m674' })
  const tp = compileTemplate({
    source: descriptor.template.content,
    filename: arqPagina,
    id: 'cad-cc-m674',
    compilerOptions: { isTS: true, bindingMetadata: sc.bindings },
  })
  assert.deepEqual(tp.errors, [])
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  return { codigo: transpile(sc.content), render: tmod.exports.render }
})()

// ---------------------------------------------------------------- o servidor de mentira
const FIXO = 'fixo, não pode sair'
const MOTIVO_LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const fixo = (id, nome) => ({ id, nome, fixo: true, segment_id: `r-${id}`, tabela_contas: `Contas ${nome}`, tabela_precos: true, compras: true })
const novo = (id, nome) => ({ id, nome, fixo: false, segment_id: null, tabela_contas: null, tabela_precos: false, compras: false })
const erro = (status, detail) => Object.assign(new Error(String(status)), { status, data: { detail } })

function servidor({ extras = 0, role = 'admin' } = {}) {
  const centros = [fixo('cc-cel', 'Celular'), fixo('cc-ele', 'Eletro'), novo('cc-ins', 'Insumos'), fixo('cc-mala', 'Mala')]
  for (let i = 1; i <= extras; i++) centros.push(novo(`cc-x${i}`, `Extra ${String(i).padStart(4, '0')}`))
  const estado = { centros, calls: [], uso: {}, pendente: null, seq: 0, falharCompras: false }
  // O detalhe de um centro, como a rota (o mesmo texto vira o motivo da recusa).
  const detalheDe = (c) => (c.fixo ? FIXO : estado.uso[c.id] ? `em uso em ${estado.uso[c.id]}` : 'sem uso')
  function excluirVarios(body) {
    if (role !== 'admin') throw erro(403, { code: 'admin_only' })
    const ids = body.ids.map(String)
    if (ids.length > 1000) {
      const recusados = ids.map((id) => ({ id, nome: id, motivo: MOTIVO_LIMITE }))
      return body.so_conferir ? { detalhes: {}, recusados } : { excluidos: [], recusados, notas: [] }
    }
    const detalhes = {}
    const recusados = []
    const excluidos = []
    for (const id of ids) {
      const c = estado.centros.find((x) => x.id === id)
      if (!c) { recusados.push({ id, nome: id, motivo: 'Centro de custo não encontrado.' }); continue }
      const d = detalheDe(c)
      if (body.so_conferir) { detalhes[id] = d; continue }
      if (d !== 'sem uso') { recusados.push({ id, nome: c.nome, motivo: d }); continue }
      excluidos.push(id)
    }
    if (body.so_conferir) return { detalhes, recusados }
    estado.centros = estado.centros.filter((c) => !excluidos.includes(c.id))
    return { excluidos, recusados, notas: [] }
  }
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    estado.calls.push({ url, metodo, body: opts.body ? JSON.parse(JSON.stringify(opts.body)) : undefined })
    if (metodo === 'GET' && url === '/api/centros-custo') return estado.centros.map((c) => ({ ...c }))
    if (metodo === 'POST' && url === '/api/centros-custo') {
      if (role !== 'admin') throw erro(403, { code: 'admin_only' })
      const c = novo(`cc-n${++estado.seq}`, opts.body.nome)
      estado.centros.push(c)
      return { ...c }
    }
    if (metodo === 'POST' && url === '/api/centros-custo/excluir-varios') {
      if (estado.pendente) await estado.pendente
      return excluirVarios(opts.body)
    }
    let m = /^\/api\/centros-custo\/([^/]+)\/compras$/.exec(url)
    if (metodo === 'PATCH' && m) {
      if (estado.pendente) await estado.pendente
      if (role !== 'admin') throw erro(403, { code: 'admin_only' })
      if (estado.falharCompras) throw erro(500, { code: 'falha_teste', mensagem: 'Falhou ao gravar.' })
      const c = estado.centros.find((x) => x.id === m[1])
      if (c.fixo && !opts.body.compras) throw erro(409, { code: 'centro_fixo_compras', mensagem: 'Celular, Eletro e Mala ficam sempre na tela Compras.' })
      c.compras = c.fixo || !!opts.body.compras
      return { ...c }
    }
    m = /^\/api\/centros-custo\/([^/]+)\/tabela-precos$/.exec(url)
    if (metodo === 'PATCH' && m) {
      const c = estado.centros.find((x) => x.id === m[1])
      c.tabela_precos = !!opts.body.tabela_precos
      c.segment_id = c.tabela_precos ? `r-${c.id}` : null
      c.tabela_contas = c.tabela_precos ? `Contas ${c.nome}` : null
      return { ...c }
    }
    m = /^\/api\/centros-custo\/([^/]+)$/.exec(url)
    if (metodo === 'PATCH' && m) {
      const c = estado.centros.find((x) => x.id === m[1])
      c.nome = opts.body.nome
      return { ...c }
    }
    throw erro(404, 'not_found')
  }
  return { estado, api }
}

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()

async function montar({ role = 'admin', ...opcoes } = {}) {
  const srv = servidor({ role, ...opcoes })
  const g = {
    ref: Vue.ref,
    computed: Vue.computed,
    definePageMeta: () => {},
    useApi: () => ({ api: srv.api }),
    useAuthStore: () => ({ user: { role } }),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, pagina.codigo)(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const comp = { ...mod.exports.default, render: pagina.render }
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  for (const n of ['RouteTabs', 'CadastrosSubAbas']) app.component(n, vazio(n))
  app.component('Button', Button)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const linhaDe = (nome) => $(`tr[data-centro="${nome}"]`)
  const caixa = (nome) => linhaDe(nome)?.querySelector('input[data-selecionar]')
  const marcadas = () => [...el.querySelectorAll('tr[data-centro]')].filter((tr) => tr.querySelector('input[data-selecionar]')?.checked).map((tr) => tr.dataset.centro)
  const linhas = () => [...el.querySelectorAll('tr[data-centro]')].map((tr) => tr.dataset.centro)
  const contador = () => texto($('[data-contador]')?.firstChild)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const listaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') ?? [])].map(texto)
  const resultado = () => texto($('[data-aviso="resultado-selecao"] [data-texto="resultado"]'))
  const recusados = () => [...el.querySelectorAll('[data-aviso="resultado-selecao"] [data-lista-recusados] li')].map(texto)
  const posts = (so = null) => srv.estado.calls.filter((c) => c.url.endsWith('/excluir-varios') && (so === null || !!c.body.so_conferir === so))
  const leituras = () => srv.estado.calls.filter((c) => c.metodo === 'GET' && c.url === '/api/centros-custo').length
  // + Incluir → a janela do Novo cadastro → Salvar.
  const incluir = async (nome) => {
    await clicar('[data-acao="incluir"]')
    assert.equal(texto($('[data-janela="cadastro"] h3')), 'Novo centro de custo')
    const campo = $('[data-campo="cadastro-nome"]')
    campo.value = nome
    campo.dispatchEvent(new window.Event('input', { bubbles: true }))
    await esperar()
    await clicar('[data-acao="salvar-cadastro"]')
    assert.equal($('[data-janela="cadastro"]'), null, `${nome}: a janela fecha`)
  }
  return {
    el, $, clicar, linhaDe, caixa, marcadas, linhas, contador, janela, naJanela, listaJanela, resultado, recusados, posts, leituras, incluir, srv,
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}


;(async () => {
  const COMPRAS_FIXO = 'Celular, Eletro e Mala ficam sempre na tela Compras.'
  const caixaCompras = (t, nome) => t.linhaDe(nome).querySelector('input[data-acao="compras"]')
  const celulaCompras = (t, nome) => t.linhaDe(nome).querySelector('td[data-coluna="compras"]')
  const patches = (t) => t.srv.estado.calls.filter((c) => c.metodo === 'PATCH' && c.url.endsWith('/compras'))
  const mudar = async (input, valor) => {
    input.checked = valor
    input.dispatchEvent(new window.Event('change', { bubbles: true }))
    await esperar()
  }

  // (a) a coluna entre Vendas e Tabela de contas, com a largura da Vendas
  {
    const t = await montar()
    assert.deepEqual([...t.el.querySelectorAll('thead th')].map(texto), ['', 'Nome', 'Vendas', 'Compras', 'Tabela de contas'])
    assert.deepEqual([...t.el.querySelectorAll('colgroup col')].map((c) => c.getAttribute('class') || ''), ['w-8', '', 'w-[144px]', 'w-[144px]', ''])
    assert.equal(t.$('colgroup col[data-coluna="compras"]').getAttribute('class'), 'w-[144px]')
    const celulas = [...t.linhaDe('Insumos').querySelectorAll('td')].map((td) => td.dataset.coluna)
    assert.deepEqual(celulas, ['selecao', 'nome', 'tabela-precos', 'compras', 'tabela-contas'])
    assert.equal(caixaCompras(t, 'Insumos').getAttribute('aria-label'), 'Compras: Insumos')
    t.fechar()
  }

  // (b) os fixos marcados e cinza, com a dica deles
  {
    const t = await montar()
    for (const nome of ['Celular', 'Eletro', 'Mala']) {
      const cx = caixaCompras(t, nome)
      assert.equal(cx.checked, true, `${nome} marcado`)
      assert.equal(cx.disabled, true, `${nome} cinza`)
      assert.equal(celulaCompras(t, nome).getAttribute('title'), COMPRAS_FIXO)
    }
    assert.equal(caixaCompras(t, 'Insumos').checked, false, 'Insumos começa desligado')
    assert.equal(caixaCompras(t, 'Insumos').disabled, false)
    assert.equal(celulaCompras(t, 'Insumos').getAttribute('title'), 'Colocar na tela Compras')
    t.fechar()
  }

  // (c) o admin marca Insumos: PATCH /compras {compras: true}; a linha não abre a janela nem marca
  {
    const t = await montar()
    await mudar(caixaCompras(t, 'Insumos'), true)
    assert.deepEqual(patches(t).map((c) => [c.url, c.body]), [['/api/centros-custo/cc-ins/compras', { compras: true }]])
    assert.equal(caixaCompras(t, 'Insumos').checked, true)
    assert.equal(celulaCompras(t, 'Insumos').getAttribute('title'), 'Tirar da tela Compras')
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'a caixinha não abre a janela')
    assert.deepEqual(t.marcadas(), [], 'nem marca a linha')
    assert.equal(t.srv.estado.calls.some((c) => c.url.endsWith('/tabela-precos')), false, 'a Vendas não muda')
    // desmarcar manda false
    await mudar(caixaCompras(t, 'Insumos'), false)
    assert.deepEqual(patches(t).map((c) => c.body), [{ compras: true }, { compras: false }])
    assert.equal(caixaCompras(t, 'Insumos').checked, false)
    t.fechar()
  }

  // (d) quem não é admin: cinza, com a dica de só administrador, e nada vai ao servidor
  {
    const t = await montar({ role: 'operador' })
    const cx = caixaCompras(t, 'Insumos')
    assert.equal(cx.disabled, true)
    assert.equal(celulaCompras(t, 'Insumos').getAttribute('title'), 'Só o administrador marca ou desmarca.')
    assert.equal(celulaCompras(t, 'Celular').getAttribute('title'), COMPRAS_FIXO)
    await mudar(cx, true)
    assert.equal(patches(t).length, 0)
    assert.equal(cx.checked, false, 'volta ao salvo')
    t.fechar()
  }

  // (e) a falha no PATCH: a faixa vermelha com a mensagem e a caixinha volta ao valor salvo
  {
    const t = await montar()
    t.srv.estado.falharCompras = true
    await mudar(caixaCompras(t, 'Insumos'), true)
    assert.equal(patches(t).length, 1)
    assert.equal(caixaCompras(t, 'Insumos').checked, false, 'volta desmarcada')
    assert.match(texto(t.el), /Falhou ao gravar\./, 'a faixa vermelha com a mensagem do servidor, como a da Vendas')
    t.fechar()
  }

  // (f) enquanto grava, as caixinhas Compras ficam cinza (a mesma trava da Vendas)
  {
    const t = await montar({ extras: 1 })
    let soltar
    t.srv.estado.pendente = new Promise((r) => { soltar = r })
    const cx = caixaCompras(t, 'Insumos')
    cx.checked = true
    cx.dispatchEvent(new window.Event('change', { bubbles: true }))
    await esperar()
    assert.equal(caixaCompras(t, 'Extra 0001').disabled, true, 'a outra espera')
    await mudar(caixaCompras(t, 'Extra 0001'), true)
    soltar()
    t.srv.estado.pendente = null
    await esperar()
    assert.deepEqual(patches(t).map((c) => c.url), ['/api/centros-custo/cc-ins/compras'], 'só um PATCH')
    assert.equal(caixaCompras(t, 'Extra 0001').disabled, false, 'destrava no fim')
    t.fechar()
  }

  // (g) as linhas de aviso ocupam as 5 colunas
  {
    assert.equal((fontePagina.match(/<td colspan="5"/g) || []).length, 2)
    assert.equal((fontePagina.match(/<td colspan="4"/g) || []).length, 0)
  }

  console.log('cadastro-centro-custo-compras-m674: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
