// node tests/plataformas-vendas-lib.cjs — M-768/M-769 (11/12/2026): a peça comum da Vendas sobre o
// cadastro de Plataforma (lib/plataformasVendas.ts). O código da Vendas continua o de hoje
// ('mercadolivre' é o "ml" do cadastro); só o nome vem do cadastro; o Site fica fora; código fora
// do cadastro aparece cru e vai para o fim.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const fonte = fs.readFileSync(path.resolve(__dirname, '../lib/plataformasVendas.ts'), 'utf8')
const js = ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const L = {}
new Function('exports', 'require', js)(L, require)

// As 11 da reserva/cadastro inicial da M-756, na ordem dela.
const ONZE = [
  ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' }))
const cadastro = (lista) => ({ lista: () => lista })

// ---------- código do cadastro → código da Vendas
assert.equal(L.codigoNaVendas('ml'), 'mercadolivre')
assert.equal(L.codigoNaVendas(' ML '), 'mercadolivre')
assert.equal(L.codigoNaVendas('shopee'), 'shopee')
assert.equal(L.codigoNaVendas('nova'), 'nova', 'código novo passa como ele mesmo')
assert.ok(L.FORA_DA_VENDAS.has('site'))

// ---------- as 11 de hoje: as 10 da Vendas, mesmos nomes de hoje, na ordem do cadastro, sem Site
{
  const v = L.plataformasVendas(cadastro(ONZE))
  assert.deepEqual(v.plataformasDaVendas(), [
    { value: 'mercadolivre', label: 'ML' }, { value: 'shopee', label: 'Shopee' }, { value: 'amazon', label: 'Amazon' },
    { value: 'aliexpress', label: 'AliExpress' }, { value: 'temu', label: 'Temu' }, { value: 'tiktok', label: 'TikTok' },
    { value: 'shein', label: 'Shein' }, { value: 'magalu', label: 'Magalu' }, { value: 'carrefour', label: 'Carrefour' },
    { value: 'netshoes', label: 'Netshoes' },
  ])
  // Os nomes de hoje da Vendas (o PLATFORMS fixo de antes), letra por letra.
  const HOJE = { aliexpress: 'AliExpress', amazon: 'Amazon', carrefour: 'Carrefour', magalu: 'Magalu', mercadolivre: 'ML',
    netshoes: 'Netshoes', shein: 'Shein', shopee: 'Shopee', temu: 'Temu', tiktok: 'TikTok' }
  for (const [c, nome] of Object.entries(HOJE)) assert.equal(v.nomeNaVendas(c), nome, `${c}: o nome de hoje`)
  assert.equal(v.nomeNaVendas('ml'), 'ML', 'o código do cadastro também vale')
  assert.equal(v.nomeNaVendas('xpto'), 'xpto', 'fora do cadastro: o próprio código')
  assert.equal(v.nomeNaVendas(''), '')
  assert.deepEqual(['mercadolivre', 'shopee', 'amazon', 'netshoes'].map(v.ordemNaVendas), [0, 1, 2, 9])
  assert.equal(v.ordemNaVendas('xpto'), L.FORA_DO_CADASTRO)
  assert.equal(v.ordemNaVendas('site'), L.FORA_DO_CADASTRO, 'o Site não está na Vendas')
}

// ---------- plataforma nova, renomear o ml, mudar a ordem: segue o cadastro na hora
{
  let lista = ONZE
  const v = L.plataformasVendas({ lista: () => lista })
  lista = [...ONZE.slice(0, 2), { codigo: 'kabum', nome: 'KaBuM', ordem: 3 }, ...ONZE.slice(2)]
  assert.deepEqual(v.plataformasDaVendas().map((p) => p.value).slice(0, 4), ['mercadolivre', 'shopee', 'kabum', 'amazon'])
  assert.equal(v.nomeNaVendas('kabum'), 'KaBuM')
  assert.equal(v.ordemNaVendas('kabum'), 2)
  lista = ONZE.map((p) => (p.codigo === 'ml' ? { ...p, nome: 'Mercado Livre' } : p))
  assert.equal(v.nomeNaVendas('mercadolivre'), 'Mercado Livre')
  assert.equal(v.plataformasDaVendas()[0].label, 'Mercado Livre')
  assert.equal(v.nomeNaVendas('kabum'), 'kabum', 'saiu do cadastro: volta a ser o código')
}

console.log('plataformas-vendas-lib: ok')
