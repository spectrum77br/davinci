// Run from apps/web: node tests/bancos-selecao-m554.cjs
// M-1068 (17/12/2026): a página virou Cadastros › Cadastros › Financeiro › Conta financeira
// (pages/cadastro-conta-financeira.vue; M-1119: a Categoria e o Banco pelos cadastros): o mesmo roteiro da M-554, com as linhas agrupadas por tipo
// (A–Z pelo Nome), o nome da conta financeira na janela ("7buyers · bmp"), "N contas financeiras · N
// selecionadas" e Salvar e Cancelar na célula da Ativa. As regras novas da tela: tests/bancos-sfc.cjs.
// M-554 (07/12/2026, pedido do dono): Cadastros › Banco inclui e exclui como Estoque › Produtos, com a
// peça comum da M-550. A página DE VERDADE (pages/bancos.vue, o setup e o template compilados)
// montada num DOM do jsdom, com o topo de Cadastros, a barra, a caixinha e o resultado da peça de
// verdade; o servidor é de mentira (só dados FALSOS, nenhuma rede), conferindo como a M-439 e a
// POST /api/bancos/excluir-varios (o "só conferir" devolve o uso de cada um: "sem uso" ou "em uso em
// 2 contas e 1 cota do Consórcio"; a exclusão recusa o em uso com a frase do DELETE de hoje).
// Os casos do pedido (o que dá para cobrir sem a produção):
//  (a) sem a lixeira por linha; caixinha em cada banco; "5 bancos · 0 selecionados";
//  (b) + Incluir (branco) abre a linha, também com coluna escondida no Layout; a caixinha da linha
//      nova vazia, Salvar e Cancelar na célula da Conta; cria TESTE PADRAO 1, 2 e 3 (agência 0000,
//      conta 0000-1): "8 bancos";
//  (c) a caixinha marca sem abrir campo; a Agência abre, grava ao sair, Esc cancela;
//  (d) o TESTE PADRAO 3 ligado a uma cota (no servidor de mentira);
//  (e) busca "TESTE PADRAO", Selecionar todos: a janela com "(sem uso)" e "(em uso em 1 cota do
//      Consórcio)", nomes "X de Empresa"; o Excluir só liga com os 3 detalhes; Cancelar não apaga;
//  (f) Excluir: "2 excluídos"; o 3 volta com a frase de hoje e segue marcado ("1 banco · 1
//      selecionado");
//  (g) o × limpa; Selecionar todos só os visíveis; mudar ou limpar a busca, o Filtrar do Layout e o
//      Atualizar limpam;
//  (h) quem não é administrador vê lixeira, caixinhas e + Incluir desligados ("Só administrador").
// E mais: o uso que não chega deixa o Excluir desligado; a recusa da rota toda volta como recusa
// (nada vai para o aviso da tela, os marcados seguem); 1.001 marcados: a janela avisa e não liga.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'localStorage']) {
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
// Os menus (reka-ui): o Layout aparece sempre (para clicar no "Filtrar"); o da Empresa só aberto,
// e o clique no gatilho abre/fecha como o de verdade (update:open).
const popover = {
  props: { open: { type: Boolean, default: true } },
  emits: ['update:open'],
  setup: (p, { slots, emit }) => {
    Vue.provide('popover', { aberto: () => p.open, alternar: () => emit('update:open', !p.open) })
    return () => slots.default?.()
  },
}
const gatilho = {
  inheritAttrs: false,
  setup: (_, { slots, attrs }) => {
    const pop = Vue.inject('popover')
    return () => Vue.h('span', { class: attrs.class, 'data-gatilho': '', onClick: () => pop.alternar() }, slots.default?.())
  },
}
const conteudo = { inheritAttrs: false, setup: (_, { slots, attrs }) => { const pop = Vue.inject('popover'); return () => (pop.aberto() ? Vue.h('div', attrs, slots.default?.()) : null) } }
const passa = { setup: (_, { slots }) => () => slots.default?.() }
const reka = { PopoverRoot: popover, PopoverTrigger: gatilho, PopoverPortal: passa, PopoverContent: conteudo }
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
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
const arqPagina = path.join(__dirname, '../pages/cadastro-conta-financeira.vue')
const fontePagina = fs.readFileSync(arqPagina, 'utf8')
const pagina = (() => {
  const { descriptor, errors } = parse(fontePagina, { filename: arqPagina })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id: 'bancos-m554' })
  const tp = compileTemplate({
    source: descriptor.template.content,
    filename: arqPagina,
    id: 'bancos-m554',
    compilerOptions: { isTS: true, bindingMetadata: sc.bindings },
  })
  assert.deepEqual(tp.errors, [])
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  return { codigo: transpile(sc.content), render: tmod.exports.render }
})()

