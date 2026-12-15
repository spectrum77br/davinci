// Run from apps/web: node tests/gerentes-so-admin-m823.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — o Gerente INTEIRO (Tarefas, Resumo e a sub-aba nova
// Chamados) em todas as telas; quem não é administrador não vê a aba Gerente (nem com as permissões e caixinhas de
// antes) e a tela abre na 1ª aba que ele vê. O que estas travas protegem:
//  - lib/gerentes.ts: ninguém além do administrador vê área nenhuma (as de REGRAS_GERENTE e a Vendas), com qualquer
//    permissão de antes (o ERP, a Movimentação com a caixinha estoque_gerente, a Pedidos, a Conciliação, os Criativos,
//    o Atendimento, a Importação, a Vendas com a caixinha tabela_precos_tarefas); o mapa das origens da sub-aba
//    Chamados (ORIGENS_DO_GERENTE), sem a Compras e a Valuation; o "+ Abrir chamado" da Pedidos sem o Melhor Envio;
//  - components/GerenteArea.vue montado de verdade (jsdom): Tarefas | Resumo | Chamados para o administrador; o
//    clique em Chamados monta o ChamadosPainel (dublê) com as origens da área, modo 'gerente' e as origens do
//    "+ Abrir chamado"; ?aba=chamados abre direto; a Compras e a Valuation sem Chamados; quem não é administrador:
//    "Sem acesso ao Gerente." e nada montado;
//  - composables/useCan.ts: as caixinhas estoque_gerente e tabela_precos_tarefas saíram do cadastro de grupos
//    (RESOURCE_GROUPS), com o rótulo dizendo que saíram;
//  - o Gerente do ERP (apps/api/app/erp_local/static/gerente.js): no nível restrito (quem não é administrador) o
//    Gerente do Estoque e o da Pedidos não aparecem, nem pela mensagem do sino nem pelo ?gerente= da 1ª carga; no
//    completo (o administrador liberado, dentro do DaVinci), aparecem e abrem na sub-aba Chamados.
// As telas (a 1ª aba de quem não é administrador) estão nos testes de cada uma: Atendimento → Caixa
// (atendimento-email-lojas.cjs), Vendas › /pricing → /pricing/tabela (pricing-faturamento.cjs; as sub-abas em
// pricing-tarefas-subaba.cjs), Compras → o departamento, mesmo com ?cat=gerente (importacao-gerente-m803.cjs),
// Conciliação → Extrato (conciliacao-gerente-m723.cjs), Marketing → Criativos (marketing-gerente-m722.cjs), Pedidos e
// Estoque do ERP (erp-pedidos-gerente-m724.cjs, gerentes-m718.cjs, portal-estoque-1112.cjs) e o Jurídico
// (juridico-gerente-m825.cjs). Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/',
  pretendToBeVisual: true,
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const carregar = (rel) => {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, (n) => (n === 'vue' ? Vue : require(n)))
  return mod.exports
}
const G = carregar('../lib/gerentes.ts')

const v = { view: true, edit: true, delete: true }
const ADMIN = { role: 'admin', permissions: {} }
// Quem via o Gerente (ou parte dele) antes da M-823, com o /me como a API o monta.
const ANTES = {
  'o ERP inteiro (erp no /me)': { role: 'user', permissions: { controle_estoque: v }, erp: true },
  'a Movimentação com a caixinha "Estoque — aba Gerente"': { role: 'user', permissions: { controle_estoque: v, estoque_gerente: v }, erp_movimentacao: true },
  'a Produtos com a caixinha': { role: 'user', permissions: { estoque_produtos: v, estoque_gerente: v }, erp_produtos: true },
  'a Pedidos de consulta': { role: 'user', permissions: { erp_pedidos: v }, erp_pedidos: true },
  'a Conciliação': { role: 'user', permissions: { conciliacao: v } },
  'os Criativos': { role: 'user', permissions: { marketing_criativos: v, marketing: v } },
  'o Atendimento': { role: 'user', permissions: { atendimento: v } },
  'a Importação (Compras)': { role: 'user', permissions: { importacao: v } },
  'a Vendas com a caixinha "Vendas — Tarefas"': { role: 'user', permissions: { tabela_precos: v, tabela_precos_tarefas: v } },
  'a Contas e a Valuation': { role: 'user', permissions: { financeiro_contas: v, financeiro_valuation: v } },
  'a denúncia (Jurídico)': { role: 'user', permissions: { denuncia: v } },
  'outro papel (operator)': { role: 'operator', permissions: { controle_estoque: v, estoque_gerente: v, tabela_precos_tarefas: v } },
  'sem papel': { permissions: { estoque_gerente: v, tabela_precos_tarefas: v } },
}

