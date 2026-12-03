// Run from apps/web: node tests/pricing-conferencia.cjs
// Conferência dos anúncios (02/11/2026): a regra do (!) — anúncio cuja
// diferença para o preço da Tabela passa da "% margem de erro". Executa a
// função real do SFC, sem API nem DOM.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const source = ts.createSourceFile(filename, descriptor.scriptSetup.content,
  ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
// M-22 (24/11/2026): a regra do (!) e do cartão vermelho saiu da página para
// lib/cartaoVermelho.ts (a mesma das Pendências do Faturamento). A página
// importa de lá; os testes abaixo rodam o módulo de verdade.
const libFonte = fs.readFileSync(path.resolve(__dirname, '../lib/cartaoVermelho.ts'), 'utf8')
const libOut = ts.transpileModule(libFonte, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS }, reportDiagnostics: true,
})
assert.deepEqual(libOut.diagnostics, [])
const L = {}
new Function('exports', 'require', libOut.outputText)(L, () => { throw new Error('lib/cartaoVermelho.ts não importa nada') })
assert.match(descriptor.scriptSetup.content, /from '~\/lib\/cartaoVermelho'/, 'a página usa a regra do módulo')
for (const nome of ['motivosDoCartao', 'tipoSemAnuncio', 'margemDaLinha', 'anunciosForaDaMargem', 'margemDaResposta']) {
  assert.ok(!source.statements.some((s) => ts.isFunctionDeclaration(s) && s.name?.text === nome),
    `${nome} não tem cópia na página`)
}
const fora = L.anunciosForaDaMargem

const a = (preco, anuncio = 'MLB1') => ({ anuncio, variacao: null, preco, preco_promocional: null, ativo: true, motivo: null })

// Tabela 1000, margem 5%: 1050 está NA margem (não marca); 1051 e 949 passam.
assert.deepEqual(fora([a(1050)], 1000, 5), [])
assert.deepEqual(fora([a(950)], 1000, 5), [])
assert.equal(fora([a(1051)], 1000, 5).length, 1)
assert.equal(fora([a(949)], 1000, 5).length, 1)
// Arredondamento: 924 × 1,05 = 970,2 fica na margem.
assert.deepEqual(fora([a(970.2)], 924, 5), [])
// Anúncio sem leitura não conta; só os fora voltam.
assert.deepEqual(fora([a(null), a(1000, 'MLB2'), a(1200, 'MLB3')], 1000, 5).map((x) => x.anuncio), ['MLB3'])
// Margem zero: qualquer diferença marca, igual não marca.
assert.equal(fora([a(1001)], 1000, 0).length, 1)
assert.deepEqual(fora([a(1000)], 1000, 0), [])
// Sem preço de Tabela válido: nada a comparar.
assert.deepEqual(fora([a(10)], 0, 5), [])
assert.deepEqual(fora([a(10)], NaN, 5), [])
console.log('pricing conferencia ok')

// Balão do (!): mostra o motivo do leitor (ex.: TikTok "sem promoção ativa"),
// não repete "em promoção" e diz "pausado" sempre que o anúncio está inativo.
// A margem do balão é a da linha (d.margem: a do produto ou a Geral, M-2).
const pegar = (nome) => {
  const n = source.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === nome)
  assert.ok(n, `${nome} existe na página`)
  return ts.transpileModule(n.getText(source), { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
}
const fmtReal = (v) => `R$ ${v}`
const fmtQuando = () => '02/11, 10:00'
const fmtPct = (v) => v.toLocaleString('pt-BR', { maximumFractionDigits: 2 })
const titulo = new Function('fmtReal', 'fmtQuando', 'fmtPct',
  `${pegar('tituloDivergencia')}\nreturn tituloDivergencia`)(fmtReal, fmtQuando, fmtPct)
const d = {
  tabela: 1000,
  conferidoEm: '2026-11-02T13:00:00Z',
  naoLidos: 0,
  anuncios: 3,
  margem: 5,
  fora: [
    { anuncio: 'T1', variacao: 'S1', preco: 900, preco_promocional: null, ativo: false, motivo: 'sem promoção ativa' },
    { anuncio: 'M1', variacao: null, preco: 1200, preco_promocional: 999, ativo: true, motivo: 'em promoção' },
    { anuncio: 'M2', variacao: null, preco: 800, preco_promocional: null, ativo: false, motivo: null },
  ],
}
const txt = titulo(d)
assert.match(txt, /^Fora da margem de 5%: Tabela R\$ 1000/)
assert.match(txt, /Anúncio T1 \(variação S1\): R\$ 900, -10,0% da Tabela · anúncio pausado · sem promoção ativa/)
assert.match(txt, /Anúncio M1: R\$ 1200, \+20,0% da Tabela · em promoção por R\$ 999$/m)
assert.match(txt, /Anúncio M2: R\$ 800, -20,0% da Tabela · anúncio pausado$/m)
assert.match(txt, /Conferido em 02\/11, 10:00$/)
assert.doesNotMatch(txt, /sem preço lido/)
// Margem do produto com vírgula (era "7.5%") e o aviso dos anúncios da célula sem leitura.
const txt2 = titulo({ ...d, margem: 7.5, naoLidos: 2, anuncios: 5 })
assert.match(txt2, /^Fora da margem de 7,5%: Tabela R\$ 1000/)
assert.match(txt2, /^2 de 5 anúncios desta célula sem preço lido$/m)
// A margem não vem mais do navegador (margemValida/localStorage saíram no M-2).
assert.doesNotMatch(descriptor.scriptSetup.content, /margemValida|precos\.margemErroPct/)

// Códigos de erro do job viram texto de gente; código novo sai cru.
const erro = new Function('ERROS_CONFERENCIA', `${pegar('textoErroConferencia')}\nreturn textoErroConferencia`)({ interrompida: 'o servidor reiniciou no meio' })
assert.equal(erro('interrompida'), 'o servidor reiniciou no meio')
// Código desconhecido (texto de exceção do servidor) não aparece cru.
assert.equal(erro('TimeoutError'), 'erro inesperado no servidor — confira de novo')
assert.equal(erro(null), '')
console.log('pricing conferencia balão ok')

// Constantes de primeiro nível da página.
const pegarConst = (nome) => {
  const n = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
  assert.ok(n, `${nome} existe na página`)
  return ts.transpileModule(n.getText(source), { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
}

// Margem da linha (M-2, 17/11/2026): o % do produto com "Por produto" ligado,
// senão a Geral com "Geral" ligado, senão nenhuma (a linha não é conferida).
const lerPct = new Function(`${pegar('lerPct')}\nreturn lerPct`)()
const { margemDaLinha, margemDaResposta } = L
assert.equal(L.MARGEM_PADRAO, 5)
const mg = (geral_ligada, por_produto_ligada) => ({
  department: 'celular', margem_pct: 5, geral_ligada, por_produto_ligada, produtos: { p1: 12, p0: 0 }, pode_editar: true,
})
// As duas ligadas: o produto com % usa o dele; os outros, a Geral.
assert.equal(margemDaLinha(mg(true, true), 'p1'), 12)
assert.equal(margemDaLinha(mg(true, true), 'p2'), 5)
// % próprio zero vale (não cai para a Geral).
assert.equal(margemDaLinha(mg(true, true), 'p0'), 0)
// Só a Geral: todos usam a Geral, mesmo quem tem % próprio guardado.
assert.equal(margemDaLinha(mg(true, false), 'p1'), 5)
assert.equal(margemDaLinha(mg(true, false), 'p2'), 5)
// Só por produto: quem tem % usa o dele; os outros não são conferidos.
assert.equal(margemDaLinha(mg(false, true), 'p1'), 12)
assert.equal(margemDaLinha(mg(false, true), 'p2'), null)
// Nenhuma: ninguém é conferido.
assert.equal(margemDaLinha(mg(false, false), 'p1'), null)
assert.equal(margemDaLinha(mg(false, false), 'p2'), null)
// Margem ainda não carregada.
assert.equal(margemDaLinha(null, 'p1'), null)
// A resposta do servidor: NUMERIC em texto vira número; sem o campo, o padrão
// do servidor (5%, as duas ligadas) e ninguém edita.
assert.deepEqual(margemDaResposta(undefined, 'mala'),
  { department: 'mala', margem_pct: 5, geral_ligada: true, por_produto_ligada: true, produtos: {}, pode_editar: false })
assert.deepEqual(margemDaResposta({ department: 'celular', margem_pct: '7.50', geral_ligada: false, por_produto_ligada: true,
  produtos: { p1: '3.25', p2: null }, pode_editar: true }, 'celular'),
{ department: 'celular', margem_pct: 7.5, geral_ligada: false, por_produto_ligada: true, produtos: { p1: 3.25 }, pode_editar: true })
// O campo de %: vírgula ou ponto; vazio = sem % próprio; fora de 0..100 = inválido.
assert.equal(lerPct('7,5'), 7.5)
assert.equal(lerPct(' 10 '), 10)
assert.equal(lerPct(''), null)
assert.equal(lerPct('101'), undefined)
assert.equal(lerPct('-1'), undefined)
assert.equal(lerPct('abc'), undefined)
console.log('pricing conferencia margem da linha ok')

// Cartão vermelho (M-3, 17/11/2026): os motivos a–e, do /grid e da conferência.
const { motivosDoCartao } = L
const SEM_INTEGRACAO = 'Conta sem integração no DaVinci'
const SEM_ANUNCIO = 'Sem anúncio vinculado nesta conta'
const ERRO_ENVIO = 'O último envio de preço deu erro'
const integrada = { integration_id: 'I1' }
const semInteg = { integration_id: null }
const auto = { cell_status: 'auto', catalogo: null }
const conf = (situacao, anuncios = [], motivo = null) =>
  ({ situacao, motivo, anuncios, job_id: 'J1', conferido_em: '2026-11-17T12:00:00Z' })
const cartao = (e) => motivosDoCartao({ conta: integrada, celula: auto, conferida: null, divergencia: null, ...e })

// Tudo certo: sem cartão.
assert.deepEqual(cartao({}), [])
assert.deepEqual(cartao({ conferida: conf('conferida', [a(1000)]) }), [])

// a) Conta sem integração: cartão em todas as células, com ou sem preço; não
// repete o b (sem anúncio vinculado).
assert.deepEqual(cartao({ conta: semInteg }), [SEM_INTEGRACAO])
assert.deepEqual(cartao({ conta: semInteg, celula: undefined }), [SEM_INTEGRACAO])
assert.deepEqual(cartao({
  conta: semInteg,
  celula: { cell_status: 'no_link', catalogo: null },
  conferida: conf('sem_anuncio', [], 'conta sem integração'),
}), [SEM_INTEGRACAO])
assert.deepEqual(cartao({ conta: semInteg, conferida: conf('sem_anuncio', [], 'sem anúncio vinculado') }), [SEM_INTEGRACAO])
// a) Coluna de catálogo bloqueada por conta de kit sem integração (a conta
// passada é a base): o mesmo motivo, sem o b.
const catSemInteg = { cell_status: 'auto', catalogo: { anuncios: [], bloqueio: 'sem_anuncio',
  texto: 'Conta de kit sem integração do Mercado Livre — sem anúncio de catálogo' } }
assert.deepEqual(cartao({ conta: semInteg, celula: catSemInteg }), [SEM_INTEGRACAO])
assert.deepEqual(cartao({ conta: integrada, celula: catSemInteg }), [SEM_INTEGRACAO])

// b) Sem anúncio vinculado — kit: pela conferência ou pelo no_link do envio (um motivo só).
assert.deepEqual(cartao({ conferida: conf('sem_anuncio', [], 'sem anúncio vinculado') }), [SEM_ANUNCIO])
assert.deepEqual(cartao({ celula: { cell_status: 'no_link', catalogo: null } }), [SEM_ANUNCIO])
assert.deepEqual(cartao({
  celula: { cell_status: 'no_link', catalogo: null },
  conferida: conf('sem_anuncio', [], 'sem anúncio vinculado'),
}), [SEM_ANUNCIO])
// b) Catálogo: o bloqueio 'sem_anuncio' do /grid (e a conferência não repete).
const catSemAnuncio = { cell_status: 'auto', catalogo: { anuncios: [], bloqueio: 'sem_anuncio',
  texto: 'Sem anúncio de catálogo vinculado nesta conta' } }
assert.deepEqual(cartao({ celula: catSemAnuncio }), [SEM_ANUNCIO])
assert.deepEqual(cartao({ celula: catSemAnuncio,
  conferida: conf('sem_anuncio', [], 'Sem anúncio de catálogo vinculado nesta conta') }), [SEM_ANUNCIO])
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [], bloqueio: 'sem_anuncio', texto: null } } }),
  [SEM_ANUNCIO])
