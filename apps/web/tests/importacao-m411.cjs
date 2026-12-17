// Run from apps/web: node tests/importacao-m411.cjs
// M-411 (03/12/2026) — Importação: Resumo, Cotação e Frete com a barra e a tabela no lugar e no padrão da
// Tabela de Preços. O estilo, e a página montada DE VERDADE no jsdom (API falsa, fuso de Brasília):
//  - datas em dd/mm/aaaa (o 1º dia do mês e do ano também); a gravada é a de hoje (aaaa-mm-dd);
//  - Frete: "oculta pagos", Transportadora, 16,0%, Pendente;
//  - só quem vê: a barra fica no lugar, sem os botões.
// M-990 (16/12/2026): a Cotação (os 5 parâmetros do Celular e a matriz de Eletro e Mala) virou a lista de
// components/ImportacaoCotacao.vue, igual nos três (tests/importacao-cotacao-m990.cjs). Aqui fica o que a
// página faz: monta a lista do departamento com o `api` dela e as permissões, não lê a matriz de antes e
// ainda lê os parâmetros do Celular (o custo do lote antigo, custoBRL); o Simulador, a última sub-aba.
process.env.TZ = 'America/Sao_Paulo'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

// O DOM antes do Vue: o runtime-dom pega o `document` quando carrega.
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement',
  'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'FocusEvent', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
function lib(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, rel), 'utf8')))(mod, mod.exports, require)
  return mod.exports
}
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': lib('../lib/date.ts'),
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': lib('../lib/tituloLimpo.ts'),
  '~/lib/planilhaXlsx': lib('../lib/planilhaXlsx.ts'),
  '~/lib/importacaoFiltros': lib('../lib/importacaoFiltros.ts'),
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem(), // M-473
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const espera = (ms) => new Promise((r) => setTimeout(r, ms))
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await espera(0) } }

const filename = path.resolve(__dirname, '../pages/importacao.vue')
const { descriptor } = parse(fs.readFileSync(filename, 'utf8'), { filename })
const script = compileScript(descriptor, { id: 'importacao', inlineTemplate: false })
const tpl = compileTemplate({
  source: descriptor.template.content, filename, id: 'importacao', compilerOptions: { isTS: true, bindingMetadata: script.bindings },
})
assert.deepEqual(tpl.errors, [])
const RENDER = {}
new Function('exports', 'require', transpile(tpl.code))(RENDER, require)
const CODIGO = transpile(script.content).replace(/import\.meta\.client/g, 'true')

