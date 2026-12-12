// Run from apps/web: node tests/ordem-colunas.cjs
// M-470 (04/12/2026): a ordem das colunas pelo menu Layout ▾, a peça comum das tabelas. As regras
// (lib/ordemColunas.ts) e o composable (composables/useOrdemColunas.ts), os de verdade, com o Vue
// de verdade e um localStorage de mentira. A tela do Consórcio, que a usa, está em
// consorcio-filtros-imposto-sfc.cjs. O arrasto com o ponteiro na linha do menu não roda aqui; o
// arrasto pelo próprio cabeçalho da tabela (08/12/2026) roda, num DOM do jsdom.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const vue = require('vue')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const transpilar = (fonte) => {
  const r = ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS }, reportDiagnostics: true })
  assert.deepEqual(r.diagnostics, [])
  return r.outputText
}
const lib = {}
new Function('exports', transpilar(ler('lib/ordemColunas.ts')))(lib)
const { lerOrdem, ordemGuardada, moverColuna, mesmaOrdem, alvoDoTraco, vaoDoCabecalho } = lib

// ── lerOrdem: a guardada sobre a de fábrica ──
const FABRICA = ['a', 'b', 'c', 'd']
assert.deepEqual(lerOrdem('["c","a","b","d"]', FABRICA), ['c', 'a', 'b', 'd'])
// Desconhecida sai; repetida sai (fica a 1ª); o que não é texto sai.
assert.deepEqual(lerOrdem('["c","coluna_velha","a","b","d"]', FABRICA), ['c', 'a', 'b', 'd'])
assert.deepEqual(lerOrdem('["c","a","c","b","d","a"]', FABRICA), ['c', 'a', 'b', 'd'])
assert.deepEqual(lerOrdem('["c",1,null,"a","b","d"]', FABRICA), ['c', 'a', 'b', 'd'])
// Estragada, vazia ou não lista: a de fábrica.
for (const texto of [null, undefined, '', '{{{', 'c,a,b,d', '"c"', 'null', '42', '{"c":1}', '[]']) {
  assert.deepEqual(lerOrdem(texto, FABRICA), FABRICA, String(texto))
}
// Nova: logo após a anterior na fábrica; a 1ª da fábrica, no começo.
assert.deepEqual(lerOrdem('["d","a","c"]', FABRICA), ['d', 'a', 'b', 'c'])
assert.deepEqual(lerOrdem('["c","d","b"]', FABRICA), ['a', 'c', 'd', 'b'])
// Duas novas seguidas: a 2ª logo após a 1ª.
assert.deepEqual(lerOrdem('["d","a"]', FABRICA), ['d', 'a', 'b', 'c'])
assert.deepEqual(lerOrdem('["d","c"]', FABRICA), ['a', 'b', 'd', 'c'])
assert.deepEqual(FABRICA, ['a', 'b', 'c', 'd'], 'a fábrica não muda')

// ── ordemGuardada: a chave da tela no armazém ──
const armazem = (dados) => ({ getItem: (k) => (k in dados ? dados[k] : null) })
assert.deepEqual(ordemGuardada('t.ordem', FABRICA, armazem({ 't.ordem': '["b","a","c","d"]' })), ['b', 'a', 'c', 'd'])
assert.deepEqual(ordemGuardada('t.ordem', FABRICA, armazem({ 'outra.ordem': '["b","a"]' })), FABRICA, 'nada guardado')
// Tela sem chave (ordem só na memória): a de fábrica, sem ler o armazém.
let leu = false
const espiao = { getItem: () => { leu = true; return '["b","a"]' } }
for (const chave of [null, undefined, '']) assert.deepEqual(ordemGuardada(chave, FABRICA, espiao), FABRICA)
assert.equal(leu, false)
// Sem localStorage, ou um que barra a leitura: a de fábrica.
for (const sem of [null, undefined, { getItem: () => { throw new Error('SecurityError') } }]) {
  assert.deepEqual(ordemGuardada('t.ordem', FABRICA, sem), FABRICA)
}
const copia = ordemGuardada(null, FABRICA)
copia.push('x')
assert.deepEqual(FABRICA, ['a', 'b', 'c', 'd'], 'devolve uma cópia')

