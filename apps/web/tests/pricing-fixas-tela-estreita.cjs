// Run from apps/web: node tests/pricing-fixas-tela-estreita.cjs
// Tabela de Preços — tela estreita (02/12/2026, junto da M-289): com Produto
// modelo, Categoria de venda e Condição de venda marcadas, a parte fixa chega a
// 1.268px; quando sobra menos que 152px (2 colunas de conta), só a Descrição
// continua presa e as outras fixas rolam com as contas. Confere a regra
// (executando estiloFixa/fixasSoltas de verdade) e o template.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const texto = fs.readFileSync(filename, 'utf8')
const { descriptor } = parse(texto, { filename })
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content

const trecho = (inicio, fim) => {
  const a = setup.indexOf(inicio)
  assert.ok(a >= 0, inicio)
  const b = setup.indexOf(fim, a)
  assert.ok(b > a, fim)
  return setup.slice(a, b)
}
const blocoFixas = trecho('const fixasSoltas = computed(', '\n})\n') + '\n})\n'
const blocoEstilo = trecho('const COLUNAS_LARGURA_EXATA', '\n}\n') + '\n}\n'
const codigo = ts.transpileModule(blocoFixas + blocoEstilo + '\nreturn { fixasSoltas, estiloFixa }', { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText

const montar = (larguras, larguraGrade) => {
  let left = 0
  const colunas = larguras.map(([chave, largura]) => { const c = { chave, largura, left }; left += largura; return c })
  const colunasFixas = { value: colunas }
  const colunaFixaPorChave = { value: new Map(colunas.map((c) => [c.chave, c])) }
  const computed = (fn) => ({ get value() { return fn() } })
  // eslint-disable-next-line no-new-func
  // M-528: sem grupo de colunas à vista aqui (o espaço de 16px: pricing-colunas-m528.cjs).
  return new Function('computed', 'colunasFixas', 'colunaFixaPorChave', 'larguraGrade', 'colunasComEspaco', 'ESPACO_GRUPO', codigo)(
    computed, colunasFixas, colunaFixaPorChave, { value: larguraGrade }, { value: new Set() }, 16)
}
// ADM, Celular, tudo marcado (1.268px): Descrição 216, Condição 72, Produto modelo 112,
// Categoria 100, Condição de venda 88, Estoque/7d/30d 56, Reposição 64 e 8 kits de 56.
const adm = [['produto', 216], ['condicao', 72], ['modelo', 112], ['categoriaVenda', 100], ['condicaoVenda', 88], ['estoque', 56], ['v7', 56], ['v30', 56], ['reposicao', 64], ...Array.from({ length: 8 }, (_, i) => [`kit${i + 1}`, 56])]
assert.equal(adm.reduce((s, [, l]) => s + l, 0), 1268)

{ // notebook (grade com 1.150px): só a Descrição presa
  const r = montar(adm, 1150)
  assert.equal(r.fixasSoltas.value, true)
  assert.deepEqual(r.estiloFixa('produto'), { left: '0px', minWidth: '216px', width: '216px', maxWidth: '216px' })
  assert.deepEqual(r.estiloFixa('modelo'), { position: 'static', minWidth: '112px', width: '112px', maxWidth: '112px' })
  assert.deepEqual(r.estiloFixa('kit3'), { position: 'static', minWidth: '56px' })
}
{ // monitor largo (grade com 1.800px): igual a antes, tudo preso no seu left
  const r = montar(adm, 1800)
  assert.equal(r.fixasSoltas.value, false)
  assert.deepEqual(r.estiloFixa('modelo'), { left: '288px', minWidth: '112px', width: '112px', maxWidth: '112px' })
  assert.deepEqual(r.estiloFixa('kit1'), { left: '820px', minWidth: '56px' })
}
{ // limite: sobra exatamente 152px = continua presa; 1px a menos = solta
  assert.equal(montar(adm, 1268 + 152).fixasSoltas.value, false)
  assert.equal(montar(adm, 1268 + 151).fixasSoltas.value, true)
}
{ // largura ainda não medida (0): nunca solta
  assert.equal(montar(adm, 0).fixasSoltas.value, false)
}
{ // coluna que não existe: estilo vazio
  assert.deepEqual(montar(adm, 1150).estiloFixa('custo'), {})
}

// Template: a caixa da grade é medida e as 2 linhas de cima acompanham.
assert.match(tpl, /<div\s+ref="gradeScroll"\s+class="overflow-auto rounded border max-h-\[70vh\]/)
const vazias = tpl.match(/:colspan="fixasSoltas \? 1 : colunasFixas\.length"/g) || []
assert.equal(vazias.length, 1, 'linha 1: só a Descrição presa na tela estreita')
const resto = tpl.match(/<th v-if="restoFixasSoltas" class="bg-background h-6 px-2 py-0" :colspan="restoFixasSoltas" \/>/g) || []
assert.match(setup, /const restoFixasSoltas = computed\(\(\) => \(fixasSoltas\.value \? colunasFixas\.value\.length - 1 : 0\)\)/)
assert.equal(resto.length, 1, 'linha 1: o resto das fixas rola')
// M-528 (06/12/2026): a linha 2 vai em pedaços (o nome dos grupos de colunas); na tela estreita a
// Descrição fica num pedaço só dela, o único preso (a regra roda em pricing-colunas-m528.cjs).
assert.match(tpl, /<th\s+v-for="seg in segmentosCabecalho"[^>]*:class="seg\.fixa \? 'sticky z-30' : ''"[^>]*:colspan="seg\.colspan"/)
assert.match(setup, /if \(ultimo && ultimo\.grupo === grupo && !\(soltas && ultimo\.chave === 'produto'\)\) ultimo\.colspan\+\+/)
assert.match(setup, /const fixa = !soltas \|\| s\.chave === 'produto'/)
assert.match(setup, /onBeforeUnmount\(\(\) => observadorGrade\?\.disconnect\(\)\)/)
const { errors } = compileTemplate({ source: tpl, filename, id: 'x' })
assert.deepEqual(errors, [])
console.log('pricing-fixas-tela-estreita: ok')