// ═══════════════════════════════════════════════ lib/gerentes.ts
const AREAS = Object.keys(G.REGRAS_GERENTE)
// M-830 (13/12/2026): + a Chamados (só o administrador, como as outras).
assert.deepEqual(AREAS, ['estoque', 'pedidos', 'conciliacao', 'marketing', 'atendimento', 'contas', 'valuation', 'compras', 'juridico', 'chamados'])
const TODAS = [...AREAS, 'vendas']
for (const [quem, p] of Object.entries(ANTES)) {
  for (const area of TODAS) {
    assert.equal(G.podeVerTarefas(p, area), false, `${quem}: sem as Tarefas da área ${area}`)
    assert.equal(G.podeVerResumo(p, area), false, `${quem}: sem o Resumo da área ${area}`)
    assert.equal(G.podeVerGerente(p, area), false, `${quem}: sem o Gerente da área ${area}`)
  }
}
// Todas as permissões juntas (e todas as caixinhas de antes) também não.
const tudo = Object.assign({}, ...Object.values(ANTES).map((p) => p.permissions))
assert.equal(G.podeVerGerente({ role: 'user', permissions: tudo, erp: true, erp_movimentacao: true, erp_pedidos: true }, 'estoque'), false)
for (const area of TODAS) {
  assert.equal(G.podeVerTarefas(ADMIN, area), true, `admin: as Tarefas da área ${area}`)
  assert.equal(G.podeVerResumo(ADMIN, area), true, `admin: o Resumo da área ${area}`)
  assert.equal(G.podeVerGerente(ADMIN, area), true)
  // O administrador vê sem permissão nenhuma (permissions vazio ou ausente).
  assert.equal(G.podeVerGerente({ role: 'admin' }, area), true)
  for (const p of [null, undefined, {}]) assert.equal(G.podeVerGerente(p, area), false, `${JSON.stringify(p)}: nada`)
}
// As regras por área de antes saíram (as telas não as importam mais).
for (const nome of ['GERENTE_DO_ESTOQUE', 'veOGerenteDoEstoque', 'veOsPedidos', 'veAConciliacao', 'veAMarketing', 'veOAtendimento', 'veACompras']) {
  assert.equal(G[nome], undefined, `${nome} saiu`)
}
// O mapa das origens da sub-aba Chamados: sem a Compras e a Valuation.
assert.deepEqual(JSON.parse(JSON.stringify(G.ORIGENS_DO_GERENTE)), {
  pedidos: ['logistica', 'melhor_envio', 'devolucao'],
  atendimento: ['atendimento'],
  conciliacao: ['conciliacao'],
  contas: ['contas'],
  estoque: ['estoque'],
  marketing: ['marketing'],
  vendas: ['margem', 'vendas'],
  juridico: ['juridico'],
})
for (const area of TODAS) {
  // M-830 (13/12/2026): a Chamados também sem a sub-aba Chamados (a própria tela já é a Chamados).
  const comChamados = !['compras', 'valuation', 'chamados'].includes(area)
  assert.equal(G.temChamados(area), comChamados, `${area}: ${comChamados ? 'com' : 'sem'} a sub-aba Chamados`)
  assert.deepEqual(G.origensDoGerente(area), comChamados ? [...G.ORIGENS_DO_GERENTE[area]] : [])
  // O "+ Abrir chamado": as mesmas origens, menos o Melhor Envio (só a sincronização o grava).
  assert.deepEqual(G.origensParaAbrir(area), G.origensDoGerente(area).filter((o) => o !== 'melhor_envio'))
}
assert.deepEqual(G.origensParaAbrir('pedidos'), ['logistica', 'devolucao'])
assert.deepEqual(G.origensDoGerente('juridico'), ['juridico'])
assert.deepEqual(G.origensParaAbrir('juridico'), ['juridico'])
assert.deepEqual(G.origensDoGerente('xyz'), [])
// Quem usa a lista não mexe no mapa.
const copia = G.origensDoGerente('pedidos')
copia.push('outra')
assert.deepEqual(G.origensDoGerente('pedidos'), ['logistica', 'melhor_envio', 'devolucao'])
console.log('PASS lib/gerentes: só o administrador, em todas as áreas; o mapa das origens dos Chamados')

