// Run from apps/web: node tests/m529-textos-sem-subaba-produtos.cjs
// M-529 (fechamento, 06/12/2026): a sub-aba Produtos da tela Vendas saiu. Nenhum texto que aparece na tela
// manda mais a "Vendas › Produtos" (nem à "coluna Garantia" dela): a Garantia é digitada no produto (M-525,
// Estoque › Produtos, Garantia do produto); o EAN também; fotos e MEGA ficam no cadastro do produto e no menu
// Configuração do Produtos 2. Confere os textos (template e strings do código, sem os comentários) das telas de
// Garantia, da Ajuda do Produtos 2 e do cadastro do ERP, e as frases novas no lugar.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const web = (rel) => path.resolve(__dirname, '..', rel)
const erp = (rel) => path.resolve(__dirname, '../../api/app/erp_local/static', rel)
const ANTIGO = /Vendas › Produtos|Tabela de Preços › Produtos|coluna Garantia|sub-aba Produtos/

// Os textos de um código TS/JS (strings e templates), sem os comentários.
function textosDoCodigo(codigo, arquivo, kind = ts.ScriptKind.TS) {
  const fonte = ts.createSourceFile(arquivo, codigo, ts.ScriptTarget.Latest, true, kind)
  const out = []
  const visitar = (n) => {
    if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n) || ts.isTemplateHead(n)
      || ts.isTemplateMiddle(n) || ts.isTemplateTail(n)) out.push(n.text)
    ts.forEachChild(n, visitar)
  }
  visitar(fonte)
  return out
}
// O que a tela mostra de um .vue: o template sem os comentários e as strings dos scripts.
function textosDoVue(rel) {
  const filename = web(rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], rel)
  const tpl = (descriptor.template?.content || '').replace(/<!--[\s\S]*?-->/g, '')
  const scripts = [descriptor.script, descriptor.scriptSetup].filter(Boolean).map((s) => s.content)
  return [tpl, ...scripts.flatMap((s) => textosDoCodigo(s, filename))].join('\n')
}
const textos = {
  'pages/garantias.vue': textosDoVue('pages/garantias.vue'),
  'components/GarantiaDetalhe.vue': textosDoVue('components/GarantiaDetalhe.vue'),
  'components/GarantiaForm.vue': textosDoVue('components/GarantiaForm.vue'),
  'components/GarantiaVincular.vue': textosDoVue('components/GarantiaVincular.vue'),
  'components/GarantiaHistorico.vue': textosDoVue('components/GarantiaHistorico.vue'),
  'components/GarantiaResumo.vue': textosDoVue('components/GarantiaResumo.vue'),
  'components/AtendimentoGarantia.vue': textosDoVue('components/AtendimentoGarantia.vue'),
  'pages/erp-produtos.vue': textosDoVue('pages/erp-produtos.vue'),
  'lib/garantias.ts': textosDoCodigo(fs.readFileSync(web('lib/garantias.ts'), 'utf8'), 'garantias.ts').join('\n'),
  'erp product-details.js': textosDoCodigo(fs.readFileSync(erp('product-details.js'), 'utf8'), 'product-details.js', ts.ScriptKind.JS).join('\n'),
  'erp product-list.js': textosDoCodigo(fs.readFileSync(erp('product-list.js'), 'utf8'), 'product-list.js', ts.ScriptKind.JS).join('\n'),
}
for (const [arquivo, t] of Object.entries(textos)) {
  assert.doesNotMatch(t, ANTIGO, `${arquivo}: nenhum texto manda à sub-aba Produtos que saiu`)
}

// As frases no lugar: o prazo é a Garantia do produto, em Estoque › Produtos.
const G = 'na Garantia do produto, em Estoque › Produtos'
const tem = (arquivo, frase) => assert.ok(textos[arquivo].includes(frase), `${arquivo}: ${frase}`)
tem('pages/garantias.vue', `O produto foi vendido sem garantia (prazo 0 ${G}).`)
tem('pages/garantias.vue', 'O produto não tem prazo da garantia em Estoque › Produtos (Garantia do produto): a garantia fica sem data final até ele ser cadastrado.')
tem('pages/garantias.vue', 'prazo do produto em Estoque › Produtos</strong> (Garantia do produto, em meses)')
tem('pages/garantias.vue', 'Produto sem prazo em Estoque › Produtos: a garantia fica sem data final')
tem('pages/garantias.vue', 'só os produtos da tela Vendas.')
tem('pages/garantias.vue', `title="prazo não cadastrado ${G}"`)
tem('pages/garantias.vue', 'title="o prazo da garantia do produto (Estoque › Produtos, Garantia do produto)"')
tem('pages/garantias.vue', 'title="o SKU não está na tela Vendas: o nome é o da nota fiscal"')
tem('components/GarantiaForm.vue', 'fim = entrega + o prazo do produto em Estoque › Produtos (Garantia do produto)')
tem('components/GarantiaHistorico.vue', `title="o produto foi vendido sem garantia (prazo 0 ${G})"`)
tem('components/GarantiaHistorico.vue', 'title="o produto não tem o prazo da garantia em Estoque › Produtos (Garantia do produto)"')
tem('components/GarantiaDetalhe.vue', `o produto foi vendido sem garantia (prazo 0 ${G}, como o avulso).`)
tem('components/GarantiaDetalhe.vue', 'o produto não tem o prazo da garantia em Estoque › Produtos (Garantia do produto, em meses).')
tem('components/GarantiaVincular.vue', 'o produto não tem prazo em Estoque › Produtos (Garantia do produto): vale o prazo antigo deste tipo')
tem('components/GarantiaVincular.vue', 'O produto não tem prazo em Estoque › Produtos (Garantia do produto): escolha o tipo do problema')
tem('components/GarantiaResumo.vue', 'title="O modelo na tela Vendas (o vendido fora dela fica só na aba Garantia)."')
tem('lib/garantias.ts', 'o produto não tem o prazo da garantia em Estoque › Produtos (Garantia do produto, em meses) — sem ele não há data final')
tem('lib/garantias.ts', `o produto foi vendido sem garantia (prazo 0 ${G}, como o avulso)`)
tem('lib/garantias.ts', 'o produto ainda não tem o prazo em Estoque › Produtos (Garantia do produto)')
// O cadastro do ERP: o EAN digitado não promete mais o da linha de volta; a Garantia antes da carga é só leitura.
tem('erp product-details.js', ' em todas as tags. Em branco apaga o digitado.')
tem('erp product-details.js', 'Só leitura.')
// Nenhum texto novo cita o Bling.
for (const frase of [G, 'Estoque › Produtos (Garantia do produto)']) assert.doesNotMatch(frase, /Bling/)
console.log('m529-textos-sem-subaba-produtos: ok')
