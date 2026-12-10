// Run from apps/web: node tests/cadastro-centro-custo-lote-m552.cjs
// M-552 (Harry 06/12/2026, pedido do dono; regra 18): Cadastros › Centro de custo inclui e exclui
// como Estoque › Produtos, com a peça comum da M-550. A página DE VERDADE
// (pages/cadastro-centro-custo.vue, o setup e o template compilados) montada num DOM do jsdom, com o
// topo de Cadastros e a barra, a caixinha e o resultado da peça de verdade; o servidor é de mentira
// (só dados FALSOS, nenhuma rede): ele confere como a rota POST /api/centros-custo/excluir-varios
// (detalhe por id no "só conferir"; Celular, Eletro e Mala fixos; em uso recusado; só
// administrador; até 1.000). Os testes do pedido que dá para cobrir sem a produção:
//  (a) sem Ações; a caixinha nas 4 linhas; "4 centros de custo · 0 selecionados";
//  (b) + Incluir (branco, a janela do Novo cadastro): "Teste CC 1" e "Teste CC 2", contador 6;
//  (c) os 2 marcados → lixeira → "sem uso" e o texto de antes → Excluir: saem, contador 4;
//  (d) Celular + Teste CC 3: a 1ª chamada só confere ("fixo, não pode sair", "sem uso") e nada sai;
//      Excluir: o Teste CC 3 sai, o Celular é recusado e segue marcado;
//  (e) Teste CC 4 em uso: "em uso em 1 …"; Excluir recusa e segue marcado;
//  (f) Teste CC 5: a caixinha Vendas grava como antes, sem marcar a linha nem abrir janela;
//  (g) clicar no Nome (e na Tabela de contas, e Enter na linha) abre a edição;
//  (h) Selecionar todos → "4 selecionados" → ×; marcar 1 e Atualizar limpa;
//  (i) 1.001 marcados: a janela avisa, o Excluir não liga e nada vai ao servidor;
//  (j) quem não é administrador: + Incluir, lixeira, Selecionar todos e caixinhas desligados com a
//      dica; a linha não abre; o servidor recusa (a lixeira nem chega lá).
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
  const sc = compileScript(descriptor, { id: 'cad-cc-m552' })
  const tp = compileTemplate({
    source: descriptor.template.content,
    filename: arqPagina,
    id: 'cad-cc-m552',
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
const fixo = (id, nome) => ({ id, nome, fixo: true, segment_id: `r-${id}`, tabela_contas: `Contas ${nome}`, tabela_precos: true })
const novo = (id, nome) => ({ id, nome, fixo: false, segment_id: null, tabela_contas: null, tabela_precos: false })
const erro = (status, detail) => Object.assign(new Error(String(status)), { status, data: { detail } })

function servidor({ extras = 0, role = 'admin' } = {}) {
  const centros = [fixo('cc-cel', 'Celular'), fixo('cc-ele', 'Eletro'), novo('cc-ins', 'Insumos'), fixo('cc-mala', 'Mala')]
  for (let i = 1; i <= extras; i++) centros.push(novo(`cc-x${i}`, `Extra ${String(i).padStart(4, '0')}`))
  const estado = { centros, calls: [], uso: {}, pendente: null, seq: 0 }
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
    let m = /^\/api\/centros-custo\/([^/]+)\/tabela-precos$/.exec(url)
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
  // ---------------------------------------------------------------- o código: a peça, não outra
  assert.match(fontePagina, /from '~\/composables\/useSelecaoLote'/, 'usa a peça da M-550')
  assert.match(fontePagina, /url: '\/api\/centros-custo\/excluir-varios'/, 'a rota NOVA de lote, separada da de produto_cadastros')
  assert.match(fontePagina, /pode: isAdmin,\s*dica: 'Só administrador',/)
  assert.match(fontePagina, /singular: 'centro de custo',\s*plural: 'centros de custo',\s*genero: 'o',/)
  assert.doesNotMatch(fontePagina, /guardarEntrePaginas|extras:/, 'não guarda seleção; sem extras')
  assert.doesNotMatch(fontePagina, /pedirExclusao|confirmarExclusao|data-janela="excluir"|\/uso`/, 'saiu a lixeira de um por vez')
  assert.doesNotMatch(fontePagina, /bling/i, 'sem citar o sistema de hoje')
  // A rota de verdade: a mesma URL dos dois modos, com o LoteIn (respeita o "só conferir").
  const router = ler('../../api/app/routers/centros_custo.py')
  assert.match(router, /@router\.post\("\/excluir-varios"\)\s*async def excluir_varios\(\s*body: LoteIn,\s*admin: Annotated\[User, Depends\(require_admin\)\]/)
  assert.ok(router.includes('DETALHE_FIXO = "fixo, não pode sair"') && router.includes('DETALHE_SEM_USO = "sem uso"'), 'as frases do dublê são as da rota')

  // ---------------------------------------------------------------- (a) sem Ações, a caixinha, o contador
  {
    const t = await montar()
    assert.deepEqual([...t.el.querySelectorAll('thead th')].map(texto), ['', 'Nome', 'Vendas', 'Compras', 'Tabela de contas'], 'sem Ações; a caixinha na frente (M-674: + Compras)')
    assert.equal(t.$('thead th').getAttribute('aria-label'), 'Seleção')
    assert.equal(t.$('[data-acao="editar"]'), null, 'sem lápis')
    assert.equal(t.$('[data-acao="excluir"]'), null, 'sem a lixeira de um por vez')
    assert.deepEqual(t.linhas(), ['Celular', 'Eletro', 'Insumos', 'Mala'], 'A–Z como antes')
    assert.equal(t.el.querySelectorAll('tr[data-centro] td[data-coluna="selecao"] input[data-selecionar]').length, 4, 'caixinha nas 4 linhas')
    assert.equal(t.contador(), '4 centros de custo · 0 selecionados')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'sem marcadas, sem "×"')
    // A barra: Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | contador.
    const barra = t.$('[data-cadastros-barra]')
    const ordem = ['atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'].map((a) => [...barra.querySelectorAll('[data-acao]')].findIndex((b) => b.dataset.acao === a))
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), `ordem da barra: ${ordem}`)
    assert.ok(barra.querySelector('[data-contador]'), 'o contador na barra')
    assert.equal(t.$('[data-acao="novo-cadastro"]'), null, 'o + Novo cadastro sai')
    const inc = t.$('[data-acao="incluir"]')
    assert.equal(texto(inc), 'Incluir')
    assert.doesNotMatch(inc.className, /btn-primary/, '+ Incluir branco')
    assert.match(t.$('[data-acao="atualizar"]').className, /btn-primary/, 'Atualizar como antes')
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled, 'sem marcadas: lixeira desligada')
    // A caixinha Vendas segue como antes: marcada e travada nos fixos.
    assert.ok(t.linhaDe('Celular').querySelector('[data-acao="tabela-precos"]').checked)
    assert.ok(t.linhaDe('Celular').querySelector('[data-acao="tabela-precos"]').disabled)
    assert.equal(texto(t.linhaDe('Insumos').querySelector('[data-coluna="tabela-contas"]')), '—')
    t.fechar()
  }

  // ---------------------------------------------------------------- (b) + Incluir duas vezes; (c) os 2 saem
  {
    const t = await montar()
    await t.incluir('Teste CC 1')
    await t.incluir('Teste CC 2')
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'POST' && c.url === '/api/centros-custo').map((c) => c.body), [{ nome: 'Teste CC 1' }, { nome: 'Teste CC 2' }])
    assert.equal(t.contador(), '6 centros de custo · 0 selecionados')
    assert.deepEqual(t.linhas(), ['Celular', 'Eletro', 'Insumos', 'Mala', 'Teste CC 1', 'Teste CC 2'])

    await t.clicar(t.caixa('Teste CC 1'))
    await t.clicar(t.caixa('Teste CC 2'))
    assert.equal(t.contador(), '6 centros de custo · 2 selecionados')
    assert.ok(t.$('[data-acao="limpar-selecao"]'), 'com marcadas, o "×"')
    // A janela: o detalhe de cada um vem do servidor (o "só conferir"); o Excluir só liga depois.
    const lento = (() => { let r; const p = new Promise((x) => { r = x }); return { p, r } })()
    t.srv.estado.pendente = lento.p
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionados')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir os 2 centros de custo marcados?')
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled, 'Excluir desligado até o detalhe chegar')
    assert.ok(t.naJanela('[data-aviso="detalhe-carregando"]'))
    assert.equal(t.naJanela('[data-aviso="livre"]'), null)
    t.srv.estado.pendente = null
    lento.r()
    await esperar()
    assert.deepEqual(t.listaJanela(), ['Teste CC 1 — sem uso', 'Teste CC 2 — sem uso'])
    assert.equal(texto(t.naJanela('[data-aviso="livre"]')), 'Ninguém usa estes centros de custo.', 'o texto de antes')
    assert.equal(texto(t.naJanela('[data-acao="confirmar-selecao"]')), 'Excluir')
    assert.ok(!t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    assert.deepEqual(t.posts(true).map((c) => c.body), [{ ids: ['cc-n1', 'cc-n2'], so_conferir: true }], 'a janela só consulta')
    assert.equal(t.posts(false).length, 0, 'nada excluído antes do Excluir')
    const antes = t.leituras()
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.deepEqual(t.posts(false).map((c) => c.body), [{ ids: ['cc-n1', 'cc-n2'], confirmados: ['cc-n1', 'cc-n2'], vistos: { 'cc-n1': 'sem uso', 'cc-n2': 'sem uso' } }])
    assert.equal(t.resultado(), '2 excluídos.')
    assert.equal(t.leituras(), antes + 1, 'relê depois')
    assert.deepEqual(t.linhas(), ['Celular', 'Eletro', 'Insumos', 'Mala'])
    assert.equal(t.contador(), '4 centros de custo · 0 selecionados')
    // Um só: a pergunta de antes ("Excluir “Nome”?") e "Ninguém usa este centro de custo.".
    await t.incluir('Teste CC 1')
    await t.clicar(t.caixa('Teste CC 1'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir “Teste CC 1”?')
    assert.equal(texto(t.naJanela('[data-aviso="livre"]')), 'Ninguém usa este centro de custo.')
    // Cancelar não apaga nada.
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.posts(false).length, 1, 'Cancelar não manda nada')
    assert.deepEqual(t.marcadas(), ['Teste CC 1'])
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '1 excluído.')
    assert.equal(t.linhaDe('Teste CC 1'), null)
    t.fechar()
  }

  // ---------------------------------------------------------------- (d) Celular + Teste CC 3
  {
    const t = await montar()
    await t.incluir('Teste CC 3')
    await t.clicar(t.caixa('Celular'))
    await t.clicar(t.caixa('Teste CC 3'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    // 1ª chamada: só a consulta, com os dois ids; nada sai.
    assert.deepEqual(t.posts().map((c) => c.body), [{ ids: ['cc-cel', 'cc-n1'], so_conferir: true }])
    assert.deepEqual(t.listaJanela(), [`Celular — ${FIXO}`, 'Teste CC 3 — sem uso'])
    assert.equal(t.naJanela('[data-aviso="livre"]'), null, 'com um fixo, o detalhe de cada um diz')
    assert.ok(t.linhaDe('Celular') && t.linhaDe('Teste CC 3'), 'os dois continuam lá')
    assert.ok(t.srv.estado.centros.some((c) => c.id === 'cc-cel') && t.srv.estado.centros.some((c) => c.id === 'cc-n1'))
    // 2ª: a exclusão com os mesmos ids. O Teste CC 3 sai; o Celular é recusado e segue marcado.
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.posts(false).map((c) => c.body.ids), [['cc-cel', 'cc-n1']])
    assert.equal(t.resultado(), '1 excluído; 1 recusado:')
    assert.deepEqual(t.recusados(), [`Celular: ${FIXO}`], 'o motivo do recusado')
    assert.equal(t.linhaDe('Teste CC 3'), null)
    assert.deepEqual(t.marcadas(), ['Celular'], 'o recusado segue marcado')
    assert.equal(t.contador(), '4 centros de custo · 1 selecionado')
    // Celular, Tabela de contas e Vendas iguais.
    const cel = t.linhaDe('Celular')
    assert.equal(texto(cel.querySelector('[data-coluna="tabela-contas"]')), 'Contas Celular')
    assert.ok(cel.querySelector('[data-acao="tabela-precos"]').checked)
    t.fechar()
  }

  // ---------------------------------------------------------------- (e) Teste CC 4 em uso
  {
    const t = await montar()
    await t.incluir('Teste CC 4')
    t.srv.estado.uso['cc-n1'] = '1 produto com este centro na tela Estoque'
    await t.clicar(t.caixa('Teste CC 4'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), ['Teste CC 4 — em uso em 1 produto com este centro na tela Estoque'])
    assert.equal(t.naJanela('[data-aviso="livre"]'), null)
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '0 excluídos; 1 recusado:')
    assert.deepEqual(t.recusados(), ['Teste CC 4: em uso em 1 produto com este centro na tela Estoque'])
    assert.ok(t.linhaDe('Teste CC 4'), 'não saiu')
    assert.deepEqual(t.marcadas(), ['Teste CC 4'], 'segue marcado')
    // Sem o uso de teste, sai.
    delete t.srv.estado.uso['cc-n1']
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '1 excluído.')
    assert.equal(t.linhaDe('Teste CC 4'), null)
    t.fechar()
  }

  // ---------------------------------------------------------------- (f) a caixinha Vendas; (g) clicar edita
  {
    const t = await montar()
    await t.incluir('Teste CC 5')
    const vendas = () => t.linhaDe('Teste CC 5').querySelector('[data-acao="tabela-precos"]')
    assert.ok(!vendas().checked && !vendas().disabled)
    await t.clicar(vendas())
    const patch = t.srv.estado.calls.filter((c) => c.metodo === 'PATCH')
    assert.deepEqual(patch, [{ url: '/api/centros-custo/cc-n1/tabela-precos', metodo: 'PATCH', body: { tabela_precos: true } }], 'grava como antes')
    assert.ok(vendas().checked)
    assert.equal(texto(t.linhaDe('Teste CC 5').querySelector('[data-coluna="tabela-contas"]')), 'Contas Teste CC 5')
    assert.deepEqual(t.marcadas(), [], 'a caixinha Vendas não marca a linha')
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'nem abre a janela')
    assert.equal(t.janela(), null)
    // Desmarcar Vendas e excluir: nada "Teste CC" fica.
    await t.clicar(vendas())
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'PATCH').at(-1).body, { tabela_precos: false })
    assert.ok(!vendas().checked)
    assert.equal(t.$('[data-janela="cadastro"]'), null)
    await t.clicar(t.caixa('Teste CC 5'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '1 excluído.')
    assert.ok(!t.srv.estado.centros.some((c) => /Teste CC/.test(c.nome)))

    // (g) Clicar no Nome abre a edição; na Tabela de contas também; Enter na linha também.
    await t.clicar(t.linhaDe('Insumos').querySelector('[data-coluna="nome"]'))
    assert.equal(texto(t.$('[data-janela="cadastro"] h3')), 'Editar centro de custo')
    assert.equal(t.$('[data-campo="cadastro-nome"]').value, 'Insumos')
    await t.clicar(t.$('[data-janela="cadastro"] button[title="Fechar"]'))
    await t.clicar(t.linhaDe('Eletro').querySelector('[data-coluna="tabela-contas"]'))
    assert.equal(texto(t.$('[data-janela="cadastro"] h3')), 'Editar centro de custo')
    assert.ok(t.$('[data-aviso="fixo"]'), 'o fixo: o aviso de hoje, sem Salvar')
    assert.equal(t.$('[data-acao="salvar-cadastro"]'), null)
    await t.clicar(t.$('[data-janela="cadastro"] button[title="Fechar"]'))
    t.linhaDe('Mala').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    assert.equal(t.$('[data-campo="cadastro-nome"]')?.value, 'Mala', 'Enter na linha edita')
    await t.clicar(t.$('[data-janela="cadastro"] button[title="Fechar"]'))
    // A caixinha de seleção só marca (não abre a edição).
    await t.clicar(t.caixa('Insumos'))
    assert.equal(t.$('[data-janela="cadastro"]'), null)
    assert.deepEqual(t.marcadas(), ['Insumos'])
    // Renomear pelo lápis segue como antes.
    await t.clicar(t.linhaDe('Insumos').querySelector('[data-coluna="nome"]'))
    const campo = t.$('[data-campo="cadastro-nome"]')
    campo.value = 'Insumos 2'
    campo.dispatchEvent(new window.Event('input', { bubbles: true }))
    await esperar()
    await t.clicar('[data-acao="salvar-cadastro"]')
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'PATCH').at(-1), { url: '/api/centros-custo/cc-ins', metodo: 'PATCH', body: { nome: 'Insumos 2' } })
    assert.ok(t.linhaDe('Insumos 2'))
    t.fechar()
  }

  // ---------------------------------------------------------------- (h) Selecionar todos, ×, Atualizar
  {
    const t = await montar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '4 centros de custo · 4 selecionados')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '4 centros de custo · 0 selecionados', 'o × limpa')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.posts().length, 0, 'nada foi ao servidor')
    await t.clicar(t.caixa('Mala'))
    assert.equal(t.contador(), '4 centros de custo · 1 selecionado')
    const antes = t.leituras()
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.leituras(), antes + 1, 'o Atualizar relê')
    assert.equal(t.contador(), '4 centros de custo · 0 selecionados', 'e limpa a seleção')
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }

  // ---------------------------------------------------------------- (i) 1.001 marcados
  {
    const t = await montar({ extras: 997 })
    assert.equal(t.contador(), '1.001 centros de custo · 0 selecionados')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 centros de custo · 1.001 selecionados')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), MOTIVO_LIMITE)
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    assert.equal(t.posts().length, 0, 'nem a consulta')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  // ---------------------------------------------------------------- (j) quem não é administrador
  {
    const t = await montar({ role: 'user' })
    assert.equal(t.contador(), '4 centros de custo · 0 selecionados', 'vê a sub-aba como hoje')
    const inc = t.$('[data-acao="incluir"]')
    assert.ok(inc.disabled)
    assert.equal(inc.title, 'Só administrador')
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Só administrador')
    assert.ok([...t.el.querySelectorAll('input[data-selecionar]')].every((i) => i.disabled), 'caixinhas desligadas')
    assert.equal(t.$('[data-caixa-selecao]').title, 'Só administrador')
    await t.clicar(t.caixa('Insumos'))
    assert.deepEqual(t.marcadas(), [])
    await t.clicar(t.linhaDe('Insumos').querySelector('[data-coluna="nome"]'))
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'a linha não abre')
    assert.equal(t.linhaDe('Insumos').getAttribute('tabindex'), null)
    // A caixinha Vendas como hoje: travada, com a dica de hoje.
    const vendas = t.linhaDe('Insumos').querySelector('[data-acao="tabela-precos"]')
    assert.ok(vendas.disabled)
    assert.equal(vendas.closest('td').title, 'Só o administrador marca ou desmarca.')
    assert.equal(t.srv.estado.calls.filter((c) => c.metodo !== 'GET').length, 0, 'nada vai ao servidor')
    // O servidor recusa a rota de lote dele (mesmo chamada direto).
    await assert.rejects(t.srv.api('/api/centros-custo/excluir-varios', { method: 'POST', body: { ids: ['cc-ins'], so_conferir: true } }), (e) => e.data.detail.code === 'admin_only')
    t.fechar()
  }
  console.log('cadastro-centro-custo-lote-m552: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