// ═══════════════════════════════════════════ o estilo
{
  const r = compileStyle({ source: descriptor.styles.map((s) => s.content).join('\n'), filename, id: 'data-v-x', scoped: true })
  assert.deepEqual(r.errors, [])
  const estilo = r.code.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\s+/g, ' ')
  // Rola por dentro, com o cabeçalho parado, só a partir de 1024px; em tela estreita, a página rola.
  const alturas = /@media \(min-width: 1024px\) \{ \.moldura-aba\[data-v-x\] \{ max-height: max\(240px, calc\(100vh - 290px\)\); \} \.moldura-frete\[data-v-x\] \{ max-height: max\(240px, calc\(100vh - 410px\)\); \} \}/
  assert.match(estilo, alturas)
  assert.doesNotMatch(estilo.replace(alturas, ''), /\.moldura-(aba|frete)[^{]*\{[^}]*max-height/)
  assert.match(estilo, /\.moldura-aba > table > :is\(tbody, tfoot\) > tr\[data-v-x\] \{ height: 34px; \}/)
  assert.match(estilo, /\.moldura-aba > \.grid-table > \* > tr\[data-v-x\] > :first-child:not\(:only-child\) \{ padding-left: 8px; \}/)
  // M-990: a matriz de Eletro e Mala (cabeçalho de 6 linhas) saiu, com as regras dela.
  assert.doesNotMatch(estilo, /\.cot-table|\.cot-prod-head|\.cot-input/)
  const T = descriptor.template.content.replace(/<!--[\s\S]*?-->/g, '')
  assert.equal((T.match(/<div class="moldura-aba (moldura-frete )?border-\[0\.75px\] rounded overflow-auto">\s*<table class="tabela-padrao grid-table [^"]*">\s*<thead class="thead-sticky">/g) || []).length, 2, 'Resumo e Frete, uma moldura só, cabeçalho parado (M-990: as 2 da Cotação saíram)')
  assert.doesNotMatch(T, /Parâmetros da fórmula|cot-table|Tipo frete|Previsto \(R\$\)/, 'nada da Cotação de antes')
}

// ═══════════════════════════════════════════ o servidor de mentira
const copia = (x) => JSON.parse(JSON.stringify(x))
const celular = (id, o = {}) => ({
  id, sku: `${id}.ci`, modelo_bling: `Doogee ${id}`, custo_bling: '630.00', estoque_bling: 1, lote_quantidades: {}, lote_valores_usd: {}, lote_custos_manuais: {},
  valor_usd: '91.00', valor_brl_realizado: '540.00', frete_type: 'regular', nome_estoque: id, ...o,
})
const frete = (id, o = {}) => ({
  kind: 'item', id, transportadora: 'king', lote_id: 'l1', lote_nome: 'AG300', abertura: '2026-11-30', fechamento: null, modelo_bling: 'Doogee', sku: 'dg', quantidade: 5,
  valor_unit: '90.00', total: '450.00', frete_pct: '0.1600', saldo: null, pago: false, obs: null, ...o,
})
const montadas = []
async function abrir({ cat = 'celular', auth = { isAdmin: true, user: { role: 'admin', permissions: {} } } } = {}) {
  for (const a of montadas.splice(0)) a.unmount()
  document.body.innerHTML = ''
  const servidor = {
    params: {
      celular: { categoria: 'celular', taxa_cambio: '5.7000', adicional: '12.00', frete_regular_pct: '0.1600', frete_swap_pct: '0.0600', frete_acessorios_pct: '0.2000' },
    },
    produtos: [celular('dg054'), celular('dg115', { valor_usd: null, valor_brl_realizado: null }), celular('dg116')],
    resumo: {
      items: [['2026-11-27', null, '393004.84', 'credito 06.09 a 27.11'], ['2026-12-01', 'AG299', '-55.50', null], ['2027-01-01', 'AG300', '10.00', 'x']]
        .map(([data, lote_nome, saldo, obs], i) => ({ id: `r${i}`, data, lote_id: null, lote_nome, saldo, obs })),
      total: '392959.34',
    },
    frete: [frete('a'), frete('b', { transportadora: 'fedex', fechamento: '2026-12-01', saldo: '72.00' }), frete('c', { pago: true }),
      frete('d', { kind: 'ajuste', lote_nome: null, abertura: '2027-01-01', frete_pct: null, saldo: '-12.50', modelo_bling: null, obs: 'desconto' })],
  }
  const gravacoes = []
  const lidas = []
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    const [rota, qs] = url.split('?')
    const q = Object.fromEntries(new URLSearchParams(qs))
    if (metodo !== 'GET') {
      gravacoes.push(`${metodo} ${url} ${JSON.stringify(opts.body)}`)
      return {}
    }
    lidas.push(url)
    if (rota === '/api/importacao/config') return { categoria: q.categoria, tempo_reposicao: 30, tempo_estoque: 30 }
    if (rota === '/api/importacao/products') return copia(q.categoria === 'celular' ? servidor.produtos : [])
    if (rota === '/api/importacao/lotes') return []
    if (rota === '/api/importacao/resumo') return copia(servidor.resumo)
    // M-990: a matriz de antes (GET /api/importacao/cotacao) não é mais lida: cai no "rota inesperada".
    if (rota === '/api/importacao/categoria-counts') return { celular: 68, eletro: 19, mala: 371 }
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 15 } }
    if (rota === '/api/importacao/cotacao/params') return copia(servidor.params[q.categoria])
    if (rota === '/api/importacao/frete') {
      const rows = servidor.frete.filter((f) => (!q.transportadora || f.transportadora === q.transportadora) && (q.pago !== 'false' || !f.pago))
      return copia({ rows, transportadoras: ['fedex', 'king'], total_a_entregar: '193096.00', saldo_a_pagar: '49740.16' })
    }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
  const REKA = { PopoverRoot: passa, PopoverTrigger: passa, PopoverPortal: passa, PopoverContent: { render: () => null } }
  const icone = { render: () => Vue.h('i') }
  const requerer = (nome) => nome === 'lucide-vue-next' ? new Proxy({}, { get: () => icone }) : nome === 'reka-ui' ? REKA : LIBS[nome] || require(nome)
  const auto = {
    definePageMeta: () => {},
    useApi: () => ({ api, url: (u) => u }),
    useAuthStore: () => auth,
    useRoute: () => ({ query: { cat } }),
    useRouter: () => ({ replace: async () => {} }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    onBeforeUnmount: Vue.onBeforeUnmount,
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(auto), CODIGO)(requerer, mod, mod.exports, ...Object.values(auto))
  const C = { ...mod.exports.default, render: RENDER.render }
  let estado
  const Pagina = { ...C, async setup(p, ctx) { const s = await C.setup(p, ctx); estado = Vue.proxyRefs(s); return s } }
  const raiz = document.createElement('main')
  document.body.appendChild(raiz)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  for (const n of ['PageHeader', 'CertificacoesPainel', 'ImportacaoCaixas', 'ImportacaoLotePainel', 'ImportacaoLotes', 'GerenteArea']) app.component(n, { render: () => null }) // M-803: + GerenteArea
  // M-990: os dublês da Cotação e do Simulador guardam o que a página manda.
  const montou = []
  app.component('ImportacaoCotacao', {
    props: ['categoria', 'podeEditar', 'podeExcluir', 'admin', 'api'],
    setup(p) { montou.push({ aba: 'cotacao', ...p }); return () => Vue.h('div', { 'data-cotacao': p.categoria }) },
  })
  app.component('ImportacaoSimulador', {
    props: ['api'],
    setup(p) { montou.push({ aba: 'simulador', ...p }); return () => Vue.h('div', { 'data-simulador': '' }) },
  })
  const avisos = []
  app.config.warnHandler = (m) => avisos.push(m)
  app.mount(raiz)
  montadas.push(app)
  await tick()
  return { estado, servidor, gravacoes, lidas, avisos, montou }
}

// ─── o que está na tela ───────────────────────────────────────────────────────
const $$ = (s) => [...document.querySelectorAll(s)]
const barra = () => $$('[data-barra]')[0]
const cabecalho = () => $$('thead th').map(texto)
const linhas = () => $$('tbody tr, tfoot tr').map((tr) => [...tr.children].map(texto).join(' | ').trim())
const clicar = async (el) => { el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const aba = async (n, nome) => clicar([...$$('.abas-padrao')[n].children].find((b) => texto(b) === nome))
const botao = (nome) => $$('button').find((b) => texto(b) === nome)
const digitar = (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new window.Event('input', { bubbles: true })) }
const sair = async (el, proximo) => { el.dispatchEvent(new window.Event('change', { bubbles: true })); proximo ? proximo.focus() : el.blur(); await tick() }
const escolher = async (el, v) => { el.value = v; el.dispatchEvent(new window.Event('change', { bubbles: true })); await tick() }

;(async () => {
  // ── Resumo: a barra, as datas, o Total; a data gravada é a de hoje ──
  {
    const { estado, gravacoes, avisos } = await abrir()
    await aba(1, 'Resumo')
    assert.equal(texto(barra()), 'Incluir lançamento 3 lançamento(s)')
    assert.deepEqual(cabecalho(), ['Data', 'Lote', 'Saldo (R$)', 'Obs', ''])
    assert.deepEqual(linhas(), [
      '27/11/2026 | — | R$ 393.004,84 | credito 06.09 a 27.11 |',
      '01/12/2026 | AG299 | -R$ 55,50 | — |',
      '01/01/2027 | AG300 | R$ 10,00 | x |',
      'Total | R$ 392.959,34 |',
    ])
    assert.deepEqual($$('tbody .text-emerald-700').map(texto), ['-R$ 55,50'], 'saldo negativo verde')
    assert.equal($$('table .text-left').length, 0, 'Obs no centro')
    assert.equal(estado.resumo.items[0].data, '2026-11-27', 'a data de dentro não muda')
    await clicar(botao('Incluir lançamento'))
    estado.newResumo.data = '2026-12-01'
    estado.newResumo.saldo = '10'
    await clicar(botao('Salvar'))
    assert.deepEqual(gravacoes, ['POST /api/importacao/resumo {"categoria":"celular","data":"2026-12-01","lote_nome":null,"saldo":10,"obs":null}'])
    assert.deepEqual(avisos, [])
  }

  // ── Cotação (M-990): a lista do departamento, com o `api` da página e as permissões ──
  for (const cat of ['celular', 'eletro', 'mala']) {
    const { estado, lidas, gravacoes, avisos, montou } = await abrir({ cat })
    // A página não lê a matriz de antes; no Celular, ainda os parâmetros (o custo do lote antigo).
    assert.ok(!lidas.some((u) => u.startsWith('/api/importacao/cotacao?')), `${cat}: sem a matriz de antes`)
    assert.equal(lidas.some((u) => u === `/api/importacao/cotacao/params?categoria=${cat}`), cat === 'celular', `${cat}: os parâmetros só no Celular`)
    await aba(1, 'Cotação')
    assert.equal($$('[data-cotacao]').length, 1, cat)
    assert.equal($$('[data-cotacao]')[0].getAttribute('data-cotacao'), cat)
    assert.equal(barra(), undefined, `${cat}: sem a barra de antes (a lista tem a dela)`)
    assert.equal($$('table').length, 0, `${cat}: nenhuma tabela da página`)
    const m = montou.filter((x) => x.aba === 'cotacao').at(-1)
    assert.deepEqual([m.categoria, m.podeEditar, m.podeExcluir, m.admin, m.api === estado.api], [cat, true, true, true, true], `${cat}: o que a lista recebe`)
    // Cotação aberta: a releitura da página só lê os contadores (a lista se relê sozinha).
    const antes = lidas.length
    assert.equal(await estado.releituraAutomatica(), 'relida')
    assert.deepEqual(lidas.slice(antes).sort(), ['/api/importacao/categoria-counts', '/api/importacao/lotes/resumo'], cat)
    // A sub-aba Simulador, a última: o MESMO Simulador nos três.
    assert.equal(texto([...$$('.abas-padrao')[1].children].at(-1)), 'Simulador', `${cat}: o Simulador, a última`)
    await aba(1, 'Simulador')
    assert.equal($$('[data-simulador]').length, 1)
    assert.equal($$('[data-cotacao]').length, 0)
    assert.equal(montou.filter((x) => x.aba === 'simulador').at(-1).api, estado.api)
    assert.deepEqual(gravacoes, [], `${cat}: nada gravado`)
    assert.deepEqual(avisos, [])
  }

  // ── Frete: os quadros, os filtros, as datas e o Frete % ──
  {
    const { estado, gravacoes, lidas, avisos } = await abrir()
    await aba(1, 'Frete')
    assert.equal(texto(barra().previousElementSibling), 'Total a entregar (US$) US$ 193.096,00lotes ainda sem fechamento Saldo a pagar (US$) US$ 49.740,16lotes fechados + ajustes, ainda não pagos')
    assert.deepEqual([...barra().children].map(texto), ['Transportadora:— todas —fedexking', 'oculta pagos', 'Ajuste manual'])
    assert.deepEqual(linhas(), [
      'king | AG300 | 30/11/2026 | Pendente | Doogee | 5 | US$ 90,00 | US$ 450,00 | 16,0% | Pendente |  | —',
      'fedex | AG300 | 30/11/2026 | 01/12/2026 | Doogee | 5 | US$ 90,00 | US$ 450,00 | 16,0% | US$ 72,00 |  | —',
      'king | (ajuste) | 01/01/2027 | — | desconto | 5 | US$ 90,00 | US$ 450,00 | — | US$ -12,50 | — |',
    ])
    const [transportadora, oculta] = barra().querySelectorAll('select, input')
    oculta.checked = false
    await escolher(oculta, 'on')
    assert.equal(lidas.at(-1), '/api/importacao/frete?categoria=celular')
    assert.equal(linhas().length, 4, 'com os pagos')
    await escolher(transportadora, 'fedex')
    assert.equal(lidas.at(-1), '/api/importacao/frete?categoria=celular&transportadora=fedex')
    assert.equal(linhas().length, 1)
    await escolher(transportadora, '')
    // Editar o ajuste: a janela e a data gravada são as de hoje.
    await clicar($$('button[title="Editar ajuste"]')[0])
    assert.equal($$('input[type="date"]')[0].value, '2027-01-01')
    await clicar(botao('Salvar'))
    assert.deepEqual(gravacoes, ['PATCH /api/importacao/resumo/d {"transportadora":"king","data":"2027-01-01","saldo":-12.5,"lote_nome":null,"obs":"desconto"}'])
    assert.equal(estado.frete.rows[0].abertura, '2026-11-30')
    assert.deepEqual(avisos, [])
  }

  // ── Só quem vê: sem botões, a barra continua com 28px; os campos não editam ──
  {
    const { montou } = await abrir({ auth: { isAdmin: false, user: { permissions: { importacao: { view: true } } } } })
    await aba(1, 'Resumo')
    assert.equal(texto(barra()), '3 lançamento(s)')
    assert.ok(barra().classList.contains('min-h-[28px]'))
    // M-990: a lista recebe "só vê" (sem incluir, digitar, a lixeira e o Incluir fornecedor).
    await aba(1, 'Cotação')
    const m = montou.filter((x) => x.aba === 'cotacao').at(-1)
    assert.deepEqual([m.podeEditar, m.podeExcluir, m.admin], [false, false, false])
  }
  console.log('importacao-m411: Resumo, Cotação (a lista, M-990), Simulador e Frete: barra, tabela, datas, filtros e edição ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
