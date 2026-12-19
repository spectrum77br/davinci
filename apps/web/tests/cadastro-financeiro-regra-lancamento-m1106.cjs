// Run from apps/web: node tests/cadastro-financeiro-regra-lancamento-m1106.cjs
// M-1106 (Financeiro passo 3, 18/12/2026, prévias 189/190 aprovadas pelo dono): a aba nova Cadastros ›
// Cadastros › Financeiro › Regra de lançamento (pages/cadastro-financeiro-regra-lancamento.vue), as 7
// junções da M-1105 (GET e PATCH /api/financeiro/juncoes). A página DE VERDADE num DOM (jsdom), com o
// topo de Cadastros e a peça do Layout (useOrdemColunas) de verdade; o servidor é um dublê no formato
// de services/financeiro_juncoes.py. Trava o texto do pedido:
//   1. a aba "Regra de lançamento" (adminOnly, no fim da A–Z do Financeiro), o middleware `admin`, o
//      grupo de acesso e a ajuda (?); sem Incluir nem lixeira;
//   2. a tabela (.tabela-padrao; Junção à esquerda, o resto no centro), A–Z, com os textos fixos de
//      cada junção, "Escolher empresa" cinza, a dica do parceiro na DUIMP e "7 regras" à direita;
//      a Manutenção com No prazo ≠ Fora: "R$ X no prazo · R$ Y fora";
//   3. o Layout (as colunas, Marcar todas · Limpar, guardado neste navegador) e o Atualizar;
//   4. a janela "Editar regra · Junção" (clique ou Enter): só os campos de cada junção, as listas só
//      as que ela usa (categorias ativas do lado certo, "Grupo › Nome", A–Z; centro e parceiro com
//      "—"; a escolhida que saiu da lista continua, "(inativa)"/"(inativo)");
//   5. o Salvar: só o que mudou (a regra do valor vai inteira; nada mudou, fecha sem chamar); os
//      limites de hoje conferidos antes; a recusa do servidor na janela; quem não é administrador
//      não abre.
// Só dados inventados (nomes de plano de contas, apelidos e números); nenhuma rede.
const assert = require('node:assert/strict')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/cadastros/financeiro-regra-lancamento', pretendToBeVisual: true, virtualConsole: new VirtualConsole() })
for (const nome of ['window', 'document', 'navigator', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'localStorage', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : typeof window[nome] === 'function' && !/^[A-Z]/.test(nome) ? window[nome].bind(window) : window[nome], configurable: true, writable: true })
}
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

const icones = new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
// O menu do Layout fica sempre aberto (o conteúdo é o que interessa).
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const reka = { PopoverRoot: passa, PopoverTrigger: passa, PopoverPortal: passa, PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', Object.fromEntries(Object.entries(attrs).filter(([k]) => k.startsWith('data-'))), slots.default?.()) } }
const libs = {}
function requerer(n) {
  if (n === 'vue') return Vue
  if (n === 'lucide-vue-next') return icones
  if (n === 'reka-ui') return reka
  if (n === '~/assets/css/ordemColunas.css') return {}
  if (!n.startsWith('~/')) return require(n)
  if (!libs[n]) new Function('exports', 'require', transpile(ler(`${n.slice(2)}.ts`)))(libs[n] = {}, requerer)
  return libs[n]
}
let mundo
Object.assign(globalThis, {
  definePageMeta: () => {}, useAjuda: (a) => { mundo.ajuda = a }, useIsAdmin: () => Vue.computed(() => mundo.auth.role === 'admin'),
  useApi: () => ({ api: async (url, { method = 'GET', body } = {}) => {
    mundo.chamadas.push([method, url, ...(body === undefined ? [] : [structuredClone(Vue.toRaw(body))])])
    const r = await mundo.servidor(method, url, body)
    return r === undefined ? r : structuredClone(r)
  } }),
})
const PAGINA = 'pages/cadastro-financeiro-regra-lancamento.vue'
const componentes = {}
function componente(arq) {
  if (!componentes[arq]) {
    const { descriptor, errors } = parse(ler(arq), { filename: arq.split('/').pop() })
    assert.deepEqual(errors, [], arq)
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(compileScript(descriptor, { id: arq, inlineTemplate: true }).content))(requerer, mod, mod.exports)
    componentes[arq] = mod.exports.default
  }
  return componentes[arq]
}