// ── moverColuna(ordem, chave, antesDe, noMenu) ──
const ORDEM = ['a', 'b', 'c', 'd', 'e']
assert.deepEqual(moverColuna(ORDEM, 'd', 'b'), ['a', 'd', 'b', 'c', 'e']) // antes de, subindo
assert.deepEqual(moverColuna(ORDEM, 'a', 'd'), ['b', 'c', 'a', 'd', 'e']) // antes de, descendo
assert.deepEqual(moverColuna(ORDEM, 'b', null), ['a', 'c', 'd', 'e', 'b']) // no fim (todas no menu)
// No mesmo lugar: igual.
for (const [chave, antesDe] of [['b', 'c'], ['b', 'b'], ['e', null]]) {
  assert.ok(mesmaOrdem(moverColuna(ORDEM, chave, antesDe), ORDEM), `${chave} antes de ${antesDe}`)
}
// Chave fora da lista: nada muda.
assert.deepEqual(moverColuna(ORDEM, 'x', 'a'), ORDEM)
assert.deepEqual(moverColuna(ORDEM, 'a', 'x'), ORDEM)
// Colunas fora do menu (só ADM, de outro departamento) ficam no lugar. No fim = logo após a última
// linha do menu, antes delas; também com uma parada no meio.
assert.deepEqual(moverColuna(ORDEM, 'a', null, ['a', 'b', 'c']), ['b', 'c', 'a', 'd', 'e'])
assert.deepEqual(moverColuna(ORDEM, 'a', null, ['a', 'b', 'd']), ['b', 'c', 'd', 'a', 'e'])
assert.deepEqual(moverColuna(ORDEM, 'c', null, ['a', 'b', 'c']), ORDEM) // já é a última do menu
assert.deepEqual(moverColuna(ORDEM, 'a', 'c', ['a', 'b', 'c']), ['b', 'a', 'c', 'd', 'e'])
assert.deepEqual(moverColuna(ORDEM, 'a', null, ['a']), ORDEM) // sozinha no menu
// M-475: solta onde estava no menu (ex.: só clicar na alça), com paradas no meio: nada muda.
assert.deepEqual(moverColuna(ORDEM, 'a', 'd', ['a', 'd', 'e']), ORDEM)
assert.deepEqual(moverColuna(ORDEM, 'e', null, ['a', 'b', 'e']), ORDEM)
assert.deepEqual(moverColuna(ORDEM, 'e', 'b', ['a', 'b', 'e']), ['a', 'e', 'b', 'c', 'd'])
// M-477: solta onde estava no menu, nada muda, mesmo com paradas entre ela e a linha de baixo.
assert.deepEqual(moverColuna(ORDEM, 'b', 'e', ['a', 'b', 'e']), ORDEM)
assert.deepEqual(moverColuna(ORDEM, 'a', 'e', ['a', 'b', 'e']), ['b', 'c', 'd', 'a', 'e']) // na outra linha, logo antes dela
assert.deepEqual(ORDEM, ['a', 'b', 'c', 'd', 'e'], 'a lista de entrada não muda')

// ── mesmaOrdem ──
assert.equal(mesmaOrdem(['a', 'b'], ['a', 'b']), true)
assert.equal(mesmaOrdem(['a', 'b'], ['b', 'a']), false)
assert.equal(mesmaOrdem(['a', 'b'], ['a', 'b', 'c']), false)

