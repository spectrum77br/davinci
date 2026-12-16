// Run from apps/web: node tests/gerentes-m828.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-828 (13/12/2026, pedido do dono): em TODAS as abas Gerente (GerenteArea → PrecosTarefas e PrecosResumo; o ERP
// abre /gerente com as mesmas peças). Monta os componentes DE VERDADE num DOM do jsdom (a peça de seleção de
// verdade, o PlataformaSimbolo de verdade com o desenho dublê), com um servidor dublê (só dados FALSOS):
//  1) Tarefas: a célula Plataforma = um SÍMBOLO por plataforma (o nome no title de um span em volta, o texto de
//     antes para o leitor de tela); "Todas (N)" = os N símbolos; a imagem do cadastro quando há; o Excel e a
//     busca continuam pelo nome;
//  2) Resumo: Plataforma = o símbolo da linha (title + sr-only); Tarefa = só o título (1ª linha), coluna estreita;
//     o cabeçalho "Resumo" virou "Erro" (com o texto do resumo); a coluna Sim/Não sumiu da tela, do Layout e do
//     Excel; a leitura continua com erro=true; o Layout guardado com 'erro' não quebra;
//  3) Melhoria: o campo em branco na linha ("orientação ao gerente…") manda PATCH /resumo/{id}/melhoria-equipe
//     com o texto (vazio = limpa); o erro do servidor avisa e não perde o texto; sem administrador, só leitura;
//  4) Excluir em massa: caixinha em cada linha e no cabeçalho; "Selecionar todos" marca só as linhas da tela
//     (com o filtro); a janela com os textos exatos e [Cancelar] [Excluir N]; Cancelar não manda nada; Excluir
//     manda SÓ os ids marcados no POST /resumo/excluir-varios; o resultado (recusados) como na Tarefas.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/gerente',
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

// ---------------------------------------------------------------- módulos (o molde do m573/m825)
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
  if (nome === '~/lib/date') return { isoToday: () => '2026-12-13', isoDateBrt: () => '2026-12-13' }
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
globalThis.URL.createObjectURL = () => 'blob:teste'
globalThis.URL.revokeObjectURL = () => {}
window.HTMLAnchorElement.prototype.click = function () {}

let G = null
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useIsAdmin: () => Vue.computed(() => G.user.role === 'admin'),
  useToasts: () => ({ error: (...a) => G.avisos.push(a), success() {}, info() {}, warning() {} }),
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
const Resumo = componente('../components/PrecosResumo.vue')
const Barra = componente('../components/SelecaoLoteBarra.vue')
const Caixa = componente('../components/SelecaoLoteCaixa.vue')
const Resultado = componente('../components/SelecaoLoteResultado.vue')
const Simbolo = componente('../components/PlataformaSimbolo.vue')
// O desenho padrão (o de verdade é o AtendimentoIconePlataforma): um dublê que diz qual plataforma desenhou.
const Desenho = {
  props: ['plataforma', 'tamanho', 'decorativo'],
  setup: (p) => () => Vue.h('svg', { 'data-desenho': p.plataforma, 'aria-hidden': p.decorativo ? 'true' : undefined }),
}
// O cadastro de Plataforma (Cadastros › Contas): a Shopee com a imagem enviada; as outras, o desenho.
requerer('~/composables/usePlataformas').aplicarPlataformas([
  { codigo: 'ml', nome: 'ML', ordem: 1, simbolo: '' },
  { codigo: 'shopee', nome: 'Shopee', ordem: 2, simbolo: '/simbolos/shopee.png' },
  { codigo: 'amazon', nome: 'Amazon', ordem: 3, simbolo: '' },
])

