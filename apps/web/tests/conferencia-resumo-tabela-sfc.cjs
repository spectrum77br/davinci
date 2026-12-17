// Run from apps/web: node tests/conferencia-resumo-tabela-sfc.cjs
// Conferência › Resumo, a tabela (M-429): components/ConferenciaResumoTabela.vue de verdade num DOM
// (API e larguras de mentira) e as regras do lib/conferenciaResumo.ts. Só dados FALSOS.
// M-999 (Prévia 178, 17/12/2026): cada centro (e o Geral) com 2 colunas, Afiliados | Ads, e 6 linhas.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { pretendToBeVisual: true })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
// O jsdom não desenha: a largura que rola é a que a tabela tem na tela naquela hora ("100%" = não rola).
Object.defineProperty(window.HTMLElement.prototype, 'scrollWidth', {
  get() { return Number(/(\d+)px/.exec(this.querySelector('table')?.style.width)?.[1] ?? 0) },
})
// Letra de mentira: 6px por caractere na de 12px, 5,5px na de 11px.
window.HTMLCanvasElement.prototype.getContext = () => ({
  font: '', measureText(t) { return { width: (t.length * /(\d+)px/.exec(this.font)[1]) / 2 } },
})
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
const rodar = (fonte, requerer, globais = {}) => {
  const js = ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
  const mod = {}
  new Function('exports', 'require', ...Object.keys(globais), js)(mod, requerer, ...Object.values(globais))
  return mod
}
const L = rodar(ler('lib/conferenciaResumo.ts'), () => rodar(ler('lib/conferencia.ts')))

// ---------------------------------------------------------------- textos e cores
for (const [v, tipo, texto] of [
  [1234.56, 'dinheiro', '1.234,56'], [0, 'dinheiro', '0,00'], [1442815, 'inteiro', '1.442.815'],
  [0.27, 'porcentagem', '0,27%'], [null, 'dinheiro', '—'], [null, 'inteiro', '—'], [null, 'porcentagem', '—'],
]) assert.equal(L.textoValor(v, tipo), texto)

for (const [v, unidade, bom, texto, cor] of [
  // Vendas, Impressões e Conversão: subir é bom.
  [42, '%', 'sobe', '+42,0%', 'verde'], [-4.6, '%', 'sobe', '−4,6%', 'vermelho'], [0.47, 'p.p.', 'sobe', '+0,47 p.p.', 'verde'],
  // % investimento / vendas: subir é ruim.
  [0.47, 'p.p.', 'desce', '+0,47 p.p.', 'vermelho'], [-1.16, 'p.p.', 'desce', '−1,16 p.p.', 'verde'],
  // Investimento: sem cor.
  [17.9, '%', 'neutro', '+17,9%', 'nenhuma'], [-100, '%', 'neutro', '−100,0%', 'nenhuma'],
  // Empate sem sinal nem cor (o -0 vem do arredondamento do servidor) e sem dado.
  [0, '%', 'sobe', '0,0%', 'nenhuma'], [-0, 'p.p.', 'sobe', '0,00 p.p.', 'nenhuma'], [0.004, 'p.p.', 'desce', '0,00 p.p.', 'nenhuma'],
  [null, '%', 'sobe', '—', 'nenhuma'], [null, 'p.p.', 'desce', '—', 'nenhuma'],
]) {
  assert.equal(L.textoVariacao(v, unidade), texto)
  assert.equal(L.corVariacao(v, unidade, bom), cor, `${texto} ${bom}`)
}

