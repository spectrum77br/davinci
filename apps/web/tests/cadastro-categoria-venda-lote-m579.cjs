// Run from apps/web: node tests/cadastro-categoria-venda-lote-m579.cjs
// M-579 (Harry 06/12/2026, regra 18): Cadastros › Categoria de venda com incluir e excluir "como no
// Estoque", pela peça comum da M-550 (composables/useSelecaoLote.ts + SelecaoLoteBarra/Caixa/
// Resultado) e a janela da tela (components/CategoriaVendaExcluirJanela.vue). A página DE VERDADE
// (pages/cadastro-produtos.vue, com o CadastrosTopo, a peça e a janela de verdade) roda num DOM do
// jsdom contra um servidor de mentira com as regras da rota de lote (só dados FALSOS, nenhuma rede;
// as regras de verdade estão em apps/api/tests/test_categorias_venda_lote_m579.py). Os TESTES do
// pedido, na tela:
//  (a) sem Ações; "18 categorias · 0 selecionadas"; lixeira desligada;
//  (b) + Incluir "teste A" e "B" em Celular; marcar as 2: o Excluir liga só com o detalhe; "Não
//      transferir": "2 excluídas";
//  (c) teste C (1 produto), D (sem uso), E em Celular, F (1 produto) em Eletro; marcar C e D, "Não
//      transferir": D sai; C recusada com o motivo, segue marcada;
//  (d) C: "Celular › teste C — 1 produto", total 1, o aviso de hoje e "Isso não volta sozinho.";
//      menu com E, sem C, Eletro e Mala; escolher E: o produto vai para E, C sai, "1 produto foi
//      para teste E.";
//  (e) E e F (2 centros): só "Não transferir" e o aviso; Cancelar não manda nada;
//  (f) a margem mínima grava sem abrir janela e volta no 2º clique; clicar na linha edita; a
//      caixinha de seleção não abre; marcar E e Atualizar limpa;
//  (g) Selecionar todos: "20 categorias · 20 selecionadas"; "×": "0 selecionadas";
//  (h) quem não é administrador: + Incluir, Selecionar todos, caixinhas e lixeira desligados com
//      "Só administrador"; a linha não abre o lápis.
// E: a confirmação de hoje das sem uso do meio (as colunas que andam), o destino que some do menu
// volta para "Não transferir", a troca de sub-aba limpa, o uso que mudou desde a janela é recusado
// e segue marcado, mais de 1.000 de uma vez. (O Layout que limpa: cadastro-produtos-sfc.cjs.)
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
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// reka-ui de mentira: o gatilho do Layout aparece; o menu (portal) não.
const passa = (nome) => ({ name: nome, inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() })
const reka = { PopoverRoot: passa('PopoverRoot'), PopoverTrigger: passa('PopoverTrigger'), PopoverPortal: { render: () => null }, PopoverContent: { render: () => null } }
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === 'reka-ui') return reka
  if (nome === '~/lib/date') return { isoToday: () => '2026-12-06' }
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
// Os nomes que o Nuxt põe sozinho na página.
const GLOBAIS = ['ref', 'computed', 'definePageMeta', 'useApi', 'useAuthStore', 'useRoute']
function componente(rel, globais = []) {
  const fonte = ler(rel)
  assert.doesNotMatch(fonte, /bling/i, `${rel}: sem citar o sistema de hoje`)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [])
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const codigo = transpile(s.content)
  return (valores = {}) => {
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', ...globais, codigo)(requerer, mod, mod.exports, ...globais.map((g) => valores[g]))
    return mod.exports.default
  }
}
const Pagina = componente('../pages/cadastro-produtos.vue', GLOBAIS)
const PECAS = Object.fromEntries(
  ['CadastrosTopo', 'SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'CategoriaVendaExcluirJanela'].map((n) => [n, componente(`../components/${n}.vue`)()]),
)
const fonteJanela = ler('../components/CategoriaVendaExcluirJanela.vue')
const vazio = (nome) => ({ name: nome, inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('span', { 'data-stub': nome }, slots.default?.()) })
// O Button do shadcn: um <button> com o que vier.
const Botao = { name: 'Button', inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs }, slots.default?.()) }

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })

// ---------------------------------------------------------------- o servidor de mentira
// As 18 categorias "de hoje" (3 centros × 6, "Queima de estoque" de Mala inativa); as de teste
// entram pelo + Incluir ou por `teste()`. O lote segue as regras da rota de verdade (services/
// categorias_venda_lote.py): sem uso sai; em uso só com o destino (outra ativa do mesmo centro,
// fora das marcadas) e com o uso que a janela mostrou; "Não transferir": "em uso: N produtos".
const CENTROS = [
  { id: 'r-cel', nome: 'Celular', aceita_categoria: true, tabela: 'Contas Celular' },
  { id: 'r-ele', nome: 'Eletro', aceita_categoria: true, tabela: 'Contas Eletro' },
  { id: 'r-mala', nome: 'Mala', aceita_categoria: true, tabela: 'Contas Mala' },
]
const TIPOS = [
  { id: 't1', nome: 'Categoria', chave: 'categoria', tabela: 'Produtos 2' },
  { id: 'tv', nome: 'Categoria de venda', chave: 'categoria_venda', tabela: 'Contas' },
  { id: 't2', nome: 'Tag de envio', chave: 'tag_envio', tabela: 'Produtos 2' },
]
const NOMES = ['Apple', 'Avulso', 'Diversos', 'Queima de estoque', 'Regular', 'Salvado']
const qtd = (n) => (n === 1 ? '1 produto' : `${n} produtos`)

function servidor({ role = 'admin' } = {}) {
  let seq = 0
  const cats = []
  const novo = (centro, nome, over = {}) => {
    const c = { id: `v${++seq}`, centro, nome, ativa: true, obedece: !['Avulso', 'Salvado'].includes(nome), produtos: 0, ...over }
    cats.push(c)
    return c
  }
  for (const r of CENTROS) for (const n of NOMES) novo(r.id, n, { ativa: !(r.id === 'r-mala' && n === 'Queima de estoque') })
  const centroNome = (id) => CENTROS.find((r) => r.id === id).nome
  const doCentro = (id) => cats.filter((c) => c.centro === id)
  const linha = (c) => ({
    id: c.id, tipo_id: 'tv', tipo_nome: 'Categoria de venda', tipo_chave: 'categoria_venda', nome: c.nome,
    tabela: `Contas ${centroNome(c.centro)}`, centro_custo: centroNome(c.centro), ativa: c.ativa, obedece_margem_minima: c.obedece,
  })
  const detalhe = (c) => {
    const lista = doCentro(c.centro)
    const i = lista.indexOf(c)
    return {
      texto: c.produtos ? qtd(c.produtos) : 'sem uso',
      centro_custo: centroNome(c.centro),
      centro_id: c.centro,
      em_uso: c.produtos > 0,
      produtos: c.produtos,
      contas: 0,
      produtos_tela_produtos: 0,
      mensagem: c.produtos ? `“${c.nome}” (${centroNome(c.centro)}) está em uso: ${qtd(c.produtos)} da Tabela de Preços.` : null,
      avisos: c.avisos ?? [],
      // as que vêm depois andam uma posição na aba Contas; 2 contas no centro
      sobem: lista.slice(i + 1).map((x) => x.nome),
      contas_centro: 2,
      destinos: c.produtos ? lista.filter((x) => x !== c && x.ativa).map((x) => ({ id: x.id, nome: x.nome })) : [],
    }
  }
  const calls = []
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    calls.push({ url, method: metodo, body: opts.body })
    await new Promise((r) => setTimeout(r, 0))
    if (metodo === 'GET' && url === '/api/produto-cadastros') {
      return { tipos: TIPOS, cadastros: cats.map(linha), centros_custo: CENTROS }
    }
    if (metodo === 'POST' && url === '/api/produto-cadastros/categorias-venda') {
      return linha(novo(opts.body.centro_custo_id, opts.body.nome))
    }
    const m = /^\/api\/produto-cadastros\/categorias-venda\/(v\d+)$/.exec(url)
    if (metodo === 'PATCH' && m) {
      const c = cats.find((x) => x.id === m[1])
      if (typeof opts.body.obedece_margem_minima === 'boolean') c.obedece = opts.body.obedece_margem_minima
      if (opts.body.nome) c.nome = opts.body.nome
      return linha(c)
    }
    if (metodo === 'POST' && url === '/api/produto-cadastros/categorias-venda/excluir-varios') {
      if (role !== 'admin') throw erro(403, { code: 'admin_only' })
      const b = opts.body
      if (b.so_conferir) {
        const detalhes = {}
        const recusados = []
        for (const id of b.ids) {
          const c = cats.find((x) => x.id === id)
          if (c) detalhes[id] = detalhe(c)
          else recusados.push({ id, motivo: 'Categoria de venda não encontrada.' })
        }
        return { detalhes, recusados }
      }
      const excluidos = []
      const recusados = []
      let foram = 0
      let para = null
      for (const id of b.ids) {
        const c = cats.find((x) => x.id === id)
        if (!c) { recusados.push({ id, motivo: 'Categoria de venda não encontrada.' }); continue }
        const agora = c.produtos ? qtd(c.produtos) : 'sem uso'
        const confirmado = b.confirmados.includes(id)
        if (confirmado && b.vistos[id] !== agora) { recusados.push({ id, motivo: `O uso mudou desde a conferência (agora: ${agora}). Abra a janela de novo.` }); continue }
        if (!c.produtos && !confirmado) { recusados.push({ id, motivo: 'Confira antes de excluir: abra a janela de novo.' }); continue }
        if (!c.produtos) { cats.splice(cats.indexOf(c), 1); excluidos.push(id); continue }
        if (!b.destino_id) { recusados.push({ id, motivo: `em uso: ${agora}` }); continue }
        if (b.ids.includes(b.destino_id)) { recusados.push({ id, motivo: 'O destino escolhido também está marcado para sair: nada foi transferido.' }); continue }
        const d = cats.find((x) => x.id === b.destino_id)
        if (!d || !d.ativa || d.centro !== c.centro) { recusados.push({ id, motivo: `Escolha outra categoria de venda ativa de ${centroNome(c.centro)}.` }); continue }
        if (!confirmado) { recusados.push({ id, motivo: 'Confira o uso antes de transferir: abra a janela de novo.' }); continue }
        d.produtos += c.produtos
        foram += c.produtos
        para = d.nome
        cats.splice(cats.indexOf(c), 1)
        excluidos.push(id)
      }
      const r = { excluidos, recusados, notas: [] }
      if (foram) r.mensagem = `${qtd(foram)} ${foram === 1 ? 'foi' : 'foram'} para ${para}.`
      return r
    }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  return { cats, novo, calls, api, porNome: (nome) => cats.find((c) => c.nome === nome) }
}

