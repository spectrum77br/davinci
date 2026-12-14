// Run from apps/web: node tests/pricing-tarefas-lote-m573.cjs
// M-573 (06/12/2026, pedido do dono, regra 18): Vendas › Tarefas inclui e exclui como Estoque ›
// Produtos, pela peça comum da M-550. Sem a coluna da lixeira; a caixinha na 1ª coluna (cabeçalho
// vazio, fora do Layout e do Excel); na barra, à esquerda, Buscar tarefa... | Centro de custo |
// Plataforma | Contas | Layout | Excel | + Incluir (branco, no lugar do "Adicionar Tarefa": a
// mesma linha nova) e, à direita, Selecionar todos | lixeira | "9 tarefas · 0 selecionadas" ×.
// A lixeira manda as marcadas para POST /api/pricing/tarefas/excluir-varios (sem "só conferir":
// o Excluir liga assim que a janela abre).
//
// Monta o components/PrecosTarefas.vue DE VERDADE num DOM do jsdom (com a peça de verdade e os
// menus de célula abrindo no clique), com um servidor dublê (nenhuma tarefa real, nada de rede):
// as 9 tarefas de hoje (os nomes de verdade; "desconto" duas vezes) e as linhas de teste do pedido
// (Plataforma Amazon, uma conta, Cobrança "Nenhuma", Informativo "Nenhum"). Os testes do pedido:
//  (a) abre com "9 tarefas · 0 selecionadas", sem Ações, sem "Adicionar Tarefa" e sem Atualizar;
//  (b) "+ Incluir": criar "TESTE lote A" e "TESTE lote B" → "11 tarefas";
//  (c) a Frequência de "TESTE lote A" muda na célula e grava na hora; a caixinha não abre edição;
//  (d) marcar as 2: "11 tarefas · 2 selecionadas"; × limpa;
//  (e) marcar as 2 (e a "frete", que fica à vista) e filtrar Plataforma = Shopee: a seleção limpa
//      ("7 tarefas · 0 selecionadas": a "Todas (9)" também tem Shopee); Selecionar todos "7 · 7";
//      × limpa; sem lixeira; tira o filtro;
//  (f) só as 2: a janela lista SÓ elas, com a pergunta e o aviso do Threema, Excluir ligado;
//      Cancelar não apaga; Excluir apaga só elas: "2 excluídas", "9 tarefas";
//  (g) a tela só fala com as rotas das Tarefas (nada de Threema, sino ou Resumo; o servidor tem os
//      testes de verdade em test_precos_tarefas_excluir_varios_m573.py);
//  (h) sem ser administrador: caixinhas, "+ Incluir" e lixeira desligados ("Só administrador");
//  (i) o Excel igual ao de hoje (sem a caixinha), marcando ou não.
// E a exclusão de várias: recusada segue marcada com o motivo, a rota inteira recusada (403) ou sem
// rede: todas seguem marcadas; 1.001 marcadas: a janela avisa e não chama o servidor; busca limpa.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/pricing/tarefas',
  virtualConsole: new VirtualConsole(), // o clique no <a> do Excel não navega (e não avisa)
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
globalThis.localStorage = window.localStorage
globalThis.confirm = () => {
  throw new Error('a tela não usa mais o confirm() do navegador')
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- os módulos
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// Os menus do reka-ui: abrem no clique do gatilho (ou pelo :open da tela), como no navegador.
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
// O Excel: as linhas que a tela manda ao gerador de verdade.
const planilhas = []
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === 'reka-ui') return reka
  if (nome.endsWith('.css')) return {}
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

// O mundo de cada montagem (a pessoa e o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useIsAdmin: () => Vue.computed(() => G.user.role === 'admin'),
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
const { comp: Tela, fonte } = componente('../components/PrecosTarefas.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')

