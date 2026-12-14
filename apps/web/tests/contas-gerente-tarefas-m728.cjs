// Run from apps/web: node tests/contas-gerente-tarefas-m728.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-728 (10/12/2026; pedido do dono): Financeiro › Contas › Gerente › Tarefas — o PrecosTarefas DE VERDADE
// (`area="contas"`) num DOM do jsdom, com o servidor dublê. A lista é PRÓPRIA (area = 'contas'), SÓ do
// administrador, SEM o centro da Vendas. O que estas travas protegem:
//  - as leituras: só GET /api/pricing/tarefas?area=contas e /tarefas/opcoes?area=contas (os centros e os
//    agentes vêm do opcoes; nada de /api/centros-custo nem /api/financeiro/agentes);
//  - as colunas: caixinha | Centro de custo | Agente | Tarefa (nome em negrito, um item por linha) |
//    Frequência | Observação (Cobrança: Nenhuma ou usuário; Informativo: Nenhum ou usuário — sem
//    "Plataforma", sem Equipes, sem o rodapé das equipes). Agente no lugar de Plataforma e Conta;
//  - a barra: Buscar tarefa... | Centro de custo ▾ | Agente ▾ | Layout ▾ | Excel | + Incluir … Selecionar
//    todos | lixeira | "N tarefas · N selecionadas" (sem Plataforma, Contas e Departamento);
//  - o Agente (célula, linha nova e filtro): "Tipo de agente" (Todos (fornecedores e clientes) | Só
//    fornecedores | Só clientes), "Buscar agente…", "Marcar todos · Limpar", os nomes do cadastro do tipo;
//    a célula "Todos" | "Fornecedores" | "Clientes" | nomes A–Z, e "(agente excluído)" para o que sumiu;
//  - o Centro de custo: os centros do cadastro (na ordem dele), vários ou nenhum ("—");
//  - o que cada clique grava (PATCH) e o POST da linha nova, com o corpo exato;
//  - os filtros da barra e o "Filtrar" do Layout nas colunas novas (o mesmo estado); o Excel
//    (tarefas-contas-<data>.xlsx); a janela da lixeira; a lista vazia; quem não é administrador só lê;
//  - a Marketing continua com "Marcar todas" nos botões dela (a lista da barra virou por área).
// Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/financeiro/contas/gerente',
  pretendToBeVisual: true,
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
globalThis.localStorage = window.localStorage
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- módulos (o molde do m722)
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const CHAVE_POPOVER = Symbol('popover')
const reka = {
  PopoverRoot: {
    props: { open: { type: null, default: undefined } },
    emits: ['update:open'],
    setup(p, { slots, emit }) {
      const aberto = Vue.ref(false)
      const estaAberto = Vue.computed(() => (p.open === undefined ? aberto.value : !!p.open))
      Vue.provide(CHAVE_POPOVER, {
        estaAberto,
        alternar: () => {
          const novo = !estaAberto.value
          if (p.open === undefined) aberto.value = novo
          emit('update:open', novo)
        },
      })
      return () => slots.default?.()
    },
  },
  PopoverTrigger: {
    props: { asChild: Boolean },
    setup(_p, { slots }) {
      const pop = Vue.inject(CHAVE_POPOVER)
      return () => (slots.default?.() ?? []).map((v) => Vue.cloneVNode(v, { onClick: () => pop.alternar() }))
    },
  },
  PopoverPortal: { setup: (_p, { slots }) => () => slots.default?.() },
  PopoverContent: {
    inheritAttrs: false,
    setup(_p, { slots, attrs }) {
      const pop = Vue.inject(CHAVE_POPOVER)
      const limpos = () => Object.fromEntries(Object.entries(attrs).filter(([k]) => !['side', 'align', 'side-offset', 'sideOffset', 'collision-padding', 'collisionPadding'].includes(k)))
      return () => (pop.estaAberto.value ? Vue.h('div', limpos(), slots.default?.()) : null)
    },
  },
}
const planilhas = []
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === 'reka-ui') return reka
  if (nome.endsWith('.css')) return {}
  if (nome === '~/lib/date') return { isoToday: () => '2026-12-10', isoDateBrt: () => '2026-12-10' }
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    if (nome === '~/lib/planilhaXlsx') {
      const gerar = exp.gerarXlsx
      exp.gerarXlsx = (linhas, aba) => {
        planilhas.push({ linhas, aba })
        return gerar(linhas, aba)
      }
    }
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const baixados = []
globalThis.URL.createObjectURL = () => 'blob:teste'
globalThis.URL.revokeObjectURL = () => {}
window.HTMLAnchorElement.prototype.click = function () { baixados.push(this.download) }

let G = null
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useIsAdmin: () => Vue.computed(() => G.user.role === 'admin'),
  useToasts: () => ({ error: (...a) => assert.fail(`aviso de erro: ${a.join(' ')}`), success() {}, info() {}, warning() {} }),
}
function componente(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return mod.exports.default
}
const Tarefas = componente('../components/PrecosTarefas.vue')
const Barra = componente('../components/SelecaoLoteBarra.vue')
const Caixa = componente('../components/SelecaoLoteCaixa.vue')
const Resultado = componente('../components/SelecaoLoteResultado.vue')

// ---------------------------------------------------------------- o servidor dublê
// Os centros na ordem do cadastro (Celular, Eletro, Mala e os novos pelo nome: Insumos por último).
const CENTROS = [
  { id: 'cc-cel', nome: 'Celular' }, { id: 'cc-ele', nome: 'Eletro' }, { id: 'cc-mal', nome: 'Mala' }, { id: 'cc-ins', nome: 'Insumos' },
]
// Os agentes A–Z (o mesmo nome pode ser fornecedor e cliente).
const AGENTES = [
  { id: 'f-acme', nome: 'Acme Embalagens', papel: 'fornecedor' },
  { id: 'c-acme', nome: 'Acme Embalagens', papel: 'cliente' },
  { id: 'c-bia', nome: 'Bia Calçados', papel: 'cliente' },
  { id: 'f-enel', nome: 'Enel', papel: 'fornecedor' },
  { id: 'c-ml', nome: 'Mercado Livre', papel: 'cliente' },
  { id: 'f-zeta', nome: 'Zeta Transportes', papel: 'fornecedor' },
]
const USUARIOS = [{ id: 'u-lon', nome: 'londres' }, { id: 'u-isr', nome: 'israel' }]
const usuario = (id) => USUARIOS.find((u) => u.id === id) ?? null
const VAZIO_TAREFAS = 'Nenhuma tarefa da Contas ainda. Use Incluir para criar a primeira.'