// ---------------------------------------------------------------- resposta de mentira (contrato da M-426)
const CENTROS = [{ id: 'id-celular', nome: 'Celular' }, { id: 'id-eletro', nome: 'Eletro' }, { id: 'id-mala', nome: 'Mala' }]
// As 10 linhas do servidor (apps/api/app/services/conferencia_shopee/resumo.py, LINHAS), na ordem.
const LINHAS = [
  ['vendas_afiliados', 'Vendas afiliados (R$)', 'dinheiro', 'sobe'], ['vendas_ads', 'Vendas Ads (R$)', 'dinheiro', 'sobe'],
  ['impressoes_afiliados', 'Impressões afiliados', 'inteiro', 'sobe'], ['impressoes_ads', 'Impressões Ads', 'inteiro', 'sobe'],
  ['conversao_afiliados', 'Conversão afiliados', 'porcentagem', 'sobe'], ['conversao_ads', 'Conversão Ads', 'porcentagem', 'sobe'],
  ['invest_afiliados', 'Investimento afiliados (R$)', 'dinheiro', 'neutro'], ['invest_ads', 'Investimento Ads (R$)', 'dinheiro', 'neutro'],
  ['pct_investimento', '% investimento / vendas', 'porcentagem', 'desce'], ['vendas_periodo', 'Vendas no período (R$)', 'dinheiro', 'sobe'],
]
// As 6 da tela com centro marcado (M-999).
const TELA = ['Vendas (R$)', 'Impressões', 'Conversão', 'Investimento (R$)', '% investimento / vendas', 'Vendas no período (R$)']
const MODOS = {
  diario: [['29/11', '30/11', '01/12', '02/12'], 'Variação (02/12 × 01/12)'],
  semanal: [['01/11 a 07/11', '08/11 a 14/11', '15/11 a 21/11', '22/11 a 28/11'], 'Variação (22/11–28/11 × 15/11–21/11)'],
  quinzenal: [['01/10 a 15/10', '16/10 a 31/10', '01/11 a 15/11', '16/11 a 30/11'], 'Variação (16/11–30/11 × 01/11–15/11)'],
  mensal: [['ago/2026', 'set/2026', 'out/2026', 'nov/2026'], 'Variação (nov/2026 × out/2026)'],
}
function resposta(url, vezes = 1) {
  const q = new URL(url, 'http://x').searchParams
  const centros = q.has('centros') ? CENTROS.filter((c) => q.get('centros').split(',').includes(c.id)) : CENTROS
  const vazio = q.get('plataforma') === 'tiktok' || !centros.length
  const porCentro = (f) => Object.fromEntries([...centros.map((c) => c.id), 'geral'].map((id, i) => [id, vazio ? null : f(i)]))
  return {
    plataforma: q.get('plataforma'), modo: q.get('modo'), centros, fora: [],
    atualizado_texto: vazio ? 'Atualizado em —' : `Atualizado: ${q.get('plataforma')} ${q.get('modo')}`,
    periodos: MODOS[q.get('modo')][0].map((rotulo) => ({ rotulo })), variacao_rotulo: MODOS[q.get('modo')][1],
    // Afiliados (linha par) e Ads (ímpar) com números e Variações diferentes, para saber de quem é cada metade.
    linhas: LINHAS.map(([chave, rotulo, tipo, bom], n) => ({
      chave, rotulo, tipo, bom,
      // Cada número diferente dos outros: a linha nas centenas, o período nas dezenas, o centro nas unidades.
      valores: [0, 1, 2, 3].map((p) => porCentro((i) => (tipo === 'porcentagem' ? 1.5 + n / 100 : 1000 * vezes + 100 * n) + 10 * p + i)),
      variacao: { unidade: tipo === 'porcentagem' ? 'p.p.' : '%', valores: porCentro((i) => (n % 2 ? [-1.5, 3, null, 0] : [5.5, null, 0, -2.5])[i]) },
    })),
  }
}

// ---------------------------------------------------------------- as linhas da tela (M-999)
{
  const r = resposta('/?plataforma=shopee&modo=semanal')
  const tela = L.linhasDaTela(r)
  assert.deepEqual(L.METADES, ['Afiliados', 'Ads'])
  assert.deepEqual(tela.map((l) => l.rotulo), TELA)
  assert.deepEqual(tela.map((l) => l.metades.map((m) => m.chave)), [
    ['vendas_afiliados', 'vendas_ads'], ['impressoes_afiliados', 'impressoes_ads'], ['conversao_afiliados', 'conversao_ads'],
    ['invest_afiliados', 'invest_ads'], ['pct_investimento'], ['vendas_periodo'],
  ], 'Afiliados à esquerda; % e Vendas no período sozinhas')
  // Cada metade é a linha do servidor inteira (tipo, bom, valores, variação), a mesma.
  for (const l of tela) for (const m of l.metades) assert.equal(m, r.linhas.find((x) => x.chave === m.chave))
  assert.equal(new Set(tela.map((l) => l.chave)).size, 6)
  // Nenhum centro marcado: as 10 de antes, como vieram.
  assert.deepEqual(
    L.linhasDaTela(resposta('/?plataforma=shopee&modo=semanal&centros=')).map((l) => [l.chave, l.rotulo, l.metades.length]),
    LINHAS.map(([chave, rotulo]) => [chave, rotulo, 1]),
  )
  // Par que veio pela metade e linha que a tela não conhece: sozinhas, com o nome delas, sem sumir.
  const outra = { ...r, linhas: [...r.linhas.filter((l) => l.chave !== 'vendas_ads'), { ...r.linhas[9], chave: 'nova', rotulo: 'Nova' }] }
  assert.deepEqual(L.linhasDaTela(outra).map((l) => `${l.rotulo}:${l.metades.length}`), [
    'Impressões:2', 'Conversão:2', 'Investimento (R$):2',
    'Vendas afiliados (R$):1', '% investimento / vendas:1', 'Vendas no período (R$):1', 'Nova:1',
  ])
}

