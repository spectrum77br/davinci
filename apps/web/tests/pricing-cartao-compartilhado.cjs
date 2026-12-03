// Run from apps/web: node tests/pricing-cartao-compartilhado.cjs
// M-22 (24/11/2026): a regra do cartão vermelho saiu de pages/pricing/[tab].vue
// para lib/cartaoVermelho.ts, para a coluna Pendências do Faturamento contar
// "pela MESMA regra do cartão da grade". Este teste prova que a grade não mudou:
// compara, em centenas de grades sorteadas (semente fixa), o resultado de antes
// (tests/cartao-vermelho-antes-m22.js, a cópia congelada do código da página
// antes da M-22) com
//   1) os computeds `divergencias` e `cartoes` da página DE AGORA (o código
//      real, extraído do SFC), que chamam o módulo;
//   2) `cartoesPorConta` do módulo (o que o Faturamento usa): a conta de cada
//      cartão da grade, somada.
// Inclui o "sem anúncio vinculado" vencido (aplicarSemVinculo da grade aberta).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const js = (texto, cjs = false) => {
  const out = ts.transpileModule(texto, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, ...(cjs ? { module: ts.ModuleKind.CommonJS } : {}) },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}

// ---------------------------------------------------------------- o módulo
const L = {}
new Function('exports', 'require', js(fs.readFileSync(path.resolve(__dirname, '../lib/cartaoVermelho.ts'), 'utf8'), true))(
  L, () => { throw new Error('lib/cartaoVermelho.ts não importa nada') },
)

// ---------------------------------------------------------------- a página de agora
const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const funcao = (nome) => {
  const n = source.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === nome)
  assert.ok(n, `${nome} existe na página`)
  return js(n.getText(source))
}
const corpoDoComputed = (nome) => {
  const st = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
  assert.ok(st, `${nome} existe na página`)
  const ini = st.declarationList.declarations[0].initializer
  assert.ok(ini && ts.isCallExpression(ini) && ini.expression.getText(source) === 'computed', `${nome} é computed`)
  return js(`const ${nome}__corpo = ${ini.arguments[0].getText(source)}`)
}
assert.match(setup, /import \{[^}]*\bcartoesDaGrade\b[^}]*\} from '~\/lib\/cartaoVermelho'/)
assert.match(setup, /import \{[^}]*\bdivergenciasDaConferencia\b[^}]*\} from '~\/lib\/cartaoVermelho'/)
for (const fora of ['motivosDoCartao', 'tipoSemAnuncio', 'margemDaLinha', 'anunciosForaDaMargem', 'margemDaResposta']) {
  assert.ok(!new RegExp(`\\nfunction ${fora}\\(`).test(setup), `${fora}: sem cópia na página`)
}

const montarAgora = new Function(
  'grid', 'conferencia', 'margem', 'department', 'gradePronta', 'accounts', 'L',
  [
    'const { cartoesDaGrade, celulaComparavel, divergenciasDaConferencia } = L',
    funcao('ehCatalogo'), funcao('contaBase'), funcao('contaParametros'), funcao('celulaComparavelDaGrade'),
    corpoDoComputed('cellMap'), corpoDoComputed('conferenciaPorCelula'), corpoDoComputed('contasPorId'),
    corpoDoComputed('divergencias'), corpoDoComputed('cartoes'),
    'const cellMap = { value: cellMap__corpo() }',
    'function cellOf(p, a) { return cellMap.value.get(`${p}::${a}`) }',
    'const conferenciaPorCelula = { value: conferenciaPorCelula__corpo() }',
    'const contasPorId = { value: contasPorId__corpo() }',
    'const divergencias = { value: divergencias__corpo() }',
    'return { divergencias: divergencias.value, cartoes: cartoes__corpo() }',
  ].join('\n'),
)

