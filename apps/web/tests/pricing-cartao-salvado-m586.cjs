// Run from apps/web: node tests/pricing-cartao-salvado-m586.cjs
// M-586 (07/12/2026): a caixinha Salvado por conta e o cartão vermelho da linha
// Salvado (lib/cartaoVermelho.ts). Pedido do dono: "Nas contas que tiverem essa
// flag ativa, vai exigir anúncio, seja feito na conta, e caso não seja feito,
// ele vai ficar como uma pendência."
//   - linha Salvado = TODOS os códigos com a Condição Salvado (sem acento,
//     minúsculas); código sem condição = Novo; linha com algum Novo = regra de antes;
//   - conta MARCADA: exige anúncio mesmo sem preço ("Salvado sem anúncio nesta
//     conta"); com anúncio, os motivos de hoje;
//   - conta DESMARCADA: não acende "sem integração" nem "sem anúncio" (nem o de
//     catálogo); havendo anúncio, os outros motivos continuam;
//   - coluna de catálogo: segue a caixinha da conta base;
//   - a grade, o filtro Pendências e o Faturamento (cartoesPorConta) contam igual.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const L = {}
new Function('exports', 'require', ts.transpileModule(
  fs.readFileSync(path.resolve(__dirname, '../lib/cartaoVermelho.ts'), 'utf8'),
  { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } },
).outputText)(L, () => { throw new Error('lib/cartaoVermelho.ts não importa nada') })

// ---------- 1) linha Salvado
const cod = (codigo, ...nomes) => ({ codigo, nomes })
assert.equal(L.linhaSalvado([cod('z2817.mala', 'Salvado')]), true)
assert.equal(L.linhaSalvado([cod('a', 'SALVADO'), cod('b', ' salvado ')]), true, 'maiúscula e espaço')
assert.equal(L.linhaSalvado([cod('a', 'Salvadó')]), true, 'sem acento')
assert.equal(L.linhaSalvado([cod('a', 'Salvado'), cod('b', 'Novo')]), false, 'algum Novo = regra de antes')
assert.equal(L.linhaSalvado([cod('a', 'Salvado'), cod('b')]), false, 'código sem condição = Novo')
assert.equal(L.linhaSalvado([cod('a', 'Novo', 'Salvado')]), false, 'código com Novo e Salvado (produto antigo) não é Salvado')
assert.equal(L.linhaSalvado([]), false)
assert.equal(L.linhaSalvado(undefined), false)
assert.equal(L.linhaSalvado([cod('a', 'Avulso')]), false)
console.log('pricing cartão salvado M-586: linha Salvado ok')

// ---------- 2) motivosDoCartao
const SEM = L.CARTAO_SALVADO_SEM_ANUNCIO
assert.equal(SEM, 'Salvado sem anúncio nesta conta')
const marcada = { integration_id: 'i1', exige_anuncio_salvado: true }
const desmarcada = { integration_id: 'i1', exige_anuncio_salvado: false }
const semIntegDesm = { integration_id: null, exige_anuncio_salvado: false }
const semIntegMarc = { integration_id: null, exige_anuncio_salvado: true }
const celula = (extra = {}) => ({ cell_status: 'auto', catalogo: null, ...extra })
const conf = (extra = {}) => ({
  pricing_account_id: 'c', pricing_product_id: 'p', preco_tabela: 100, situacao: 'conferida', motivo: null,
  conferido_em: '2026-12-07T10:00:00Z', anuncios: [], job_id: null, ...extra,
})
const motivos = (e) => L.motivosDoCartao({ conferida: null, divergencia: null, ...e })

// Conta marcada, linha Salvado, sem preço (sem conferência): o bloco do /grid decide.
assert.deepEqual(motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [] } }), linhaSalvado: true }), [SEM])
assert.deepEqual(motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [{ external_id: '9', status: null }] } }), linhaSalvado: true }), [],
  'com anúncio (Shopee sem status) = nada')