// ---------------------------------------------------------------- a página
async function montar({ role = 'admin', srv = servidor({ role }), aba = 'categoria-venda' } = {}) {
  const route = Vue.reactive({ params: { aba } })
  const comp = Pagina({
    ref: Vue.ref,
    computed: Vue.computed,
    definePageMeta: () => {},
    useApi: () => ({ api: srv.api }),
    useAuthStore: () => ({ user: { role } }),
    useRoute: () => route,
  })
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  for (const n of ['RouteTabs', 'CadastrosSubAbas']) app.component(n, vazio(n))
  app.component('Button', Botao)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s) || document.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const tr = (nome) => el.querySelector(`tr[data-cadastro="${nome}"]`)
  const caixa = (nome) => tr(nome)?.querySelector('input[data-selecionar]')
  const marcadas = () => [...el.querySelectorAll('tr[data-cadastro]')].filter((t) => t.querySelector('input[data-selecionar]')?.checked).map((t) => t.dataset.cadastro)
  const contador = () => texto($('[data-contador]')?.firstChild)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const lote = () => srv.calls.filter((c) => c.url.endsWith('/excluir-varios'))
  const escolher = async (valor) => {
    const s = naJanela('select[data-campo="transferir-para"]')
    s.value = valor
    s.dispatchEvent(new window.Event('change', { bubbles: true }))
    await esperar()
  }
  return {
    el, $, srv, route, clicar, tr, caixa, marcadas, contador, janela, naJanela, lote, escolher,
    fechar: () => { app.unmount(); el.remove() },
  }
}
// O + Incluir de verdade: a janela do "+ Novo cadastro", centro e nome, Salvar.
async function incluir(t, centro, nome) {
  await t.clicar('[data-acao="incluir"]')
  const jan = t.$('[data-janela="cadastro"]')
  assert.ok(jan, 'o + Incluir abre a janela do + Novo cadastro')
  assert.equal(texto(jan.querySelector('h3')), 'Novo cadastro')
  const sel = jan.querySelector('select[data-campo="cadastro-centro"]')
  sel.value = CENTROS.find((r) => r.nome === centro).id
  sel.dispatchEvent(new window.Event('change', { bubbles: true }))
  const nomeIn = jan.querySelector('input[data-campo="cadastro-nome"]')
  nomeIn.value = nome
  nomeIn.dispatchEvent(new window.Event('input', { bubbles: true }))
  await esperar()
  await t.clicar(jan.querySelector('[data-acao="salvar-cadastro"]'))
  assert.equal(t.$('[data-janela="cadastro"]'), null, 'salvou e fechou')
}

