// Run from apps/web: node tests/valuation-dashboard-m1064.cjs   (Node 22+: o jsdom é ESM por dentro)
// M-1064 (Prévia 156, 17/12/2026): Financeiro › Valuation › aba Dashboard — o componente DE VERDADE
// (components/ValuationDashboard.vue + ValuationDashboardEscolha.vue + lib/valuationDashboard.ts) num
// DOM do jsdom, com as duas rotas dublês (M-1062 /valuation/dashboard e M-1063 /dashboard/horario). O que
// estas travas protegem:
//  - Dia | Mês (.abas-padrao) = agrupar; padrão Dia, últimos 30 dias; o Mês relê só o Dashboard;
//  - a barra: Plataforma, Centro de custo, Produto (busca + "cores, kits e salvados juntos"), Data,
//    Indicadores ("todos" / N), Comparar ("Produto + Plataforma", na ordem marcada), Layout, Excel,
//    Atualizar; listas como chave repetida, iguais nas duas rotas;
//  - os cards ("—" quando vem null), gráficos SÓ EM BARRAS com a linha do zero (negativo desce), a
//    barra do % vendido somando o card, um gráfico por indicador com Comparar;
//  - a caixa Vendas por horário (fortes na cor do tema; 503 avisa só nela) e a tabela com o Excel.
// Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/financeiro/valuation?tab=dashboard', pretendToBeVisual: true, virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame', 'localStorage', 'Blob']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const cache = new Map()
function sfc(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(compileScript(descriptor, { id: rel, inlineTemplate: true }).content))(requerer, mod, mod.exports)
  return mod.exports.default
}
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (!nome.startsWith('~/')) return require(nome)
  if (nome.endsWith('.css')) return {}
  if (!cache.has(nome)) {
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(ler(`../${nome.slice(2)}.ts`)))(requerer, mod, mod.exports)
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
const U = requerer('~/lib/valuationDashboard')

// ---------------------------------------------------------------- 1) as contas puras
const ponto = (data, faturamento, rentabilidade, custo_vendido, pedidos = 1) => ({ data, faturamento, rentabilidade, base: faturamento, custo_vendido, pedidos })
const serie = (chave, nome, pontos, extra = {}) => {
  const soma = (k) => pontos.reduce((s, p) => s + p[k], 0)
  return {
    chave, nome, pontos, faturamento: soma('faturamento'), rentabilidade: soma('rentabilidade'), custo_vendido: soma('custo_vendido'),
    pedidos: soma('pedidos'), rentabilidade_pct: 20, estoque_fim: 600, pct_vendido: 40, meses_para_vender: 5.7, ...extra,
  }
}
{
  const s = serie('total', 'Total', [ponto('2026-12-01', 1000, 200, 100), ponto('2026-12-02', 500, -50, 300)])
  // Rentabilidade % = rentabilidade ÷ base; % vendido = custo do ponto ÷ (vendido + estoque da série).
  assert.equal(U.valorDoPonto('rentabilidade_pct', s.pontos[0], s), 20)
  assert.equal(U.valorDoPonto('rentabilidade_pct', s.pontos[1], s), -10)
  const barras = s.pontos.map((p) => U.valorDoPonto('pct_vendido', p, s))
  assert.deepEqual(barras, [10, 30])
  assert.equal(barras[0] + barras[1], 100 * 400 / (400 + 600), 'as barras somam o card')
  assert.equal(U.valorDoPonto('pct_vendido', s.pontos[0], { ...s, estoque_fim: null }), null, 'sem estoque, sem barra')
  assert.equal(U.valorDoPonto('rentabilidade_pct', { ...s.pontos[0], base: 0 }, s), null)
  // O negativo desce abaixo da linha do zero.
  const g = U.geomBarrasGrupo([[100, -50], [20, null]])
  const [a, b] = g.barras
  assert.ok(a.y + a.h <= g.zeroY + 1e-9 && Math.abs(a.y + a.h - g.zeroY) < 1e-9, 'positivo sobe do zero')
  assert.ok(Math.abs(b.y - g.zeroY) < 1e-9 && b.h > 0, 'negativo desce do zero')
  assert.equal(g.barras.length, 3, 'null não tem barra')
  assert.equal(U.rotuloComparar(['produto', 'plataforma']), 'Comparar: Produto + Plataforma')
  assert.equal(U.rotuloComparar([]), 'Comparar')
  assert.equal(U.rotuloIndicadores(['faturamento', 'rentabilidade', 'rentabilidade_pct', 'pct_vendido']), 'Indicadores: todos')
  assert.equal(U.rotuloIndicadores(['faturamento', 'pct_vendido']), 'Indicadores: 2')
  assert.equal(U.consulta({ inicio: '2026-11-18', fim: '2026-12-17', agrupar: 'dia', comparar: ['produto', 'plataforma'], plataformas: ['ml', 'shopee'], centros: [], produtos: ['Uranyx A17'] }),
    'inicio=2026-11-18&fim=2026-12-17&agrupar=dia&comparar=produto&comparar=plataforma&plataformas=ml&plataformas=shopee&produtos=Uranyx+A17')
  assert.deepEqual(U.ultimosDias(30, '2026-12-17'), { inicio: '2026-11-18', fim: '2026-12-17' })
  assert.equal(U.fmtMeses(5.7), '5,7 meses')
  assert.equal(U.fmtMeses(0.9), '0,9 mês')
  assert.equal(U.fmtMeses(null), '—')
  assert.equal(U.problemaDasDatas('2026-12-10', '2026-12-01'), 'A data inicial vem depois da final.')
  assert.equal(U.horasTexto([1, 12]), '01h, 12h')
  console.log('PASS valuation-dashboard: barras do dia/mês, zero, rótulos e consulta')
}