// ═══════════════════════════════════════════════ composables/useCan.ts
{
  const CAN = carregar('../composables/useCan.ts')
  const fonte = ler('../composables/useCan.ts')
  const SAIRAM = {
    estoque_gerente: 'Estoque — aba Gerente (saiu em 13/12/2026: o Gerente é só do administrador; não abre mais nada)',
    tabela_precos_tarefas: 'Vendas — Tarefas (saiu em 13/12/2026: o Gerente é só do administrador; não abre mais nada)',
  }
  for (const [chave, rotulo] of Object.entries(SAIRAM)) {
    assert.ok(!CAN.RESOURCE_GROUPS.some((g) => g.resources.includes(chave)), `${chave}: fora do cadastro de grupos`)
    assert.ok(!CAN.RESOURCES.includes(chave), `${chave}: fora da lista de telas`)
    assert.equal(CAN.RESOURCE_LABELS[chave], rotulo, `${chave}: o rótulo diz que saiu`)
    // O tipo fica (o que está gravado nos grupos e nas pessoas continua valendo como dado).
    assert.match(fonte, new RegExp(`\\| '${chave}'\\n`), `${chave}: a chave continua no tipo`)
  }
  // As vizinhas continuam no cadastro.
  for (const fica of ['controle_estoque', 'estoque_produtos', 'tabela_precos', 'tabela_precos_contas', 'erp_pedidos', 'marketing_criativos']) {
    assert.ok(CAN.RESOURCES.includes(fica), fica)
  }
  console.log('PASS useCan: estoque_gerente e tabela_precos_tarefas fora do cadastro de grupos, com o rótulo')
}

