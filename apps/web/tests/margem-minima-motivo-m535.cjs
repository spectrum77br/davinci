// Run from apps/web: node tests/margem-minima-motivo-m535.cjs
// M-535 (06/12/2026): na Margem, a coluna Mínima mostra o motivo do item sem margem mínima
// (M-506) no lugar do número. Trava:
//  - com mínima: o número no formato de sempre (0 vira "0.0%", não vazio), sem cor própria;
//  - com motivo: "sem categoria" / "sem conta" / "sem mínima", vermelho (red-600 =
//    rgb(220,38,38)), 12px, peso 400, centralizado, sem ícone; a frase inteira na dica;
//  - sem mínima e sem motivo: o traço;
//  - Margem Final: com mínima, a comparação de sempre; com motivo, vermelha só com
//    attention_margem (qualquer valor), senão a cor comum; Final vazia sem cor.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const WEB = path.join(__dirname, '..')
const sfc = parse(fs.readFileSync(path.join(WEB, 'components/MargemPainel.vue'), 'utf8')).descriptor
const transpile = (src) =>
  ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText

// ═══════════════════════════════════════════════ as funções do script
const script = sfc.scriptSetup.content
const ini = script.indexOf('const MINIMA_CURTA')
const fimCls = script.indexOf('\n}\n', script.indexOf('function margemFinalCls(')) + 3
assert.ok(ini > 0 && fimCls > ini, 'MINIMA_CURTA, minimaCurta e margemFinalCls no script')
const fns = {}
new Function('fns', 'margemFinal', 'pct', `${transpile(script.slice(ini, fimCls))}
fns.minimaCurta = minimaCurta; fns.margemFinalCls = margemFinalCls`)(
  fns,
  (r) => r.final, // margemFinal: o valor já pronto no dado falso
  null,
)
function pct(v) {
  if (v == null) return '—'
  return `${(v * 100).toFixed(1)}%`
}
// O pct de verdade é o mesmo de antes (formato da coluna não muda).
assert.match(script, /function pct\(v: number \| null \| undefined\) \{\s*if \(v == null\) return '—'\s*return `\$\{\(v \* 100\)\.toFixed\(1\)\}%`\s*\}/)

const VERMELHA = 'text-red-600 dark:text-red-400'
const COMUM = 'text-emerald-600 dark:text-emerald-400'
const FRASE_CONTA = 'loja Temu Eron sem conta ligada em Vendas › Contas para a categoria Mala › Acessórios'
const linha = (o) => ({ margem_minima: null, motivo_sem_minima: null, attention_margem: false, data_especial: false, final: null, ...o })
const casos = {
  // (a)/(b) sem conta, margem baixa pelo servidor: Final vermelha mesmo alta
  a: linha({ motivo_sem_minima: { codigo: 'sem_conta', frase: FRASE_CONTA }, attention_margem: true, final: 0.444 }),
  b: linha({ motivo_sem_minima: { codigo: 'sem_conta', frase: 'venda presencial sem conta' }, attention_margem: true, final: 0.586 }),
  // (c) com mínima, Final acima
  c: linha({ margem_minima: 0.25, final: 0.708 }),
  // (d) com mínima, Final abaixo
  d: linha({ margem_minima: 0.35, final: 0.346, attention_margem: true }),
  // (e) categoria que não obedece: mínima 0
  e0: linha({ margem_minima: 0, final: 0 }),
  e2: linha({ margem_minima: 0, final: 0.02 }),
  eNeg: linha({ margem_minima: 0, final: -0.01, attention_margem: true }),
  // (f)
  semMinima: linha({ motivo_sem_minima: { codigo: 'sem_minima', frase: 'conta X sem Margem mínima em Vendas › Contas' }, attention_margem: true, final: 0.1 }),
  semCategoria: linha({ motivo_sem_minima: { codigo: 'sem_categoria', frase: 'produto y sem categoria de venda na tela Vendas' }, attention_margem: true, final: 0.1 }),
  // (g) sem conta, mas a Condição de venda libera: o servidor não marca margem baixa
  g: linha({ motivo_sem_minima: { codigo: 'sem_conta', frase: FRASE_CONTA }, attention_margem: false, final: 0.3 }),
  // Final vazia com motivo: sem cor, como hoje
  vazia: linha({ motivo_sem_minima: { codigo: 'sem_conta', frase: FRASE_CONTA }, attention_margem: true, final: null }),
  // sem mínima e sem motivo (não deve acontecer): traço
  nada: linha({ final: 0.2 }),
}

