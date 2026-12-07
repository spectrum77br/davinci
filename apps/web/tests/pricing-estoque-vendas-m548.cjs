// Run from apps/web: node tests/pricing-estoque-vendas-m548.cjs
// M-548 (06/12/2026, pedido do dono): a coluna Estoque da Vendas mostra o Disponível do
// Estoque › Produtos (GET /api/pricing/estoque-vendas, uma leitura por aba), com a dica
// "Disponível no Estoque…"; Estoque sem resposta = "—" e "Estoque indisponível agora";
// nenhuma dica da tela cita o sistema antigo ("Bling").
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '..', 'pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const template = descriptor.template.content.replace(/<!--[\s\S]*?-->/g, '')

// Os textos de um código TS (strings e templates), sem os comentários.
function textosDoCodigo(codigo) {
  const fonte = ts.createSourceFile('x.ts', codigo, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  const out = []
  const visitar = (n) => {
    if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n) || ts.isTemplateHead(n)
      || ts.isTemplateMiddle(n) || ts.isTemplateTail(n)) out.push(n.text)
    ts.forEachChild(n, visitar)
  }
  visitar(fonte)
  return out
}

// ---------- 1) a leitura nova (o /stock-map fica para quem ainda o usa)
{
  assert.match(setup, /api<Record<string, EstoqueDetalhe>>\(`\/api\/pricing\/estoque-vendas\$\{qs\}`\)/)
  assert.doesNotMatch(setup, /\/api\/pricing\/stock-map/, 'a Vendas não lê mais a cópia do Postgres')
  // Sem número (saldo desconhecido): "—" na célula, nunca 0.
  assert.match(template, /estoqueEstado === 'carregando' \? '…' : estoqueEstado === 'erro' \? '—' : stockMap\[prod\.id\] \?\? '—'/)
  console.log('pricing-estoque-vendas-m548: leitura e célula ok')
}

// ---------- 2) a dica da célula
{
  const ini = setup.indexOf('const ESTOQUE_INDISPONIVEL')
  const fim = setup.indexOf('// ---------- Reposição (02/11/2026', ini)
  assert.ok(ini > 0 && fim > ini, 'achou a dica do Estoque')
  const js = ts.transpileModule(setup.slice(ini, fim), { compilerOptions: { target: ts.ScriptTarget.ES2020 } }).outputText
  const montar = (estado, partes, mapa) => new Function('estoqueEstado', 'stockPartes', 'stockMap', `${js}\nreturn tituloEstoque`)(
    { value: estado }, { value: partes }, { value: mapa })
  const A001 = [['a001.cd', 200], ['a001.ci', 414], ['a001.pi', 479], ['a001.ra', 492], ['a001.sa', 0], ['a001.sp', 197]]
    .map(([sku, estoque]) => ({ sku, estoque, peca: 'a001' }))
  const titulo = montar('ok', { z: [{ sku: 'z0217', estoque: 9, peca: 'z0217' }], a: A001 }, { z: 9, a: 1782, v: 0 })
  assert.equal(titulo('z'), 'Disponível no Estoque: z0217 9')
  assert.equal(titulo('a'), 'Disponível no Estoque, soma: a001.cd 200 + a001.ci 414 + a001.pi 479 + a001.ra 492 + a001.sa 0 + a001.sp 197 = 1782')
  assert.equal(titulo('v'), 'Disponível no Estoque: 0', 'linha sem código no Estoque')
  assert.equal(titulo('sem'), 'Estoque indisponível agora', 'saldo desconhecido')
  assert.equal(montar('erro', {}, {})('z'), 'Estoque indisponível agora', 'Estoque sem resposta')
  assert.equal(montar('carregando', {}, {})('z'), 'carregando…')
  console.log('pricing-estoque-vendas-m548: dica da célula ok')
}

// ---------- 3) nenhuma dica da tela cita o sistema antigo
{
  assert.doesNotMatch(template, /bling/i, 'nenhum texto do template cita o Bling')
  const achados = textosDoCodigo(setup).filter((t) => /bling/i.test(t))
  assert.deepEqual(achados, [], 'nenhum texto do código cita o Bling')
  console.log('pricing-estoque-vendas-m548: dicas sem "Bling" ok')
}

console.log('PASS: M-548 — Estoque da Vendas = Disponível do Estoque › Produtos, dicas "Disponível no Estoque", "—" sem resposta')