// ---------------------------------------------------------------- o servidor de mentira
const EMPRESAS = [['e1', 'KIA'], ['e2', '7buyers'], ['e3', 'atlas']].map(([id, apelido]) => ({ id, apelido }))
// M-1067: a conta financeira (tipo banco, o nome "empresa · banco"). M-1119: a categoria "banco" e o
// banco do cadastro (a M-1118), pelos ids.
const CATEGORIAS = [{ id: 'k1', nome: 'banco', funciona_como: 'banco', ativa: true }]
const BANCOS_CAD = ['BMP', 'Itaú', 'Bradesco', 'Inter', 'Nubank', 'TESTE PADRAO 1', 'TESTE PADRAO 2', 'TESTE PADRAO 3']
  .map((nome) => ({ id: `cad-${nome}`, nome, categoria_id: 'k1', ativo: true }))
const conta = (id, company_id, banco, agencia, conta) => {
  const apelido = EMPRESAS.find((e) => e.id === company_id).apelido
  return { id, company_id, banco, agencia, conta, tipo: 'banco', nome: `${apelido} · ${banco}`.toLowerCase(), saldo_inicial: null, ativa: true, plataforma: null, store_info_id: null, categoria_id: 'k1', categoria: 'banco', funciona_como: 'banco', banco_cadastro_id: `cad-${banco}` }
}
const BANCOS = () => [
  conta('b1', 'e2', 'BMP', '0001', '1-1'),
  conta('b2', 'e1', 'Itaú', '1234', '56789-0'),
  conta('b3', 'e1', 'Bradesco', '20', '111-1'),
  conta('b4', 'e3', 'Inter', '1', '2'),
  conta('b5', 'e3', 'Nubank', '3', '4'),
]
const MOTIVO_LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { statusCode: status, data: { detail } })
const az = (a, b) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
// "2 contas e 1 cota do Consórcio" (como services/bancos._onde_em_uso; a parte com zero sai).
const onde = (u = {}) => [
  u.contas ? `${u.contas} conta${u.contas > 1 ? 's' : ''}` : '',
  u.cotas ? `${u.cotas} cota${u.cotas > 1 ? 's' : ''} do Consórcio` : '',
].filter(Boolean).join(' e ')

