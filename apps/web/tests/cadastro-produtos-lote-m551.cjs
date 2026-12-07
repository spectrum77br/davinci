// Run from apps/web: node tests/cadastro-produtos-lote-m551.cjs
// M-551 (Harry 06/12/2026, pedido do dono): Cadastros › Produtos categoria, composição, condições,
// cor, modelo e Tag de envio incluem e excluem como Estoque › Produtos, com a peça comum da M-550.
// A página DE VERDADE (pages/cadastro-produtos.vue, o setup e o template compilados) montada num
// DOM do jsdom, com a barra, a caixinha e o resultado da peça de verdade; o servidor é de mentira
// (só dados FALSOS, nenhuma rede): ele confere como a rota POST /api/produto-cadastros/excluir-varios
// (uso por id no "só conferir"; em uso recusado; Novo e Salvado fixos; tag em uso só com a MESMA
// contagem que a janela mostrou; outro tipo recusado). Os casos do pedido:
//  (a) as 6 sub-abas sem Ações, os contadores ("8 categorias", "2 condições", "29 cores", "8
//      composições", "6 tags", "16 modelos" · 0 selecionad(a)s), sem "×"; clicar na linha edita;
//  (b) 2 cores de teste: "31 cores · 2 selecionadas"; saem, "2 excluídas";
//  (c) cor usada + cor livre: a livre sai, a usada é recusada e continua marcada;
//  (d) o mesmo com modelo (no masculino) e composição, também um só;
//  (e) tag em uso: a janela mostra a contagem e a confirmação de hoje; Cancelar não apaga; Excluir
//      apaga, mandando a contagem vista;
//  (f) Novo e Salvado recusados ("condição fixa do sistema");
//  (g) 1.001 marcadas: a janela avisa e não liga o Excluir; sub-aba, filtro, Atualizar e "×"
//      limpam; quem não é administrador vê tudo desligado ("Só administrador").
// A Categoria de venda ficou de fora da M-551; veio na M-579 (com a peça dela, rota própria e o teste
// cadastro-categoria-venda-lote-m579.cjs). Juntas: aqui só se confere que a seleção das seis não passa
// para lá e que lá também não há Ações nem + Novo cadastro.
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
const passa = (nome) => ({ name: nome, setup: (_, { slots }) => () => slots.default?.() })
const reka = new Proxy({}, { get: (_, nome) => (nome === 'PopoverPortal' ? { render: () => null } : passa(String(nome))) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome === '~/lib/date') return { isoToday: () => '2026-12-06' }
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
const Button = { name: 'Button', props: ['size', 'variant'], setup: (_, { slots }) => () => Vue.h('button', { type: 'button' }, slots.default?.()) }

// A página: o setup (com os globais do Nuxt passados à mão) e o template, compilados.
const arqPagina = path.join(__dirname, '../pages/cadastro-produtos.vue')
const fontePagina = fs.readFileSync(arqPagina, 'utf8')
assert.doesNotMatch(fontePagina, /bling/i, 'sem citar o sistema de hoje')
const pagina = (() => {
  const { descriptor, errors } = parse(fontePagina, { filename: arqPagina })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id: 'cad-prod-m551' })
  const tp = compileTemplate({
    source: descriptor.template.content,
    filename: arqPagina,
    id: 'cad-prod-m551',
    compilerOptions: { isTS: true, bindingMetadata: sc.bindings },
  })
  assert.deepEqual(tp.errors, [])
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  return { codigo: transpile(sc.content), render: tmod.exports.render }
})()

