// Run from apps/web: node tests/pricing-produtos-layout.cjs
// M-529 (06/12/2026): a sub-aba Produtos saiu; este teste agora confere que ela não volta e que o SFC
// compila. Antes — aba Produtos (M-9, 18/11/2026): cabeçalho no formato da Tabela de Preços
// (11px, peso 600, linha 14px), SKU/Produto/Descrição à esquerda (M-237; antes EAN) e o resto
// centralizado, colunas de kit de ~98px com a descrição em até 2 linhas, e
// todas as linhas com 33px (nada quebra linha; nome longo com reticências;
// "3 fotos" e "2 vídeos" lado a lado). Compila o SFC inteiro no fim.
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

const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

// M-529 (06/12/2026): a sub-aba Produtos saiu de vez (Celular, Eletro e Mala). O cabeçalho, as
// linhas de 33px, a etiqueta de mídias e o preço "R$ 1700" eram só dela e saíram junto; o que ela
// tinha foi para outro lugar (o Catálogo e os kits ficam na grade: pricing-sem-subaba-produtos-m529.cjs).
assert.doesNotMatch(tpl, /data-col-garantia-meses|data-col-cert-modelo|<!-- data rows -->|<!-- add row -->|productsCurrent/,
  'nem o cabeçalho nem as linhas da sub-aba Produtos')
for (const nome of ['ETIQUETA_MIDIA_BASE', 'fmtBRL', 'kitNome', 'productsCurrent', 'loadProducts', 'submitNewProd', 'deleteProduct',
  'toggleActive', 'loadAudit']) {
  assert.ok(!source.statements.some((c) => (ts.isFunctionDeclaration(c) && c.name?.text === nome)
    || (ts.isVariableStatement(c) && c.declarationList.declarations.some((d) => d.name.getText(source) === nome))), `${nome} saiu`)
}

// 6) O SFC inteiro compila (script + template).
const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
const out = compileTemplate({
  source: tpl, filename, id: 'pricing-tab',
  compilerOptions: { isTS: true, bindingMetadata: script.bindings },
})
assert.deepEqual(out.errors, [], 'template compila')
for (const b of ['alternarNaLista', 'contasPlataformasDesmarcadas', 'contasEquipesDesmarcadas', 'equipesPresentesNoDept']) {
  assert.ok(script.bindings[b], `${b} exposto ao template`)
}

console.log('pricing-produtos-layout: ok')