// ---------------------------------------------------------------- o de antes (congelado)
const ANTES = fs.readFileSync(path.resolve(__dirname, 'cartao-vermelho-antes-m22.js'), 'utf8')
const fmtPctAntes = (v) => v.toLocaleString('pt-BR', { maximumFractionDigits: 2 })
const montarAntes = new Function(
  'grid', 'conferencia', 'margem', 'department', 'gradePronta', 'accounts', 'gridDepartamento', 'fmtPct',
  [
    ANTES,
    'const pushStates = { value: new Map() }',
    'function pushCellKey(p, a) { return `${p}:${a}` }',
    'function cellOf(p, a) { return cellMap__corpo().get(`${p}::${a}`) }',
    // A grade aberta recebe a conferência: tira o "sem vínculo" vencido e
    // pega a margem (carregarConferencia).
    'aplicarSemVinculo(conferencia.value?.sem_vinculo, department.value)',
    'margem.value = conferencia.value ? margemDaResposta(conferencia.value.margem, department.value) : null',
    'const cellMap = { value: cellMap__corpo() }',
    'const conferenciaPorCelula = { value: conferenciaPorCelula__corpo() }',
    'const contasPorId = { value: contasPorId__corpo() }',
    'const divergencias = { value: divergencias__corpo() }',
    'return { divergencias: divergencias.value, cartoes: cartoes__corpo(), grade: grid.value }',
  ].join('\n'),
)

// ---------------------------------------------------------------- grades sorteadas
let semente = 20261124
const sorte = () => {
  semente = (semente * 1103515245 + 12345) % 2147483648
  return semente / 2147483648
}
const um = (lista) => lista[Math.floor(sorte() * lista.length)]
const talvez = (p = 0.5) => sorte() < p

const STATUS_CELULA = ['auto', 'auto', 'auto', 'manual', 'locked', 'disabled', 'NA', 'SV', 'error', 'no_link', 'no_link']
const BLOQUEIOS_CAT = [null, null, 'sem_anuncio', 'sem_anuncio', 'mesmo_anuncio', 'sincronizado', 'pausado', 'em_revisao',
  'encerrado', 'sem_tipo', 'sem_preco_catalogo', 'so_catalogo']
const TEXTOS_CAT = [null, 'conta sem integração', 'Conta de kit sem integração do Mercado Livre — sem anúncio de catálogo',
  'Sem anúncio de catálogo vinculado nesta conta', 'sem anúncio vinculado',
  'Marca de catálogo ainda não lida nesta conta (a varredura diária lê às 10h; …)',
  'Anúncio de catálogo MLB9 pausado — não envia', 'Envia para MLB5', 'outro texto']
const STATUS_AN_CAT = [null, 'active', 'active', 'paused', 'inactive', 'under_review', 'closed', 'PAUSED']
const BLOQUEIOS_AN_CAT = [null, null, 'pausado', 'em_revisao', 'encerrado', 'so_catalogo', 'sincronizado', 'mesmo_anuncio']
const SITUACOES = ['conferida', 'conferida', 'conferida', 'sem_anuncio', 'erro_conta', 'nao_suportada']
const MOTIVOS_CONF = [null, 'sem anúncio vinculado', 'conta sem integração', 'MLB1 pausado — não envia',
  'Anúncio em revisão — não envia', 'Este produto só tem anúncio de catálogo nesta conta — o preço vai pela coluna Catálogo (MLB8)',
  'Sem anúncio de catálogo vinculado nesta conta', 'sincronizado com MLB2']
const MOTIVOS_AN = [null, null, null, 'em promoção', 'anúncio encerrado — o envio pula', 'anúncio excluído na Shopee',
  'removido por moderação — o envio pula', 'em Oferta Relâmpago — o envio pula, não conferido', 'sem promoção ativa']