// ---------------------------------------------------------------- o servidor de mentira
const TIPOS = [
  { id: 't-cat', nome: 'Categoria', chave: 'categoria' },
  { id: 't-venda', nome: 'Categoria de venda', chave: 'categoria_venda' },
  { id: 't-comp', nome: 'Composição', chave: 'composicao' },
  { id: 't-cond', nome: 'Condição', chave: 'condicao' },
  { id: 't-cor', nome: 'Cor', chave: 'cor' },
  { id: 't-mod', nome: 'Modelo', chave: 'modelo' },
  { id: 't-tag', nome: 'Tag de envio', chave: 'tag_envio' },
]
const tipoDe = (id) => TIPOS.find((t) => t.id === id)
const linha = (id, tipo, nome, over = {}) => ({ id, tipo_id: tipo, tipo_nome: tipoDe(tipo).nome, tipo_chave: tipoDe(tipo).chave, nome, ativa: true, ...over })
const centro = (nome) => ({ centro_custo: nome, centro_custo_id: `cc-${nome}` })
function base({ coresDeTeste = [], coresExtras = 0 } = {}) {
  const r = []
  for (const [nome, cc] of [['Acessórios', 'Celular'], ['Celular', 'Celular'], ['Celular Kit', 'Celular'], ['Eletro', 'Eletro'], ['Eletro Kit', 'Eletro'], ['Insumos', 'Insumos'], ['Mala', 'Mala'], ['Mala Kit', 'Mala']]) {
    r.push(linha(`cat-${nome}`, 't-cat', nome, centro(cc)))
  }
  for (let i = 1; i <= 8; i++) r.push(linha(`comp-${i}`, 't-comp', `Kit ${i}`, { ...centro('Celular'), estrutura: `+a00${i}` }))
  r.push(linha('cond-novo', 't-cond', 'Novo'), linha('cond-salvado', 't-cond', 'Salvado'))
  for (let i = 1; i <= 29; i++) r.push(linha(`cor-${i}`, 't-cor', `Cor ${String(i).padStart(2, '0')}`))
  for (let i = 1; i <= coresExtras; i++) r.push(linha(`cor-x${i}`, 't-cor', `Cor extra ${i}`))
  for (const [id, nome] of coresDeTeste) r.push(linha(id, 't-cor', nome))
  const MODELOS = ['M1 Listrada', 'M2 Lisa', 'M3 Chanfrada', 'M4 Losangulo', 'M5 Mista', 'M6 Sorriso', 'ME1 Executivo', 'ME2 Executivo', 'P1 Brilho Listrada', 'P2 Arco', 'P3 Fashion', 'P4 Escudo', 'P5 Seta', 'P6 Minecraft', 'P7 Onda', 'P8 Sinal']
  for (const nome of MODELOS) r.push(linha(`mod-${nome}`, 't-mod', nome, centro('Mala')))
  for (const nome of ['.cd', '.ci', '.dv', '.pi', '.ra', '.sp']) r.push(linha(`tag-${nome}`, 't-tag', nome))
  r.push(linha('venda-apple', 't-venda', 'Apple', centro('Celular')))
  return r
}
const MOTIVO_LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const plural = (n) => `${n} ${n === 1 ? 'produto' : 'produtos'}`

