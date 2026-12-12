// Peça comum dos testes da Vendas (M-768/M-769, 11/12/2026): o cadastro de Plataforma (M-756) de
// mentira, com as 11 de hoje, e a peça REAL da Vendas por cima dele (lib/plataformasVendas.ts).
// Uso: const P = require('./plataformas-vendas-duble.cjs'); P.vendas() → { plataformasDaVendas,
// nomeNaVendas, ordemNaVendas } sobre as 11; P.vendas(lista) sobre outra lista (plataforma nova,
// ml renomeado…); P.usePlataformas(lista) = o dublê do composable; P.ONZE = a reserva.
// Rodado sozinho (node tests/plataformas-vendas-duble.cjs) só confere que carrega.
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const lib = {}
new Function('exports', 'require', ts.transpileModule(fs.readFileSync(path.resolve(__dirname, '../lib/plataformasVendas.ts'), 'utf8'), {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText)(lib, require)

const ONZE = [
  ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' }))

function usePlataformas(lista = ONZE) {
  const ler = () => (typeof lista === 'function' ? lista() : lista)
  return {
    lista: ler,
    nome: (c, padrao) => ler().find((p) => p.codigo === (c === 'mercadolivre' ? 'ml' : c))?.nome ?? padrao ?? c,
    ordem: (c) => ler().find((p) => p.codigo === c)?.ordem ?? 9999,
    simbolo: () => '',
  }
}

module.exports = {
  ONZE,
  lib,
  usePlataformas,
  plataformasVendas: lib.plataformasVendas,
  vendas: (lista = ONZE) => lib.plataformasVendas(usePlataformas(lista)),
}

if (require.main === module) {
  const v = module.exports.vendas()
  if (v.nomeNaVendas('mercadolivre') !== 'ML' || v.plataformasDaVendas().length !== 10) throw new Error('dublê quebrado')
  console.log('plataformas-vendas-duble: ok')
}