assert.deepEqual(motivos({ conta: marcada, celula: celula(), linhaSalvado: true }), [], 'sem o bloco (servidor de antes, leitura falhou): nada')
// O bloco só vale para a linha Salvado da conta marcada.
assert.deepEqual(motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [] } }), linhaSalvado: false }), [], 'linha Novo: como antes')
// Anúncio vivo do ML pausado com estoque: "Nenhum anúncio à venda"; só sem estoque (≤ 0): nada.
assert.deepEqual(
  motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [{ external_id: 'MLB1', status: 'paused', estoque_produto: 3 }] } }), linhaSalvado: true }),
  [L.CARTAO_NENHUM_A_VENDA, 'Anúncio MLB1: pausado'],
)
assert.deepEqual(
  motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [{ external_id: 'MLB1', status: 'paused', estoque_produto: 0 }] } }), linhaSalvado: true }),
  [], 'M-324/M-329: o só sem estoque não acende',
)
// Shopee pausado pela leitura do Flex (o "lote pausado" da poofy): sem estoque_produto
// (o servidor só manda no ML) = "Nenhum anúncio à venda", como a Conferência da Shopee.
assert.deepEqual(
  motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [{ external_id: '22194447669', status: 'paused', estoque_produto: null }] } }), linhaSalvado: true }),
  [L.CARTAO_NENHUM_A_VENDA, 'Anúncio 22194447669: pausado'],
)
assert.deepEqual(
  motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [{ external_id: 'MLB1', status: 'under_review' }, { external_id: 'MLB2', status: 'active' }] } }), linhaSalvado: true }),
  [], 'algum à venda = nada',
)
assert.deepEqual(
  motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [{ external_id: 'MLB1', status: 'closed' }, { external_id: 'MLB2', status: 'inactive' }] } }), linhaSalvado: true }),
  [L.CARTAO_NENHUM_A_VENDA, 'Anúncio MLB1: encerrado', 'Anúncio MLB2: inativo no marketplace (pausado, em revisão ou fora do ar)'],
)
// Com conferência (célula com preço), a conferência manda — o "sem anúncio" dela vira o texto do Salvado.
assert.deepEqual(
  motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [{ external_id: '9', status: null }] } }), conferida: conf({ situacao: 'sem_anuncio', motivo: L.MOTIVO_SEM_VINCULO }), linhaSalvado: true }),
  [SEM],
)
assert.deepEqual(
  motivos({ conta: marcada, celula: celula({ cell_status: 'no_link' }), linhaSalvado: true }),
  [SEM], 'o no_link gravado pelo envio também',
)
assert.deepEqual(
  motivos({ conta: marcada, celula: celula({ salvado: { anuncios: [] } }), conferida: conf({ anuncios: [{ anuncio: '9', variacao: null, preco: 100, preco_promocional: null, ativo: true, motivo: null }] }), linhaSalvado: true }),
  [], 'a conferência leu o anúncio à venda: o bloco não vale',
)
// Conta marcada sem integração: o aviso de hoje.
assert.deepEqual(motivos({ conta: semIntegMarc, celula: celula(), linhaSalvado: true }), [L.CARTAO_SEM_INTEGRACAO])
// Erro no envio continua.
assert.deepEqual(motivos({ conta: marcada, celula: celula({ cell_status: 'error', salvado: { anuncios: [{ external_id: '9', status: null }] } }), linhaSalvado: true }),
  [L.CARTAO_ERRO_ENVIO])