// ── alvoDoTraco: antes da 1ª linha com o meio abaixo do ponteiro; null = no fim ──
const LINHAS = [{ chave: 'a', meio: 12 }, { chave: 'b', meio: 36 }, { chave: 'c', meio: 60 }]
assert.deepEqual([0, 20, 36, 59, 70].map((y) => alvoDoTraco(LINHAS, y)), ['a', 'b', 'c', 'c', null])
assert.equal(alvoDoTraco([], 5), null)

// ── vaoDoCabecalho (08/12/2026): arrastando o próprio cabeçalho, o vão mais perto do ponteiro ──
const CAIXAS = [{ chave: 'a', esquerda: 100, direita: 200 }, { chave: 'b', esquerda: 200, direita: 260 }, { chave: 'c', esquerda: 260, direita: 400 }]
assert.deepEqual(vaoDoCabecalho(CAIXAS, 'c', -50), { x: 100, antesDe: 'a' })
assert.deepEqual(vaoDoCabecalho(CAIXAS, 'c', 215), { x: 200, antesDe: 'b' })
assert.deepEqual(vaoDoCabecalho(CAIXAS, 'a', 255), { x: 260, antesDe: 'c' })
assert.deepEqual(vaoDoCabecalho(CAIXAS, 'a', 900), { x: 400, antesDe: null }) // depois da última
// Nos dois vãos ao lado dela mesma: ali ela já está (sem traço, nada muda).
assert.deepEqual(vaoDoCabecalho(CAIXAS, 'b', 190), { x: 200, antesDe: undefined })
assert.deepEqual(vaoDoCabecalho(CAIXAS, 'b', 250), { x: 260, antesDe: undefined })
assert.deepEqual(vaoDoCabecalho(CAIXAS, 'a', 0), { x: 100, antesDe: undefined })
assert.deepEqual(vaoDoCabecalho(CAIXAS, 'c', 999), { x: 400, antesDe: undefined })
// Coluna que não está no cabeçalho (escondida) ou cabeçalho sem colunas: nada.
assert.equal(vaoDoCabecalho(CAIXAS, 'x', 150), null)
assert.equal(vaoDoCabecalho([], 'a', 150), null)

// ── O composable ──
const fonte = ler('composables/useOrdemColunas.ts')
assert.match(fonte, /^import '~\/assets\/css\/ordemColunas\.css'$/m, 'o CSS num lugar só, trazido pela peça')
function carregar(localStorage) {
  const montados = []
  const saidas = []
  const exportados = {}
  const requerer = (n) => {
    if (n === 'vue') return { ...vue, onMounted: (f) => montados.push(f), onBeforeUnmount: (f) => saidas.push(f) }
    if (n === '~/lib/ordemColunas') return lib
    if (n === '~/assets/css/ordemColunas.css') return {}
    throw new Error(`import inesperado: ${n}`)
  }
  new Function('exports', 'require', 'localStorage', transpilar(fonte))(exportados, requerer, localStorage)
  return { ...exportados, montar: () => montados.forEach((f) => f()), sair: () => saidas.forEach((f) => f()) }
}
const loja = (dados = {}) => ({
  dados,
  getItem: (k) => (k in dados ? dados[k] : null),
  setItem: (k, v) => { dados[k] = String(v) },
  removeItem: (k) => { delete dados[k] },
})
const COLS = [{ chave: 'a', rotulo: 'A' }, { chave: 'b', rotulo: 'B' }, { chave: 'c', rotulo: 'C' }]