function sortearCenario(n) {
  const dep = um(['celular', 'eletro', 'mala'])
  const nContas = 1 + Math.floor(sorte() * 6)
  const accounts = []
  for (let i = 0; i < nContas; i++) {
    const base = { id: `K${n}-${i}`, name: `conta${i}`, canal: 'kit', conta_base_id: null,
      integration_id: talvez(0.75) ? `I${i}` : null }
    accounts.push(base)
    if (talvez(0.35)) accounts.push({ id: `C${n}-${i}`, name: `conta${i}`, canal: 'catalogo', conta_base_id: base.id, integration_id: null })
  }
  const products = Array.from({ length: 1 + Math.floor(sorte() * 8) }, (_, i) => ({ id: `P${n}-${i}` }))
  const cells = []
  const celulas = []
  for (const acc of accounts) {
    for (const prod of products) {
      if (talvez(0.9)) {
        const preco = talvez(0.85) ? Math.round(100 + sorte() * 900) : null
        const cell = {
          pricing_account_id: acc.id, pricing_product_id: prod.id,
          price: preco == null ? null : (talvez() ? String(preco) : preco),
          source: um(['calc', 'calc', 'calc', 'disabled', 'override']),
          cell_status: um(STATUS_CELULA), has_override: false, cell_color: null,
        }
        if (acc.canal === 'catalogo' || talvez(0.25)) {
          cell.catalogo = talvez(0.15) ? null : {
            bloqueio: um(BLOQUEIOS_CAT),
            texto: um(TEXTOS_CAT),
            anuncios: Array.from({ length: Math.floor(sorte() * 4) }, (_, k) => ({
              external_id: `MLB${k}`, status: um(STATUS_AN_CAT), listing_type: 'gold_pro', sincronizado_com: [],
              bloqueio: um(BLOQUEIOS_AN_CAT),
            })),
          }
        }
        cells.push(cell)
        if (talvez(0.7)) {
          const base = preco ?? 500
          celulas.push({
            pricing_account_id: acc.id, pricing_product_id: prod.id, preco_tabela: preco,
            situacao: um(SITUACOES), motivo: um(MOTIVOS_CONF), conferido_em: '2026-11-24T12:00:00Z', job_id: 'J1',
            anuncios: Array.from({ length: Math.floor(sorte() * 6) }, (_, k) => ({
              anuncio: `A${k}`, variacao: talvez(0.2) ? `V${k}` : null,
              preco: talvez(0.8) ? Math.round(base * (0.85 + sorte() * 0.3) * 100) / 100 : null,
              preco_promocional: talvez(0.1) ? 99 : null,
              ativo: um([true, true, true, false, null]),
              motivo: um(MOTIVOS_AN),
            })),
          })
        }
      }
    }
  }
  const produtosMargem = {}
  for (const prod of products) if (talvez(0.3)) produtosMargem[prod.id] = um([0, 3, '7.50', 12, null, 'abc'])
  const margem = talvez(0.1) ? null : {
    department: dep,
    margem_pct: um([5, '5.00', 2, 10, null, 0]),
    geral_ligada: um([true, true, false, undefined]),
    por_produto_ligada: um([true, false, undefined]),
    produtos: produtosMargem,
    pode_editar: talvez(),
  }
  const noLink = cells.filter((c) => c.cell_status === 'no_link')
  const sem_vinculo = talvez(0.25) ? null
    : noLink.filter(() => talvez(0.6)).map((c) => ({ pricing_account_id: c.pricing_account_id, pricing_product_id: c.pricing_product_id }))
  const conferencia = talvez(0.08) ? null : { celulas, margem, sem_vinculo }
  return { dep, grid: { accounts, products, cells }, conferencia }
}

const ref = (v) => ({ value: v })
const clone = (x) => (x == null ? x : structuredClone(x))
const contarPorConta = (cartoes, contas) => {
  const m = new Map(contas.map((a) => [a.id, 0]))
  for (const k of cartoes.keys()) {
    const conta = k.split('::')[1]
    m.set(conta, m.get(conta) + 1)
  }
  return m
}

