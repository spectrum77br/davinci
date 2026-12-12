// Run from apps/web: node tests/importacao-m411.cjs
// M-411 (03/12/2026) — Importação: Resumo, Cotação e Frete com a barra e a tabela no lugar e no padrão da
// Tabela de Preços. O estilo, e a página montada DE VERDADE no jsdom (API falsa, fuso de Brasília):
//  - datas em dd/mm/aaaa (o 1º dia do mês e do ano também); a gravada é a de hoje (aaaa-mm-dd);
//  - os 5 parâmetros da Cotação do Celular: gravam ao sair do campo, no departamento em que foram digitados;
//    a resposta de um não apaga o que se digita no outro nem na tabela; a releitura de 60 s pula;
//  - Frete: "oculta pagos", Transportadora, 16,0%, Pendente;
//  - Cotação de Eletro e Mala editando;
//  - só quem vê: a barra fica no lugar, sem os botões.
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
  assert.match(estilo, /\.moldura-aba > \.grid-table > \* > tr\[data-v-x\] > :first-child:not\(:only-child\), \.cot-table th\.cot-prod-head\[data-v-x\] \{ padding-left: 8px; \}/)
  // Cabeçalho de 6 linhas (Eletro e Mala) parado: sem o traço entre elas, que não acompanhava a rolagem.
  assert.match(estilo, /\.cot-table > thead > tr\[data-v-x\]:not\(:last-child\) > :not\(\[rowspan\]\) \{ border-bottom: 0; \}/)
  const T = descriptor.template.content.replace(/<!--[\s\S]*?-->/g, '')
  assert.equal((T.match(/<div class="moldura-aba (moldura-frete )?border-\[0\.75px\] rounded overflow-auto">\s*<table class="tabela-padrao (grid|cot)-table [^"]*">\s*<thead class="thead-sticky">/g) || []).length, 4, 'as 4 tabelas, uma moldura só, cabeçalho parado')
  assert.doesNotMatch(T, /Parâmetros da fórmula[^"]*</, 'a frase é a dica da barra')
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
    cotacao: {
      fabricantes: [{ id: 'f1', nome: 'Huasheng', obs1: null, obs2: null, obs3: null, obs4: null, ordem: 1 }],
      produtos: [{ id: 'p1', nome: 'Airfryer', ordem: 1 }, { id: 'p2', nome: 'Panela', ordem: 2 }],
      valores: [{ id: 'v1', fabricante_id: 'f1', produto_id: 'p1', capacidade: '12L', valor_real: '210.00', valor_usd: '35.50' }],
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
      if (rota === '/api/importacao/cotacao/params') {
        const p = servidor.params[q.categoria] ??= { ...servidor.params.celular, categoria: q.categoria }
        for (const [k, v] of Object.entries(opts.body)) p[k] = Number(v).toFixed(k === 'adicional' ? 2 : 4)
        return copia(p)
      }
      return {}
    }
    lidas.push(url)
    if (rota === '/api/importacao/config') return { categoria: q.categoria, tempo_reposicao: 30, tempo_estoque: 30 }
    if (rota === '/api/importacao/products') return copia(q.categoria === 'celular' ? servidor.produtos : [])
    if (rota === '/api/importacao/lotes') return []
    if (rota === '/api/importacao/resumo') return copia(servidor.resumo)
    if (rota === '/api/importacao/cotacao') return copia(servidor.cotacao)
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
  const avisos = []
  app.config.warnHandler = (m) => avisos.push(m)
  app.mount(raiz)
  montadas.push(app)
  await tick()
  return { estado, servidor, gravacoes, lidas, avisos }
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

  // ── Cotação do Celular: os 5 parâmetros na barra ──
  {
    const { estado, servidor, gravacoes, avisos } = await abrir()
    await aba(1, 'Cotação')
    assert.equal(barra().title, 'Parâmetros da fórmula (salvam ao sair do campo)')
    assert.deepEqual([...barra().children].map((l) => `${texto(l)}: ${l.querySelector('input').value}`),
      ['Taxa USD→BRL: 5.7000', 'Adicional (R$): 12.00', 'Frete regular (0–1): 0.1600', 'Frete swap (0–1): 0.0600', 'Frete acessórios (0–1): 0.2000'])
    const [taxa, adicional] = barra().querySelectorAll('input')
    assert.ok(taxa.classList.contains('w-[72px]') && taxa.classList.contains('h-7'))
    assert.deepEqual(cabecalho(), ['Produto', 'SKU', 'Valor (R$)', 'USD', 'Tipo frete', 'Previsto (R$)'])
    const campo = (l, c) => $$('tbody tr')[l].querySelectorAll('input')[c]
    assert.deepEqual([campo(0, 0).value, campo(0, 1).value, texto($$('tbody tr')[0].lastElementChild)], ['540.00', '91.00', 'R$ 613,69'])
    assert.deepEqual([campo(1, 0).value, campo(1, 1).value, texto($$('tbody tr')[1].lastElementChild)], ['', '', '—'], 'campo vazio em branco; o que não se edita, "—"')

    // Só grava ao sair do campo; o que se digita no seguinte fica (antes, a resposta o apagava), e o foco.
    digitar(taxa, '5.8')
    assert.equal(await estado.releituraAutomatica(), 'campo')
    await espera(700)
    assert.deepEqual(gravacoes, [], 'digitando, ainda não grava')
    await sair(taxa, adicional)
    digitar(adicional, '13')
    await espera(700)
    await tick()
    assert.deepEqual(gravacoes, ['PATCH /api/importacao/cotacao/params?categoria=celular {"taxa_cambio":5.8}'])
    assert.deepEqual([taxa.value, adicional.value, document.activeElement === adicional], ['5.8000', '13', true], 'a resposta não apaga o que se digita no campo seguinte')
    // Do parâmetro para uma célula da tabela, e daí para fora.
    await sair(adicional, campo(0, 1))
    digitar(campo(0, 1), '92')
    await espera(700)
    await tick()
    assert.deepEqual([adicional.value, campo(0, 1).value], ['13.00', '92'])
    await sair(campo(0, 1))
    assert.equal(await estado.releituraAutomatica(), 'gravando', 'com gravação pendente, a releitura pula')
    await espera(700)
    assert.deepEqual(gravacoes.slice(1), ['PATCH /api/importacao/cotacao/params?categoria=celular {"adicional":13}', 'PATCH /api/importacao/cotacao/produto/dg054 {"valor_usd":92}'])
    assert.equal(texto($$('tbody tr')[0].lastElementChild), 'R$ 631,98', '92 × 1,16 × 5,8 + 13')
    // Dois parâmetros seguidos: a resposta do 1º não volta o 2º, que ainda vai gravar.
    digitar(taxa, '5.7')
    await sair(taxa, adicional)
    await espera(300)
    digitar(adicional, '14')
    await sair(adicional)
    await espera(400)
    await tick()
    assert.deepEqual([taxa.value, adicional.value], ['5.7000', '14'])
    await espera(400)
    await tick()
    assert.deepEqual([adicional.value, servidor.params.celular.adicional], ['14.00', '14.00'])
    // A leitura nova entra no campo, também no que está com o cursor sem nada digitado.
    servidor.params.celular.taxa_cambio = '6.0000'
    servidor.produtos[0].valor_usd = '92.00'
    assert.equal(await estado.releituraAutomatica(), 'relida')
    await tick()
    assert.deepEqual([taxa.value, campo(0, 1).value], ['6.0000', '92.00'])
    taxa.focus()
    estado.cotacaoParams = { ...estado.cotacaoParams, taxa_cambio: '6.1000' }
    await tick()
    assert.equal(taxa.value, '6.1000')

    // Sair do campo e trocar de departamento antes de gravar: grava no Celular.
    gravacoes.length = 0
    digitar(taxa, '5.9')
    await sair(taxa)
    await aba(0, 'Eletro')
    await espera(700)
    assert.deepEqual(gravacoes, ['PATCH /api/importacao/cotacao/params?categoria=celular {"taxa_cambio":5.9}'])
    await aba(0, 'Celular')
    assert.equal(barra().querySelector('input').value, '5.9000')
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

  // ── Cotação de Eletro e Mala: a barra e a edição de hoje ──
  for (const cat of ['eletro', 'mala']) {
    const { gravacoes, avisos } = await abrir({ cat })
    await aba(1, 'Cotação')
    assert.equal(texto(barra()), 'Incluir Produto Criar Fabricante 2 produto(s) · 1 fabricante(s)', cat)
    const campo = (l, c) => $$('tbody tr')[l].querySelectorAll('input')[c]
    assert.deepEqual([0, 1, 2, 3].map((c) => campo(0, c).value), ['Airfryer', '12L', '210.00', '35.50'])
    const [capacidade, real] = [campo(1, 1), campo(1, 2)]
    digitar(capacidade, '6L')
    await tick()
    await sair(capacidade, real)
    digitar(real, '99.9')
    await espera(600)
    await tick()
    assert.deepEqual([capacidade.value, real.value, document.activeElement === real], ['6L', '99.9', true])
    digitar($$('thead input')[0], 'Huasheng 2')
    digitar(campo(1, 0), 'Panela 5L')
    await espera(700)
    assert.deepEqual(gravacoes, [
      'PUT /api/importacao/cotacao/valores {"fabricante_id":"f1","produto_id":"p2","capacidade":"6L","valor_real":99.9,"valor_usd":null}',
      'PATCH /api/importacao/cotacao/fabricantes/f1 {"nome":"Huasheng 2"}',
      'PATCH /api/importacao/cotacao/produtos/p2 {"nome":"Panela 5L"}',
    ], cat)
    assert.deepEqual(avisos, [])
  }

  // ── Só quem vê: sem botões, a barra continua com 28px; os campos não editam ──
  {
    await abrir({ auth: { isAdmin: false, user: { permissions: { importacao: { view: true } } } } })
    await aba(1, 'Resumo')
    assert.equal(texto(barra()), '3 lançamento(s)')
    assert.ok(barra().classList.contains('min-h-[28px]'))
    await aba(1, 'Cotação')
    assert.ok([...barra().querySelectorAll('input')].every((i) => i.disabled))
  }
  console.log('importacao-m411: Resumo, Cotação e Frete: barra, tabela, datas, parâmetros, filtros e edição ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