// Conta desmarcada, linha Salvado: sem "sem integração" e sem "sem anúncio".
assert.deepEqual(motivos({ conta: semIntegDesm, celula: celula(), linhaSalvado: true }), [], 'sem integração não acende')
assert.deepEqual(motivos({ conta: desmarcada, celula: celula({ cell_status: 'no_link' }), linhaSalvado: true }), [], 'no_link não acende')
assert.deepEqual(motivos({ conta: desmarcada, celula: celula(), conferida: conf({ situacao: 'sem_anuncio', motivo: L.MOTIVO_SEM_VINCULO }), linhaSalvado: true }), [])
assert.deepEqual(
  motivos({ conta: desmarcada, celula: celula({ catalogo: { anuncios: [], bloqueio: 'sem_anuncio', texto: 'Sem anúncio de catálogo vinculado' } }), linhaSalvado: true }),
  [], 'nem o de catálogo',
)
assert.deepEqual(
  motivos({ conta: { integration_id: null, exige_anuncio_salvado: false }, celula: celula({ catalogo: { anuncios: [], bloqueio: 'sem_anuncio', texto: 'Conta de kit sem integração no DaVinci' } }), linhaSalvado: true }),
  [], 'nem o "sem integração" da coluna de catálogo',
)
// Havendo anúncio, os outros motivos continuam: erro no envio, nenhum à venda, fora da margem.
assert.deepEqual(motivos({ conta: desmarcada, celula: celula({ cell_status: 'error' }), linhaSalvado: true }), [L.CARTAO_ERRO_ENVIO])
assert.deepEqual(
  motivos({ conta: desmarcada, celula: celula(), conferida: conf({ anuncios: [{ anuncio: '7', variacao: null, preco: null, preco_promocional: null, ativo: false, motivo: null }] }), linhaSalvado: true }),
  [L.CARTAO_NENHUM_A_VENDA, 'Anúncio 7: inativo no marketplace (pausado, em revisão ou fora do ar)'],
)
assert.deepEqual(
  motivos({ conta: desmarcada, celula: celula({ catalogo: { anuncios: [{ external_id: 'MLB9', status: 'paused', bloqueio: 'pausado' }], bloqueio: 'pausado', texto: null } }), linhaSalvado: true }),
  ['Anúncio de catálogo MLB9 pausado'],
)
// O bloco `salvado` não vale na conta desmarcada (o servidor nem manda; se mandasse, nada).
assert.deepEqual(motivos({ conta: desmarcada, celula: celula({ salvado: { anuncios: [] } }), linhaSalvado: true }), [])

// Linha Novo: a regra de antes, marcada ou não.
for (const conta of [marcada, desmarcada]) {
  assert.deepEqual(motivos({ conta: { ...conta, integration_id: null }, celula: celula(), linhaSalvado: false }), [L.CARTAO_SEM_INTEGRACAO])
  assert.deepEqual(motivos({ conta, celula: celula({ cell_status: 'no_link' }), linhaSalvado: false }), [L.CARTAO_SEM_ANUNCIO])
  assert.deepEqual(motivos({ conta, celula: celula({ cell_status: 'no_link' }) }), [L.CARTAO_SEM_ANUNCIO], 'sem linhaSalvado = Novo')
}
console.log('pricing cartão salvado M-586: motivos ok')

