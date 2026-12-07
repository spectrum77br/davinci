// Run from apps/web: node tests/cadastro-origem-fiscal-lote-m553.cjs
// M-553 (Harry 06/12/2026, pedido do dono): Cadastros › Origem fiscal inclui e exclui como Estoque ›
// Produtos, com a peça comum da M-550. A página DE VERDADE (pages/cadastro-origem-fiscal.vue, o setup e
// o template compilados) montada num DOM do jsdom, com o topo de Cadastros, a barra, a caixinha e o
// resultado da peça de verdade; o servidor é de mentira (só dados FALSOS, nenhuma rede), conferindo
// como as rotas da M-532 e a POST /api/origens-fiscais/excluir-varios (a 0 nunca sai, mesmo em uso;
// depois, o uso; o "só conferir" devolve o uso de cada uma). O Código vai de 0 a 8 (a rota e o banco
// recusam o 9): a "9 de teste" do pedido vira aqui uma origem de 0 a 8 sem uso no servidor falso.
// Os casos do pedido:
//  (a) sem Ações, caixinha nas 9 linhas, "9 origens · 0 selecionadas";
//  (b) + Incluir cria a linha; Cancelar some com ela; o 9 é recusado pelo servidor (a linha fica com
//      o aviso); uma origem que falta (8) entra: "9 origens";
//  (c) editar a Descrição grava e volta igual ao reler; a seleção não muda;
//  (d) marcar uma livre e a 0: a janela mostra o uso e o Excluir só liga depois dele; Excluir: a
//      livre sai, a 0 fica com "Origem 0 não pode ser excluída" (não "Em uso") e segue marcada; uma
//      só: a pergunta da lixeira de hoje;
//  (e) origem com 1 produto de teste: recusada "Em uso por 1 produto" e segue marcada; o produto de
//      volta na 0: sai;
//  (f) busca "Estrangeira" + Selecionar todos: 1, 2, 6 e 7, "4 origens · 4 selecionadas"; o ×
//      limpa; marcar a 1 e trocar a busca limpa; nada excluído;
//  (g) 1.001 marcadas: a janela avisa e não liga o Excluir; quem não é administrador vê tudo
//      desligado ("Só administrador"). E o Atualizar e o filtro do Layout limpam a seleção.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'localStorage']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
// O jsdom não rola: o "+ Incluir" leva a moldura para o alto (scrollTo).
window.HTMLElement.prototype.scrollTo = function scrollTo() {}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- os módulos e componentes
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// O menu do Layout aparece sempre (para clicar no "Filtrar").
const passa = (nome) => ({ name: nome, setup: (_, { slots }) => () => slots.default?.() })
const reka = new Proxy({}, { get: (_, nome) => passa(String(nome)) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome === '~/lib/date') return { isoToday: () => '2026-12-06' }
  if (nome === '~/assets/css/ordemColunas.css') return {}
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

// A página: o setup (com os globais do Nuxt passados à mão) e o template, compilados.
const arqPagina = path.join(__dirname, '../pages/cadastro-origem-fiscal.vue')
const fontePagina = fs.readFileSync(arqPagina, 'utf8')
const pagina = (() => {
  const { descriptor, errors } = parse(fontePagina, { filename: arqPagina })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id: 'origem-fiscal-m553' })
  const tp = compileTemplate({
    source: descriptor.template.content,
    filename: arqPagina,
    id: 'origem-fiscal-m553',
    compilerOptions: { isTS: true, bindingMetadata: sc.bindings },
  })
  assert.deepEqual(tp.errors, [])
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  return { codigo: transpile(sc.content), render: tmod.exports.render }
})()

// ---------------------------------------------------------------- o servidor de mentira
// As 9 do cadastro da M-532 (a carga da migration 0581).
const DESCRICOES = [
  'Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8',
  'Estrangeira - Importação direta, exceto a indicada no código 6',
  'Estrangeira - Adquirida no mercado interno, exceto a indicada no código 7',
  'Nacional, mercadoria ou bem com Conteúdo de Importação superior a 40% e inferior ou igual a 70%',
  'Nacional, cuja produção tenha sido feita em conformidade com os processos produtivos básicos de que tratam as legislações citadas nos Ajustes',
  'Nacional, mercadoria ou bem com Conteúdo de Importação inferior ou igual a 40%',
  'Estrangeira - Importação direta, sem similar nacional, constante em lista da CAMEX',
  'Estrangeira - Adquirida no mercado interno, sem similar nacional, constante em lista da CAMEX',
  'Nacional, mercadoria ou bem com Conteúdo de Importação superior a 70%',
]
const nome = (c) => `${c} - ${DESCRICOES[c]}`
const MOTIVO_LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const ZERO = 'Origem 0 não pode ser excluída'
const emUso = (n) => `Em uso por ${n === 1 ? '1 produto' : `${n} produtos`}`
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { statusCode: status, data: { detail } })