// ═══════════════════════════════════════════════ o servidor falso (services/financeiro_juncoes.py)
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
// Empresas: o apelido (inventado). Fora de ordem de propósito.
const EMPRESAS = [{ id: 'c-z', apelido: 'zinco-inventada' }, { id: 'c-a', apelido: 'alfa-inventada' }]
// O plano de contas (os nomes do pedido; não são de cliente). Uma inativa e as de cada tipo. M-1116: como o
// servidor da M-1115 manda: o nome do grupo (`grupo`) e o "Aparece em" do tipo (`aparece_em`: Despesa = pagar,
// Receita = receber, Fora do resultado = ambos); a tela não tem mais a lista fixa de tipos.
const APARECE = { despesa: 'pagar', receita: 'receber', fora_resultado: 'ambos' }
const cat = (id, nome, tipo, grupo = null, ativa = true) => ({ id, nome, grupo, aparece_em: APARECE[tipo], ativa })
const CATEGORIAS = [
  cat('k-fol', 'Folha', 'despesa'),
  cat('k-pgto', 'PGTO', 'despesa', 'Folha'),
  cat('k-env', 'ENVIOS', 'despesa', 'Folha'),
  cat('k-bon', 'Bonificação', 'despesa'),
  cat('k-con', 'Conserto', 'despesa'),
  cat('k-com', 'Compras', 'fora_resultado'),
  cat('k-imp', 'IMPORTADO', 'fora_resultado', 'Compras'),
  cat('k-rc', 'Reembolso Cliente', 'despesa'),
  cat('k-vm', 'Vendas em marketplace', 'receita'),
  cat('k-old', 'Antiga', 'despesa', null, false),
]
const CENTROS = [{ id: 'cc-m', nome: 'Mala' }, { id: 'cc-c', nome: 'Celular' }]
const PARCEIROS = [{ id: 'p-2', nome: 'Parceiro Dois' }, { id: 'p-1', nome: 'Parceiro Um' }]
const nomeCat = (id) => {
  const c = CATEGORIAS.find((x) => x.id === id)
  if (!c) return null
  return c.grupo ? `${c.grupo} › ${c.nome}` : c.nome
}
const linha = (chave, nome, regra, empresa_origem, o = {}) => ({
  chave, nome, regra, empresa_origem, empresa_padrao_id: null, empresa_padrao: null,
  categoria_id: null, categoria: null, categoria_receber_id: null, categoria_receber: null,
  centro_custo_id: null, centro_custo: null, parceiro_id: null, parceiro: null,
  atualizado_por: null, updated_at: '2026-12-18T10:00:00Z', ...o,
})
const comCat = (id, extra = {}) => ({ categoria_id: id, categoria: nomeCat(id), ...extra })
// Fora da A–Z de propósito (a tela ordena pelo nome).
const JUNCOES = () => [
  linha('reembolsos', 'Reembolsos', {}, 'loja_do_pedido', { ...comCat('k-rc'), categoria_receber_id: 'k-vm', categoria_receber: 'Vendas em marketplace' }),
  linha('manutencao', 'Manutenção', { prazo_dias: 30, no_prazo: 10, fora_prazo: 10 }, 'escolher', comCat('k-con')),
  linha('duimp', 'DUIMP', {}, 'lote', comCat('k-imp')),
  linha('devolucao', 'Devolução', { valor_pedido: 12 }, 'escolher', comCat('k-pgto')),
  linha('conferencia', 'Conferência', { '.cd': 9.5 }, 'tag', comCat('k-env')),
  linha('compras', 'Compras', {}, 'lote', comCat('k-imp')),
  linha('comissao', 'Comissão', {}, 'equipe', comCat('k-bon')),
]
function servidorDe(dados) {
  return (method, url, body) => {
    const chave = `${method} ${url}`
    if (dados.erro?.[chave]) throw dados.erro[chave]
    if (chave === 'GET /api/financeiro/juncoes') return dados.juncoes
    if (chave === 'GET /api/companies') return EMPRESAS
    if (chave === 'GET /api/financeiro/categorias') return CATEGORIAS
    if (chave === 'GET /api/centros-custo') return CENTROS
    if (chave === 'GET /api/financeiro/parceiros?ativos=1') return PARCEIROS
    const m = /^\/api\/financeiro\/juncoes\/([a-z]+)$/.exec(url)
    if (method === 'PATCH' && m) {
      const j = dados.juncoes.find((x) => x.chave === m[1])
      if ('regra' in body) j.regra = body.regra
      if ('empresa_padrao_id' in body) Object.assign(j, { empresa_padrao_id: body.empresa_padrao_id, empresa_padrao: EMPRESAS.find((c) => c.id === body.empresa_padrao_id)?.apelido ?? null })
      if ('categoria_id' in body) Object.assign(j, { categoria_id: body.categoria_id, categoria: nomeCat(body.categoria_id) })
      if ('categoria_receber_id' in body) Object.assign(j, { categoria_receber_id: body.categoria_receber_id, categoria_receber: nomeCat(body.categoria_receber_id) })
      if ('centro_custo_id' in body) Object.assign(j, { centro_custo_id: body.centro_custo_id, centro_custo: CENTROS.find((c) => c.id === body.centro_custo_id)?.nome ?? null })
      if ('parceiro_id' in body) Object.assign(j, { parceiro_id: body.parceiro_id, parceiro: PARCEIROS.find((p) => p.id === body.parceiro_id)?.nome ?? null })
      j.atualizado_por = 'ana'
      return j
    }
    throw new Error(`o dublê não conhece ${method} ${url}`)
  }
}

