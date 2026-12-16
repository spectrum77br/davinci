// Run from apps/web: node tests/conferencia-resumo-tabela-sfc.cjs
// Conferência › Resumo, a tabela (M-429): components/ConferenciaResumoTabela.vue de verdade num DOM
// (API e larguras de mentira) e as regras do lib/conferenciaResumo.ts. Só dados FALSOS.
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
const LINHAS = [
  ['Vendas afiliados (R$)', 'dinheiro', 'sobe'], ['Vendas Ads (R$)', 'dinheiro', 'sobe'],
  ['Impressões afiliados', 'inteiro', 'sobe'], ['Impressões Ads', 'inteiro', 'sobe'],
  ['Conversão afiliados', 'porcentagem', 'sobe'], ['Conversão Ads', 'porcentagem', 'sobe'],
  ['Investimento afiliados (R$)', 'dinheiro', 'neutro'], ['Investimento Ads (R$)', 'dinheiro', 'neutro'],
  ['% investimento / vendas', 'porcentagem', 'desce'], ['Vendas no período (R$)', 'dinheiro', 'sobe'],
]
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
    linhas: LINHAS.map(([rotulo, tipo, bom], n) => ({
      chave: `l${n}`, rotulo, tipo, bom,
      valores: [0, 1, 2, 3].map((p) => porCentro((i) => (tipo === 'porcentagem' ? 1.5 : 1000 * vezes) + p + i)),
      variacao: { unidade: tipo === 'porcentagem' ? 'p.p.' : '%', valores: porCentro((i) => [5.5, null, 0, -2.5][i]) },
    })),
  }
}