// ---------------------------------------------------------------- o servidor dublê
const DEPTOS = [{ slug: 'celular', nome: 'Celular', segmentId: 'seg-cel' }]
const PLATAFORMAS = ['amazon', 'mercadolivre', 'shopee']
const ROTULO = { amazon: 'Amazon', mercadolivre: 'ML', shopee: 'Shopee' }
const CONTAS = PLATAFORMAS.map((p) => ({ id: `cel-${p}`, nome: 'atlas', plataforma: p, equipe: '2', segment_id: 'seg-cel' }))
function tarefa(id, plataformas, texto) {
  return {
    id, segment_id: 'seg-cel', segment_ids: ['seg-cel'], plataformas, contas: CONTAS.filter((c) => plataformas.includes(c.plataforma)),
    tarefa: texto, vezes_por_dia: 1, fim_de_semana: false, dia_da_semana: null, cobranca_tipo: 'nenhuma', cobranca_usuario: null,
    informativo_tipo: 'nenhum', informativo_usuario_id: null, informativo_usuario: null, ativo: true,
    criado_em: '2026-12-01T12:00:00Z', criado_por_nome: 'teste', ultimo_disparo_em: null,
  }
}
const linhaR = (id, plataforma, conta, tarefaTexto, o = {}) => ({
  id, lote_id: 'L1', tarefa_id: `t-${id}`, conta_id: `c-${id}`, plataforma, conta, equipe: '2', equipes: [{ numero: 2, nome: 'Equipe 2' }], tarefa: tarefaTexto,
  executada_em: '2026-12-13T10:00:00-03:00', modo: 'equipe', resumo: `Resumo de ${id}`, erro: true, erro_detalhe: 'detalhe técnico',
  melhoria: 'a melhoria antiga (sai da tela)', melhoria_por_nome: 'velho', melhoria_em: '2026-12-01T10:00:00-03:00',
  melhoria_equipe: null, melhoria_equipe_por_nome: null, melhoria_equipe_em: null, ...o,
})
const RESUMO = () => [
  linhaR('r1', 'amazon', 'atlas', 'anuncio\n1. verificar qualidade do anuncio\n2. trocar a foto'),
  linhaR('r2', 'shopee', 'kia', 'frete 1.shopee express habilitar', { melhoria_equipe: 'Ligar o express', melhoria_equipe_por_nome: 'adm', melhoria_equipe_em: '2026-12-13T11:00:00-03:00' }),
  linhaR('r3', 'mercadolivre', 'vortan', 'cupom'),
  // Sem erro: a leitura de sempre (Erro = Sim) não a mostra, mesmo que o servidor mande.
  linhaR('r4', 'amazon', 'nexus', 'preço', { erro: false, resumo: 'ok' }),
]