function servidor({ codigos = [0, 1, 2, 3, 4, 5, 6, 7, 8], uso = { 0: 2133 }, admin = true, extras = 0 } = {}) {
  const estado = {
    origens: codigos.map((c) => ({ codigo: c, descricao: DESCRICOES[c] })),
    uso: { ...uso },
    calls: [],
    pendente: null,
    conferirFalha: null,
  }
  // Linhas falsas a mais, só para o limite de 1.000 da tela.
  for (let i = 0; i < extras; i++) estado.origens.push({ codigo: 100 + i, descricao: `Falsa ${i}` })
  const saida = (o) => {
    const n = estado.uso[o.codigo] ?? 0
    return { codigo: String(o.codigo), descricao: o.descricao, texto: `${o.codigo} - ${o.descricao}`, produtos: n, pode_excluir: o.codigo !== 0 && !n }
  }
  // As travas da exclusão de hoje, nesta ordem: a 0 (mesmo em uso), depois o uso.
  const trava = (o) => (o.codigo === 0 ? ZERO : estado.uso[o.codigo] ? emUso(estado.uso[o.codigo]) : null)
  function excluirVarios(body) {
    const ids = body.ids.map(String)
    if (ids.length > 1000) {
      const recusados = ids.map((id) => ({ id, nome: id, motivo: MOTIVO_LIMITE }))
      return body.so_conferir ? { detalhes: {}, recusados } : { excluidos: [], recusados, notas: [] }
    }
    const detalhes = {}
    const recusados = []
    const excluidos = []
    for (const id of ids) {
      const o = estado.origens.find((x) => String(x.codigo) === id)
      if (!o) { recusados.push({ id, nome: id, motivo: `A origem fiscal ${id} não está no cadastro: ela pode ter sido excluída.` }); continue }
      const t = trava(o)
      if (body.so_conferir) { detalhes[id] = t ?? 'Sem uso'; continue }
      if (t) recusados.push({ id, nome: `${o.codigo} - ${o.descricao}`, motivo: t })
      else excluidos.push(id)
    }
    if (body.so_conferir) return { detalhes, recusados }
    estado.origens = estado.origens.filter((o) => !excluidos.includes(String(o.codigo)))
    return { excluidos, recusados, notas: [] }
  }
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    estado.calls.push({ url, metodo, body: opts.body ? JSON.parse(JSON.stringify(opts.body)) : undefined })
    if (metodo === 'GET' && url === '/api/origens-fiscais') {
      const origens = [...estado.origens].sort((a, b) => a.codigo - b.codigo).map(saida)
      return { origens, total: origens.length, pode_editar: admin }
    }
    if (metodo === 'POST' && url === '/api/origens-fiscais/excluir-varios') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      if (estado.pendente) await estado.pendente
      if (opts.body.so_conferir && estado.conferirFalha) throw estado.conferirFalha
      return excluirVarios(opts.body)
    }
    if (metodo === 'POST' && url === '/api/origens-fiscais') {
      const c = Number(opts.body.codigo)
      if (!/^\d$/.test(String(opts.body.codigo)) || c > 8) throw recusa(400, { code: 'codigo_invalido', message: 'O Código da origem fiscal vai de 0 a 8.' })
      if (estado.origens.some((o) => o.codigo === c)) throw recusa(409, { code: 'origem_repetida', message: `Já existe a origem fiscal ${c}.` })
      const o = { codigo: c, descricao: opts.body.descricao }
      estado.origens.push(o)
      return saida(o)
    }
    const m = /^\/api\/origens-fiscais\/(\d+)$/.exec(url)
    if (metodo === 'PATCH' && m) {
      const o = estado.origens.find((x) => x.codigo === Number(m[1]))
      o.descricao = opts.body.descricao
      return saida(o)
    }
    throw recusa(404, 'not_found')
  }
  return { estado, api }
}

