// M-776 (11/12/2026): Produtos (antigo) segue o cadastro de Plataforma (M-756): colunas de vínculo
// na ordem do cadastro e com o Nome (o ML em duas: Clássico e Premium), as cinco de sempre (ML,
// Shopee, Amazon, TikTok, Magalu) e as outras só com conta; nomes e selos pelo cadastro, "Bling"
// fixo e código fora do cadastro cru. Roda as declarações REAIS de pages/produtos.vue e
// components/ProdutosAnunciosPainel.vue com o cadastro de mentira (tests/plataformas-vendas-duble.cjs).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')
const PV = require('./plataformas-vendas-duble.cjs')

function ler(rel) {
  const { descriptor } = parse(fs.readFileSync(path.join(__dirname, '..', rel), 'utf8'))
  const src = descriptor.scriptSetup.content
  return { src, fonte: ts.createSourceFile('x.ts', src, ts.ScriptTarget.ES2022, true), template: descriptor.template.content }
}
const js = (t) => ts.transpileModule(t, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText
function declaracao({ fonte }, nome) {
  const st = fonte.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
    || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(fonte) === nome))
    || (ts.isTypeAliasDeclaration(s) && s.name.text === nome))
  assert.ok(st, `${nome} existe`)
  return js(st.getText(fonte))
}
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })

const P = ler('pages/produtos.vue')
const NOMES = ['nomePlataforma', 'PLATAFORMAS_SEMPRE', 'colunasDaPlataforma', 'colunasVinculo', 'chavesVinculo', 'totalColunasProdutos', 'linkCol']
function produtos({ contas = [], lista = PV.ONZE } = {}) {
  const ctx = {
    ref, computed, plataformas: PV.usePlataformas(lista),
    marketplaceIntegrations: ref(contas.map((platform, i) => ({ id: `i${i}`, platform, name: `conta ${i}` }))),
  }
  return new Function(...Object.keys(ctx), `${NOMES.map((n) => declaracao(P, n)).join('\n')}\nreturn { ${NOMES.join(', ')} }`)(...Object.values(ctx))
}
const rotulos = (m) => m.colunasVinculo.value.map((c) => c.rotulo)