// Marca de catálogo ainda não lida: não se sabe — sem cartão.
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [], bloqueio: 'sem_anuncio',
  texto: 'Marca de catálogo ainda não lida nesta conta (a varredura diária lê às 10h; …)' } } }), [])

// Bloqueios de catálogo que são regra do envio: sem cartão.
const anCat = (external_id, status, bloqueio) => ({ external_id, status, listing_type: 'gold_pro', sincronizado_com: [], bloqueio })
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [anCat('MLB7', 'active', 'sincronizado')],
  bloqueio: 'sincronizado', texto: 'Anúncio de catálogo MLB7 sincronizado com o anúncio comum MLB1' } } }), [])
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [anCat('MLB7', 'active', 'mesmo_anuncio')],
  bloqueio: 'mesmo_anuncio', texto: null } } }), [])
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [], bloqueio: 'sem_tipo', texto: null } } }), [])
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [anCat('MLB7', 'active', null)],
  bloqueio: 'sem_preco_catalogo', texto: null } } }), [])
// Kit que só tem anúncio de catálogo: o anúncio é da coluna Catálogo — nem b nem c,
// mesmo pausado; e o "fora do envio" da conferência também não conta.
assert.deepEqual(cartao({
  celula: { cell_status: 'auto', catalogo: { anuncios: [anCat('MLB8', 'paused', 'so_catalogo')], bloqueio: 'so_catalogo', texto: null } },
  conferida: conf('sem_anuncio', [], 'Este produto só tem anúncio de catálogo nesta conta — o preço vai pela coluna Catálogo (MLB8)'),
}), [])
assert.deepEqual(cartao({ conferida: conf('sem_anuncio', [],
  'Este produto só tem anúncio de catálogo nesta conta — o preço vai pela coluna Catálogo (MLB8)') }), [])

// c) Anúncio inativo — catálogo: pelo bloqueio do anúncio (ou o status gravado).
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [anCat('MLB9', 'paused', 'pausado')],
  bloqueio: 'pausado', texto: 'Anúncio de catálogo MLB9 pausado — não envia' } } }), ['Anúncio de catálogo MLB9 pausado'])
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [anCat('MLB9', 'under_review', null), anCat('MLB5', 'active', null)],
  bloqueio: null, texto: 'Envia para MLB5' } } }), ['Anúncio de catálogo MLB9 em revisão'])
assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [anCat('MLB9', 'closed', 'encerrado')],
  bloqueio: 'encerrado', texto: null } } }), ['Anúncio de catálogo MLB9 encerrado'])
// c) Kit (M-31, 24/11/2026): só anúncio À VENDA conta. Com algum à venda, o
// inativo/excluído/rascunho não acende nada; sem nenhum à venda, um motivo só
// ("Nenhum anúncio à venda nesta conta") e embaixo a situação de cada um.
const NENHUM_A_VENDA = 'Nenhum anúncio à venda nesta conta'
assert.equal(L.CARTAO_NENHUM_A_VENDA, NENHUM_A_VENDA)
const inativo = (anuncio, motivo = null, preco = 1000) => ({ ...a(preco, anuncio), ativo: false, motivo })
assert.deepEqual(cartao({ conferida: conf('conferida', [a(1000, 'MLB1'), inativo('MLB2')]) }), [])
assert.deepEqual(cartao({ conferida: conf('conferida', [inativo('MLB2')]) }),
  [NENHUM_A_VENDA, 'Anúncio MLB2: inativo no marketplace (pausado, em revisão ou fora do ar)'])
assert.deepEqual(cartao({ conferida: conf('conferida', [inativo('MLB3', 'anúncio encerrado — o envio pula', null)]) }),
  [NENHUM_A_VENDA, 'Anúncio MLB3: anúncio encerrado'])
assert.deepEqual(cartao({ conferida: conf('conferida', [{ ...a(null, '123'), ativo: null, motivo: 'anúncio excluído na Shopee' }]) }),
  [NENHUM_A_VENDA, 'Anúncio 123: anúncio excluído na Shopee'])
assert.deepEqual(cartao({ conferida: conf('conferida', [{ ...inativo('MLB4', 'removido por moderação — o envio pula', null), variacao: 'V1' }]) }),
  [NENHUM_A_VENDA, 'Anúncio MLB4 (variação V1): removido por moderação'])
// TikTok: a situação que o leitor grava (rascunho, em revisão, reprovado, pausado).
assert.deepEqual(cartao({ conferida: conf('conferida', [
  { ...inativo('T1', 'rascunho no TikTok', 1844.7), variacao: 'S1' },
  inativo('T2', 'em revisão no TikTok'), inativo('T3', 'reprovado no TikTok'),
]) }), [NENHUM_A_VENDA, 'Anúncio T1 (variação S1): rascunho no TikTok', 'Anúncio T2: em revisão no TikTok',
  'Anúncio T3: reprovado no TikTok'])
// Sem preço por outro motivo (não lido, promoção não suportada): está à venda.
assert.deepEqual(cartao({ conferida: conf('conferida', [{ ...a(null, 'T9'), motivo: 'em Oferta Relâmpago — o envio pula, não conferido' }]) }), [])
// Leitura sem anúncio (erro na conta, sem anúncio): o "nenhum à venda" não aparece.
assert.deepEqual(cartao({ conferida: conf('conferida', []) }), [])
assert.deepEqual(cartao({ conferida: conf('erro_conta', [{ ...a(null, 'X1'), ativo: null }], 'recusou (403)') }), [])
// "Fora do envio" da conferência que é anúncio parado conta; o resto não.
assert.deepEqual(cartao({ conferida: conf('sem_anuncio', [], 'MLB1 pausado — não envia') }), ['MLB1 pausado — não envia'])
// Muitos fora de venda: o motivo, os 3 primeiros e "e mais".
const muitos = cartao({ conferida: conf('conferida', ['A', 'B', 'C', 'D', 'E'].map((x) => inativo(x))) })
assert.equal(muitos.length, 5)
assert.equal(muitos[0], NENHUM_A_VENDA)
assert.equal(muitos[4], '… e mais 2 anúncio(s) fora de venda')
// Muitos fora de venda, mas um à venda: nada.
assert.deepEqual(cartao({ conferida: conf('conferida', [...['A', 'B', 'C', 'D'].map((x) => inativo(x)), a(1000, 'OK')]) }), [])