const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()
const adiado = () => { let r; const p = new Promise((x) => { r = x }); return { p, r } }

async function montar({ role = 'admin', ...opcoes } = {}) {
  const srv = servidor({ admin: role === 'admin', ...opcoes })
  const ajudas = []
  const g = {
    definePageMeta: () => {},
    useApi: () => ({ api: srv.api }),
    useAjuda: (a) => ajudas.push(a),
    useIsAdmin: () => Vue.computed(() => role === 'admin'),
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
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const linha = (c) => $(`tbody tr[data-linha="${c}"]`)
  const caixa = (c) => linha(c)?.querySelector('input[data-selecionar]')
  const linhas = () => [...el.querySelectorAll('tbody tr[data-linha]')].map((tr) => tr.dataset.linha)
  const marcadas = () => [...el.querySelectorAll('tbody tr[data-linha]')].filter((tr) => tr.querySelector('input[data-selecionar]')?.checked).map((tr) => tr.dataset.linha)
  const contador = () => texto($('[data-contador]')?.firstChild)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const listaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') ?? [])].map(texto)
  const resultado = () => $('[data-aviso="resultado-selecao"]')
  const recusadas = () => [...(resultado()?.querySelectorAll('[data-lista-recusados] li') ?? [])].map(texto)
  const posts = (so = null) => srv.estado.calls.filter((c) => c.url.endsWith('/excluir-varios') && (so === null || !!c.body.so_conferir === so))
  const leituras = () => srv.estado.calls.filter((c) => c.metodo === 'GET').length
  const digitar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new Event('input', { bubbles: true }))
    await esperar()
  }
  return {
    el, $, clicar, linha, caixa, linhas, marcadas, contador, janela, naJanela, listaJanela, resultado, recusadas, posts, leituras, digitar, srv, ajudas,
    buscar: (t) => digitar($('[data-campo="busca"]'), t),
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}

