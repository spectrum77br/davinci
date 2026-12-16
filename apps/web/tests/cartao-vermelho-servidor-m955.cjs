// Run from apps/web: node tests/cartao-vermelho-servidor-m955.cjs
// M-955 (15/12/2026, Prévia 168): as Pendências do mês fechado da Comissão são contadas no SERVIDOR
// (apps/api/app/services/cartao_vermelho.py), com a regra de lib/cartaoVermelho.ts traduzida. Este
// teste amarra as duas: sorteia grades (semente fixa), conta com o `cartoesPorConta` DE AGORA e
// compara com o resultado guardado em apps/api/tests/fixtures/cartao_vermelho_m955.json, que é o
// mesmo que tests/test_cartao_vermelho_m955.py cobra do servidor.
//
// Falhou aqui = a regra da tela mudou: mude também o cartao_vermelho.py, rode
// `node tests/cartao-vermelho-servidor-m955.cjs --gravar` e depois o teste do servidor.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const ARQUIVO = path.resolve(__dirname, '../../api/tests/fixtures/cartao_vermelho_m955.json')
const L = {}
new Function('exports', 'require', ts.transpileModule(
  fs.readFileSync(path.resolve(__dirname, '../lib/cartaoVermelho.ts'), 'utf8'),
  { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } },
).outputText)(L, () => { throw new Error('lib/cartaoVermelho.ts não importa nada') })

// ---------------------------------------------------------------- o sorteio
let semente = 20261215
const sorte = () => {
  semente = (semente * 1103515245 + 12345) % 2147483648
  return semente / 2147483648
}
const um = (lista) => lista[Math.floor(sorte() * lista.length)]
const talvez = (p) => sorte() < p
const vezes = (n, f) => Array.from({ length: n }, (_, i) => f(i))
const ate = (n) => Math.floor(sorte() * (n + 1))

const BLOQUEIOS = [null, 'sem_anuncio', 'mesmo_anuncio', 'sincronizado', 'pausado', 'em_revisao', 'encerrado',
  'sem_tipo', 'sem_preco_catalogo', 'so_catalogo']
const TEXTOS = [null, '', 'conta sem integração', 'Conta de kit sem integração do Mercado Livre', 'sem anúncio vinculado',
  'Sem anúncio de catálogo vinculado nesta conta', 'Marca de catálogo ainda não lida nesta conta', 'Envia para MLB5']
const MOTIVOS_CONF = [null, ...TEXTOS, 'MLB1 pausado — não envia', 'Anúncio EM REVISÃO — não envia', 'sincronizado com MLB2',
  'anúncio excluido']
const MOTIVOS_AN = [null, null, null, 'em promoção', 'anúncio encerrado — o envio pula', 'anúncio excluído na Shopee',
  'removido por moderação', 'rascunho', 'reprovado', 'banido', 'bloqueado', 'congelado', 'desativado', 'nao existe mais',
  'não existe mais']
const STATUS = [null, 'active', 'active', 'paused', 'PAUSED', 'inactive', 'under_review', 'closed', ' Paused ']
const CONDICOES = [['Salvado'], ['SALVADO '], ['Sálvado'], ['Salvado', 'Novo'], ['Novo'], []]

// Quase toda célula em ordem, com UM defeito sorteado: cada motivo do cartão aparece sozinho (dois
// defeitos na mesma célula esconderiam a falta de um deles na conta).
function anuncio(preco, defeito) {
  const an = { anuncio: 'A', preco, ativo: um([true, true, null]), motivo: null }
  if (defeito === 'preco') an.preco = Math.round(preco * um([0.8, 0.94, 0.95, 1.05, 1.06, 1.3]) * 100) / 100
  if (defeito === 'fora') Object.assign(an, { ativo: um([false, false, true, null]), motivo: um(MOTIVOS_AN), preco: um([null, preco]) })
  if (defeito === 'estoque') {
    Object.assign(an, { ativo: um([false, false, false, true]), sem_estoque: um([true, true, false, null]),
      estoque_produto: um([0, 0, -2, 4, null, '0']) })
  }
  if (defeito === 'projetado') {
    const projetado = um([1000, 1100, 1200, 0, null, '1100', 1100.5])
    Object.assign(an, { preco_esperado: projetado, preco: Math.round((Number(projetado) || preco) * um([1, 1, 1.2, 0.7])) })
  }
  return an
}
const DEFEITOS_AN = ['preco', 'fora', 'estoque', 'projetado', null]

