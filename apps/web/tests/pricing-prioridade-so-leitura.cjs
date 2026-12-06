// Run from apps/web: node tests/pricing-prioridade-so-leitura.cjs
// M-296 (02/12/2026): Tabela de Preços › Produtos, coluna "Prioridade" só leitura.
// M-529 (06/12/2026): a sub-aba Produtos saiu, e a coluna com ela (a prioridade fica no Estoque);
// o teste agora confere que nada da tela Vendas mostra ou grava a prioridade.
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

  // 2) a 5) M-529 (06/12/2026): a coluna Prioridade ficava na sub-aba Produtos, que saiu. A
  //    prioridade continua escolhida e mostrada no Estoque, dentro do produto; nenhuma coluna,
  //    célula ou linha nova da tela Vendas mostra ou grava a prioridade.
  assert.doesNotMatch(tpl, /data-col-prioridade|data-celula-prioridade/, 'sem a coluna Prioridade (a sub-aba Produtos saiu)')
  assert.doesNotMatch(semComentarios(tpl), /prioridade_produto/)
  assert.doesNotMatch(setup, /function (submitNewProd|toggleActive|deleteProduct)\b/, 'nem criar, ativar ou excluir linha pela tela')

  // 6) Gravar uma célula da grade (o _patchProduct real: custo/kit e Catálogo): o corpo não leva
  //    prioridade e o texto fica — com o da resposta e também com resposta sem a chave.
  const fonte = [pega('nomeDaCelula'), pega('_patchProduct')].join('\n')
  const fabrica = new Function(
    'grid', 'api', 'toast', 'parseDec', 'recomputeCellsForProduct', 'flash', 'isAdmin', 'loadGrid',
    'CODE_LINHAS_DO_CADASTRO', 'LINHAS_DO_CADASTRO', 'loadLinhasDoCadastro',
    `${transpile(fonte)}\nreturn _patchProduct`,
  )
  for (const resposta of ['com a chave', 'sem a chave']) {
    const p = { id: 'x', sku: 'dg070,dg071,dg072,dg073', name: 'misto', cost_kit2: '10.00', preco_catalogo: null,
      prioridade_produto: '.ci (1 de 4) · .sp (2 de 4)' }
    const chamadas = []
    const api = async (url, opts) => {
      chamadas.push({ url, ...opts })
      const { prioridade_produto, ...resto } = { ...p, ...opts.body }
      return resposta === 'com a chave' ? { ...resto, prioridade_produto } : resto
    }
    const nada = () => {}
    const patch = fabrica(
      { value: { products: [p] } }, api, { error: nada }, (s) => Number(String(s).replace(',', '.')), nada, nada, { value: true }, nada,
      'linhas_do_cadastro', '', nada,
    )
    await patch('x', 'cost_kit2', '12')
    await patch('x', 'preco_catalogo', '1200')
    assert.equal(chamadas.length, 2, resposta)
    for (const c of chamadas) {
      assert.equal(c.method, 'PATCH')
      assert.ok(!('prioridade_estoque' in c.body) && !('prioridade_produto' in c.body), `${resposta}: o corpo não leva prioridade`)
    }
    assert.deepEqual(chamadas.map((c) => c.body), [{ cost_kit2: '12.00' }, { preco_catalogo: '1200.00' }])
    assert.equal(p.prioridade_produto, '.ci (1 de 4) · .sp (2 de 4)', `${resposta}: o texto não muda nem some`)
    assert.equal(p.preco_catalogo, '1200.00')
  }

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
