// Run from apps/web: node tests/tarefas-selecao-m559.cjs
// M-559 (06/12/2026, pedido do dono, regra 18): Configurações › Tarefas inclui e exclui como
// Estoque › Produtos, pela peça comum da M-550. Barra à esquerda: recarregar | + Incluir (branco,
// no lugar do "Nova tarefa", a mesma janela) | Todos responsáveis | Conector do Claude; à direita,
// Selecionar todos | lixeira | "61 tarefas · 0 selecionadas" ×. Caixinha na frente de cada linha
// (marca sem abrir a janela da tarefa); o "deletar" saiu da janela da tarefa; "Concluir" fica na
// coluna Feita? e não abre a janela nem marca. A lixeira manda as marcadas para POST
// /api/tarefas/excluir-varios (sem "só conferir": o Excluir liga assim que a janela abre).
//
// Monta o pages/tarefas.vue DE VERDADE num DOM do jsdom (com a peça de verdade), com um servidor
// dublê (nenhuma tarefa real, nada de rede). Os testes do pedido:
//  (a) barra como no item 1, sem "Nova tarefa"; à direita Selecionar todos, lixeira e "61 tarefas
//      · 0 selecionadas";
//  (b) + Incluir abre a janela de hoje: criar "TESTE padrão A" e "TESTE padrão B"; o contador sobe 2;
//  (c) marcar as 2: "· 2 selecionadas"; a janela lista as duas, Excluir ligado; apaga só elas,
//      "2 excluídas", o contador volta;
//  (d) filtrar um responsável e Selecionar todos: marca só as visíveis dele; × limpa;
//  (e) marcar "TESTE padrão C" e trocar o responsável ou recarregar: a seleção limpa;
//  (f) a linha abre a janela sem o "deletar"; a caixinha marca sem abrir; "Concluir" não abre a
//      janela nem marca a linha;
//  (g) Concluir em "TESTE padrão C" grava como hoje; depois sai pela lixeira;
//  (h1) sem marcadas, lixeira desligada; quem não é administrador: lixeira e caixinhas desligadas,
//       com a dica "Só administrador", sem + Incluir;
//  (h2) recusada pela rota (motivo de cada uma): segue marcada; a rota inteira recusada (403) ou
//       sem rede: todas seguem marcadas; 1.001 marcadas: a janela avisa e não chama o servidor.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/tarefas' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
globalThis.confirm = () => true
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const { isoToday } = requerer('~/lib/date')

// O mundo de cada montagem (a pessoa e o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useAuthStore: () => ({ isAdmin: G.user.role === 'admin', user: G.user }),
  useToasts: () => ({ error: (t, l) => G.toasts.push([t, l]), success() {}, warning() {}, info() {} }),
  useState: (_k, ini) => Vue.ref(ini()),
}
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return { comp: mod.exports.default, fonte }
}
const { comp: Pagina, fonte } = componente('../pages/tarefas.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')