// M-325 (03/12/2026): anúncio ativo, mas sem estoque (Amazon kia). "Sem
// estoque" = ativo false + sem_estoque true + estoque_produto número ≤ 0.
{
  const semEst = (anuncio, estoque = 0, extra = {}) =>
    ({ ...inativo(anuncio), sem_estoque: true, estoque_produto: estoque, ...extra })
  const SEM_ESTOQUE_B0 = 'Anúncio dg003.pi+a001.pi (variação B0HR2XF2RX): sem estoque'
  const amazon = semEst('dg003.pi+a001.pi', 0, { variacao: 'B0HR2XF2RX' })
  assert.equal(L.anuncioSemEstoque(amazon), true)
  // Estoque 0 e −2: sem cartão.
  assert.deepEqual(cartao({ conferida: conf('conferida', [amazon]) }), [])
  assert.deepEqual(cartao({ conferida: conf('conferida', [semEst('B1', -2)]) }), [])
  // Estoque 1, null, "0" ou ausente: o cartão como antes.
  const comoAntes = (an) => {
    assert.equal(L.anuncioSemEstoque(an), false)
    assert.deepEqual(cartao({ conferida: conf('conferida', [an]) }),
      [NENHUM_A_VENDA, `Anúncio ${an.anuncio}: inativo no marketplace (pausado, em revisão ou fora do ar)`])
  }
  comoAntes(semEst('E1', 1))
  comoAntes(semEst('E2', null))
  comoAntes(semEst('E3', '0'))
  const { estoque_produto: _e, ...semCampoEstoque } = semEst('E4')
  comoAntes(semCampoEstoque)
  // sem_estoque false ou ausente: o cartão como antes.
  comoAntes(semEst('S1', 0, { sem_estoque: false }))
  const { sem_estoque: _s, ...semCampoSem } = semEst('S2')
  comoAntes(semCampoSem)
  comoAntes(semEst('S3', 0, { sem_estoque: null }))
  // ativo true ou null: está à venda (anuncioAVenda não muda) — nada.
  assert.equal(L.anuncioSemEstoque(semEst('T1', 0, { ativo: true })), false)
  assert.deepEqual(cartao({ conferida: conf('conferida', [semEst('T1', 0, { ativo: true })]) }), [])
  assert.equal(L.anuncioSemEstoque(semEst('T2', 0, { ativo: null })), false)
  assert.deepEqual(cartao({ conferida: conf('conferida', [semEst('T2', 0, { ativo: null })]) }), [])
  // Todos sem estoque: sem cartão, e nada entra no lugar.
  assert.deepEqual(cartao({ conferida: conf('conferida', [semEst('A1'), semEst('A2', -1), amazon]) }), [])
  // 3 sem estoque e 1 inativo: o inativo primeiro, depois os sem estoque; o
  // limite de 3 e o "e mais" de hoje.
  assert.deepEqual(cartao({ conferida: conf('conferida', [semEst('Z1'), amazon, semEst('Z3'), inativo('Z4')]) }), [
    NENHUM_A_VENDA,
    'Anúncio Z4: inativo no marketplace (pausado, em revisão ou fora do ar)',
    'Anúncio Z1: sem estoque',
    SEM_ESTOQUE_B0,
    '… e mais 1 anúncio(s) fora de venda',
  ])
  // Cada grupo na ordem de hoje.
  assert.deepEqual(cartao({ conferida: conf('conferida', [semEst('Y1'), inativo('Y2', 'anúncio encerrado — o envio pula', null),
    inativo('Y3')]) }), [NENHUM_A_VENDA, 'Anúncio Y2: anúncio encerrado',
    'Anúncio Y3: inativo no marketplace (pausado, em revisão ou fora do ar)', 'Anúncio Y1: sem estoque'])
  // Um à venda: nada (como hoje).
  assert.deepEqual(cartao({ conferida: conf('conferida', [amazon, a(1000, 'OK')]) }), [])
  // Os outros motivos seguem acendendo, com o mesmo texto e ordem.
  const soSemEstoque = conf('conferida', [amazon])
  assert.deepEqual(cartao({ conta: semInteg, conferida: soSemEstoque }), [SEM_INTEGRACAO])
  assert.deepEqual(cartao({ celula: { cell_status: 'no_link', catalogo: null }, conferida: soSemEstoque }), [SEM_ANUNCIO])
  assert.deepEqual(cartao({ celula: { cell_status: 'auto', catalogo: { anuncios: [anCat('MLB9', 'paused', 'pausado')],
    bloqueio: 'pausado', texto: null } }, conferida: soSemEstoque }), ['Anúncio de catálogo MLB9 pausado'])
  assert.deepEqual(cartao({ celula: { cell_status: 'error', catalogo: null }, conferida: soSemEstoque }), [ERRO_ENVIO])
  // Fora da margem: só os à venda são comparados — o sem estoque não entra no (!).
  const mgCel = L.margemDaResposta({ department: 'celular', margem_pct: 5, geral_ligada: true, por_produto_ligada: true, produtos: {} }, 'celular')
  const celConf = (anuncios) => ({ pricing_account_id: 'C1', pricing_product_id: 'P1', preco_tabela: null, situacao: 'conferida',
    motivo: null, conferido_em: '2026-12-03T10:36:00Z', job_id: 'J1', anuncios })
  const grade1000 = () => ({ pricing_account_id: 'C1', pricing_product_id: 'P1', price: 1000, source: 'calc', cell_status: 'auto' })
  assert.equal(L.divergenciasDaConferencia([celConf([semEst('F1', 0, { preco: 1500 })])], mgCel, grade1000).size, 0)
  const dv = L.divergenciasDaConferencia([celConf([semEst('F1', 0, { preco: 1500 }), a(1200, 'F2')])], mgCel, grade1000).get('P1::C1')
  assert.deepEqual(dv.fora.map((x) => x.anuncio), ['F2'])
  assert.equal(dv.anuncios, 1)
  const comMargem = cartao({ conferida: celConf([semEst('F1', 0, { preco: 1500 }), a(1200, 'F2')]), divergencia: dv })
  assert.equal(comMargem.length, 1)
  assert.match(comMargem[0], /^Preço do anúncio fora da margem de 5%: anúncio 1200 × Tabela 1000/)
  // Voltou estoque (estoque_produto > 0) e o anúncio segue fora: o cartão volta.
  assert.deepEqual(cartao({ conferida: conf('conferida', [{ ...amazon, estoque_produto: 125 }]) }),
    [NENHUM_A_VENDA, 'Anúncio dg003.pi+a001.pi (variação B0HR2XF2RX): inativo no marketplace (pausado, em revisão ou fora do ar)'])
  // Filtro Pendências / Excel / Faturamento: célula sem motivo não está no mapa da grade.
  const grade = L.cartoesDaGrade({
    contas: [{ id: 'C1', integration_id: 'I1' }],
    produtos: [{ id: 'P1' }, { id: 'P2' }],
    contaParametros: (acc) => acc,
    celulaDe: () => auto,
    conferidaDe: (k) => (k === 'P1::C1' ? conf('conferida', [amazon]) : conf('conferida', [inativo('X')])),
    divergenciaDe: () => null,
  })
  assert.deepEqual([...grade.keys()], ['P2::C1'], 'a linha só sem estoque sai das Pendências')
}