// A tarefa gravada (as colunas do banco); o servidor devolve com os nomes de hoje (o TarefaOut).
function gravada(id, texto, { centros = [], tipo = 'todos', agentes = [], ...o } = {}) {
  return {
    id, area: 'contas', segment_id: null, segment_ids: [], plataformas: [], contas: [], tarefa: texto,
    centro_custo_ids: centros, agente_tipo: tipo, agente_ids: agentes,
    vezes_por_dia: 1, fim_de_semana: false, dia_da_semana: null,
    cobranca_tipo: 'nenhuma', cobranca_usuario_id: null,
    informativo_tipo: 'nenhum', informativo_usuario_id: null,
    ativo: true, criado_em: '2026-12-10T12:00:00Z', criado_por_nome: 'heisenberg', ultimo_disparo_em: null, ...o,
  }
}
function saida(t) {
  const { cobranca_usuario_id: cu, ...resto } = t
  return JSON.parse(JSON.stringify({
    ...resto,
    cobranca_usuario: t.cobranca_tipo === 'usuario' ? usuario(cu) : null,
    informativo_usuario: t.informativo_tipo === 'usuario' ? usuario(t.informativo_usuario_id) : null,
    centros_custo: CENTROS.filter((c) => t.centro_custo_ids.includes(c.id)),
    agentes: AGENTES.filter((a) => t.agente_ids.includes(a.id)),
  }))
}
const HOJE = () => [
  gravada('t-pagar', 'Pagar fornecedores\n1. conferir boletos\n2. agendar no banco', {
    centros: ['cc-cel', 'cc-mal'], tipo: 'fornecedor', vezes_por_dia: 2, cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-lon',
  }),
  gravada('t-cobrar', 'Cobrar clientes atrasados', {
    tipo: 'cliente', agentes: ['c-ml', 'c-bia'], informativo_tipo: 'usuario', informativo_usuario_id: 'u-lon',
  }),
  gravada('t-conciliar', 'Conciliar extrato', { centros: ['cc-ele'], dia_da_semana: 0 }),
  // Um dos agentes sumiu do cadastro: aparece "(agente excluído)", nunca "Todos".
  gravada('t-revisar', 'Revisar contrato', { centros: ['cc-ins'], agentes: ['f-zeta', 'f-sumiu'] }),
]

function mundo({ user = { role: 'admin' }, tarefas = null, negar = false } = {}) {
  const w = { user, chamadas: [], tarefas: tarefas ?? HOJE(), novas: 0 }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    const admin = w.user.role === 'admin'
    // A Contas é só do administrador: com `negar`, as leituras dão o 403 do servidor.
    if (negar && !admin && metodo === 'GET') throw recusa(403, { code: 'admin_only' })
    if (url === '/api/pricing/tarefas?area=contas' && metodo === 'GET') return w.tarefas.map(saida)
    if (url === '/api/pricing/tarefas/opcoes?area=contas' && metodo === 'GET') {
      return {
        plataformas: [], contas: [], usuarios: admin ? USUARIOS : [], equipes: [], marcas: [], redes: [],
        centros_custo: CENTROS, agentes: AGENTES,
      }
    }
    if (url === '/api/pricing/tarefas' && metodo === 'POST') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const b = opts.body
      const t = gravada(`nova-${++w.novas}`, b.tarefa, {
        centros: CENTROS.map((c) => c.id).filter((id) => b.centro_custo_ids.includes(id)), tipo: b.agente_tipo, agentes: b.agente_ids,
        vezes_por_dia: b.vezes_por_dia, dia_da_semana: b.dia_da_semana ?? null,
        cobranca_tipo: b.cobranca_tipo, cobranca_usuario_id: b.cobranca_usuario_id ?? null,
        informativo_tipo: b.informativo_tipo, informativo_usuario_id: b.informativo_usuario_id ?? null,
      })
      w.tarefas.push(t)
      return saida(t)
    }
    const uma = /^\/api\/pricing\/tarefas\/([^/?]+)$/.exec(url)
    if (uma && metodo === 'PATCH') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const t = w.tarefas.find((x) => x.id === uma[1])
      const b = opts.body
      if (b.centro_custo_ids) t.centro_custo_ids = CENTROS.map((c) => c.id).filter((id) => b.centro_custo_ids.includes(id))
      if (b.agente_tipo) t.agente_tipo = b.agente_tipo
      if (b.agente_ids) t.agente_ids = b.agente_ids
      for (const k of ['cobranca_tipo', 'cobranca_usuario_id', 'informativo_tipo', 'informativo_usuario_id', 'tarefa', 'vezes_por_dia', 'dia_da_semana', 'fim_de_semana']) {
        if (k in b) t[k] = b[k]
      }
      return saida(t)
    }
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
const LIGADO = 'bg-primary'
async function montar(w, props = { area: 'contas', vazio: VAZIO_TAREFAS }) {
  G = w
  planilhas.length = 0
  baixados.length = 0
  window.localStorage.clear()
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Tarefas, props) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('SelecaoLoteBarra', Barra)
  app.component('SelecaoLoteCaixa', Caixa)
  app.component('SelecaoLoteResultado', Resultado)
  // M-828 (13/12/2026): a célula Plataforma mostra o símbolo (PlataformaSimbolo, auto-import do Nuxt): aqui, um dublê.
  app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho', 'decorativo', 'simbolo'], setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma }) })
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
  const digitar = async (no, valor) => {
    assert.ok(no, 'achou o campo')
    no.value = valor
    no.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  // As linhas gravadas, pelo nome (o 1º pedaço da célula Tarefa).
  const gravadas = () => $$('tbody tr[data-linha-tarefa]').filter((tr) => tr.getAttribute('data-linha-tarefa') !== 'nova')
  const nomeDa = (tr) => texto(tr.querySelector('[data-coluna="tarefa"] [data-texto-tarefa] > div') || tr.querySelector('[data-coluna="tarefa"]'))
  const nomes = () => gravadas().map(nomeDa)
  const linha = (nome) => gravadas().find((tr) => nomeDa(tr) === nome)
  const celula = (nome, c) => texto(linha(nome)?.querySelector(`[data-celula="${c}"], [data-leitura="${c}"]`))
  const menu = (c) => document.querySelector(`[data-menu-celula="${c}"]`)
  const menuBarra = (c) => document.querySelector(`[data-menu-filtro-barra="${c}"]`)
  const caixasDe = (raiz, attr) => [...raiz.querySelectorAll(`input[${attr}]`)].map((i) => [i.getAttribute(attr), i.checked])
  return { el, $, $$, clicar, digitar, gravadas, nomes, linha, celula, menu, menuBarra, caixasDe, fechar: () => { app.unmount(); el.remove() } }
}
const ultimaChamada = (w) => w.chamadas.at(-1)

