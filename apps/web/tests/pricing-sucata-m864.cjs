// Run from apps/web: node tests/pricing-sucata-m864.cjs
// M-864 (14/12/2026, Prévia 153 parte C): a linha SUCATA da tela Vendas (Condição
// Salvado + Categoria de venda Avulso + nome terminando em " SUCATA"). Quem decide
// é o servidor: as células dela vêm sem preço, com a fonte "sucata" e o status
// "auto" (o NA, o erro de envio e o preço manual gravados antes não saem). A tela:
//   - mostra "—" em todas as contas, mesmo com o custo sendo digitado; sem clique
//     de envio;
//   - fica fora do "Atualizar anúncio", do Excel (em branco) e do aviso de margem
//     negativa; mudar o custo não calcula preço;
//   - o cartão vermelho segue o Salvado ("Salvado sem anúncio nesta conta"), sem
//     cobrar preço;
//   - as outras linhas (Novo, Salvado e Avulso normais) ficam como antes.
// Roda as funções reais da página, sem API nem DOM, e compila o SFC inteiro.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const source = ts.createSourceFile(filename, descriptor.scriptSetup.content, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const js = (t) => ts.transpileModule(t, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
const texto = (nome) => {
  const st = source.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
    || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
  assert.ok(st, `${nome} existe na página`)
  return st.getText(source)
}
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })
function modulo(nomes, ctx, expor) {
  const corpo = nomes.map((n) => js(texto(n))).join('\n')
  return new Function('ref', 'computed', ...Object.keys(ctx), `${corpo}\nreturn { ${expor.join(', ')} }`)(ref, computed, ...Object.values(ctx))
}
const L = {}
new Function('exports', 'require', ts.transpileModule(
  fs.readFileSync(path.resolve(__dirname, '../lib/cartaoVermelho.ts'), 'utf8'),
  { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } },
).outputText)(L, () => { throw new Error('lib/cartaoVermelho.ts não importa nada') })

// ---------- A cena: a Uranyx S7 32.256 e a SUCATA dela, em quatro contas.
const conta = (id, extra = {}) => ({
  id, name: id, platform: 'shopee', listing_type: null, canal: 'kit', kit_number: 1, commission: '0.10', integration_id: `i-${id}`,
  margin1: '0.20', shipping1: '10', ...extra,
})
const CONTAS = [conta('inova', { exige_anuncio_salvado: true }), conta('kfa'), conta('poofy'), conta('atlas'),
  conta('cat', { platform: 'mercadolivre', canal: 'catalogo', conta_base_id: 'atlas', integration_id: null })]
const cod = (codigo, ...nomes) => ({ codigo, nomes })
const linha = (id, name, cond) => ({ id, sku: id, name, cost_kit1: '860', product_type: 1, condicao_codigos: [cod(id, cond)] })
const NORMAL = linha('dg009', 'Uranyx S7 32.256', 'Novo')
const SUCATA = linha('z2845', 'Uranyx S7 32.256 SUCATA', 'Salvado')
const AVULSO = linha('z2844', 'Uranyx C3 16.128', 'Salvado')
const LINHAS = [NORMAL, SUCATA, AVULSO]
const celulas = () => LINHAS.flatMap((p) => CONTAS.map((a) => (p === SUCATA
  ? { pricing_product_id: p.id, pricing_account_id: a.id, price: null, source: 'sucata', cell_status: 'auto', has_override: true }
  : { pricing_product_id: p.id, pricing_account_id: a.id, price: '1160.00', source: 'computed', cell_status: 'auto', has_override: false })))