// ---------------------------------------------------------------- larguras
{
  const medir = (t, letra) => (t.length * letra) / 2
  const r = resposta('/?plataforma=shopee&modo=mensal', 1000)
  const total = (m) => m.metrica + [...m.periodo, ...m.periodo, ...m.periodo, ...m.periodo, ...m.variacao].reduce((a, b) => a + b)
  const folgada = L.medidasDoResumo(r, 5000, medir)
  // 3 centros e o Geral: 8 colunas em cada período e na Variação (M-999).
  assert.deepEqual([folgada.letra, folgada.grupo, folgada.largura, folgada.periodo.length, folgada.variacao.length], [12, 16, null, 8, 8])
  assert.ok(total(folgada) <= 5000 && total(folgada) > 5000 - 40, 'a sobra repartida igual (5 grupos × 8 colunas), o resto da divisão na Métrica')
  // A mesma tabela cada vez mais apertada: recuos menores, depois letra 11px; por fim rola, no tamanho normal.
  const natural = L.medidasDoResumo(r, 700, medir)
  assert.deepEqual([natural.letra, natural.grupo, natural.largura], [12, 16, total(natural)])
  const passos = []
  for (let w = natural.largura; w > 700; w--) {
    const m = L.medidasDoResumo(r, w, medir)
    if (m.largura === null) assert.ok(total(m) <= w, `cabe em ${w}`)
    const passo = `${m.letra}/${m.grupo}${m.largura ? ' rola' : ''}`
    if (passos.at(-1) !== passo) passos.push(passo)
  }
  assert.deepEqual(passos, ['12/16', '12/8', '11/16', '11/8', '12/16 rola'])
  // Um centro só: o título do período e o da Variação cabem nas 2 colunas dele (rolando: sem sobra, lado 4 e recuo 16).
  const um = L.medidasDoResumo(resposta('/?plataforma=shopee&modo=semanal&centros=id-mala'), 100, medir)
  assert.deepEqual([um.periodo.length, um.variacao.length, um.grupo], [2, 2, 16])
  assert.ok(um.periodo[0] + um.periodo[1] >= medir(MODOS.semanal[0][3], 11) + 8 + 16)
  const precisa = Math.ceil(medir(MODOS.semanal[1], 11)) + 8 + 16
  assert.ok(um.variacao[0] + um.variacao[1] >= precisa && um.variacao[0] + um.variacao[1] <= precisa + 1, 'a falta do título repartida')

  // Cada regra com uma letra de mentira: todo texto mede 10, menos os de `grandes`. Rolando (disponível 1):
  // o mais folgado, lado 4 e recuo 16, sem sobra. Coluna sozinha = 10 + 2 × 4 = 18.
  const base = resposta('/?plataforma=shopee&modo=semanal')
  const mede = (resp, grandes = {}, disponivel = 1) => L.medidasDoResumo(resp, disponivel, (t) => grandes[t] ?? 10)
  const cru = mede(base)
  assert.deepEqual(cru.periodo, [34, 18, 18, 18, 18, 18, 18, 18], 'o recuo do grupo só no Afiliados do 1º centro')
  assert.deepEqual(cru.variacao, cru.periodo)
  // A Métrica fora do celular (640 ou mais) e rolando (um título que não cabe): lado 4.
  const metrica = (resp, grandes) => mede(resp, { [MODOS.semanal[1]]: 5000, ...grandes }, 640).metrica
  assert.equal(metrica(base), 8 + 18)
  // Cada metade cabe o rótulo dela (Afiliados | Ads).
  assert.deepEqual(mede(base, { Afiliados: 50 }).periodo, [74, 18, 58, 18, 58, 18, 58, 18])
  assert.deepEqual(mede(base, { Ads: 50 }).variacao, [34, 58, 18, 58, 18, 58, 18, 58])
  // E os números dos pares dela: 1.111,00 = Vendas Ads do Eletro no 2º período; só a coluna dele cresce, nos 4.
  assert.deepEqual(mede(base, { '1.111,00': 60 }).periodo, [34, 18, 18, 68, 18, 18, 18, 18])
  // O par cabe a célula só (1.931,00 = Vendas no período do Eletro no 4º) e o nome do centro: o que falta, metade em cada.
  assert.deepEqual(mede(base, { '1.931,00': 60 }).periodo, [34, 18, 34, 34, 18, 18, 18, 18])
  assert.deepEqual(mede(base, { '1.931,00': 60 }).variacao, cru.variacao, 'a Variação mede os textos dela')
  // Na Variação: a do % investimento / vendas do Eletro (só ela com +7,77 p.p.); (69 − 36) ÷ 2 = 16,5 → 17.
  const comPct = {
    ...base,
    linhas: base.linhas.map((l) => (l.chave !== 'pct_investimento' ? l
      : { ...l, variacao: { ...l.variacao, valores: { ...l.variacao.valores, 'id-eletro': 7.77 } } })),
  }
  assert.deepEqual(mede(comPct, { '+7,77 p.p.': 61 }).variacao, [34, 18, 35, 35, 18, 18, 18, 18])
  assert.deepEqual(mede(comPct, { '+7,77 p.p.': 61 }).periodo, cru.periodo)
  assert.deepEqual(mede(base, { Eletro: 50 }).periodo, [34, 18, 29, 29, 18, 18, 18, 18])
  // O título do período cabe na soma das 8: (508 − 144) ÷ 8 = 45,5 → 46 em cada.
  assert.deepEqual(mede(base, { [MODOS.semanal[0][2]]: 500 }).periodo, [80, 64, 64, 64, 64, 64, 64, 64])
  // A Métrica mede os 6 nomes da tela; com 1 centro, também o nome dele; no celular, 112.
  assert.equal(metrica(base, { 'Vendas no período (R$)': 200 }), 8 + 208)
  assert.equal(metrica(base, { 'Vendas afiliados (R$)': 300 }), 8 + 18, 'o nome do servidor não aparece')
  assert.equal(metrica(base, { Mala: 300 }), 8 + 18, '2 ou mais centros: o nome fica sobre o par')
  const mala = resposta('/?plataforma=shopee&modo=semanal&centros=id-mala')
  assert.equal(metrica(mala, { Mala: 300 }), 8 + 308)
  assert.deepEqual(mede(mala, { Mala: 300 }).periodo, [34, 18], '1 centro: o nome não alarga o par')
  assert.equal(mede(mala, { Mala: 300 }, 639).metrica, 112, 'no celular')
  // Nenhum centro: as 10 de antes na Métrica, nenhuma coluna.
  const nenhum = mede(resposta('/?plataforma=shopee&modo=semanal&centros='), { 'Vendas afiliados (R$)': 300 }, 1000)
  assert.deepEqual([nenhum.metrica, nenhum.periodo, nenhum.variacao, nenhum.largura], [8 + 308, [], [], null])
  // O Geral em negrito, nos números e na Variação.
  const negritos = new Set()
  L.medidasDoResumo(base, 1, (t, _, negrito) => { if (negrito) negritos.add(t); return 10 })
  assert.ok(negritos.has('1.033,00') && negritos.has('−2,5%') && negritos.has('1.933,00'), 'Geral')
  assert.ok(!negritos.has('1.030,00') && !negritos.has('−1,5%'), 'Celular')
  // Cabe: a sobra repartida pelas 40 colunas (5 grupos × 4 centros × 2). 26 + 5 × 160 = 826; (1000 − 826) ÷ 40 = 4.
  const sobrou = mede(base, {}, 1000)
  assert.deepEqual([sobrou.largura, sobrou.periodo, sobrou.variacao], [null, [38, 22, 22, 22, 22, 22, 22, 22], [38, 22, 22, 22, 22, 22, 22, 22]])
}