// ---------------------------------------------------------------- o servidor dublê
const DEPTOS = [
  { slug: 'celular', nome: 'Celular', segmentId: 'seg-cel' },
  { slug: 'eletro', nome: 'Eletro', segmentId: 'seg-ele' },
  { slug: 'mala', nome: 'Mala', segmentId: 'seg-mal' },
]
const ROTULO = {
  aliexpress: 'AliExpress', amazon: 'Amazon', carrefour: 'Carrefour', magalu: 'Magalu', mercadolivre: 'ML',
  shein: 'Shein', shopee: 'Shopee', temu: 'Temu', tiktok: 'TikTok',
}
const NOVE = Object.keys(ROTULO)
const PLATAFORMAS_DO = { 'seg-cel': NOVE, 'seg-ele': ['amazon', 'mercadolivre', 'shopee', 'tiktok'], 'seg-mal': ['amazon', 'shopee'] }
const SLUG = { 'seg-cel': 'celular', 'seg-ele': 'eletro', 'seg-mal': 'mala' }
// Uma conta por plataforma em cada centro ("cel-amazon" = atlas da Amazon no Celular).
const CONTAS = Object.entries(PLATAFORMAS_DO).flatMap(([seg, ps]) =>
  ps.map((p) => ({ id: `${SLUG[seg].slice(0, 3)}-${p}`, nome: 'atlas', plataforma: p, equipe: '2', segment_id: seg })))
const USUARIOS = [{ id: 'u-harry', nome: 'harry potter' }, { id: 'u-isr', nome: 'israel' }]
const contasDe = (seg, ps) => CONTAS.filter((c) => c.segment_id === seg && ps.includes(c.plataforma))
function tarefa(id, seg, plataformas, texto, cobranca, o = {}) {
  return {
    id, segment_id: seg, segment_ids: [seg], plataformas, contas: contasDe(seg, plataformas), tarefa: texto,
    vezes_por_dia: 1, fim_de_semana: false, dia_da_semana: null,
    cobranca_tipo: cobranca, cobranca_usuario: cobranca === 'usuario' ? USUARIOS[0] : null,
    informativo_tipo: 'nenhum', informativo_usuario_id: null, informativo_usuario: null,
    ativo: true, criado_em: '2026-12-01T12:00:00Z', criado_por_nome: 'heisenberg', ultimo_disparo_em: null, ...o,
  }
}
// As 9 de hoje (os nomes e as plataformas de verdade; o texto, só o começo).
const HOJE = () => [
  tarefa('p-ads', 'seg-ele', ['amazon', 'mercadolivre', 'shopee', 'tiktok'], 'ads\n1. ativar de acordo com % estipulado', 'equipe'),
  tarefa('p-afi', 'seg-cel', ['mercadolivre', 'shopee', 'tiktok'], 'afiliados\n1. ativar de acordo com % estipulado', 'usuario'),
  tarefa('p-anu', 'seg-cel', [...NOVE], 'anuncio\n1. verificar qualidade do anuncio', 'usuario'),
  tarefa('p-ava', 'seg-cel', ['amazon', 'shein', 'shopee', 'tiktok'], 'avaliaçao 1. responder avaliaçao de 4 e 5 estrelas', 'usuario'),
  tarefa('p-cup', 'seg-cel', ['mercadolivre', 'shopee', 'tiktok'], 'cupom 1.fazer cupom de 10%, limitado a R$3,00', 'usuario'),
  tarefa('p-dam', 'seg-cel', ['amazon'], 'desconto 1.se o produto nao tiver oferta relampago', 'usuario'),
  tarefa('p-dml', 'seg-cel', ['mercadolivre'], 'desconto 1.se o produto nao tiver oferta relampago', 'usuario'),
  tarefa('p-fre', 'seg-cel', ['shopee'], 'frete\n1.shopee express habilitar', 'usuario'),
  tarefa('p-ofe', 'seg-cel', ['amazon', 'mercadolivre', 'shopee', 'tiktok'], 'oferta relampago 1.fazer oferta relampago diariamente', 'usuario'),
]
const IDS_HOJE = HOJE().map((t) => t.id)

