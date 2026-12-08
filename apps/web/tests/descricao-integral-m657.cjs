// M-657: medidas reais do canvas alimentam os offsets, independentemente da busca.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileTemplate } = require('vue/compiler-sfc')
const read = (f) => fs.readFileSync(path.resolve(__dirname, f), 'utf8')
const pricing = parse(read('../pages/pricing/[tab].vue')).descriptor
const compras = parse(read('../pages/importacao.vue')).descriptor
const source = ts.createSourceFile('pricing.ts', pricing.scriptSetup.content, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
const declaration = (name) => source.statements.find((s) => s.name?.text === name || s.declarationList?.declarations.some((d) => d.name.getText(source) === name)).getText(source)
const context = { font: '', measureText: (t) => ({ width: [...t].reduce((sum, c) => sum + (c === 'W' ? 14 : 5), 0) }) }
const document = { body: {}, createElement: () => ({ getContext: () => context }) }
const getComputedStyle = () => ({ fontFamily: 'system-ui' })
const grid = Vue.ref({ products: [{ name: 'Curto' }, { name: 'W'.repeat(30) }] })
const ads = Vue.ref({ produtos: [{ name: 'W'.repeat(40) }] })
const scopes = {
  ...Vue, document, getComputedStyle, grid, ads,
  colunasNaGrade: Vue.ref([{ chave: 'cor', largura: 240 }, { chave: 'codigo', largura: 152 }, { chave: 'condicao', largura: 72 }]),
  colunasComEspaco: Vue.ref(new Set()), ESPACO_GRUPO: 16, larguraGrade: Vue.ref(1800),
}
const names = ['LARGURA_PRODUTO', 'larguraDescricao', 'larguraDescricaoAds', 'medirDescricao', 'estiloListaAds',
  'colunasFixas', 'colunaFixaPorChave', 'fixasSoltas', 'COLUNAS_LARGURA_EXATA', 'estiloFixa']
const start = pricing.scriptSetup.content.indexOf('onMounted(() => {', pricing.scriptSetup.content.indexOf('const grid = ref'))
const end = pricing.scriptSetup.content.indexOf('\n})', start) + 3
const mount = pricing.scriptSetup.content.slice(start, end)
let mounted
scopes.onMounted = (fn) => { mounted = fn }
const scope = Vue.effectScope()
const state = scope.run(() => new Function(...Object.keys(scopes), transpile(names.map(declaration).join('\n') + '\n' + mount + '\nreturn { ' + names.join(', ') + ' }'))(...Object.values(scopes)))
;(async () => {
  scope.run(mounted)
  assert.equal(context.font, '12px system-ui')
  assert.equal(state.medirDescricao([], 216), 216)
  assert.equal(state.medirDescricao(['curto'], 230), 230)
  assert.equal(state.larguraDescricao.value, 438)
  assert.equal(state.larguraDescricaoAds.value, 578)
  assert.deepEqual(state.colunasFixas.value.map((c) => [c.chave, c.left]), [['produto', 0], ['cor', 438], ['codigo', 678], ['condicao', 830]])
  assert.equal(state.estiloFixa('cor').left, '438px')
  assert.equal(state.estiloFixa('produto').width, '438px', 'célula não cresce com a sobra da tabela')
  assert.equal(state.estiloListaAds.value.gridTemplateColumns, '578px 6rem 5rem 4rem 6rem')
  // Busca e filtros não estão nas dependências da medida: o nome longo continua na lista original.
  const busca = Vue.ref('Curto')
  const filtrados = Vue.computed(() => grid.value.products.filter((p) => p.name.includes(busca.value)))
  assert.equal(filtrados.value.length, 1)
  await Vue.nextTick()
  assert.equal(state.larguraDescricao.value, 438)
  scopes.colunasNaGrade.value.reverse()
  assert.equal(state.estiloFixa('condicao').left, '438px', 'reordenar preserva o começo depois da Descrição')
  scopes.larguraGrade.value = 600
  assert.equal(state.fixasSoltas.value, true)
  assert.equal(state.estiloFixa('produto').left, '0px')
  assert.equal(state.estiloFixa('cor').position, 'static', 'em janela estreita as outras rolam')
  grid.value = { products: [{ name: 'Curto' }] }
  await Vue.nextTick()
  assert.equal(state.larguraDescricao.value, 216, 'outro departamento volta ao mínimo')
  for (const [d, nome] of [[pricing, 'Vendas'], [compras, 'Compras']]) {
    assert.deepEqual(compileTemplate({ source: d.template.content, filename: nome + '.vue', id: nome }).errors, [])
    assert.match(d.template.content, /overflow-(?:x-)?auto/, nome + ': rolagem horizontal')
  }
  assert.match(pricing.template.content, /class="text-xs whitespace-nowrap" :title="`\$\{prod.sku\}/)
  for (const marker of ['data-lista-ads-produto', 'data-lista-margem-produto']) {
    const i = pricing.template.content.indexOf(marker)
    const abertura = pricing.template.content.slice(pricing.template.content.lastIndexOf('<div', i), pricing.template.content.indexOf('>', i))
    assert.match(abertura, /overflow-x-auto/)
  }
  assert.equal((pricing.template.content.match(/class="whitespace-nowrap text-left" :title="`\$\{p.sku\}/g) || []).length, 2)
  const desc = compras.template.content.match(/<td v-if="col.chave === 'descricao'"[\s\S]*?<\/td>/)[0]
  assert.match(desc, /whitespace-nowrap/)
  assert.doesNotMatch(desc, /texto-corte|truncate|max-w-/)
  assert.match(compras.scriptSetup.content, /textos = products.value.map\(\(p\) => descricaoDaLinha\(p\)/)
  assert.match(compras.styles[0].content, /\.estoque-grid > tbody > tr::after \{\s*content: '';\s*display: table-cell;\s*width: 100%;/, 'sobra fora das colunas: largura estável também ao filtrar lotes')
  const corte = /\.texto-corte \{[^}]*\}/.exec(compras.styles.map((s) => s.content).join('\n'))[0]
  assert.equal(corte, '.texto-corte {\n  overflow: hidden;\n  text-overflow: ellipsis;\n  white-space: nowrap;\n  width: 0;\n  min-width: 100%;\n}')
  scope.stop()
  console.log('descricao-integral-m657: medida, mínimos, filtro estável, offsets, tela estreita, Ads/Margem e Compras ok')
})().catch((e) => { console.error(e); process.exitCode = 1 })