const nada = { render: () => null }
const STUBS = {
  RouteTabs: nada,
  // 09/12/2026: Tarefas é a 3ª aba de Cadastros › Usuários (o topo de Cadastros, só do administrador).
  CadastrosTopo: { setup: (_p, { slots }) => () => Vue.h('div', { 'data-cadastros-topo': '' }, slots.default?.()) },
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  Label: { setup: (_p, { slots }) => () => Vue.h('label', slots.default?.()) },
  Input: {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue'],
    setup: (p, { attrs, emit }) => () => Vue.h('input', { ...attrs, type: p.type || 'text', value: p.modelValue, onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
  SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado,
}

// ---------------------------------------------------------------- o servidor dublê
const SUMIU = 'Tarefa não encontrada (já tinha saído).'
const PESSOAS = [
  { id: 'p-ana', email: 'ana@teste', name: 'Ana Teste' },
  { id: 'p-bia', email: 'bia@teste', name: 'Bia Teste' },
]
const linhaTarefa = (id, o = {}) => ({
  id, responsavel_id: 'p-ana', responsavel_name: 'Ana Teste', responsavel_email: 'ana@teste',
  data_inicio: '2026-12-01', data_conclusao: null, tarefa: `tarefa de teste ${id}`, observacao: null,
  created_by: null, created_at: '2026-12-01T12:00:00Z', updated_at: '2026-12-01T12:00:00Z', ...o,
})

// `n` tarefas de teste (as 5 primeiras da Bia, o resto da Ana). `quebrar`: os ids cuja exclusão dá
// erro no servidor (seguem existindo); `rotaRecusa`: a rota inteira responde 403 (a pessoa deixou de
// ser administradora) ou cai (rede).
function mundo({ user, n = 61, quebrar = [], rotaRecusa = null } = {}) {
  const w = {
    user,
    toasts: [],
    chamadas: [], // [método, url, corpo]
    lotes: [], // o corpo de cada POST da lixeira
    tarefas: Array.from({ length: n }, (_, i) => linhaTarefa(`t${i + 1}`, i < 5 ? { responsavel_id: 'p-bia', responsavel_name: 'Bia Teste', responsavel_email: 'bia@teste' } : {})),
    quebrar: new Set(quebrar),
    rotaRecusa,
    novas: 0,
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    const admin = w.user.role === 'admin'
    if (url === '/api/tarefas' && metodo === 'GET') {
      return (admin ? w.tarefas : w.tarefas.filter((t) => t.responsavel_id === w.user.id)).map((t) => ({ ...t }))
    }
    if (url.startsWith('/api/users?')) return { items: PESSOAS }
    if (url === '/api/tarefas' && metodo === 'POST') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const p = PESSOAS.find((x) => x.id === opts.body.responsavel_id)
      const t = linhaTarefa(`nova-${++w.novas}`, {
        responsavel_id: p.id, responsavel_name: p.name, responsavel_email: p.email,
        data_inicio: opts.body.data_inicio, tarefa: opts.body.tarefa,
      })
      w.tarefas.unshift(t)
      return { ...t }
    }
    if (url === '/api/tarefas/excluir-varios' && metodo === 'POST') {
      const b = opts.body
      w.lotes.push(JSON.parse(JSON.stringify(b)))
      if (w.rotaRecusa === 'rede') throw new Error('rede')
      if (!admin || w.rotaRecusa === 403) throw recusa(403, { code: 'admin_only' })
      if (b.so_conferir) throw recusa(400, 'Esta tela não tem a conferência por item.')
      if (b.ids.length > 1000) return { excluidos: [], recusados: b.ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
      const excluidos = []
      const recusados = []
      for (const id of b.ids) {
        const t = w.tarefas.find((x) => x.id === id)
        if (!t) recusados.push({ id, nome: id, motivo: SUMIU })
        else if (w.quebrar.has(id)) recusados.push({ id, nome: `${t.tarefa} · ${t.responsavel_name}`, motivo: 'Não deu para concluir agora. Tente de novo.' })
        else {
          w.tarefas = w.tarefas.filter((x) => x.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    const patch = /^\/api\/tarefas\/([^/]+)$/.exec(url)
    if (patch && metodo === 'PATCH') {
      const t = w.tarefas.find((x) => x.id === patch[1])
      Object.assign(t, opts.body, { updated_at: '2026-12-06T12:00:00Z' })
      return { ...t }
    }
    if (patch && metodo === 'DELETE') throw new Error('a tela não usa mais o DELETE de um item')
    if (url === '/api/claude-conector') return []
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null

async function montar(w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  // As linhas da tabela (a caixinha na 1ª coluna; a Tarefa na 5ª).
  const linhas = () => $$('table.tabela-padrao tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  const linha = (nome) => linhas().find((tr) => texto(tr.children[4]) === nome)
  const caixa = (nome) => linha(nome)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const marcadas = () => linhas().filter((tr) => tr.querySelector('input[data-selecionar]').checked).map((tr) => texto(tr.children[4]))
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const modal = (titulo) => [...el.querySelectorAll('h2')].find((h) => texto(h) === titulo)?.closest('.fixed') ?? null
  const escolher = async (s, valor) => {
    s.value = valor
    s.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  const digitar = async (s, valor) => {
    s.value = valor
    s.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  // + Incluir → a janela de hoje → criar.
  const criar = async (nome, responsavel = 'p-ana') => {
    await clicar('[data-acao="incluir"]')
    const m = modal('Nova tarefa')
    assert.ok(m, 'a janela "Nova tarefa" abriu')
    await escolher(m.querySelector('select'), responsavel)
    await digitar(m.querySelector('textarea'), nome)
    await clicar([...m.querySelectorAll('button')].find((b) => texto(b) === 'Criar'))
    assert.equal(modal('Nova tarefa'), null, 'a janela fechou')
  }
  return {
    el, $, $$, clicar, linhas, linha, caixa, marcadas, contador, lixeira, modal, escolher, criar,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, nomes) => { for (const n of nomes) await t.clicar(t.caixa(n)) }

const ADMIN = { id: 'u-adm', role: 'admin', email: 'adm@teste', permissions: {} }
const ANA = { id: 'p-ana', role: 'user', email: 'ana@teste', permissions: {} }

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  assert.doesNotMatch(fonte, /removeTarefa|deletar<|Trash2|Nova tarefa<\/Button>/, 'o "deletar" e o botão "Nova tarefa" saíram')
  assert.doesNotMatch(fonte.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, ''), /bling/i, 'nenhum texto cita o Bling')
  assert.match(fonte, /<SelecaoLoteCaixa :selecao="selecao" :item="t" \/>/)

  // (a) a barra: recarregar | + Incluir | Todos responsáveis | Conector do Claude | Gerentes do
  //     OpenBot (14/12/2026); à direita Selecionar todos | lixeira | "61 tarefas · 0 selecionadas"; sem "Nova tarefa".
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    // 09/12/2026: o administrador vê a tela dentro de Cadastros › Usuários (o topo de Cadastros dá o
    // título e as abas): sem o título "Tarefas" na barra.
    assert.ok(t.$('[data-cadastros-topo]'), 'o topo de Cadastros')
    assert.equal(t.$('h1'), null, 'sem o título próprio: é a aba Tarefas de Cadastros › Usuários')
    const barra = t.$('[data-acao="recarregar"]').parentElement
    const filhos = [...barra.children].map((c) => c.matches('[data-selecao]') ? 'peça' : c.tagName === 'SELECT' ? 'select' : texto(c))
    assert.deepEqual(filhos, ['recarregar', 'Incluir', 'select', 'Conector do Claude', 'Gerentes do OpenBot', 'peça'])
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da barra do molde')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(texto(t.$('[data-filtro="responsavel"] option')), 'Todos responsáveis')
    assert.doesNotMatch(barra.className, /ml-auto/)
    assert.doesNotMatch(t.$('[data-filtro="responsavel"]').className, /ml-auto/, 'o filtro fica à esquerda')
    assert.ok(!texto(t.el).includes('Nova tarefa'), 'sem o botão "Nova tarefa"')
    const peca = t.$('[data-selecao]')
    assert.match(peca.className, /\bml-auto\b/, 'a peça à direita')
    assert.equal(texto(peca.querySelector('label')), 'Selecionar todos')
    assert.ok(t.lixeira().querySelector('[data-icone="Trash2"]'), 'a lixeira')
    assert.equal(t.contador(), '61 tarefas · 0 selecionadas')
    assert.equal(t.linhas().length, 61)
    assert.equal(t.$('table.tabela-padrao thead th').getAttribute('aria-label'), 'Seleção', 'a 1ª coluna é a da caixinha, sem título')
    assert.equal(texto(t.$('table.tabela-padrao thead th')), '')
    assert.deepEqual([...t.$$('table.tabela-padrao thead th')].slice(1).map(texto), ['Responsável', 'Data início', 'Data conclusão', 'Tarefa', 'Observação', 'Feita?'], 'as colunas de hoje')
    // O tema (.tabela-padrao) põe só a 1ª coluna à esquerda: agora ela é a caixinha, e o
    // Responsável continua à esquerda como hoje pelo text-left (cabeçalho e célula).
    assert.match(t.$$('table.tabela-padrao thead th')[1].className, /\btext-left\b/, 'cabeçalho Responsável à esquerda, como hoje')
    assert.match(t.linhas()[0].children[1].className, /\btext-left\b/, 'Responsável à esquerda, como hoje')
    // (h1) sem marcadas, a lixeira fica desligada.
    assert.equal(t.lixeira().disabled, true)
    t.fechar()
  }

  // (b) + Incluir abre a janela de hoje: criar A e B; o contador sobe 2.
  // (c) marcar as 2: a janela lista as duas, Excluir ligado sem conferência; só elas saem.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.criar('TESTE padrão A')
    await t.criar('TESTE padrão B', 'p-bia')
    assert.deepEqual(w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/tarefas').map(([, , b]) => b), [
      { responsavel_id: 'p-ana', data_inicio: isoToday(), tarefa: 'TESTE padrão A' },
      { responsavel_id: 'p-bia', data_inicio: isoToday(), tarefa: 'TESTE padrão B' },
    ])
    assert.equal(t.contador(), '63 tarefas · 0 selecionadas', 'o contador subiu 2')

    await marcar(t, ['TESTE padrão A'])
    assert.equal(t.contador(), '63 tarefas · 1 selecionada')
    await marcar(t, ['TESTE padrão B'])
    assert.equal(t.contador(), '63 tarefas · 2 selecionadas')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 2 tarefas marcadas?')
    // Na ordem da tabela (a mais nova em cima).
    assert.deepEqual([...naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['TESTE padrão B · Bia Teste', 'TESTE padrão A · Ana Teste'], 'tarefa e responsável')
    const excluir = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(excluir), 'Excluir')
    assert.equal(excluir.disabled, false, 'o Excluir liga assim que a janela abre (sem detalhe por tarefa)')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null)
    assert.equal(w.lotes.length, 0, 'abrir a janela não chama o servidor')
    await t.clicar(excluir)
    assert.deepEqual(w.lotes, [{ ids: ['nova-2', 'nova-1'], confirmados: [], vistos: {} }], 'só as duas marcadas e listadas')
    assert.equal(janela(), null, 'a janela fechou')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.contador(), '61 tarefas · 0 selecionadas', 'o contador voltou')
    assert.equal(t.linha('TESTE padrão A'), undefined)
    assert.equal(w.tarefas.length, 61, 'as outras ficaram')
    assert.ok(!w.chamadas.some(([m]) => m === 'DELETE'), 'nenhum DELETE de um item')
    t.fechar()
  }

  // (d) filtrar a Bia e Selecionar todos: só as 5 visíveis dela; × limpa. A lixeira não é clicada.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.escolher(t.$('[data-filtro="responsavel"]'), 'p-bia')
    assert.equal(t.linhas().length, 5)
    assert.equal(t.contador(), '5 tarefas · 0 selecionadas', 'o total segue o filtro')
    await t.clicar(t.$('[data-acao="selecionar-todos"]'))
    assert.equal(t.contador(), '5 tarefas · 5 selecionadas')
    assert.deepEqual(t.marcadas(), ['tarefa de teste t1', 'tarefa de teste t2', 'tarefa de teste t3', 'tarefa de teste t4', 'tarefa de teste t5'])
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '5 tarefas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(w.lotes.length, 0)
    t.fechar()
  }

  // (e) criar C, marcar e trocar o responsável: limpa; marcar de novo e recarregar: limpa.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.criar('TESTE padrão C')
    await marcar(t, ['TESTE padrão C'])
    assert.equal(t.contador(), '62 tarefas · 1 selecionada')
    await t.escolher(t.$('[data-filtro="responsavel"]'), 'p-ana')
    assert.equal(t.contador(), '57 tarefas · 0 selecionadas', 'trocar o responsável limpa')
    await marcar(t, ['TESTE padrão C'])
    assert.equal(t.contador(), '57 tarefas · 1 selecionada')
    const antes = w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/tarefas').length
    await t.clicar('[data-acao="recarregar"]')
    assert.equal(w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/tarefas').length, antes + 1, 'o recarregar relê como hoje')
    assert.equal(t.contador(), '57 tarefas · 0 selecionadas', 'recarregar limpa')
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }

  // (f) a linha abre a janela da tarefa, sem o "deletar"; a caixinha marca sem abrir; "Concluir"
  //     não abre a janela nem marca a linha.
  // (g) Concluir em C grava como hoje (PATCH com a conclusão de hoje); depois C sai pela lixeira.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.criar('TESTE padrão C')
    await t.clicar(t.linha('TESTE padrão C').children[4])
    const editar = t.modal('Editar tarefa')
    assert.ok(editar, 'a linha abre a janela da tarefa')
    const botoes = [...editar.querySelectorAll('button')].map(texto)
    assert.ok(!botoes.some((b) => /deletar|excluir/i.test(b)), `sem o "deletar": ${botoes}`)
    assert.ok(botoes.includes('Salvar') && botoes.includes('cancelar'), 'o resto da janela fica')
    await t.clicar([...editar.querySelectorAll('button')].find((b) => texto(b) === 'cancelar'))
    assert.equal(t.modal('Editar tarefa'), null)

    await t.clicar(t.caixa('TESTE padrão C'))
    assert.equal(t.modal('Editar tarefa'), null, 'a caixinha não abre a janela')
    assert.deepEqual(t.marcadas(), ['TESTE padrão C'])
    await t.clicar(t.caixa('TESTE padrão C'))
    assert.deepEqual(t.marcadas(), [])

    const concluir = t.linha('TESTE padrão C').querySelector('[data-concluir]')
    assert.equal(texto(concluir), 'Concluir')
    await t.clicar(concluir)
    assert.equal(t.modal('Editar tarefa'), null, '"Concluir" não abre a janela')
    assert.deepEqual(t.marcadas(), [], '"Concluir" não marca a linha')
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PATCH'), [['PATCH', '/api/tarefas/nova-1', { data_conclusao: isoToday() }]], 'grava como hoje')
    assert.equal(texto(t.linha('TESTE padrão C').querySelector('[data-concluir]')), 'Concluída')

    await marcar(t, ['TESTE padrão C'])
    await t.clicar(t.lixeira())
    assert.deepEqual([...naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['TESTE padrão C · Ana Teste'])
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir a tarefa marcada?')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes.map((l) => l.ids), [['nova-1']])
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(t.linha('TESTE padrão C'), undefined)
    assert.equal(t.contador(), '61 tarefas · 0 selecionadas')
    t.fechar()
  }

  // (h1) quem não é administrador (não via o "deletar" nem o "Nova tarefa"): sem + Incluir; a
  //      lixeira, o Selecionar todos e as caixinhas desligados, com a dica de hoje.
  {
    const w = mundo({ user: ANA })
    const t = await montar(w)
    assert.equal(t.$('[data-acao="incluir"]'), null, 'sem + Incluir')
    assert.equal(t.$('[data-filtro="responsavel"]'), null, 'sem o filtro (como hoje)')
    assert.equal(t.contador(), '56 tarefas · 0 selecionadas', 'só as dela, como hoje')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Só administrador')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    const c = t.caixa('tarefa de teste t6')
    assert.equal(c.disabled, true, 'caixinha desligada')
    assert.equal(c.parentElement.title, 'Só administrador', 'com a dica')
    c.click()
    await t.clicar(t.$('[data-acao="selecionar-todos"]'))
    assert.equal(t.contador(), '56 tarefas · 0 selecionadas')
    assert.equal(t.$('[data-concluir]'), null, 'sem o Concluir (como hoje)')
    assert.equal(w.lotes.length, 0)
    t.fechar()
  }

  // (h2) recusada no servidor: as que passam saem, a recusada segue marcada com o motivo; a que já
  //      tinha saído (outra pessoa excluiu) aparece com o motivo.
  {
    const w = mundo({ user: ADMIN, quebrar: ['t7'] })
    const t = await montar(w)
    await marcar(t, ['tarefa de teste t6', 'tarefa de teste t7', 'tarefa de teste t8'])
    await t.clicar(t.lixeira())
    w.tarefas = w.tarefas.filter((x) => x.id !== 't8') // outra pessoa excluiu com a janela aberta
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes.map((l) => l.ids), [['t6', 't7', 't8']])
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída; 2 recusadas:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [
      'tarefa de teste t7 · Ana Teste: Não deu para concluir agora. Tente de novo.',
      `tarefa de teste t8 · Ana Teste: ${SUMIU}`,
    ])
    assert.deepEqual(t.marcadas(), ['tarefa de teste t7'], 'a recusada segue marcada')
    assert.equal(t.contador(), '59 tarefas · 1 selecionada', 't6 saiu; t8 já tinha saído')
    // De novo, sem o erro: sai.
    w.quebrar.clear()
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(t.contador(), '58 tarefas · 0 selecionadas')
    t.fechar()
  }

  // A rota inteira recusada (a pessoa deixou de ser administradora) ou sem rede: nada sai e todas
  // seguem marcadas, com o motivo.
  for (const [rotaRecusa, motivo] of [[403, 'Só administrador.'], ['rede', 'Não deu para concluir agora. Tente de novo.']]) {
    const w = mundo({ user: ADMIN, rotaRecusa })
    const t = await montar(w)
    await marcar(t, ['tarefa de teste t6', 'tarefa de teste t9'])
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [
      `tarefa de teste t6 · Ana Teste: ${motivo}`, `tarefa de teste t9 · Ana Teste: ${motivo}`,
    ])
    assert.deepEqual(t.marcadas(), ['tarefa de teste t6', 'tarefa de teste t9'], 'seguem marcadas')
    assert.equal(w.tarefas.length, 61)
    t.fechar()
  }

  // Limite de 1.000: 1.001 marcadas — a janela avisa e o Excluir não liga; nada vai ao servidor.
  {
    const w = mundo({ user: ADMIN, n: 1001 })
    const t = await montar(w)
    await t.clicar(t.$('[data-acao="selecionar-todos"]'))
    assert.equal(t.contador(), '1.001 tarefas · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(w.lotes.length, 0)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    // Uma a menos (1.000): liga.
    await t.clicar(t.caixa('tarefa de teste t1001'))
    await t.clicar(t.lixeira())
    assert.equal(naJanela('[data-aviso="limite"]'), null)
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(w.lotes.length, 0, 'Cancelar não chama o servidor')
    t.fechar()
  }

  console.log('tarefas-selecao-m559: ok')
})().catch((e) => { console.error(e); process.exit(1) })