// ---------------------------------------------------------------- o componente
const REL = 'components/ConferenciaResumoTabela.vue'
const { descriptor, errors } = parse(ler(REL), { filename: REL })
assert.deepEqual(errors, [])
const codigo = compileScript(descriptor, { id: 'resumo', inlineTemplate: true }).content
let chamadas, responder
const Tabela = rodar(codigo, (nome) => {
  if (nome === '~/lib/conferenciaResumo') return L
  if (nome === '~/lib/apiError') return rodar(ler('lib/apiError.ts'))
  if (nome === 'lucide-vue-next') return { AlertTriangle: { render: () => null } }
  if (nome === '@vueuse/core') return { useResizeObserver: (el, f) => Vue.watch(el, (e) => e && f([{ contentRect: { width: 1622 } }])) }
  return require(nome)
}, { useApi: () => ({ api: (url) => { chamadas.push(url); return responder(url) } }) }).default

const esperar = async () => { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() }
async function montar(iniciais, resp = async (url) => resposta(url)) {
  chamadas = []
  responder = resp
  const props = Vue.reactive({ plataforma: 'shopee', modo: 'semanal', ...iniciais })
  const textos = []
  const instancia = Vue.ref(null)
  const el = document.createElement('div')
  const app = Vue.createApp({ render: () => Vue.h(Tabela, { ...props, ref: instancia, onAtualizado: (t) => textos.push(t) }) })
  app.config.warnHandler = (m) => { throw new Error(m) }
  app.mount(el)
  await esperar()
  const linhas = (parte) => [...el.querySelectorAll(`${parte} tr`)].map((tr) => [...tr.cells].map((c) => c.textContent.trim()))
  return { el, props, textos, linhas, instancia, fechar: () => app.unmount() }
}