// ═══════════════════════════════════════════════ a tela num DOM
const pedacos = (no) => (no.nodeType === 3 ? [no.textContent] : [...no.childNodes].flatMap(pedacos))
const texto = (no) => (no ? pedacos(no).join(' ').replace(/\s+/g, ' ').trim() : '')
const esperar = async () => { for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const abertas = []
async function montar({ role = 'admin', erro, juncoes = JUNCOES() } = {}) {
  while (abertas.length) abertas.pop()()
  const dados = { juncoes, erro }
  mundo = { chamadas: [], auth: Vue.reactive({ role }), dados }
  mundo.servidor = servidorDe(dados)
  const raiz = document.createElement('div')
  document.body.appendChild(raiz)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(componente(PAGINA)) }) })
  const quebras = []
  app.config.warnHandler = (m) => { if (!/<Suspense> is an experimental/.test(m)) quebras.push(m) }
  app.config.errorHandler = (e) => { quebras.push(String(e?.stack || e)) }
  registrarTopo(app, { user: { role: 'admin', status: 'active' }, rota: '/cadastros/financeiro-regra-lancamento' })
  app.component('Button', { setup: (_, { slots }) => () => Vue.h('button', { type: 'button' }, slots.default?.()) })
  app.mount(raiz)
  abertas.push(() => { app.unmount(); raiz.remove() })
  await esperar()
  const um = (s) => document.querySelector(s)
  const t = {
    dados, quebras, um, todos: (s) => [...document.querySelectorAll(s)],
    chamadas: () => mundo.chamadas.splice(0),
    async clicar(s) { const b = typeof s === 'string' ? um(s) : s; assert.ok(b, `existe ${s}`); b.click(); await esperar() },
    async digitar(s, v) { const i = um(s); assert.ok(i, `existe ${s}`); i.value = v; i.dispatchEvent(new window.Event(i.tagName === 'SELECT' ? 'change' : 'input')); await esperar() },
    async enter(s) { const i = typeof s === 'string' ? um(s) : s; i.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); await esperar() },
    cabecalho: () => t.todos('[data-tabela-regras] thead th').map(texto),
    linhas: () => t.todos('[data-linha]').map((tr) => [...tr.querySelectorAll('[data-celula]')].map(texto)),
    linha: (chave) => um(`[data-linha="${chave}"]`),
    celula: (chave, col) => um(`[data-linha="${chave}"] [data-celula="${col}"]`),
    async abrir(chave) { await t.clicar(t.linha(chave)) },
    janela: () => um('[data-janela="regra"]'),
    campos: () => t.todos('[data-janela="regra"] [data-campo]').map((c) => c.dataset.campo),
    soLeitura: () => t.todos('[data-janela="regra"] [data-so-leitura] p').map(texto),
    opcoes: (campo) => [...um(`[data-janela="regra"] [data-campo="${campo}"]`).options].map((o) => [texto(o), o.value, o.disabled]),
    rotulo: (campo) => texto(um(`[data-janela="regra"] [data-campo="${campo}"]`).closest('label').firstChild),
    async salvar() { await t.clicar('[data-acao="salvar-regra"]') },
    aviso: () => texto(um('[data-janela="regra"] [data-aviso="erro"]')),
  }
  return t
}
const LER = ['GET', '/api/financeiro/juncoes']
const L = {
  empresas: ['GET', '/api/companies'],
  categorias: ['GET', '/api/financeiro/categorias'],
  centros: ['GET', '/api/centros-custo'],
  parceiros: ['GET', '/api/financeiro/parceiros?ativos=1'],
}
const PATCH = (chave, body) => ['PATCH', `/api/financeiro/juncoes/${chave}`, body]
// A tabela do pedido, linha a linha (os dados de cima: nenhuma empresa, centro nem parceiro ainda).
const TABELA = [
  ['Comissão', 'Vendas › Faturamento › Comissão', '% da Equipe', 'a pagadora da Equipe', 'Bonificação', '—'],
  ['Compras', 'Compras › Fechar lote', 'valor do lote', 'a compradora do lote', 'Compras › IMPORTADO', 'o do lote'],
  ['Conferência', 'Estoque › Conferência', 'envio por armazém', 'a pagadora do armazém', 'Folha › ENVIOS', '—'],
  ['Devolução', 'Pedidos › Devolução', 'R$ 12,00 por pedido', 'Escolher empresa', 'Folha › PGTO', '—'],
  ['DUIMP', 'Compras › Lançar pagamento', 'valores da DI', 'a compradora do lote', 'Compras › IMPORTADO', 'o do lote'],
  ['Manutenção', 'Pedidos › Manutenção', 'R$ 10,00 por peça', 'Escolher empresa', 'Conserto', 'o das peças'],
  ['Reembolsos', 'Pedidos › Reembolsos', 'valor do reembolso', 'a da conta do pedido', 'Reembolso Cliente (pagar) · Vendas em marketplace (receber)', 'o do reembolso'],
]
const COLUNAS = ['Junção', 'Tela', 'Valor', 'Empresa', 'Categoria', 'Centro de custo']