// `extras`: tarefas de teste a mais (para o limite de 1.000). `quebrar`: ids cuja exclusão o
// servidor recusa; `rotaRecusa`: a rota inteira responde 403 (deixou de ser administrador) ou cai.
function mundo({ user, extras = 0, quebrar = [], rotaRecusa = null } = {}) {
  const w = {
    user,
    chamadas: [], // [método, url, corpo]
    lotes: [], // o corpo de cada POST da lixeira
    tarefas: [
      ...HOJE(),
      ...Array.from({ length: extras }, (_, i) => tarefa(`x${i + 1}`, 'seg-cel', ['amazon'], `TESTE extra ${i + 1}`, 'nenhuma')),
    ],
    quebrar: new Map(quebrar),
    rotaRecusa,
    novas: 0,
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    const admin = w.user.role === 'admin'
    if (url === '/api/pricing/tarefas' && metodo === 'GET') {
      if (w.listaCai) throw new Error('rede')
      return w.tarefas.map((t) => JSON.parse(JSON.stringify(t)))
    }
    const op = /^\/api\/pricing\/tarefas\/opcoes\?dept=(\w+)$/.exec(url)
    if (op && metodo === 'GET') {
      const seg = DEPTOS.find((d) => d.slug === op[1]).segmentId
      return {
        plataformas: PLATAFORMAS_DO[seg].map((valor) => ({ valor, rotulo: ROTULO[valor] })),
        contas: CONTAS.filter((c) => c.segment_id === seg),
        usuarios: admin ? USUARIOS : [],
        equipes: admin ? [{ equipe: 2, nomes: ['israel'] }] : [],
      }
    }
    if (url === '/api/pricing/tarefas' && metodo === 'POST') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const b = opts.body
      const seg = b.segment_ids[0]
      const t = tarefa(`nova-${++w.novas}`, seg, b.plataformas, b.tarefa, b.cobranca_tipo, {
        contas: CONTAS.filter((c) => b.conta_ids.includes(c.id)),
        vezes_por_dia: b.vezes_por_dia, fim_de_semana: b.fim_de_semana, dia_da_semana: b.dia_da_semana ?? null,
        informativo_tipo: b.informativo_tipo,
      })
      w.tarefas.push(t)
      return JSON.parse(JSON.stringify(t))
    }
    if (url === '/api/pricing/tarefas/excluir-varios' && metodo === 'POST') {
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
        if (!t) recusados.push({ id, nome: id, motivo: 'Tarefa não encontrada (já tinha saído).' })
        else if (w.quebrar.has(id)) recusados.push({ id, nome: t.tarefa, motivo: w.quebrar.get(id) })
        else {
          w.tarefas = w.tarefas.filter((x) => x.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    const umaTarefa = /^\/api\/pricing\/tarefas\/([^/]+)$/.exec(url)
    if (umaTarefa && metodo === 'PATCH') {
      if (!admin) throw recusa(403, { code: 'admin_only' })
      const t = w.tarefas.find((x) => x.id === umaTarefa[1])
      Object.assign(t, opts.body)
      return JSON.parse(JSON.stringify(t))
    }
    if (umaTarefa && metodo === 'DELETE') throw new Error('a tela não usa mais o DELETE de uma tarefa')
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
  planilhas.length = 0
  baixados.length = 0
  window.localStorage.clear()
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Tela, { departamentos: DEPTOS }) })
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
    no.value = valor
    no.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  // As linhas gravadas (a nova não tem caixinha). O nome é o 1º pedaço da célula Tarefa.
  const linhas = () => $$('tbody tr[data-linha-tarefa]').filter((tr) => tr.getAttribute('data-linha-tarefa') !== 'nova')
  const nomeDa = (tr) => texto(tr.querySelector('[data-coluna="tarefa"] [data-texto-tarefa] > div') || tr.querySelector('[data-coluna="tarefa"]'))
  const linha = (nome) => linhas().find((tr) => nomeDa(tr) === nome)
  const caixa = (nome) => linha(nome)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const marcadas = () => linhas().filter((tr) => tr.querySelector('input[data-selecionar]').checked).map(nomeDa)
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  // Um menu de célula da linha `tr` (abre pelo gatilho e escolhe a caixinha `sel`).
  const naCelula = async (tr, celula, sel) => {
    await clicar(tr.querySelector(`[data-celula="${celula}"]`))
    const menu = document.querySelector(`[data-menu-celula="${celula}"]`)
    assert.ok(menu, `o menu ${celula} abriu`)
    await clicar(menu.querySelector(sel))
  }
  // + Incluir → a linha nova → a linha de teste do pedido → ✓.
  const criar = async (nome) => {
    await clicar('[data-acao="incluir"]')
    const nova = () => $('tr[data-linha-tarefa="nova"]')
    assert.ok(nova(), 'a linha nova abriu no alto')
    await naCelula(nova(), 'departamento', '[data-centro="celular"]')
    await naCelula(nova(), 'plataformas', '[data-plataforma="amazon"]')
    await naCelula(nova(), 'contas', '[data-conta="cel-amazon"]')
    await naCelula(nova(), 'frequencia', '[data-vezes="1"]')
    await naCelula(nova(), 'cobranca', '[data-cobranca="nenhuma"]')
    await digitar(nova().querySelector('textarea[data-campo="nova-tarefa"]'), nome)
    const salvar = nova().querySelector('[data-coluna="tarefa"] [data-acao="salvar-tarefa"]')
    assert.equal(salvar.disabled, false, 'com tudo preenchido, o ✓ liga')
    await clicar(salvar)
    assert.equal(nova(), null, 'a linha nova fechou')
  }
  return {
    el, $, $$, clicar, digitar, linhas, linha, caixa, marcadas, contador, lixeira, naCelula, criar, nomeDa,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, nomes) => { for (const n of nomes) await t.clicar(t.caixa(n)) }
const listaDaJanela = () => [...naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto)

const ADMIN = { id: 'u-adm', role: 'admin' }
const LONDRES = { id: 'u-lon', role: 'user' }
const CABECALHO_EXCEL = ['Centro de custo', 'Plataforma', 'Conta', 'Tarefa', 'Frequência', 'Cobrança', 'Informativo']

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  const semComentarios = fonte.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '')
  assert.doesNotMatch(semComentarios, /Adicionar Tarefa|data-acao="excluir-tarefa"|data-coluna="lixeira"|Trash2|confirm\(|method: 'DELETE'/,
    'a lixeira de cada linha, a coluna e o "Adicionar Tarefa" saíram')
  assert.doesNotMatch(semComentarios, /bling/i, 'nenhum texto cita o Bling')
  assert.match(fonte, /<SelecaoLoteCaixa v-if="!l\.nova && tarefaPorId\(l\.id\)" :selecao="selecao" :item="tarefaPorId\(l\.id\)" \/>/)
  assert.match(fonte, /url: '\/api\/pricing\/tarefas\/excluir-varios'/)

  // (a) abre com "9 tarefas · 0 selecionadas", sem Ações, sem "Adicionar Tarefa" e sem Atualizar.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.equal(t.contador(), '9 tarefas · 0 selecionadas')
    assert.equal(t.linhas().length, 9)
    const tudo = texto(t.el)
    for (const fora of ['Ações', 'Adicionar Tarefa', 'Atualizar', 'tarefa(s)']) assert.ok(!tudo.includes(fora), `sem "${fora}"`)
    // A barra, à esquerda: Buscar | Centro de custo | Plataforma | Contas | Layout | Excel | + Incluir;
    // à direita, a peça.
    const barra = t.$('[data-barra-tarefas]')
    const filhos = [...barra.children].map((c) => {
      if (c.querySelector('[data-campo="busca-tarefas"]')) return 'busca'
      if (c.matches('[data-selecao]')) return 'peça'
      return texto(c)
    })
    assert.deepEqual(filhos, ['busca', 'Centro de custo', 'Plataforma', 'Contas', 'Layout', 'Excel', 'Incluir', 'peça'])
    assert.equal(t.$('[data-campo="busca-tarefas"]').placeholder, 'Buscar tarefa...')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', '"+ Incluir" branco, no tamanho da barra')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(incluir.disabled, false)
    const peca = t.$('[data-selecao]')
    assert.match(peca.className, /\bml-auto\b/, 'a peça à direita')
    assert.equal(texto(peca.querySelector('label')), 'Selecionar todos')
    assert.ok(t.lixeira().querySelector('[data-icone="Trash2"]'), 'a lixeira')
    assert.equal(t.lixeira().disabled, true, 'sem marcadas, a lixeira fica desligada')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'o × só com marcadas')
    // A 1ª coluna é a da caixinha, sem título; as outras, as de hoje (sem a lixeira no fim).
    const ths = t.$$('thead th')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção')
    assert.equal(texto(ths[0]), '')
    assert.deepEqual(ths.slice(1).map(texto), ['Centro de custo', 'Plataforma', 'Conta', 'Tarefa', 'Frequência', 'Observação'])
    for (const tr of t.linhas()) {
      assert.equal(tr.children[0].getAttribute('data-coluna'), 'selecao')
      assert.ok(tr.children[0].querySelector('input[type="checkbox"][data-selecionar]'), 'caixinha em cada linha')
      assert.equal(tr.children.length, 7, 'sem a coluna da lixeira')
    }
    // A caixinha fica fora do Layout.
    await t.clicar('[data-acao="layout-tarefas"]')
    assert.deepEqual([...t.$('[data-menu-layout-tarefas]').querySelectorAll('[data-ordem-item]')].map((x) => x.getAttribute('data-ordem-item')),
      ['departamento', 'plataforma', 'conta', 'tarefa', 'frequencia', 'cobranca'], 'M-721: a Plataforma também está no Layout')
    // Os nomes de hoje: "desconto" duas vezes (Amazon e ML).
    assert.equal(t.linhas().filter((tr) => t.nomeDa(tr) === 'desconto').length, 2)
    t.fechar()
  }

  // (b) "+ Incluir": TESTE lote A e B → "11 tarefas". (c) a Frequência grava na hora; a caixinha
  // não abre edição. (d) marcar as 2 e o ×. (f) a lixeira com só as duas.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.criar('TESTE lote A')
    await t.criar('TESTE lote B')
    const posts = w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/pricing/tarefas').map(([, , b]) => b)
    assert.deepEqual(posts, ['TESTE lote A', 'TESTE lote B'].map((nome) => ({
      segment_ids: ['seg-cel'], plataformas: ['amazon'], conta_ids: ['cel-amazon'], tarefa: nome, vezes_por_dia: 1,
      fim_de_semana: false, cobranca_tipo: 'nenhuma', informativo_tipo: 'nenhum', dia_da_semana: null,
    })), 'a linha de teste do pedido: Amazon, uma conta, Cobrança "Nenhuma", Informativo "Nenhum"')
    assert.equal(t.contador(), '11 tarefas · 0 selecionadas', '(b) 11 tarefas')
    const obs = t.linha('TESTE lote A').querySelector('[data-coluna="cobranca"]')
    assert.equal(texto(obs.querySelector('[data-observacao="cobranca"]')), 'Cobrança: —')
    assert.equal(texto(obs.querySelector('[data-observacao="informativo"]')), 'Informativo: —')

    // (c) a Frequência na célula grava na hora.
    w.chamadas.length = 0
    await t.naCelula(t.linha('TESTE lote A'), 'frequencia', '[data-vezes="2"]')
    assert.deepEqual(w.chamadas, [['PATCH', '/api/pricing/tarefas/nova-1', { vezes_por_dia: 2, dia_da_semana: null }]])
    assert.equal(texto(t.linha('TESTE lote A').querySelector('[data-celula="frequencia"]')), '2x ao dia')
    await t.clicar(t.linha('TESTE lote A').querySelector('[data-celula="frequencia"]')) // fecha o menu
    assert.equal(document.querySelector('[data-menu-celula]'), null, 'o menu fechou')
    // A célula da Tarefa abre a edição, como hoje (Esc desiste).
    await t.clicar(t.linha('TESTE lote A').querySelector('[data-coluna="tarefa"]'))
    const edicao = t.$('textarea[data-campo="tarefa"]')
    assert.ok(edicao, 'a célula da Tarefa abre a caixa de editar')
    edicao.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await esperar()
    assert.equal(t.$('textarea[data-campo="tarefa"]'), null)
    // A caixinha só marca: não abre a caixa nem menu, e não grava.
    w.chamadas.length = 0
    await t.clicar(t.caixa('TESTE lote A'))
    assert.equal(t.$('textarea[data-campo="tarefa"]'), null, 'a caixinha não abre a edição')
    assert.equal(document.querySelector('[data-menu-celula]'), null, 'nem um menu')
    assert.deepEqual(w.chamadas, [], 'nem grava')
    assert.equal(t.contador(), '11 tarefas · 1 selecionada', 'singular: "1 selecionada"')
    await t.clicar(t.caixa('TESTE lote A'))
    assert.equal(t.contador(), '11 tarefas · 0 selecionadas')

    // (d) marcar as 2: "11 tarefas · 2 selecionadas"; × limpa.
    await marcar(t, ['TESTE lote A', 'TESTE lote B'])
    assert.equal(t.contador(), '11 tarefas · 2 selecionadas')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '11 tarefas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])

    // (f) só as 2: a janela lista SÓ elas, com a pergunta e o aviso do Threema; Excluir ligado.
    await marcar(t, ['TESTE lote A', 'TESTE lote B'])
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 2 tarefas marcadas?')
    assert.deepEqual(listaDaJanela(), ['TESTE lote A · Celular · Amazon', 'TESTE lote B · Celular · Amazon'], 'nome · Centro de custo · Plataforma')
    assert.equal(texto(naJanela('[data-aviso="threema"]')), 'A cobrança e o informativo pelo Threema destas tarefas param de sair.')
    const excluir = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(excluir), 'Excluir')
    assert.equal(excluir.disabled, false, 'sem detalhe do servidor, o Excluir liga logo')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null)
    assert.equal(w.lotes.length, 0, 'abrir a janela não chama o servidor')
    // Cancelar não apaga.
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(w.lotes.length, 0, 'Cancelar não apaga')
    assert.equal(t.contador(), '11 tarefas · 2 selecionadas', 'e as duas seguem marcadas')
    // Excluir apaga só elas: "2 excluídas", "9 tarefas".
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes, [{ ids: ['nova-1', 'nova-2'], confirmados: [], vistos: {} }], 'só as duas marcadas e listadas')
    assert.equal(janela(), null, 'a janela fechou')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.contador(), '9 tarefas · 0 selecionadas')
    assert.equal(t.linha('TESTE lote A'), undefined)
    assert.deepEqual(w.tarefas.map((x) => x.id), IDS_HOJE, 'as 9 de hoje ficaram')

    // (g) a tela só falou com as rotas das Tarefas: nada de Resumo, Threema ou sino; sem DELETE.
    for (const [m, u] of w.chamadas) assert.match(`${m} ${u}`, /^(GET|POST|PATCH) \/api\/pricing\/tarefas(\/|\?|$)/)
    assert.ok(!w.chamadas.some(([m]) => m === 'DELETE'), 'nenhum DELETE de uma tarefa')
    t.fechar()
  }

  // Uma só: a pergunta da lixeira de hoje (o mesmo texto). Os nomes repetidos com o centro e a
  // plataforma. Nada é excluído (Cancelar).
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const [dAmazon, dMl] = t.linhas().filter((tr) => t.nomeDa(tr) === 'desconto')
    await t.clicar(dAmazon.querySelector('input[data-selecionar]'))
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir tarefa "desconto 1.se o produto nao tiver oferta relampago"?')
    assert.deepEqual(listaDaJanela(), ['desconto · Celular · Amazon'])
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar(dMl.querySelector('input[data-selecionar]'))
    await t.clicar(t.lixeira())
    assert.deepEqual(listaDaJanela(), ['desconto · Celular · Amazon', 'desconto · Celular · ML'], 'os dois "desconto", cada um com a plataforma')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    // A "Todas (N)" do Celular e a do Eletro: como a célula mostra.
    await t.clicar('[data-acao="limpar-selecao"]')
    await marcar(t, ['anuncio', 'ads'])
    await t.clicar(t.lixeira())
    assert.deepEqual(listaDaJanela(), ['anuncio · Celular · Todas (9)', 'ads · Eletro · Todas (4)'])
    // M-828 (13/12/2026): a célula mostra os 4 símbolos (o nome de cada um no title); o texto dela é o do
    // leitor de tela (sr-only), o mesmo de antes.
    assert.equal(texto(t.linha('ads').querySelector('[data-celula="plataformas"]')), 'Todas (4)', 'como a célula mostra')
    assert.deepEqual([...t.linha('ads').querySelectorAll('[data-celula="plataformas"] [data-simbolo-plataforma]')].map((x) => x.title), ['Amazon', 'ML', 'Shopee', 'TikTok'])
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(w.lotes.length, 0, 'nenhuma tarefa de verdade foi excluída')
    t.fechar()
  }

  // (e) marcar as 2 de teste e filtrar Plataforma = Shopee: a seleção limpa; Selecionar todos só
  // para conferir; × logo depois (sem lixeira); tirar o filtro.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.criar('TESTE lote A')
    await t.criar('TESTE lote B')
    await marcar(t, ['TESTE lote A', 'TESTE lote B'])
    assert.equal(t.contador(), '11 tarefas · 2 selecionadas')
    // E a "frete" (Shopee), que continua à vista com o filtro: o filtro limpa também ela.
    await marcar(t, ['frete'])
    assert.equal(t.contador(), '11 tarefas · 3 selecionadas')
    await t.clicar('[data-filtro-plataforma]')
    const menu = t.$('[data-menu-plataforma]')
    await t.clicar([...menu.querySelectorAll('button')].find((b) => texto(b) === 'Limpar'))
    await t.clicar([...menu.querySelectorAll('label')].find((l) => texto(l) === 'Shopee').querySelector('input'))
    // As que têm Shopee: afiliados, anuncio ("Todas (9)"), avaliaçao, cupom, frete, oferta e ads.
    assert.equal(t.linhas().length, 7)
    assert.equal(t.contador(), '7 tarefas · 0 selecionadas', 'o filtro limpa a seleção')
    assert.ok(t.linha('frete'), 'a frete continua à vista')
    assert.deepEqual(t.marcadas(), [], 'e desmarcada')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '7 tarefas · 7 selecionadas')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '7 tarefas · 0 selecionadas')
    assert.equal(w.lotes.length, 0, 'a lixeira não foi clicada')
    await t.clicar([...menu.querySelectorAll('button')].find((b) => texto(b) === 'Marcar todas'))
    assert.equal(t.contador(), '11 tarefas · 0 selecionadas', 'sem o filtro, as 11')
    // A busca também limpa (nunca vai ao servidor tarefa escondida).
    await marcar(t, ['TESTE lote A'])
    await t.digitar(t.$('[data-campo="busca-tarefas"]'), 'TESTE')
    assert.equal(t.contador(), '2 tarefas · 0 selecionadas')
    await t.digitar(t.$('[data-campo="busca-tarefas"]'), '')
    t.fechar()
  }

  // Recusada pelo servidor: segue marcada, com o motivo; as outras saem.
  {
    const w = mundo({ user: ADMIN, extras: 3, quebrar: [['x2', 'Não deu para concluir agora. Tente de novo.']] })
    const t = await montar(w)
    await marcar(t, ['TESTE extra 1', 'TESTE extra 2', 'TESTE extra 3'])
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas; 1 recusada:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), ['TESTE extra 2 · Celular · Amazon: Não deu para concluir agora. Tente de novo.'])
    assert.deepEqual(t.marcadas(), ['TESTE extra 2'], 'a recusada segue marcada')
    assert.equal(t.contador(), '10 tarefas · 1 selecionada')
    t.fechar()
  }

  // A rota inteira recusada (deixou de ser administrador) ou sem rede: todas seguem marcadas.
  for (const rotaRecusa of [403, 'rede']) {
    const w = mundo({ user: ADMIN, extras: 2, rotaRecusa })
    const t = await montar(w)
    await marcar(t, ['TESTE extra 1', 'TESTE extra 2'])
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    const motivo = rotaRecusa === 403 ? 'Só administrador.' : 'Não deu para concluir agora. Tente de novo.'
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [
      `TESTE extra 1 · Celular · Amazon: ${motivo}`, `TESTE extra 2 · Celular · Amazon: ${motivo}`,
    ])
    assert.deepEqual(t.marcadas(), ['TESTE extra 1', 'TESTE extra 2'], `${rotaRecusa}: todas seguem marcadas`)
    assert.equal(w.tarefas.length, 11)
    t.fechar()
  }

  // 1.001 marcadas: a janela avisa e o Excluir não liga; nada vai ao servidor.
  {
    const w = mundo({ user: ADMIN, extras: 992 })
    const t = await montar(w)
    assert.equal(t.contador(), '1.001 tarefas · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 tarefas · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(w.lotes.length, 0, 'nada vai ao servidor')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  // A releitura depois do Excluir cai (rede): as excluídas saem da tela assim mesmo (como a lixeira
  // de hoje tirava a linha na hora), a recusada fica, marcada.
  {
    const w = mundo({ user: ADMIN, extras: 3, quebrar: [['x2', 'Não deu para concluir agora. Tente de novo.']] })
    const t = await montar(w)
    await marcar(t, ['TESTE extra 1', 'TESTE extra 2', 'TESTE extra 3'])
    w.listaCai = true
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas; 1 recusada:')
    assert.equal(t.linha('TESTE extra 1'), undefined, 'a excluída saiu da tela sem a releitura')
    assert.equal(t.linha('TESTE extra 3'), undefined)
    assert.deepEqual(t.marcadas(), ['TESTE extra 2'], 'a recusada segue na tela, marcada')
    assert.equal(t.contador(), '10 tarefas · 1 selecionada')
    t.fechar()
  }

  // "+ Incluir" não limpa a seleção (só a busca e os filtros limpam): sem filtro que esconda a
  // nova, a marcada continua marcada.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await marcar(t, ['frete'])
    await t.criar('TESTE lote C')
    assert.equal(t.contador(), '10 tarefas · 1 selecionada')
    assert.deepEqual(t.marcadas(), ['frete'])
    // Com o filtro escondendo a Amazon, a nova (Amazon) volta a marcar o filtro e aparece, como hoje.
    await t.clicar('[data-filtro-plataforma]')
    const menu = t.$('[data-menu-plataforma]')
    await t.clicar([...menu.querySelectorAll('label')].find((l) => texto(l) === 'Amazon').querySelector('input'))
    assert.equal(t.linha('TESTE lote C'), undefined, 'o filtro esconde a Amazon')
    assert.deepEqual(t.marcadas(), [], 'e limpa a seleção')
    await t.clicar('[data-filtro-plataforma]')
    await t.criar('TESTE lote D')
    assert.ok(t.linha('TESTE lote D'), 'a nova aparece')
    assert.ok(t.linha('TESTE lote C'), 'o filtro da Amazon voltou')
    assert.equal(w.lotes.length, 0)
    t.fechar()
  }

  // (h) sem ser administrador: caixinhas, "+ Incluir" e lixeira desligados ("Só administrador").
  {
    const w = mundo({ user: LONDRES })
    const t = await montar(w)
    assert.equal(t.contador(), '9 tarefas · 0 selecionadas')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.disabled, true)
    assert.equal(incluir.title, 'Só administrador')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Só administrador')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    for (const tr of t.linhas()) {
      const c = tr.querySelector('input[data-selecionar]')
      assert.equal(c.disabled, true, 'caixinha desligada')
      assert.equal(c.parentElement.title, 'Só administrador')
    }
    // Nem pelo clique: nada marca, nada abre.
    await t.clicar(t.linhas()[0].querySelector('input[data-selecionar]'))
    assert.equal(t.contador(), '9 tarefas · 0 selecionadas')
    await t.clicar(incluir)
    assert.equal(t.$('tr[data-linha-tarefa="nova"]'), null)
    assert.equal(t.$('[data-celula]'), null, 'sem menus de edição (só leitura, como hoje)')
    assert.ok(!w.chamadas.some(([m]) => m !== 'GET'), 'nada além de ler')
    t.fechar()
  }

  // (i) o Excel igual ao de hoje (sem a caixinha), marcando ou não.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar('[data-acao="excel-tarefas"]')
    await marcar(t, ['desconto'])
    await t.clicar('[data-acao="excel-tarefas"]')
    assert.equal(planilhas.length, 2)
    const [antes, depois] = planilhas
    assert.equal(antes.aba, 'Tarefas')
    assert.deepEqual(antes.linhas[0], CABECALHO_EXCEL, 'as colunas de hoje, sem a caixinha')
    assert.equal(antes.linhas.length, 10, 'o cabeçalho e as 9')
    assert.deepEqual(antes.linhas.find((l) => l[3].startsWith('anuncio')).slice(0, 3), ['Celular', 'Todas (9)', 'Todas (9)'])
    assert.deepEqual(depois.linhas, antes.linhas, 'marcar não muda o Excel')
    assert.match(baixados[0], /^tarefas-\d{4}-\d{2}-\d{2}\.xlsx$/)
    t.fechar()
  }

  console.log('pricing-tarefas-lote-m573: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