// M-330 (03/12/2026): o anúncio de catálogo pausado com o produto em estoque
// ≤ 0, ou com outro ativo do mesmo produto, não acende o motivo c.
{
  const an = (external_id, status, bloqueio, extra = {}) => ({ ...anCat(external_id, status, bloqueio), ...extra })
  const celCat = (anuncios, bloqueio = null, texto = null, cell_status = 'auto') =>
    ({ cell_status, catalogo: { anuncios, bloqueio, texto } })
  const so = (...anuncios) => cartao({ celula: celCat(anuncios, anuncios[0]?.bloqueio ?? null) })
  const PAUSADO = (id) => `Anúncio de catálogo ${id} pausado`
  const pausado0 = an('MLB1', 'paused', 'pausado', { estoque_produto: 0 })
  assert.equal(L.anuncioCatalogoPulado(pausado0), true)

  // a) Pausado com estoque 0 ou −1: sem cartão.
  assert.deepEqual(so(pausado0), [])
  assert.deepEqual(so(an('MLB1', 'paused', 'pausado', { estoque_produto: -1 })), [])
  // Estoque 3, null, "0" ou ausente: o cartão de hoje.
  for (const estoque of [3, null, '0']) {
    const x = an('MLB2', 'paused', 'pausado', { estoque_produto: estoque })
    assert.equal(L.anuncioCatalogoPulado(x), false, JSON.stringify(estoque))
    assert.deepEqual(so(x), [PAUSADO('MLB2')], JSON.stringify(estoque))
  }
  assert.deepEqual(so(an('MLB2', 'paused', 'pausado')), [PAUSADO('MLB2')])
  // "inactive", em revisão e encerrado com estoque 0: o cartão de hoje.
  assert.deepEqual(so(an('MLB3', 'inactive', 'pausado', { estoque_produto: 0 })), [PAUSADO('MLB3')])
  assert.deepEqual(so(an('MLB3', 'under_review', 'em_revisao', { estoque_produto: 0 })), ['Anúncio de catálogo MLB3 em revisão'])
  assert.deepEqual(so(an('MLB3', 'closed', 'encerrado', { estoque_produto: 0 })), ['Anúncio de catálogo MLB3 encerrado'])
  // Vale o bloqueio que veio no anúncio, não o tirado do status.
  assert.deepEqual(cartao({ celula: celCat([an('MLB3', 'paused', null, { estoque_produto: 0 })]) }), [PAUSADO('MLB3')])

  // b) Outro ativo do mesmo produto: sem cartão nos 3 bloqueios, com qualquer estoque.
  for (const x of [
    an('MLB4', 'paused', 'pausado', { outro_ativo: true, estoque_produto: 5 }),
    an('MLB4', 'inactive', 'pausado', { outro_ativo: true }),
    an('MLB4', 'under_review', 'em_revisao', { outro_ativo: true }),
    an('MLB4', 'closed', 'encerrado', { outro_ativo: true, estoque_produto: 12 }),
  ]) {
    assert.equal(L.anuncioCatalogoPulado(x), true, x.bloqueio)
    assert.deepEqual(so(x), [], x.bloqueio)
  }
  // false, ausente ou "true": o cartão de hoje.
  for (const outro of [false, undefined, 'true']) {
    const x = an('MLB5', 'under_review', 'em_revisao', outro === undefined ? {} : { outro_ativo: outro })
    assert.deepEqual(so(x), ['Anúncio de catálogo MLB5 em revisão'], String(outro))
  }
  // Outro ativo, mas o bloqueio do anúncio não é inativo (só o status): o cartão de hoje.
  assert.deepEqual(cartao({ celula: celCat([an('MLB5', 'under_review', null, { outro_ativo: true })]) }),
    ['Anúncio de catálogo MLB5 em revisão'])

  // Um pulado e outro que acende: o balão só com o segundo.
  assert.deepEqual(so(pausado0, an('MLB6', 'closed', 'encerrado')), ['Anúncio de catálogo MLB6 encerrado'])
  assert.deepEqual(so(pausado0, an('MLB7', 'paused', 'pausado', { estoque_produto: 5 })), [PAUSADO('MLB7')])
  // 5 inativos, 1 pulado: os 3 primeiros dos que acendem e "… e mais 1".
  assert.deepEqual(so(pausado0, ...['I2', 'I3', 'I4', 'I5'].map((x) => an(x, 'closed', 'encerrado'))), [
    'Anúncio de catálogo I2 encerrado', 'Anúncio de catálogo I3 encerrado', 'Anúncio de catálogo I4 encerrado',
    '… e mais 1 anúncio(s) inativo(s)',
  ])

  // Reserva (célula com bloqueio inativo): todos pulados, ou pulados e ativos, não acende.
  assert.deepEqual(cartao({ celula: celCat([pausado0, an('MLB8', 'closed', 'encerrado', { outro_ativo: true })], 'pausado') }), [])
  assert.deepEqual(cartao({ celula: celCat([pausado0, an('MLB8', 'active', null)], 'pausado') }), [])
  // Sem pulado: a reserva de hoje.
  assert.deepEqual(cartao({ celula: celCat([], 'pausado') }), ['Anúncio de catálogo pausado'])
  assert.deepEqual(cartao({ celula: celCat([an('MLB8', 'active', null)], 'em_revisao') }), ['Anúncio de catálogo em revisão'])
  // O so_catalogo (fora como hoje) não conta como pulado.
  assert.deepEqual(cartao({ celula: celCat([an('MLB8', 'paused', 'so_catalogo', { outro_ativo: true, estoque_produto: 0 })], 'pausado') }),
    ['Anúncio de catálogo pausado'])

  // Os outros motivos seguem, com o mesmo texto e ordem.
  const soPulado = (cell_status = 'auto') => celCat([pausado0], 'pausado', null, cell_status)
  assert.deepEqual(cartao({ conta: semInteg, celula: soPulado() }), [SEM_INTEGRACAO])
  assert.deepEqual(cartao({ celula: soPulado('no_link') }), [SEM_ANUNCIO])
  assert.deepEqual(cartao({ celula: soPulado('error') }), [ERRO_ENVIO])
  assert.deepEqual(cartao({ celula: soPulado(), conferida: conf('conferida', [inativo('K1')]) }),
    [NENHUM_A_VENDA, 'Anúncio K1: inativo no marketplace (pausado, em revisão ou fora do ar)'])
  const divCat = { tabela: 1139, fora: [a(1031, 'B0X')], conferidoEm: '2026-12-03T10:40:00Z', naoLidos: 0, anuncios: 1, margem: 5 }
  assert.deepEqual(cartao({ celula: soPulado(), divergencia: divCat }),
    ['Preço do anúncio fora da margem de 5%: anúncio 1031 × Tabela 1139 (-9,5%)'])

  // Filtro Pendências / Excel / Faturamento: a linha sem outro cartão sai.
  const grade = L.cartoesDaGrade({
    contas: [{ id: 'C1', integration_id: 'I1' }],
    produtos: [{ id: 'P1' }, { id: 'P2' }, { id: 'P3' }],
    contaParametros: (acc) => acc,
    celulaDe: (k) => (k === 'P1::C1' ? soPulado()
      : k === 'P2::C1' ? celCat([an('MLB9', 'under_review', 'em_revisao', { outro_ativo: true })], 'em_revisao')
        : celCat([an('MLB9', 'closed', 'encerrado', { estoque_produto: 0 })], 'encerrado')),
    conferidaDe: () => null,
    divergenciaDe: () => null,
  })
  assert.deepEqual([...grade.keys()], ['P3::C1'], 'só a linha com o encerrado fica nas Pendências')
  console.log('pricing conferencia catálogo pulado (M-330) ok')
}

// O (!) (M-31): só os anúncios à venda. Exemplos do pedido (conferidos em 24/11).
{
  const mgCel = L.margemDaResposta({ department: 'celular', margem_pct: 5, geral_ligada: true, por_produto_ligada: true, produtos: {} }, 'celular')
  const celConf = (anuncios) => ({ pricing_account_id: 'C1', pricing_product_id: 'P1', preco_tabela: null, situacao: 'conferida',
    motivo: null, conferido_em: '2026-11-24T12:00:00Z', job_id: 'J1', anuncios })
  const gradeCom = (preco) => () => ({ pricing_account_id: 'C1', pricing_product_id: 'P1', price: preco, source: 'calc', cell_status: 'auto' })
  const tudo = (tabela, anuncios) => {
    const c = celConf(anuncios)
    const divs = L.divergenciasDaConferencia([c], mgCel, gradeCom(tabela))
    const d = divs.get('P1::C1') ?? null
    return { d, cartao: cartao({ conferida: c, divergencia: d }) }
  }
  // A) uranyx wp53 24.128, mini TikTok kit 1, Tabela 1462: à venda a 1462 e o
  // rascunho lido a 1.844,70 → sem (!) e sem cartão.
  const A = tudo(1462, [
    { anuncio: '1735492791114106582', variacao: 'dg023.ra', preco: 1462, preco_promocional: null, ativo: true, motivo: null },
    { anuncio: '1738102761217623766', variacao: 'dg023.ra', preco: 1844.7, preco_promocional: null, ativo: false, motivo: 'rascunho no TikTok' },
  ])
  assert.equal(A.d, null)
  assert.deepEqual(A.cartao, [])
  // B) uranyx F105 12.64.64, barbosa Shopee kit 1, Tabela 1089: dois à venda a
  // 1089 e um excluído na Shopee → sem cartão.
  const B = tudo(1089, [a(1089, '1'), a(1089, '2'),
    { ...a(null, '58255874237'), ativo: false, motivo: 'anúncio excluído na Shopee' }])
  assert.equal(B.d, null)
  assert.deepEqual(B.cartao, [])
  // C) Todos inativos ou excluídos: o cartão continua, sem (!) (mesmo com o
  // preço lido fora da margem).
  const C = tudo(1000, [inativo('X1', 'pausado no TikTok', 1500), { ...a(null, 'X2'), ativo: false, motivo: 'produto excluído no TikTok' }])
  assert.equal(C.d, null)
  assert.deepEqual(C.cartao, [NENHUM_A_VENDA, 'Anúncio X1: pausado no TikTok', 'Anúncio X2: produto excluído no TikTok'])
  // D) À venda fora da margem: o (!) e o cartão continuam; o fora de venda não
  // entra na conta dos anúncios do balão.
  const D = tudo(1600, [a(1743, 'W1'), inativo('W2', 'rascunho no TikTok', 1600), { ...a(null, 'W3'), ativo: true }])
  assert.deepEqual(D.d.fora.map((x) => x.anuncio), ['W1'])
  assert.deepEqual([D.d.anuncios, D.d.naoLidos], [2, 1])
  assert.equal(D.cartao.length, 1)
  assert.match(D.cartao[0], /^Preço do anúncio fora da margem de 5%: anúncio 1743 × Tabela 1600/)
  // À venda: ativo vazio conta; ativo false ou sem preço por exclusão, não.
  assert.equal(L.anuncioAVenda({ ...a(100), ativo: null }), true)
  assert.equal(L.anuncioAVenda({ ...a(100), ativo: false }), false)
  assert.equal(L.anuncioAVenda({ ...a(null), ativo: null, motivo: 'anúncio encerrado — o envio pula' }), false)
  assert.equal(L.anuncioAVenda({ ...a(null), ativo: null, motivo: 'anúncio não encontrado' }), true)
}