// ---------------------------------------------------------------- 2) a tela, com as rotas dublês
const DIAS = ['2026-12-15', '2026-12-16', '2026-12-17']
const OPCOES = {
  plataformas: [{ codigo: 'ml', nome: 'ML' }, { codigo: 'shopee', nome: 'Shopee' }],
  centros: [{ id: 'c1', nome: 'Celular' }, { id: 'c2', nome: 'Mala' }],
  produtos: ['Uranyx A17 Pro Max 12.128', 'Uranyx F109S 24.256', 'Mala Bordo'],
}
const dashTotal = (agrupar = 'dia') => {
  const s = serie('total', 'Total', [ponto(DIAS[0], 1000, 200, 100), ponto(DIAS[1], 500, -50, 300), ponto(DIAS[2], 800, 100, 0)],
    { rentabilidade_pct: 10.9, pct_vendido: 40, meses_para_vender: 5.7, pedidos: 9 })
  return { inicio: '2026-11-18', fim: '2026-12-17', agrupar, comparar: [], opcoes: OPCOES, totais: { ...s }, series: [s] }
}
const dashComparar = () => {
  const a = serie('uranyx|shopee', 'Uranyx A17 Pro Max 12.128 · Shopee', DIAS.map((d) => ponto(d, 300, 60, 50)))
  const b = serie('f109|ml', 'Uranyx F109S 24.256 · ML', DIAS.map((d) => ponto(d, 200, 40, 30)), { estoque_fim: null, pct_vendido: null, meses_para_vender: null })
  const o = serie('outros', 'Outros', DIAS.map((d) => ponto(d, 100, -10, 10)))
  return {
    inicio: '2026-11-18', fim: '2026-12-17', agrupar: 'dia', comparar: ['produto', 'plataforma'], opcoes: OPCOES,
    totais: { faturamento: 1800, rentabilidade: 270, rentabilidade_pct: 15, custo_vendido: 270, estoque_fim: 1000, pct_vendido: 21.3, meses_para_vender: 3.7, pedidos: 12 },
    series: [a, b, o],
  }
}
const horas = (fortes) => Array.from({ length: 24 }, (_, h) => ({ hora: h, valor: fortes.includes(h) ? 100 : 10, pedidos: 1, pct: fortes.includes(h) ? 10 : 1 }))
const FORTES = [12, 13, 14, 18, 19, 22]
const horario = (series) => ({
  series, pedidos: 345, horas: horas(FORTES), fortes: FORTES, pct_fortes: 40, fracas: [1, 2, 3, 4, 5],
})
let respostas = { dash: dashTotal, horario: () => horario([{ chave: 'total', nome: 'Total', horas: horas(FORTES), melhores: [12, 13, 14] }]) }
const chamadas = []
const api = async (url) => {
  chamadas.push(url)
  await new Promise((r) => setTimeout(r, 0))
  const [rota, q] = url.split('?')
  const p = new URLSearchParams(q)
  if (rota === '/api/financeiro/valuation/dashboard') return respostas.dash(p.get('agrupar'))
  if (rota === '/api/financeiro/valuation/dashboard/horario') {
    assert.equal(p.get('agrupar'), null, 'o horário não tem agrupar')
    return respostas.horario()
  }
  throw new Error(`rota não prevista: ${url}`)
}