;(async () => {
  // ---------------------------------------------------------------- o desenho da janela
  assert.match(fonteJanela, /Transferir os produtos para/)
  assert.match(fonteJanela, /<option value="">Não transferir<\/option>/)
  assert.match(fonteJanela, /Para transferir, marque em uso de um centro só\./)
  assert.match(fonteJanela, /Isso não volta sozinho\./)
  assert.match(fonteJanela, /class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-60"/, 'o menu como os da janela de cadastro')
  assert.match(fonteJanela, /class="max-h-48 overflow-y-auto rounded border border-destructive\/50 bg-destructive\/10 px-3 py-2 text-xs text-destructive space-y-1"/, 'o quadro vermelho de hoje')

  // (a) sem Ações; a barra; "18 categorias · 0 selecionadas"; lixeira desligada, sem "×".
  {
    const t = await montar()
    assert.equal(t.el.querySelectorAll('tr[data-cadastro]').length, 18)
    const ths = [...t.el.querySelectorAll('thead th')].map((th) => texto(th))
    assert.deepEqual(ths, ['', 'Centro de custo', 'Nome', 'Obedece a margem mínima'], 'sem Ações; a seleção na 1ª coluna')
    assert.equal(t.el.querySelector('[data-coluna="acoes"]'), null)
    assert.equal(t.el.querySelector('[data-acao="editar"]'), null)
    const barra = t.$('[data-cadastros-barra]')
    const ordem = ['layout', 'excel', 'atualizar', 'incluir'].map((a) => [...barra.querySelectorAll('[data-acao]')].findIndex((b) => b.dataset.acao === a))
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), 'Layout | Excel | Atualizar | + Incluir')
    assert.equal(t.$('[data-acao="novo-cadastro"]'), null, 'saiu o + Novo cadastro')
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(t.$('[data-acao="incluir"] [data-icone="Plus"]'))
    assert.equal(t.$('[data-acao="incluir"]').className, 'btn btn-sm h-7 py-0', 'branco')
    const direita = barra.querySelector('[data-selecao]')
    assert.ok(direita, 'à direita, a peça')
    assert.equal(t.contador(), '18 categorias · 0 selecionadas')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true, 'lixeira desligada')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, false)
    t.fechar()
  }

  // (b) + Incluir "teste A" e "B" em Celular; marcar as 2; o Excluir só liga com o detalhe; "Não
  // transferir" (sem uso: o menu nem aparece); "2 excluídas".
  {
    const srv = servidor()
    // O "só conferir" fica preso até `soltar()` (o detalhe que demora).
    const apiReal = srv.api
    const pedidos = []
    let soltar = null
    srv.api = async (url, opts) => {
      if (opts?.body?.so_conferir) {
        pedidos.push(opts.body)
        await new Promise((r) => { soltar = r })
      }
      return apiReal(url, opts)
    }
    const t = await montar({ srv })
    await incluir(t, 'Celular', 'teste A')
    await incluir(t, 'Celular', 'teste B')
    assert.deepEqual(srv.calls.filter((c) => c.method === 'POST' && c.url === '/api/produto-cadastros/categorias-venda').map((c) => c.body), [
      { centro_custo_id: 'r-cel', nome: 'teste A' }, { centro_custo_id: 'r-cel', nome: 'teste B' },
    ], 'a mesma gravação do + Novo cadastro')
    assert.equal(t.contador(), '20 categorias · 0 selecionadas')
    await t.clicar(t.caixa('teste A'))
    await t.clicar(t.caixa('teste B'))
    assert.equal(t.contador(), '20 categorias · 2 selecionadas')
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'a caixinha não abre a janela')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.janela(), 'a janela abre')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.ok(t.naJanela('[data-aviso="detalhe-carregando"]'), 'Conferindo…')
    assert.equal(t.naJanela('[data-acao="confirmar-selecao"]').disabled, true, 'o Excluir espera o detalhe')
    assert.deepEqual(pedidos, [{ destino_id: null, ids: [srv.porNome('teste A').id, srv.porNome('teste B').id], so_conferir: true }])
    soltar()
    await esperar()
    const itens = [...t.naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto)
    assert.deepEqual(itens, ['Celular › teste A — sem uso', 'Celular › teste B — sem uso'])
    assert.equal(t.naJanela('select[data-campo="transferir-para"]'), null, 'sem em uso: sem o menu')
    assert.equal(t.naJanela('[data-aviso="em-uso"]'), null)
    // As duas no fim da lista do centro: nenhuma coluna fica para andar, só a margem/frete delas.
    assert.deepEqual([...t.naJanela('[data-aviso="colunas"]').querySelectorAll('li')].map(texto), [
      'A margem e o frete de “teste A” nas 2 contas são apagados.',
      'Não dá para desfazer.',
    ])
    assert.equal(t.naJanela('[data-acao="confirmar-selecao"]').disabled, false, 'liga com o detalhe')
    assert.equal(texto(t.naJanela('[data-acao="confirmar-selecao"]')), 'Excluir')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.$('[data-lista-recusados]'), null)
    assert.equal(t.tr('teste A'), null)
    assert.equal(t.tr('teste B'), null)
    assert.equal(t.contador(), '18 categorias · 0 selecionadas')
    t.fechar()
  }

  // (c) teste C (produto 1), D, E em Celular e F (produto 2) em Eletro. Marcar C e D, "Não
  // transferir": D sai; C recusada com o motivo, segue marcada. O menu de C: E (e as ativas de
  // Celular), sem C, D, Eletro e Mala.
  {
    const srv = servidor()
    const C = srv.novo('r-cel', 'teste C', { produtos: 1 })
    const D = srv.novo('r-cel', 'teste D')
    const E = srv.novo('r-cel', 'teste E')
    const F = srv.novo('r-ele', 'teste F', { produtos: 1 })
    // As de teste no fim da lista do centro (a ordem das colunas); a tela ordena por nome.
    const t = await montar({ srv })
    assert.equal(t.contador(), '22 categorias · 0 selecionadas')
    await t.clicar(t.caixa('teste C'))
    await t.clicar(t.caixa('teste D'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    const itens = [...t.naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto)
    assert.deepEqual(itens, ['Celular › teste C — 1 produto', 'Celular › teste D — sem uso'])
    // b) o quadro de hoje das em uso, o total e "Isso não volta sozinho."
    const quadro = t.naJanela('[data-aviso="em-uso"]')
    assert.ok(quadro)
    assert.deepEqual([...quadro.querySelectorAll('[data-texto="mensagem-hoje"]')].map(texto), ['“teste C” (Celular) está em uso: 1 produto da Tabela de Preços.'])
    assert.equal(texto(quadro.querySelector('[data-texto="total"]')), 'Total: 1 produto muda de categoria.')
    assert.equal(texto(quadro.querySelector('[data-texto="nao-volta"]')), 'Isso não volta sozinho.')
    assert.equal(quadro.querySelectorAll('[data-texto="destino"]').length, 0, 'sem destino, sem o que acontece')
    // a) a confirmação de hoje de D (do meio): a coluna que anda e a margem/frete apagados.
    assert.deepEqual([...t.naJanela('[data-aviso="colunas"]').querySelectorAll('li')].map(texto), [
      'Celular › teste D: na aba Contas, a coluna “teste E” anda uma posição, levando a margem e o frete de cada conta.',
      'A margem e o frete de “teste D” nas 2 contas são apagados.',
      'Não dá para desfazer.',
    ])
    // c) o menu: "Não transferir" já escolhida; as ativas de Celular fora as marcadas (C e D).
    const menu = t.naJanela('select[data-campo="transferir-para"]')
    assert.equal(menu.value, '')
    assert.equal(menu.disabled, false)
    const opcoes = [...menu.options].map((o) => o.text)
    assert.deepEqual(opcoes, ['Não transferir', 'Apple', 'Avulso', 'Diversos', 'Queima de estoque', 'Regular', 'Salvado', 'teste E'])
    assert.ok(!opcoes.includes('teste C') && !opcoes.includes('teste D'), 'sem as marcadas')
    assert.ok(!opcoes.includes('teste F') && !opcoes.includes('Mala'), 'sem Eletro e Mala')
    assert.equal(texto(t.naJanela('[data-aviso="nao-transferir"]')), 'Sem transferir, as em uso são recusadas e continuam marcadas.')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    const b = t.lote().at(-1).body
    assert.deepEqual(b, { destino_id: null, ids: [C.id, D.id], confirmados: [C.id, D.id], vistos: { [C.id]: '1 produto', [D.id]: 'sem uso' } })
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída; 1 recusada:')
    assert.deepEqual([...t.$('[data-lista-recusados]').querySelectorAll('li')].map(texto), ['Celular › teste C: em uso: 1 produto'])
    assert.equal(t.$('[data-texto="mensagem"]'), null, 'nada transferido')
    assert.equal(t.tr('teste D'), null, 'D saiu')
    assert.deepEqual(t.marcadas(), ['teste C'], 'C segue marcada')
    assert.equal(t.contador(), '21 categorias · 1 selecionada')

    // (d) C com destino E: o que acontece com o destino; o lote com E; "1 produto foi para teste E."
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.$('[data-texto="resultado"]'), null, 'a janela nova limpa o resultado anterior')
    assert.deepEqual([...t.naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['Celular › teste C — 1 produto'])
    assert.equal(t.naJanela('select[data-campo="transferir-para"]').value, '', 'cada janela começa em "Não transferir"')
    await t.escolher(E.id)
    assert.deepEqual([...t.naJanela('[data-aviso="em-uso"]').querySelectorAll('[data-texto="destino"]')].map(texto), [
      'O produto passa para “teste E” (Celular).',
      'O preço desse produto passa a usar a margem e o frete de “teste E”.',
    ])
    assert.equal(t.naJanela('[data-aviso="nao-transferir"]'), null)
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.lote().at(-1).body, { destino_id: E.id, ids: [C.id], confirmados: [C.id], vistos: { [C.id]: '1 produto' } })
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(texto(t.$('[data-texto="mensagem"]')), '1 produto foi para teste E.')
    assert.equal(t.tr('teste C'), null)
    assert.equal(srv.porNome('teste E').produtos, 1, 'o produto 1 foi para E')
    assert.deepEqual(t.marcadas(), [])
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)

    // (e) E e F (2 centros): só "Não transferir" e o aviso; Cancelar não manda nada.
    await t.clicar(t.caixa('teste E'))
    await t.clicar(t.caixa('teste F'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...t.naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['Celular › teste E — 1 produto', 'Eletro › teste F — 1 produto'])
    assert.equal(texto(t.naJanela('[data-texto="total"]')), 'Total: 2 produtos mudam de categoria.')
    const m2 = t.naJanela('select[data-campo="transferir-para"]')
    assert.deepEqual([...m2.options].map((o) => o.text), ['Não transferir'])
    assert.equal(m2.disabled, true)
    assert.equal(texto(t.naJanela('[data-aviso="dois-centros"]')), 'Para transferir, marque em uso de um centro só.')
    const antes = t.lote().length
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.lote().length, antes, 'Cancelar não manda nada')
    assert.deepEqual(t.marcadas(), ['teste E', 'teste F'], 'Cancelar não desmarca')
    await t.clicar('[data-acao="limpar-selecao"]')

    // (f) a margem mínima grava sem abrir janela e volta no 2º clique.
    const margem = () => t.tr('teste E').querySelector('input[data-acao="margem-minima"]')
    assert.equal(margem().checked, true)
    await t.clicar(margem())
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'a margem não abre a janela')
    assert.equal(srv.porNome('teste E').obedece, false)
    assert.equal(margem().checked, false)
    await t.clicar(margem())
    assert.equal(srv.porNome('teste E').obedece, true, 'volta no 2º clique')
    assert.deepEqual(srv.calls.filter((c) => c.method === 'PATCH').map((c) => c.body), [{ obedece_margem_minima: false }, { obedece_margem_minima: true }])
    assert.deepEqual(t.marcadas(), [], 'a margem não marca a linha')
    // clicar na linha edita (a janela do lápis); a caixinha de seleção não abre.
    await t.clicar(t.tr('teste E').querySelector('[data-coluna="nome"]') || t.tr('teste E').children[2])
    const jan = t.$('[data-janela="cadastro"]')
    assert.ok(jan, 'clicar na linha edita')
    assert.equal(texto(jan.querySelector('h3')), 'Editar cadastro')
    assert.equal(jan.querySelector('input[data-campo="cadastro-nome"]').value, 'teste E')
    assert.equal(jan.querySelector('[data-acao="excluir"]'), null, 'a janela de editar sem Excluir')
    await t.clicar(jan)
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'fecha pelo fundo')
    assert.equal(t.tr('teste E').getAttribute('tabindex'), '0', 'a linha pelo teclado')
    t.tr('teste E').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    assert.ok(t.$('[data-janela="cadastro"]'), 'Enter na linha edita')
    await t.clicar(t.$('[data-janela="cadastro"]'))
    // marcar E e Atualizar limpa (e relê).
    await t.clicar(t.caixa('teste E'))
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'a caixinha não abre a janela')
    assert.deepEqual(t.marcadas(), ['teste E'])
    const leituras = () => srv.calls.filter((c) => c.url === '/api/produto-cadastros').length
    const l0 = leituras()
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.marcadas(), [], 'Atualizar limpa')
    assert.equal(leituras(), l0 + 1)

    // (g) Selecionar todos: "20 categorias · 20 selecionadas"; "×": "0 selecionadas".
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '20 categorias · 20 selecionadas')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '20 categorias · 0 selecionadas')

    // A troca de sub-aba limpa (e a peça não pega linha das outras).
    await t.clicar(t.caixa('teste E'))
    t.route.params.aba = 'tag-envio'
    await esperar()
    // M-551 + M-579: na Tag de envio, a peça dela (M-551), sem a seleção da Categoria de venda; lá
    // também saiu o + Novo cadastro.
    assert.equal(t.el.querySelectorAll('[data-selecao]').length, 1, 'uma peça só por sub-aba')
    assert.equal(t.contador(), '0 tags · 0 selecionadas', 'a peça da Tag de envio (M-551), não a da Categoria de venda')
    assert.equal(t.$('[data-acao="novo-cadastro"]'), null)
    t.route.params.aba = 'categoria-venda'
    await esperar()
    assert.deepEqual(t.marcadas(), [], 'a sub-aba limpa')

    // O servidor recusa o que mudou desde a janela (outra pessoa pôs um produto em D2): a
    // recusada segue marcada, com o motivo.
    const D2 = srv.novo('r-cel', 'teste D2')
    await t.clicar('[data-acao="atualizar"]')
    await t.clicar(t.caixa('teste D2'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...t.naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['Celular › teste D2 — sem uso'])
    D2.produtos = 3
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual([...t.$('[data-lista-recusados]').querySelectorAll('li')].map(texto), ['Celular › teste D2: O uso mudou desde a conferência (agora: 3 produtos). Abra a janela de novo.'])
    assert.deepEqual(t.marcadas(), ['teste D2'])
    assert.ok(srv.porNome('teste D2'), 'não saiu')
    t.fechar()
  }

  // Revisão: a em uso com nome reservado tem o aviso de hoje ("não dá para criar de novo"): com
  // "Não transferir" ela não sai e o aviso não aparece; com o destino ela sai e o aviso aparece,
  // como na lixeira de hoje. A sem uso cuja conferência falhou não sai (o servidor recusa).
  {
    const srv = servidor()
    const reservado = '“teste R” é um nome reservado: depois de excluída, não dá para criar de novo pela tela.'
    const R = srv.novo('r-cel', 'teste R', { produtos: 2, avisos: [reservado] })
    const E = srv.novo('r-cel', 'teste E')
    const t = await montar({ srv })
    await t.clicar(t.caixa('teste R'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.naJanela('[data-aviso="avisos"]'), null, '"Não transferir": a em uso não sai, sem o aviso')
    await t.escolher(E.id)
    assert.deepEqual([...t.naJanela('[data-aviso="avisos"]').querySelectorAll('li')].map(texto), [reservado])
    await t.escolher('')
    assert.equal(t.naJanela('[data-aviso="avisos"]'), null)
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  // O destino escolhido que some do menu (a seleção mudou com a janela aberta: a janela fecha e,
  // na próxima, volta para "Não transferir").
  {
    const srv = servidor()
    srv.novo('r-cel', 'teste C', { produtos: 2 })
    const E = srv.novo('r-cel', 'teste E')
    const t = await montar({ srv })
    await t.clicar(t.caixa('teste C'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.escolher(E.id)
    assert.equal(t.naJanela('select[data-campo="transferir-para"]').value, E.id)
    assert.equal(texto(t.naJanela('[data-texto="total"]')), 'Total: 2 produtos mudam de categoria.')
    assert.deepEqual([...t.naJanela('[data-aviso="em-uso"]').querySelectorAll('[data-texto="destino"]')].map(texto), [
      'Os 2 produtos passam para “teste E” (Celular).',
      'Os preços desses produtos passam a usar a margem e o frete de “teste E”.',
    ])
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar(t.caixa('teste E'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    const menu = t.naJanela('select[data-campo="transferir-para"]')
    assert.equal(menu.value, '', 'E marcada: fora do menu e de volta a "Não transferir"')
    assert.ok(![...menu.options].some((o) => o.value === E.id))
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  // (h) quem não é administrador: + Incluir, Selecionar todos, caixinhas e lixeira desligados com
  // "Só administrador"; a linha não abre o lápis; nada vai ao servidor.
  {
    const srv = servidor({ role: 'user' })
    const t = await montar({ role: 'user', srv })
    const inc = t.$('[data-acao="incluir"]')
    assert.equal(inc.disabled, true)
    assert.equal(inc.title, 'Só administrador')
    const todos = t.$('[data-acao="selecionar-todos"]')
    assert.equal(todos.disabled, true)
    assert.equal(todos.closest('label').title, 'Só administrador')
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    assert.equal(lixeira.disabled, true)
    assert.equal(lixeira.title, 'Só administrador')
    assert.ok(t.caixa('Apple').disabled)
    assert.equal(t.caixa('Apple').closest('[data-caixa-selecao]').title, 'Só administrador')
    await t.clicar(t.caixa('Apple'))
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.contador(), '18 categorias · 0 selecionadas')
    assert.equal(t.tr('Apple').getAttribute('tabindex'), null)
    await t.clicar(t.tr('Apple').children[2])
    assert.equal(t.$('[data-janela="cadastro"]'), null, 'a linha não abre o lápis')
    assert.ok(t.tr('Apple').querySelector('input[data-acao="margem-minima"]').disabled, 'a margem como antes: travada')
    assert.equal(t.lote().length, 0)
    t.fechar()
  }

  // Mais de 1.000 de uma vez: a janela avisa, o Excluir não liga e nada vai ao servidor.
  {
    const srv = servidor()
    for (let i = 0; i < 990; i++) srv.novo('r-mala', `teste ${String(i).padStart(4, '0')}`)
    const t = await montar({ srv })
    assert.equal(t.contador(), '1.008 categorias · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.naJanela('[data-aviso="limite"]'))
    assert.equal(t.naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    assert.equal(t.lote().length, 0, 'nem o "só conferir" vai')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  console.log('cadastro-categoria-venda-lote-m579: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