// M-31 (24/11/2026): só anúncio À VENDA conta no cartão e no (!). A regra
// mudou de propósito para o anúncio fora de venda (rascunho, pausado,
// excluído): a comparação com a cópia de antes da M-22 usa a conferência com
// todos os anúncios à venda (aí as duas regras têm de dar o mesmo); com os
// anúncios como vieram, a página e as Pendências do Faturamento continuam
// iguais entre si (a mesma regra do módulo).
const soAVenda = (conferencia) => (conferencia == null ? conferencia : {
  ...conferencia,
  celulas: conferencia.celulas.map((cel) => ({
    ...cel,
    anuncios: cel.anuncios.map((a) => (L.anuncioAVenda(a) ? a : { ...a, ativo: true, motivo: null })),
  })),
})
let comCartao = 0
let semVinculoTirado = 0
let foraDeVenda = 0
for (let n = 0; n < 600; n++) {
  const c = sortearCenario(n)
  const conferenciaAVenda = soAVenda(c.conferencia)
  const antes = montarAntes(ref(clone(c.grid)), ref(clone(conferenciaAVenda)), ref(null), ref(c.dep), ref(true), ref([]),
    ref(c.dep), fmtPctAntes)
  // A grade de agora, no mesmo estado (o aplicarSemVinculo da página não mudou).
  const gradeAgora = clone(antes.grade)
  const margemAgora = c.conferencia ? L.margemDaResposta(c.conferencia.margem, c.dep) : null
  const agora = montarAgora(ref(gradeAgora), ref(clone(conferenciaAVenda)), ref(margemAgora), ref(c.dep), ref(true), ref([]), L)
  assert.deepEqual([...agora.divergencias], [...antes.divergencias], `cenário ${n}: (!) igual`)
  assert.deepEqual([...agora.cartoes], [...antes.cartoes], `cenário ${n}: cartões iguais (mesmos motivos)`)
  // O Faturamento: a grade como veio do /grid e a conferência, sem a página.
  const porConta = L.cartoesPorConta(clone(c.grid), clone(conferenciaAVenda), c.dep)
  assert.deepEqual([...porConta], [...contarPorConta(antes.cartoes, c.grid.accounts)], `cenário ${n}: Pendências = cartões da grade`)
  // Com os anúncios fora de venda: a página e o Faturamento pela mesma regra.
  const agoraTodos = montarAgora(ref(clone(antes.grade)), ref(clone(c.conferencia)), ref(margemAgora), ref(c.dep), ref(true), ref([]), L)
  const porContaTodos = L.cartoesPorConta(clone(c.grid), clone(c.conferencia), c.dep)
  assert.deepEqual([...porContaTodos], [...contarPorConta(agoraTodos.cartoes, c.grid.accounts)],
    `cenário ${n}: Pendências = cartões da grade (com anúncio fora de venda)`)
  for (const d of agoraTodos.divergencias.values()) {
    assert.ok(d.fora.every(L.anuncioAVenda), `cenário ${n}: o (!) só olha anúncio à venda`)
  }
  for (const cel of c.conferencia?.celulas ?? []) foraDeVenda += cel.anuncios.filter((a) => !L.anuncioAVenda(a)).length
  comCartao += antes.cartoes.size
  semVinculoTirado += c.grid.cells.filter((x) => x.cell_status === 'no_link').length
    - antes.grade.cells.filter((x) => x.cell_status === 'no_link').length
}
assert.ok(comCartao > 1000, `os sorteios têm cartões de verdade (${comCartao})`)
assert.ok(semVinculoTirado > 20, 'e casos de "sem vínculo" vencido')
assert.ok(foraDeVenda > 100, `e anúncios fora de venda (${foraDeVenda})`)
console.log(`pricing-cartao-compartilhado: 600 grades sorteadas, ${comCartao} cartões — iguais aos de antes da M-22 (anúncios à venda)`)