;(async () => {
  // ---------------------------------------------------------------- o código: a peça, não outra
  assert.match(fontePagina, /from '~\/composables\/useSelecaoLote'/, 'usa a peça da M-550')
  assert.doesNotMatch(fontePagina, /todasSelecionadas|alternarSelecao|new Set<string>\(\)\s*\)\s*\/\/ sele/, 'sem seleção própria')
  assert.match(fontePagina, /url: `\$\{ROTA\}\/excluir-varios`/, 'a rota de lote da própria origem fiscal')
  assert.match(fontePagina, /pode: podeEditar,\s*dica: 'Só administrador',/)
  assert.match(fontePagina, /limparAo: \[busca, \(\) => JSON\.stringify\(filtros\)\]/, 'busca e filtro limpam')
  assert.doesNotMatch(fontePagina, /bling/i, 'sem citar o sistema de hoje')
  assert.doesNotMatch(fontePagina, /Trash2|data-acao="excluir"|confirm\(|method: 'DELETE'/, 'sem lixeira por linha')

  // ---------------------------------------------------------------- (a) sem Ações, caixinha nas 9
  {
    const t = await montar()
    assert.deepEqual([...t.el.querySelectorAll('thead th')].map(texto), ['', 'Código', 'Descrição'], 'sem Ações, a caixinha na frente')
    assert.deepEqual(t.linhas(), ['0', '1', '2', '3', '4', '5', '6', '7', '8'])
    for (const c of t.linhas()) {
      const cx = t.caixa(c)
      assert.ok(cx && !cx.disabled && !cx.checked, `caixinha na ${c}`)
      assert.equal(cx.getAttribute('aria-label'), `Selecionar ${nome(Number(c))}`)
      assert.equal(t.linha(c).querySelectorAll('td').length, 3, 'caixinha, Código e Descrição')
    }
    assert.equal(t.contador(), '9 origens · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'sem marcadas, sem "×"')
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled, 'sem marcadas: lixeira desligada')
    assert.equal(t.$('tbody [data-acao="excluir"]'), null)
    // A barra: Buscar | Layout | Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | contador.
    const barra = t.$('[data-cadastros-barra]')
    const nos = [...barra.querySelectorAll('[data-campo="busca"], [data-acao], [data-contador]')]
    const posicao = (s) => nos.findIndex((n) => n.matches(s))
    const ordem = ['[data-campo="busca"]', '[data-acao="layout"]', '[data-acao="excel"]', '[data-acao="atualizar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]'].map(posicao)
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), `ordem da barra: ${ordem}`)
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(texto(incluir), 'Incluir')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', '+ Incluir branco')
    assert.ok(!incluir.disabled)
    assert.equal(t.$('[data-acao="nova-origem"]'), null, 'o "Nova origem" sai')
    // Clicar na caixinha só marca (não entra na Descrição) e o × aparece; o × limpa.
    await t.clicar(t.caixa('3'))
    assert.deepEqual(t.marcadas(), ['3'])
    assert.equal(t.contador(), '9 origens · 1 selecionada')
    assert.notEqual(document.activeElement?.getAttribute('aria-label'), 'Descrição da origem 3', 'a caixinha não edita')
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo !== 'GET'), [])
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.contador(), '9 origens · 0 selecionadas')
    // A ajuda da tela fala da caixinha e da lixeira, não mais da lixeira por linha.
    const itens = t.ajudas[0].conteudo.flatMap((s) => s.itens)
    assert.match(itens.find((i) => i.termo === 'Lixeira').texto, /A 0, a do produto novo, nunca sai/)
    assert.ok(itens.some((i) => i.termo === '+ Incluir'))
    t.fechar()
  }

  // ---------------------------------------------------------------- (b) + Incluir; o 9 não entra
  {
    const t = await montar()
    await t.clicar('[data-acao="incluir"]')
    assert.equal(t.linhas()[0], 'novo', 'a linha nova no alto')
    assert.equal(t.linha('novo').querySelector('input[data-selecionar]'), null, 'a linha nova sem caixinha')
    assert.ok(t.$('[data-acao="incluir"]').disabled, 'uma linha nova por vez')
    assert.equal(t.contador(), '9 origens · 0 selecionadas', 'a linha nova não conta')
    const descricao = t.linha('novo').querySelector('[data-celula="descricao"]')
    assert.ok(descricao.querySelector('[data-acao="salvar"]') && descricao.querySelector('[data-acao="cancelar"]'), 'Salvar e Cancelar na célula da Descrição')
    await t.clicar(t.linha('novo').querySelector('[data-acao="cancelar"]'))
    assert.equal(t.linha('novo'), null, 'Cancelar some com a linha')
    // O 9 (o pedido): o servidor recusa (0 a 8); a linha fica, com o aviso.
    await t.clicar('[data-acao="incluir"]')
    await t.digitar(t.linha('novo').querySelector('[data-celula="codigo"] input'), '9')
    await t.digitar(t.linha('novo').querySelector('[data-celula="descricao"] input'), 'TESTE APAGAR')
    await t.clicar(t.linha('novo').querySelector('[data-acao="salvar"]'))
    assert.equal(texto(t.$('[role="alert"]')), 'O Código da origem fiscal vai de 0 a 8.')
    assert.ok(t.linha('novo'), 'a linha nova continua')
    assert.equal(t.contador(), '9 origens · 0 selecionadas')
    t.fechar()
  }
  {
    // Uma origem que falta (a 8) entra pela linha nova: "9 origens".
    const t = await montar({ codigos: [0, 1, 2, 3, 4, 5, 6, 7] })
    assert.equal(t.contador(), '8 origens · 0 selecionadas')
    await t.clicar('[data-acao="incluir"]')
    await t.digitar(t.linha('novo').querySelector('[data-celula="codigo"] input'), '8')
    await t.digitar(t.linha('novo').querySelector('[data-celula="descricao"] input'), 'TESTE APAGAR')
    await t.clicar(t.linha('novo').querySelector('[data-acao="salvar"]'))
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'POST').map((c) => c.body), [{ codigo: '8', descricao: 'TESTE APAGAR' }])
    assert.equal(t.linha('novo'), null)
    assert.equal(t.contador(), '9 origens · 0 selecionadas')
    assert.equal(texto(t.linha('8').querySelector('[data-celula="descricao"]')), 'TESTE APAGAR')

    // ------------------------------------------------------------ (c) editar a Descrição
    await t.clicar(t.caixa('8'))
    const campo = t.linha('8').querySelector('[data-celula="descricao"] input')
    campo.dispatchEvent(new FocusEvent('focus'))
    assert.equal(campo.value, 'TESTE APAGAR')
    campo.value = 'TESTE APAGAR 2'
    campo.dispatchEvent(new FocusEvent('blur'))
    await esperar()
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'PATCH').map((c) => [c.url, c.body]), [['/api/origens-fiscais/8', { descricao: 'TESTE APAGAR 2' }]])
    assert.deepEqual(t.marcadas(), ['8'], 'editar não mexe na seleção')
    // Atualizar: lê de novo (a Descrição volta igual) e limpa a seleção.
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(texto(t.linha('8').querySelector('[data-celula="descricao"]')), 'TESTE APAGAR 2')
    assert.deepEqual(t.marcadas(), [], 'o Atualizar limpa')
    assert.equal(t.contador(), '9 origens · 0 selecionadas')
    t.fechar()
  }

  // ---------------------------------------------------------------- (d) a livre e a 0
  {
    const t = await montar()
    await t.clicar(t.caixa('8'))
    await t.clicar(t.caixa('0'))
    assert.equal(t.contador(), '9 origens · 2 selecionadas')
    assert.ok(!t.$('[data-acao="excluir-selecionados"]').disabled)
    // A janela: o uso de cada uma vem do servidor (o "só conferir"); o Excluir só liga depois.
    const lento = adiado()
    t.srv.estado.pendente = lento.p
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir as 2 origens fiscais marcadas?')
    assert.deepEqual(t.listaJanela(), [nome(0), nome(8)])
    assert.ok(t.naJanela('[data-aviso="detalhe-carregando"]'))
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled, 'Excluir desligado até o uso chegar')
    t.srv.estado.pendente = null
    lento.r()
    await esperar()
    assert.deepEqual(t.listaJanela(), [`${nome(0)} — ${ZERO}`, `${nome(8)} — Sem uso`])
    assert.equal(texto(t.naJanela('[data-acao="confirmar-selecao"]')), 'Excluir')
    assert.ok(!t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    assert.deepEqual(t.posts(true).map((c) => c.body), [{ ids: ['0', '8'], so_conferir: true }])
    const antes = t.leituras()
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.deepEqual(t.posts(false).map((c) => c.body), [{ ids: ['0', '8'], confirmados: ['0', '8'], vistos: { 0: ZERO, 8: 'Sem uso' } }])
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída; 1 recusada:')
    assert.deepEqual(t.recusadas(), [`${nome(0)}: ${ZERO}`], 'a 0 com a trava dela, não "Em uso"')
    assert.equal(t.leituras(), antes + 1, 'relê depois')
    assert.equal(t.linha('8'), null, 'a 8 saiu')
    assert.deepEqual(t.marcadas(), ['0'], 'a 0 segue marcada')
    assert.equal(t.contador(), '8 origens · 1 selecionada')
    // Uma só: a pergunta da lixeira de hoje e o uso dela.
    await t.clicar('[data-acao="limpar-selecao"]')
    await t.clicar(t.caixa('5'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), `Excluir a origem fiscal ${nome(5)}?`)
    assert.deepEqual(t.listaJanela(), [`${nome(5)} — Sem uso`])
    // Cancelar não apaga nada.
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.posts(false).length, 1)
    assert.deepEqual(t.marcadas(), ['5'])
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(t.contador(), '7 origens · 0 selecionadas')
    assert.deepEqual(t.linhas(), ['0', '1', '2', '3', '4', '6', '7'])
    // O × do aviso fecha o resultado.
    await t.clicar(t.resultado().querySelector('[data-acao="fechar-resultado"]'))
    assert.equal(t.resultado(), null)
    t.fechar()
  }
  {
    // O uso que não chega (erro do servidor): o Excluir não liga; tentar de novo traz o uso.
    const t = await montar()
    t.srv.estado.conferirFalha = recusa(500, 'erro')
    await t.clicar(t.caixa('4'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.naJanela('[data-aviso="detalhe-erro"]'))
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    t.srv.estado.conferirFalha = null
    await t.clicar(t.naJanela('[data-acao="detalhe-de-novo"]'))
    assert.deepEqual(t.listaJanela(), [`${nome(4)} — Sem uso`])
    assert.ok(!t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    assert.equal(t.posts(false).length, 0, 'nada excluído')
    t.fechar()
  }

  // ---------------------------------------------------------------- (e) produto de teste na origem
  {
    const t = await montar({ uso: { 0: 2133, 7: 1 } })
    await t.clicar(t.caixa('7'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), [`${nome(7)} — ${emUso(1)}`])
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '0 excluídas; 1 recusada:')
    assert.deepEqual(t.recusadas(), [`${nome(7)}: Em uso por 1 produto`])
    assert.deepEqual(t.marcadas(), ['7'], 'segue marcada')
    assert.equal(t.contador(), '9 origens · 1 selecionada')
    // O produto de volta na 0: a 7 sai.
    t.srv.estado.uso = { 0: 2134 }
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), [`${nome(7)} — Sem uso`])
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(t.linha('7'), null)
    assert.equal(t.contador(), '8 origens · 0 selecionadas')
    t.fechar()
  }

  // ---------------------------------------------------------------- (f) busca + Selecionar todos
  {
    const t = await montar()
    await t.buscar('Estrangeira')
    assert.deepEqual(t.linhas(), ['1', '2', '6', '7'])
    assert.equal(t.contador(), '4 origens · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), ['1', '2', '6', '7'])
    assert.equal(t.contador(), '4 origens · 4 selecionadas')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '4 origens · 0 selecionadas')
    // Marcar a 1 e trocar a busca: a seleção limpa (a 1 continua na tela, desmarcada).
    await t.clicar(t.caixa('1'))
    assert.equal(t.contador(), '4 origens · 1 selecionada')
    await t.buscar('Estrangeira - Importação')
    assert.deepEqual(t.linhas(), ['1', '6'])
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.contador(), '2 origens · 0 selecionadas')
    // Selecionar todos com a busca só marca as da tela; limpar a busca não as marca de novo.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), ['1', '6'])
    await t.buscar('')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.contador(), '9 origens · 0 selecionadas')
    // O filtro do Layout também limpa (e só vai ao servidor o que está na tela).
    await t.clicar(t.caixa('2'))
    await t.clicar(t.$('[data-layout-item="codigo"] button[aria-label="Filtrar: Código"]'))
    const opcao8 = [...t.$('[data-quadro="codigo"]').querySelectorAll('label')].find((l) => texto(l) === '8').querySelector('input')
    await t.clicar(opcao8)
    assert.deepEqual(t.linhas(), ['0', '1', '2', '3', '4', '5', '6', '7'])
    assert.deepEqual(t.marcadas(), [], 'o filtro limpa')
    assert.equal(t.contador(), '8 origens · 0 selecionadas')
    assert.equal(t.posts().length, 0, 'nada excluído')
    t.fechar()
  }

  // ---------------------------------------------------------------- (g) 1.001 marcadas e permissão
  {
    // Dados falsos: 1.001 linhas na tela (o cadastro de verdade tem 9).
    const t = await montar({ extras: 992 })
    assert.equal(t.contador(), '1.001 origens · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 origens · 1.001 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), MOTIVO_LIMITE)
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    assert.equal(t.posts().length, 0, 'nada vai ao servidor')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '1.001 origens · 0 selecionadas')
    t.fechar()
  }
  {
    // Quem não é administrador (não entra na página: middleware admin; e, se entrasse): tudo
    // desligado com a dica "Só administrador".
    assert.match(fontePagina, /middleware: \['admin'\]/)
    const t = await montar({ role: 'user' })
    assert.equal(t.contador(), '9 origens · 0 selecionadas')
    const incluir = t.$('[data-acao="incluir"]')
    assert.ok(incluir.disabled)
    assert.equal(incluir.title, 'Só administrador')
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    assert.ok(lixeira.disabled)
    assert.equal(lixeira.title, 'Só administrador')
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    assert.ok(t.linhas().every((c) => t.caixa(c).disabled))
    assert.equal(t.$('[data-caixa-selecao]').title, 'Só administrador')
    await t.clicar(t.caixa('5'))
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }

  console.log('cadastro-origem-fiscal-lote-m553: ok')
})().catch((e) => { console.error(e); process.exit(1) })
