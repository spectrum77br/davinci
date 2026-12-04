// Run from apps/web: node tests/ordem-colunas.cjs
// M-470 (04/12/2026): a ordem das colunas pelo menu Layout ▾, a peça comum das tabelas. As regras
// (lib/ordemColunas.ts) e o composable (composables/useOrdemColunas.ts), os de verdade, com o Vue
// de verdade e um localStorage de mentira. A tela do Consórcio, que a usa, está em
// consorcio-filtros-imposto-sfc.cjs. O arrasto com o ponteiro (mouse e toque) não roda aqui.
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
const { lerOrdem, ordemGuardada, moverColuna, mesmaOrdem, alvoDoTraco } = lib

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

console.log('ordem-colunas: ok')