// Cada célula com as colunas que ocupa (o colspan conta), sem a Métrica: [de, ate).
function celulas(tr) {
  let x = 0
  return [...tr.cells].filter((c) => !c.classList.contains('metrica')).map((c) => ({ c, de: x, ate: (x += c.colSpan) }))
}
// M-915: 1 = coluna cinza. Em cada linha do cabeçalho (2 ou 3) e do corpo, coluna a coluna: todas iguais.
const cada = (grupos, n) => grupos.flatMap((v) => Array(n).fill(v))
function faixas(el) {
  const cinzas = (tr) => celulas(tr).flatMap(({ c, de, ate }) => Array(ate - de).fill(c.classList.contains('faixa') ? 1 : 0))
  for (const c of el.querySelectorAll('.metrica')) assert.ok(!c.classList.contains('faixa'), 'a Métrica não muda')
  // As classes bg-azul, vermelha, rosa e verde deixam a célula fora da linha com o mouse (globals.css).
  for (const c of el.querySelectorAll('.faixa')) assert.doesNotMatch(c.className, /bg-/)
  const todas = [...el.querySelectorAll('thead tr, tbody tr')].map(cinzas)
  for (const l of todas) assert.deepEqual(l, todas[0], 'o período inteiro, em todas as linhas, inclusive as de colspan')
  return todas[0]
}
// O recuo do grupo (classe inicio): a coluna onde ele está em cada linha (título, 1º centro, Afiliados dele, célula só dele).
function inicios(el) {
  const todas = [...el.querySelectorAll('thead tr, tbody tr')]
    .map((tr) => celulas(tr).filter(({ c }) => c.classList.contains('inicio')).map(({ de }) => de))
  for (const l of todas) assert.deepEqual(l, todas[0], 'na 1ª célula de cada período, em toda linha')
  return todas[0]
}

