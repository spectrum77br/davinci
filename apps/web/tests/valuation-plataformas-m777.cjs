// Run from apps/web: node tests/valuation-plataformas-m777.cjs
// M-777 (11/12/2026): Financeiro › Valuation segue o cadastro de Plataforma (Cadastros › Contas).
//  - A Receber: o cabeçalho de cada coluna é o Nome do cadastro ('mercadolivre' vale ml); chave fora
//    do cadastro com a 1ª letra maiúscula, como antes. (A ordem das colunas vem do servidor.)
//  - Resumo › "Margem operacional — plataforma": nome do cadastro e ordem do cadastro; fora do
//    cadastro (inclusive "Sem marketplace") no fim, em A–Z. O bloco "— categoria" continua A–Z.
// Executa as funções reais da página (sem API nem DOM) com um dublê do composable usePlataformas
// (o de verdade é a base M-756) e confere a marcação do cabeçalho.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/financeiro/valuation.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (texto) => {
  const out = ts.transpileModule(texto, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const funcao = (nome) => {
  const n = source.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === nome)
  assert.ok(n, `${nome} existe na página`)
  return js(n.getText(source))
}
const constante = (nome) => {
  const st = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
  assert.ok(st, `${nome} existe na página`)
  return js(st.getText(source))
}

// Dublê do cadastro (as funções leem na hora).
const ONZE = [['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site']]
let cadastro = []
const usarCadastro = (pares) => { cadastro = pares.map(([codigo, nome], k) => ({ codigo, nome, ordem: k + 1, simbolo: '' })) }
usarCadastro(ONZE)
const codigo = (c) => { const x = String(c ?? '').replace(/\s+/g, '').toLowerCase(); return x === 'mercadolivre' ? 'ml' : x }
const usePlataformas = () => ({
  lista: () => cadastro,
  nome: (c, padrao) => cadastro.find((p) => p.codigo === codigo(c))?.nome ?? (padrao !== undefined ? padrao : String(c ?? '')),
  ordem: (c) => cadastro.find((p) => p.codigo === codigo(c))?.ordem ?? 9999,
})

assert.match(setup, /import \{ usePlataformas \} from '~\/composables\/usePlataformas'/)
assert.doesNotMatch(setup, /const mktLabel\b/, 'saiu o dicionário fixo')

const nomes = ['pivotMargem', 'ordemPlataforma', 'mktTitle']
const f = new Function('usePlataformas', [
  constante('plataformas'),
  ...nomes.map(funcao),
  `return { ${nomes.join(', ')} }`,
].join('\n'))(usePlataformas)

// ---------- 1) A Receber › cabeçalho das colunas
assert.equal(f.mktTitle('ml'), 'ML', '"Mercado Livre" virou "ML"')
assert.equal(f.mktTitle('mercadolivre'), 'ML', "'mercadolivre' vale ml")
assert.equal(f.mktTitle('tiktok'), 'TikTok')
assert.equal(f.mktTitle('aliexpress'), 'AliExpress')
assert.equal(f.mktTitle('netshoes'), 'Netshoes')
assert.equal(f.mktTitle('nova'), 'Nova', 'fora do cadastro: 1ª letra maiúscula, como antes')
assert.equal(f.mktTitle('Sem marketplace'), 'Sem marketplace')
// O cabeçalho usa mktTitle com a chave do servidor (a ordem vem de lá).
assert.match(tpl, /v-for="m in saldo\.marketplaces"[\s\S]{0,300}\{\{ mktTitle\(m\) \}\}/)

// ---------- 2) Resumo › Margem operacional — plataforma
const secoes = (grps) => [{ mes: '2026-12', linhas: grps.map((grp, i) => ({ grp, faturamento: 100 + i, rentabilidade: 10 + i, margem: 10, giro: 1 })),
  total_faturamento: 1, total_rentabilidade: 1, total_margem: 1, total_giro: 1 }]
const grps = ['Sem marketplace', 'shopee', 'tiktok', 'ml', 'temu', 'zeta', 'amazon', 'alfa']
const plat = f.pivotMargem(secoes(grps), f.ordemPlataforma)
assert.deepEqual(plat.rows.map((r) => r.grp), ['ml', 'shopee', 'amazon', 'temu', 'tiktok', 'alfa', 'Sem marketplace', 'zeta'],
  'ordem do cadastro (ML primeiro, Temu antes de TikTok); fora dele no fim, A–Z pelo nome')
assert.deepEqual(plat.rows.map((r) => f.mktTitle(r.grp)), ['ML', 'Shopee', 'Amazon', 'Temu', 'TikTok', 'Alfa', 'Sem marketplace', 'Zeta'])
// Mesmas linhas e mesmos valores: só a ordem muda.
const az = f.pivotMargem(secoes(grps))
assert.deepEqual([...plat.rows].sort((a, b) => a.grp.localeCompare(b.grp)), [...az.rows].sort((a, b) => a.grp.localeCompare(b.grp)))
assert.equal(plat.rows.find((r) => r.grp === 'ml').faturamento[0], 103)
// Só as que têm venda no período: nada de linha a mais.
assert.equal(f.pivotMargem(secoes(['shopee']), f.ordemPlataforma).rows.length, 1)
// O bloco por categoria continua A–Z (sem o segundo argumento).
assert.deepEqual(f.pivotMargem(secoes(['Mala', 'Celular', 'Eletro'])).rows.map((r) => r.grp), ['Celular', 'Eletro', 'Mala'])
assert.match(setup, /const catTabela = computed\(\(\) => pivotMargem\(resumo\.value\?\.por_categoria\)\)/)
assert.match(setup, /const mktTabela = computed\(\(\) => pivotMargem\(resumo\.value\?\.por_marketplace, ordemPlataforma\)\)/)

// ---------- 3) Renomear e reordenar no cadastro muda a tela sem publicar código
usarCadastro([['shopee', 'Shopee'], ['ml', 'Mercado Livre'], ...ONZE.filter(([c]) => c !== 'ml' && c !== 'shopee')])
assert.equal(f.mktTitle('ml'), 'Mercado Livre')
assert.deepEqual(f.pivotMargem(secoes(['ml', 'shopee', 'Sem marketplace']), f.ordemPlataforma).rows.map((r) => r.grp),
  ['shopee', 'ml', 'Sem marketplace'])
usarCadastro(ONZE)

console.log('valuation-plataformas-m777: ok')