// d) O último envio deu erro.
assert.deepEqual(cartao({ celula: { cell_status: 'error', catalogo: null } }), [ERRO_ENVIO])

// e) Fora da margem da linha (exemplo do pedido: dg101.pi Amazon, Tabela 1139 × anúncio 1031).
const div = { tabela: 1139, fora: [a(1031, 'B0X')], conferidoEm: '2026-11-17T12:00:00Z', naoLidos: 0, anuncios: 1, margem: 5 }
assert.deepEqual(cartao({ divergencia: div }),
  ['Preço do anúncio fora da margem de 5%: anúncio 1031 × Tabela 1139 (-9,5%)'])
assert.match(cartao({ divergencia: { ...div, margem: 12.5, fora: [a(1031, 'B0X'), a(1300, 'B0Y')] } })[0],
  /^Preço do anúncio fora da margem de 12,5%: .* \(e mais 1\)$/)

// Vários motivos juntos, na ordem a–e (o balão junta com quebra de linha). O
// inativo ao lado de um à venda não entra (M-31).
assert.deepEqual(cartao({
  celula: { cell_status: 'error', catalogo: null },
  conferida: conf('conferida', [a(1031, 'B0X'), inativo('B0Z')]),
  divergencia: div,
}).map((m) => m.slice(0, 22)), [ERRO_ENVIO.slice(0, 22), 'Preço do anúncio fora '])
assert.deepEqual(cartao({
  celula: { cell_status: 'error', catalogo: null },
  conferida: conf('conferida', [inativo('B0Z')]),
}).map((m) => m.slice(0, 22)), [NENHUM_A_VENDA.slice(0, 22), 'Anúncio B0Z: inativo n', ERRO_ENVIO.slice(0, 22)])
console.log('pricing conferencia cartão ok')

// M-335 (03/12/2026): envio por variação. Na célula com envio_por_variacao
// true, a variação com preco_esperado (inteiro > 0) é comparada com ele; as
// outras, com o preço da célula. Nenhuma fora e alguma projetada à venda com
// preço lido: o "(1) 1175" verde, sem cartão.
{
  const mgCel = L.margemDaResposta({ department: 'celular', margem_pct: 5, geral_ligada: true, por_produto_ligada: true, produtos: {} }, 'celular')
  const celV = (anuncios, extra = {}) => ({ pricing_account_id: 'C1', pricing_product_id: 'P1', preco_tabela: null, situacao: 'conferida',
    motivo: null, conferido_em: '2026-12-03T12:00:00Z', job_id: 'J1', anuncios, envio_por_variacao: true, ...extra })
  const gradeV = (price, extra = {}) => () => ({ pricing_account_id: 'C1', pricing_product_id: 'P1', price, source: 'computed',
    cell_status: 'auto', ...extra })
  const v = (anuncio, variacao, nome, preco, extra = {}) => ({ anuncio, variacao, variacao_nome: nome, preco, preco_promocional: null,
    ativo: true, motivo: null, ...extra })
  const ver = (anuncios, price = 1780, extraCel = {}, extraGrade = {}) => {
    const c = celV(anuncios, extraCel)
    const d = L.divergenciasDaConferencia([c], mgCel, gradeV(price, extraGrade)).get('P1::C1') ?? null
    return { d, cartao: cartao({ conferida: c, divergencia: d }) }
  }
  // T8 da lucas mei (Shopee), Tabela 1780: Preto + Acessorios a 1780, Preto a
  // 1175 (projetado 1177) e o outro anúncio a 1769 → "(1) 1175", sem cartão.
  const T8 = [
    v('58270127108', 'V1', 'Preto + Acessorios', 1780),
    v('58270127108', 'V2', 'Preto', 1175, { preco_esperado: 1177 }),
    v('58270127117', null, null, 1769),
  ]
  const t8 = ver(T8)
  assert.deepEqual(t8.d.fora, [])
  assert.deepEqual(t8.d.verde, { precos: 1, valor: 1175, outros: 0, linhas: ['Preto: anúncio 1175 × projetado 1177'] })
  assert.deepEqual(t8.cartao, [], 'verde não é pendência')
  assert.equal(L.precoProjetado(T8[1]), 1177)
  // A mesma célula sem envio_por_variacao (false, ausente ou "true"): como antes.
  for (const flag of [false, undefined, 'true', null]) {
    const r = ver(T8, 1780, { envio_por_variacao: flag })
    assert.deepEqual(r.d.fora.map((x) => x.anuncio + x.variacao), ['58270127108V2'], String(flag))
    assert.equal(r.d.referencias, undefined)
    assert.equal(r.d.verde, undefined)
    assert.deepEqual(r.cartao, ['Preço do anúncio fora da margem de 5%: anúncio 1175 × Tabela 1780 (-34,0%)'], String(flag))
  }
  // F105 da oliveira: 1190 com o projetado 1092 → "(!) 1190" e o cartão.
  const f105 = ver([v('F105', 'B1', 'Branco', 1190, { preco_esperado: 1092 })], 1189)
  assert.deepEqual(f105.d.fora.map((x) => x.preco), [1190])
  assert.deepEqual(f105.d.referencias, [{ tipo: 'projetado', projetado: 1092, sem_projecao: null }])
  assert.equal(f105.d.verde, undefined)
  assert.deepEqual(f105.cartao, ['Preço do anúncio fora da margem de 5%: anúncio 1190 × projetado 1092 (+9,0%)'])
  assert.match(titulo(f105.d), /^Anúncio F105 \(variação B1\): R\$ 1190, \+9,0% do projetado 1092$/m)
  // preco_esperado ausente, null, 0, texto ou com casas: o preço da célula, como hoje.
  for (const esperado of [undefined, null, 0, '1177', 1177.5, -1]) {
    const an = v('A1', 'V1', 'Preto', 1175, esperado === undefined ? {} : { preco_esperado: esperado })
    assert.equal(L.precoProjetado(an), null, String(esperado))
    const r = ver([an])
    assert.deepEqual(r.d.referencias, [{ tipo: 'celula', projetado: null, sem_projecao: null }], String(esperado))
    assert.deepEqual(r.cartao, ['Preço do anúncio fora da margem de 5%: anúncio 1175 × Tabela 1780 (-34,0%)'], String(esperado))
    assert.match(titulo(r.d), /: R\$ 1175, -34,0% da Tabela$/m)
  }
  // 5% exato do projetado: verde; um real a mais: (!).
  assert.equal(ver([v('A1', 'V1', 'Preto', 1050, { preco_esperado: 1000 })]).d.verde.valor, 1050)
  assert.deepEqual(ver([v('A1', 'V1', 'Preto', 1051, { preco_esperado: 1000 })]).cartao,
    ['Preço do anúncio fora da margem de 5%: anúncio 1051 × projetado 1000 (+5,1%)'])
  // Projetada fora da venda: não conta (nem fora, nem verde).
  assert.equal(ver([v('A1', 'V1', 'Preto', 900, { preco_esperado: 1177, ativo: false })]).d, null)
  assert.equal(ver([v('A1', 'V1', 'Preto', null, { preco_esperado: 1177, ativo: null, motivo: 'anúncio excluído na Shopee' })]).d, null)
  // Projetada sem preço lido: sem verde (as outras à venda continuam valendo).
  assert.equal(ver([v('A1', 'V1', 'Preto', null, { preco_esperado: 1177 })]).d, null)
  assert.equal(ver([v('A1', 'V1', 'Preto', null, { preco_esperado: 1177 }), v('A2', null, null, 1780)]).d, null)
  // Preço manual (source não é 'computed'): a projetada vira "Sem preço projetado" e vai contra a célula.
  const manual = ver([v('A1', 'V1', 'Preto', 1175, { preco_esperado: 1177 })], 1780, {}, { source: 'override', cell_status: 'manual' })
  assert.deepEqual(manual.d.referencias, [{ tipo: 'celula', projetado: null, sem_projecao: 'Sem preço projetado' }])
  assert.deepEqual(manual.cartao, ['Preço do anúncio fora da margem de 5%: anúncio 1175 × Tabela 1780 (-34,0%) (Sem preço projetado)'])
  assert.match(titulo(manual.d), /: R\$ 1175, -34,0% da Tabela \(Sem preço projetado\)$/m)
  // has_override e cell_status não contam (só o source).
  assert.equal(ver([v('A1', 'V1', 'Preto', 1175, { preco_esperado: 1177 })], 1780, {}, { has_override: true, cell_status: 'manual' }).d.verde.valor, 1175)
  // Célula sem preço: nada a comparar (como hoje).
  assert.equal(ver([v('A1', 'V1', 'Preto', 1175, { preco_esperado: 1177 })], null).d, null)
  // sem_projecao do servidor: comparada com a célula; o porquê no fim do cartão e do balão.
  const semProj = ver([v('A1', 'V1', 'Preto', 1500, { sem_projecao: 'kit sem custo' })], 1000)
  assert.deepEqual(semProj.cartao, ['Preço do anúncio fora da margem de 5%: anúncio 1500 × Tabela 1000 (+50,0%) (kit sem custo)'])
  assert.match(titulo(semProj.d), /: R\$ 1500, \+50,0% da Tabela \(kit sem custo\)$/m)
  // "(2)": dois preços projetados; " +1": outro preço no anúncio.
  const dois = ver([v('A1', 'V1', 'Preto', 1175, { preco_esperado: 1177 }), v('A1', 'V2', 'Azul', 1299, { preco_esperado: 1300 })])
  assert.deepEqual([dois.d.verde.precos, dois.d.verde.valor, dois.d.verde.outros], [2, 1175, 1])
  assert.deepEqual(dois.d.verde.linhas, ['Preto: anúncio 1175 × projetado 1177', 'Azul: anúncio 1299 × projetado 1300'])
  const mais1 = ver([v('A1', 'V1', 'Preto', 1175, { preco_esperado: 1177 }), v('A2', null, '', 1180.4, { preco_esperado: 1177 })])
  assert.deepEqual([mais1.d.verde.precos, mais1.d.verde.valor, mais1.d.verde.outros], [1, 1175, 1])
  assert.equal(mais1.d.verde.linhas[1], 'anúncio A2: anúncio 1180 × projetado 1177')
  const igual = ver([v('A1', 'V1', 'Preto', 1175, { preco_esperado: 1177 }), v('A2', 'V9', null, 1175.2, { preco_esperado: 1177 })])
  assert.deepEqual([igual.d.verde.precos, igual.d.verde.outros], [1, 0])
  assert.equal(igual.d.verde.linhas[1], 'variação V9: anúncio 1175 × projetado 1177')
  // Um fora e um projetado na margem: o (!) só com o de fora, sem verde.
  const misto = ver([v('A1', 'V1', 'Preto', 1175, { preco_esperado: 1177 }), v('A2', null, null, 1943)])
  assert.deepEqual(misto.d.fora.map((x) => x.preco), [1943])
  assert.equal(misto.d.verde, undefined)
  // Verde com outro motivo: o motivo de preço sai, os outros ficam.
  assert.deepEqual(cartao({ celula: { cell_status: 'error', catalogo: null }, conferida: celV(T8), divergencia: t8.d }), [ERRO_ENVIO])
  // Margem desligada: nada (como hoje).
  assert.equal(L.divergenciasDaConferencia([celV(T8)], { ...mgCel, geral_ligada: false }, gradeV(1780)).size, 0)
  // Filtro Pendências / Excel / Faturamento: a célula verde não está no mapa dos cartões.
  const grade = L.cartoesDaGrade({
    contas: [{ id: 'C1', integration_id: 'I1' }],
    produtos: [{ id: 'P1' }, { id: 'P2' }],
    contaParametros: (acc) => acc,
    celulaDe: () => auto,
    conferidaDe: () => null,
    divergenciaDe: (k) => (k === 'P1::C1' ? t8.d : f105.d),
  })
  assert.deepEqual([...grade.keys()], ['P2::C1'], 'só a do (!) fica nas Pendências')
  console.log('pricing conferencia envio por variação (M-335) ok')
}