function servidor({ admin = true, uso = { b2: { contas: 2 } }, extras = 0 } = {}) {
  const estado = { bancos: BANCOS(), uso: { ...uso }, calls: [], pendente: null, conferirFalha: null, loteFalha: null, novo: 0 }
  for (let i = 0; i < extras; i++) estado.bancos.push(conta(`x${i}`, 'e3', `Falso ${String(i).padStart(4, '0')}`, '9', '9'))
  const apelido = (id) => EMPRESAS.find((e) => e.id === id)?.apelido
  const saida = (b) => ({ ...b, empresa: apelido(b.company_id), saca_para: null, contas_marketplace: [] })
  const nome = (b) => b.nome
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
      const b = estado.bancos.find((x) => x.id === id)
      if (!b) { recusados.push({ id, nome: id, motivo: 'Banco não encontrado' }); continue }
      const o = onde(estado.uso[id])
      if (body.so_conferir) detalhes[id] = o ? `em uso em ${o}` : 'sem uso'
      else if (o) recusados.push({ id, nome: nome(b), motivo: `Banco em uso em ${o}; troque antes de excluir` })
      else excluidos.push(id)
    }
    if (body.so_conferir) return { detalhes, recusados }
    estado.bancos = estado.bancos.filter((b) => !excluidos.includes(b.id))
    return { excluidos, recusados, notas: [] }
  }
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    estado.calls.push({ url, metodo, body: opts.body ? JSON.parse(JSON.stringify(opts.body)) : undefined })
    if (url === '/api/companies') return structuredClone(EMPRESAS)
    if (url === '/api/financeiro/contas-financeiras/categorias') return structuredClone(CATEGORIAS)
    if (url === '/api/financeiro/contas-financeiras/bancos') return structuredClone(BANCOS_CAD)
    if (metodo !== 'GET' && !admin) throw recusa(403, { code: 'admin_only' })
    if (metodo === 'GET' && url === '/api/bancos') {
      return estado.bancos.map(saida).sort((a, b) => az(a.empresa, b.empresa) || az(a.banco, b.banco))
    }
    if (metodo === 'POST' && url === '/api/bancos/excluir-varios') {
      if (estado.pendente) await estado.pendente
      if (opts.body.so_conferir && estado.conferirFalha) throw estado.conferirFalha
      if (!opts.body.so_conferir && estado.loteFalha) throw estado.loteFalha
      return excluirVarios(opts.body)
    }
    if (metodo === 'POST' && url === '/api/bancos') {
      if (!apelido(opts.body.company_id)) throw recusa(400, 'Escolha uma empresa cadastrada')
      // Como o servidor da M-1118: o tipo e o nome do banco vêm dos cadastros.
      const cadastro = BANCOS_CAD.find((x) => x.id === opts.body.banco_cadastro_id)
      const b = { id: `n${++estado.novo}`, ...opts.body, tipo: 'banco', categoria: 'banco', funciona_como: 'banco', banco: cadastro?.nome ?? null, plataforma: null }
      estado.bancos.push(b)
      return saida(b)
    }
    const m = /^\/api\/bancos\/([\w-]+)$/.exec(url)
    if (metodo === 'PATCH' && m) {
      const b = estado.bancos.find((x) => x.id === m[1])
      Object.assign(b, opts.body)
      return saida(b)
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

async function montar({ role = 'admin', ocultas = null, ...opcoes } = {}) {
  localStorage.clear()
  if (ocultas) localStorage.setItem('contasFinanceiras.colunasOcultas', ocultas)
  const srv = servidor({ admin: role === 'admin', ...opcoes })
  const g = {
    definePageMeta: () => {},
    useApi: () => ({ api: srv.api }),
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
  const linha = (id) => $(`tbody tr[data-linha="${id}"]`)
  const caixa = (id) => linha(id)?.querySelector('input[data-selecionar]')
  const linhas = () => [...el.querySelectorAll('tbody tr[data-linha]')].map((tr) => tr.dataset.linha)
  const marcadas = () => linhas().filter((id) => caixa(id)?.checked)
  const contador = () => texto($('[data-contador]')?.firstChild)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const listaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') ?? [])].map(texto)
  const resultado = () => $('[data-aviso="resultado-selecao"]')
  const recusadas = () => [...(resultado()?.querySelectorAll('[data-lista-recusados] li') ?? [])].map(texto)
  const posts = (so = null) => srv.estado.calls.filter((c) => c.url === '/api/bancos/excluir-varios' && (so === null || !!c.body.so_conferir === so))
  const leituras = () => srv.estado.calls.filter((c) => c.metodo === 'GET' && c.url === '/api/bancos').length
  const digitar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new Event('input', { bubbles: true }))
    await esperar()
  }
  const titulos = () => [...el.querySelectorAll('thead th')].map(texto)
  const idPor = (banco) => srv.estado.bancos.find((b) => b.banco === banco)?.id
  // O Filtrar de uma coluna no Layout: abre o quadro e desmarca/marca um valor.
  const filtrar = async (coluna, valor, sim) => {
    const item = $(`[data-ordem-item="${coluna}"]`)
    if (!item.querySelector(`[data-quadro="${coluna}"]`)) await clicar(item.querySelector('[data-layout-item] button'))
    const op = [...item.querySelectorAll(`[data-quadro="${coluna}"] label`)].find((l) => texto(l) === valor)
    const cx = op.querySelector('input')
    if (cx.checked !== sim) await clicar(cx)
  }
  return {
    el, $, clicar, linha, caixa, linhas, marcadas, contador, janela, naJanela, listaJanela, resultado, recusadas, posts, leituras, digitar, srv, titulos, idPor, filtrar,
    buscar: (t) => digitar($('[data-campo="busca"]'), t),
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}

// Cria um banco pela linha nova do "+ Incluir" (como a pessoa: o menu da Empresa, o do Banco e os 2
// campos; o Nome vem sugerido, "empresa · banco"; M-1068: Salvar na célula da Ativa). M-1119: o Banco é
// escolhido no menu (os do cadastro da categoria), não digitado.
async function criar(t, { empresa, banco, agencia, conta }) {
  await t.clicar('[data-acao="incluir"]')
  const nova = t.linha('novo')
  for (const [coluna, valor] of [['empresa', empresa], ['banco', banco]]) {
    await t.clicar(nova.querySelector(`[data-celula="${coluna}"] [data-gatilho]`))
    const op = [...document.querySelectorAll(`[data-menu-${coluna}] label`)].find((l) => texto(l) === valor)
    await t.clicar(op.querySelector('input'))
  }
  for (const [coluna, valor] of [['agencia', agencia], ['conta', conta]]) {
    await t.digitar(nova.querySelector(`[data-celula="${coluna}"] input`), valor)
  }
  await t.clicar(nova.querySelector('[data-celula="ativa"] [data-acao="salvar"]'))
}

;(async () => {
  // ---------------------------------------------------------------- o código: a peça, não outra
  assert.match(fontePagina, /from '~\/composables\/useSelecaoLote'/, 'usa a peça da M-550')
  assert.match(fontePagina, /url: `\$\{ROTA\}\/excluir-varios`/, 'a rota de lote dos bancos')
  assert.match(fontePagina, /pode: isAdmin,\s*dica: 'Só administrador',/)
  assert.match(fontePagina, /limparAo: \[busca, \(\) => JSON\.stringify\(filtros\)\]/, 'busca e Filtrar limpam')
  assert.match(fontePagina, /singular: 'conta financeira',\s*plural: 'contas financeiras',\s*genero: 'a',/)
  assert.doesNotMatch(fontePagina, /Trash2|confirm\(|method: 'DELETE'|extras:/, 'sem lixeira por linha e sem extras')
  assert.doesNotMatch(fontePagina, /bling/i)

  // ---------------------------------------------------------------- (a) sem lixeira por linha
  {
    const t = await montar()
    assert.deepEqual(t.titulos(), ['', 'Nome', 'Categoria', 'Empresa', 'Banco', 'Agência', 'Conta', 'Saldo inicial', 'Saca para', 'Contas de marketplace', 'Ativa'], 'a caixinha na 1ª; sem a coluna da lixeira')
    assert.deepEqual(t.linhas(), ['b1', 'b4', 'b5', 'b3', 'b2'], 'M-1068: A–Z pelo Nome, no grupo Banco')
    assert.deepEqual([...t.el.querySelectorAll('tbody tr[data-grupo]')].map(texto), ['BANCO · 5 CONTAS'])
    for (const id of t.linhas()) {
      const cx = t.caixa(id)
      assert.ok(cx && !cx.disabled && !cx.checked, `caixinha no ${id}`)
      assert.equal(t.linha(id).querySelectorAll('td').length, 11, 'a caixinha e as 10 colunas')
      assert.equal(t.linha(id).querySelector('td').dataset.coluna, 'selecao', 'a caixinha na 1ª')
    }
    assert.equal(t.caixa('b1').getAttribute('aria-label'), 'Selecionar 7buyers · bmp')
    assert.equal(t.$('tbody [data-icone="Trash2"], tbody [title="Excluir"]'), null, 'sem lixeira por linha')
    assert.equal(t.contador(), '5 contas financeiras · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'sem marcadas, sem "×"')
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    assert.ok(lixeira.disabled, 'sem marcadas: lixeira desligada')
    assert.equal(t.$('[data-selecao] [data-acao^="extra-"]'), null, 'sem extras')
    // A barra: busca | Layout | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | contador.
    const barra = t.$('[data-cadastros-barra]')
    const nos = [...barra.querySelectorAll('[data-campo="busca"], [data-acao], [data-contador]')]
    const posicao = (s) => nos.findIndex((n) => n.matches(s))
    const ordem = ['[data-campo="busca"]', '[data-acao="layout"]', '[data-acao="atualizar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]'].map(posicao)
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), `ordem da barra: ${ordem}`)
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(texto(incluir), 'Incluir')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'))
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', '+ Incluir branco')
    assert.equal(t.$('[data-acao="novo-banco"]'), null, 'o "Novo banco" sai')
    // Marcar 1: "1 selecionado" e o ×; o × limpa.
    await t.clicar(t.caixa('b4'))
    assert.deepEqual([t.marcadas(), t.contador()], [['b4'], '5 contas financeiras · 1 selecionada'])
    assert.ok(!lixeira.disabled)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.deepEqual([t.marcadas(), t.contador()], [[], '5 contas financeiras · 0 selecionadas'])
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo !== 'GET'), [], 'marcar não grava nada')
    t.fechar()
  }

  // ---------------------------------------------------------------- (b)–(g) o roteiro do pedido
  {
    // (b) a Agência escondida no Layout: o + Incluir abre a linha com as 4 colunas.
    const t = await montar({ ocultas: 'agencia' })
    assert.deepEqual(t.titulos(), ['', 'Nome', 'Categoria', 'Empresa', 'Banco', 'Conta', 'Saldo inicial', 'Saca para', 'Contas de marketplace', 'Ativa'])
    await t.clicar('[data-acao="incluir"]')
    assert.deepEqual(t.titulos(), ['', 'Nome', 'Categoria', 'Empresa', 'Banco', 'Agência', 'Conta', 'Saldo inicial', 'Saca para', 'Contas de marketplace', 'Ativa'], 'com a escondida também')
    assert.equal(t.linhas()[0], 'novo', 'a linha nova no alto')
    const nova = t.linha('novo')
    assert.equal(nova.querySelector('td').dataset.coluna, 'selecao')
    assert.deepEqual([nova.querySelector('td').querySelector('input'), texto(nova.querySelector('td'))], [null, ''], 'a célula da caixinha vazia')
    const conta = nova.querySelector('[data-celula="ativa"]')
    assert.ok(nova.querySelector('[data-celula="conta"] input[placeholder="Conta *"]') && conta.querySelector('[data-acao="salvar"]') && conta.querySelector('[data-acao="cancelar"]'), 'M-1068: Salvar e Cancelar na célula da Ativa')
    assert.ok(conta.querySelector('input[type="checkbox"][data-novo-ativa]').checked, 'Ativa já marcada')
    assert.equal(nova.querySelectorAll('[data-acao="salvar"], [data-acao="cancelar"]').length, 2)
    assert.ok(t.$('[data-acao="incluir"]').disabled, 'uma linha nova por vez')
    assert.equal(t.contador(), '5 contas financeiras · 0 selecionadas', 'a linha nova não conta')
    await t.clicar(conta.querySelector('[data-acao="cancelar"]'))
    assert.equal(t.linha('novo'), null, 'Cancelar some com a linha')
    assert.deepEqual(t.titulos(), ['', 'Nome', 'Categoria', 'Empresa', 'Banco', 'Conta', 'Saldo inicial', 'Saca para', 'Contas de marketplace', 'Ativa'], 'o Layout não mudou')
    // TESTE PADRAO 1, 2 e 3 (agência 0000, conta 0000-1): T+3.
    for (const n of [1, 2, 3]) await criar(t, { empresa: '7buyers', banco: `TESTE PADRAO ${n}`, agencia: '0000', conta: '0000-1' })
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'POST').map((c) => c.body), [1, 2, 3].map((n) => ({
      nome: `7buyers · teste padrao ${n}`, categoria_id: 'k1', company_id: 'e2', banco_cadastro_id: `cad-TESTE PADRAO ${n}`, agencia: '0000', conta: '0000-1', saldo_inicial: null, ativa: true,
    })), 'o Nome sugerido "empresa · banco" em minúsculas')
    assert.equal(t.linha('novo'), null)
    assert.equal(t.contador(), '8 contas financeiras · 0 selecionadas', 'T+3')
    const [t1, t2, t3] = [1, 2, 3].map((n) => t.idPor(`TESTE PADRAO ${n}`))
    assert.equal(texto(t.linha(t1).querySelector('[data-celula="empresa"]')), '7buyers')

    // (c) a caixinha marca sem abrir campo; a Agência abre, grava ao sair; Esc cancela.
    await t.clicar('[data-acao="layout-marcar-todas"]')
    await t.clicar(t.caixa(t1))
    assert.deepEqual(t.marcadas(), [t1])
    assert.ok(!t.linha(t1).querySelector('[data-celula]').contains(document.activeElement), 'a caixinha não abre campo')
    assert.notEqual(document.activeElement?.closest?.('[data-celula]'), t.linha(t1).querySelector('[data-celula="agencia"]'))
    const agencia = t.linha(t1).querySelector('[data-celula="agencia"] input')
    agencia.focus()
    assert.equal(agencia.value, '0000', 'a Agência abre com o valor dela')
    agencia.value = '0001'
    agencia.blur()
    await esperar()
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'PATCH').map((c) => [c.url, c.body]), [[`/api/bancos/${t1}`, { agencia: '0001' }]], 'grava ao sair')
    assert.equal(texto(t.linha(t1).querySelector('[data-celula="agencia"]')), '0001')
    agencia.focus()
    agencia.value = '9999'
    agencia.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await esperar()
    assert.equal(document.activeElement, document.body, 'Esc sai do campo')
    assert.equal(t.srv.estado.calls.filter((c) => c.metodo === 'PATCH').length, 1, 'Esc cancela: nada grava')
    assert.equal(texto(t.linha(t1).querySelector('[data-celula="agencia"]')), '0001')
    assert.deepEqual(t.marcadas(), [t1], 'editar não mexe na seleção')

    // (d) o TESTE PADRAO 3 ligado a uma cota de teste do Consórcio.
    t.srv.estado.uso[t3] = { cotas: 1 }

    // (e) busca "TESTE PADRAO" (limpa a seleção), Selecionar todos: os 3.
    await t.buscar('TESTE PADRAO')
    assert.deepEqual([t.linhas(), t.marcadas()], [[t1, t2, t3], []], 'mudar a busca limpa')
    assert.equal(t.contador(), '3 contas financeiras · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), [t1, t2, t3])
    assert.equal(t.contador(), '3 contas financeiras · 3 selecionadas')
    const lento = adiado()
    t.srv.estado.pendente = lento.p
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir as 3 contas financeiras marcadas?')
    assert.deepEqual(t.listaJanela(), [1, 2, 3].map((n) => `7buyers · teste padrao ${n}`), 'o Nome da conta financeira')
    assert.equal(t.janela().querySelectorAll('[data-lista-selecao]').length, 1, 'uma lista só (a da tela)')
    assert.ok(t.naJanela('[data-aviso="detalhe-carregando"]'))
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled, 'o Excluir só liga com os 3 detalhes')
    assert.equal(texto(t.naJanela('[data-aviso="em-uso"]')), 'Conta financeira em uso em Contas ou no Consórcio é recusada e continua na lista.')
    t.srv.estado.pendente = null
    lento.r()
    await esperar()
    assert.deepEqual(t.listaJanela(), [
      '7buyers · teste padrao 1 (sem uso)',
      '7buyers · teste padrao 2 (sem uso)',
      '7buyers · teste padrao 3 (em uso em 1 cota do Consórcio)',
    ])
    assert.equal(t.naJanela('[data-aviso="detalhe-carregando"]'), null)
    const excluir = t.naJanela('[data-acao="confirmar-selecao"]')
    assert.deepEqual([texto(excluir), excluir.disabled], ['Excluir', false])
    assert.deepEqual(t.posts(true).map((c) => c.body), [{ ids: [t1, t2, t3], so_conferir: true }])
    // Cancelar não apaga.
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.deepEqual([t.posts(false).length, t.linhas(), t.marcadas()], [0, [t1, t2, t3], [t1, t2, t3]])

    // (f) Excluir: "2 excluídos"; o 3 com a frase de hoje, marcado.
    await t.clicar('[data-acao="excluir-selecionados"]')
    const antes = t.leituras()
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.janela(), null)
    const vistos = { [t1]: 'sem uso', [t2]: 'sem uso', [t3]: 'em uso em 1 cota do Consórcio' }
    assert.deepEqual(t.posts(false).map((c) => c.body), [{ ids: [t1, t2, t3], confirmados: [t1, t2, t3], vistos }])
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídas; 1 recusada:')
    assert.deepEqual(t.recusadas(), ['7buyers · teste padrao 3: Banco em uso em 1 cota do Consórcio; troque antes de excluir'])
    assert.equal(t.leituras(), antes + 1, 'relê depois')
    assert.deepEqual([t.linhas(), t.marcadas()], [[t3], [t3]], 'o 3 segue marcado')
    assert.equal(t.contador(), '1 conta financeira · 1 selecionada')
    assert.equal(t.$('[role="alert"]'), null)

    // (g) o × limpa.
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.deepEqual([t.marcadas(), t.contador()], [[], '1 conta financeira · 0 selecionadas'])
    // Buscar "KIA": Selecionar todos marca só os visíveis; mudar a busca limpa.
    await t.buscar('KIA')
    assert.deepEqual(t.linhas(), ['b3', 'b2'])
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual([t.marcadas(), t.contador()], [['b3', 'b2'], '2 contas financeiras · 2 selecionadas'])
    await t.buscar('KI')
    assert.deepEqual([t.marcadas(), t.contador()], [[], '2 contas financeiras · 0 selecionadas'], 'mudar a busca limpa')
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled, 'lixeira desligada')
    await t.clicar(t.caixa('b2'))
    await t.buscar('')
    assert.deepEqual([t.marcadas(), t.contador()], [[], '6 contas financeiras · 0 selecionadas'], 'limpar a busca limpa')
    // O Filtrar do Layout: ligar limpa; Selecionar todos marca só o que ficou à vista.
    await t.clicar(t.caixa('b1'))
    await t.filtrar('empresa', 'atlas', false)
    assert.deepEqual([t.marcadas(), t.contador()], [[], '4 contas financeiras · 0 selecionadas'], 'ligar um Filtrar limpa')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), ['b1', t3, 'b3', 'b2'])
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela().map((l) => l.replace(/ \(.*\)$/, '')), ['7buyers · bmp', '7buyers · teste padrao 3', 'kia · bradesco', 'kia · itaú'], 'nunca o escondido pelo filtro')
    assert.deepEqual(t.listaJanela(), ['7buyers · bmp (sem uso)', '7buyers · teste padrao 3 (em uso em 1 cota do Consórcio)', 'kia · bradesco (sem uso)', 'kia · itaú (em uso em 2 contas)'])
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    // O Atualizar também limpa (e relê).
    const lidas = t.leituras()
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual([t.marcadas(), t.leituras()], [[], lidas + 1], 'o Atualizar limpa')
    assert.equal(t.posts(false).length, 1, 'nada mais excluído')
    t.fechar()
  }

  // ---------------------------------------------------------------- o uso que não chega; a rota que recusa tudo
  {
    const t = await montar()
    t.srv.estado.conferirFalha = recusa(500, 'erro')
    await t.clicar(t.caixa('b4'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.naJanela('[data-aviso="detalhe-erro"]'))
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled, 'sem o uso, o Excluir não liga')
    t.srv.estado.conferirFalha = null
    await t.clicar(t.naJanela('[data-acao="detalhe-de-novo"]'))
    assert.deepEqual(t.listaJanela(), ['atlas · inter (sem uso)'])
    // A rota de lote falha inteira: a peça mostra o motivo como recusa e o banco segue marcado
    // (o erro não some na fila da tela nem vira o aviso de cima).
    t.srv.estado.loteFalha = recusa(500, 'Falhou agora')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '0 excluídas; 1 recusada:')
    assert.deepEqual(t.recusadas(), ['atlas · inter: Falhou agora'])
    assert.deepEqual([t.marcadas(), t.linhas().includes('b4')], [['b4'], true])
    assert.equal(t.$('[role="alert"]'), null)
    // A tela segue andando: a fila não ficou presa.
    t.srv.estado.loteFalha = null
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    assert.deepEqual([t.marcadas(), t.contador()], [[], '4 contas financeiras · 0 selecionadas'])
    t.fechar()
  }

  // ---------------------------------------------------------------- (h) quem não é administrador
  {
    const t = await montar({ role: 'user' })
    assert.equal(t.contador(), '5 contas financeiras · 0 selecionadas')
    for (const id of t.linhas()) {
      assert.ok(t.caixa(id).disabled, `caixinha desligada no ${id}`)
      assert.equal(t.caixa(id).closest('[data-caixa-selecao]').title, 'Só administrador')
    }
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    assert.deepEqual([lixeira.disabled, lixeira.title], [true, 'Só administrador'])
    const incluir = t.$('[data-acao="incluir"]')
    assert.deepEqual([incluir.disabled, incluir.title], [true, 'Só administrador'])
    await t.clicar(t.caixa('b1'))
    assert.deepEqual(t.marcadas(), [])
    assert.deepEqual(t.posts(), [])
    t.fechar()
  }

  // ---------------------------------------------------------------- 1.001 marcados
  {
    const t = await montar({ extras: 996 })
    assert.equal(t.contador(), '1.001 contas financeiras · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 contas financeiras · 1.001 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), MOTIVO_LIMITE)
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled, 'acima de 1.000 o Excluir não liga')
    assert.deepEqual(t.posts(), [], 'nem a consulta vai')
    t.fechar()
  }

  console.log('bancos-selecao-m554: ok')
})().catch((e) => { console.error(e); process.exit(1) })
