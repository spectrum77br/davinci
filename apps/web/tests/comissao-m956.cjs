// Run from apps/web: node tests/comissao-m956.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-956 (Prévia 168, 15/12/2026): Vendas › Faturamento › Comissão. O components/ComissaoPainel.vue DE VERDADE, com o
// LayoutColunasMenu e o useOrdemColunas de verdade, num DOM do jsdom e um servidor dublê no formato da M-955. Trava:
//  - a barra, as 7 colunas do Layout ▾ (caixinhas, Filtrar e ordem) e a Financeiro sempre no fim; linha Total;
//  - Pendências do mês atual = a soma das contas da equipe na aba Faturamento (o FaturamentoPainel de verdade, com as
//    mesmas leituras); mês fechado = o número do servidor, sem reler a grade; sem foto "—";
//  - só mês, sem passar do atual; trocar de mês tira os números e as marcas do anterior;
//  - a caixinha: com valor (negativo também) e não lançada; a data dd/mm da lançada; desligada sem valor;
//  - a janela do Financeiro: a equipe sem Fornecedor fica de fora; manda valor_visto e a Idempotency-Key (a mesma ao
//    repetir depois de a rede cair; outra depois da recusa); a recusa do servidor aparece na janela;
//  - a janela do Estorno com os pedidos que caíram.
// As subabas e o acesso estão em pricing-tarefas-subaba.cjs e pricing-faturamento.cjs. Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')
const dom = new JSDOM('<!doctype html><body></body>', { url: 'https://teste.local/pricing/comissao' })
for (const k of ['window', 'document', 'Node', 'Element', 'HTMLElement', 'SVGElement', 'Event', 'MouseEvent', 'KeyboardEvent', 'localStorage']) globalThis[k] = k === 'window' ? dom.window : dom.window[k]
Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true })
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const { ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

// As libs de verdade; a data de hoje é fixa (15/12/2026), para o mês atual do teste não andar.
const libs = new Map([['~/lib/date', { isoToday: () => '2026-12-15' }]])
function lib(nome) {
  if (!libs.has(nome)) {
    const m = {}
    libs.set(nome, m)
    new Function('exports', 'require', transpile(ler(`${nome.slice(2)}.ts`)))(m, requerer)
  }
  return libs.get(nome)
}
const icones = new Proxy({}, { get: (_, nome) => ({ render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const caixa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { setup: (_, { slots }) => () => Vue.h('div', slots.default?.()) } }
function requerer(n) {
  if (n === 'vue') return Vue
  if (n === 'lucide-vue-next') return icones
  if (n === 'reka-ui') return reka
  if (n === '~/composables/useOrdemColunas') return pecaDaOrdem({ onMounted: Vue.onMounted, localStorage })
  if (n === '~/composables/useMarketplaces') return { MARKETPLACE_LABELS: {} }
  if (n.startsWith('~/lib/')) return lib(n)
  throw new Error(`import inesperado: ${n}`)
}
function montar(nome, globais) {
  const { descriptor, errors } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  assert.deepEqual(errors, [], nome)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports, ...Object.values(globais))
  return mod.exports.default
}
const L = lib('~/lib/comissao')

// ---------------------------------------------------------------- dados falsos (os valores do texto do pedido)
const FORN = (nome) => ({ id: `f-${nome}`, nome })
const linha = (n, mais = {}) => ({
  equipe_id: 100 + n, numero: n, nome: `Equipe ${n}`, fornecedor: FORN(`Pessoa ${n}`), faturamento: 1000, pedidos: 10, margem: 0.3,
  pendencias: null, pct: 0.4, comissao: 4, estorno: 0, estorno_mes: '2026-09', a_pagar: 4, pago: null, ...mais,
})
const DEZ = () => [
  linha(1, { faturamento: 659106.44, margem: 0.327, comissao: 2636.43, a_pagar: 2636.43 }),
  linha(2, { faturamento: 900, margem: -0.0504, comissao: 3.6, estorno: 10, a_pagar: -6.4, fornecedor: null }),
  linha(3, { faturamento: 709593.79, margem: 0.286, pct: 1, comissao: 7095.94, a_pagar: 7095.94 }),
  linha(10, { faturamento: 50000, margem: null, pct: null, comissao: null, a_pagar: null }),
  linha(4, { nome: 'Londres', faturamento: 0, margem: null, comissao: 0, a_pagar: 0 }),
]
const NOV = () => [
  linha(1, { faturamento: 500, pendencias: 7, comissao: 2, estorno: 0.5, estorno_mes: '2026-08', a_pagar: 1.5, pago: { em: '2026-12-02', conta_id: 'c1' } }),
  linha(2, { faturamento: 800, pendencias: null, comissao: 8, a_pagar: 8 }),
]
// A aba Faturamento: as lojas, a equipe e as contas da Vendas de cada uma (S5: conta que não está na grade; S6: sem equipe).
const loja = (id, equipe, contas, mais = {}) => ({ store_id: id, loja: id, tipo: 'shopee', departments: [], pedidos: 1, faturamento: 1, ticket_medio: 1, equipe, contas_preco: contas, margem: null, ...mais })
const FATURAMENTO = {
  itens: [loja('S1', 101, ['A1', 'A2']), loja('S2', 101, ['A3']), loja('S3', 102, ['A4']), loja('S5', 103, ['Z9']), loja('S6', null, ['A5'])],
  total_pedidos: 5, total_faturamento: 5, start: '', end: '', teams: [101, 102, 103],
  equipes: [1, 2, 3].map((n) => ({ numero: 100 + n, nome: `Equipe ${n}` })), team: null,
}
const conta = (id) => ({ id, canal: 'kit', conta_base_id: null, integration_id: `I${id}` })
const cel = (p, a, cell_status) => ({ pricing_account_id: a, pricing_product_id: p, price: 100, source: 'calc', cell_status })
const GRADES = {
  celular: { accounts: ['A1', 'A3', 'A4', 'A5'].map(conta), products: [{ id: 'P1' }, { id: 'P2' }],
    cells: [cel('P1', 'A1', 'error'), cel('P2', 'A1', 'error'), cel('P1', 'A3', 'error'), cel('P2', 'A3', 'auto'), cel('P1', 'A4', 'auto'), cel('P2', 'A4', 'auto'), cel('P1', 'A5', 'error'), cel('P2', 'A5', 'auto')] },
  eletro: { accounts: ['A2'].map(conta), products: [{ id: 'E1' }], cells: [cel('E1', 'A2', 'error')] },
  mala: { accounts: [], products: [], cells: [] },
}
const clonar = (v) => JSON.parse(JSON.stringify(v))
const erroHttp = (status, code, message) => Object.assign(new Error('fetch'), { statusCode: status, data: { detail: { code, message } } })
const assentar = async () => { for (let i = 0; i < 14; i++) await new Promise((r) => setImmediate(r)) }
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()

function servidor({ meses = { '2026-12': DEZ(), '2026-11': NOV() } } = {}) {
  const s = { meses, chamadas: [], envios: [], presas: [], falhas: {}, estorno: [], lancar: null }
  s.api = async (url, opts = {}) => {
    s.chamadas.push(url)
    const u = new URL(url, 'https://teste.local')
    if (s.falhas[u.pathname]) throw s.falhas[u.pathname]
    if (u.pathname === '/api/comissao') {
      const r = { mes: u.searchParams.get('mes'), linhas: clonar(s.meses[u.searchParams.get('mes')] ?? []) }
      const presa = s.presas.shift()
      if (presa) await presa
      return r
    }
    if (u.pathname === '/api/faturamento') return clonar(FATURAMENTO)
    if (u.pathname === '/api/pricing/grid') return clonar(GRADES[u.searchParams.get('department')])
    if (u.pathname === '/api/pricing/conferencia') return { celulas: [], margem: {} }
    if (u.pathname === '/api/comissao/estorno') return { itens: clonar(s.estorno) }
    if (u.pathname === '/api/comissao/financeiro/lancar') {
      assert.equal(opts.method, 'POST')
      s.envios.push({ corpo: clonar(opts.body), chave: opts.headers['Idempotency-Key'] })
      if (s.lancar) return s.lancar(opts)
      for (const e of opts.body.equipes) s.meses[opts.body.mes].find((l) => l.equipe_id === e.equipe_id).pago = { em: '2026-12-15', conta_id: 'c' }
      return { contas: opts.body.equipes.map((e) => ({ equipe_id: e.equipe_id, conta_id: 'c', valor: e.valor_visto })) }
    }
    throw new Error(`rota de teste não prevista: ${url}`)
  }
  return s
}

async function tela(s = servidor(), { guardado = {} } = {}) {
  localStorage.clear()
  for (const [k, v] of Object.entries(guardado)) localStorage.setItem(k, v)
  const ajudas = []
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp(montar('ComissaoPainel', { useApi: () => ({ api: s.api }), useAjuda: (a) => ajudas.push(a) }))
  app.component('LayoutColunasMenu', montar('LayoutColunasMenu', {}))
  // A casca da janela (components/NfseDialog.vue) dublê: abre, fecha e respeita o `fechavel`.
  app.component('NfseDialog', {
    props: ['open', 'titulo', 'descricao', 'tamanho', 'fechavel', 'focoInicial'], emits: ['update:open'],
    setup: (p, { slots, emit }) => () => (p.open ? Vue.h('div', { 'data-janela': p.titulo, 'data-fechavel': String(p.fechavel) }, [
      Vue.h('button', { 'data-fechar': '', onClick: () => emit('update:open', false) }, 'x'), slots.default?.(), slots.rodape?.(),
    ]) : null),
  })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.mount(el)
  await assentar()
  const $ = (q) => el.querySelector(q)
  const $$ = (q) => [...el.querySelectorAll(q)]
  const clicar = async (q) => { const no = typeof q === 'string' ? $(q) : q; assert.ok(no, `achou ${q}`); no.click(); await assentar() }
  const digitar = async (q, v) => { const no = $(q); assert.ok(no, q); no.value = v; no.dispatchEvent(new dom.window.Event('input', { bubbles: true })); await assentar() }
  return {
    s, el, $, $$, clicar, digitar, ajudas,
    cabecalhos: () => $$('[data-comissao-tabela] thead th').map(texto),
    nomes: () => $$('[data-linha-comissao] [data-celula="equipe"]').map(texto),
    linha: (id) => [...$(`[data-linha-comissao="${id}"]`).cells].map(texto),
    total: () => [...$('[data-comissao-tabela] tfoot tr').cells].map(texto),
    caixinha: (id) => $(`[data-linha-comissao="${id}"] input[type="checkbox"]`),
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ---------------------------------------------------------------- a lib
  assert.equal(L.mesCurto('2026-12'), 'dez/2026')
  assert.deepEqual([L.mesMais('2026-12', 1), L.mesMais('2026-01', -1), L.mesMais('2026-12', -12), L.mesDoEstorno('2026-02')], ['2027-01', '2025-12', '2025-12', '2025-11'])
  assert.equal(L.reais(-0.001), L.reais(0), 'sem "-R$ 0,00"')
  assert.equal(L.textoPct(0.4), '0,40%')
  assert.equal(L.textoMargem(0.327), '32,7%')
  assert.equal(L.textoMargem(-0.0001), '0,0%')
  assert.equal(L.diaMes('2026-12-05T03:00:00Z'), '05/12')
  assert.deepEqual([L.servidorRecusou({ statusCode: 409 }), L.servidorRecusou({ status: 422 }), L.servidorRecusou({ statusCode: 502 }), L.servidorRecusou(new Error('rede'))], [true, true, false, false])
  assert.equal(L.fraseDaRecusa({ data: { detail: { mensagem: 'a' } } }, 'b'), 'a')
  // Quem pode ser lançado e o que vai ao servidor: com valor, não lançada e com Fornecedor.
  const P = [linha(1), linha(2, { a_pagar: -6.4 }), linha(3, { pago: { em: '2026-12-02' } }), linha(4, { a_pagar: 0 }), linha(5, { a_pagar: null }), linha(6, { fornecedor: null })]
  assert.deepEqual(P.map(L.podeMarcar), [true, true, false, false, false, true])
  assert.deepEqual(L.corpoDoLancamento('2026-12', P, '2026-12-20').equipes, [{ equipe_id: 101, valor_visto: 4 }, { equipe_id: 102, valor_visto: -6.4 }])
  assert.equal(L.fraseDaRecusa({ data: { detail: [{ msg: 'x' }] } }, 'b'), 'b')

  // ---------------------------------------------------------------- a tela do mês atual
  {
    const t = await tela()
    const barra = ['data-campo="comissao-busca"', 'data-filtro="periodo"', 'data-acao="layout"', 'data-acao="atualizar"', 'data-acao="financeiro"', 'data-contador']
    const html = t.$('[data-comissao-barra]').innerHTML
    const pos = barra.map((x) => html.indexOf(x))
    assert.ok(pos.every((p, i) => p > 0 && (!i || p > pos[i - 1])), `ordem da barra: ${pos}`)
    assert.equal(texto(t.$('[data-filtro="periodo"]')), 'Período: dez/2026')
    assert.doesNotMatch(texto(t.$('[data-menu-periodo]')), /Personalizado|Por mês/, 'só mês')
    assert.equal(texto(t.$('[data-contador]')), '5 equipes')
    assert.deepEqual(t.cabecalhos(), ['Equipe', 'Faturamento', 'Pendências', 'Margem', 'Comissão', 'Estorno', 'A pagar', 'Financeiro'])
    assert.ok(t.$('[data-comissao-tabela] table').classList.contains('tabela-padrao'))
    // A ordem é a do servidor (A–Z pelo Nome).
    assert.deepEqual(t.nomes(), ['Equipe 1', 'Equipe 2', 'Equipe 3', 'Equipe 10', 'Londres'])
    assert.deepEqual(t.linha(101), ['Equipe 1', 'R$ 659.106,44', '4', '32,7%', 'R$ 2.636,43', '—', 'R$ 2.636,43', ''])
    assert.deepEqual(t.linha(102), ['Equipe 2', 'R$ 900,00', '0', '-5,0%', 'R$ 3,60', 'R$ 10,00', '-R$ 6,40', ''])
    // Sem conta na tela Vendas: "—" (como a loja sem conta, na aba Faturamento). Sem a Comissão (%): "—".
    assert.deepEqual(t.linha(103).slice(2, 5), ['—', '28,6%', 'R$ 7.095,94'])
    assert.deepEqual(t.linha(110), ['Equipe 10', 'R$ 50.000,00', '—', '—', '—', '—', '—', ''])
    assert.equal(t.$('[data-linha-comissao="101"] [data-celula="comissao"] span').title.replace(/\s/g, ' '), '0,40% de R$ 659.106,44')
    assert.equal(t.$('[data-linha-comissao="103"] [data-celula="comissao"] span').title.replace(/\s/g, ' '), '1,00% de R$ 709.593,79')
    // A bandeirinha só com pendência.
    assert.ok(t.$('[data-linha-comissao="101"] [data-cartao]'))
    assert.equal(t.$('[data-linha-comissao="102"] [data-cartao]'), null)
    // Total: a soma do que está à vista, sem a Margem.
    assert.deepEqual(t.total(), ['Total', 'R$ 1.419.600,23', '4', '', 'R$ 9.735,97', 'R$ 10,00', 'R$ 9.725,97', ''])
    // As leituras: o mês da comissão, o mês atual do Faturamento e as três categorias, uma vez cada.
    assert.equal(t.s.chamadas.length, 8)
    assert.ok(t.s.chamadas.includes('/api/comissao?mes=2026-12'))
    assert.ok(t.s.chamadas.includes('/api/faturamento?start=2026-12-01T00%3A00%3A00&end=2027-01-01T00%3A00%3A00'))
    assert.equal(t.ajudas[0].titulo, 'Comissão')

    // As Pendências batem com a aba Faturamento (o FaturamentoPainel de verdade, com as mesmas leituras): a soma das
    // contas de cada equipe.
    {
      const s = servidor()
      const el = document.body.appendChild(document.createElement('div'))
      const Faturamento = montar('FaturamentoPainel', {
        useApi: () => ({ api: s.api }), useAjuda: () => {}, useIsAdmin: () => Vue.ref(true), useCan: () => Vue.ref(true),
        useAuthStore: () => ({ user: { role: 'admin' } }), // M-984: as Pendências dos centros da pessoa (o administrador: todos)
      })
      const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Faturamento, { embutido: true }) }) })
      app.mount(el)
      await assentar()
      const soma = new Map()
      for (const tr of el.querySelectorAll('[data-linha-faturamento]')) {
        const n = texto(tr.querySelector('[data-pendencias]'))
        if (n !== '—') soma.set(texto(tr.cells[2]), (soma.get(texto(tr.cells[2])) ?? 0) + Number(n))
      }
      assert.deepEqual([...soma].sort(), [['Equipe 1', 4], ['Equipe 2', 0], ['—', 1]])
      for (const nome of ['Equipe 1', 'Equipe 2']) {
        const tr = t.$$('[data-linha-comissao]').find((x) => texto(x.cells[0]) === nome)
        assert.equal(Number(texto(tr.cells[2])), soma.get(nome), `${nome}: igual à aba Faturamento`)
      }
      app.unmount()
      el.remove()
    }

    // A busca, sem acento nem maiúscula; o contador e o Total seguem o que está à vista.
    await t.digitar('[data-campo="comissao-busca"]', 'LÓNDRES')
    assert.deepEqual(t.nomes(), ['Londres'])
    assert.equal(texto(t.$('[data-contador]')), '1 equipe')
    assert.equal(t.total()[1], 'R$ 0,00')
    await t.digitar('[data-campo="comissao-busca"]', 'nada')
    assert.equal(texto(t.$('[data-comissao-tabela] tbody')), 'Nenhuma equipe corresponde aos filtros.')
    assert.equal(t.$('[data-comissao-tabela] tfoot'), null)
    t.fechar()
  }

  // ---------------------------------------------------------------- Layout ▾: caixinhas, Filtrar e ordem
  {
    const t = await tela()
    const itens = () => t.$$('[data-layout-item]').map((x) => x.dataset.layoutItem)
    assert.deepEqual(itens(), ['equipe', 'faturamento', 'pendencias', 'margem', 'comissao', 'estorno', 'a_pagar'], 'a Financeiro não entra: é sempre a última')
    await t.clicar('[data-layout-item="margem"] input')
    assert.deepEqual(t.cabecalhos(), ['Equipe', 'Faturamento', 'Pendências', 'Comissão', 'Estorno', 'A pagar', 'Financeiro'])
    assert.deepEqual(t.linha(101), ['Equipe 1', 'R$ 659.106,44', '4', 'R$ 2.636,43', '—', 'R$ 2.636,43', ''])
    assert.equal(localStorage.getItem('vendas.comissao.colunasOcultas'), 'margem')
    // Filtrar: os valores pela ordem do número, "(em branco)" no fim; a linha desmarcada sai e o Total acompanha.
    assert.deepEqual(L.opcoesDaColuna(DEZ(), 'a_pagar').map((o) => o.rotulo.replace(/\s/g, ' ')), ['-R$ 6,40', 'R$ 0,00', 'R$ 2.636,43', 'R$ 7.095,94', '(em branco)'])
    assert.deepEqual(L.opcoesDaColuna(DEZ(), 'faturamento').map((o) => o.rotulo.replace(/\s/g, ' ')), ['R$ 0,00', 'R$ 900,00', 'R$ 50.000,00', 'R$ 659.106,44', 'R$ 709.593,79'])
    assert.deepEqual(L.opcoesDaColuna(DEZ(), 'equipe').map((o) => o.rotulo), ['Equipe 1', 'Equipe 2', 'Equipe 3', 'Equipe 10', 'Londres'])
    await t.clicar('[data-layout-item="a_pagar"] button')
    const caixas = t.$$('[data-quadro="a_pagar"] label')
    await t.clicar(caixas.find((x) => texto(x) === '(em branco)').querySelector('input'))
    assert.deepEqual(t.nomes(), ['Equipe 1', 'Equipe 2', 'Equipe 3', 'Londres'])
    assert.match(t.$('[data-acao="layout"]').className, /bg-primary/, 'o Layout avisa que há filtro ligado')
    t.fechar()
    // Guardado neste navegador: as colunas escondidas e a ordem. A Financeiro continua no fim.
    const u = await tela(servidor(), { guardado: { 'vendas.comissao.colunasOcultas': 'pendencias,xyz', 'vendas.comissao.colunasOrdem': JSON.stringify(['a_pagar', 'equipe', 'faturamento', 'pendencias', 'margem', 'comissao', 'estorno']) } })
    assert.deepEqual(u.cabecalhos(), ['A pagar', 'Equipe', 'Faturamento', 'Margem', 'Comissão', 'Estorno', 'Financeiro'])
    assert.deepEqual(u.linha(101), ['R$ 2.636,43', 'Equipe 1', 'R$ 659.106,44', '32,7%', 'R$ 2.636,43', '—', ''])
    assert.deepEqual(u.total(), ['R$ 9.725,97', 'Total', 'R$ 1.419.600,23', '', 'R$ 9.735,97', 'R$ 10,00', ''])
    u.fechar()
  }

  // ---------------------------------------------------------------- Período: o mês fechado
  {
    const t = await tela()
    assert.ok(t.$('[data-acao="mes-seguinte"]').disabled, 'não passa do mês atual')
    await t.clicar(t.caixinha(101))
    const antes = t.s.chamadas.length
    let soltar
    t.s.presas.push(new Promise((r) => { soltar = r }))
    await t.clicar('[data-acao="mes-anterior"]')
    // Enquanto lê: nada do mês anterior embaixo do nome do novo, nem marca dele.
    assert.equal(texto(t.$('[data-filtro="periodo"]')), 'Período: nov/2026')
    assert.equal(texto(t.$('[data-comissao-tabela] tbody')), 'carregando…')
    assert.equal(texto(t.$('[data-acao="financeiro"]')), 'Financeiro')
    soltar()
    await assentar()
    assert.deepEqual(t.s.chamadas.slice(antes), ['/api/comissao?mes=2026-11'], 'mês fechado: as pendências são as do servidor, sem reler a grade')
    assert.deepEqual(t.linha(101), ['Equipe 1', 'R$ 500,00', '7', '30,0%', 'R$ 2,00', 'R$ 0,50', 'R$ 1,50', '02/12'])
    assert.equal(t.linha(102)[2], '—', 'mês sem foto: "—", nunca a contagem de agora')
    assert.equal(t.caixinha(101), null, 'a lançada mostra a data no lugar da caixinha')
    assert.equal(t.$('[data-linha-comissao="101"] [data-celula="financeiro"] span').title, 'Lançado em 02/12/2026')
    assert.deepEqual(t.total().slice(0, 3), ['Total', 'R$ 1.300,00', '7'])
    assert.ok(!t.$('[data-acao="mes-seguinte"]').disabled)
    // Duas trocas seguidas: vale a última, mesmo com a resposta da primeira chegando depois.
    t.s.presas.push(new Promise((r) => { soltar = r }))
    await t.clicar('[data-acao="mes-anterior"]')
    await t.clicar('[data-acao="mes-seguinte"]')
    assert.deepEqual(t.nomes(), ['Equipe 1', 'Equipe 2'])
    soltar()
    await assentar()
    assert.deepEqual(t.nomes(), ['Equipe 1', 'Equipe 2'], 'a resposta atrasada de out/2026 não entra')
    t.fechar()
  }

  // ---------------------------------------------------------------- erros de leitura
  {
    const s = servidor()
    s.falhas['/api/comissao'] = erroHttp(503, 'x', 'Servidor ocupado.')
    s.falhas['/api/pricing/grid'] = new Error('rede')
    const t = await tela(s)
    assert.equal(texto(t.$('[data-erro]')), 'Servidor ocupado.')
    assert.deepEqual(t.nomes(), [])
    s.falhas = { '/api/pricing/grid': new Error('rede') }
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.$('[data-erro]'), null)
    assert.equal(t.linha(101)[2], '—', 'sem as pendências a tela mostra o resto')
    assert.match(t.$('[data-linha-comissao="101"] [data-celula="pendencias"] span').title, /não carregaram/)
    s.falhas = {}
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.linha(101)[2], '4')
    t.fechar()
  }

  // ---------------------------------------------------------------- a caixinha e a janela do Financeiro
  {
    const t = await tela()
    const botao = () => t.$('[data-acao="financeiro"]')
    const J = '[data-janela="Financeiro · Comissão dez/2026"]'
    assert.ok(botao().disabled, 'cinza até marcar')
    assert.equal(texto(botao()), 'Financeiro')
    // Sem valor, a caixinha é desligada: sem a Comissão (%) e com valor zero. Negativo lança.
    assert.deepEqual([101, 102, 103, 110, 104].map((id) => t.caixinha(id).disabled), [false, false, false, true, true])
    assert.match(t.caixinha(110).title, /Comissão \(%\)/)
    for (const id of [101, 102, 103]) await t.clicar(t.caixinha(id))
    assert.equal(texto(botao()), 'Financeiro (3)')
    assert.ok(!botao().disabled)
    // Marcada que a busca escondeu não entra.
    await t.digitar('[data-campo="comissao-busca"]', 'Equipe 1')
    assert.equal(texto(botao()), 'Financeiro (1)')
    await t.digitar('[data-campo="comissao-busca"]', '')
    await t.clicar(botao())
    assert.ok(t.$(J), 'o título da janela')
    assert.deepEqual([...t.$$(`${J} thead th`)].map(texto), ['Equipe', 'Fornecedor', 'Faturamento', '%', 'Comissão', 'Estorno set/2026', 'Valor da conta'])
    const naJanela = (id) => [...t.$(`[data-linha-janela="${id}"]`).cells].map(texto)
    assert.deepEqual(naJanela(101), ['Equipe 1', 'Pessoa 1', 'R$ 659.106,44', '0,40%', 'R$ 2.636,43', '—', 'R$ 2.636,43'])
    // Sem Fornecedor: o aviso na linha, fora do Total e do lançamento.
    assert.deepEqual(naJanela(102), ['Equipe 2', 'Escolha o Fornecedor em Cadastros › Venda › Equipe', 'R$ 900,00', '0,40%', 'R$ 3,60', 'R$ 10,00', '—'])
    assert.equal(texto(t.$('[data-total-janela]')), 'R$ 9.732,37')
    const lancar = () => t.$('[data-acao="lancar"]')
    assert.equal(texto(lancar()), 'Lançar 2 contas')
    assert.ok(lancar().disabled, 'sem o vencimento não lança')
    await t.digitar('[data-campo="vencimento"]', '2026-12-20')
    assert.ok(!lancar().disabled)

    // A rede cai: a frase diz que pode repetir; a MESMA chave vai de novo (o servidor não lança duas vezes).
    t.s.lancar = () => { throw new Error('fetch failed') }
    await t.clicar(lancar())
    assert.match(texto(t.$('[data-erro-janela]')), /Sem resposta do servidor.*não se repetem/)
    assert.equal(t.s.envios.length, 1)
    assert.deepEqual(t.s.envios[0].corpo, { mes: '2026-12', equipes: [{ equipe_id: 101, valor_visto: 2636.43 }, { equipe_id: 103, valor_visto: 7095.94 }], vencimento: '2026-12-20' })
    assert.ok(t.s.envios[0].chave.length >= 16)

    // O servidor recusa (o valor mudou): a frase dele aparece, nada fecha, e a janela mostra o valor de agora.
    t.s.lancar = () => { throw erroHttp(409, 'valor_mudou', 'O valor da Equipe 1 mudou. Confira e lance de novo.') }
    Object.assign(t.s.meses['2026-12'][0], { faturamento: 660000, comissao: 2640, a_pagar: 2640 })
    await t.clicar(lancar())
    assert.equal(t.s.envios[1].chave, t.s.envios[0].chave, 'o mesmo envio, a mesma chave')
    assert.equal(texto(t.$('[data-erro-janela]')), 'O valor da Equipe 1 mudou. Confira e lance de novo.')
    assert.deepEqual(naJanela(101).slice(-1), ['R$ 2.640,00'])
    assert.equal(t.linha(101)[6], 'R$ 2.640,00')

    // Dois cliques: um envio só. Durante o envio a janela não fecha.
    let soltar
    const normal = servidor({ meses: t.s.meses })
    t.s.lancar = async (opts) => { await new Promise((r) => { soltar = r }); return normal.api('/api/comissao/financeiro/lancar', opts) }
    lancar().click()
    lancar().click()
    await assentar()
    assert.equal(t.s.envios.length, 3)
    assert.notEqual(t.s.envios[2].chave, t.s.envios[0].chave, 'depois da recusa, outra chave')
    assert.equal(t.s.envios[2].corpo.equipes[0].valor_visto, 2640, 'o valor que a pessoa viu agora')
    await t.clicar(`${J} [data-fechar]`)
    assert.ok(t.$(J), 'não fecha no meio do envio')
    assert.equal(t.$(J).dataset.fechavel, 'false')
    soltar()
    await assentar()
    assert.equal(t.$(J), null)
    assert.equal(texto(t.$('[data-aviso]')), '2 contas a pagar lançadas em Financeiro › Contas › Pagar.')
    assert.equal(t.linha(101)[7], '15/12')
    assert.equal(t.linha(103)[7], '15/12')
    assert.equal(texto(botao()), 'Financeiro', 'as marcas saem')
    assert.ok(botao().disabled)
    // Só a equipe sem Fornecedor: a janela avisa e não há o que lançar.
    await t.clicar(t.caixinha(102))
    await t.clicar(botao())
    await t.digitar('[data-campo="vencimento"]', '2026-12-20')
    assert.ok(t.$('[data-sem-fornecedor]'))
    assert.equal(t.$('[data-total-janela]'), null)
    assert.ok(lancar().disabled)
    await t.clicar('[data-acao="cancelar-lancamento"]')
    assert.equal(t.$(J), null)
    assert.equal(t.s.envios.length, 3)
    t.fechar()
  }
  {
    // Uma só, com o negativo: "Lançar 1 conta" e "1 conta a pagar lançada".
    const s = servidor({ meses: { '2026-12': [linha(2, { comissao: 3.6, estorno: 10, a_pagar: -6.4 })] } })
    const t = await tela(s)
    await t.clicar(t.caixinha(102))
    await t.clicar('[data-acao="financeiro"]')
    await t.digitar('[data-campo="vencimento"]', '2026-12-20')
    assert.equal(texto(t.$('[data-acao="lancar"]')), 'Lançar 1 conta')
    // Recusado e lançado de novo sem mudar nada: outra chave (a da recusa não serve mais).
    s.lancar = () => { throw erroHttp(422, 'sem_fornecedor', 'Escolha o Fornecedor da equipe em Cadastros › Venda › Equipe') }
    await t.clicar('[data-acao="lancar"]')
    assert.equal(texto(t.$('[data-erro-janela]')), 'Escolha o Fornecedor da equipe em Cadastros › Venda › Equipe')
    s.lancar = null
    await t.clicar('[data-acao="lancar"]')
    assert.deepEqual(s.envios.map((e) => e.corpo.equipes), [[{ equipe_id: 102, valor_visto: -6.4 }], [{ equipe_id: 102, valor_visto: -6.4 }]])
    assert.notEqual(s.envios[0].chave, s.envios[1].chave)
    assert.equal(texto(t.$('[data-aviso]')), '1 conta a pagar lançada em Financeiro › Contas › Pagar.')
    t.fechar()
  }

  // ---------------------------------------------------------------- a janela do Estorno
  {
    const s = servidor()
    s.estorno = [{ numero: '7001', loja: 'loja a', total: 2500, situacao: 'Cancelado', aguardando_devolucao_data: null }, { numero: '7002', loja: 'loja b', total: 0.5, situacao: 'Devolvido', aguardando_devolucao_data: '2026-11-03' }]
    const t = await tela(s)
    assert.equal(t.$('[data-linha-comissao="101"] [data-acao="estorno"]'), null, 'zero é "—", sem clique')
    await t.clicar('[data-linha-comissao="102"] [data-acao="estorno"]')
    assert.equal(s.chamadas.at(-1), '/api/comissao/estorno?equipe_id=102&mes=2026-12')
    assert.ok(t.$('[data-janela="Estorno set/2026 · Equipe 2"]'))
    assert.deepEqual(t.$$('[data-janela-estorno] thead th').map(texto), ['Número', 'Loja', 'Total no pagamento', 'Situação hoje', 'Data da devolução'])
    assert.deepEqual(t.$$('[data-janela-estorno] tbody tr').map((tr) => [...tr.cells].map(texto)),
      [['7001', 'loja a', 'R$ 2.500,00', 'Cancelado', '—'], ['7002', 'loja b', 'R$ 0,50', 'Devolvido', '03/11/2026']])
    await t.clicar('[data-fechar]')
    assert.equal(t.$('[data-janela-estorno]'), null)
    s.falhas['/api/comissao/estorno'] = new Error('rede')
    await t.clicar('[data-linha-comissao="102"] [data-acao="estorno"]')
    assert.match(texto(t.$('[data-erro-estorno]')), /Não consegui carregar os pedidos/)
    t.fechar()
  }
  console.log('comissao-m956: ok')
})().catch((e) => { console.error(e); process.exit(1) })