// ---------------------------------------------------------------- casos à mão
{
  const conta = (id, extra = {}) => ({ id, name: id, canal: 'kit', conta_base_id: null, integration_id: 'I1', ...extra })
  const cel = (p, a, extra = {}) => ({ pricing_account_id: a, pricing_product_id: p, price: 100, source: 'calc', cell_status: 'auto', ...extra })
  const grade = {
    accounts: [conta('A'), conta('B', { integration_id: null }), conta('C'), { id: 'CC', canal: 'catalogo', conta_base_id: 'B', integration_id: null }],
    products: [{ id: 'P1' }, { id: 'P2' }],
    cells: [cel('P1', 'A'), cel('P2', 'A', { cell_status: 'error' }), cel('P1', 'C', { cell_status: 'no_link' }), cel('P2', 'C', { cell_status: 'no_link' })],
  }
  // Sem conferência: conta sem integração tem cartão em todas as células (até sem
  // célula); a coluna de catálogo herda da base sem integração; no_link conta.
  assert.deepEqual([...L.cartoesPorConta(grade, null, 'celular')], [['A', 1], ['B', 2], ['C', 2], ['CC', 2]])
  // O "sem vínculo" que o servidor não manda mais sai (só P2 continua marcado);
  // fora da margem conta (Tabela 100 × anúncio 120 > 5%).
  const conf = {
    celulas: [{ pricing_account_id: 'A', pricing_product_id: 'P1', preco_tabela: 100, situacao: 'conferida', motivo: null,
      conferido_em: '2026-11-24T12:00:00Z', job_id: null, anuncios: [{ anuncio: 'X', variacao: null, preco: 120, preco_promocional: null, ativo: true, motivo: null }] }],
    margem: { margem_pct: '5.00', geral_ligada: true, por_produto_ligada: true, produtos: {} },
    sem_vinculo: [{ pricing_account_id: 'C', pricing_product_id: 'P2' }],
  }
  assert.deepEqual([...L.cartoesPorConta(grade, conf, 'celular')], [['A', 2], ['B', 2], ['C', 1], ['CC', 2]])
  // A grade de entrada não é mexida (o Faturamento guarda a resposta).
  assert.equal(grade.cells[2].cell_status, 'no_link')
  // Margem desligada: sem o motivo "fora da margem".
  assert.deepEqual([...L.cartoesPorConta(grade, { ...conf, margem: { ...conf.margem, geral_ligada: false } }, 'celular')],
    [['A', 1], ['B', 2], ['C', 1], ['CC', 2]])

  // M-325 (03/12/2026): com os campos novos da conferência. Anúncio inativo só
  // por falta de estoque (sem_estoque true e estoque do produto ≤ 0) não conta
  // nas Pendências; com estoque (ou sem os campos), conta como antes.
  const anuncioAmazon = (extra) => ({ anuncio: 'dg003.pi+a001.pi', variacao: 'B0HR2XF2RX', preco: 100, preco_promocional: null,
    ativo: false, motivo: null, ...extra })
  const confEstoque = (extra) => ({
    ...conf,
    celulas: [{ pricing_account_id: 'A', pricing_product_id: 'P1', preco_tabela: 100, situacao: 'conferida', motivo: null,
      conferido_em: '2026-12-03T10:36:00Z', job_id: null, anuncios: [anuncioAmazon(extra)] }],
  })
  // Sem estoque: A fica só com o erro de envio de P2.
  assert.deepEqual([...L.cartoesPorConta(grade, confEstoque({ sem_estoque: true, estoque_produto: 0 }), 'celular')],
    [['A', 1], ['B', 2], ['C', 1], ['CC', 2]])
  // Com estoque, sem_estoque false ou sem os campos: o cartão "Nenhum anúncio à venda" em A/P1.
  for (const extra of [{ sem_estoque: true, estoque_produto: 125 }, { sem_estoque: false, estoque_produto: 0 }, {}]) {
    assert.deepEqual([...L.cartoesPorConta(grade, confEstoque(extra), 'celular')],
      [['A', 2], ['B', 2], ['C', 1], ['CC', 2]], JSON.stringify(extra))
  }
}