// ---------------------------------------------------------------- larguras
{
  const medir = (t, letra) => (t.length * letra) / 2
  const r = resposta('/?plataforma=shopee&modo=mensal', 1000)
  const total = (m) => m.metrica + [...m.periodo, ...m.periodo, ...m.periodo, ...m.periodo, ...m.variacao].reduce((a, b) => a + b)
  const folgada = L.medidasDoResumo(r, 5000, medir)
  assert.deepEqual([folgada.letra, folgada.grupo, folgada.largura, folgada.periodo.length], [12, 16, null, 4])
  assert.ok(total(folgada) <= 5000 && total(folgada) > 5000 - 20, 'a sobra repartida igual, o resto da divisão na Métrica')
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
  // Um centro só: o título do período e o da Variação cabem na coluna.
  const um = L.medidasDoResumo(resposta('/?plataforma=shopee&modo=semanal&centros=id-mala'), 700, medir)
  assert.ok(um.variacao[0] >= medir(MODOS.semanal[1], 11) + 8 + 16 && um.periodo[0] >= medir(MODOS.semanal[0][0], 11) + 8 + 16)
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

// M-915: 1 = célula cinza. Nas 2 linhas do cabeçalho e no corpo (todas as linhas iguais), sem a Métrica.
const cada = (grupos, n) => grupos.flatMap((v) => Array(n).fill(v))
function faixas(el) {
  const cinzas = (tr) => [...tr.cells].filter((c) => !c.classList.contains('metrica')).map((c) => (c.classList.contains('faixa') ? 1 : 0))
  for (const c of el.querySelectorAll('.metrica')) assert.ok(!c.classList.contains('faixa'), 'a Métrica não muda')
  // As classes bg-azul, vermelha, rosa e verde deixam a célula fora da linha com o mouse (globals.css).
  for (const c of el.querySelectorAll('.faixa')) assert.doesNotMatch(c.className, /bg-/)
  const corpo = [...el.querySelectorAll('tbody tr')].map(cinzas)
  for (const l of corpo) assert.deepEqual(l, corpo[0], 'o período inteiro, em todas as linhas')
  const [alto, baixo] = [...el.querySelectorAll('thead tr')].map(cinzas)
  return { alto, baixo, corpo: corpo[0] }
}

;(async () => {
  // O cinza e o traço entre as 2 linhas do cabeçalho vêm do <style> do componente.
  {
    const css = descriptor.styles.map((s) => s.content).join('\n')
    assert.match(css, /\.resumo \.faixa \{ background-color: rgb\(247, 248, 250\); \}/)
    assert.match(css, /\.resumo > thead > tr:first-child > \.faixa \{ border-bottom-color: rgb\(247, 248, 250\); \}/)
  }
  const BASE = '/api/marketing/conferencia-shopee/resumo?'
  // Os 4 modos: períodos do mais antigo ao mais novo e a Variação; os 3 centros e o Geral embaixo de cada um.
  const t = await montar({})
  for (const modo of Object.keys(MODOS)) {
    t.props.modo = modo
    await esperar()
    const [alto, baixo] = t.linhas('thead')
    assert.deepEqual(alto, ['Métrica', ...MODOS[modo][0], MODOS[modo][1]], modo)
    assert.deepEqual(baixo, Array(5).fill(['Celular', 'Eletro', 'Mala', 'Geral']).flat())
    assert.equal(chamadas.at(-1), `${BASE}plataforma=shopee&modo=${modo}`, 'sem a prop: todos os centros')
    assert.equal(t.textos.at(-1), `Atualizado: shopee ${modo}`)
    // M-915: os períodos alternam branco e cinza; a Variação é o próximo da sequência (o 5º: branca).
    assert.deepEqual(faixas(t.el), { alto: [0, 1, 0, 1, 0], baixo: cada([0, 1, 0, 1, 0], 4), corpo: cada([0, 1, 0, 1, 0], 4) }, `${modo}: faixas`)
  }
  const corpo = t.linhas('tbody')
  assert.deepEqual(corpo.map((l) => l[0]), LINHAS.map((l) => l[0]), 'as 10 linhas, na ordem')
  assert.deepEqual(corpo[0].slice(1, 5), ['1.000,00', '1.001,00', '1.002,00', '1.003,00'])
  assert.deepEqual(corpo[3].slice(13), ['1.003', '1.004', '1.005', '1.006', '+5,5%', '—', '0,0%', '−2,5%'])
  assert.deepEqual(corpo[8].slice(17), ['+5,50 p.p.', '—', '0,00 p.p.', '−2,50 p.p.'])
  assert.ok(!/R\$ \d/.test(t.el.textContent), 'célula sem "R$"')
  // Geral em negrito, também na Variação; a cor só nela.
  const tds = (n) => [...t.el.querySelectorAll('tbody tr')[n].querySelectorAll('td')]
  assert.deepEqual(tds(0).flatMap((c, i) => (c.classList.contains('font-bold') ? [i] : [])), [3, 7, 11, 15, 19])
  const cores = (n) => tds(n).map((c) => /text-(emerald|red)-600/.exec(c.className)?.[1])
  assert.deepEqual(cores(0).slice(16), ['emerald', undefined, undefined, 'red'])
  assert.deepEqual(cores(8).slice(16), ['red', undefined, undefined, 'emerald'], '% investimento / vendas ao contrário')
  assert.ok(cores(6).every((c) => !c) && cores(0).slice(0, 16).every((c) => !c))
  // A mesma largura para o mesmo centro nos 4 períodos.
  const cols = [...t.el.querySelectorAll('col')].map((c) => c.style.width)
  assert.equal(cols.length, 21)
  for (const p of [5, 9, 13]) assert.deepEqual(cols.slice(p, p + 4), cols.slice(1, 5))

  // 2 centros: com Geral. 1: sem. Nenhum (`centros=` vazio): só a Métrica.
  t.props.centros = ['id-celular', 'id-mala']
  await esperar()
  assert.equal(new URL(chamadas.at(-1), 'http://x').searchParams.get('centros'), 'id-celular,id-mala')
  assert.deepEqual(t.linhas('thead')[1].slice(0, 4), ['Celular', 'Mala', 'Geral', 'Celular'])
  assert.deepEqual(faixas(t.el), { alto: [0, 1, 0, 1, 0], baixo: cada([0, 1, 0, 1, 0], 3), corpo: cada([0, 1, 0, 1, 0], 3) }, '2 centros')
  const antes = chamadas.length
  t.props.centros = ['id-celular', 'id-mala']
  await esperar()
  assert.equal(chamadas.length, antes, 'lista nova com os mesmos centros não lê de novo')
  t.props.centros = ['id-mala']
  await esperar()
  assert.deepEqual(t.linhas('thead')[1], Array(5).fill('Mala'))
  assert.deepEqual(faixas(t.el), { alto: [0, 1, 0, 1, 0], baixo: [0, 1, 0, 1, 0], corpo: [0, 1, 0, 1, 0] }, '1 centro')
  t.props.centros = []
  await esperar()
  assert.match(chamadas.at(-1), /&centros=$/)
  assert.deepEqual(t.linhas('thead'), [['Métrica', '']])
  assert.deepEqual(t.linhas('tbody').map((l) => l.join('')), LINHAS.map((l) => l[0]))
  t.fechar()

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
  assert.deepEqual(faixas(tres.el), { alto: [0, 1, 0, 1], baixo: cada([0, 1, 0, 1], 4), corpo: cada([0, 1, 0, 1], 4) })
  tres.fechar()

  // TikTok: a mesma rota e nenhuma outra; tudo "—", com os centros marcados.
  const tk = await montar({ plataforma: 'tiktok' })
  assert.deepEqual(chamadas, [`${BASE}plataforma=tiktok&modo=semanal`])
  assert.deepEqual(tk.linhas('thead')[1].slice(0, 4), ['Celular', 'Eletro', 'Mala', 'Geral'])
  assert.ok(tk.linhas('tbody').every((l) => l.length === 21 && l.slice(1).every((c) => c === '—')))
  assert.equal(tk.textos.at(-1), 'Atualizado em —')
  tk.fechar()

  // Resposta atrasada de outro modo ou plataforma não entra; a tabela de outra plataforma sai na hora.
  const fila = []
  const r = await montar({}, (url) => new Promise((ok, falha) => fila.push({ ok: () => ok(resposta(url)), falha })))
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
