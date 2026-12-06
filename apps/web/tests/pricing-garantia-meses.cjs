// Run from apps/web: node tests/pricing-garantia-meses.cjs
// Coluna "Garantia (meses)" da aba Produtos (06/11/2026). M-529 (06/12/2026): a sub-aba Produtos saiu
// de vez, e a coluna com ela. O prazo da garantia é do produto (M-525/M-526) e do certificado
// (Compras › Certificações); a grade de Vendas só mostra a "Garantia meses" do cadastro (M-528,
// só leitura). Confere: nenhuma coluna, célula ou linha nova digita a garantia; o _patchProduct real
// não manda garantia_meses (nem pela célula de custo nem por chamada solta); a coluna da grade
// continua só leitura; o SFC compila.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')

const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const achar = (nome) => source.statements.find((c) =>
  (ts.isFunctionDeclaration(c) && c.name?.text === nome)
  || (ts.isVariableStatement(c) && c.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
const pega = (nome) => {
  const node = achar(nome)
  assert.ok(node, `real page helper ${nome} exists`)
  return node.getText(source)
}

// 1) Os helpers da coluna saíram com ela.
for (const nome of ['GARANTIA_MESES_MAX', 'lerGarantiaMeses', 'garantiaTitulo', 'garantiaDoCertificado', 'GARANTIA_DO_CERTIFICADO']) {
  assert.ok(!achar(nome), `${nome} saiu (a coluna Garantia da sub-aba Produtos saiu)`)
}

// 2) Nenhuma célula digita a garantia: só custo/kit e Catálogo abrem para edição.
const tplLimpo = semComentarios(tpl)
assert.doesNotMatch(tplLimpo, /data-col-garantia-meses|'garantia_meses'/, 'sem a coluna Garantia (meses) e sem célula que a edite')
const campos = [...tplLimpo.matchAll(/startEditProduct\(prod as any, ([^)]+)\)/g)].map((m) => m[1])
assert.deepEqual(campos, ['`cost_${col.chave}`', "'cost_kit1'", "'preco_catalogo'"], 'só custo/kit e Catálogo')

// 3) O _patchProduct real não manda garantia_meses (campo fora da lista: nada é enviado).
;(async () => {
  const fonte = [pega('nomeDaCelula'), pega('_patchProduct')].join('\n')
  const js = ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(js.diagnostics, [])
  const chamadas = []
  const nada = () => {}
  const p = { id: 'x', garantia_meses: 12, cost_kit1: '10.00', preco_catalogo: null }
  const patch = new Function(
    'grid', 'api', 'toast', 'parseDec', 'recomputeCellsForProduct', 'flash', 'isAdmin', 'loadGrid',
    'CODE_LINHAS_DO_CADASTRO', 'LINHAS_DO_CADASTRO', 'loadLinhasDoCadastro',
    `${js.outputText}\nreturn _patchProduct`,
  )({ value: { products: [p] } }, async (url, opts) => { chamadas.push(opts.body); return { ...p, ...opts.body } }, { error: nada },
    (s) => Number(String(s).replace(',', '.')), nada, nada, { value: true }, nada, 'linhas_do_cadastro', '', nada)
  await patch('x', 'garantia_meses', '24')
  await patch('x', 'garantia_meses', '')
  assert.deepEqual(chamadas, [], 'garantia_meses não é enviado pela tela Vendas')
  assert.equal(p.garantia_meses, 12, 'nem pintado na linha')

  // 4) A Garantia meses da grade (M-528) continua só leitura, do cadastro do produto.
  assert.match(setup, /\{ chave: 'garantia', rotulo: 'Garantia meses', largura: 64, grupo: 'certificado' \}/)

  // 5) O SFC inteiro compila (script + template).
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({
    source: tpl, filename, id: 'pricing-tab',
    compilerOptions: { isTS: true, bindingMetadata: script.bindings },
  })
  assert.deepEqual(out.errors, [], 'template compila')
  assert.ok(!script.bindings.lerGarantiaMeses, 'o helper saiu do template')

  console.log('pricing-garantia-meses: ok')
})().catch((e) => { console.error(e); process.exit(1) })