// M-325: sem os campos novos, o resultado é o da cópia de antes da M-22 (os
// sorteios acima). Com sem_estoque/estoque_produto nas grades sorteadas, só
// muda a célula em que TODOS os anúncios estão sem estoque (sai o cartão).
{
  let mudou = 0
  for (let n = 0; n < 400; n++) {
    const c = sortearCenario(1000 + n)
    if (!c.conferencia) continue
    const comCampos = clone(c.conferencia)
    for (const cel of comCampos.celulas) {
      for (const an of cel.anuncios) {
        if (talvez(0.8)) {
          an.sem_estoque = um([true, true, true, false, null])
          an.estoque_produto = um([0, 0, 0, -2, 1, 40, null, '0'])
        }
      }
    }
    const antigo = L.cartoesPorConta(clone(c.grid), clone(c.conferencia), c.dep)
    const novo = L.cartoesPorConta(clone(c.grid), comCampos, c.dep)
    const margemAgora = L.margemDaResposta(c.conferencia.margem, c.dep)
    const pagina = montarAgora(ref(clone(c.grid)), ref(clone(comCampos)), ref(margemAgora), ref(c.dep), ref(true), ref([]), L)
    for (const [conta, qtd] of novo) {
      assert.ok(qtd <= antigo.get(conta), `cenário ${n}: sem estoque só tira cartão`)
      if (qtd < antigo.get(conta)) mudou++
    }
    for (const cel of comCampos.celulas) {
      const chave = `${cel.pricing_product_id}::${cel.pricing_account_id}`
      const balao = pagina.cartoes.get(chave)
      if (cel.situacao === 'conferida' && cel.anuncios.length && cel.anuncios.every(L.anuncioSemEstoque)) {
        assert.ok(!balao || !balao.includes('Nenhum anúncio à venda nesta conta'), `cenário ${n}: todos sem estoque não acendem`)
      }
    }
  }
  assert.ok(mudou > 0, 'os sorteios têm célula só sem estoque')
}

// M-330 (03/12/2026): campos novos do /grid nos anúncios de catálogo
// (estoque_produto, outro_ativo). Sem eles, os sorteios do começo (iguais à
// cópia de antes da M-22). Com eles, o pausado com estoque ≤ 0 e o que tem
// outro ativo não acendem — nas Pendências do Faturamento também.
{
  const contas = [
    { id: 'K', name: 'K', canal: 'kit', conta_base_id: null, integration_id: 'I1' },
    { id: 'KC', name: 'K', canal: 'catalogo', conta_base_id: 'K', integration_id: null },
  ]
  const celCat = (p, anuncio) => ({ pricing_account_id: 'KC', pricing_product_id: p, price: 100, source: 'calc', cell_status: 'auto',
    catalogo: { bloqueio: anuncio.bloqueio, texto: null, anuncios: [{ listing_type: 'gold_pro', sincronizado_com: [], ...anuncio }] } })
  const gradeCat = (extra1, extra2) => ({
    accounts: contas,
    products: [{ id: 'P1' }, { id: 'P2' }],
    cells: [
      celCat('P1', { external_id: 'MLB1', status: 'paused', bloqueio: 'pausado', ...extra1 }),
      celCat('P2', { external_id: 'MLB2', status: 'under_review', bloqueio: 'em_revisao', ...extra2 }),
    ],
  })
  const kc = (e1, e2) => L.cartoesPorConta(gradeCat(e1, e2), null, 'celular').get('KC')
  assert.equal(kc({}, {}), 2, 'sem os campos: como antes')
  assert.equal(kc({ estoque_produto: 0 }, {}), 1, 'pausado com estoque 0: sai')
  assert.equal(kc({ estoque_produto: 5 }, {}), 2, 'pausado com estoque: fica')
  assert.equal(kc({ estoque_produto: null, outro_ativo: false }, { outro_ativo: false }), 2, 'null e false: como antes')
  assert.equal(kc({ estoque_produto: 5 }, { outro_ativo: true }), 1, 'em revisão com outro ativo: sai')
  assert.equal(kc({ estoque_produto: -1 }, { outro_ativo: true }), 0, 'os dois saem')
  assert.equal(kc({ status: 'inactive', estoque_produto: 0 }, {}), 2, '"inactive" com estoque 0: fica')

  // Sorteio: com os campos, só sai cartão (nunca entra), e a página e as
  // Pendências seguem iguais entre si.
  let tirou = 0
  for (let n = 0; n < 400; n++) {
    const c = sortearCenario(2000 + n)
    const comCampos = clone(c.grid)
    for (const cel of comCampos.cells) {
      for (const an of cel.catalogo?.anuncios ?? []) {
        if (talvez(0.8)) {
          an.estoque_produto = um([0, 0, -1, 3, null, '0'])
          an.outro_ativo = um([true, false, false, null, 'true'])
        }
      }
    }
    const antigo = L.cartoesPorConta(clone(c.grid), clone(c.conferencia), c.dep)
    const novo = L.cartoesPorConta(clone(comCampos), clone(c.conferencia), c.dep)
    for (const [conta, qtd] of novo) {
      assert.ok(qtd <= antigo.get(conta), `cenário ${n}: os campos novos só tiram cartão`)
      if (qtd < antigo.get(conta)) tirou++
    }
    const margemAgora = c.conferencia ? L.margemDaResposta(c.conferencia.margem, c.dep) : null
    // A grade aberta tira o "sem vínculo" vencido (aplicarSemVinculo), como
    // cartoesPorConta faz por dentro.
    const ainda = c.conferencia?.sem_vinculo
      ? new Set(c.conferencia.sem_vinculo.map((x) => `${x.pricing_product_id}::${x.pricing_account_id}`))
      : null
    const gradeAberta = clone(comCampos)
    for (const cel of gradeAberta.cells) {
      if (ainda && cel.cell_status === 'no_link' && !ainda.has(`${cel.pricing_product_id}::${cel.pricing_account_id}`)) {
        cel.cell_status = 'auto'
      }
    }
    const pagina = montarAgora(ref(gradeAberta), ref(clone(c.conferencia)), ref(margemAgora), ref(c.dep), ref(true), ref([]), L)
    assert.deepEqual([...novo], [...contarPorConta(pagina.cartoes, comCampos.accounts)],
      `cenário ${n}: Pendências = cartões da grade (com os campos do catálogo)`)
  }
  assert.ok(tirou > 0, 'os sorteios têm anúncio de catálogo que deixa de acender')
}

