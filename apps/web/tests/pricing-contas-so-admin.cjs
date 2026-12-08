// Run from apps/web: node tests/pricing-contas-so-admin.cjs
// M-10 (18/11/2026): Kit, Comissão e os pares margem/frete da aba Contas só
// para o ADM; o /accounts e o /grid mandam null a quem não é ADM. Executa as
// funções e computeds reais da página (grupos da grade, colspan) e confere o
// template e o script.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (texto) => {
  const out = ts.transpileModule(texto, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const funcao = (nome) => {
  const n = source.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === nome)
  assert.ok(n, `${nome} existe na página`)
  return n.getText(source)
}
const computado = (nome) => {
  const st = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
  assert.ok(st, `${nome} existe na página`)
  const ini = st.declarationList.declarations.find((d) => d.name.getText(source) === nome).initializer
  assert.ok(ini && ts.isCallExpression(ini) && ini.expression.getText(source) === 'computed', `${nome} é computed`)
  return `const __f = ${ini.arguments[0].getText(source)}`
}
const ref = (v) => ({ value: v })

// ---------- 1) grupos da grade: com kit (ADM) "ML kit N"; sem kit, um por plataforma
const LABELS = { mercadolivre: 'ML', shopee: 'Shopee' }
const platformLabel = (p) => LABELS[p] ?? p
const gridAccounts = ref([])
const grupos = new Function('platformLabel', 'gridAccounts', js([
  funcao('ehCatalogo'), funcao('chavePlataforma'), funcao('rotuloPlataforma'), funcao('grupoDaConta'), funcao('agruparContas'),
  computado('accountGroups'),
  'return __f',
].join('\n')))(platformLabel, gridAccounts)
const conta = (id, platform, kit, canal = 'kit') => ({ id, platform, name: id, canal, kit_number: kit })
const rotulos = (contas) => {
  gridAccounts.value = contas
  return grupos().map((g) => `${g.label}:${g.accounts.map((a) => a.id).join(',')}`)
}
assert.deepEqual(
  rotulos([conta('a', 'mercadolivre', 1), conta('b', 'mercadolivre', 2), conta('c', 'mercadolivre', 2, 'catalogo'), conta('d', 'shopee', 1)]),
  ['ML kit 1:a', 'ML kit 2:b', 'ML Catálogo:c', 'Shopee kit 1:d'],
)
assert.deepEqual(
  rotulos([conta('a', 'mercadolivre', null), conta('b', 'mercadolivre', null), conta('c', 'mercadolivre', null, 'catalogo'), conta('d', 'shopee', null)]),
  ['ML Kit:a,b', 'ML Catálogo:c', 'Shopee:d'],
)
console.log('pricing contas só ADM: grupos da grade ok')

// ---------- 2) colspan da aba Contas
const isAdmin = ref(true)
const nTiposAba = ref(5)
// As anotações que a pessoa vê (M-85): a Margem mínima só para o ADM — o
// `camposAnotacao` real da página, sobre o STORE_NOTE_FIELDS real.
const anotacoes = new Function('computed', 'isAdmin', js([
  source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === 'STORE_NOTE_FIELDS')).getText(source),
  `${computado('camposAnotacao')}\nreturn { STORE_NOTE_FIELDS, camposAnotacao: { get value() { return __f() } } }`,
].join('\n')))((fn) => fn, isAdmin)
assert.deepEqual(anotacoes.STORE_NOTE_FIELDS.filter((f) => f.soAdminVe).map((f) => f.key), ['margem_minima_pct'])
assert.equal(anotacoes.camposAnotacao.value.length, 6)
isAdmin.value = false
assert.deepEqual(anotacoes.camposAnotacao.value.map((f) => f.key),
  ['afiliado_pct', 'desconto_pct', 'ads', 'custo_total_pct', 'observation'], 'sem ADM: sem a Margem mínima')
isAdmin.value = true
// M-51: as colunas escondidas pelo Layout ▾ saem do colspan.
let ocultas = []
const mostraColunaConta = (chave) => !ocultas.includes(chave)
const colunas = new Function('isAdmin', 'nTiposAba', 'camposAnotacao', 'mostraColunaConta',
  js(`${computado('colunasContas')}\nreturn __f`))(isAdmin, nTiposAba, anotacoes.camposAnotacao, mostraColunaConta)