// M-335: a pergunta do envio — uma linha por variação da célula.
{
  const { variacoesDaPergunta } = L
  const celV = (anuncios, extra = {}) => ({ pricing_account_id: 'C1', pricing_product_id: 'P1', preco_tabela: null, situacao: 'conferida',
    motivo: null, conferido_em: '2026-12-03T12:00:00Z', job_id: 'J1', anuncios, envio_por_variacao: true, ...extra })
  const calc = { price: '1780.00', source: 'computed' }
  const v = (anuncio, variacao, nome, preco, extra = {}) => ({ anuncio, variacao, variacao_nome: nome, preco, preco_promocional: null,
    ativo: true, motivo: null, ...extra })
  const T8 = [
    v('58270127108', 'V1', 'Preto + Acessorios', 1780),
    v('58270127108', 'V2', 'Preto', 1175, { preco_esperado: 1177, kit: 1 }),
    v('58270127117', null, null, 1769),
  ]
  // Dois anúncios, 3 variações: os do preço da célula (A–Z), depois o projetado.
  assert.deepEqual(variacoesDaPergunta(celV(T8), calc, '1780', false), {
    linhas: [
      { nome: 'anúncio 58270127117', dica: 'anúncio 58270127117 · anúncio 58270127117', preco: '1780' },
      { nome: 'Preto + Acessorios', dica: 'Preto + Acessorios · anúncio 58270127108', preco: '1780' },
      { nome: 'Preto — projetado', dica: 'Preto — projetado · anúncio 58270127108', preco: '1177' },
    ],
    variacoes: 3,
    anuncios: 2,
  })
  // Administrador: o kit no nome.
  assert.equal(variacoesDaPergunta(celV(T8), calc, '1780', true).linhas[2].nome, 'Preto (kit 1) — projetado')
  assert.equal(variacoesDaPergunta(celV([v('A', 'V', 'Azul', 1, { preco_esperado: 2, kit: 'kit 2' })]), calc, '1780', true).linhas[0].nome,
    'Azul (kit 2) — projetado')
  // Um anúncio (dois dg101.pi): 1780 e 1177.
  const dg = variacoesDaPergunta(celV([v('B0X', 'dg101.pi', null, 1780), v('B0X', 'dg101.pi', null, 1100, { preco_esperado: 1177 })]),
    calc, '1780', false)
  assert.deepEqual(dg.linhas.map((l) => [l.nome, l.preco]), [['variação dg101.pi', '1780'], ['variação dg101.pi — projetado', '1177']])
  assert.deepEqual([dg.variacoes, dg.anuncios], [2, 1])
  // Dois anúncios dg101.pi.
  const dg2 = variacoesDaPergunta(celV([v('B0X', 'dg101.pi', null, 1780), v('B0Y', 'dg101.pi', null, 1100, { preco_esperado: 1177 })]),
    calc, '1780', false)
  assert.deepEqual([dg2.variacoes, dg2.anuncios], [2, 2])
  // Ordem: célula, projetadas, sem_projecao ("—"); cada grupo em A–Z; à venda ou não.
  const ordem = variacoesDaPergunta(celV([
    v('A', 'V1', 'zebra', 1, { sem_projecao: 'kit sem custo' }),
    v('A', 'V2', 'Verde', 1, { preco_esperado: 1300 }),
    v('A', 'V3', 'branco', 1),
    v('A', 'V4', 'Amarelo', 1, { preco_esperado: 1200, ativo: false, motivo: 'pausado no TikTok' }),
    v('A', 'V5', 'Cinza', 1),
  ]), calc, '1780', false)
  assert.deepEqual(ordem.linhas.map((l) => [l.nome, l.preco]), [
    ['branco', '1780'], ['Cinza', '1780'], ['Amarelo — projetado', '1200'], ['Verde — projetado', '1300'], ['zebra', '—'],
  ])
  assert.equal(ordem.linhas[2].dica, 'Amarelo — projetado · anúncio A · pausado no TikTok')
  assert.equal(ordem.linhas[4].dica, 'zebra · anúncio A · kit sem custo')
  // Só sem_projecao (nenhuma projetada): a pergunta nova também.
  assert.deepEqual(variacoesDaPergunta(celV([v('A', 'V1', 'Preto', 1, { sem_projecao: 'kit sem custo' }), v('A', 'V2', 'Azul', 1)]),
    calc, '1780', false).linhas.map((l) => l.preco), ['1780', '—'])
  // Preço manual: a projetada vira "Sem preço projetado" ("—").
  const manual = variacoesDaPergunta(celV(T8), { price: '1780.00', source: 'override' }, '1780', false)
  assert.deepEqual(manual.linhas[2], { nome: 'Preto', dica: 'Preto · anúncio 58270127108 · Sem preço projetado', preco: '—' })
  // Sem projetada nem sem_projecao, ou sem envio_por_variacao: a pergunta de antes (null).
  assert.equal(variacoesDaPergunta(celV([v('A', 'V1', 'Preto', 1)]), calc, '1780', false), null)
  for (const flag of [false, undefined, 'true']) assert.equal(variacoesDaPergunta(celV(T8, { envio_por_variacao: flag }), calc, '1780', false), null)
  assert.equal(variacoesDaPergunta(null, calc, '1780', false), null)
  assert.equal(variacoesDaPergunta(celV([]), calc, '1780', false), null)
  console.log('pricing conferencia pergunta por variação (M-335) ok')
}