// M-335 (03/12/2026): envio por variação. Os campos novos dos anúncios
// (preco_esperado, sem_projecao, variacao_nome, kit) só valem com
// envio_por_variacao true na célula: sem ele (ausente, false, "true"), o
// resultado é o mesmo de sem os campos — o da cópia de antes da M-22 nos
// sorteios do começo. Com ele, a página e as Pendências seguem iguais entre si,
// e o verde nunca vira cartão.
{
  let verdes = 0
  let comCampos = 0
  for (let n = 0; n < 400; n++) {
    const c = sortearCenario(3000 + n)
    if (!c.conferencia) continue
    const comFlag = (flag) => {
      const conf = clone(c.conferencia)
      for (const cel of conf.celulas) {
        if (flag !== 'sem') cel.envio_por_variacao = flag
        for (const an of cel.anuncios) {
          an.preco_esperado = um([undefined, null, 0, '1177', 1177.5, Math.round(an.preco ?? 500), Math.round((an.preco ?? 500) * 0.8)])
          an.sem_projecao = um([undefined, null, '', 'kit sem custo'])
          an.variacao_nome = um([undefined, null, '', 'Preto'])
          an.kit = um([undefined, null, 1])
        }
      }
      return conf
    }
    const margemAgora = L.margemDaResposta(c.conferencia.margem, c.dep)
    const antigo = L.cartoesPorConta(clone(c.grid), clone(c.conferencia), c.dep)
    const paginaAntiga = montarAgora(ref(clone(c.grid)), ref(clone(c.conferencia)), ref(margemAgora), ref(c.dep), ref(true), ref([]), L)
    for (const flag of ['sem', false, 'true', null]) {
      const conf = comFlag(flag)
      assert.deepEqual([...L.cartoesPorConta(clone(c.grid), conf, c.dep)], [...antigo], `cenário ${n} (${flag}): Pendências como antes`)
      const pagina = montarAgora(ref(clone(c.grid)), ref(clone(conf)), ref(margemAgora), ref(c.dep), ref(true), ref([]), L)
      // Os anúncios de `fora` são os da conferência (com os campos novos): compara sem eles.
      const semCampos = (m) => [...m].map(([k, d]) => [k, {
        ...d, fora: d.fora.map(({ preco_esperado, sem_projecao, variacao_nome, kit, ...an }) => an),
      }])
      assert.deepEqual(semCampos(pagina.divergencias), semCampos(paginaAntiga.divergencias), `cenário ${n} (${flag}): (!) como antes`)
      assert.deepEqual([...pagina.cartoes], [...paginaAntiga.cartoes], `cenário ${n} (${flag}): cartões como antes`)
    }
    const conf = comFlag(true)
    comCampos++
    // O preço projetado só vale na célula calculada (source 'computed').
    const gradeV = clone(c.grid)
    for (const cel of gradeV.cells) if (cel.source === 'calc' && talvez(0.8)) cel.source = 'computed'
    const porConta = L.cartoesPorConta(clone(gradeV), clone(conf), c.dep)
    const ainda = conf.sem_vinculo ? new Set(conf.sem_vinculo.map((x) => `${x.pricing_product_id}::${x.pricing_account_id}`)) : null
    const gradeAberta = clone(gradeV)
    for (const cel of gradeAberta.cells) {
      if (ainda && cel.cell_status === 'no_link' && !ainda.has(`${cel.pricing_product_id}::${cel.pricing_account_id}`)) cel.cell_status = 'auto'
    }
    const pagina = montarAgora(ref(gradeAberta), ref(clone(conf)), ref(margemAgora), ref(c.dep), ref(true), ref([]), L)
    assert.deepEqual([...porConta], [...contarPorConta(pagina.cartoes, c.grid.accounts)], `cenário ${n}: Pendências = cartões (por variação)`)
    for (const [chave, d] of pagina.divergencias) {
      assert.ok(d.fora.every(L.anuncioAVenda), `cenário ${n}: o (!) só olha anúncio à venda`)
      if (d.verde) {
        verdes++
        assert.equal(d.fora.length, 0)
        assert.ok(!(pagina.cartoes.get(chave) ?? '').includes('Preço do anúncio fora da margem'), `cenário ${n}: verde sem o motivo de preço`)
      } else {
        assert.equal(d.referencias.length, d.fora.length)
      }
    }
  }
  assert.ok(comCampos > 100 && verdes > 0, `os sorteios têm células verdes (${verdes})`)
  console.log(`pricing-cartao-compartilhado: envio por variação (M-335) ok — ${verdes} verdes`)
}