function servidor({ uso = {}, ...opcoes } = {}) {
  const estado = { cadastros: base(opcoes), calls: [], pendente: null, uso }
  // POST /excluir-varios: o contrato da M-550 com as travas da M-551.
  function excluirVarios(body) {
    const tipo = tipoDe(body.tipo_id)
    const ids = body.ids.map(String)
    if (ids.length > 1000) {
      const recusados = ids.map((id) => ({ id, nome: id, motivo: MOTIVO_LIMITE }))
      return body.so_conferir ? { detalhes: {}, recusados } : { excluidos: [], recusados, notas: [] }
    }
    const detalhes = {}
    const recusados = []
    const excluidos = []
    for (const id of ids) {
      const c = estado.cadastros.find((x) => x.id === id)
      if (!c) { recusados.push({ id, nome: id, motivo: 'Cadastro não encontrado.' }); continue }
      if (!tipo || c.tipo_id !== tipo.id) { recusados.push({ id, nome: c.nome, motivo: `Não é do tipo ${tipo?.nome}.` }); continue }
      const fixa = tipo.chave === 'condicao' && ['Novo', 'Salvado'].includes(c.nome)
      const n = estado.uso[id] ?? 0
      const texto = fixa ? 'condição fixa do sistema' : n ? `em uso em ${plural(n)}` : 'sem uso'
      if (body.so_conferir) {
        detalhes[id] = tipo.chave === 'tag_envio' ? { texto, aviso: n ? `${plural(n)} terminam com “${c.nome}”.` : null } : texto
        continue
      }
      if (fixa) { recusados.push({ id, nome: c.nome, motivo: `A condição “${c.nome}” não pode ser renomeada nem excluída: é fixa do sistema.` }); continue }
      if (n && tipo.chave !== 'tag_envio') { recusados.push({ id, nome: c.nome, motivo: `${tipo.nome} em uso em ${plural(n)}.` }); continue }
      if (n && body.vistos?.[id] !== texto) { recusados.push({ id, nome: c.nome, motivo: 'A contagem mudou. Abra de novo.' }); continue }
      excluidos.push(id)
    }
    if (body.so_conferir) return { detalhes, recusados }
    estado.cadastros = estado.cadastros.filter((c) => !excluidos.includes(c.id))
    return { excluidos, recusados, notas: [] }
  }
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    estado.calls.push({ url, metodo, body: opts.body ? JSON.parse(JSON.stringify(opts.body)) : undefined })
    if (metodo === 'GET' && url === '/api/produto-cadastros') {
      return { tipos: TIPOS, cadastros: estado.cadastros.map((c) => ({ ...c })), centros_custo: [] }
    }
    if (metodo === 'POST' && url === '/api/produto-cadastros/excluir-varios') {
      if (estado.pendente) await estado.pendente
      return excluirVarios(opts.body)
    }
    throw Object.assign(new Error('404'), { data: { detail: 'not_found' } })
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

async function montar({ aba = 'produtos-cor', role = 'admin', ...opcoes } = {}) {
  const srv = servidor(opcoes)
  const route = Vue.reactive({ params: { aba } })
  const g = {
    ref: Vue.ref,
    computed: Vue.computed,
    definePageMeta: () => {},
    useApi: () => ({ api: srv.api }),
    useAuthStore: () => ({ user: { role } }),
    useRoute: () => route,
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
  const linhaDe = (nome) => $(`tr[data-cadastro="${nome}"]`)
  const caixa = (nome) => linhaDe(nome)?.querySelector('input[data-selecionar]')
  const marcadas = () => [...el.querySelectorAll('tr[data-cadastro]')].filter((tr) => tr.querySelector('input[data-selecionar]')?.checked).map((tr) => tr.dataset.cadastro)
  const contador = () => texto($('[data-contador]')?.firstChild)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const resultado = () => $('[data-aviso="resultado-selecao"]')
  const posts = (so = null) => srv.estado.calls.filter((c) => c.url.endsWith('/excluir-varios') && (so === null || !!c.body.so_conferir === so))
  const leituras = () => srv.estado.calls.filter((c) => c.metodo === 'GET' && c.url === '/api/produto-cadastros').length
  return {
    el, $, clicar, linhaDe, caixa, marcadas, contador, janela, naJanela, resultado, posts, leituras, route, srv,
    trocarAba: async (a) => { route.params.aba = a; await esperar() },
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}

;(async () => {
  // ---------------------------------------------------------------- o código: a peça, não outra
  assert.match(fontePagina, /from '~\/composables\/useSelecaoLote'/, 'usa a peça da M-550')
  assert.doesNotMatch(fontePagina, /todasSelecionadas|alternarSelecao|const selecionadas = /, 'sem seleção própria (a da M-543)')
  assert.match(fontePagina, /limparAo: \[subAba, filtrosDesmarcados\]/, 'sub-aba e filtro do Layout limpam')
  assert.match(fontePagina, /url: '\/api\/produto-cadastros\/excluir-varios'/)
  assert.match(fontePagina, /pode: isAdmin,\s*dica: 'Só administrador',/)

  // ---------------------------------------------------------------- (a) as seis sub-abas
  for (const [aba, contador, nome, colunas] of [
    ['produtos-categoria', '8 categorias · 0 selecionadas', 'Celular Kit', ['', 'Centro de custo', 'Nome']],
    ['produtos-composicao', '8 composições · 0 selecionadas', 'Kit 3', ['', 'Centro de custo', 'Nome', 'Estrutura']],
    ['produtos-condicoes', '2 condições · 0 selecionadas', 'Novo', ['', 'Nome']],
    ['produtos-cor', '29 cores · 0 selecionadas', 'Cor 07', ['', 'Nome']],
    ['produtos-modelo', '16 modelos · 0 selecionados', 'P2 Arco', ['', 'Centro de custo', 'Nome']],
    ['tag-envio', '6 tags · 0 selecionadas', '.ci', ['', 'Nome']],
  ]) {
    const t = await montar({ aba })
    assert.deepEqual([...t.el.querySelectorAll('thead th')].map(texto), colunas, `${aba}: sem Ações, a caixinha na frente`)
    assert.equal(t.$('[data-coluna="acoes"]'), null, aba)
    assert.equal(t.$('[data-acao="editar"]'), null, aba)
    assert.equal(t.contador(), contador, aba)
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, `${aba}: sem marcadas, sem "×"`)
    // A barra: Layout | Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | contador.
    const barra = t.$('[data-cadastros-barra]')
    const ordem = ['layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'].map((a) => [...barra.querySelectorAll('[data-acao]')].findIndex((b) => b.dataset.acao === a))
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), `${aba}: ${ordem}`)
    assert.equal(t.$('[data-acao="novo-cadastro"]'), null, `${aba}: o + Novo cadastro sai`)
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled, 'sem marcadas: lixeira desligada')
    // + Incluir: a janela do Novo cadastro, já no tipo da sub-aba.
    await t.clicar('[data-acao="incluir"]')
    assert.equal(texto(t.$('[data-janela="cadastro"] h3')), 'Novo cadastro')
    assert.equal(t.$('[data-campo="cadastro-tipo"]').selectedOptions[0]?.textContent, TIPOS.find((x) => x.chave === { 'produtos-categoria': 'categoria', 'produtos-composicao': 'composicao', 'produtos-condicoes': 'condicao', 'produtos-cor': 'cor', 'produtos-modelo': 'modelo', 'tag-envio': 'tag_envio' }[aba]).nome)
    await t.clicar(t.$('[data-janela="cadastro"] button[title="Fechar"]'))
    assert.equal(t.$('[data-janela="cadastro"]'), null)
    // Clicar na caixinha só marca (não abre o lápis); o × aparece e limpa.
    await t.clicar(t.caixa(nome))
    assert.equal(t.$('[data-janela="cadastro"]'), null, `${aba}: a caixinha não abre a edição`)
    assert.deepEqual(t.marcadas(), [nome])
    assert.match(t.contador(), /· 1 selecionad[ao]$/)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.deepEqual(t.marcadas(), [])
    // Clicar na linha abre a janela do lápis com o cadastro; Enter na linha também.
    await t.clicar(t.linhaDe(nome).querySelector('[data-coluna="nome"]'))
    assert.equal(texto(t.$('[data-janela="cadastro"] h3')), 'Editar cadastro', `${aba}: clicar na linha edita`)
    assert.equal(t.$('[data-campo="cadastro-nome"]').value, nome)
    assert.doesNotMatch(texto(t.$('[data-janela="cadastro"]')), /Excluir/, 'a janela do lápis sem Excluir')
    await t.clicar(t.$('[data-janela="cadastro"] button[title="Fechar"]'))
    t.linhaDe(nome).dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    assert.equal(t.$('[data-campo="cadastro-nome"]')?.value, nome, `${aba}: Enter na linha edita`)
    t.fechar()
  }

  // ---------------------------------------------------------------- (b) 2 cores de teste saem
  {
    const t = await montar({ coresDeTeste: [['cor-ta', 'Teste M551 A'], ['cor-tb', 'Teste M551 B']] })
    assert.equal(t.contador(), '31 cores · 0 selecionadas')
    await t.clicar(t.caixa('Teste M551 A'))
    await t.clicar(t.caixa('Teste M551 B'))
    assert.equal(t.contador(), '31 cores · 2 selecionadas')
    assert.ok(!t.$('[data-acao="excluir-selecionados"]').disabled)
    // A janela: o uso de cada uma vem do servidor (o "só conferir"); o Excluir só liga depois.
    const lento = (() => { let r; const p = new Promise((x) => { r = x }); return { p, r } })()
    t.srv.estado.pendente = lento.p
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled, 'Excluir desligado até o uso chegar')
    assert.ok(t.naJanela('[data-aviso="detalhe-carregando"]'))
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), '2 cores serão excluídas: Teste M551 A, Teste M551 B. Cor em uso por algum produto é recusada e continua na lista.')
    t.srv.estado.pendente = null
    lento.r()
    await esperar()
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), '2 cores serão excluídas: Teste M551 A (sem uso), Teste M551 B (sem uso). Cor em uso por algum produto é recusada e continua na lista.')
    assert.equal(t.naJanela('[data-lista-selecao]'), null, 'a frase já diz os nomes')
    assert.equal(texto(t.naJanela('[data-acao="confirmar-selecao"]')), 'Excluir')
    assert.ok(!t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    assert.deepEqual(t.posts(true).map((c) => c.body), [{ tipo_id: 't-cor', ids: ['cor-ta', 'cor-tb'], so_conferir: true }])
    const antes = t.leituras()
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.deepEqual(t.posts(false).map((c) => c.body), [{ tipo_id: 't-cor', ids: ['cor-ta', 'cor-tb'], confirmados: ['cor-ta', 'cor-tb'], vistos: { 'cor-ta': 'sem uso', 'cor-tb': 'sem uso' } }])
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.leituras(), antes + 1, 'relê depois')
    assert.equal(t.linhaDe('Teste M551 A'), null)
    assert.equal(t.contador(), '29 cores · 0 selecionadas')
    t.fechar()
  }

  // ---------------------------------------------------------------- (c) cor usada + cor livre
  {
    const t = await montar({ coresDeTeste: [['cor-usada', 'Teste Usada'], ['cor-livre', 'Teste Livre']], uso: { 'cor-usada': 1 } })
    await t.clicar(t.caixa('Teste Usada'))
    await t.clicar(t.caixa('Teste Livre'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), '2 cores serão excluídas: Teste Livre (sem uso), Teste Usada (em uso em 1 produto). Cor em uso por algum produto é recusada e continua na lista.')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída; 1 recusada:')
    assert.deepEqual([...t.resultado().querySelectorAll('[data-lista-recusados] li')].map(texto), ['Teste Usada: Cor em uso em 1 produto.'])
    assert.equal(t.linhaDe('Teste Livre'), null, 'a livre saiu')
    assert.deepEqual(t.marcadas(), ['Teste Usada'], 'a usada continua marcada')
    assert.equal(t.contador(), '30 cores · 1 selecionada')
    t.fechar()
  }

  // ---------------------------------------------------------------- (d) modelo (masculino) e composição
  {
    const t = await montar({ aba: 'produtos-modelo', uso: { 'mod-M2 Lisa': 4 } })
    await t.clicar(t.caixa('M2 Lisa'))
    await t.clicar(t.caixa('P8 Sinal'))
    assert.equal(t.contador(), '16 modelos · 2 selecionados')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionados')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), '2 modelos serão excluídos: M2 Lisa (em uso em 4 produtos), P8 Sinal (sem uso). Modelo em uso por algum produto é recusado e continua na lista.')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluído; 1 recusado:')
    assert.deepEqual(t.marcadas(), ['M2 Lisa'])
    assert.equal(t.contador(), '15 modelos · 1 selecionado')
    // Um só: "1 modelo será excluído".
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), '1 modelo será excluído: M2 Lisa (em uso em 4 produtos). Modelo em uso por algum produto é recusado e continua na lista.')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }
  {
    const t = await montar({ aba: 'produtos-composicao', uso: { 'comp-1': 2 } })
    await t.clicar(t.caixa('Kit 1'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), '1 composição será excluída: Kit 1 (em uso em 2 produtos). Composição em uso por algum produto é recusada e continua na lista.')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '0 excluídas; 1 recusada:')
    assert.deepEqual(t.marcadas(), ['Kit 1'])
    await t.clicar(t.caixa('Kit 1'))
    await t.clicar(t.caixa('Kit 8'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(t.contador(), '7 composições · 0 selecionadas')
    t.fechar()
  }

  // ---------------------------------------------------------------- (e) tag em uso
  {
    const t = await montar({ aba: 'tag-envio', uso: { 'tag-.ci': 3 } })
    await t.clicar(t.caixa('.ci'))
    await t.clicar(t.caixa('.pi'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), '2 tags serão excluídas: .ci (em uso em 3 produtos), .pi (sem uso). Atenção: tags controlam estoque e envio.')
    assert.equal(texto(t.naJanela('[data-aviso="contagem"]')), '3 produtos terminam com “.ci”. Excluir mesmo assim?', 'a confirmação de hoje')
    // Cancelar não apaga nada.
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.posts(false).length, 0, 'Cancelar não manda nada')
    assert.deepEqual(t.marcadas(), ['.ci', '.pi'])
    // Excluir: vai com a contagem que a janela mostrou e apaga as duas.
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.posts(false).map((c) => c.body.vistos), [{ 'tag-.ci': 'em uso em 3 produtos', 'tag-.pi': 'sem uso' }])
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.contador(), '4 tags · 0 selecionadas')
    t.fechar()
  }
  {
    // A contagem mudou entre a janela e o Excluir: recusada (o servidor compara) e continua marcada.
    const t = await montar({ aba: 'tag-envio', uso: { 'tag-.sp': 2 } })
    await t.clicar(t.caixa('.sp'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-aviso="contagem"]')), '2 produtos terminam com “.sp”. Excluir mesmo assim?')
    // O servidor passa a contar 5 (produtos novos com a tag) antes do Excluir.
    t.srv.estado.uso['tag-.sp'] = 5
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.posts(false).map((c) => c.body.vistos), [{ 'tag-.sp': 'em uso em 2 produtos' }])
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '0 excluídas; 1 recusada:')
    assert.ok(t.linhaDe('.sp'), 'não saiu')
    assert.deepEqual(t.marcadas(), ['.sp'], 'continua marcada')
    t.fechar()
  }

  // ---------------------------------------------------------------- (f) Novo e Salvado
  {
    const t = await montar({ aba: 'produtos-condicoes', uso: { 'cond-novo': 9 } })
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '2 condições · 2 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), '2 condições serão excluídas: Novo (condição fixa do sistema), Salvado (condição fixa do sistema). Condição em uso por algum produto é recusada e continua na lista. Novo e Salvado nunca saem.')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual(t.marcadas(), ['Novo', 'Salvado'])
    assert.equal(t.contador(), '2 condições · 2 selecionadas')
    t.fechar()
  }

  // ---------------------------------------------------------------- (g) limite, limpar, permissão
  {
    // 1.001 marcadas: a janela avisa, o Excluir não liga e nada vai ao servidor.
    const t = await montar({ coresExtras: 972 })
    assert.equal(t.contador(), '1.001 cores · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 cores · 1.001 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), MOTIVO_LIMITE)
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    assert.equal(t.posts().length, 0, 'nem o "só conferir"')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '1.001 cores · 0 selecionadas', 'o × limpa')
    t.fechar()
  }
  {
    // Trocar de sub-aba limpa (a mesma página, o caminho muda); o Atualizar também.
    const t = await montar({ aba: 'produtos-cor' })
    await t.clicar(t.caixa('Cor 01'))
    await t.clicar(t.caixa('Cor 02'))
    assert.equal(t.contador(), '29 cores · 2 selecionadas')
    await t.trocarAba('tag-envio')
    assert.equal(t.contador(), '6 tags · 0 selecionadas')
    await t.clicar(t.caixa('.dv'))
    assert.equal(t.contador(), '6 tags · 1 selecionada')
    await t.trocarAba('produtos-cor')
    assert.equal(t.contador(), '29 cores · 0 selecionadas', 'voltar à sub-aba não traz a seleção antiga')
    assert.deepEqual(t.marcadas(), [])
    await t.trocarAba('categoria-venda')
    // M-551 + M-579: a Categoria de venda com a peça dela (M-579), sem a seleção das seis.
    assert.equal(t.el.querySelectorAll('[data-selecao]').length, 1, 'Categoria de venda: uma peça só, a dela')
    assert.equal(t.contador(), '1 categoria · 0 selecionadas', 'a seleção das seis não passa para a Categoria de venda')
    assert.deepEqual(t.marcadas(), [])
    assert.ok(t.$('[data-acao="incluir"]'), 'Categoria de venda: + Incluir (M-579)')
    assert.equal(t.$('[data-acao="novo-cadastro"]'), null, 'saiu o + Novo cadastro')
    assert.equal(t.$('[data-coluna="acoes"]'), null, 'sem Ações')
    assert.deepEqual([...t.el.querySelectorAll('thead th')].map(texto), ['', 'Centro de custo', 'Nome'])
    await t.clicar(t.linhaDe('Apple').querySelector('[data-coluna="nome"]'))
    assert.ok(t.$('[data-janela="cadastro"]'), 'Categoria de venda: clicar na linha edita (M-579)')
    await t.clicar(t.$('[data-janela="cadastro"] button[title="Fechar"]'))
    assert.equal(t.$('[data-janela="cadastro"]'), null)
    await t.trocarAba('produtos-modelo')
    await t.clicar(t.caixa('M1 Listrada'))
    const antes = t.leituras()
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.leituras(), antes + 1)
    assert.equal(t.contador(), '16 modelos · 0 selecionados', 'o Atualizar limpa')
    t.fechar()
  }
  {
    // Quem não é administrador: + Incluir, Selecionar todos, caixinhas e lixeira desligados, com a
    // dica; a linha não abre a edição.
    const t = await montar({ aba: 'produtos-cor', role: 'user' })
    const inc = t.$('[data-acao="incluir"]')
    assert.ok(inc.disabled)
    assert.equal(inc.title, 'Só administrador')
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Só administrador')
    assert.ok([...t.el.querySelectorAll('input[data-selecionar]')].every((i) => i.disabled), 'caixinhas desligadas')
    assert.equal(t.$('[data-caixa-selecao]').title, 'Só administrador')
    await t.clicar(t.caixa('Cor 03'))
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.contador(), '29 cores · 0 selecionadas')
    await t.clicar(t.linhaDe('Cor 03').querySelector('[data-coluna="nome"]'))
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'a linha não abre')
    assert.equal(t.linhaDe('Cor 03').getAttribute('tabindex'), null)
    t.fechar()
  }
  console.log('cadastro-produtos-lote-m551: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