// O template: o cartão (espaço sempre reservado, à direita do número desde a
// M-198; o aviãozinho saiu na M-197) e o (!) continuam; o "?", o disquete, o
// ⊘, NA/SV e o cadeado saíram.
const tpl = descriptor.template.content
const iCelula = tpl.indexOf('<!-- Account cells')
assert.ok(iCelula > 0, 'célula de preço no template')
const celulaTpl = tpl.slice(iCelula, tpl.indexOf('</tbody>', iCelula))
assert.ok(celulaTpl.includes('data-cartao'), 'cartão na célula')
assert.ok(celulaTpl.indexOf('{{ liveCellLabel(prod, acc) }}') < celulaTpl.indexOf('data-cartao'), 'cartão à direita do número')
assert.ok(!celulaTpl.includes("'Push esta célula'") && !celulaTpl.includes('<Send'), 'o aviãozinho saiu (M-197)')
assert.match(celulaTpl, /<span v-else class="invisible block h-\[10px\] w-\[7px\]"/, 'espaço do cartão reservado')
assert.match(celulaTpl, /data-divergencia="1"/)
for (const fora of ['data-nao-conferida', 'Editar override', 'Desabilitar', "'NA'", "'SV'", '<Lock', 'cellTone']) {
  assert.ok(!celulaTpl.includes(fora), `${fora} saiu da célula`)
}
console.log('pricing conferencia template ok')

// ---------- M-15 (18/11/2026): clicar no cartão confere só aquela célula
{
  const celC = (p, acc, preco) => ({
    pricing_product_id: p, pricing_account_id: acc, preco_tabela: 100, situacao: 'conferida',
    motivo: null, conferido_em: '2026-11-18T12:00:00Z', anuncios: [a(preco)], job_id: null,
  })
  const precos = (lista) => lista.map((c) => [c.pricing_product_id, c.anuncios[0].preco])

  // Troca (ou tira) só a célula pedida, sem mexer na lista de entrada.
  const trocarCelula = new Function(`${pegar('trocarCelula')}\nreturn trocarCelula`)()
  const lista = [celC('P1', 'C1', 100), celC('P2', 'C1', 100)]
  assert.deepEqual(precos(trocarCelula(lista, 'P1::C1', celC('P1', 'C1', 130))), [['P2', 100], ['P1', 130]])
  assert.deepEqual(precos(trocarCelula(lista, 'P1::C1', null)), [['P2', 100]])
  assert.equal(lista.length, 2)

  // Leitura inteira que saiu antes do resultado da célula não volta a célula
  // para o dado mais antigo; a que saiu depois vale como veio do servidor.
  const recentes = new Map([
    ['P1::C1', { seq: 3, celula: celC('P1', 'C1', 130) }],
    ['P2::C1', { seq: 1, celula: null }],
  ])
  const comCelulasRecentes = new Function('trocarCelula', 'celulasRecentes',
    `${pegar('comCelulasRecentes')}\nreturn comCelulasRecentes`)(trocarCelula, recentes)
  assert.deepEqual(precos(comCelulasRecentes([celC('P1', 'C1', 100), celC('P2', 'C1', 100)], 2)),
    [['P2', 100], ['P1', 130]])
  assert.deepEqual([...recentes.keys()], ['P1::C1'])
  assert.deepEqual(precos(comCelulasRecentes([celC('P1', 'C1', 150)], 3)), [['P1', 150]])
  assert.equal(recentes.size, 0)

  // O balão: o motivo e, embaixo, o convite; o erro da leitura aparece também.
  const tituloDoCartao = new Function(`${pegar('tituloDoCartao')}\nreturn tituloDoCartao`)()
  assert.equal(tituloDoCartao('Sem anúncio vinculado nesta conta', true, null),
    'Sem anúncio vinculado nesta conta\nClique para conferir só esta célula')
  assert.equal(tituloDoCartao(SEM_INTEGRACAO, false, null), SEM_INTEGRACAO)
  assert.equal(tituloDoCartao('M', true, 'recusou (403)'),
    'M\nA conferência desta célula falhou: recusou (403)\nClique para conferir só esta célula')

  // Quem pode conferir e conta com integração: clicável. Sem permissão, conta
  // sem integração (ou catálogo de conta de kit sem integração): só o motivo.
  const conferivel = ({ pode = true, integ = 'I1', catalogo = null } = {}) => new Function(
    'conferencia', 'contaParametros', 'cellOf', 'tipoSemAnuncio',
    [pegar('celulaConferivel'), 'return celulaConferivel'].join('\n'),
  )({ value: { pode_conferir: pode } }, () => ({ integration_id: integ }), () => ({ cell_status: 'auto', catalogo }),
    L.tipoSemAnuncio)('P1', { id: 'C1' })
  assert.equal(conferivel(), true)
  assert.equal(conferivel({ pode: false }), false)
  assert.equal(conferivel({ integ: null }), false)
  assert.equal(conferivel({ catalogo: catSemInteg.catalogo }), false)
  assert.equal(conferivel({ catalogo: catSemAnuncio.catalogo }), true)

  // O clique, com a API simulada.
  const corpoClique = [
    pegarConst('ERROS_CELULA'),
    ...['textoErroCelula', 'trocarCelula', 'trocarErroDaCelula', 'conferirCelula'].map(pegar),
    'return conferirCelula',
  ].join('\n')
  const montarClique = (respostas, { podeLer = true } = {}) => {
    const env = {
      celulasConferindo: { value: new Set() },
      errosDaCelula: { value: {} },
      department: { value: 'celular' },
      desmontado: false,
      seqCelula: 0,
      celulasRecentes: new Map(),
      conferencia: { value: { celulas: [celC('P1', 'C1', 100), celC('P2', 'C1', 100)], pode_conferir: true } },
      celulaConferivel: () => podeLer,
      // 03/12/2026: o contador de saída do clique e de chegada da grade (a
      // resposta não tira marca da grade que chegou depois do clique sair).
      ordemDosPedidos: { ultimo: 0, grade: 0 },
      // 19/11 e 23/11/2026: as marcas que o servidor diz que não valem.
      tirarSemVinculoDaGrade: (p, acc) => tirados.push(['no_link', p, acc]),
      tirarErroDeEnvioDaGrade: (p, acc) => tirados.push(['error', p, acc]),
      // Terceira revisão: resposta descartada (grade chegou no meio) relê a
      // conferência uma vez.
      carregarConferencia: (relendo) => { relidas.push(relendo) },
      api: async (url, opcoes) => {
        chamadas.push([url, opcoes.method, opcoes.body])
        const r = respostas.shift()
        if (r instanceof Error) throw r
        return typeof r === 'function' ? r() : r
      },
    }
    const chamadas = []
    const tirados = []
    const relidas = []
    const nomes = Object.keys(env)
    const clicar = new Function(...nomes, corpoClique)(...nomes.map((n) => env[n]))
    return { clicar, env, chamadas, tirados, relidas }
  }
  const conta = { id: 'C1' }

  ;(async () => {
    // Dois cliques seguidos: uma leitura só; o indicador fica enquanto lê.
    let soltar
    const m = montarClique([() => new Promise((ok) => { soltar = ok })])
    const primeiro = m.clicar('P1', conta)
    assert.ok(m.env.celulasConferindo.value.has('P1::C1'))
    await m.clicar('P1', conta)
    assert.deepEqual(m.chamadas, [['/api/pricing/conferencia/celula', 'POST', { pricing_account_id: 'C1', pricing_product_id: 'P1' }]])
    soltar({ celula: celC('P1', 'C1', 130), erro: null })
    await primeiro
    assert.equal(m.env.celulasConferindo.value.size, 0)
    // Só a célula muda, sem reler a conferência inteira.
    assert.deepEqual(precos(m.env.conferencia.value.celulas), [['P2', 100], ['P1', 130]])
    assert.equal(m.env.celulasRecentes.get('P1::C1').seq, 1)

    // A leitura falhou: a célula fica como estava e o erro vai para o balão;
    // o próximo clique limpa o erro. Célula que não manda mais preço sai.
    const n = montarClique([{ celula: null, erro: 'recusou (403)' }, { celula: null, erro: null }])
    await n.clicar('P1', conta)
    assert.deepEqual(precos(n.env.conferencia.value.celulas), [['P1', 100], ['P2', 100]])
    assert.deepEqual(n.env.errosDaCelula.value, { 'P1::C1': 'recusou (403)' })
    assert.equal(n.env.celulasRecentes.size, 0)
    await n.clicar('P1', conta)
    assert.deepEqual(n.env.errosDaCelula.value, {})
    assert.deepEqual(precos(n.env.conferencia.value.celulas), [['P2', 100]])

    // Recusa do servidor: o código vira texto de gente.
    const o = montarClique([Object.assign(new Error('409'), { data: { detail: { code: 'so_no_servidor' } } })])
    await o.clicar('P2', conta)
    assert.deepEqual(o.env.errosDaCelula.value, { 'P2::C1': 'a conferência só roda no servidor' })
    assert.equal(o.env.celulasConferindo.value.size, 0)

    // Sem permissão ou conta sem integração: o clique não lê nada.
    const q = montarClique([], { podeLer: false })
    await q.clicar('P1', conta)
    assert.deepEqual([q.chamadas, q.env.celulasConferindo.value.size], [[], 0])

    // 23/11/2026: o servidor diz que o erro de envio não vale (o preço lido
    // confere): sai da grade aberta. Sem o campo (ou false), fica.
    const e = montarClique([
      { celula: celC('P1', 'C1', 100), erro: null, sem_erro_de_envio: true },
      { celula: celC('P2', 'C1', 100), erro: null, sem_erro_de_envio: false },
      { celula: null, erro: 'recusou (403)', tem_vinculo: true },
    ])
    await e.clicar('P1', conta)
    await e.clicar('P2', conta)
    await e.clicar('P2', conta)
    assert.deepEqual(e.tirados, [['error', 'P1', 'C1'], ['no_link', 'P2', 'C1']])

    // 03/12/2026: a grade foi recarregada enquanto a célula era lida (ex.: o
    // envio em lote que falhou terminou e recarregou): ela já veio do banco
    // mais novo, e a resposta não tira dela a marca.
    const g = montarClique([() => {
      g.env.ordemDosPedidos.grade = ++g.env.ordemDosPedidos.ultimo
      return { celula: celC('P1', 'C1', 100), erro: null, sem_erro_de_envio: true, tem_vinculo: true }
    }])
    await g.clicar('P1', conta)
    assert.deepEqual(g.tirados, [])
    assert.deepEqual(g.relidas, [true], 'relê a conferência uma vez')
    assert.deepEqual(precos(g.env.conferencia.value.celulas), [['P2', 100], ['P1', 100]])
    // Terceira revisão: a grade que CHEGA no meio, mesmo pedida antes do
    // clique, pode ter lido o banco depois da resposta (o servidor atende os
    // dois juntos) — a resposta também não mexe nela. A grade que já tinha
    // chegado antes do clique sair, sim.
    const h = montarClique([() => {
      h.env.ordemDosPedidos.grade = ++h.env.ordemDosPedidos.ultimo
      return { celula: celC('P1', 'C1', 100), erro: null, sem_erro_de_envio: true, tem_vinculo: true }
    }])
    await h.clicar('P1', conta)
    assert.deepEqual(h.tirados, [])
    assert.deepEqual(h.relidas, [true])
    const k = montarClique([{ celula: celC('P1', 'C1', 100), erro: null, sem_erro_de_envio: true, tem_vinculo: true }])
    k.env.ordemDosPedidos.grade = ++k.env.ordemDosPedidos.ultimo
    await k.clicar('P1', conta)
    assert.deepEqual(k.tirados, [['no_link', 'P1', 'C1'], ['error', 'P1', 'C1']])
    assert.deepEqual(k.relidas, [])
    // Descartada sem nada a tirar (o servidor disse que as marcas valem): não relê.
    const q2 = montarClique([() => {
      q2.env.ordemDosPedidos.grade = ++q2.env.ordemDosPedidos.ultimo
      return { celula: celC('P1', 'C1', 100), erro: null, sem_erro_de_envio: false, tem_vinculo: false }
    }])
    await q2.clicar('P1', conta)
    assert.deepEqual([q2.tirados, q2.relidas], [[], []])
    console.log('pricing conferencia célula ok')
  })().catch((e) => { console.error(e); process.exit(1) })

  // O template: o indicador no lugar do cartão; o cartão clicável só para
  // quem pode conferir a célula; o outro só mostra o motivo.
  assert.ok(celulaTpl.indexOf('data-cartao-conferindo') < celulaTpl.indexOf('data-cartao-clicavel'))
  assert.match(celulaTpl, /v-if="conferindoCelula\(prod\.id, acc\.id\)"/)
  assert.match(celulaTpl, /v-else-if="cartaoDe\(prod\.id, acc\.id\) && celulaConferivel\(prod\.id, acc\)"/)
  assert.match(celulaTpl, /@click\.stop="conferirCelula\(prod\.id, acc\)"/)
  assert.match(celulaTpl, /cursor-pointer/)
  assert.match(celulaTpl, /cursor-help/)
}