assert.equal(fns.minimaCurta(casos.a), 'sem conta')
assert.equal(fns.minimaCurta(casos.semMinima), 'sem mínima')
assert.equal(fns.minimaCurta(casos.semCategoria), 'sem categoria')
for (const k of ['c', 'd', 'e0', 'nada']) assert.equal(fns.minimaCurta(casos[k]), null, k)

assert.equal(fns.margemFinalCls(casos.a), VERMELHA, '(a) Final 44,4% vermelha')
assert.equal(fns.margemFinalCls(casos.b), VERMELHA, '(b) Final 58,6% vermelha')
assert.equal(fns.margemFinalCls(casos.c), COMUM, '(c) Final acima da mínima: cor de hoje')
assert.equal(fns.margemFinalCls(casos.d), VERMELHA, '(d) Final abaixo da mínima: vermelha')
assert.equal(fns.margemFinalCls(casos.e0), COMUM, '(e) Final 0,0% comum')
assert.equal(fns.margemFinalCls(casos.e2), COMUM, '(e) Final 2,0% comum')
assert.equal(fns.margemFinalCls(casos.eNeg), VERMELHA, '(e) Final -1,0% vermelha')
assert.equal(fns.margemFinalCls(casos.semMinima), VERMELHA)
assert.equal(fns.margemFinalCls(casos.g), COMUM, '(g) sem conta liberado pela condição: cor comum')
assert.equal(fns.margemFinalCls(casos.vazia), '', 'Final vazia: sem cor')

// ═══════════════════════════════════════════════ a célula Mínima renderizada
const t = sfc.template.content
const marca = t.indexOf(':title="r.motivo_sem_minima?.frase || undefined"')
assert.ok(marca > 0, 'a célula Mínima com a frase na dica')
const td = t.slice(t.lastIndexOf('<td', marca), t.indexOf('</td>', marca) + '</td>'.length)
const c = compileTemplate({ source: `<table><tbody><tr>${td}</tr></tbody></table>`, filename: 'margem-minima.vue', id: 'margem-minima' })
assert.deepEqual(c.errors, [])
const mod = {}
new Function('exports', 'require', transpile(c.code))(mod, require)
const render = (r, embutido = false) => renderToString(Vue.createSSRApp({
  setup: () => ({ r, embutido, pct, minimaCurta: fns.minimaCurta }),
  render: mod.render,
}))
const celula = (html) => html.slice(html.indexOf('<td'), html.indexOf('</td>') + 5)
const texto = (html) => celula(html).replace(/<[^>]*>/g, '').replace(/<!--[\s\S]*?-->/g, '').trim()

;(async () => {
  for (const embutido of [false, true]) {
    // com motivo: o texto curto, vermelho 12px peso 400, centralizado, frase na dica
    const a = celula(await render(casos.a, embutido))
    assert.equal(texto(a), 'sem conta')
    assert.match(a, /<span class="text-\[12px\] font-normal text-red-600">sem conta<\/span>/)
    assert.match(a, /<td[^>]*class="[^"]*\btext-center\b/)
    assert.doesNotMatch(a, /<td[^>]*class="[^"]*\btext-right\b/)
    assert.ok(a.includes(`title="${FRASE_CONTA}"`), 'a frase inteira ao passar o mouse')
    assert.doesNotMatch(a, /<svg|rounded-full/, 'sem ícone e sem círculo')
    assert.equal(texto(await render(casos.semMinima, embutido)), 'sem mínima')
    assert.equal(texto(await render(casos.semCategoria, embutido)), 'sem categoria')

    // com mínima: o número de sempre, sem vermelho
    const cc = celula(await render(casos.c, embutido))
    assert.equal(texto(cc), '25.0%')
    assert.doesNotMatch(cc, /text-red/)
    assert.doesNotMatch(cc, /title=/)
    const e = celula(await render(casos.e0, embutido))
    assert.equal(texto(e), '0.0%', '0 aparece como zero por cento')
    assert.doesNotMatch(e, /text-red/)

    // sem mínima e sem motivo: o traço
    assert.equal(texto(await render(casos.nada, embutido)), '—')
  }
  // /margem: o número continua à direita e com as cores de coluna de sempre
  const fora = celula(await render(casos.c, false))
  assert.match(fora, /class="[^"]*\btext-right\b/)
  assert.match(fora, /text-muted-foreground bg-blue-50\/40 dark:bg-blue-900\/10/)
  // o selo "especial" continua junto
  assert.match(celula(await render({ ...casos.c, data_especial: true }, false)), />especial<\/span>/)

  console.log('margem-minima-motivo-m535: ok')
})().catch((e) => { console.error(e); process.exit(1) })