const esperar = async (ms = 0) => {
  if (ms) await new Promise((r) => setTimeout(r, ms))
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

;(async () => {
  const Escolha = sfc('../components/ValuationDashboardEscolha.vue')
  const Dashboard = sfc('../components/ValuationDashboard.vue')
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Dashboard, { api }) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('ValuationDashboardEscolha', Escolha)
  app.component('LayoutColunasMenu', {
    props: ['colunas', 'ocultas', 'filtros', 'opcoes', 'ordem'], emits: ['update:ocultas'],
    setup: (p, { emit }) => () => Vue.h('button', { 'data-layout': '', onClick: () => emit('update:ocultas', ['melhores']) }, 'Layout'),
  })
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (no, ms = 0) => { assert.ok(no); no.click(); await esperar(ms) }
  const marcar = async (filtro, valor) => {
    if (!$(`[data-filtro="${filtro}"] [data-lista-escolha]`)) await clicar($(`[data-filtro="${filtro}"] button`))
    await clicar($(`[data-filtro="${filtro}"] [data-opcao="${valor}"]`))
  }
  const fecharListas = async () => { document.body.dispatchEvent(new window.Event('pointerdown', { bubbles: true })); await esperar() }

  // ---------- abre: Dia, 30 dias, as duas rotas juntas
  const hoje = requerer('~/lib/date').isoToday()
  const ini = U.ultimosDias(30, hoje).inicio
  assert.deepEqual(chamadas, [
    `/api/financeiro/valuation/dashboard?inicio=${ini}&fim=${hoje}&agrupar=dia`,
    `/api/financeiro/valuation/dashboard/horario?inicio=${ini}&fim=${hoje}`,
  ])
  assert.deepEqual($$('[data-subabas-dashboard] button').map((b) => [texto(b), b.classList.contains('aba-ativa')]), [['Dia', true], ['Mês', false]])
  assert.ok($('[data-subabas-dashboard]').classList.contains('abas-padrao'))
  assert.equal(texto($('[data-filtro="data"]').selectedOptions[0]), '30 dias')
  const barra = texto($('[data-barra-dashboard]'))
  for (const t of ['Plataforma', 'Centro de custo', 'Produto', 'Indicadores: todos', 'Comparar', 'Layout', 'Excel', 'Atualizar']) assert.ok(barra.includes(t), t)
  assert.ok($('[data-acao="atualizar"]').classList.contains('btn-primary'))
  const destacado = (f) => $(`[data-filtro="${f}"] button`).classList.contains('border-primary/60')
  assert.deepEqual(['plataforma', 'produto', 'indicadores', 'comparar'].map(destacado), [false, false, false, false], 'nada filtrado: nenhum botão destacado')
  assert.ok($$('[data-barra-dashboard] .h-7').length >= 8, 'a barra em h-7')
  // Cards
  const card = (c) => [...$(`[data-card="${c}"]`).children].map(texto).join(' ')
  assert.match(card('faturamento'), /Faturamento R\$\s?2\.300,00/)
  assert.match(card('rentabilidade'), /R\$\s?250,00/)
  assert.match(card('rentabilidade_pct'), /10,9%/)
  assert.match(card('pct_vendido'), /% vendido do estoque 40,0%/)
  assert.match(card('meses'), /Meses para vender o estoque 5,7 meses/)
  // Gráficos: só barras (nada de linha de dados), os dois de sempre, cores fixas.
  assert.deepEqual($$('[data-grafico] h3').map(texto), ['Faturamento × Rentabilidade por dia', 'Rentabilidade % × % vendido do estoque por dia'])
  assert.equal(texto($('[data-grafico="pcts"] p')), '% vendido = custo do que foi vendido ÷ (vendido + estoque que sobrou)')
  assert.equal($$('[data-grafico] path, [data-grafico] polyline').length, 0, 'nunca linha')
  assert.equal($$('[data-grafico="valores"] rect').length, 6)
  assert.deepEqual([...new Set($$('[data-grafico="valores"] rect').map((r) => r.getAttribute('fill')))], ['#7c3aed', '#16a34a'])
  assert.deepEqual([...new Set($$('[data-grafico="pcts"] rect').map((r) => r.getAttribute('fill')))], ['#2563eb', '#ea580c'])
  const zero = Number($('[data-grafico="valores"] [data-zero]').getAttribute('y1'))
  const neg = $('[data-grafico="valores"] [data-barra="1-1"]')
  assert.equal(Number(neg.getAttribute('data-valor')), -50)
  assert.ok(Math.abs(Number(neg.getAttribute('y')) - zero) < 1e-6, 'a rentabilidade negativa desce abaixo do zero')
  // % vendido do dia: 100 ÷ (400 + 600) = 10%; o 3º dia (vendido 0) = 0.
  assert.deepEqual($$('[data-grafico="pcts"] rect').filter((r) => r.getAttribute('fill') === '#ea580c').map((r) => Number(r.getAttribute('data-valor'))), [10, 30, 0])
  // Vendas por horário: fortes na cor do tema, as outras clarinhas.
  assert.equal(texto($('[data-texto-horario]')), 'Horários mais fortes: 12h, 13h, 14h, 18h, 19h, 22h (40% do valor) · mais fracos: 01h, 02h, 03h, 04h, 05h')
  assert.equal(texto($('[data-pedidos-horario]')), '345 pedidos com horário (a hora existe desde 09/11)')
  const corHora = (h) => $(`[data-hora="0-${h}"]`).getAttribute('fill')
  assert.equal(corHora(12), 'hsl(var(--primary))')
  assert.equal(corHora(3), 'hsl(var(--tema-cabecalho))')
  // Tabela: a série "total" com os melhores horários dela.
  const cabecalho = () => $$('[data-tabela-dashboard] th').map(texto)
  assert.deepEqual(cabecalho(), ['Série', 'Pedidos válidos', 'Faturamento', 'Rentabilidade', 'Rentabilidade %', '% vendido do estoque', 'Meses para vender o estoque', 'Melhores horários'])
  assert.ok($('[data-tabela-dashboard] table').classList.contains('tabela-padrao'))
  const linhas = () => $$('[data-tabela-dashboard] tbody tr').map((tr) => [...tr.cells].map(texto))
  assert.deepEqual(linhas()[0], ['Total', '9', 'R$ 2.300,00', 'R$ 250,00', '10,9%', '40,0%', '5,7 meses', '12h, 13h, 14h'])
  assert.equal(linhas().length, 1, 'sem Comparar: só a série total')
  console.log('PASS valuation-dashboard: abre em Dia/30 dias, cards, barras com zero, horário e tabela')

  // ---------- Mês no meio de uma leitura das duas: o horário que estava chegando não se perde
  {
    const antes = respostas.horario
    let contadas = 0
    respostas.horario = () => { contadas++; return horario([{ chave: 'total', nome: 'Total', horas: horas([1, 2, 3, 4, 5, 6]), melhores: [1, 2, 3] }]) }
    $('[data-acao="atualizar"]').click()
    $('[data-agrupar="mes"]').click()
    await esperar()
    assert.equal(contadas, 1)
    assert.equal(texto($('[data-serie="total"] [data-celula="melhores"]')), '01h, 02h, 03h', 'o horário que estava chegando entrou')
    assert.match(texto($('[data-grafico] h3')), /por mês$/)
    respostas.horario = antes
    await clicar($('[data-agrupar="dia"]'))
    await clicar($('[data-acao="atualizar"]'))
  }
  // ---------- Mês: relê só o Dashboard, com agrupar=mes
  chamadas.length = 0
  await clicar($('[data-agrupar="mes"]'))
  assert.deepEqual(chamadas, [`/api/financeiro/valuation/dashboard?inicio=${ini}&fim=${hoje}&agrupar=mes`])
  assert.deepEqual($$('[data-grafico] h3').map(texto), ['Faturamento × Rentabilidade por mês', 'Rentabilidade % × % vendido do estoque por mês'])
  await clicar($('[data-agrupar="dia"]'))

  // ---------- Indicadores: desmarcar tira dos gráficos; o rótulo conta
  await marcar('indicadores', 'rentabilidade')
  await marcar('indicadores', 'rentabilidade_pct')
  await fecharListas()
  assert.ok(texto($('[data-barra-dashboard]')).includes('Indicadores: 2'))
  assert.equal(destacado('indicadores'), true, 'Indicadores com menos que todos destaca')
  assert.deepEqual($$('[data-grafico] h3').map(texto), ['Faturamento por dia', '% vendido do estoque por dia'])
  await marcar('indicadores', 'rentabilidade')
  await marcar('indicadores', 'rentabilidade_pct')
  await fecharListas()
  assert.ok(texto($('[data-barra-dashboard]')).includes('Indicadores: todos'))

  // ---------- Produto: busca e o aviso; o filtro vai como chave repetida nas duas rotas
  await clicar($('[data-filtro="produto"] button'))
  assert.match(texto($('[data-filtro="produto"] [data-lista-escolha]')), /Cores, kits e salvados juntos\./)
  const busca = $('[data-filtro="produto"] [data-campo="busca"]')
  busca.value = 'f109'
  busca.dispatchEvent(new window.Event('input'))
  await esperar()
  assert.deepEqual($$('[data-filtro="produto"] [data-opcao]').map((i) => i.getAttribute('data-opcao')), ['Uranyx F109S 24.256'])
  chamadas.length = 0
  await clicar($('[data-filtro="produto"] [data-opcao="Uranyx F109S 24.256"]'), 450)
  await fecharListas()
  assert.ok(texto($('[data-filtro="produto"] button')).includes('Produto: Uranyx F109S 24.256'))
  assert.equal(destacado('produto'), true, 'com produto marcado, o botão destaca')
  assert.deepEqual(chamadas.map((u) => new URLSearchParams(u.split('?')[1]).getAll('produtos')), [['Uranyx F109S 24.256'], ['Uranyx F109S 24.256']])

  // ---------- Comparar: Produto + Plataforma, na ordem marcada; um gráfico por indicador
  respostas = {
    dash: dashComparar,
    horario: () => horario([
      { chave: 'uranyx|shopee', nome: 'Uranyx A17 Pro Max 12.128 · Shopee', horas: horas([12, 13, 18]), melhores: [12, 13, 18] },
      { chave: 'f109|ml', nome: 'Uranyx F109S 24.256 · ML', horas: horas([12, 14, 15]), melhores: [12, 14, 15] },
      { chave: 'outros', nome: 'Outros', horas: horas([10, 20, 22]), melhores: [10, 20, 22] },
    ]),
  }
  chamadas.length = 0
  await marcar('comparar', 'produto')
  await marcar('comparar', 'plataforma')
  await fecharListas()
  await esperar(450)
  assert.ok(texto($('[data-barra-dashboard]')).includes('Comparar: Produto + Plataforma'))
  assert.equal(chamadas.length, 2, 'uma leitura só depois de marcar os dois (as duas rotas)')
  for (const u of chamadas) assert.deepEqual(new URLSearchParams(u.split('?')[1]).getAll('comparar'), ['produto', 'plataforma'])
  assert.deepEqual($$('[data-grafico] h3').map(texto), ['Faturamento por dia', 'Rentabilidade por dia', 'Rentabilidade % por dia', '% vendido do estoque por dia'])
  assert.deepEqual($$('[data-grafico="faturamento"] [data-legenda] span.inline-flex').map(texto), ['Uranyx A17 Pro Max 12.128 · Shopee', 'Uranyx F109S 24.256 · ML', 'Outros'])
  assert.deepEqual([...new Set($$('[data-grafico="faturamento"] rect').map((r) => r.getAttribute('fill')))], ['#7c3aed', '#16a34a', '#9ca3af'])
  // A série sem estoque não tem barra no % vendido.
  assert.equal($$('[data-grafico="pct_vendido"] rect').filter((r) => r.getAttribute('data-barra').startsWith('1-')).length, 0)
  // Horário por série, com a mesma cor da série.
  assert.deepEqual($$('[data-legenda-horario] span.inline-flex').map(texto), ['Uranyx A17 Pro Max 12.128 · Shopee', 'Uranyx F109S 24.256 · ML', 'Outros'])
  assert.equal($('[data-hora="2-10"]').getAttribute('fill'), '#9ca3af')
  // Tabela: as séries, os melhores pela chave, e a linha Total.
  const t = linhas()
  assert.deepEqual(t.map((l) => l[0]), ['Uranyx A17 Pro Max 12.128 · Shopee', 'Uranyx F109S 24.256 · ML', 'Outros', 'Total'])
  assert.deepEqual(t.map((l) => l[7]), ['12h, 13h, 18h', '12h, 14h, 15h', '10h, 20h, 22h', '12h, 13h, 14h'])
  assert.deepEqual(t[1].slice(5, 7), ['—', '—'], '"—" quando vem null')
  assert.ok($('[data-serie="__total"]').classList.contains('font-semibold'))
  console.log('PASS valuation-dashboard: Indicadores, Produto com busca, Comparar (um gráfico por indicador, cores e legenda)')

  // ---------- Excel: as colunas da tabela (as visíveis)
  let csv = null
  window.URL.createObjectURL = (b) => { csv = b; return 'blob:x' }
  window.URL.revokeObjectURL = () => {}
  globalThis.URL.createObjectURL = window.URL.createObjectURL
  globalThis.URL.revokeObjectURL = window.URL.revokeObjectURL
  window.HTMLAnchorElement.prototype.click = function () { this.setAttribute('data-baixado', this.download) }
  await clicar($('[data-acao="excel"]'))
  const conteudo = await csv.text()
  const primeiras = conteudo.replace(/^﻿/, '').split('\n')
  assert.equal(primeiras[0], '"Série","Pedidos válidos","Faturamento","Rentabilidade","Rentabilidade %","% vendido do estoque","Meses para vender o estoque","Melhores horários"')
  assert.equal(primeiras.length, 1 + 4)
  assert.match(primeiras[4], /^"Total",/)
  // O Layout esconde uma coluna: some da tabela e do Excel.
  await clicar($('[data-layout]'))
  assert.ok(!cabecalho().includes('Melhores horários'))
  await clicar($('[data-acao="excel"]'))
  assert.ok(!(await csv.text()).includes('Melhores horários'))

  // ---------- /horario fora do ar (503): o aviso só na caixa; o Dashboard segue
  respostas.horario = () => { throw Object.assign(new Error('503'), { data: { detail: { code: 'erp_fora', message: 'Não deu para ler as vendas por horário agora. Tente de novo.' } } }) }
  await clicar($('[data-acao="atualizar"]'))
  assert.equal(texto($('[data-erro-horario]')), 'Não deu para ler as vendas por horário agora. Tente de novo.')
  assert.equal($('[data-erro]'), null, 'o Dashboard não mostra erro')
  assert.ok($$('[data-grafico]').length === 4 && $('[data-cards]'))
  assert.equal($('[data-texto-horario]'), null)

  // ---------- Datas específicas: espera o Aplicar; data invertida avisa
  respostas.horario = () => horario([])
  const sel = $('[data-filtro="data"]')
  sel.value = 'datas'
  sel.dispatchEvent(new window.Event('change'))
  await esperar()
  chamadas.length = 0
  const de = $('[data-campo="de"]')
  const ate = $('[data-campo="ate"]')
  de.value = '2026-12-10'; de.dispatchEvent(new window.Event('input'))
  ate.value = '2026-12-01'; ate.dispatchEvent(new window.Event('input'))
  await esperar(450)
  assert.deepEqual(chamadas, [], 'sem o Aplicar, nada')
  await clicar($('[data-acao="aplicar-datas"]'), 450)
  assert.equal(texto($('[data-erro-datas]')), 'A data inicial vem depois da final.')
  assert.deepEqual(chamadas, [])
  ate.value = '2026-12-17'; ate.dispatchEvent(new window.Event('input'))
  await clicar($('[data-acao="aplicar-datas"]'), 450)
  assert.equal(chamadas.length, 2)
  for (const u of chamadas) {
    const p = new URLSearchParams(u.split('?')[1])
    assert.deepEqual([p.get('inicio'), p.get('fim')], ['2026-12-10', '2026-12-17'])
  }
  console.log('PASS valuation-dashboard: Excel e Layout, horário 503 só na caixa, datas específicas com Aplicar')

  app.unmount()
  console.log('OK valuation-dashboard-m1064')
})().catch((e) => { console.error(e); process.exit(1) })