{
  // Sem conta de outra plataforma: Bling (fora daqui), as cinco de sempre na ordem do cadastro, Status.
  const m = produtos()
  assert.deepEqual(rotulos(m), ['ML Clássico', 'ML Premium', 'Shopee', 'Amazon', 'TikTok', 'Magalu'])
  assert.deepEqual(m.chavesVinculo.value, ['ml_classico', 'ml_premium', 'shopee', 'amazon', 'tiktok', 'magalu'])
  assert.equal(m.totalColunasProdutos.value, 13, 'o mesmo colspan de antes')
  // Com conta na Temu e no Carrefour (e na Shopee): elas entram, na ordem do cadastro; sem coluna vazia.
  const c = produtos({ contas: ['temu', 'carrefour', 'shopee', 'bling'] })
  assert.deepEqual(rotulos(c), ['ML Clássico', 'ML Premium', 'Shopee', 'Amazon', 'Temu', 'TikTok', 'Magalu', 'Carrefour'])
  assert.equal(c.totalColunasProdutos.value, 15)
  assert.ok(!rotulos(c).includes('AliExpress') && !rotulos(c).includes('Site'), 'sem conta, sem coluna')
  // Renomear o ml: "Mercado Livre Clássico" e "Mercado Livre Premium"; as chaves não mudam.
  const r = produtos({ lista: PV.ONZE.map((p) => (p.codigo === 'ml' ? { ...p, nome: 'Mercado Livre' } : p)) })
  assert.deepEqual(rotulos(r).slice(0, 2), ['Mercado Livre Clássico', 'Mercado Livre Premium'])
  assert.deepEqual(r.chavesVinculo.value.slice(0, 2), ['ml_classico', 'ml_premium'])
  // Plataforma de teste no cadastro, sem conta: sem coluna. Conta fora do cadastro: coluna no fim, código cru.
  const comNova = [...PV.ONZE.slice(0, 2), { codigo: 'kabum', nome: 'KaBuM', ordem: 3, simbolo: '' }, ...PV.ONZE.slice(2)]
  assert.ok(!rotulos(produtos({ lista: comNova })).includes('KaBuM'))
  assert.deepEqual(rotulos(produtos({ lista: comNova, contas: ['kabum'] })).slice(2, 4), ['Shopee', 'KaBuM'])
  assert.deepEqual(rotulos(produtos({ contas: ['xyz'] })).at(-1), 'xyz', 'nada some: fora do cadastro, cru e no fim')
  console.log('produtos-plataformas-m776: colunas de vínculo ok')
}
{
  const m = produtos({ contas: ['temu'] })
  // Os vínculos caem na coluna do código (o ML pelo tipo do anúncio, como antes).
  assert.equal(m.linkCol({ platform: 'ml', listing_type: 'gold_pro' }), 'ml_premium')
  assert.equal(m.linkCol({ platform: 'ml', listing_type: 'gold_special' }), 'ml_classico')
  assert.equal(m.linkCol({ platform: 'ml', listing_type: null }), 'ml_classico')
  assert.equal(m.linkCol({ platform: 'shopee' }), 'shopee')
  assert.equal(m.linkCol({ platform: 'temu' }), 'temu')
  assert.ok(m.chavesVinculo.value.includes(m.linkCol({ platform: 'temu' })), 'o vínculo da Temu tem coluna')
  // Nomes: o do cadastro; "Bling" fixo; fora do cadastro, o código cru.
  assert.deepEqual(['ml', 'shopee', 'tiktok', 'aliexpress', 'bling', 'xyz', '', null].map(m.nomePlataforma),
    ['ML', 'Shopee', 'TikTok', 'AliExpress', 'Bling', 'xyz', '', ''])
  console.log('produtos-plataformas-m776: vínculo e nomes ok')
}
{
  // Template: cabeçalho e células pelas colunas do cadastro; o colspan segue o número de colunas;
  // selos e cartão do celular pelo nome.
  const t = P.template
  assert.match(t, /<th v-for="c in colunasVinculo" :key="c\.chave"[^>]*>\{\{ c\.rotulo \}\}<\/th>/)
  assert.match(t, /<td v-for="col in chavesVinculo" :key="col"/)
  assert.doesNotMatch(t, /colspan="13"/)
  assert.equal((t.match(/:colspan="totalColunasProdutos"/g) || []).length, 2)
  assert.doesNotMatch(t, /mobilePlatformLabels/)
  assert.doesNotMatch(t, /\{\{ integ\.platform \}\}/, 'selo com o nome, não o código')
  assert.match(t, /\{\{ nomePlataforma\(anuncio\.plataforma\) \}\}/)
  assert.match(t, /\{\{ nomePlataforma\(link\.platform\) \}\}/)
  // O "+ vincular" manual continua só Amazon e TikTok.
  assert.match(t, /v-if="\(col === 'amazon' \|\| col === 'tiktok'\) && hasIntegrationsForCol\(col\)"/)
  assert.doesNotMatch(P.src, /'Mercado Livre'/, 'sem nome fixo do ML')
  console.log('produtos-plataformas-m776: template ok')
}
{
  // Aba Anúncios: nome do canal pelo cadastro; "Bling" fixo; filtro com a lista do cadastro + Bling no fim.
  const A = ler('components/ProdutosAnunciosPainel.vue')
  const nomeDoCanal = new Function('plataformas', `${declaracao(A, 'nomeDoCanal')}\nreturn nomeDoCanal`)(PV.usePlataformas())
  assert.deepEqual(['ml', 'shopee', 'shein', 'netshoes', 'site', 'bling', 'xyz', null].map(nomeDoCanal),
    ['ML', 'Shopee', 'Shein', 'Netshoes', 'Site', 'Bling', 'xyz', ''])
  assert.match(A.template, /<option v-for="pl in plataformas\.lista\(\)" :key="pl\.codigo" :value="pl\.codigo"[^>]*>\{\{ pl\.nome \}\}<\/option>\s*<option value="bling">Bling<\/option>/)
  assert.doesNotMatch(A.src, /PLATFORM_LABEL/)
  console.log('produtos-plataformas-m776: aba Anúncios ok')
}
console.log('produtos-plataformas-m776: ok')