;(async () => {
  // ─────────────── 1) o endereço, a aba e o acesso: só administrador; a ajuda; sem Incluir nem lixeira
  {
    const fonte = ler(PAGINA)
    assert.ok(fonte.includes("definePageMeta({\n  path: '/cadastros/financeiro-regra-lancamento',\n  middleware: ['admin'],\n})"))
    const fin = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Financeiro')
    const aba = fin.abas.at(-1)
    assert.deepEqual([aba.label, aba.to, aba.adminOnly], ['Regra de lançamento', '/cadastros/financeiro-regra-lancamento', true], 'a última da A–Z, só administrador')
    const rotulos = fin.abas.map((a) => a.label)
    assert.deepEqual(rotulos, [...rotulos].sort((a, b) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })), 'o Financeiro segue em A–Z')
    const pessoa = { role: 'user', status: 'active', permissions: { cadastro_produtos: { view: true, edit: true, delete: true }, financeiro: { view: true, edit: true } } }
    assert.ok(!nav.allowedTabs(fin.abas, pessoa).some((a) => a.label === 'Regra de lançamento'), 'quem não é administrador não vê a aba')
    // O grupo de acesso (Cadastros de grupos) diz que o Financeiro inclui a aba (sem permissão nova).
    assert.match(ler('lib/acessoGrupos.ts'), /inclui: 'Conta financeira › Banco, Conta financeira › Categoria, Conta financeira › Conta financeira, Contas › Categoria, Contas › Grupo, Contas › Tipo, Parceiro › Categoria, Parceiro › Parceiro, Regra de lançamento'/)
    const tpl = parse(fonte).descriptor.template.content
    assert.doesNotMatch(tpl, /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white|Bling/, 'cores só pelo tema; sem Bling')
    assert.doesNotMatch(tpl, /Incluir|Trash2|Excluir|lixeira/, 'sem Incluir nem lixeira')
    assert.doesNotMatch(tpl, /odd:|even:|striped|listrad/, 'sem listra')
  }

  // ─────────────── 2) a tabela
  {
    const t = await montar()
    assert.deepEqual(t.chamadas(), [LER], 'abre lendo só as regras (as listas, só na janela)')
    assert.equal(mundo.ajuda.titulo, 'Cadastros')
    assert.deepEqual(mundo.ajuda.conteudo.map((s) => s.titulo), ['Como ler a tabela', 'Barra de botões'])
    assert.deepEqual(mundo.ajuda.conteudo[0].itens.map((i) => i.termo), [...COLUNAS, 'Editar'])
    assert.deepEqual(mundo.ajuda.conteudo[1].itens.map((i) => i.termo ?? i), ['Layout', 'Atualizar', 'As 7 regras são fixas: não há Incluir nem lixeira.'])
    // O topo: as três fileiras, a aba ativa no Financeiro.
    const abas = t.todos('nav').map((n) => [...n.querySelectorAll('a')].map((a) => (/aba-ativa/.test(a.className) ? '*' : '') + texto(a)))
    assert.equal(abas.length, 3)
    assert.ok(abas[1].includes('*Financeiro'))
    assert.equal(abas[2].at(-1), '*Regra de lançamento')
    // Barra: Layout | Atualizar; à direita "7 regras".
    const barra = t.um('[data-acao="layout"]').parentElement
    assert.deepEqual([...barra.children].filter((el) => !el.hasAttribute('data-menu-layout')).map((el) => el.dataset.acao || (el.hasAttribute('data-contador') && 'contador')), ['layout', 'atualizar', 'contador'])
    assert.equal(texto(t.um('[data-contador]')), '7 regras')
    assert.match(t.um('[data-contador]').className, /\bml-auto\b/, 'à direita')
    assert.match(t.um('[data-acao="atualizar"]').className, /\bbtn-primary\b/)
    // A tabela.
    const tabela = t.um('[data-tabela-regras] table')
    assert.match(tabela.className, /\btabela-padrao\b/)
    assert.deepEqual(t.cabecalho(), COLUNAS)
    assert.deepEqual(t.linhas(), TABELA, 'A–Z, os textos do pedido')
    assert.match(t.um('th[data-coluna="juncao"]').className, /text-left/)
    assert.ok(t.todos('thead th:not([data-coluna="juncao"])').every((th) => /text-center/.test(th.className)), 'o resto no centro')
    assert.match(t.celula('comissao', 'juncao').className, /text-left/)
    assert.ok(t.todos('[data-celula]:not([data-celula="juncao"])').every((td) => /text-center/.test(td.className)))
    // Sem empresa: "Escolher empresa" em cinza (só nas duas que escolhem).
    for (const chave of ['devolucao', 'manutencao']) assert.match(t.celula(chave, 'empresa').className, /text-muted-foreground/, chave)
    assert.equal(t.todos('[data-celula="empresa"].text-muted-foreground').length, 2)
    // DUIMP: a dica do parceiro (nenhum ainda), sublinhada pontilhada; as outras sem dica.
    const duimp = t.celula('duimp', 'juncao').querySelector('span[title]')
    assert.equal(duimp.title, 'Parceiro: nenhum')
    assert.match(duimp.className, /underline decoration-dotted/)
    assert.equal(t.todos('[data-celula="juncao"] [title]').length, 1)
    // Administrador: linha clicável e no Tab.
    assert.ok(t.todos('[data-linha]').every((tr) => tr.tabIndex === 0 && /cursor-pointer/.test(tr.className)))
    assert.deepEqual(t.quebras, [])
  }

  // ─────────────── 2b) Manutenção No prazo ≠ Fora; empresa escolhida; centro e parceiro escolhidos
  {
    const juncoes = JUNCOES()
    Object.assign(juncoes.find((j) => j.chave === 'manutencao'), { regra: { prazo_dias: 45, no_prazo: 10, fora_prazo: 15.5 }, empresa_padrao_id: 'c-a', empresa_padrao: 'alfa-inventada' })
    Object.assign(juncoes.find((j) => j.chave === 'devolucao'), { regra: { valor_pedido: 1234.5 }, centro_custo_id: 'cc-c', centro_custo: 'Celular' })
    Object.assign(juncoes.find((j) => j.chave === 'duimp'), { parceiro_id: 'p-1', parceiro: 'Parceiro Um' })
    Object.assign(juncoes.find((j) => j.chave === 'comissao'), { categoria_id: null, categoria: null })
    const t = await montar({ juncoes })
    assert.equal(texto(t.celula('manutencao', 'valor')), 'R$ 10,00 no prazo · R$ 15,50 fora')
    assert.equal(texto(t.celula('manutencao', 'empresa')), 'alfa-inventada')
    assert.doesNotMatch(t.celula('manutencao', 'empresa').className, /text-muted-foreground/, 'escolhida: na cor normal')
    assert.equal(texto(t.celula('devolucao', 'valor')), 'R$ 1.234,50 por pedido')
    assert.equal(texto(t.celula('devolucao', 'centro')), 'Celular')
    assert.equal(t.celula('duimp', 'juncao').querySelector('span').title, 'Parceiro: Parceiro Um')
    assert.equal(texto(t.celula('comissao', 'categoria')), '—', 'sem categoria: "—"')
  }

  // ─────────────── 3) Layout (neste navegador) e Atualizar
  {
    localStorage.clear()
    let t = await montar()
    t.chamadas()
    const menu = t.um('[data-menu-layout]')
    assert.deepEqual([...menu.querySelectorAll('[data-layout-item]')].map(texto), COLUNAS.slice(1), 'a Junção fica sempre')
    assert.deepEqual([...menu.querySelectorAll('button')].map(texto), ['Marcar todas', 'Limpar', 'Ordem original'])
    assert.equal(menu.querySelectorAll('.ordem-alca').length, 5, 'arrasta para mudar a ordem')
    await t.clicar(menu.querySelector('[data-layout-item="valor"] input'))
    assert.deepEqual(t.cabecalho(), ['Junção', 'Tela', 'Empresa', 'Categoria', 'Centro de custo'])
    assert.deepEqual(t.linhas()[0], ['Comissão', 'Vendas › Faturamento › Comissão', 'a pagadora da Equipe', 'Bonificação', '—'])
    assert.equal(localStorage.getItem('regrasLancamento.colunasOcultas'), 'valor')
    await t.clicar('[data-acao="layout-limpar"]')
    assert.deepEqual(t.cabecalho(), ['Junção'])
    assert.deepEqual(t.linhas()[0], ['Comissão'])
    await t.clicar('[data-acao="layout-marcar-todas"]')
    assert.deepEqual(t.cabecalho(), COLUNAS)
    // Fica neste navegador: ao voltar, a coluna escondida continua escondida.
    await t.clicar(t.um('[data-menu-layout] [data-layout-item="empresa"] input'))
    t = await montar()
    assert.deepEqual(t.cabecalho(), ['Junção', 'Tela', 'Valor', 'Categoria', 'Centro de custo'])
    assert.equal(t.um('[data-menu-layout] [data-layout-item="empresa"] input').checked, false)
    localStorage.clear()
    // Atualizar: lê de novo.
    t.chamadas()
    t.dados.juncoes.find((j) => j.chave === 'devolucao').regra = { valor_pedido: 20 }
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.chamadas(), [LER])
    assert.equal(texto(t.celula('devolucao', 'valor')), 'R$ 20,00 por pedido')
    // Sem resposta: o aviso e a tabela vazia.
    t = await montar({ erro: { 'GET /api/financeiro/juncoes': recusa(503, { code: 'fora', mensagem: 'Fora do ar.' }) } })
    assert.equal(texto(t.um('[role="alert"]')), 'Fora do ar.')
    assert.equal(texto(t.um('[data-vazio]')), 'Nenhuma linha.')
    assert.equal(texto(t.um('[data-contador]')), '0 regras')
  }

  // ─────────────── 4) a janela: só os campos de cada junção; as listas só as que ela usa
  {
    const t = await montar()
    t.chamadas()
    const ESPERADO = {
      comissao: { campos: ['categoria', 'centro'], so: ['Tela: Vendas › Faturamento › Comissão', 'Valor: % da Equipe', 'Empresa: a pagadora da Equipe'], listas: ['categorias', 'centros'] },
      compras: { campos: ['categoria'], so: ['Tela: Compras › Fechar lote', 'Valor: valor do lote', 'Empresa: a compradora do lote', 'Centro de custo: o do lote'], listas: ['categorias'] },
      conferencia: { campos: ['categoria', 'centro'], so: ['Tela: Estoque › Conferência', 'Valor: envio por armazém', 'Empresa: a pagadora do armazém'], listas: ['categorias', 'centros'] },
      devolucao: { campos: ['valor_pedido', 'empresa', 'categoria', 'centro'], so: ['Tela: Pedidos › Devolução'], listas: ['empresas', 'categorias', 'centros'] },
      duimp: { campos: ['categoria', 'parceiro'], so: ['Tela: Compras › Lançar pagamento', 'Valor: valores da DI', 'Empresa: a compradora do lote', 'Centro de custo: o do lote'], listas: ['categorias', 'parceiros'] },
      manutencao: { campos: ['prazo_dias', 'no_prazo', 'fora_prazo', 'empresa', 'categoria'], so: ['Tela: Pedidos › Manutenção', 'Centro de custo: o das peças'], listas: ['empresas', 'categorias'] },
      reembolsos: { campos: ['categoria', 'categoria_receber'], so: ['Tela: Pedidos › Reembolsos', 'Valor: valor do reembolso', 'Empresa: a da conta do pedido', 'Centro de custo: o do reembolso'], listas: ['categorias'] },
    }
    const NOMES = Object.fromEntries(JUNCOES().map((j) => [j.chave, j.nome]))
    for (const [chave, e] of Object.entries(ESPERADO)) {
      await t.abrir(chave)
      assert.ok(t.janela(), `${chave}: abre`)
      assert.equal(texto(t.um('[data-texto="titulo"]')), `Editar regra · ${NOMES[chave]}`)
      assert.deepEqual(t.campos(), e.campos, `${chave}: os campos`)
      assert.deepEqual(t.soLeitura(), e.so, `${chave}: o resto, só texto`)
      assert.deepEqual(t.chamadas(), e.listas.map((n) => L[n]), `${chave}: as listas que usa`)
      assert.equal(texto(t.janela()).includes('Vale para as próximas contas desta tela; as já lançadas não mudam.'), true)
      await t.clicar([...t.janela().querySelectorAll('button')].find((b) => texto(b) === 'Cancelar'))
      assert.equal(t.janela(), null, `${chave}: Cancelar fecha`)
    }
    assert.deepEqual(t.chamadas(), [], 'Cancelar não grava')
    // Os rótulos e as listas.
    await t.abrir('reembolsos')
    assert.equal(t.rotulo('categoria'), 'Categoria (pagar)')
    assert.equal(t.rotulo('categoria_receber'), 'Categoria (receber)')
    // Pagar: ativas de despesa e fora do resultado, "Grupo › Nome", A–Z (a inativa e a de receita fora).
    assert.deepEqual(t.opcoes('categoria').map(([n]) => n), ['Bonificação', 'Compras', 'Compras › IMPORTADO', 'Conserto', 'Folha', 'Folha › ENVIOS', 'Folha › PGTO', 'Reembolso Cliente'])
    assert.equal(t.um('[data-campo="categoria"]').value, 'k-rc')
    // Receber: ativas de receita e fora do resultado.
    assert.deepEqual(t.opcoes('categoria_receber').map(([n]) => n), ['Compras', 'Compras › IMPORTADO', 'Vendas em marketplace'])
    assert.equal(t.um('[data-campo="categoria_receber"]').value, 'k-vm')
    await t.clicar(t.janela())
    assert.equal(t.janela(), null, 'clicar fora fecha')
    await t.abrir('devolucao')
    assert.equal(t.rotulo('categoria'), 'Categoria')
    assert.deepEqual(t.opcoes('empresa'), [['Escolher empresa', '', true], ['alfa-inventada', 'c-a', false], ['zinco-inventada', 'c-z', false]], 'A–Z pelo apelido; sem empresa, "Escolher empresa" (sem "—")')
    assert.deepEqual(t.opcoes('centro'), [['—', '', false], ['Celular', 'cc-c', false], ['Mala', 'cc-m', false]], 'com "—", A–Z')
    assert.equal(t.um('[data-campo="valor_pedido"]').value, '12,00')
    await t.clicar(t.janela())
    await t.abrir('duimp')
    assert.deepEqual(t.opcoes('parceiro'), [['—', '', false], ['Parceiro Dois', 'p-2', false], ['Parceiro Um', 'p-1', false]], 'ativos A–Z com "—"')
    await t.clicar(t.janela())
    await t.abrir('manutencao')
    assert.deepEqual(['prazo_dias', 'no_prazo', 'fora_prazo'].map((c) => t.um(`[data-campo="${c}"]`).value), ['30', '10,00', '10,00'])
    await t.clicar(t.janela())
    t.chamadas()
    // A escolhida que saiu da lista continua (categoria inativa, parceiro inativo, empresa fora).
    const juncoes = JUNCOES()
    Object.assign(juncoes.find((j) => j.chave === 'duimp'), { categoria_id: 'k-old', categoria: 'Antiga', parceiro_id: 'p-9', parceiro: 'Parceiro Velho' })
    Object.assign(juncoes.find((j) => j.chave === 'devolucao'), { empresa_padrao_id: 'c-9', empresa_padrao: 'outra-inventada' })
    const u = await montar({ juncoes })
    await u.abrir('duimp')
    assert.deepEqual(u.opcoes('categoria').map(([n]) => n)[0], 'Antiga (inativa)')
    assert.equal(u.um('[data-campo="categoria"]').value, 'k-old')
    assert.deepEqual(u.opcoes('parceiro').map(([n]) => n), ['—', 'Parceiro Dois', 'Parceiro Um', 'Parceiro Velho (inativo)'])
    assert.equal(u.um('[data-campo="parceiro"]').value, 'p-9')
    await u.clicar(u.janela())
    await u.abrir('devolucao')
    assert.deepEqual(u.opcoes('empresa'), [['alfa-inventada', 'c-a', false], ['outra-inventada', 'c-9', false], ['zinco-inventada', 'c-z', false]], 'escolhida: sem "Escolher empresa"')
    assert.equal(u.um('[data-campo="empresa"]').value, 'c-9')
    // Uma lista que não veio: o aviso na janela (o resto segue).
    const v = await montar({ erro: { 'GET /api/centros-custo': recusa(503, { code: 'fora', mensagem: 'Fora do ar.' }) } })
    await v.abrir('comissao')
    assert.equal(texto(v.um('[data-aviso="listas-erro"]')), 'Não foi possível ler as listas: Fora do ar.')
    assert.ok(v.opcoes('categoria').length > 1, 'as categorias vieram')
    // Enter na linha abre (Tab até ela).
    const w = await montar()
    await w.enter(w.linha('compras'))
    assert.equal(texto(w.um('[data-texto="titulo"]')), 'Editar regra · Compras')
    assert.deepEqual(w.quebras, [])
  }

  // ─────────────── 5) o Salvar: só o que mudou; os limites; a recusa
  {
    let t = await montar()
    // Nada mudou: fecha sem chamar.
    await t.abrir('devolucao')
    t.chamadas()
    await t.salvar()
    assert.equal(t.janela(), null)
    assert.deepEqual(t.chamadas(), [], 'nada mudou, nada vai')
    // Devolução: o valor ("15,5" → 15.5), a empresa e o centro; a linha muda com a resposta.
    await t.abrir('devolucao')
    t.chamadas()
    await t.digitar('[data-campo="valor_pedido"]', '15,5')
    await t.digitar('[data-campo="empresa"]', 'c-a')
    await t.digitar('[data-campo="centro"]', 'cc-m')
    await t.salvar()
    assert.deepEqual(t.chamadas(), [PATCH('devolucao', { regra: { valor_pedido: 15.5 }, empresa_padrao_id: 'c-a', centro_custo_id: 'cc-m' })])
    assert.equal(t.janela(), null, 'gravou, fecha')
    assert.deepEqual(t.linhas()[3], ['Devolução', 'Pedidos › Devolução', 'R$ 15,50 por pedido', 'alfa-inventada', 'Folha › PGTO', 'Mala'])
    assert.doesNotMatch(t.celula('devolucao', 'empresa').className, /text-muted-foreground/)
    // Tirar o centro ("—") vai null; a categoria trocada vai sozinha.
    await t.abrir('devolucao')
    t.chamadas()
    await t.digitar('[data-campo="centro"]', '')
    await t.digitar('[data-campo="categoria"]', 'k-bon')
    await t.salvar()
    assert.deepEqual(t.chamadas(), [PATCH('devolucao', { categoria_id: 'k-bon', centro_custo_id: null })])
    assert.deepEqual(t.linhas()[3].slice(4), ['Bonificação', '—'])
    // Os formatos do valor: "1.234,56" e "12.00".
    await t.abrir('devolucao')
    t.chamadas()
    await t.digitar('[data-campo="valor_pedido"]', '1.234,56')
    await t.salvar()
    assert.deepEqual(t.chamadas(), [PATCH('devolucao', { regra: { valor_pedido: 1234.56 } })])
    await t.abrir('devolucao')
    t.chamadas()
    await t.digitar('[data-campo="valor_pedido"]', '12.00')
    await t.enter('[data-campo="valor_pedido"]')
    assert.deepEqual(t.chamadas(), [PATCH('devolucao', { regra: { valor_pedido: 12 } })], 'Enter no campo salva')
    // Manutenção: mudou só o "No prazo", a regra vai inteira; a linha mostra os dois valores.
    await t.abrir('manutencao')
    t.chamadas()
    await t.digitar('[data-campo="no_prazo"]', '8')
    await t.salvar()
    assert.deepEqual(t.chamadas(), [PATCH('manutencao', { regra: { prazo_dias: 30, no_prazo: 8, fora_prazo: 10 } })])
    assert.equal(texto(t.celula('manutencao', 'valor')), 'R$ 8,00 no prazo · R$ 10,00 fora')
    // DUIMP: o parceiro; a dica muda.
    await t.abrir('duimp')
    t.chamadas()
    await t.digitar('[data-campo="parceiro"]', 'p-2')
    await t.salvar()
    assert.deepEqual(t.chamadas(), [PATCH('duimp', { parceiro_id: 'p-2' })])
    assert.equal(t.celula('duimp', 'juncao').querySelector('span').title, 'Parceiro: Parceiro Dois')
    // Reembolsos: as duas categorias.
    await t.abrir('reembolsos')
    t.chamadas()
    await t.digitar('[data-campo="categoria_receber"]', 'k-imp')
    await t.salvar()
    assert.deepEqual(t.chamadas(), [PATCH('reembolsos', { categoria_receber_id: 'k-imp' })])
    assert.equal(texto(t.celula('reembolsos', 'categoria')), 'Reembolso Cliente (pagar) · Compras › IMPORTADO (receber)')

    // Os limites de hoje (antes de chamar): o aviso na janela, nada vai.
    const recusados = [
      ['devolucao', 'valor_pedido', 'abc', 'Valor por pedido: digite um valor em R$, zero ou mais, com até 2 casas.'],
      ['devolucao', 'valor_pedido', '', 'Valor por pedido: digite um valor em R$, zero ou mais, com até 2 casas.'],
      ['devolucao', 'valor_pedido', '-1', 'Valor por pedido: digite um valor em R$, zero ou mais, com até 2 casas.'],
      ['devolucao', 'valor_pedido', '12,345', 'Valor por pedido: digite um valor em R$, zero ou mais, com até 2 casas.'],
      ['devolucao', 'valor_pedido', '100.000.000,00', 'Valor por pedido: digite um valor em R$, zero ou mais, com até 2 casas.'],
      ['manutencao', 'prazo_dias', '0', 'Prazo em dias: digite um número inteiro de 1 a 3650.'],
      ['manutencao', 'prazo_dias', '3651', 'Prazo em dias: digite um número inteiro de 1 a 3650.'],
      ['manutencao', 'prazo_dias', '30,5', 'Prazo em dias: digite um número inteiro de 1 a 3650.'],
      ['manutencao', 'no_prazo', 'dez', 'No prazo: digite um valor em R$, zero ou mais, com até 2 casas.'],
      ['manutencao', 'fora_prazo', '-5', 'Fora do prazo: digite um valor em R$, zero ou mais, com até 2 casas.'],
    ]
    for (const [chave, campo, valor, msg] of recusados) {
      await t.abrir(chave)
      t.chamadas()
      await t.digitar(`[data-campo="${campo}"]`, valor)
      await t.salvar()
      assert.equal(t.aviso(), msg, `${campo} = "${valor}"`)
      assert.ok(t.janela(), 'fica aberta')
      assert.deepEqual(t.chamadas(), [])
      await t.clicar(t.janela())
    }
    // O limite de cima e o zero passam.
    await t.abrir('devolucao')
    t.chamadas()
    await t.digitar('[data-campo="valor_pedido"]', '99.999.999,99')
    await t.salvar()
    assert.deepEqual(t.chamadas(), [PATCH('devolucao', { regra: { valor_pedido: 99999999.99 } })])
    await t.abrir('manutencao')
    t.chamadas()
    await t.digitar('[data-campo="prazo_dias"]', '3650')
    await t.digitar('[data-campo="fora_prazo"]', '0')
    await t.salvar()
    assert.deepEqual(t.chamadas(), [PATCH('manutencao', { regra: { prazo_dias: 3650, no_prazo: 8, fora_prazo: 0 } })])

    // A recusa do servidor: na janela (mensagem, message ou o código), aberta, a linha como estava.
    t = await montar()
    t.dados.erro = { 'PATCH /api/financeiro/juncoes/devolucao': recusa(422, { code: 'regra', mensagem: 'Valor por pedido: digite um valor em R$, zero ou mais.' }) }
    await t.abrir('devolucao')
    await t.digitar('[data-campo="valor_pedido"]', '13')
    await t.salvar()
    assert.equal(t.aviso(), 'Valor por pedido: digite um valor em R$, zero ou mais.')
    assert.ok(t.janela())
    assert.equal(texto(t.celula('devolucao', 'valor')), 'R$ 12,00 por pedido')
    t.dados.erro = { 'PATCH /api/financeiro/juncoes/devolucao': recusa(403, { code: 'admin_only' }) }
    await t.salvar()
    assert.equal(t.aviso(), 'admin_only')
    t.dados.erro = { 'PATCH /api/financeiro/juncoes/devolucao': recusa(422, { code: 'empresa', message: 'Empresa não encontrada.' }) }
    await t.salvar()
    assert.equal(t.aviso(), 'Empresa não encontrada.')
    t.dados.erro = null
    await t.salvar()
    assert.equal(t.janela(), null, 'a próxima tentativa grava e fecha')
    assert.equal(texto(t.celula('devolucao', 'valor')), 'R$ 13,00 por pedido')
    assert.deepEqual(t.quebras, [])
  }

  // ─────────────── 6) quem não é administrador (o servidor também recusa): a linha não abre
  {
    const t = await montar({ role: 'user' })
    assert.deepEqual(t.linhas(), TABELA)
    assert.ok(t.todos('[data-linha]').every((tr) => !tr.hasAttribute('tabindex') && !/cursor-pointer/.test(tr.className)))
    await t.abrir('devolucao')
    await t.enter(t.linha('devolucao'))
    assert.equal(t.janela(), null)
    assert.deepEqual(t.chamadas(), [LER], 'nenhuma lista nem gravação')
  }

  while (abertas.length) abertas.pop()()
  console.log('cadastro-financeiro-regra-lancamento-m1106: aba só administrador (A–Z, acesso, ajuda), tabela do pedido (A–Z, textos fixos, Escolher empresa cinza, dica do parceiro, 7 regras), Manutenção no prazo · fora, Layout guardado, Atualizar, janela por junção (campos, listas, inativas), Salvar só o que mudou, limites, recusa, sem administrador; ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