// ═══════════════════════════════════════════════ components/GerenteArea.vue (jsdom)
const esperar = async () => {
  for (let i = 0; i < 6; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
let usuario = null
const GerenteArea = (() => {
  const rel = '../components/GerenteArea.vue'
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [])
  const s = compileScript(descriptor, { id: 'gerente-area', inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', 'useAuthStore', 'useCentrosDasTarefas', transpile(s.content))(
    (n) => (n === 'vue' ? Vue : n === '~/lib/gerentes' ? G : require(n)), mod, mod.exports,
    () => ({ user: usuario }), () => Vue.ref([]),
  )
  return mod.exports.default
})()
const montados = []
const dubleLista = (qual) => ({
  props: ['area', 'departamentos', 'vazio'],
  setup: (p) => { montados.push(qual); return () => Vue.h('div', { 'data-stub': qual, 'data-area': p.area }) },
})
// O ChamadosPainel dublê: as props que a sub-aba manda.
const ChamadosDuble = {
  props: ['origens', 'modo', 'origensAbrir'],
  setup: (p) => {
    montados.push('chamados')
    return () => Vue.h('div', { 'data-stub': 'chamados', 'data-props': JSON.stringify({ origens: p.origens, modo: p.modo, origensAbrir: p.origensAbrir }) })
  },
}
async function montar(pessoa, props) {
  usuario = pessoa
  montados.length = 0
  const emitidos = []
  const aba = Vue.ref(props.aba)
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({
    render: () => Vue.h(GerenteArea, { area: props.area, aba: aba.value, 'onUpdate:aba': (x) => emitidos.push(x) }),
  })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('PrecosTarefas', dubleLista('tarefas'))
  app.component('PrecosResumo', dubleLista('resumo'))
  app.component('ChamadosPainel', ChamadosDuble)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  return {
    el, $, emitidos, aba,
    subabas: () => [...el.querySelectorAll('[data-subabas-gerente] button')].map((b) => texto(b) + (b.classList.contains('aba-ativa') ? '*' : '')),
    stub: () => $('[data-stub]')?.dataset.stub ?? null,
    props: () => JSON.parse($('[data-stub="chamados"]')?.dataset.props ?? 'null'),
    clicar: async (s) => { const no = $(s); assert.ok(no, `achou ${s}`); no.click(); await esperar() },
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // O administrador na Pedidos: Tarefas | Resumo | Chamados, abre nas Tarefas.
  let t = await montar(ADMIN, { area: 'pedidos' })
  assert.deepEqual(t.subabas(), ['Tarefas*', 'Resumo', 'Chamados'])
  assert.equal(t.stub(), 'tarefas')
  assert.deepEqual(montados, ['tarefas'], 'os Chamados só montam quando abertos')
  // O clique em Chamados: o ChamadosPainel com as origens da Pedidos, modo 'gerente' e o "+ Abrir chamado" sem o
  // Melhor Envio; a sub-aba volta para quem usa (v-model:aba, o endereço).
  await t.clicar('[data-subaba-chamados]')
  assert.deepEqual(t.subabas(), ['Tarefas', 'Resumo', 'Chamados*'])
  assert.equal(t.stub(), 'chamados')
  assert.deepEqual(t.props(), { origens: ['logistica', 'melhor_envio', 'devolucao'], modo: 'gerente', origensAbrir: ['logistica', 'devolucao'] })
  assert.ok(t.$('[data-stub="chamados"]').hasAttribute('data-gerente-chamados'), 'a marca do lugar dos Chamados')
  assert.deepEqual(t.emitidos, ['chamados'])
  // E de volta ao Resumo e às Tarefas.
  await t.clicar('[data-subaba-resumo]')
  assert.deepEqual(t.subabas(), ['Tarefas', 'Resumo*', 'Chamados'])
  assert.equal(t.stub(), 'resumo')
  await t.clicar('[data-subaba-tarefas]')
  assert.equal(t.stub(), 'tarefas')
  assert.deepEqual(t.emitidos, ['chamados', 'resumo', 'tarefas'])
  // O endereço mudando com a tela aberta (o link do sino): a sub-aba acompanha.
  t.aba.value = 'chamados'
  await esperar()
  assert.deepEqual(t.subabas(), ['Tarefas', 'Resumo', 'Chamados*'])
  assert.equal(t.stub(), 'chamados')
  t.fechar()

  // ?aba=chamados abre direto (sem devolver a mesma sub-aba); valor estranho abre nas Tarefas.
  t = await montar(ADMIN, { area: 'pedidos', aba: 'chamados' })
  assert.deepEqual(t.subabas(), ['Tarefas', 'Resumo', 'Chamados*'])
  assert.deepEqual(t.props().origensAbrir, ['logistica', 'devolucao'])
  assert.deepEqual(t.emitidos, [])
  assert.deepEqual(montados, ['chamados'])
  t.fechar()
  t = await montar(ADMIN, { area: 'pedidos', aba: 'xyz' })
  assert.deepEqual(t.subabas(), ['Tarefas*', 'Resumo', 'Chamados'])
  t.fechar()

  // Cada área do administrador com ?aba=chamados: a sub-aba com as origens dela; a Compras e a Valuation sem
  // Chamados (abrem nas Tarefas, sem o botão).
  for (const area of AREAS) {
    t = await montar(ADMIN, { area, aba: 'chamados' })
    assert.equal(t.$('[data-gerente]').dataset.area, area)
    if (G.temChamados(area)) {
      assert.deepEqual(t.subabas(), ['Tarefas', 'Resumo', 'Chamados*'], area)
      assert.deepEqual(t.props(), { origens: G.origensDoGerente(area), modo: 'gerente', origensAbrir: G.origensParaAbrir(area) }, area)
    } else {
      // Marco 14/12/2026: só o Gerente da Chamados tem a sub-aba "Casos", na frente (pedida 'chamados', cai nas Tarefas).
      assert.deepEqual(t.subabas(), area === 'chamados' ? ['Casos', 'Tarefas*', 'Resumo'] : ['Tarefas*', 'Resumo'], `${area}: sem Chamados`)
      assert.equal(t.$('[data-subaba-chamados]'), null)
      assert.equal(t.stub(), 'tarefas')
      assert.ok(!montados.includes('chamados'), `${area}: o ChamadosPainel não monta`)
    }
    t.fechar()
  }
  assert.deepEqual(G.origensDoGerente('juridico'), ['juridico'])

  // Quem não é administrador: o aviso, sem sub-aba e sem nada montado, em qualquer área e sub-aba pedida.
  for (const [quem, p] of Object.entries(ANTES)) {
    for (const area of ['estoque', 'pedidos', 'juridico']) {
      for (const aba of [undefined, 'tarefas', 'resumo', 'chamados']) {
        t = await montar(p, { area, aba })
        assert.deepEqual(t.subabas(), [], `${quem} (${area}, ${aba}): sem sub-abas`)
        assert.equal(texto(t.$('[data-gerente-sem-acesso]')), 'Sem acesso ao Gerente.')
        assert.equal(t.stub(), null)
        assert.deepEqual(montados, [], `${quem} (${area}, ${aba}): nada montado`)
        assert.deepEqual(t.emitidos, [])
        t.fechar()
      }
    }
  }
  console.log('PASS GerenteArea: Tarefas | Resumo | Chamados só do administrador; os Chamados com as origens da área')

  // ═══════════════════════════════════════════════ o Gerente do ERP (gerente.js)
  {
    const fonte = ler('../../api/app/erp_local/static/gerente.js')
    function erp(nivel, { atrasDoPortao = true, pedidos = true, pessoa = {} } = {}) {
      const ouvintes = { window: {}, document: {} }
      const pai = {}
      const ctx = vm.createContext({
        window: { parent: pai, scrollY: 0, innerHeight: 800, addEventListener: (n, f) => { ouvintes.window[n] = f } },
        document: { addEventListener: (n, f) => { ouvintes.document[n] = f }, querySelector: () => null, body: { dataset: {} } },
        location: { origin: 'https://app.exemplo.test', search: '', hash: '', pathname: '/erp' },
        history: { state: null, replaceState() {} },
        URLSearchParams,
        setTimeout,
        // O que o resto do ERP define (app.js, nivel.js, pedidos2.js).
        erpNivel: nivel,
        erpNivelDecidido: Promise.resolve(nivel),
        erpAtrasDoPortao: () => atrasDoPortao,
        // O /me que o nivel.js leu: as contas antigas do Gerente (gerentePodeDe e gerentePedidosDe) davam true.
        erpPessoa: { gerente: true, gerentePedidos: true, pedidos: true, ...pessoa },
        page: 'orders', productsView: 'lista', editingProduct: null, salesView: 'store', storeSaleDetail: null, pvSubaba: 'pedidos', pvMenu: '',
        render: () => { ctx.desenhos = (ctx.desenhos || 0) + 1 },
      })
      if (pedidos) ctx.pvNaTela = () => true
      vm.runInContext(fonte, ctx, { filename: 'gerente.js' })
      const correr = (js) => vm.runInContext(js, ctx)
      return { ctx, correr, ouvintes, pai }
    }
    const SEM = 'Sem acesso ao Gerente.'
    // O nível restrito (quem não é administrador: Movimentação, Produtos, o Pedidos de consulta): nem o do Estoque nem
    // o da Pedidos, mesmo com o /me de antes (a caixinha, o erp_pedidos).
    for (const nivel of ['movimentacao', 'produtos', 'pedidos', 'nenhum']) {
      const e = erp(nivel)
      assert.equal(e.correr("gerenteVisivel('estoque')"), false, `${nivel}: sem o Gerente do Estoque`)
      assert.equal(e.correr("gerenteVisivel('pedidos')"), false, `${nivel}: sem o Gerente da Pedidos`)
      assert.equal(e.correr('gerenteAbaVisivel()'), false)
      for (const area of ['estoque', 'pedidos']) {
        assert.match(e.correr(`gerentePage('${area}')`), new RegExp(`data-gerente-sem-acesso>${SEM.replace('.', '\\.')}<`), `${nivel}: o aviso (${area})`)
      }
      // O sino (a mensagem da moldura e o ?gerente= da 1ª carga) não abre nada.
      await e.correr("gerenteAbrir('chamados', 'pedidos')")
      await e.correr("gerenteAbrir('resumo', 'estoque')")
      e.ouvintes.window.message({ origin: 'https://app.exemplo.test', source: e.pai, data: { tipo: 'erp-abrir-gerente', aba: 'chamados', area: 'pedidos' } })
      e.ctx.location.search = '?gerente=chamados'
      e.ctx.location.hash = '#orders/store'
      e.ouvintes.document.DOMContentLoaded()
      await esperar()
      assert.equal(e.ctx.page, 'orders')
      assert.equal(e.ctx.pvSubaba, 'pedidos', `${nivel}: a subaba Gerente da Pedidos não abre`)
      assert.equal(e.ctx.productsView, 'lista', `${nivel}: a aba Gerente do Estoque não abre`)
      assert.equal(e.ctx.desenhos ?? 0, 0)
      assert.equal(e.correr("gerenteSrc('pedidos')"), '/gerente?area=pedidos&aba=tarefas', 'a sub-aba do quadro não muda')
    }
    // O completo (o administrador liberado) dentro do DaVinci: os dois Gerentes, e o sino abre os Chamados.
    {
      const e = erp('completo')
      assert.equal(e.correr("gerenteVisivel('estoque')"), true)
      assert.equal(e.correr("gerenteVisivel('pedidos')"), true)
      assert.equal(e.correr("gerentePage('pedidos')"), '<div data-gerente-lugar="pedidos" hidden></div>')
      e.ouvintes.window.message({ origin: 'https://app.exemplo.test', source: e.pai, data: { tipo: 'erp-abrir-gerente', aba: 'chamados', area: 'pedidos' } })
      await esperar()
      assert.equal(e.ctx.page, 'orders')
      assert.equal(e.ctx.pvSubaba, 'gerente', 'a subaba Gerente da Pedidos')
      assert.equal(e.correr("gerenteSrc('pedidos')"), '/gerente?area=pedidos&aba=chamados', 'M-823: o quadro na sub-aba Chamados')
      await e.correr("gerenteAbrir('chamados', 'estoque')")
      assert.equal(e.ctx.page, 'products')
      assert.equal(e.ctx.productsView, 'gerente')
      assert.equal(e.correr("gerenteSrc('estoque')"), '/gerente?area=estoque&aba=chamados')
      // Valor estranho: as Tarefas.
      await e.correr("gerenteAbrir('xyz', 'estoque')")
      assert.equal(e.correr("gerenteSrc('estoque')"), '/gerente?area=estoque&aba=tarefas')
    }
    // O ?gerente=chamados da 1ª carga do quadro da Pedidos, no completo.
    {
      const e = erp('completo')
      e.ctx.location.search = '?gerente=chamados'
      e.ctx.location.hash = '#orders/store'
      e.ouvintes.document.DOMContentLoaded()
      await esperar()
      assert.equal(e.ctx.pvSubaba, 'gerente')
      assert.equal(e.correr("gerenteSrc('pedidos')"), '/gerente?area=pedidos&aba=chamados')
    }
    // O ERP local aberto sozinho (fora do DaVinci): o completo não tem a página /gerente.
    {
      const e = erp('completo', { atrasDoPortao: false })
      assert.equal(e.correr("gerenteVisivel('estoque')"), false)
      assert.equal(e.correr("gerenteVisivel('pedidos')"), false)
    }
    // A subaba da Pedidos mora no pedidos2.js: sem ele, nem o administrador.
    assert.equal(erp('completo', { pedidos: false }).correr("gerenteVisivel('pedidos')"), false)
    console.log('PASS gerente.js do ERP: o nível restrito não vê o Gerente (Estoque e Pedidos); o completo abre os Chamados')
  }

  console.log('gerentes-so-admin-m823: ok')
})().catch((e) => { console.error(e); process.exit(1) })