// Plataforma, Conta, Catálogo ML, Salvado (M-586), Equipe (Tipo ML saiu na M-53) + Kit, Comissão,
// 5 pares + Afiliado, Desconto, Ads, Custo total, Margem mínima (ADM), Obs + lixeira.
assert.equal(colunas(), 5 + 2 + 10 + 6 + 1)
isAdmin.value = false
assert.equal(colunas(), 5 + 5 + 1)
ocultas = ['catalogo', 'salvado', 'equipe', 'obs']
assert.equal(colunas(), 2 + 4 + 1, 'sem Catálogo ML, Salvado, Equipe e Obs (Desconto e Custo total ficam)')
ocultas = ['kit', 'comissao']
assert.equal(colunas(), 5 + 5 + 1, 'Kit e Comissão escondidos não mudam nada para quem não é ADM')
isAdmin.value = true
assert.equal(colunas(), 5 + 10 + 6 + 1, 'ADM sem Kit e Comissão')
ocultas = []
// M-93: com 10 categorias ativas, 10 pares marg/frete (20 colunas) no ADM; os outros não mudam.
nTiposAba.value = 10
assert.equal(colunas(), 5 + 2 + 20 + 6 + 1)
isAdmin.value = false
assert.equal(colunas(), 5 + 5 + 1, 'quem não é ADM não vê os pares')
isAdmin.value = true
nTiposAba.value = 5
// M-477 (04/12/2026): a tabela desenha só as colunas de colunasContasNaTela (a real): sem ADM, nenhuma
// das só do ADM; e elas batem com o colspan.
const statement = (nome) => source.statements.find((s) => ts.isVariableStatement(s)
  && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)).getText(source)
const naTela = new Function('isAdmin', 'mostraColunaConta', js([
  statement('STORE_NOTE_FIELDS'), statement('COLUNAS_CONTAS'), 'const colunasContasOrdenadas = { value: COLUNAS_CONTAS }',
  computado('colunasContasNaTela'), 'return () => __f().map((c) => c.chave)',
].join('\n')))(isAdmin, mostraColunaConta)
const largura = () => 2 + naTela().reduce((n, c) => n + (c === 'margem-frete' ? nTiposAba.value * 2 : 1), 0) + 1
assert.deepEqual(naTela(), ['catalogo', 'salvado', 'equipe', 'kit', 'comissao', 'margem-frete', 'afiliado_pct', 'desconto_pct', 'ads',
  'custo_total_pct', 'margem_minima_pct', 'obs'])
assert.equal(largura(), colunas())
isAdmin.value = false
assert.deepEqual(naTela(), ['catalogo', 'salvado', 'equipe', 'afiliado_pct', 'desconto_pct', 'ads', 'custo_total_pct', 'obs'])
assert.equal(largura(), colunas())
isAdmin.value = true
console.log('pricing contas só ADM: colspan ok')