function montar({ editando = null, digitado = '', pode = true } = {}) {
  const cells = celulas()
  const mapa = new Map(cells.map((c) => [`${c.pricing_product_id}::${c.pricing_account_id}`, c]))
  const perguntas = []
  const filas = []
  let csv = ''
  const ctx = {
    grid: ref({ accounts: CONTAS, products: LINHAS, cells }), cellOf: (p, a) => mapa.get(`${p}::${a}`), accounts: ref([]),
    podeEnviarPreco: ref(pode), isAdmin: ref(true), editing: ref(editando), editValue: ref(digitado), parseDec: Number,
    MAX_CATEGORIAS_VENDA: 10, ehCatalogo: (a) => a.canal === 'catalogo',
    produtosDaBuscaOrdenados: ref(LINHAS), filteredGridProducts: ref(LINHAS), gridAccounts: ref(CONTAS), gridAccountsOrdenadas: ref(CONTAS),
    confirm: (t) => { perguntas.push(t); return true },
    pushItemsBatch: async (itens) => { filas.push(itens) },
    contasNaOrdemDoLayout: (a) => a, colunasDoLayout: ref([]), colunaLayoutVisivel: () => true, ehColunaKit: () => false,
    textoExcelDaColuna: () => '', rotuloTipo: () => '', department: ref('celular'), isoToday: () => '2026-12-14',
    Blob: class { constructor(p) { csv = p.join('') } }, URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
    document: { createElement: () => ({ click() {} }) },
  }
  const m = modulo(
    ['contasPorId', 'contaBase', 'contaParametros', 'nomeColuna', 'margemPropria', 'getKitCost', 'custoDaConta', 'getMarginShipping',
      'margemFreteDaColuna', 'computePrice', 'cellLabel', 'liveCellLabel', 'catalogoBloqueado', 'ROTULOS_SEM_PRECO', 'numeroEnviavel',
      'separarBloqueadas', 'enviarPrecoDasContas', 'recomputeCellsForProduct', 'negativeMarginCount', 'handleExportExcel'],
    ctx,
    ['cellLabel', 'liveCellLabel', 'numeroEnviavel', 'computePrice', 'enviarPrecoDasContas', 'recomputeCellsForProduct', 'negativeMarginCount',
      'handleExportExcel'],
  )
  return { ...m, ctx, mapa, perguntas, filas, excel: () => { m.handleExportExcel(); return csv.slice(1).split('\n').map((l) => l.slice(1, -1).split('","')) } }
}

// ---------- 1) a célula: "—" em todas as contas, sem clique
{
  const t = montar()
  for (const a of CONTAS) {
    assert.equal(t.liveCellLabel(SUCATA, a), '—', a.id)
    assert.equal(t.cellLabel(t.mapa.get(`z2845::${a.id}`)), '—')
    assert.equal(t.numeroEnviavel(SUCATA, a), false, 'sem clique de envio')
    for (const p of [NORMAL, AVULSO]) {
      assert.equal(t.liveCellLabel(p, a), '1160')
      assert.equal(t.numeroEnviavel(p, a), true)
    }
  }
  // Os status gravados continuam nas outras linhas.
  t.mapa.get('dg009::inova').cell_status = 'NA'
  t.mapa.get('dg009::kfa').cell_status = 'SV'
  assert.deepEqual([t.liveCellLabel(NORMAL, CONTAS[0]), t.liveCellLabel(NORMAL, CONTAS[1])], ['NA', 'SV'])
  console.log('pricing sucata M-864: células ok')
}

// ---------- 2) editar o custo não faz aparecer preço (nem digitando, nem depois de gravar)
{
  const digitando = (p) => montar({ editando: { id: p.id, field: 'cost_kit1' }, digitado: '900' })
  assert.equal(digitando(SUCATA).liveCellLabel(SUCATA, CONTAS[4]), '—')
  assert.equal(digitando(NORMAL).liveCellLabel(NORMAL, CONTAS[4]), String(digitando(NORMAL).computePrice(CONTAS[4], { ...NORMAL, cost_kit1: 900 })))
  const t = montar()
  for (const p of LINHAS) t.recomputeCellsForProduct(p.id)
  for (const a of CONTAS) {
    const c = t.mapa.get(`z2845::${a.id}`)
    assert.deepEqual([c.price, c.source, c.cell_status], [null, 'sucata', 'auto'], a.id)
    assert.equal(t.mapa.get(`dg009::${a.id}`).price, '1158.00', 'a linha normal recalcula: (860 × 1,2 + 10) ÷ 0,9')
  }
  console.log('pricing sucata M-864: editar o custo ok')
}

