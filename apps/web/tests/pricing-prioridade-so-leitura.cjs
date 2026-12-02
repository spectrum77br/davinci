// Run from apps/web: node tests/pricing-prioridade-so-leitura.cjs
// M-296 (02/12/2026): Tabela de Preços › Produtos, coluna "Prioridade" só leitura.
// A prioridade é do produto, escolhida no Estoque (M-292/M-294); a coluna mostra o
// texto pronto do servidor (`prioridade_produto`: ".sp", ".sp (2 de 4)",
// ".ci (1 de 4) · .sp (2 de 4)"; null ou sem a chave = "—"), para todos — sem menu,
// seta, caixinha, âmbar nem clique. Confere: saem o menu, setPrioridade e
// TAGS_PRIORIDADE; nenhuma gravação manda prioridade_estoque; a dica do cabeçalho
// (mesmo lugar e largura); a linha nova com "—"; a célula renderizada (texto, "…" e
// texto inteiro com o mouse; igual para administrador e para quem só vê); gravar
// outro campo (o _patchProduct real) não muda nem apaga o texto; o SFC compila.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')

const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const pega = (nome) => {
  const node = source.statements.find((c) =>
    (ts.isFunctionDeclaration(c) && c.name?.text === nome)
    || (ts.isVariableStatement(c) && c.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
  assert.ok(node, `real page helper ${nome} exists`)
  return node.getText(source)
}
const transpile = (codigo) => {
  const out = ts.transpileModule(codigo, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}

async function principal() {
  // 1) Saem da tela o menu, setPrioridade e TAGS_PRIORIDADE; a tela não lê nem grava a
  //    coluna antiga (nenhuma gravação manda prioridade_estoque).
  assert.doesNotMatch(setup, /\bsetPrioridade\b|\bTAGS_PRIORIDADE\b/, 'saem setPrioridade e TAGS_PRIORIDADE')
  assert.doesNotMatch(semComentarios(tpl), /\bsetPrioridade\b|\bTAGS_PRIORIDADE\b/)
  assert.doesNotMatch(setup, /prioridade_estoque/, 'nenhuma gravação da tela manda prioridade_estoque')
  assert.doesNotMatch(semComentarios(tpl), /prioridade_estoque/)
  assert.match(setup, /\n {2}prioridade_produto\?: string \| null\n/, 'PricingProduct.prioridade_produto (pode faltar)')

  // 2) Cabeçalho: mesmo lugar (depois de Tabela, antes da coluna da lixeira), mesma
  //    largura (w-20), dica nova.
  const iCol = tpl.indexOf('data-col-prioridade')
  assert.ok(iCol > 0, 'coluna marcada no cabeçalho')
  const cab = tpl.slice(tpl.lastIndexOf('<thead', iCol), tpl.indexOf('</thead>', iCol))
  assert.ok(cab.includes('>SKU</th>') && cab.includes('data-col-garantia-meses'), 'é o cabeçalho da aba Produtos')
  const ths = [...semComentarios(cab).matchAll(/<th[\s\S]*?>([^<]*)<\/th>/g)].map((m) => m[1].trim())
  const iPri = ths.indexOf('Prioridade')
  assert.ok(iPri > 0)
  assert.equal(ths[iPri - 1], 'Tabela')
  assert.equal(ths[iPri + 1], '', 'a da lixeira continua por último')
  assert.equal(iPri, ths.length - 2)
  assert.match(cab, /<th\s+class="text-center px-2 py-2 text-\[11px\] font-semibold leading-\[14px\] w-20"\s+title="A prioridade é escolhida no Estoque, dentro do produto\. Aqui é só leitura\."\s+data-col-prioridade\s*>Prioridade<\/th>/)

  // 3) Linha nova: continua "—" (depois do menu do tipo de Tabela).
  const iAdd = tpl.indexOf('<!-- add row -->')
  const add = tpl.slice(iAdd, tpl.indexOf('</tr>', iAdd))
  assert.match(add, /<\/select>\s*<\/td>\s*<!-- Prioridade: [^>]*-->\s*<td class="px-1 py-1 text-center text-xs text-muted-foreground">—<\/td>/)

  // 4) A célula da linha: texto simples, para todos.
  const iTd = tpl.indexOf('<td class="px-1 py-1 text-center text-xs" data-celula-prioridade>')
  assert.ok(iTd > 0, 'célula da Prioridade')
  const celula = tpl.slice(iTd, tpl.indexOf('</td>', iTd) + '</td>'.length)
  assert.doesNotMatch(celula, /<select|<option|<button|<input|@click|@change|cursor-pointer|appearance-none|amber|v-if|v-else|canEdit|isAdmin|isFlashed/,
    'sem menu, seta, caixinha, âmbar, clique nem diferença por permissão')
  assert.match(celula, /class="block max-w-\[72px\] mx-auto truncate"/, 'não cabe: corta com "…" (a altura da linha não muda)')
  const corpo = tpl.slice(tpl.indexOf('<!-- data rows -->'))
  assert.ok(corpo.indexOf('data-celula-prioridade') > corpo.indexOf("isEditing(p.id, 'product_type')"), 'depois da Tabela')
  assert.ok(corpo.indexOf('data-celula-prioridade') < corpo.indexOf('deleteProduct(p)'), 'antes da lixeira')

  // 5) A célula renderizada (o template real da célula).
  const linhaTpl = `<table><tbody><tr v-for="p in linhas" :key="p.id">${celula}</tr></tbody></table>`
  const { code, errors: errTpl } = compileTemplate({ source: linhaTpl, filename: 'celula.vue', id: 'celula', compilerOptions: { isTS: true } })
  assert.deepEqual(errTpl, [])
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(code))(require, mod, mod.exports)
  const linhas = [
    { id: 'todos', prioridade_produto: '.sp' },
    { id: 'parte', prioridade_produto: '.sp (2 de 4)' },
    { id: 'misto', prioridade_produto: '.ci (1 de 4) · .sp (2 de 4)' },
    { id: 'nenhum', prioridade_produto: null },
    { id: 'servidor-antigo' }, // sem a chave na resposta: "—", sem erro
  ]
  async function renderizar(ctx) {
    const app = Vue.createSSRApp({ setup: () => ctx, render: mod.exports.render })
    app.config.warnHandler = () => {}
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  const html = await renderizar({ linhas, canEditProdutos: true, isAdmin: true })
  const spans = [...html.matchAll(/<span class="block max-w-\[72px\] mx-auto truncate"( title="([^"]*)")?>([^<]*)<\/span>/g)]
    .map((m) => [m[2] ?? null, m[3]])
  assert.deepEqual(spans, [
    ['.sp', '.sp'],
    ['.sp (2 de 4)', '.sp (2 de 4)'],
    ['.ci (1 de 4) · .sp (2 de 4)', '.ci (1 de 4) · .sp (2 de 4)'],
    [null, '—'],
    [null, '—'],
  ], 'texto inteiro ao passar o mouse; nenhum = "—"')
  assert.doesNotMatch(html, /<select|amber/)
  // Igual para quem só vê (a célula não depende de permissão).
  assert.equal(await renderizar({ linhas, canEditProdutos: false, isAdmin: false }), html, 'administrador e quem só vê: a mesma célula')

  // 6) Gravar outro campo (o _patchProduct real): o corpo não leva prioridade e o
  //    texto fica — com o da resposta e também com resposta sem a chave.
  const fonte = [pega('GARANTIA_MESES_MAX'), pega('lerGarantiaMeses'), pega('_patchProduct')].join('\n')
  const fabrica = new Function(
    'products', 'grid', 'api', 'productsErr', 'parseDec', 'garantiaDoCertificado', 'GARANTIA_DO_CERTIFICADO',
    'lerDataValidade', 'recomputeCellsForProduct', 'espelharCertificado', 'flash', 'isAdmin', 'loadGrid',
    'loadProducts', 'erroDoProduto',
    `${transpile(fonte)}\nreturn _patchProduct`,
  )
  for (const resposta of ['com a chave', 'sem a chave']) {
    const p = { id: 'x', sku: 'dg070,dg071,dg072,dg073', name: 'misto', garantia_meses: null, prioridade_produto: '.ci (1 de 4) · .sp (2 de 4)' }
    const chamadas = []
    const api = async (url, opts) => {
      chamadas.push({ url, ...opts })
      const { prioridade_produto, ...resto } = { ...p, ...opts.body }
      return resposta === 'com a chave' ? { ...resto, prioridade_produto } : resto
    }
    const nada = () => {}
    const patch = fabrica(
      { value: [p] }, { value: null }, api, { value: null }, (s) => Number(String(s).replace(',', '.')),
      () => false, '', () => undefined, nada, nada, nada, { value: true }, nada, nada, (c) => c,
    )
    await patch('x', 'name', 'misto (nome novo)')
    await patch('x', 'garantia_meses', '12')
    assert.equal(chamadas.length, 2, resposta)
    for (const c of chamadas) {
      assert.equal(c.method, 'PATCH')
      assert.ok(!('prioridade_estoque' in c.body) && !('prioridade_produto' in c.body), `${resposta}: o corpo não leva prioridade`)
    }
    assert.deepEqual(chamadas.map((c) => c.body), [{ name: 'misto (nome novo)' }, { garantia_meses: 12 }])
    assert.equal(p.prioridade_produto, '.ci (1 de 4) · .sp (2 de 4)', `${resposta}: o texto não muda nem some`)
    assert.equal(p.name, 'misto (nome novo)')
  }
  // As outras gravações da aba também não mandam prioridade (Ativo, criar linha).
  assert.match(pega('toggleActive'), /body: \{ is_active: !p\.is_active \}/)
  assert.doesNotMatch(pega('submitNewProd'), /prioridade/)

  // 7) O SFC inteiro compila.
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({
    source: tpl, filename, id: 'pricing-tab',
    compilerOptions: { isTS: true, bindingMetadata: script.bindings },
  })
  assert.deepEqual(out.errors, [], 'template compila')

  console.log('pricing-prioridade-so-leitura: ok')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