// ---------- 3) script: conta nova sem kit/comissão, recálculo e aviso só do ADM
const novo = funcao('submitNewAcc')
assert.doesNotMatch(novo.slice(0, novo.indexOf('if (isAdmin.value)')), /kit_number|commission/)
assert.match(novo, /if \(isAdmin\.value\) \{\s*body\.kit_number = newAcc\.kit_number \|\| 1\s*if \(newAcc\.commission && !ehMl\) body\.commission/)
assert.match(funcao('recomputeCellsForProduct'), /if \(!grid\.value \|\| !isAdmin\.value\) return/)
// M-529 (06/12/2026): as duas células que gravam na grade (custo/kit e Catálogo) mudam o preço: sem o `if (mudaPreco)`.
// Quem não é ADM relê a grade (o preço vem do servidor); o ADM recalcula aqui e, no Catálogo, relê
// também (revisão da M-529: o bloqueio da célula de catálogo é do servidor).
assert.match(funcao('_patchProduct'), /flash\(id, field\)[\s\S]*?if \(isAdmin\.value\) recomputeCellsForProduct\(id\)\s*if \(grid\.value && \(!isAdmin\.value \|\| field === 'preco_catalogo'\)\) void loadGrid\(\)/)
assert.match(setup, /kit_number: number \| null/)
console.log('pricing contas só ADM: script ok')

// ---------- 4) template
const tpl = descriptor.template.content
const contas = tpl.slice(tpl.indexOf("tab === 'contas'"), tpl.indexOf('<section v-else-if="tab === \'tabela\'"'))
assert.doesNotMatch(contas, /colSpan="30"/, 'colspan fixo saiu')
// M-217: saiu a linha de grupo ("AMAZON · 5 CONTA(S)"); ficam a de carregando e a de lista vazia.
assert.equal((contas.match(/:colspan="colunasContas"/g) || []).length, 2)
const cab = contas.slice(0, contas.indexOf('</thead>'))
// M-477: cada uma só na sua chave, dentro do laço de colunasContasNaTela (que as tira de quem não é ADM).
assert.equal((contas.match(/<template v-for="col in colunasContasNaTela" :key="col\.chave">/g) || []).length, 3)
assert.match(cab, /<th v-else-if="col\.chave === 'kit'"[^>]*data-coluna-so-admin="kit"[^>]*>Kit<\/th>\s*<th v-else-if="col\.chave === 'comissao'"[^>]*data-coluna-so-admin="comissao"[^>]*>Comissão<\/th>\s*<!--[^>]*-->\s*<template v-else-if="col\.chave === 'margem-frete'">\s*<th\s+v-for="\(label, i\) in tiposAba"[\s\S]*?<\/th>\s*<\/template>/)
// Linha de adicionar conta: kit, comissão e os "—" dos pares, só ADM.
assert.match(contas, /<template v-for="col in colunasContasNaTela" :key="col\.chave">\s*<td v-if="col\.chave === 'kit'"[^>]*>\s*<input\s+v-model\.number="newAcc\.kit_number"[\s\S]*?<template v-else-if="col\.chave === 'comissao'">[\s\S]*?v-model="newAcc\.commission"[\s\S]*?<template v-else-if="col\.chave === 'margem-frete'">\s*<td v-for="i in nTiposAba \* 2"[^>]*>—<\/td>\s*<\/template>/)
// Linha da conta: kit, comissão e pares, cada um só na sua chave.
const linha = contas.slice(contas.indexOf('<!-- kit, comissão e pares marg/frete: só ADM (M-10) -->'))
assert.match(linha, /^<!-- kit, comissão e pares marg\/frete: só ADM \(M-10\) -->\s*<!-- kit -->\s*<td\s+v-else-if="col\.chave === 'kit'"/)
const fimBloco = linha.indexOf('<!-- afiliado / desconto / ads / custo total / margem mínima / obs (M-55/M-56/M-85) -->')
assert.ok(fimBloco > 0)
const bloco = linha.slice(0, fimBloco)
for (const campo of ["'kit_number'", "'commission'", '`margin${t}`', '`shipping${t}`']) {
  assert.ok(bloco.includes(campo), `${campo} dentro do bloco só ADM`)
}
assert.deepEqual([...bloco.matchAll(/v-else-if="col\.chave === '([^']+)'/g)].map((m) => m[1]), ['kit', 'comissao', 'comissao', 'margem-frete'])
assert.ok(!contas.slice(contas.indexOf('<!-- afiliado / desconto / ads / custo total / margem mínima / obs')).includes("'commission'"))
// A janela da comissão do ML (M-53) também fica dentro do bloco só ADM.
assert.ok(bloco.includes('data-janela-comissao-ml'), 'comissão do ML só ADM')
// "Margens" do Catálogo ML (M-54; M-585: ao passar o mouse na célula marcada, abre a
// janela só das margens): só ADM, com editar Contas e o catálogo ligado.
assert.match(contas, /<button\s+v-if="podeAbrirMargensCatalogo\(acc\)"[^>]*?data-acao="margens-catalogo"/)
assert.match(funcao('podeAbrirMargensCatalogo'), /return isAdmin\.value && canEditContas\.value && podeTerCatalogo\(acc\) && catalogoAtivo\(acc\)/)
assert.match(funcao('abrirMargensCatalogo'), /if \(!podeAbrirMargensCatalogo\(acc\)\) return/)
assert.match(funcao('salvarMargensCatalogo'), /!podeAbrirMargensCatalogo\(acc\)/)
// M-51 (25/11/2026): o título e a frase de baixo (com a contagem de pares)
// saíram da aba Contas.
assert.doesNotMatch(contas, /pares margem\/frete por tipo/)
assert.doesNotMatch(contas, /Contas de Venda/)
// Aviso de margem negativa (precisa de kit e frete): só ADM.
assert.match(tpl, /v-if="isAdmin && negativeMarginCount > 0"\s*data-aviso-margem-negativa/)
console.log('pricing contas só ADM: template ok')

// ---------- 5) Ajuda · Contas, item "Margem mínima (ADM)" (M-323, 03/12/2026): só as categorias que
// obedecem à margem mínima entram no cálculo do Custo total.
{
  const st = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === 'AJUDA_CONTAS'))
  assert.ok(st, 'AJUDA_CONTAS existe na página')
  const AJUDA = new Function(`${js(st.getText(source))}\nreturn AJUDA_CONTAS`)()
  const item = AJUDA.conteudo.find((s) => s.titulo === 'Colunas').itens.find((i) => i.termo === 'Margem mínima (ADM)')
  assert.ok(item, 'item Margem mínima (ADM)')
  assert.ok(item.texto.includes('a folga entre a menor marg das categorias que obedecem à margem mínima e a Margem mínima'))
  assert.ok(item.texto.includes('Muda sozinho quando mudam a Margem mínima, uma marg, a comissão ou a marcação da categoria.'))
  assert.ok(item.texto.endsWith('Categoria desmarcada em Cadastros › Categoria de venda fica fora deste cálculo.'))
  for (const antigo of ['a menor marg da conta e a Margem mínima', 'uma marg ou a comissão.']) {
    assert.ok(!JSON.stringify(AJUDA).includes(antigo), `saiu: ${antigo}`)
  }
  // O resto do item não muda (o só ADM, o exemplo e a borda vermelha).
  for (const trecho of ['só o administrador vê e muda', 'Custo total 9%', 'borda vermelha até alguém corrigir']) {
    assert.ok(item.texto.includes(trecho), trecho)
  }
}
console.log('pricing contas só ADM: ajuda ok')
console.log('pricing-contas-so-admin: ok')