{
  // Lê ao montar (antes, no servidor, a de fábrica); ler não grava.
  const s = loja({ 't.ordem': '["c","a","b"]' })
  const m = carregar(s)
  const o = m.useOrdemColunas(COLS, { chave: 't.ordem' })
  assert.deepEqual(o.ordem.value, ['a', 'b', 'c'])
  m.montar()
  assert.deepEqual(o.lista.value.map((x) => x.rotulo), ['C', 'A', 'B'])
  assert.deepEqual(s.dados, { 't.ordem': '["c","a","b"]' })
  // Mover grava a lista inteira, em JSON; no mesmo lugar, nada muda nem grava.
  o.mover('b', 'c')
  assert.deepEqual([o.ordem.value, s.dados['t.ordem']], [['b', 'c', 'a'], '["b","c","a"]'])
  s.dados['t.ordem'] = 'intocada'
  o.mover('c', 'a')
  o.mover('a', null)
  assert.deepEqual([o.ordem.value, s.dados['t.ordem']], [['b', 'c', 'a'], 'intocada'])
  // Ordem original: a de fábrica, sem a chave; as outras chaves ficam.
  s.dados['t.colunasOcultas'] = 'b'
  o.original()
  assert.deepEqual([o.ordem.value, s.dados], [['a', 'b', 'c'], { 't.colunasOcultas': 'b' }])
  // Sem arrasto: o bloco só com a classe dele, sem o estilo da linha levantada.
  assert.deepEqual(o.classe('a'), { 'ordem-item': true, 'ordem-levantada': false, 'ordem-traco-antes': false, 'ordem-traco-depois': false })
  assert.equal(o.estilo('a'), undefined)
  assert.equal(o.dica, 'Arraste para mudar a ordem')
  m.sair()
}
{
  // Tela sem chave: a ordem só na memória.
  const s = loja()
  const m = carregar(s)
  const o = m.useOrdemColunas(COLS, { chave: null })
  m.montar()
  o.mover('c', 'a')
  assert.deepEqual([o.ordem.value, s.dados], [['c', 'a', 'b'], {}])
  o.original()
  assert.deepEqual([o.ordem.value, s.dados], [['a', 'b', 'c'], {}])
}
{
  // Sem localStorage, ou com um que barra tudo: vale na memória, sem erro.
  const barra = { getItem() { throw new Error('x') }, setItem() { throw new Error('x') }, removeItem() { throw new Error('x') } }
  for (const sem of [undefined, barra]) {
    const m = carregar(sem)
    const o = m.useOrdemColunas(COLS, { chave: 't.ordem' })
    m.montar()
    assert.deepEqual(o.ordem.value, ['a', 'b', 'c'])
    o.mover('a', null)
    assert.deepEqual(o.ordem.value, ['b', 'c', 'a'])
    o.original()
    assert.deepEqual(o.ordem.value, ['a', 'b', 'c'])
  }
}
{
  // Outra chave por coluna (chaveDe) e coluna nova depois de guardada a ordem.
  const s = loja({ 't.ordem': '["y","x"]' })
  const m = carregar(s)
  const colunas = vue.ref([{ id: 'x' }, { id: 'y' }])
  const o = m.useOrdemColunas(() => colunas.value, { chave: 't.ordem', chaveDe: (x) => x.id })
  m.montar()
  assert.deepEqual(o.ordem.value, ['y', 'x'])
  colunas.value = [{ id: 'x' }, { id: 'nova' }, { id: 'y' }]
  assert.deepEqual(o.lista.value.map((x) => x.id), ['y', 'x', 'nova'])
}
{
  // M-768 (11/12/2026): coluna que chega DEPOIS de montar (ex.: a plataforma nova do cadastro, lido
  // depois da tela) e que já estava na ordem guardada volta ao lugar guardado: a guardada não é
  // cortada pela fábrica do momento de montar. Ler continua sem gravar.
  const s = loja({ 't.ordem': '["c","nova","a","b"]' })
  const m = carregar(s)
  const colunas = vue.ref(COLS)
  const o = m.useOrdemColunas(() => colunas.value, { chave: 't.ordem' })
  m.montar()
  assert.deepEqual(o.ordem.value, ['c', 'a', 'b'], 'sem a nova enquanto ela não existe')
  colunas.value = [...COLS, { chave: 'nova', rotulo: 'Nova' }]
  assert.deepEqual(o.ordem.value, ['c', 'nova', 'a', 'b'], 'a nova no lugar guardado')
  assert.deepEqual(s.dados, { 't.ordem': '["c","nova","a","b"]' }, 'ler não grava')
  // M-768 (revisão, 12/12): arrastar ANTES de a coluna chegar também não a corta da guardada: ela
  // continua gravada logo depois da que vinha antes dela, e volta ao lugar quando chegar.
  const s3 = loja({ 't.ordem': '["c","nova","a","b"]' })
  const m3 = carregar(s3)
  const colunas3 = vue.ref(COLS)
  const o3 = m3.useOrdemColunas(() => colunas3.value, { chave: 't.ordem' })
  m3.montar()
  o3.mover('b', 'c')
  assert.deepEqual(o3.ordem.value, ['b', 'c', 'a'])
  assert.deepEqual(JSON.parse(s3.dados['t.ordem']), ['b', 'c', 'nova', 'a'], 'a nova continua guardada')
  colunas3.value = [...COLS, { chave: 'nova', rotulo: 'Nova' }]
  assert.deepEqual(o3.ordem.value, ['b', 'c', 'nova', 'a'])
  // A primeira da guardada que ainda não chegou fica no começo.
  const s4 = loja({ 't.ordem': '["nova","c","a","b"]' })
  const m4 = carregar(s4)
  const o4 = m4.useOrdemColunas(COLS, { chave: 't.ordem' })
  m4.montar()
  o4.mover('a', null)
  assert.deepEqual(JSON.parse(s4.dados['t.ordem']), ['nova', 'c', 'b', 'a'])
  // Guardada estragada ou que não é lista: a de fábrica, como antes.
  for (const ruim of ['{x', '{"a":1}', '"a"']) {
    const m2 = carregar(loja({ 't.ordem': ruim }))
    const o2 = m2.useOrdemColunas(COLS, { chave: 't.ordem' })
    m2.montar()
    assert.deepEqual(o2.ordem.value, ['a', 'b', 'c'])
  }
}