function cenario(n) {
  const dep = um(['celular', 'eletro', 'mala'])
  const accounts = []
  vezes(1 + ate(3), (i) => {
    const base = { id: `K${i}`, canal: 'kit', conta_base_id: null, integration_id: talvez(0.85) ? `I${i}` : null,
      exige_anuncio_salvado: talvez(0.5) }
    accounts.push(base)
    if (talvez(0.4)) {
      accounts.push({ id: `C${i}`, canal: 'catalogo', conta_base_id: talvez(0.9) ? base.id : 'K-que-nao-esta', integration_id: null,
        exige_anuncio_salvado: false })
    }
  })
  const products = vezes(1 + ate(5), (i) => ({
    id: `P${i}`, condicao_codigos: talvez(0.5) ? [] : vezes(1 + ate(1), (k) => ({ codigo: `c${k}`, nomes: um(CONDICOES) })),
  }))
  const cells = []
  const celulas = []
  for (const acc of accounts) {
    for (const prod of products) {
      if (talvez(0.08)) continue
      const preco = um([1000, 1000, 1100, 250.5])
      const defeito = um([null, null, 'status', 'catalogo', 'salvado', 'conferencia', 'conferencia', 'conferencia'])
      const cell = { pricing_account_id: acc.id, pricing_product_id: prod.id, price: talvez(0.9) ? String(preco) : null,
        source: um(['computed', 'computed', 'computed', 'override', 'disabled']), cell_status: 'auto', catalogo: null, salvado: null }
      if (defeito === 'status') cell.cell_status = um(['no_link', 'no_link', 'error', 'error', 'NA', 'SV', 'locked'])
      if (talvez(0.06)) cell.cell_status = um(['no_link', 'error', 'NA', 'SV'])
      if (acc.canal === 'catalogo' || (defeito === 'catalogo' && talvez(0.5))) {
        cell.catalogo = { bloqueio: defeito === 'catalogo' ? um(BLOQUEIOS) : null, texto: um(TEXTOS), anuncios: vezes(ate(2), (k) => ({
          external_id: `MLB${k}`, status: defeito === 'catalogo' ? um(STATUS) : 'active', bloqueio: defeito === 'catalogo' ? um(BLOQUEIOS) : null,
          estoque_produto: um([null, 0, 3]), outro_ativo: um([null, false, true]) })) }
      }
      if (defeito === 'salvado') {
        cell.salvado = { anuncios: vezes(ate(2), (k) => ({ external_id: `S${k}`, status: um(STATUS), estoque_produto: um([null, 0, 3]) })) }
      }
      cells.push(cell)
      if (defeito !== 'salvado' && talvez(0.75)) {
        const ruim = defeito === 'conferencia'
        const conf = { pricing_account_id: acc.id, pricing_product_id: prod.id,
          situacao: ruim ? um(['conferida', 'conferida', 'conferida', 'sem_anuncio', 'erro_conta', 'nao_suportada']) : 'conferida',
          motivo: null, anuncios: [] }
        if (conf.situacao === 'sem_anuncio') conf.motivo = um(MOTIVOS_CONF)
        else {
          const d = ruim ? um(DEFEITOS_AN) : null
          conf.anuncios = vezes(1 + ate(2), () => anuncio(preco, d))
          if (d === 'projetado' && talvez(0.8)) conf.envio_por_variacao = um([true, true, false])
          if (ruim && talvez(0.2)) conf.anuncios.push(anuncio(preco, um(DEFEITOS_AN)))
        }
        celulas.push(conf)
      }
    }
  }
  const produtos = {}
  for (const p of products) if (talvez(0.25)) produtos[p.id] = um([0, 4, 5, 30, '6.00', null, 'abc'])
  const chaves = (status) => cells.filter((c) => c.cell_status === status && talvez(0.6))
    .map((c) => ({ pricing_account_id: c.pricing_account_id, pricing_product_id: c.pricing_product_id }))
  const conferencia = talvez(0.06) ? null : {
    celulas,
    margem: talvez(0.1) ? null : { department: dep, margem_pct: um([5, 5, '5.00', 2, 0, null]), geral_ligada: um([true, true, true, false]),
      por_produto_ligada: um([true, true, false]), produtos, pode_editar: true },
    sem_vinculo: talvez(0.2) ? null : chaves('no_link'),
    erro_de_envio: talvez(0.2) ? null : chaves('error'),
  }
  return { dep, grade: { accounts, products, cells }, conferencia }
}