// ---------- 3) Atualizar anúncio, aviso de margem negativa e Excel
async function lote() {
  const t = montar()
  assert.equal(await t.enviarPrecoDasContas(CONTAS.map((a) => a.id)), true)
  assert.equal(t.filas.length, 1)
  assert.deepEqual([...new Set(t.filas[0].map((i) => i.pricing_product_id))], ['dg009', 'z2844'], 'a SUCATA não entra na fila')
  assert.equal(t.filas[0].length, 2 * CONTAS.length)
  assert.match(t.perguntas[0], /Enviar o preço de 10 célula\(s\) para 5 contas\?/)

  // Todas as linhas com o custo acima do preço: só as com preço contam.
  const m = montar()
  for (const p of LINHAS) p.cost_kit1 = '5000'
  assert.equal(m.negativeMarginCount.value, 2 * CONTAS.length, 'a SUCATA fica fora da margem negativa')
  for (const p of LINHAS) p.cost_kit1 = '860'

  const [, normal, sucata, avulso] = montar().excel()
  assert.deepEqual(normal.slice(2), Array(5).fill('1160'))
  assert.deepEqual(sucata, ['z2845', 'Uranyx S7 32.256 SUCATA', '', '', '', '', ''], 'em branco')
  assert.deepEqual(avulso.slice(2), Array(5).fill('1160'))
  console.log('pricing sucata M-864: lote, margem negativa e Excel ok')
}

// ---------- 4) o cartão vermelho segue o Salvado e não cobra preço
function cartao() {
  const motivos = (e) => L.motivosDoCartao({ conferida: null, divergencia: null, linhaSalvado: true, ...e })
  const marcada = { integration_id: 'i', exige_anuncio_salvado: true }
  const desmarcada = { integration_id: null, exige_anuncio_salvado: false }
  const cel = (extra = {}) => ({ source: 'sucata', cell_status: 'auto', catalogo: null, ...extra })
  assert.deepEqual(motivos({ conta: marcada, celula: cel({ salvado: { anuncios: [] } }) }), ['Salvado sem anúncio nesta conta'])
  assert.deepEqual(motivos({ conta: marcada, celula: cel({ salvado: { anuncios: [{ external_id: '9', status: null }] } }) }), [], 'com anúncio e sem preço: nada')
  assert.deepEqual(
    motivos({ conta: marcada, celula: cel({ salvado: { anuncios: [{ external_id: '9', status: 'closed' }] } }) }),
    [L.CARTAO_NENHUM_A_VENDA, 'Anúncio 9: encerrado'],
  )
  assert.deepEqual(motivos({ conta: desmarcada, celula: cel() }), [], 'conta sem a caixinha não cobra')
  // Conferência de antes de a linha virar SUCATA, com o anúncio fora da margem: sem divergência
  // (a célula não tem preço) e sem cartão — na grade e no Faturamento.
  const anuncio = (preco) => ({ anuncio: '9', variacao: null, preco, preco_promocional: null, ativo: true, motivo: null })
  const conferencia = {
    margem: { margem_pct: 5, geral_ligada: true, por_produto_ligada: true, produtos: {} },
    celulas: LINHAS.map((p) => ({
      pricing_product_id: p.id, pricing_account_id: 'poofy', preco_tabela: 1160, situacao: 'conferida', motivo: null,
      conferido_em: '2026-12-14T10:00:00Z', anuncios: [anuncio(2000)], job_id: null,
    })),
  }
  const conta1 = CONTAS.filter((a) => a.id === 'poofy')
  const porLinha = (p) => L.cartoesPorConta(
    { accounts: conta1, products: [p], cells: celulas().filter((c) => c.pricing_product_id === p.id) }, conferencia, 'celular').get('poofy')
  assert.deepEqual(LINHAS.map(porLinha), [1, 0, 1], 'a SUCATA não vira pendência de preço')
  console.log('pricing sucata M-864: cartão ok')
}

// ---------- 5) a ajuda e o SFC inteiro
function tela() {
  const ajuda = texto('AJUDA_TABELA')
  assert.match(ajuda, /termo: 'Linha SUCATA', texto: 'Condição Salvado, Categoria de venda Avulso e nome terminando em SUCATA/)
  const linhaDaAjuda = ajuda.split('\n').find((l) => l.includes("'Linha SUCATA'"))
  assert.doesNotMatch(linhaDaAjuda, /bling/i)
  const script = compileScript(descriptor, { id: 'm864', inlineTemplate: false })
  const t = compileTemplate({
    source: descriptor.template.content, filename, id: 'm864', compilerOptions: { bindingMetadata: script.bindings, expressionPlugins: ['typescript'] },
  })
  assert.deepEqual(t.errors, [])
  console.log('pricing sucata M-864: ajuda e SFC ok')
}

lote().then(() => {
  cartao()
  tela()
  console.log('pricing-sucata-m864: ok')
}).catch((e) => { console.error(e); process.exit(1) })