// ── 08/12/2026: a coluna arrastada pelo próprio cabeçalho da tabela ──
// A peça de verdade num DOM do jsdom: uma moldura que rola, a tabela e os cabeçalhos com o que o
// `cabecalho(chave)` dá (o v-bind da tela). Cada <th> com 100px, pela posição dele na linha.
{
  const { JSDOM } = require('jsdom')
  const { window: w } = new JSDOM('<!doctype html><body></body>')
  const d = w.document
  const quadros = []
  function peca(colunas, chave, dados = {}) {
    const s = loja(dados)
    const exportados = {}
    const saidas = []
    const requerer = (n) => {
      if (n === 'vue') return { ...vue, onMounted: (f) => f(), onBeforeUnmount: (f) => saidas.push(f) }
      return n === '~/lib/ordemColunas' ? lib : {}
    }
    new Function('exports', 'require', 'localStorage', 'window', 'document', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame', transpilar(fonte))(
      exportados, requerer, s, w, d, (el) => w.getComputedStyle(el), (f) => quadros.push(f), () => {})
    return { s, o: exportados.useOrdemColunas(colunas, { chave }), sair: () => saidas.forEach((f) => f()) }
  }
  // A tabela: `ths` = [peça, chave] de cada cabeçalho, na ordem; null = cabeçalho parado (a caixinha).
  function tabela(ths) {
    d.body.innerHTML = '<div id="moldura" style="overflow-x: auto"><table><thead><tr></tr></thead></table></div>'
    const tr = d.querySelector('tr')
    const cliques = []
    for (const item of ths) {
      const th = d.createElement('th')
      const dado = item ? item[0].cabecalho(item[1]) : {}
      for (const [k, v] of Object.entries(dado)) if (k.startsWith('data-')) th.setAttribute(k, v)
      if (dado.onPointerdown) th.addEventListener('pointerdown', dado.onPointerdown)
      th.addEventListener('click', () => cliques.push(item?.[1] ?? null))
      th.getBoundingClientRect = () => { const i = [...tr.children].indexOf(th); return { left: 100 * i, right: 100 * i + 100, top: 50, bottom: 74 } }
      tr.append(th)
    }
    d.querySelector('table').getBoundingClientRect = () => ({ left: 0, right: 2000, top: 50, bottom: 650 })
    const moldura = d.getElementById('moldura')
    moldura.getBoundingClientRect = () => ({ left: 0, right: 460, top: 40, bottom: 500 })
    return { th: (i) => tr.children[i], cliques, moldura }
  }
  const ponteiro = (tipo, alvo, x, mais = {}) => {
    const e = new w.MouseEvent(tipo, { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: 60 })
    Object.defineProperties(e, { pointerId: { value: 1 }, isPrimary: { value: true }, pointerType: { value: mais.tipo ?? 'mouse' } })
    alvo.dispatchEvent(e)
  }
  const traco = () => d.querySelector('.ordem-traco-th')
  const COLS4 = [{ chave: 'a' }, { chave: 'b' }, { chave: 'c' }, { chave: 'd' }]
  const CHAVE = 't.colunasOrdem'

  ;(async () => {
    const { s, o, sair } = peca(COLS4, CHAVE)
    // O que vai no <th>: a chave da coluna, de qual ordem ela é e o pegar (o mesmo a cada desenho);
    // sem classe enquanto ninguém arrasta. Coluna fora da lista (parada): nada.
    const dado = o.cabecalho('b')
    assert.deepEqual(Object.keys(dado), ['data-ordem-th', 'data-ordem-de', 'onPointerdown'])
    assert.deepEqual([dado['data-ordem-th'], dado['data-ordem-de']], ['b', CHAVE])
    assert.equal(o.cabecalho('b').onPointerdown, dado.onPointerdown)
    assert.deepEqual(o.cabecalho('produto'), {})

    // À vista: caixinha (parada, 0–100), a (100–200), b (200–300), d (300–400); a "c" escondida.
    let t = tabela([null, [o, 'a'], [o, 'b'], [o, 'd']])
    // Clique simples (e mexida de menos de 4px): nada levanta, a ordem fica e o clique chega.
    ponteiro('pointerdown', t.th(3), 350)
    ponteiro('pointermove', t.th(3), 352)
    assert.equal(traco(), null)
    ponteiro('pointerup', t.th(3), 352)
    t.th(3).click()
    assert.deepEqual([t.cliques, o.ordem.value, s.dados], [['d'], ['a', 'b', 'c', 'd'], {}])

    // Arrastando a "d" até a esquerda da "a": o cabeçalho pego fica marcado e o traço em pé vai
    // para o vão antes dela (x=100), do cabeçalho (50) ao fim da moldura (500): nada grava até soltar.
    ponteiro('pointerdown', t.th(3), 350)
    ponteiro('pointermove', t.th(3), 120)
    assert.equal(o.cabecalho('d').class, 'ordem-th-pego')
    assert.equal(o.cabecalho('a').class, undefined)
    assert.equal(traco().parentElement, d.body)
    assert.deepEqual([traco().hidden, traco().style.left, traco().style.top, traco().style.height], [false, '100px', '50px', '450px'])
    ponteiro('pointermove', t.th(3), 230)
    assert.deepEqual([traco().hidden, traco().style.left], [false, '200px'])
    // Ao lado dela mesma: sem traço.
    ponteiro('pointermove', t.th(3), 310)
    assert.equal(traco().hidden, true)
    assert.deepEqual([o.ordem.value, s.dados], [['a', 'b', 'c', 'd'], {}])
    ponteiro('pointermove', t.th(3), 120)
    ponteiro('pointerup', d.body, 120)
    // Soltou: a mesma ordem do menu, gravada inteira; o traço e a marca somem; o clique que vem
    // junto com o soltar não chega ao cabeçalho.
    assert.deepEqual([o.ordem.value, s.dados[CHAVE]], [['d', 'a', 'b', 'c'], '["d","a","b","c"]'])
    assert.deepEqual([traco(), o.cabecalho('d').class], [null, undefined])
    t.th(3).click()
    assert.deepEqual(t.cliques, ['d'])
    await new Promise((r) => setTimeout(r, 5))
    t.th(3).click()
    assert.deepEqual(t.cliques, ['d', 'd'], 'só o clique do soltar é engolido')

    // Depois da última à vista: logo depois dela, antes da escondida.
    t = tabela([null, [o, 'd'], [o, 'a'], [o, 'b']])
    ponteiro('pointerdown', t.th(1), 150)
    ponteiro('pointermove', t.th(1), 900)
    assert.deepEqual([traco().hidden, traco().style.left], [false, '400px'])
    ponteiro('pointerup', d.body, 900)
    assert.deepEqual(o.ordem.value, ['a', 'b', 'd', 'c'])
    await new Promise((r) => setTimeout(r, 5))

    // Solta onde estava: nada muda nem grava.
    t = tabela([null, [o, 'a'], [o, 'b'], [o, 'd']])
    s.dados[CHAVE] = 'intocada'
    ponteiro('pointerdown', t.th(2), 250)
    ponteiro('pointermove', t.th(2), 285)
    ponteiro('pointerup', d.body, 285)
    assert.deepEqual([o.ordem.value, s.dados[CHAVE], traco()], [['a', 'b', 'd', 'c'], 'intocada', null])
    await new Promise((r) => setTimeout(r, 5))

    // Esc cancela: o traço e a marca somem, soltar não muda nada e o clique não chega.
    ponteiro('pointerdown', t.th(3), 350)
    ponteiro('pointermove', t.th(3), 110)
    assert.equal(traco().hidden, false)
    const esc = new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
    d.body.dispatchEvent(esc)
    assert.deepEqual([esc.defaultPrevented, traco(), o.cabecalho('d').class], [true, null, undefined])
    ponteiro('pointermove', t.th(3), 110)
    assert.equal(traco(), null)
    ponteiro('pointerup', d.body, 110)
    t.th(3).click()
    assert.deepEqual([o.ordem.value, s.dados[CHAVE], t.cliques], [['a', 'b', 'd', 'c'], 'intocada', []])
    await new Promise((r) => setTimeout(r, 5))

    // No toque o dedo rola a tabela: o cabeçalho não arrasta. Botão direito também não.
    ponteiro('pointerdown', t.th(3), 350, { tipo: 'touch' })
    ponteiro('pointermove', t.th(3), 110, { tipo: 'touch' })
    ponteiro('pointerup', d.body, 110, { tipo: 'touch' })
    assert.deepEqual([o.ordem.value, traco()], [['a', 'b', 'd', 'c'], null])

    // Levando até a borda direita da moldura (460), a tabela rola sozinha para lá.
    quadros.length = 0
    t.moldura.scrollLeft = 0
    ponteiro('pointerdown', t.th(1), 150)
    ponteiro('pointermove', t.th(1), 450)
    quadros.at(-1)()
    assert.equal(t.moldura.scrollLeft, 8)
    // "Ordem original" no meio do arrasto: acaba com ele e volta a de fábrica, sem a chave.
    o.original()
    assert.deepEqual([traco(), o.ordem.value, s.dados], [null, ['a', 'b', 'c', 'd'], {}])
    ponteiro('pointerup', d.body, 450)
    assert.deepEqual(o.ordem.value, ['a', 'b', 'c', 'd'])

    // Coluna de vários <th> seguidos (um par marg | frete por categoria): uma caixa só. E o
    // cabeçalho de outra ordem na mesma linha (os grupos da tela de Preços) não conta.
    const outra = peca([{ chave: 'g1' }, { chave: 'g2' }], 't.gruposOrdem')
    t = tabela([null, [o, 'a'], [o, 'b'], [o, 'b'], [o, 'b'], [outra.o, 'g1'], [o, 'c'], [o, 'd']])
    ponteiro('pointerdown', t.th(7), 750)
    ponteiro('pointermove', t.th(7), 330)
    assert.equal(traco().style.left, '200px', 'antes do 1º <th> da "b"')
    ponteiro('pointermove', t.th(7), 560)
    assert.deepEqual([traco().style.left, traco().hidden], ['600px', true], 'o vão é o da "c" (600), não o do grupo (500); fora da moldura (460), sem traço')
    ponteiro('pointermove', t.th(7), 330)
    ponteiro('pointerup', d.body, 330)
    assert.deepEqual([o.ordem.value, outra.o.ordem.value, outra.s.dados], [['a', 'd', 'b', 'c'], ['g1', 'g2'], {}])
    // Sair da tela no meio do arrasto: o traço não fica para trás.
    ponteiro('pointerdown', t.th(1), 150)
    ponteiro('pointermove', t.th(1), 650)
    assert.ok(traco())
    sair()
    assert.equal(traco(), null)
    console.log('ordem-colunas (cabeçalho): ok')
  })().catch((e) => { console.error(e); process.exitCode = 1 })
}

