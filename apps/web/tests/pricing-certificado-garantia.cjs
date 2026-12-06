// Run from apps/web: node tests/pricing-certificado-garantia.cjs
// Garantia e Validade pelo certificado na aba Produtos (06/11/2026). M-529 (06/12/2026): a sub-aba
// Produtos saiu de vez. A Validade do certificado passa a ser editada só em Compras › Certificações
// (o PATCH da linha recusa `certificado_fim`: tests/test_certificacao_garantia.py); a Garantia é do
// produto e do certificado; o Modelo e o Nº do certificado aparecem na grade de Vendas (M-528, só
// leitura, pelo /grid). Confere: os helpers e as células da Validade, da Garantia e do Modelo da
// sub-aba saíram; o _patchProduct real não manda `certificado_fim` (nem pinta a linha); nenhuma
// célula abre a Validade; a grade continua com as colunas do certificado só leitura; o SFC compila.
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

async function run() {
  // 1) Os helpers da sub-aba saíram com ela.
  for (const nome of ['ONDE_ESCOLHE_CERTIFICADO', 'certTitulo', 'certModelo', 'certModeloTitulo', 'certConflitoTitulo', 'garantiaDoCertificado',
    'garantiaTitulo', 'validadeTitulo', 'lerDataValidade', 'espelharCertificado', 'VALIDADE_INCOMPLETA', 'dataIncompleta',
    'GARANTIA_DO_CERTIFICADO', 'erroDoProduto', 'erroDaLinha', 'certValidade', 'certValidadeClasse']) {
    assert.ok(!achar(nome), `${nome} saiu (a sub-aba Produtos saiu)`)
  }

  // 2) Nenhuma célula abre a Validade (nem a Garantia): o template não cita certificado_fim e o
  //    commitEditProduct não tem mais o caminho da data.
  const tplLimpo = semComentarios(tpl)
  assert.doesNotMatch(tplLimpo, /certificado_fim|data-col-cert-validade|data-cert-validade|data-cert-modelo|type="date"/)
  assert.doesNotMatch(pega('commitEditProduct'), /certificado_fim|dataIncompleta/)
  assert.doesNotMatch(pega('startEditProduct'), /certificado_fim|certificacao/)

  // 3) O _patchProduct real não manda certificado_fim e não pinta o Fim do certificado.
  const fonte = [pega('nomeDaCelula'), pega('_patchProduct')].join('\n')
  const js = ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(js.diagnostics, [])
  const chamadas = []
  const nada = () => {}
  const cert = { id: 'c1', modelo: 'USM003', fim: '2028-07-30', garantia_meses: 12 }
  const p = { id: 'x', certificacao: cert, cost_kit1: '10.00', preco_catalogo: null }
  const patch = new Function(
    'grid', 'api', 'toast', 'parseDec', 'recomputeCellsForProduct', 'flash', 'isAdmin', 'loadGrid',
    'CODE_LINHAS_DO_CADASTRO', 'LINHAS_DO_CADASTRO', 'loadLinhasDoCadastro',
    `${js.outputText}\nreturn _patchProduct`,
  )({ value: { products: [p] } }, async (url, opts) => { chamadas.push(opts.body); return { ...p, ...opts.body } }, { error: nada },
    (s) => Number(String(s).replace(',', '.')), nada, nada, { value: true }, nada, 'linhas_do_cadastro', '', nada)
  await patch('x', 'certificado_fim', '2030-01-31')
  await patch('x', 'certificado_fim', '')
  assert.deepEqual(chamadas, [], 'a tela Vendas não manda a Validade')
  assert.equal(p.certificacao.fim, '2028-07-30', 'nem pinta o Fim do certificado')

  // 4) A grade de Vendas mostra o certificado (M-528): Certificado, Modelo do certificado e Garantia
  //    meses, do cadastro do produto, só leitura (nenhuma abre edição).
  for (const [chave, rotulo] of [['certificado', 'Certificado'], ['modeloCertificado', 'Modelo do certificado'], ['garantia', 'Garantia meses']]) {
    assert.match(setup, new RegExp(`\\{ chave: '${chave}', rotulo: '${rotulo}', largura: \\d+, grupo: 'certificado' \\}`), rotulo)
  }
  // O tipo do certificado (o /grid e o /products ainda mandam) continua com a garantia.
  assert.match(setup, /type CertificacaoDoProduto = \{[\s\S]*?garantia_meses\?: number \| null[\s\S]*?\}/)

  // 5) O SFC inteiro compila.
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({
    source: tpl, filename, id: 'pricing-tab',
    compilerOptions: { isTS: true, bindingMetadata: script.bindings },
  })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['validadeTitulo', 'garantiaTitulo', 'certModelo']) assert.ok(!script.bindings[b], `${b} saiu do template`)

  console.log('pricing-certificado-garantia: ok')
}
run().catch((e) => { console.error(e); process.exitCode = 1 })