// ---------- 3) cartoesDaGrade e cartoesPorConta (grade, Pendências e Faturamento)
// Mala: a Shopee marcada (sh), a Shein sem integração desmarcada (se), o ML de kit
// desmarcado com a coluna de catálogo (ml + mlc) e uma Shopee marcada sem integração (sx).
const contas = [
  { id: 'sh', integration_id: 'i-sh', canal: 'kit', exige_anuncio_salvado: true },
  { id: 'se', integration_id: null, canal: 'kit', exige_anuncio_salvado: false },
  { id: 'ml', integration_id: 'i-ml', canal: 'kit', exige_anuncio_salvado: false },
  { id: 'mlc', integration_id: null, canal: 'catalogo', conta_base_id: 'ml', exige_anuncio_salvado: false },
  { id: 'sx', integration_id: null, canal: 'kit' },
]
const produtos = [
  { id: 'salv', condicao_codigos: [cod('z2817.mala', 'Salvado')] },
  { id: 'novo', condicao_codigos: [cod('a001.mala', 'Novo')] },
  { id: 'misto', condicao_codigos: [cod('a', 'Salvado'), cod('b')] },
]
const semCatalogo = { anuncios: [], bloqueio: 'sem_anuncio', texto: 'Sem anúncio de catálogo vinculado' }
const cells = []
for (const p of produtos) {
  for (const a of contas) {
    const c = { pricing_account_id: a.id, pricing_product_id: p.id, price: null, source: 'missing_inputs', cell_status: 'auto' }
    if (a.id === 'mlc') c.catalogo = semCatalogo
    if (a.id === 'sh' && p.id === 'salv') c.salvado = { anuncios: [] }
    cells.push(c)
  }
}
const porId = new Map(contas.map((a) => [a.id, a]))
const mapa = L.cartoesDaGrade({
  contas, produtos,
  contaParametros: (acc) => (acc.canal === 'catalogo' && acc.conta_base_id ? porId.get(acc.conta_base_id) : acc),
  celulaDe: (k) => cells.find((c) => `${c.pricing_product_id}::${c.pricing_account_id}` === k),
  conferidaDe: () => null,
  divergenciaDe: () => null,
})
assert.deepEqual(Object.fromEntries(mapa), {
  // Salvado: só a Shopee marcada (sem anúncio); a Shein, a Shopee sem caixinha e o
  // catálogo do ML desmarcado não acendem.
  'salv::sh': SEM,
  // Novo e a linha com um código sem condição: como antes.
  'novo::se': L.CARTAO_SEM_INTEGRACAO,
  'novo::mlc': L.CARTAO_SEM_ANUNCIO,
  'novo::sx': L.CARTAO_SEM_INTEGRACAO,
  'misto::se': L.CARTAO_SEM_INTEGRACAO,
  'misto::mlc': L.CARTAO_SEM_ANUNCIO,
  'misto::sx': L.CARTAO_SEM_INTEGRACAO,
})
// A coluna de catálogo segue a base: com o ML marcado, o catálogo sem anúncio acende na linha Salvado.
porId.get('ml').exige_anuncio_salvado = true
const mapa2 = L.cartoesDaGrade({
  contas, produtos,
  contaParametros: (acc) => (acc.canal === 'catalogo' && acc.conta_base_id ? porId.get(acc.conta_base_id) : acc),
  celulaDe: (k) => cells.find((c) => `${c.pricing_product_id}::${c.pricing_account_id}` === k),
  conferidaDe: () => null,
  divergenciaDe: () => null,
})
assert.equal(mapa2.get('salv::mlc'), SEM, 'catálogo da conta marcada: "Salvado sem anúncio"')
assert.equal(mapa2.get('salv::ml'), undefined, 'o ML de kit sem bloco (sem preço, sem conferência) não inventa')
porId.get('ml').exige_anuncio_salvado = false

// O Faturamento (cartoesPorConta) conta pela mesma regra, com a caixinha vinda do /grid.
const porConta = L.cartoesPorConta({ accounts: contas, products: produtos, cells }, null, 'mala')
assert.deepEqual(Object.fromEntries(porConta), { sh: 1, se: 2, ml: 0, mlc: 2, sx: 2 })
// Servidor de antes (sem condicao_codigos nem a caixinha): igual a antes da M-586.
const antes = L.cartoesPorConta({
  accounts: contas.map(({ exige_anuncio_salvado, ...a }) => a),
  products: produtos.map(({ id }) => ({ id })),
  cells: cells.map(({ salvado, ...c }) => c),
}, null, 'mala')
assert.deepEqual(Object.fromEntries(antes), { sh: 0, se: 3, ml: 0, mlc: 3, sx: 3 })
console.log('pricing cartão salvado M-586: grade e Faturamento ok')
console.log('pricing-cartao-salvado-m586: ok')