function mundo({ admin = true, recusarIds = {}, patchFalha = null } = {}) {
  const w = {
    user: { role: admin ? 'admin' : 'user' }, chamadas: [], avisos: [], lotes: [], patches: [],
    tarefas: [tarefa('t-duas', ['amazon', 'shopee'], 'desconto\n1. conferir'), tarefa('t-todas', [...PLATAFORMAS], 'anuncio\n1. verificar')],
    resumo: RESUMO(), patchFalha,
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const corpo = opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))
    w.chamadas.push([metodo, url, corpo])
    await new Promise((r) => setTimeout(r, 0))
    if (url.split('?')[0] === '/api/pricing/tarefas' && metodo === 'GET') return JSON.parse(JSON.stringify(w.tarefas))
    if (url === '/api/pricing/tarefas/opcoes?dept=celular' && metodo === 'GET') {
      return { plataformas: PLATAFORMAS.map((valor) => ({ valor, rotulo: ROTULO[valor] })), contas: CONTAS, usuarios: [], equipes: [] }
    }
    if (url.startsWith('/api/pricing/resumo?') && metodo === 'GET') return { linhas: JSON.parse(JSON.stringify(w.resumo)), cortado: false }
    const mel = /^\/api\/pricing\/resumo\/([^/]+)\/melhoria-equipe$/.exec(url)
    if (mel && metodo === 'PATCH') {
      w.patches.push([mel[1], corpo])
      if (!admin) throw recusa(403, { code: 'admin_only' })
      if (w.patchFalha) throw recusa(w.patchFalha.status, w.patchFalha.detail)
      const l = w.resumo.find((x) => x.id === mel[1])
      if (!l) throw recusa(404, { code: 'resumo_not_found' })
      const texto = (corpo.melhoria_equipe || '').trim()
      Object.assign(l, { melhoria_equipe: texto || null, melhoria_equipe_por_nome: texto ? 'adm' : null, melhoria_equipe_em: texto ? '2026-12-13T12:00:00-03:00' : null })
      return JSON.parse(JSON.stringify(l))
    }
    if (url === '/api/pricing/resumo/excluir-varios' && metodo === 'POST') {
      w.lotes.push(corpo)
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const excluidos = []
      const recusados = []
      for (const id of corpo.ids) {
        if (recusarIds[id]) recusados.push({ id, nome: id, motivo: recusarIds[id] })
        else {
          w.resumo = w.resumo.filter((x) => x.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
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
async function montar(w, Comp, props, guardado = {}) {
  G = w
  planilhas.length = 0
  window.localStorage.clear()
  for (const [k, v] of Object.entries(guardado)) window.localStorage.setItem(k, v)
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Comp, props) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('SelecaoLoteBarra', Barra)
  app.component('SelecaoLoteCaixa', Caixa)
  app.component('SelecaoLoteResultado', Resultado)
  app.component('PlataformaSimbolo', Simbolo)
  app.component('AtendimentoIconePlataforma', Desenho)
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
  return { el, $, $$, clicar, fechar: () => { app.unmount(); el.remove() } }
}

;(async () => {
  // ---------- 1) Tarefas: um símbolo por plataforma; "Todas" = todos
  {
    const w = mundo()
    const t = await montar(w, Tarefas, { departamentos: DEPTOS })
    const celula = (id) => t.$(`[data-linha-tarefa="${id}"] [data-celula="plataformas"]`)
    const simbolos = (id) => [...celula(id).querySelectorAll('[data-simbolo-plataforma]')]
    // Duas plataformas = dois símbolos, o nome de cada um no title do span em volta (A–Z pelo nome).
    assert.deepEqual(simbolos('t-duas').map((s) => [s.getAttribute('data-simbolo-plataforma'), s.title]), [['amazon', 'Amazon'], ['shopee', 'Shopee']])
    // O símbolo é o do cadastro: a imagem enviada (Shopee) ou o desenho padrão (Amazon); decorativo (o nome está no title).
    const [amazon, shopee] = simbolos('t-duas')
    assert.equal(amazon.querySelector('[data-desenho]').getAttribute('data-desenho'), 'amazon')
    assert.equal(amazon.querySelector('[data-desenho]').getAttribute('aria-hidden'), 'true')
    const img = shopee.querySelector('img[data-simbolo="imagem"]')
    assert.ok(img, 'a imagem do Cadastros › Contas')
    assert.equal(img.getAttribute('src'), '/simbolos/shopee.png')
    assert.equal(img.getAttribute('alt'), '')
    // Só o símbolo: nenhum nome à vista; o texto acessível é o de antes (sr-only), e os símbolos ficam aria-hidden.
    const sr = celula('t-duas').querySelector('.sr-only')
    assert.equal(texto(sr), 'Amazon, Shopee')
    assert.equal(celula('t-duas').querySelector('[data-simbolos-plataforma]').getAttribute('aria-hidden'), 'true')
    assert.equal(texto(celula('t-duas').querySelector('[data-simbolos-plataforma]')), '', 'nenhum nome escrito ao lado do símbolo')
    // "Todas (3)": os 3 símbolos (as plataformas que a tela conhece para "Todas").
    assert.deepEqual(simbolos('t-todas').map((s) => s.title), ['Amazon', 'ML', 'Shopee'])
    assert.equal(texto(celula('t-todas').querySelector('.sr-only')), 'Todas (3)')
    // O Excel continua com o nome em texto; a busca continua pelo nome.
    await t.clicar('[data-acao="excel-tarefas"]')
    const xl = planilhas.at(-1).linhas
    const iPlat = xl[0].indexOf('Plataforma')
    assert.ok(iPlat >= 0)
    assert.deepEqual(xl.slice(1).map((l) => l[iPlat]).sort(), ['Amazon, Shopee', 'Todas (3)'])
    const busca = t.$('input[placeholder="Buscar tarefa..."]') || t.$('input[placeholder^="Buscar tarefa"]')
    busca.value = 'shopee'
    busca.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(t.$$('[data-linha-tarefa]').length, 2, 'a busca pelo nome da plataforma ainda acha')
    busca.value = 'amaz'
    busca.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(t.$$('[data-linha-tarefa]').length, 2)
    t.fechar()
    console.log('PASS Tarefas: um símbolo por plataforma (title com o nome); Todas = todos; Excel e busca pelo nome')
  }

  // ---------- 2) Resumo: símbolo, Tarefa só com o título, "Erro" = o resumo, sem a coluna Sim/Não
  {
    const w = mundo()
    // O Layout guardado antes com a coluna Erro (Sim/Não) escondida e a ordem antiga: não quebra.
    const r = await montar(w, Resumo, { departamentos: DEPTOS }, {
      'precos.resumo.colunasOcultas': 'erro', 'precos.resumo.colunasOrdem': '["erro","resumo","melhoria"]',
    })
    // A leitura não muda: Erro = Sim (erro=true), como a tela sempre abriu.
    const leituras = w.chamadas.filter(([m, u]) => m === 'GET' && u.startsWith('/api/pricing/resumo?'))
    assert.equal(leituras.length, 1)
    assert.equal(new URLSearchParams(leituras[0][1].split('?')[1]).get('erro'), 'true')
    const cab = [...r.$('thead tr').cells].map(texto)
    assert.deepEqual(cab, ['', 'Plataforma', 'Conta', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    assert.equal(r.$('thead [data-coluna="erro"]'), null)
    const linhas = () => r.$$('[data-linha-resumo]')
    assert.equal(linhas().length, 3, 'a r4 (sem erro) não aparece')
    // A ordem da tela (a de sempre: pela plataforma): Amazon (r1), ML (r3), Shopee (r2).
    const celulaDe = (tr, c) => tr.querySelector(`[data-coluna="${c}"]`)
    const [l1] = linhas()
    // Plataforma: só o símbolo; o nome no title do span em volta e no sr-only.
    const plat = celulaDe(l1, 'plataforma').querySelector('[data-simbolo-plataforma]')
    assert.equal(plat.title, 'Amazon')
    assert.equal(plat.querySelector('[data-desenho]').getAttribute('data-desenho'), 'amazon')
    assert.equal(texto(plat.querySelector('.sr-only')), 'Amazon')
    assert.equal(linhas()[2].querySelector('[data-coluna="plataforma"] img').getAttribute('src'), '/simbolos/shopee.png')
    // Tarefa: só o título (a 1ª linha), numa coluna estreita; o texto inteiro no title.
    assert.deepEqual(linhas().map((tr) => texto(celulaDe(tr, 'tarefa'))), ['anuncio', 'cupom', 'frete'])
    assert.equal(celulaDe(l1, 'tarefa').querySelector('[title]').title, 'anuncio\n1. verificar qualidade do anuncio\n2. trocar a foto')
    assert.match(r.$('thead [data-coluna="tarefa"]').className, /w-\[130px\]/)
    // "Erro" = o texto do resumo da linha; a coluna Sim/Não não existe.
    assert.deepEqual(linhas().map((tr) => texto(celulaDe(tr, 'resumo'))), ['Resumo de r1', 'Resumo de r3', 'Resumo de r2'])
    assert.ok(!linhas().some((tr) => [...tr.cells].some((c) => ['Sim', 'Não'].includes(texto(c)))), 'sem Sim/Não na tela')
    // A melhoria antiga não aparece (nem na linha aberta).
    assert.ok(!texto(r.el).includes('a melhoria antiga'))
    await r.clicar(l1)
    const det = r.$('[data-detalhe-resumo]')
    assert.deepEqual([...det.querySelectorAll('dt')].map(texto), ['Tarefa', 'Erro', 'Detalhe'])
    assert.ok(!texto(det).includes('a melhoria antiga'))
    await r.clicar(l1)
    // O Layout: "Erro" (a chave 'resumo') com Visualizar e Filtrar; sem a coluna Sim/Não.
    await r.clicar('[data-acao="layout-resumo"]')
    const menu = document.querySelector('[data-menu-layout-resumo]')
    assert.deepEqual([...menu.querySelectorAll('[data-layout-item] label span')].map(texto), ['Erro', 'Melhoria'])
    assert.equal(menu.querySelector('[data-campo="layout-erro"]'), null)
    assert.equal(menu.querySelector('[data-filtrar="erro"]'), null)
    assert.equal(menu.querySelector('[data-campo="layout-resumo"]').checked, true)
    assert.ok(menu.querySelector('[data-filtrar="resumo"]'), 'o "Erro" continua com o Filtrar')
    assert.equal(r.$('[data-acao="layout-resumo"]').dataset.filtroLigado, undefined, 'o Layout não acende pelo Erro escondido')
    // Filtrar o "Erro" pelo texto (o mesmo filtro do Resumo de antes).
    await r.clicar(menu.querySelector('[data-filtrar="resumo"]'))
    const buscaErro = document.querySelector('[data-campo="busca-filtro-resumo"]')
    buscaErro.value = 'de r2'
    buscaErro.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(linhas().length, 1)
    buscaErro.value = ''
    buscaErro.dispatchEvent(new window.Event('input'))
    await esperar()
    // Esconder o "Erro": some da tabela e fica guardado na chave de sempre.
    await r.clicar(document.querySelector('[data-campo="layout-resumo"]'))
    assert.ok(![...r.$('thead tr').cells].map(texto).includes('Erro'))
    assert.equal(window.localStorage.getItem('precos.resumo.colunasOcultas'), 'resumo')
    await r.clicar(document.querySelector('[data-campo="layout-resumo"]'))
    await r.clicar('[data-acao="layout-resumo"]')
    // O Excel: sem a coluna Sim/Não; o resumo com o nome "Erro"; a Plataforma em texto; a Melhoria da equipe.
    await r.clicar('[data-acao="excel-resumo"]')
    const xl = planilhas.at(-1).linhas
    assert.deepEqual(xl[0], ['Plataforma', 'Conta', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    assert.deepEqual(xl.slice(1).map((l) => [l[0], l[5], l[6]]), [['Amazon', 'Resumo de r1', ''], ['ML', 'Resumo de r3', ''], ['Shopee', 'Resumo de r2', 'Ligar o express']])
    assert.ok(!xl.flat().some((c) => c === 'Sim' || c === 'Não'))
    r.fechar()
    console.log('PASS Resumo: símbolo; Tarefa = título; "Erro" = resumo; sem Sim/Não na tela, no Layout e no Excel; leitura erro=true')
  }

  // ---------- 3) Melhoria: o campo em branco na linha grava a melhoria_equipe
  {
    const w = mundo()
    const r = await montar(w, Resumo, { departamentos: DEPTOS })
    const campo = (id) => r.$$('[data-linha-resumo]')[['r1', 'r3', 'r2'].indexOf(id)].querySelector('input[data-campo="melhoria-equipe"]')
    assert.equal(campo('r1').value, '')
    assert.equal(campo('r1').placeholder, 'orientação ao gerente…')
    assert.equal(campo('r1').readOnly, false)
    assert.equal(campo('r2').value, 'Ligar o express', 'mostra a melhoria_equipe (não a antiga)')
    const escrever = async (el, valor, tecla = 'Enter') => {
      el.focus()
      el.value = valor
      el.dispatchEvent(new window.Event('input'))
      if (tecla === 'Enter') el.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter' }))
      else el.blur()
      await esperar()
    }
    // O clique no campo não abre a linha.
    await r.clicar(campo('r1'))
    assert.equal(r.$$('[data-detalhe-resumo]').length, 0)
    // Enter grava (PATCH certo, com o texto sem os espaços das pontas).
    await escrever(campo('r1'), '  Conferir a foto antes  ')
    assert.deepEqual(w.patches, [['r1', { melhoria_equipe: 'Conferir a foto antes' }]])
    assert.deepEqual(w.chamadas.at(-1).slice(0, 2), ['PATCH', '/api/pricing/resumo/r1/melhoria-equipe'])
    assert.equal(campo('r1').value, 'Conferir a foto antes')
    // Sair do campo também grava; igual ao gravado não manda nada.
    await escrever(campo('r3'), 'Ver o cupom', 'blur')
    assert.deepEqual(w.patches.at(-1), ['r3', { melhoria_equipe: 'Ver o cupom' }])
    const n = w.patches.length
    await escrever(campo('r3'), 'Ver o cupom ', 'blur')
    assert.equal(w.patches.length, n, 'igual ao gravado: nada vai')
    // Vazio = limpa.
    await escrever(campo('r2'), '   ')
    assert.deepEqual(w.patches.at(-1), ['r2', { melhoria_equipe: '' }])
    assert.equal(campo('r2').value, '')
    // Esc desfaz (não grava).
    const m = w.patches.length
    campo('r1').focus()
    campo('r1').value = 'outra coisa'
    campo('r1').dispatchEvent(new window.Event('input'))
    campo('r1').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await esperar()
    assert.equal(w.patches.length, m)
    assert.equal(campo('r1').value, 'Conferir a foto antes')
    // Erro do servidor: o aviso aparece e o texto digitado fica (mesmo depois de redesenhar).
    w.patchFalha = { status: 404, detail: { code: 'resumo_not_found' } }
    await escrever(campo('r3'), 'Texto que não pode sumir')
    assert.deepEqual(w.avisos.at(-1), ['Não salvou a melhoria', 'Esta linha não existe mais. Clique em Atualizar.'])
    assert.equal(campo('r3').value, 'Texto que não pode sumir')
    assert.equal(campo('r3').getAttribute('aria-invalid'), 'true')
    assert.match(campo('r3').title, /^Não salvou: Esta linha não existe mais/)
    await r.clicar(r.$$('[data-linha-resumo]')[0]) // redesenha (abre a r1)
    assert.equal(campo('r3').value, 'Texto que não pode sumir', 'o redesenho não apaga o que foi digitado')
    w.patchFalha = null
    await escrever(campo('r3'), 'Texto que não pode sumir')
    assert.deepEqual(w.patches.at(-1), ['r3', { melhoria_equipe: 'Texto que não pode sumir' }])
    assert.equal(campo('r3').getAttribute('aria-invalid'), null)
    r.fechar()
    // Quem não é administrador: o campo é só leitura ("Só administrador") e nada vai ao servidor.
    const w2 = mundo({ admin: false })
    const r2 = await montar(w2, Resumo, { departamentos: DEPTOS })
    const c2 = r2.$('input[data-campo="melhoria-equipe"]')
    assert.equal(c2.readOnly, true)
    assert.equal(c2.title, 'Só administrador')
    c2.focus()
    c2.blur()
    await esperar()
    assert.equal(w2.patches.length, 0)
    r2.fechar()
    console.log('PASS Melhoria: campo em branco na linha; PATCH /melhoria-equipe com o texto; vazio limpa; Esc desfaz; erro avisa sem perder o texto')
  }

  // ---------- 4) Excluir em massa
  {
    const w = mundo({ recusarIds: { r3: 'Linha travada pelo teste.' } })
    const r = await montar(w, Resumo, { departamentos: DEPTOS })
    const linhas = () => r.$$('[data-linha-resumo]')
    const contador = () => texto(r.$('[data-contador]'))
    // Caixinha em cada linha e no cabeçalho; à direita, Selecionar todos | lixeira | contador.
    assert.equal(linhas().every((tr) => tr.querySelector('[data-coluna="selecao"] input[data-selecionar]')), true)
    assert.ok(r.$('thead [data-coluna="selecao"] input[type="checkbox"]'))
    const barra = r.$('[data-barra-resumo] [data-selecao]')
    assert.deepEqual([...barra.querySelectorAll('[data-acao]')].map((b) => b.getAttribute('data-acao')), ['selecionar-todos', 'excluir-selecionados'])
    assert.match(texto(barra), /^Selecionar todos 3 linhas · 0 selecionadas$/)
    assert.equal(r.$('[data-acao="excluir-selecionados"]').disabled, true, 'sem marcadas, a lixeira desligada')
    // A caixinha só marca (não abre a linha).
    await r.clicar(linhas()[0].querySelector('input[data-selecionar]'))
    assert.equal(r.$$('[data-detalhe-resumo]').length, 0)
    assert.equal(contador(), '3 linhas · 1 selecionada ×')
    // Um só: "Excluir 1 linha do Resumo?" e [Cancelar] [Excluir 1]; Cancelar não manda nada.
    await r.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir 1 linha do Resumo?')
    assert.equal(texto(naJanela('[data-acao="confirmar-selecao"]')), 'Excluir 1')
    await r.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(w.lotes.length, 0, 'Cancelar não manda nada')
    await r.clicar('[data-acao="limpar-selecao"]')
    // Filtro na tela (Plataforma sem a Shopee): "Selecionar todos" marca SÓ as que aparecem.
    await r.clicar('[data-filtro-plataforma]')
    await r.clicar(document.querySelector('[data-menu-plataforma] input[data-plataforma="shopee"]'))
    await r.clicar('[data-filtro-plataforma]')
    assert.equal(linhas().length, 2)
    assert.equal(contador(), '2 linhas · 0 selecionadas')
    await r.clicar('[data-acao="selecionar-todos"]')
    assert.equal(contador(), '2 linhas · 2 selecionadas ×')
    assert.equal(r.$('thead [data-coluna="selecao"] input').checked, true, 'a caixinha do cabeçalho acompanha')
    // A caixinha do cabeçalho desmarca e marca as da tela também.
    await r.clicar('thead [data-coluna="selecao"] input')
    assert.equal(contador(), '2 linhas · 0 selecionadas')
    await r.clicar('thead [data-coluna="selecao"] input')
    assert.equal(contador(), '2 linhas · 2 selecionadas ×')
    // A janela: o título, o destaque amarelo, o texto, [Cancelar] [Excluir 2]; sem a lista e sem a frase da peça.
    await r.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir 2 linhas do Resumo?')
    const amarelo = naJanela('[data-aviso="gerente"]')
    assert.equal(texto(amarelo), 'Atenção: excluir pode afetar o trabalho do gerente.')
    assert.match(amarelo.className, /bg-amber-50/)
    assert.equal(texto(naJanela('[data-aviso="excluir-resumo"]')), 'Some o erro e a orientação escrita na Melhoria destas linhas. Se o erro continuar, o gerente aponta de novo na próxima rodada.')
    assert.equal(naJanela('[data-lista-selecao]'), null)
    assert.equal(naJanela('[data-texto="frase"]'), null)
    assert.deepEqual([...janela().querySelectorAll('button')].map(texto), ['Cancelar', 'Excluir 2'])
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false)
    // A ordem: título, destaque, texto, botões.
    const ordem = [...janela().querySelectorAll('[data-texto="titulo"], [data-aviso="gerente"], [data-aviso="excluir-resumo"], [data-acao="cancelar-selecao"]')]
      .map((x) => x.getAttribute('data-texto') || x.getAttribute('data-aviso') || x.getAttribute('data-acao'))
    assert.deepEqual(ordem, ['titulo', 'gerente', 'excluir-resumo', 'cancelar-selecao'])
    await r.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(w.lotes.length, 0, 'Cancelar não manda nada')
    // Excluir: SÓ os ids marcados (nunca filtro, tarefa, conta ou "tudo"), no POST certo.
    await r.clicar('[data-acao="excluir-selecionados"]')
    const lidasAntes = w.chamadas.length
    await r.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes, [{ ids: ['r1', 'r3'] }])
    const posts = w.chamadas.slice(lidasAntes).filter(([m]) => m === 'POST')
    assert.deepEqual(posts.map(([m, u]) => [m, u]), [['POST', '/api/pricing/resumo/excluir-varios']])
    assert.ok(!('so_conferir' in w.lotes[0]))
    // O resultado: a que saiu some da lista; a recusada fica marcada, com o motivo.
    assert.equal(janela(), null)
    assert.equal(texto(r.$('[data-texto="resultado"]')), '1 excluída; 1 recusada:')
    assert.match(texto(r.$('[data-lista-recusados]')), /Linha travada pelo teste\./)
    assert.deepEqual(linhas().map((tr) => texto(tr.querySelector('[data-coluna="resumo"]'))), ['Resumo de r3'])
    assert.equal(contador(), '1 linha · 1 selecionada ×')
    assert.ok(w.resumo.some((l) => l.id === 'r2'), 'a escondida pelo filtro não foi')
    // O Atualizar limpa a seleção.
    await r.clicar('[data-acao="atualizar-resumo"]')
    assert.equal(contador(), '1 linha · 0 selecionadas')
    r.fechar()
    // Sem ser administrador: caixinhas e lixeira desligadas ("Só administrador").
    const w2 = mundo({ admin: false })
    const r2 = await montar(w2, Resumo, { departamentos: DEPTOS })
    assert.ok(r2.$$('input[data-selecionar]').every((c) => c.disabled))
    assert.equal(r2.$('thead [data-coluna="selecao"] input').disabled, true)
    assert.equal(r2.$('[data-acao="excluir-selecionados"]').disabled, true)
    assert.equal(r2.$('[data-acao="excluir-selecionados"]').title, 'Só administrador')
    r2.fechar()
    console.log('PASS Excluir em massa: caixinhas; Selecionar todos só as da tela; a janela com os textos exatos; Cancelar não manda; Excluir manda só os ids marcados')
  }

  // ---------- 5) As outras áreas do Gerente: as mesmas peças (sem Plataforma, com caixinha, Erro e Melhoria)
  {
    const w = mundo()
    w.resumo = [linhaR('j1', '', '', 'processo\n1. conferir prazo', { plataforma: '', conta: '' })]
    const r = await montar(w, Resumo, { area: 'juridico', vazio: 'vazio' })
    assert.deepEqual([...r.$('thead tr').cells].map(texto), ['', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
    assert.equal(texto(r.$('[data-linha-resumo] [data-coluna="tarefa"]')), 'processo')
    assert.ok(r.$('[data-linha-resumo] input[data-campo="melhoria-equipe"]'))
    assert.equal(texto(r.$('[data-contador]')), '1 linha · 0 selecionadas')
    r.fechar()
    console.log('PASS outras áreas: as mesmas colunas novas (Jurídico)')
  }
  console.log('gerentes-m828: ok')
})().catch((e) => { console.error(e); process.exit(1) })