// ---------------------------------------------------------------- desempenho
// Uma categoria grande (900 linhas × 60 colunas, a ordem da Mala): uma passada só.
{
  const accounts = Array.from({ length: 60 }, (_, i) => ({ id: `A${i}`, canal: 'kit', conta_base_id: null, integration_id: i % 7 ? `I${i}` : null }))
  const products = Array.from({ length: 900 }, (_, i) => ({ id: `P${i}` }))
  const cells = []
  const celulas = []
  for (const a of accounts) {
    for (const p of products) {
      cells.push({ pricing_account_id: a.id, pricing_product_id: p.id, price: 100, source: 'calc', cell_status: 'auto' })
      celulas.push({ pricing_account_id: a.id, pricing_product_id: p.id, preco_tabela: 100, situacao: 'conferida', motivo: null,
        conferido_em: '2026-11-24T12:00:00Z', job_id: null, anuncios: [{ anuncio: 'X', variacao: null, preco: 104, preco_promocional: null, ativo: true, motivo: null }] })
    }
  }
  const t0 = Date.now()
  const r = L.cartoesPorConta({ accounts, products, cells }, { celulas, margem: {}, sem_vinculo: [] }, 'mala')
  const ms = Date.now() - t0
  assert.equal(r.get('A0'), 900)
  assert.equal(r.get('A1'), 0)
  assert.ok(ms < 3000, `54 mil células em ${ms} ms`)
  console.log(`pricing-cartao-compartilhado: 54 mil células em ${ms} ms`)
}
console.log('pricing-cartao-compartilhado: ok')