;(async () => {
  // ---------- leituras, barra, colunas e células
  {
    const w = mundo()
    const t = await montar(w)
    assert.deepEqual(w.chamadas.map((c) => `${c[0]} ${c[1]}`), ['GET /api/pricing/tarefas?area=contas', 'GET /api/pricing/tarefas/opcoes?area=contas'],
      'só as duas leituras da Contas (sem centro, sem /api/centros-custo, sem /api/financeiro/agentes)')
    // As colunas: a caixinha (sem título) e as 5 da Contas; sem Plataforma e Conta.
    assert.deepEqual(t.$$('thead th').map((th) => th.getAttribute('data-coluna')), ['selecao', 'centro', 'agente', 'tarefa', 'frequencia', 'cobranca'])
    assert.deepEqual(t.$$('thead th').map(texto), ['', 'Centro de custo', 'Agente', 'Tarefa', 'Frequência', 'Observação'])
    for (const fora of ['[data-filtro-plataforma]', '[data-filtro-contas]', '[data-filtro-departamento]', '[data-coluna="plataforma"]', '[data-coluna="conta"]']) {
      assert.equal(t.$(fora), null, `sem ${fora}`)
    }
    // A barra: Buscar | Centro de custo | Agente | Layout | Excel | + Incluir … a peça (à direita).
    const barra = t.$('[data-barra-tarefas]')
    const filhos = [...barra.children].map((c) => {
      if (c.querySelector('[data-campo="busca-tarefas"]')) return 'busca'
      if (c.matches('[data-selecao]')) return 'peça'
      return texto(c)
    })
    assert.deepEqual(filhos, ['busca', 'Centro de custo', 'Agente', 'Layout', 'Excel', 'Incluir', 'peça'])
    assert.deepEqual(t.$$('[data-filtro-barra]').map((b) => b.getAttribute('data-filtro-barra')), ['centro', 'agente'])
    assert.equal(t.$('[data-campo="busca-tarefas"]').placeholder, 'Buscar tarefa...')
    const peca = t.$('[data-selecao]')
    assert.equal(texto(peca.querySelector('label')), 'Selecionar todos')
    assert.ok(t.$('[data-acao="excluir-selecionados"] [data-icone="Trash2"]'), 'a lixeira')
    assert.equal(texto(t.$('[data-contador]').firstChild), '4 tarefas · 0 selecionadas')
    assert.equal(t.$('[data-acao="incluir"]').disabled, false)
    // As linhas: pelo centro (sem centro primeiro, "Celular, Mala" antes de "Eletro").
    assert.deepEqual(t.nomes(), ['Cobrar clientes atrasados', 'Pagar fornecedores', 'Conciliar extrato', 'Revisar contrato'])
    // Centro de custo: os nomes na ordem do cadastro; sem centro, "—".
    assert.equal(t.celula('Pagar fornecedores', 'centro'), 'Celular, Mala')
    assert.equal(t.celula('Cobrar clientes atrasados', 'centro'), '—')
    // Agente: o rótulo do tipo sem nome; os nomes A–Z; o que sumiu, "(agente excluído)".
    assert.equal(t.celula('Pagar fornecedores', 'agente'), 'Fornecedores')
    assert.equal(t.celula('Conciliar extrato', 'agente'), 'Todos')
    assert.equal(t.celula('Cobrar clientes atrasados', 'agente'), 'Bia Calçados, Mercado Livre')
    assert.equal(t.celula('Revisar contrato', 'agente'), 'Zeta Transportes, (agente excluído)', 'nunca cai em "Todos" com id gravado')
    // Tarefa como a da Vendas: o nome em negrito e um item por linha.
    const partes = [...t.linha('Pagar fornecedores').querySelectorAll('[data-parte-tarefa]')].map((p) => [p.getAttribute('data-parte-tarefa'), texto(p)])
    assert.deepEqual(partes, [['nome', 'Pagar fornecedores'], ['item', '1. conferir boletos'], ['item', '2. agendar no banco']])
    assert.ok(t.linha('Pagar fornecedores').querySelector('[data-parte-tarefa="nome"]').classList.contains('font-bold'))
    assert.equal(t.celula('Pagar fornecedores', 'frequencia'), '2x ao dia')
    assert.equal(t.celula('Conciliar extrato', 'frequencia'), '1x por semana · segunda')
    // Observação: as duas linhas (a Cobrança fica, ao contrário da Marketing).
    const obs = (nome) => [...t.linha(nome).querySelectorAll('[data-observacao]')].map(texto)
    assert.deepEqual(obs('Pagar fornecedores'), ['Cobrança: londres', 'Informativo: —'])
    assert.deepEqual(obs('Cobrar clientes atrasados'), ['Cobrança: —', 'Informativo: londres'])

    // ---- O menu da Observação: Cobrança Nenhuma | usuários; Informativo Nenhum | usuários.
    await t.clicar(t.linha('Cobrar clientes atrasados').querySelector('[data-celula="cobranca"]'))
    const mo = t.menu('cobranca')
    assert.equal(texto(mo.querySelector('[data-nota-cobranca]')),
      'Cobrança: quem faz ou cobra a tarefa (pelo Threema cobra o usuário). Informativo: quem só recebe o aviso pelo Threema, sem cobrança.')
    assert.deepEqual([...mo.querySelectorAll('[data-grupo-observacao]')].map(texto), ['Cobrança', 'Informativo'])
    assert.deepEqual(t.caixasDe(mo, 'data-cobranca'), [['nenhuma', true]], 'sem "Plataforma" (Direto na plataforma) e sem Equipes')
    assert.deepEqual(t.caixasDe(mo, 'data-cobranca-usuario'), [['u-isr', false], ['u-lon', false]], 'os usuários A–Z')
    assert.deepEqual(t.caixasDe(mo, 'data-informativo'), [['nenhum', false]], 'sem Equipes no Informativo')
    assert.deepEqual(t.caixasDe(mo, 'data-informativo-usuario'), [['u-isr', false], ['u-lon', true]])
    assert.equal(mo.querySelector('[data-rodape-cobranca]'), null, 'sem o rodapé das equipes')
    assert.ok(!texto(mo).includes('Plataforma') && !texto(mo).includes('Equipes'))
    await t.clicar(mo.querySelector('[data-cobranca-usuario="u-isr"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-cobrar', { cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-isr' }])
    assert.deepEqual(obs('Cobrar clientes atrasados'), ['Cobrança: israel', 'Informativo: londres'])
    await t.clicar(t.menu('cobranca').querySelector('[data-cobranca="nenhuma"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-cobrar', { cobranca_tipo: 'nenhuma', cobranca_usuario_id: null }])
    await t.clicar(t.linha('Cobrar clientes atrasados').querySelector('[data-celula="cobranca"]'))
    assert.equal(t.menu('cobranca'), null)

    // ---- Centro de custo da linha: os do cadastro (na ordem dele), vários ou nenhum.
    await t.clicar(t.linha('Conciliar extrato').querySelector('[data-celula="centro"]'))
    const mc = t.menu('centro')
    assert.deepEqual([...mc.querySelectorAll('label')].map(texto), ['Celular', 'Eletro', 'Mala', 'Insumos'])
    assert.deepEqual(t.caixasDe(mc, 'data-centro-custo').filter(([, v]) => v).map(([id]) => id), ['cc-ele'])
    assert.deepEqual([...mc.querySelectorAll('button')].map(texto), ['Marcar todos', 'Limpar'])
    await t.clicar(mc.querySelector('[data-centro-custo="cc-mal"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-conciliar', { centro_custo_ids: ['cc-ele', 'cc-mal'] }])
    assert.equal(t.celula('Conciliar extrato', 'centro'), 'Eletro, Mala')
    await t.clicar(t.menu('centro').querySelector('[data-centro-custo="cc-cel"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-conciliar', { centro_custo_ids: ['cc-cel', 'cc-ele', 'cc-mal'] }], 'na ordem do cadastro')
    const antes = w.chamadas.length
    await t.clicar([...t.menu('centro').querySelectorAll('button')].find((b) => texto(b) === 'Limpar'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-conciliar', { centro_custo_ids: [] }], 'o centro é opcional')
    assert.equal(t.celula('Conciliar extrato', 'centro'), '—')
    await t.clicar([...t.menu('centro').querySelectorAll('button')].find((b) => texto(b) === 'Limpar'))
    assert.equal(w.chamadas.length, antes + 1, 'sem mudança, não grava')
    await t.clicar([...t.menu('centro').querySelectorAll('button')].find((b) => texto(b) === 'Marcar todos'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-conciliar', { centro_custo_ids: ['cc-cel', 'cc-ele', 'cc-mal', 'cc-ins'] }])
    assert.equal(t.celula('Conciliar extrato', 'centro'), 'Celular, Eletro, Mala, Insumos')
    await t.clicar(t.linha('Conciliar extrato').querySelector('[data-celula="centro"]'))

    // ---- Agente da linha: o Tipo de agente, a busca, "Marcar todos · Limpar" e os nomes do tipo.
    await t.clicar(t.linha('Pagar fornecedores').querySelector('[data-celula="agente"]'))
    let ma = t.menu('agente')
    assert.equal(texto(ma.querySelector('[data-nota-agente]')), 'Sem nenhum nome marcado, a tarefa vale para todos do tipo.')
    assert.equal(texto(ma.querySelector('[data-grupo-agente="tipo"]')), 'Tipo de agente')
    assert.deepEqual([...ma.querySelectorAll('input[data-tipo-agente]')].map((i) => texto(i.closest('label'))),
      ['Todos (fornecedores e clientes)', 'Só fornecedores', 'Só clientes'])
    assert.deepEqual(t.caixasDe(ma, 'data-tipo-agente'), [['todos', false], ['fornecedor', true], ['cliente', false]])
    assert.equal(ma.querySelector('[data-campo="busca-agente"]').placeholder, 'Buscar agente…')
    assert.deepEqual([...ma.querySelectorAll('[data-acao^="agente-"]')].map(texto), ['Marcar todos', 'Limpar'])
    assert.equal(ma.querySelector('[data-grupo-agentes]'), null, 'com um tipo só, sem título de grupo')
    assert.deepEqual(t.caixasDe(ma, 'data-agente'), [['f-acme', false], ['f-enel', false], ['f-zeta', false]], 'só os fornecedores do cadastro')
    await t.clicar(ma.querySelector('[data-agente="f-zeta"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-pagar', { agente_tipo: 'fornecedor', agente_ids: ['f-zeta'] }])
    assert.equal(t.celula('Pagar fornecedores', 'agente'), 'Zeta Transportes')
    await t.clicar(t.menu('agente').querySelector('[data-agente="f-enel"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-pagar', { agente_tipo: 'fornecedor', agente_ids: ['f-zeta', 'f-enel'] }])
    assert.equal(t.celula('Pagar fornecedores', 'agente'), 'Enel, Zeta Transportes', 'A–Z')
    // "Todos": os nomes ficam; o menu mostra Fornecedores e Clientes separados.
    await t.clicar(t.menu('agente').querySelector('[data-tipo-agente="todos"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-pagar', { agente_tipo: 'todos', agente_ids: ['f-enel', 'f-zeta'] }], 'os marcados, A–Z')
    ma = t.menu('agente')
    assert.deepEqual([...ma.querySelectorAll('[data-grupo-agentes]')].map((g) => [g.getAttribute('data-grupo-agentes'), texto(g)]),
      [['fornecedor', 'Fornecedores'], ['cliente', 'Clientes']])
    assert.deepEqual(t.caixasDe(ma, 'data-agente'),
      [['f-acme', false], ['f-enel', true], ['f-zeta', true], ['c-acme', false], ['c-bia', false], ['c-ml', false]])
    // Trocar para "Só clientes" tira os fornecedores marcados: sem nome, "Clientes".
    await t.clicar(ma.querySelector('[data-tipo-agente="cliente"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-pagar', { agente_tipo: 'cliente', agente_ids: [] }])
    assert.equal(t.celula('Pagar fornecedores', 'agente'), 'Clientes')
    // O tipo marcado não desmarca (clicar de novo não grava).
    const n = w.chamadas.length
    await t.clicar(t.menu('agente').querySelector('[data-tipo-agente="cliente"]'))
    assert.equal(w.chamadas.length, n)
    assert.equal(t.menu('agente').querySelector('[data-tipo-agente="cliente"]').checked, true)
    // "Buscar agente…": só os achados (sem acento); "Marcar todos" marca só eles; "Limpar" volta ao tipo inteiro.
    await t.digitar(t.menu('agente').querySelector('[data-campo="busca-agente"]'), 'calcados')
    assert.deepEqual(t.caixasDe(t.menu('agente'), 'data-agente'), [['c-bia', false]])
    await t.clicar(t.menu('agente').querySelector('[data-acao="agente-marcar-todos"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-pagar', { agente_tipo: 'cliente', agente_ids: ['c-bia'] }])
    await t.digitar(t.menu('agente').querySelector('[data-campo="busca-agente"]'), 'xyz')
    assert.equal(texto(t.menu('agente').querySelector('[data-sem-agente]')), 'Nenhum agente encontrado.')
    await t.digitar(t.menu('agente').querySelector('[data-campo="busca-agente"]'), '')
    await t.clicar(t.menu('agente').querySelector('[data-acao="agente-limpar"]'))
    assert.deepEqual(ultimaChamada(w), ['PATCH', '/api/pricing/tarefas/t-pagar', { agente_tipo: 'cliente', agente_ids: [] }])
    assert.equal(t.celula('Pagar fornecedores', 'agente'), 'Clientes')
    await t.clicar(t.linha('Pagar fornecedores').querySelector('[data-celula="agente"]'))
    assert.equal(t.menu('agente'), null)
    // A busca zera ao reabrir.
    await t.clicar(t.linha('Pagar fornecedores').querySelector('[data-celula="agente"]'))
    assert.equal(t.menu('agente').querySelector('[data-campo="busca-agente"]').value, '')
    await t.clicar(t.linha('Pagar fornecedores').querySelector('[data-celula="agente"]'))

    // ---- A janela da lixeira: nome · centros · Agente, e o aviso do Threema da Vendas.
    await t.clicar(t.linha('Revisar contrato').querySelector('[data-coluna="selecao"] input[data-selecionar]'))
    assert.equal(texto(t.$('[data-contador]').firstChild), '4 tarefas · 1 selecionada')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['Revisar contrato · Insumos · Zeta Transportes, (agente excluído)'])
    assert.equal(texto(naJanela('[data-aviso="threema"]')), 'A cobrança e o informativo pelo Threema destas tarefas param de sair.')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    await t.clicar('[data-acao="limpar-selecao"]')

    // Só as rotas das tarefas (nada de Threema, sino, Resumo, centros ou agentes).
    assert.ok(w.chamadas.every((c) => c[1].startsWith('/api/pricing/tarefas')), 'só /api/pricing/tarefas…')
    t.fechar()
    console.log('PASS Contas › Tarefas: ?area=contas; Centro de custo | Agente | Tarefa | Frequência | Observação; células e PATCH')
  }

  // ---------- + Incluir: a linha nova (centro opcional, Agente "Todos", Cobrança obrigatória) e o POST
  {
    const w = mundo()
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    const nova = () => t.$('tr[data-linha-tarefa="nova"]')
    assert.ok(nova(), 'a linha nova no alto')
    assert.equal(t.$('[data-acao="incluir"]').disabled, true)
    assert.equal(texto(nova().querySelector('[data-celula="centro"]')), '—', 'o centro é opcional: "—", não "— escolha —"')
    assert.equal(texto(nova().querySelector('[data-celula="agente"]')), 'Todos', 'nasce "Todos" (o padrão)')
    assert.equal(texto(nova().querySelector('[data-observacao="cobranca"]')), 'Cobrança: — escolha —')
    const salvar = () => nova().querySelector('[data-acao="salvar-tarefa"]')
    assert.equal(salvar().disabled, true)
    const naCelula = async (c, sel) => {
      await t.clicar(nova().querySelector(`[data-celula="${c}"]`))
      await t.clicar(t.menu(c).querySelector(sel))
    }
    const fecharCelula = (c) => t.clicar(nova().querySelector(`[data-celula="${c}"]`))
    // Os centros: Insumos e Celular → na ordem do cadastro.
    await naCelula('centro', '[data-centro-custo="cc-ins"]')
    await t.clicar(t.menu('centro').querySelector('[data-centro-custo="cc-cel"]'))
    await fecharCelula('centro')
    assert.equal(texto(nova().querySelector('[data-celula="centro"]')), 'Celular, Insumos')
    // O Agente: Só clientes + Bia Calçados.
    await naCelula('agente', '[data-tipo-agente="cliente"]')
    assert.deepEqual(t.caixasDe(t.menu('agente'), 'data-agente').map(([id]) => id), ['c-acme', 'c-bia', 'c-ml'])
    await t.clicar(t.menu('agente').querySelector('[data-agente="c-bia"]'))
    await fecharCelula('agente')
    assert.equal(texto(nova().querySelector('[data-celula="agente"]')), 'Bia Calçados')
    await naCelula('frequencia', '[data-vezes="1"]')
    await fecharCelula('frequencia')
    await t.digitar(nova().querySelector('textarea[data-campo="nova-tarefa"]'), 'TESTE contas')
    assert.equal(salvar().disabled, true, 'sem a Cobrança, o ✓ não liga (como na Vendas)')
    await naCelula('cobranca', '[data-cobranca-usuario="u-lon"]')
    await t.clicar(t.menu('cobranca').querySelector('[data-informativo-usuario="u-isr"]'))
    await fecharCelula('cobranca')
    assert.equal(salvar().disabled, false)
    assert.ok(w.chamadas.every((c) => c[0] === 'GET'), 'a linha nova não grava nada antes do ✓')
    await t.clicar(salvar())
    assert.deepEqual(ultimaChamada(w), ['POST', '/api/pricing/tarefas', {
      centro_custo_ids: ['cc-cel', 'cc-ins'], agente_tipo: 'cliente', agente_ids: ['c-bia'], tarefa: 'TESTE contas',
      vezes_por_dia: 1, fim_de_semana: false, cobranca_tipo: 'usuario', cobranca_usuario_id: 'u-lon',
      informativo_tipo: 'usuario', informativo_usuario_id: 'u-isr', area: 'contas', dia_da_semana: null,
    }])
    assert.equal(nova(), null, 'a linha nova fechou')
    assert.equal(t.celula('TESTE contas', 'agente'), 'Bia Calçados')
    assert.equal(t.celula('TESTE contas', 'centro'), 'Celular, Insumos')
    // A mais simples: sem centro, Agente "Todos", Cobrança "Nenhuma", Informativo "Nenhum".
    await t.clicar('[data-acao="incluir"]')
    await naCelula('frequencia', '[data-vezes="2"]')
    await fecharCelula('frequencia')
    await naCelula('cobranca', '[data-cobranca="nenhuma"]')
    await fecharCelula('cobranca')
    await t.digitar(nova().querySelector('textarea[data-campo="nova-tarefa"]'), 'TESTE simples')
    await t.clicar(salvar())
    assert.deepEqual(ultimaChamada(w), ['POST', '/api/pricing/tarefas', {
      centro_custo_ids: [], agente_tipo: 'todos', agente_ids: [], tarefa: 'TESTE simples', vezes_por_dia: 2, fim_de_semana: false,
      cobranca_tipo: 'nenhuma', informativo_tipo: 'nenhum', area: 'contas', dia_da_semana: null,
    }])
    assert.equal(t.celula('TESTE simples', 'agente'), 'Todos')
    assert.equal(t.celula('TESTE simples', 'centro'), '—')
    assert.equal(texto(t.$('[data-contador]').firstChild), '6 tarefas · 0 selecionadas')
    t.fechar()
    console.log('PASS Contas › Tarefas: + Incluir (centro opcional, Agente, Cobrança/Informativo de usuário) → POST exato')
  }

  // ---------- os filtros da barra (Centro de custo ▾, Agente ▾), o Filtrar do Layout e o Excel
  {
    const w = mundo()
    const t = await montar(w)
    const TODAS = ['Cobrar clientes atrasados', 'Pagar fornecedores', 'Conciliar extrato', 'Revisar contrato']
    const botao = (c) => t.$(`[data-filtro-barra="${c}"]`)
    // Centro de custo ▾: os centros do cadastro e o "—" (há tarefa sem centro).
    await t.clicar(botao('centro'))
    const mcb = t.menuBarra('centro')
    assert.deepEqual([...mcb.querySelectorAll('label')].map(texto), ['Celular', 'Eletro', 'Mala', 'Insumos', '—'])
    assert.deepEqual([...mcb.querySelectorAll('button')].map(texto), ['Marcar todos', 'Limpar'])
    await t.clicar(mcb.querySelector('[data-opcao-barra="centro:—"]'))
    assert.deepEqual(t.nomes(), TODAS.slice(1), 'sem centro: sai')
    assert.equal(texto(botao('centro')), 'Centro de custo (4)')
    assert.ok(botao('centro').className.includes(LIGADO), 'ligado: cheio na cor do tema')
    await t.clicar(t.menuBarra('centro').querySelector('[data-opcao-barra="centro:cc-mal"]'))
    await t.clicar(t.menuBarra('centro').querySelector('[data-opcao-barra="centro:cc-cel"]'))
    assert.deepEqual(t.nomes(), ['Conciliar extrato', 'Revisar contrato'], 'a tarefa sai quando TODOS os centros dela estão desmarcados')
    await t.clicar([...t.menuBarra('centro').querySelectorAll('button')].find((b) => texto(b) === 'Marcar todos'))
    assert.deepEqual(t.nomes(), TODAS)
    assert.equal(texto(botao('centro')), 'Centro de custo')
    assert.ok(!botao('centro').className.includes(LIGADO))
    await t.clicar(botao('centro'))

    // Agente ▾: o Tipo de agente, a busca, "Marcar todos · Limpar" e os nomes (com "Todos", em grupos).
    await t.clicar(botao('agente'))
    let mab = t.menuBarra('agente')
    assert.equal(texto(mab.querySelector('[data-grupo-agente="tipo"]')), 'Tipo de agente')
    assert.deepEqual([...mab.querySelectorAll('input[data-tipo-agente]')].map((i) => texto(i.closest('label'))),
      ['Todos (fornecedores e clientes)', 'Só fornecedores', 'Só clientes'])
    assert.deepEqual(t.caixasDe(mab, 'data-tipo-agente'), [['todos', true], ['fornecedor', false], ['cliente', false]])
    assert.equal(mab.querySelector('[data-campo="busca-agente"]').placeholder, 'Buscar agente…')
    assert.deepEqual([...mab.querySelectorAll('[data-acao^="agente-"]')].map(texto), ['Marcar todos', 'Limpar'])
    assert.deepEqual([...mab.querySelectorAll('[data-grupo-agentes]')].map(texto), ['Fornecedores', 'Clientes'])
    assert.deepEqual(t.caixasDe(mab, 'data-agente'),
      [['f-acme', true], ['f-enel', true], ['f-zeta', true], ['c-acme', true], ['c-bia', true], ['c-ml', true]])
    // "Só clientes": some a tarefa só de fornecedores (o tipo inteiro e a do Zeta); "Todos" fica.
    await t.clicar(mab.querySelector('[data-tipo-agente="cliente"]'))
    assert.deepEqual(t.nomes(), ['Cobrar clientes atrasados', 'Conciliar extrato'])
    assert.equal(texto(botao('agente')), 'Agente (3)')
    assert.ok(botao('agente').className.includes(LIGADO))
    mab = t.menuBarra('agente')
    assert.deepEqual(t.caixasDe(mab, 'data-tipo-agente'), [['todos', false], ['fornecedor', false], ['cliente', true]])
    assert.equal(mab.querySelector('[data-grupo-agentes]'), null)
    assert.deepEqual(t.caixasDe(mab, 'data-agente'), [['c-acme', true], ['c-bia', true], ['c-ml', true]], 'só os clientes')
    // Busca + Limpar: só a Bia sai (a tarefa ainda tem o Mercado Livre).
    await t.digitar(mab.querySelector('[data-campo="busca-agente"]'), 'bia')
    await t.clicar(t.menuBarra('agente').querySelector('[data-acao="agente-limpar"]'))
    assert.deepEqual(t.nomes(), ['Cobrar clientes atrasados', 'Conciliar extrato'])
    await t.digitar(t.menuBarra('agente').querySelector('[data-campo="busca-agente"]'), '')
    await t.clicar(t.menuBarra('agente').querySelector('[data-agente="c-ml"]'))
    assert.deepEqual(t.nomes(), ['Conciliar extrato'], 'sem a Bia e o Mercado Livre, a tarefa deles sai')
    assert.equal(texto(botao('agente')), 'Agente (1)')
    await t.clicar(t.menuBarra('agente').querySelector('[data-acao="agente-marcar-todos"]'))
    assert.deepEqual(t.nomes(), ['Cobrar clientes atrasados', 'Conciliar extrato'])
    // "Todos (fornecedores e clientes)": tudo marcado de novo.
    await t.clicar(t.menuBarra('agente').querySelector('[data-tipo-agente="todos"]'))
    assert.deepEqual(t.nomes(), TODAS)
    assert.equal(texto(botao('agente')), 'Agente')
    assert.ok(!botao('agente').className.includes(LIGADO))
    // "Só fornecedores" e, pelo Layout, um cliente volta a ficar marcado: o menu volta a "Todos".
    await t.clicar(t.menuBarra('agente').querySelector('[data-tipo-agente="fornecedor"]'))
    assert.deepEqual(t.nomes(), ['Pagar fornecedores', 'Conciliar extrato', 'Revisar contrato'])
    await t.clicar(botao('agente'))
    assert.equal(t.menuBarra('agente'), null)
    // A busca do menu zera ao reabrir.
    await t.clicar(botao('agente'))
    assert.equal(t.menuBarra('agente').querySelector('[data-campo="busca-agente"]').value, '')
    await t.clicar(botao('agente'))

    // O Layout: as 5 colunas, cada uma com a caixinha e o Filtrar; o Filtrar do Agente é o mesmo estado.
    await t.clicar('[data-acao="layout-tarefas"]')
    assert.equal(t.$('[data-acao="layout-tarefas"]').getAttribute('data-filtro-ligado'), '1', 'o Agente ▾ ligado acende o Layout')
    const ml = () => document.querySelector('[data-menu-layout-tarefas]')
    assert.deepEqual([...ml().querySelectorAll('[data-ordem-item]')].map((d) => d.getAttribute('data-ordem-item')), ['centro', 'agente', 'tarefa', 'frequencia', 'cobranca'])
    assert.deepEqual([...ml().querySelectorAll('[data-ordem-item] label')].map(texto), ['Centro de custo', 'Agente', 'Tarefa', 'Frequência', 'Observação'])
    assert.deepEqual([...ml().querySelectorAll('[data-filtrar]')].map((b) => [b.getAttribute('data-filtrar'), texto(b)]),
      [['centro', 'Filtrar'], ['agente', 'Filtro ligado'], ['tarefa', 'Filtrar'], ['frequencia', 'Filtrar'], ['cobranca', 'Filtrar']])
    await t.clicar(ml().querySelector('[data-filtrar="agente"]'))
    const caixaAg = () => ml().querySelector('[data-caixa-filtro="agente"]')
    assert.deepEqual([...caixaAg().querySelectorAll('label')].map(texto),
      ['Acme Embalagens', 'Acme Embalagens', 'Bia Calçados', 'Enel', 'Mercado Livre', 'Zeta Transportes'])
    await t.clicar(caixaAg().querySelector('[data-opcao-filtro="agente:c-ml"]'))
    assert.deepEqual(t.nomes(), ['Cobrar clientes atrasados', 'Pagar fornecedores', 'Conciliar extrato', 'Revisar contrato'], 'o Mercado Livre voltou')
    await t.clicar(botao('agente'))
    assert.deepEqual(t.caixasDe(t.menuBarra('agente'), 'data-tipo-agente'), [['todos', true], ['fornecedor', false], ['cliente', false]],
      'com um cliente marcado, já não é "Só fornecedores"')
    await t.clicar(botao('agente'))
    await t.clicar(caixaAg().querySelector('[data-acao="filtro-agente-marcar-todas"]'))
    assert.equal(texto(botao('agente')), 'Agente')
    // Filtrar do Centro de custo no Layout: o "—" (a tarefa sem centro); o mesmo estado do botão da barra.
    await t.clicar(ml().querySelector('[data-filtrar="centro"]'))
    await t.clicar(ml().querySelector('[data-caixa-filtro="centro"] [data-opcao-filtro="centro:—"]'))
    assert.deepEqual(t.nomes(), TODAS.slice(1))
    assert.equal(texto(botao('centro')), 'Centro de custo (4)')
    await t.clicar(ml().querySelector('[data-caixa-filtro="centro"] [data-opcao-filtro="centro:—"]'))
    assert.deepEqual(t.nomes(), TODAS)
    // A busca da tela acha pelo Agente e pelo centro.
    await t.digitar(t.$('[data-campo="busca-tarefas"]'), 'zeta')
    assert.deepEqual(t.nomes(), ['Revisar contrato'])
    await t.digitar(t.$('[data-campo="busca-tarefas"]'), 'fornecedores')
    assert.deepEqual(t.nomes(), ['Pagar fornecedores'])
    await t.digitar(t.$('[data-campo="busca-tarefas"]'), 'mala')
    assert.deepEqual(t.nomes(), ['Pagar fornecedores'])
    await t.digitar(t.$('[data-campo="busca-tarefas"]'), '')

    // O Excel: Centro de custo, Agente, Tarefa, Frequência, Cobrança, Informativo; tarefas-contas-<data>.xlsx.
    await t.clicar('[data-acao="excel-tarefas"]')
    assert.deepEqual(planilhas.at(-1).linhas, [
      ['Centro de custo', 'Agente', 'Tarefa', 'Frequência', 'Cobrança', 'Informativo'],
      ['', 'Bia Calçados, Mercado Livre', 'Cobrar clientes atrasados', '1x ao dia', '—', 'londres'],
      ['Celular, Mala', 'Fornecedores', 'Pagar fornecedores\n1. conferir boletos\n2. agendar no banco', '2x ao dia', 'londres', '—'],
      ['Eletro', 'Todos', 'Conciliar extrato', '1x por semana · segunda', '—', '—'],
      ['Insumos', 'Zeta Transportes, (agente excluído)', 'Revisar contrato', '1x ao dia', '—', '—'],
    ])
    assert.equal(baixados.at(-1), 'tarefas-contas-2026-12-10.xlsx')
    // Coluna desmarcada no Layout sai da tela e do Excel; a chave guardada é a da Contas.
    await t.clicar(ml().querySelector('[data-campo="layout-tarefas-agente"]'))
    assert.deepEqual(t.$$('thead th').map(texto), ['', 'Centro de custo', 'Tarefa', 'Frequência', 'Observação'])
    assert.equal(window.localStorage.getItem('gerente.contas.tarefas.colunasOcultas'), 'agente')
    await t.clicar('[data-acao="excel-tarefas"]')
    assert.deepEqual(planilhas.at(-1).linhas[0], ['Centro de custo', 'Tarefa', 'Frequência', 'Cobrança', 'Informativo'])
    await t.clicar(ml().querySelector('[data-campo="layout-tarefas-agente"]'))
    await t.clicar('[data-acao="layout-tarefas"]')
    // Os filtros não gravam nada.
    assert.deepEqual(w.chamadas.map((c) => c[0]), ['GET', 'GET'])
    t.fechar()
    console.log('PASS Contas › Tarefas: Centro de custo ▾ e Agente ▾ (Tipo de agente, busca, nomes); Layout com Filtrar; busca; Excel')
  }

  // ---------- lista vazia; quem não é administrador só lê
  {
    const v = await montar(mundo({ tarefas: [] }))
    assert.equal(texto(v.$('[data-lista-vazia]')), VAZIO_TAREFAS)
    assert.equal(texto(v.$('[data-contador]').firstChild), '0 tarefas · 0 selecionadas')
    // Sem tarefa, o Centro de custo ▾ não tem o "—" (só os do cadastro).
    await v.clicar('[data-filtro-barra="centro"]')
    assert.deepEqual([...v.menuBarra('centro').querySelectorAll('label')].map(texto), ['Celular', 'Eletro', 'Mala', 'Insumos'])
    v.fechar()

    // O servidor recusa a leitura a quem não é administrador: a tela mostra o erro, sem linha nem frase.
    const wn = mundo({ user: { role: 'user' }, negar: true })
    const n = await montar(wn)
    assert.ok(n.$('[data-erro-tarefas]'), 'o erro do servidor aparece')
    assert.equal(n.gravadas().length, 0)
    assert.equal(n.$('[data-lista-vazia]'), null)
    assert.equal(n.$('[data-acao="incluir"]').disabled, true)
    assert.equal(n.$('[data-acao="incluir"]').title, 'Só administrador')
    n.fechar()

    // Mesmo com a lista na tela: + Incluir desligado ("Só administrador"); as células só leem.
    const wl = mundo({ user: { role: 'user' } })
    const l = await montar(wl)
    assert.equal(l.$('[data-acao="incluir"]').disabled, true)
    assert.equal(l.$('[data-acao="incluir"]').title, 'Só administrador')
    assert.equal(l.$('[data-celula]'), null, 'nenhuma célula abre menu')
    assert.equal(l.celula('Pagar fornecedores', 'agente'), 'Fornecedores')
    assert.equal(l.celula('Pagar fornecedores', 'centro'), 'Celular, Mala')
    assert.deepEqual([...l.linha('Pagar fornecedores').querySelectorAll('[data-observacao]')].map(texto), ['Cobrança: londres', 'Informativo: —'])
    await l.clicar(l.linha('Pagar fornecedores').querySelector('[data-leitura="agente"]'))
    await l.clicar(l.linha('Pagar fornecedores').querySelector('[data-coluna="tarefa"]'))
    assert.equal(l.$('textarea'), null, 'a Tarefa não abre para editar')
    await l.clicar('[data-acao="incluir"]')
    assert.equal(l.$('tr[data-linha-tarefa="nova"]'), null)
    assert.ok(wl.chamadas.every((c) => c[0] === 'GET'), 'nada é gravado')
    l.fechar()
    console.log('PASS Contas › Tarefas: lista vazia (a frase da Contas); quem não é administrador não inclui nem edita')
  }

  // ---------- a Marketing não mudou com a lista da barra por área
  {
    const wm = { user: { role: 'admin' }, chamadas: [] }
    wm.api = async (url, opts = {}) => {
      wm.chamadas.push([opts.method || 'GET', url])
      if (url === '/api/pricing/tarefas?area=marketing') return []
      if (url === '/api/pricing/tarefas/opcoes?area=marketing') {
        return { plataformas: [], contas: [], usuarios: [], equipes: [], marcas: [{ id: 'm-poo', nome: 'Poofy' }], redes: [{ valor: 'tiktok', rotulo: 'TikTok' }] }
      }
      throw new Error(`rota de teste não prevista: ${url}`)
    }
    const m = await montar(wm, { area: 'marketing', vazio: 'x' })
    assert.deepEqual(m.$$('[data-filtro-barra]').map(texto), ['Marcas', 'Redes sociais'])
    assert.deepEqual(m.$$('thead th').map(texto), ['', 'Marcas', 'Redes sociais', 'Tarefa', 'Frequência', 'Observação'])
    await m.clicar('[data-filtro-barra="marcas"]')
    assert.deepEqual([...m.menuBarra('marcas').querySelectorAll('button')].map(texto), ['Marcar todas', 'Limpar'])
    assert.equal(m.menuBarra('marcas').querySelector('[data-tipo-agente]'), null)
    m.fechar()
    console.log('PASS Marketing: Marcas ▾ | Redes sociais ▾ com "Marcar todas", como antes')
  }
  console.log('contas-gerente-tarefas-m728: ok')
})().catch((e) => { console.error(e); process.exit(1) })