// O campo vazio e o ausente valem o mesmo nas duas regras (menos na conta: `integration_id` null é "sem integração"):
// sem eles o arquivo fica pela metade.
const semVazios = (v) => JSON.parse(JSON.stringify(v, (k, x) => (x === null && k !== 'integration_id' && k !== 'conferencia' ? undefined : x)))

const MOTIVOS = [L.CARTAO_SEM_INTEGRACAO, L.CARTAO_SEM_ANUNCIO, L.CARTAO_SALVADO_SEM_ANUNCIO, L.CARTAO_ERRO_ENVIO, L.CARTAO_NENHUM_A_VENDA]
// ---------------------------------------------------------------- os cantos que o sorteio quase não pega
// Uma conta por caso e uma linha só: o resultado de cada conta é 0 ou 1.
function grade(lista, extra = {}) {
  const casos = lista.map((c, i) => ({ id: `D${i}`, ...c }))
  return {
    dep: 'celular',
    grade: {
      accounts: casos.map((c) => ({ id: c.id, canal: 'kit', integration_id: 'I', ...c.conta })),
      products: [{ id: 'P0', condicao_codigos: extra.salvado ? [{ codigo: 'c', nomes: ['Salvado'] }] : [] }],
      cells: casos.map((c) => ({ pricing_account_id: c.id, pricing_product_id: 'P0', price: '1000', source: 'computed', cell_status: 'auto',
        ...c.celula })),
    },
    conferencia: {
      celulas: casos.filter((c) => c.conf).map((c) => ({ pricing_account_id: c.id, pricing_product_id: 'P0', situacao: 'conferida', anuncios: [],
        ...c.conf })),
      margem: { margem_pct: 5, geral_ligada: true, por_produto_ligada: true, produtos: {}, ...extra.margem },
    },
  }
}
const an = (x) => ({ conf: { anuncios: [{ anuncio: 'A', preco: 1000, ativo: true, ...x }] } })
const PRECOS = [700, 949.99, 950, 1000, 1049.99, 1050, 1050.01, 1060, 1300]
const dirigidos = [
  // A situação do anúncio pelo texto do leitor, com e sem preço.
  grade([...new Set(MOTIVOS_AN)].flatMap((motivo) => [null, 1000].map((preco) => an({ motivo, preco, ativo: null })))),
  // Na margem exata não marca, por mais que a conta quebre nas últimas casas.
  grade([110, 130, 170, 190, 250.5, 290, 330, 870, 1190, 1290, 2990].flatMap((t) => [0.95, 1.05, 1.0501].map((f) => (
    { ...an({ preco: Number((t * f).toFixed(6)) }), celula: { price: String(t) } })))),
  // A margem do produto, a Geral e as caixas.
  ...[{}, { produtos: { P0: 30 } }, { produtos: { P0: 0 } }, { produtos: { P0: '5.5' } }, { produtos: { P0: 'abc' } },
    { produtos: { P0: 30 }, por_produto_ligada: false }, { produtos: { P0: 30 }, geral_ligada: false }, { geral_ligada: false },
    { margem_pct: '2' }, { margem_pct: 'abc' }].map((margem) => grade(PRECOS.map((preco) => an({ preco })), { margem })),
  // O envio por variação.
  grade([true, false, undefined].flatMap((envio_por_variacao) => ['computed', 'override'].flatMap((source) => (
    [1200, 1200.5, '1200', 0, -5, undefined].flatMap((preco_esperado) => [1000, 1200].map((preco) => (
      { conf: { ...an({ preco, preco_esperado }).conf, envio_por_variacao }, celula: { source } }
    ))))))),
  // O catálogo: cada bloqueio com cada texto, na linha comum e na Salvado.
  ...[false, true].map((salvado) => grade(
    BLOQUEIOS.flatMap((bloqueio) => TEXTOS.map((texto) => ({ celula: { catalogo: { bloqueio, texto, anuncios: [] } } }))), { salvado },
  )),
  // O anúncio de catálogo: bloqueio, status, estoque e o outro ativo.
  grade(BLOQUEIOS.flatMap((bloqueio) => STATUS.slice(2).flatMap((status) => [undefined, 0, 2].flatMap((estoque_produto) => (
    [false, true].map((outro_ativo) => (
      { celula: { catalogo: { bloqueio: 'pausado', anuncios: [{ external_id: 'M', bloqueio, status, estoque_produto, outro_ativo }] } } }
    ))))))),
  // O mesmo sem o bloqueio da célula: só o anúncio decide.
  grade(BLOQUEIOS.flatMap((bloqueio) => STATUS.slice(2).map((status) => (
    { celula: { catalogo: { anuncios: [{ external_id: 'M', bloqueio, status }] } } })))),
  // A conferência que não achou anúncio: cada texto, na linha comum e na Salvado (conta marcada e não).
  ...[false, true].map((salvado) => grade([false, true].flatMap((exige) => MOTIVOS_CONF.map((motivo) => (
    { conf: { situacao: 'sem_anuncio', motivo }, conta: { exige_anuncio_salvado: exige } }))), { salvado })),
  // Só sem estoque.
  grade([true, false, undefined].flatMap((ativo) => [true, false, undefined].flatMap((sem_estoque) => (
    [0, -1, 3, '0', undefined].map((estoque_produto) => an({ ativo, sem_estoque, estoque_produto })))))),
]