// ---------- 23/11/2026: "o último envio de preço deu erro" vencido
// A conferência tira o `error` quando lê o preço igual ao da Tabela; a grade
// aberta acompanha (como o "sem anúncio vinculado" de 19/11), sem relê-la.
{
  const celG = (p, acc, st) => ({ pricing_product_id: p, pricing_account_id: acc, cell_status: st })
  const cells = [celG('P1', 'C1', 'error'), celG('P2', 'C1', 'error'), celG('P3', 'C1', 'no_link'), celG('P4', 'C1', 'NA')]
  const cellOf = (p, acc) => cells.find((c) => c.pricing_product_id === p && c.pricing_account_id === acc)
  const f = new Function('grid', 'gridDepartamento', 'cellOf', [
    ...['tirarErroDeEnvioDaGrade', 'aplicarErroDeEnvio'].map(pegar),
    'return { tirarErroDeEnvioDaGrade, aplicarErroDeEnvio }',
  ].join('\n'))({ value: { cells } }, { value: 'celular' }, cellOf)
  const estados = () => cells.map((c) => c.cell_status)
  // Sem a lista (GET sem células) ou grade de outro departamento: nada muda.
  f.aplicarErroDeEnvio(null, 'celular')
  f.aplicarErroDeEnvio([], 'mala')
  assert.deepEqual(estados(), ['error', 'error', 'no_link', 'NA'])
  // A lista diz onde o erro ainda vale: P1 fica, P2 sai; os outros estados
  // não são tocados.
  f.aplicarErroDeEnvio([{ pricing_product_id: 'P1', pricing_account_id: 'C1' }], 'celular')
  assert.deepEqual(estados(), ['error', 'auto', 'no_link', 'NA'])
  // O clique: só a marca de erro vira auto.
  f.tirarErroDeEnvioDaGrade('P1', 'C1')
  f.tirarErroDeEnvioDaGrade('P3', 'C1')
  f.tirarErroDeEnvioDaGrade('P4', 'C1')
  assert.deepEqual(estados(), ['auto', 'auto', 'no_link', 'NA'])
  // A leitura da conferência aplica a lista do servidor — só na grade que já
  // tinha CHEGADO antes do pedido da conferência sair.
  assert.match(descriptor.scriptSetup.content, /aplicarErroDeEnvio\(r\.erro_de_envio, dep\)/)
  const setupG = descriptor.scriptSetup.content
  const corpoDe = (nome) => setupG.slice(setupG.indexOf(`async function ${nome}(`), setupG.indexOf('\n}\n', setupG.indexOf(`async function ${nome}(`)))
  const antes = (txt, a, b) => {
    const [i, j] = [txt.indexOf(a), txt.indexOf(b)]
    assert.ok(i >= 0 && j >= 0 && i < j, `${a} antes de ${b}`)
  }
  const doLoadGrid = corpoDe('loadGrid')
  antes(doLoadGrid, 'await api<GridResponse>', 'ordemDosPedidos.grade = ++ordemDosPedidos.ultimo')
  antes(doLoadGrid, 'if (seq !== seqGrid) return', 'ordemDosPedidos.grade = ++ordemDosPedidos.ultimo')
  assert.ok(!doLoadGrid.includes('const ordem'), 'a grade conta na chegada, não na saída')
  const conf = corpoDe('carregarConferencia')
  antes(conf, 'const ordem = ++ordemDosPedidos.ultimo', 'await api<ConferenciaResposta>')
  assert.match(conf, /if \(ordemDosPedidos\.grade < ordem\) \{\s*aplicarSemVinculo\(r\.sem_vinculo, dep\)\s*aplicarErroDeEnvio\(r\.erro_de_envio, dep\)/)
  assert.ok(!setupG.includes('gradeTrocada'))
  // Lista descartada (grade chegou no meio): relê UMA vez, depois de agendar.
  assert.match(conf, /\} else \{\s*descartada = true\s*\}/)
  antes(conf, 'agendarConferencia()', 'if (descartada && !relendoMarcas) void carregarConferencia(true)')
  assert.match(setupG, /async function carregarConferencia\(relendoMarcas = false\)/)
  // As Pendências do Faturamento (M-22) contam igual: o erro vencido sai.
  const contas = [{ id: 'C1', canal: 'kit', conta_base_id: null, integration_id: 'I1' }]
  const grade = { accounts: contas, products: [{ id: 'P1' }, { id: 'P2' }], cells: [
    { pricing_product_id: 'P1', pricing_account_id: 'C1', price: 100, source: 'calc', cell_status: 'error' },
    { pricing_product_id: 'P2', pricing_account_id: 'C1', price: 100, source: 'calc', cell_status: 'error' },
  ] }
  const lista = [{ pricing_product_id: 'P1', pricing_account_id: 'C1' }]
  assert.deepEqual([...L.cartoesPorConta(grade, { celulas: [], margem: {}, erro_de_envio: lista }, 'celular')], [['C1', 1]])
  assert.deepEqual([...L.cartoesPorConta(grade, { celulas: [], margem: {} }, 'celular')], [['C1', 2]])
  assert.equal(grade.cells[1].cell_status, 'error')
  console.log('pricing conferencia erro de envio vencido ok')
}