// ── O CSS da peça ──
const css = ler('assets/css/ordemColunas.css').replace(/\/\*[\s\S]*?\*\//g, '')
const regra = (seletor) => {
  const i = css.indexOf(`${seletor} {`)
  assert.ok(i >= 0, seletor)
  return css.slice(i, css.indexOf('}', i))
}
assert.equal((css.match(/\{/g) || []).length, (css.match(/\}/g) || []).length)
for (const d of ['position: absolute;', 'width: 6px;', 'height: 12px;', 'rgb(107, 114, 128)', '/ 3px 4px;', 'touch-action: none;', 'opacity: 0;']) {
  assert.ok(regra('.ordem-alca').includes(d), `alça: ${d}`)
}
assert.match(css, /\.ordem-linha:hover > \.ordem-alca,\n\.ordem-levantada \.ordem-alca \{\n {2}opacity: 1;/)
for (const d of ['border-radius: 4px;', 'background-color: hsl(var(--tema-cabecalho));', 'box-shadow: 0 4px 12px rgba(15, 23, 41, 0.18);']) {
  assert.ok(regra('.ordem-levantada').includes(d), `levantada: ${d}`)
}
assert.match(css, /\.ordem-levantada > \.ordem-linha,\n\.ordem-levantada > \.ordem-linha:hover \{\n {2}background-color: hsl\(var\(--tema-cabecalho\)\);/)
const traco = regra('.ordem-traco-antes::before,\n.ordem-traco-depois::after')
for (const d of ['height: 2px;', 'background-color: hsl(var(--primary));', 'pointer-events: none;']) assert.ok(traco.includes(d), `traço: ${d}`)
assert.ok(regra('.ordem-linha').includes('user-select: none;'))
// 08/12/2026: o cabeçalho que arrasta (a mão, sem selecionar o texto), a marca do pego na cor do
// tema por cima do fundo dele e o traço em pé, preso à tela.
for (const dcl of ['cursor: grab;', 'user-select: none;']) assert.ok(regra('th[data-ordem-th]').includes(dcl), `cabeçalho: ${dcl}`)
assert.ok(regra('th.ordem-th-pego,\nth.ordem-th-pego *').includes('cursor: grabbing;'))
assert.ok(regra('th.ordem-th-pego').includes('background-image: linear-gradient(hsl(var(--primary) / 0.16), hsl(var(--primary) / 0.16));'))
for (const dcl of ['position: fixed;', 'width: 2px;', 'margin-left: -1px;', 'background-color: hsl(var(--primary));', 'pointer-events: none;']) {
  assert.ok(regra('.ordem-traco-th').includes(dcl), `traço em pé: ${dcl}`)
}

console.log('ordem-colunas: ok')