const casos = [...dirigidos, ...vezes(90, cenario)].map((bruto) => {
  const c = semVazios(bruto)
  return { ...c, esperado: Object.fromEntries(L.cartoesPorConta(c.grade, c.conferencia, c.dep)) }
})
assert.equal(MOTIVOS.filter(Boolean).length, 5)
const celulas = casos.reduce((t, c) => t + c.grade.accounts.length * c.grade.products.length, 0)
const cartoes = casos.reduce((t, c) => t + Object.values(c.esperado).reduce((a, b) => a + b, 0), 0)
assert.ok(cartoes > celulas * 0.2 && cartoes < celulas * 0.8, `o sorteio tem dos dois (${cartoes} de ${celulas})`)

if (process.argv.includes('--gravar')) {
  fs.writeFileSync(ARQUIVO, `[\n${casos.map((c) => JSON.stringify(c)).join(',\n')}\n]\n`)
  console.log(`gravado: ${ARQUIVO}`)
} else {
  const guardados = JSON.parse(fs.readFileSync(ARQUIVO, 'utf8'))
  assert.deepEqual(guardados, JSON.parse(JSON.stringify(casos)),
    'a regra do cartão vermelho mudou na tela: leve a mudança ao cartao_vermelho.py (ver o começo deste arquivo)')
  console.log(`cartao-vermelho-servidor-m955: ${casos.length} grades, ${cartoes} cartões em ${celulas} células — iguais aos que o servidor é cobrado`)
}