;(async () => {
  // O cinza e o traço entre as linhas do cabeçalho (agora 3) vêm do <style> do componente.
  {
    const css = descriptor.styles.map((s) => s.content).join('\n')
    assert.match(css, /\.resumo \.faixa \{ background-color: rgb\(247, 248, 250\); \}/)
    assert.match(css, /\.resumo > thead > tr:not\(:last-child\) > \.faixa \{ border-bottom-color: rgb\(247, 248, 250\); \}/)
    assert.doesNotMatch(css, /tr:first-child > \.faixa/)
  }
  const BASE = '/api/marketing/conferencia-shopee/resumo?'
  // Os 4 modos: períodos do mais antigo ao mais novo e a Variação; os 3 centros e o Geral embaixo de cada
  // um; Afiliados | Ads embaixo de cada centro (M-999).
  const t = await montar({})
  for (const modo of Object.keys(MODOS)) {
    t.props.modo = modo
    await esperar()
    const [alto, meio, baixo] = t.linhas('thead')
    assert.deepEqual(alto, ['Métrica', ...MODOS[modo][0], MODOS[modo][1]], modo)
    assert.deepEqual(meio, Array(5).fill(['Celular', 'Eletro', 'Mala', 'Geral']).flat())
    assert.deepEqual(baixo, Array(20).fill(['Afiliados', 'Ads']).flat())
    assert.equal(chamadas.at(-1), `${BASE}plataforma=shopee&modo=${modo}`, 'sem a prop: todos os centros')
    assert.equal(t.textos.at(-1), `Atualizado: shopee ${modo}`)
    // M-915: os períodos alternam branco e cinza; a Variação é o próximo da sequência (o 5º: branca).
    assert.deepEqual(faixas(t.el), cada([0, 1, 0, 1, 0], 8), `${modo}: faixas`)
    assert.deepEqual(inicios(t.el), [0, 8, 16, 24, 32], `${modo}: recuo`)
  }
  // A Métrica nas 3 linhas do cabeçalho; o período sobre as 8 colunas dele, o centro sobre as 2 dele.
  assert.deepEqual([...t.el.querySelectorAll('thead tr')].map((tr) => [...tr.cells].map((c) => c.colSpan)), [
    [1, 8, 8, 8, 8, 8], Array(20).fill(2), Array(40).fill(1),
  ])
  assert.equal(t.el.querySelector('thead .metrica').rowSpan, 3)
  assert.equal(t.el.querySelectorAll('thead .metrica').length, 1)
  const corpo = t.linhas('tbody')
  assert.deepEqual(corpo.map((l) => l[0]), TELA, 'as 6 linhas, na ordem')
  assert.deepEqual(corpo.map((l) => l.length), [41, 41, 41, 41, 21, 21], '1 + 5 grupos × 8 nos pares; × 4 nas de célula só')
  // Vendas no 1º período: Celular Afiliados | Ads, Eletro Afiliados | Ads, Mala, Geral (Afiliados sempre à esquerda).
  assert.deepEqual(corpo[0].slice(1, 9), ['1.000,00', '1.100,00', '1.001,00', '1.101,00', '1.002,00', '1.102,00', '1.003,00', '1.103,00'])
  // Impressões no último período e a Variação: cada metade com a dela.
  assert.deepEqual(corpo[1].slice(25), [
    '1.230', '1.330', '1.231', '1.331', '1.232', '1.332', '1.233', '1.333',
    '+5,5%', '−1,5%', '—', '+3,0%', '0,0%', '—', '−2,5%', '0,0%',
  ])
  assert.deepEqual(corpo[2].slice(1, 3).concat(corpo[2].slice(33, 35)), ['1,54%', '1,55%', '+5,50 p.p.', '−1,50 p.p.'], 'Conversão')
  // % investimento / vendas e Vendas no período: uma célula por centro, também na Variação.
  assert.deepEqual(corpo[4].slice(1, 5), ['1,58%', '2,58%', '3,58%', '4,58%'], 'um número por centro')
  assert.deepEqual(corpo[4].slice(17), ['+5,50 p.p.', '—', '0,00 p.p.', '−2,50 p.p.'])
  assert.deepEqual(corpo[5].slice(13), ['1.930,00', '1.931,00', '1.932,00', '1.933,00', '−1,5%', '+3,0%', '—', '0,0%'])
  assert.ok(!/R\$ \d/.test(t.el.textContent), 'célula sem "R$"')
  const tds = (n) => [...t.el.querySelectorAll('tbody tr')[n].querySelectorAll('td')]
  for (const n of [0, 1, 2, 3]) assert.ok(tds(n).every((c) => c.colSpan === 1 && !c.hasAttribute('colspan')), `par ${n}: 1 coluna cada`)
  for (const n of [4, 5]) assert.ok(tds(n).every((c) => c.colSpan === 2), `célula só ${n}: colspan 2, também na Variação`)
  // Geral em negrito nas 2 células e na única, também na Variação; a cor só nela, pela linha de cada metade.
  assert.deepEqual(tds(0).flatMap((c, i) => (c.classList.contains('font-bold') ? [i] : [])), [6, 7, 14, 15, 22, 23, 30, 31, 38, 39])
  assert.deepEqual(tds(5).flatMap((c, i) => (c.classList.contains('font-bold') ? [i] : [])), [3, 7, 11, 15, 19])
  const cores = (n) => tds(n).map((c) => /text-(emerald|red)-600/.exec(c.className)?.[1])
  assert.deepEqual(cores(0).slice(32), ['emerald', 'red', undefined, 'emerald', undefined, undefined, 'red', undefined])
  assert.deepEqual(cores(2).slice(32), ['emerald', 'red', undefined, 'emerald', undefined, undefined, 'red', undefined], 'Conversão em p.p.')
  assert.deepEqual(cores(4).slice(16), ['red', undefined, undefined, 'emerald'], '% investimento / vendas ao contrário')
  assert.deepEqual(cores(5).slice(16), ['red', 'emerald', undefined, undefined], 'Vendas no período')
  assert.ok(cores(3).every((c) => !c), 'Investimento sem cor')
  for (const n of [0, 1, 2]) assert.ok(cores(n).slice(0, 32).every((c) => !c), 'os períodos sem cor')
  for (const n of [4, 5]) assert.ok(cores(n).slice(0, 16).every((c) => !c), 'os períodos sem cor')
  // A mesma largura para o mesmo centro nos 4 períodos: 1 + 5 × 8 colunas.
  const cols = [...t.el.querySelectorAll('col')].map((c) => c.style.width)
  assert.equal(cols.length, 41)
  for (const p of [9, 17, 25]) assert.deepEqual(cols.slice(p, p + 8), cols.slice(1, 9))

  // 2 centros: com Geral. 1: sem, e o nome dele embaixo da Métrica. Nenhum (`centros=` vazio): só a Métrica.
  t.props.centros = ['id-celular', 'id-mala']
  await esperar()
  assert.equal(new URL(chamadas.at(-1), 'http://x').searchParams.get('centros'), 'id-celular,id-mala')
  assert.deepEqual(t.linhas('thead')[1].slice(0, 4), ['Celular', 'Mala', 'Geral', 'Celular'])
  assert.deepEqual(t.linhas('thead')[2].length, 30)
  assert.deepEqual(faixas(t.el), cada([0, 1, 0, 1, 0], 6), '2 centros')
  assert.deepEqual(inicios(t.el), [0, 6, 12, 18, 24])
  const antes = chamadas.length
  t.props.centros = ['id-celular', 'id-mala']
  await esperar()
  assert.equal(chamadas.length, antes, 'lista nova com os mesmos centros não lê de novo')
  t.props.centros = ['id-mala']
  await esperar()
  assert.deepEqual(t.linhas('thead'), [
    ['Métrica', ...MODOS.mensal[0], MODOS.mensal[1]],
    ['Mala', ...Array(5).fill(['Afiliados', 'Ads']).flat()],
  ])
  {
    const [metrica, nome] = t.el.querySelectorAll('thead .metrica')
    assert.ok(!metrica.hasAttribute('rowspan'), '1 centro: a Métrica sem rowspan')
    assert.equal(nome.textContent.trim(), 'Mala')
    assert.doesNotMatch(nome.className, /bg-/, 'o nome do centro com o fundo do cabeçalho')
    assert.equal(nome.parentElement, t.el.querySelectorAll('thead tr')[1])
  }
  assert.deepEqual([...t.el.querySelectorAll('thead tr')[0].cells].map((c) => c.colSpan), [1, 2, 2, 2, 2, 2])
  assert.deepEqual(faixas(t.el), cada([0, 1, 0, 1, 0], 2), '1 centro')
  assert.deepEqual(inicios(t.el), [0, 2, 4, 6, 8])
  assert.deepEqual(t.linhas('tbody').map((l) => l.length), [11, 11, 11, 11, 6, 6])
  assert.equal([...t.el.querySelectorAll('col')].length, 11)
  t.props.centros = []
  await esperar()
  assert.match(chamadas.at(-1), /&centros=$/)
  assert.deepEqual(t.linhas('thead'), [['Métrica', '']])
  assert.deepEqual(t.linhas('tbody').map((l) => l.join('')), LINHAS.map((l) => l[1]), 'as 10 linhas de antes, sem número')
  assert.ok([...t.el.querySelectorAll('tbody tr')].every((tr) => tr.cells.length === 2 && tr.cells[1].textContent === ''))
  t.fechar()

  // O exemplo do texto da M-999: Celular, Shopee, 06/12 a 12/12, com a Variação sobre 29/11 a 05/12.
  const REAL = {
    vendas_afiliados: [160740.03, 24.3], vendas_ads: [425361.26, 45.8],
    impressoes_afiliados: [null, null], impressoes_ads: [1343707, 95.6],
    conversao_afiliados: [0.28, 0.08], conversao_ads: [0.95, -0.18],
    invest_afiliados: [5314.57, 28.5], invest_ads: [7985.73, 69.8],
    pct_investimento: [3.16, 0.19], vendas_periodo: [420638.24, 41.6],
  }
  const real = await montar({ centros: ['id-celular'] }, async (url) => {
    const r = resposta(url)
    return {
      ...r,
      periodos: ['15/11 a 21/11', '22/11 a 28/11', '29/11 a 05/12', '06/12 a 12/12'].map((rotulo) => ({ rotulo })),
      variacao_rotulo: 'Variação (06/12–12/12 × 29/11–05/12)',
      linhas: r.linhas.map((l) => ({
        ...l,
        valores: [...l.valores.slice(0, 3), { 'id-celular': REAL[l.chave][0], geral: REAL[l.chave][0] }],
        variacao: { ...l.variacao, valores: { 'id-celular': REAL[l.chave][1], geral: REAL[l.chave][1] } },
      })),
    }
  })
  assert.deepEqual(real.linhas('thead')[1].slice(0, 3), ['Celular', 'Afiliados', 'Ads'])
  assert.deepEqual(real.linhas('tbody').map((l) => [l[0], ...l.slice(l.length === 11 ? 7 : 4)]), [
    ['Vendas (R$)', '160.740,03', '425.361,26', '+24,3%', '+45,8%'],
    ['Impressões', '—', '1.343.707', '—', '+95,6%'],
    ['Conversão', '0,28%', '0,95%', '+0,08 p.p.', '−0,18 p.p.'],
    ['Investimento (R$)', '5.314,57', '7.985,73', '+28,5%', '+69,8%'],
    ['% investimento / vendas', '3,16%', '+0,19 p.p.'],
    ['Vendas no período (R$)', '420.638,24', '+41,6%'],
  ])
  const coresReais = [...real.el.querySelectorAll('tbody tr')].map((tr) => {
    const tds = [...tr.querySelectorAll('td')]
    return tds.slice(tds.length === 10 ? 8 : 4).map((c) => /text-(emerald|red)-600/.exec(c.className)?.[1] ?? '')
  })
  assert.deepEqual(coresReais, [['emerald', 'emerald'], ['', 'emerald'], ['emerald', 'red'], ['', ''], ['red'], ['emerald']])
  real.fechar()

  // A cor de cada metade pelo "bom" da linha dela (aqui, de mentira, o Vendas Ads ao contrário): −1,5% fica verde.
  const avesso = await montar({}, async (url) => {
    const r = resposta(url)
    return { ...r, linhas: r.linhas.map((l) => (l.chave === 'vendas_ads' ? { ...l, bom: 'desce' } : l)) }
  })
  const coresAvesso = [...avesso.el.querySelector('tbody tr').querySelectorAll('td')].slice(32).map((c) => /text-(emerald|red)-600/.exec(c.className)?.[1])
  assert.deepEqual(coresAvesso, ['emerald', 'emerald', undefined, 'red', undefined, undefined, 'red', undefined])
  avesso.fechar()

  // Rola de lado (números que não cabem): abre no fim, também ao trocar de plataforma e no "Tentar de novo".
  let cair = false
  const g = await montar({}, async (url) => { if (cair) throw new Error('caiu'); return resposta(url, 1e6) })
  const noFim = (quando) => {
    const { scrollLeft, scrollWidth } = g.el.querySelector('table').parentElement
    assert.ok(scrollWidth > 1622, 'não cabe')
    assert.equal(scrollLeft, scrollWidth, quando)
  }
  noFim('ao abrir')
  g.props.plataforma = 'ml'
  await esperar()
  noFim('ao trocar de plataforma')
  cair = true
  g.props.modo = 'mensal'
  await esperar()
  cair = false
  g.el.querySelector('button').dispatchEvent(new window.Event('click'))
  await esperar()
  noFim('depois do "Tentar de novo"')
  g.fechar()

  // M-915: com 3 períodos, a Variação seria o 4º da sequência: cinza.
  const tres = await montar({}, async (url) => {
    const r = resposta(url)
    return { ...r, periodos: r.periodos.slice(1), linhas: r.linhas.map((l) => ({ ...l, valores: l.valores.slice(1) })) }
  })
  assert.deepEqual(faixas(tres.el), cada([0, 1, 0, 1], 8))
  assert.deepEqual(tres.linhas('tbody').map((l) => l.length), [33, 33, 33, 33, 17, 17])
  tres.fechar()

  // TikTok: a mesma rota e nenhuma outra; tudo "—", com os centros marcados.
  const tk = await montar({ plataforma: 'tiktok' })
  assert.deepEqual(chamadas, [`${BASE}plataforma=tiktok&modo=semanal`])
  assert.deepEqual(tk.linhas('thead')[1].slice(0, 4), ['Celular', 'Eletro', 'Mala', 'Geral'])
  assert.deepEqual(tk.linhas('tbody').map((l) => l.length), [41, 41, 41, 41, 21, 21], '41 nos pares, 21 nas de célula só')
  assert.ok(tk.linhas('tbody').every((l) => l.slice(1).every((c) => c === '—')))
  assert.equal(tk.textos.at(-1), 'Atualizado em —')
  tk.fechar()

  // Resposta atrasada de outro modo ou plataforma não entra; a tabela de outra plataforma sai na hora.
  const fila = []
  const r = await montar({}, (url) => new Promise((ok, falha) => fila.push({ ok: () => ok(resposta(url)), falha })))
  assert.equal(r.el.querySelectorAll('[aria-busy="true"] > .animate-pulse').length, 9, 'esqueleto: 3 do cabeçalho e 6 linhas')
  fila[0].ok()
  await esperar()
  r.props.modo = 'diario'
  await esperar()
  assert.ok(r.el.querySelector('.opacity-60 table'), 'lendo o outro modo: a tabela fica apagada')
  r.props.plataforma = 'ml'
  await esperar()
  assert.equal(r.el.querySelector('table'), null)
  assert.equal(r.textos.at(-1), 'Atualizado em —')
  r.props.modo = 'mensal'
  await esperar()
  fila[3].ok()
  await esperar()
  fila[1].ok()
  fila[2].falha(new Error('atrasada'))
  await esperar()
  assert.deepEqual(r.linhas('thead')[0].slice(1, 5), MODOS.mensal[0])
  assert.equal(r.textos.at(-1), 'Atualizado: ml mensal')
  assert.equal(r.el.querySelector('.opacity-60'), null)
  // Releitura pedida por quem monta: se falha, a tabela lida continua.
  void r.instancia.value.ler()
  fila[4].falha(new Error('caiu'))
  await esperar()
  assert.deepEqual(r.linhas('thead')[0].slice(1, 5), MODOS.mensal[0])

  // Erro da rota em outro modo: sai a tabela, fica o aviso; "Tentar de novo" lê outra vez.
  r.props.modo = 'semanal'
  await esperar()
  fila[5].falha({ data: { detail: { code: 'forbidden' } } })
  await esperar()
  assert.equal(r.el.querySelector('table'), null)
  assert.match(r.el.textContent, /Não consegui carregar o Resumo agora\.[\s\S]*Sem permissão para ver o Marketing\./)
  assert.equal(r.textos.at(-1), 'Atualizado em —')
  r.el.querySelector('button').dispatchEvent(new window.Event('click'))
  await esperar()
  fila[6].ok()
  await esperar()
  assert.deepEqual(r.linhas('thead')[0].slice(1, 5), MODOS.semanal[0])
  r.fechar()

  console.log('conferencia-resumo-tabela-sfc: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
