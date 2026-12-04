// Run from apps/web: node tests/conferencia-lib.cjs
//
// Conferência (06/10/2026; ML e Amazon desde 07/10/2026): as regras de lib/conferencia.ts — formato
// pt-BR do dinheiro, do inteiro e do percentual, e a variação "▲ 12,3%" /
// "▼ 0,8 p.p." / "novo" / "=" / "—" com a cor pelo que é bom em cada métrica.
// São as MESMAS regras do servidor (Excel, CSV, MD, HTML, Threema; contrato §5):
// se este teste mudar, o do servidor muda junto.
// Só dados FALSOS aqui; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const arquivo = path.join(__dirname, '..', 'lib', 'conferencia.ts')
const fonte = fs.readFileSync(arquivo, 'utf8')
const js = ts.transpileModule(fonte, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const L = {}
new Function('exports', 'require', js)(L, () => { throw new Error('lib/conferencia.ts não pode importar nada') })

// ---------------------------------------------------------------- higiene
// lib/ não é varrido pelo Tailwind: classe escrita aqui sairia sem CSS.
assert.ok(!/['"`][^'"`]*\b(text|bg|border)-(emerald|red|amber|muted)/.test(fonte), 'nenhuma classe do Tailwind na lib')
assert.ok(!/^import /m.test(fonte), 'lib sem import (o teste roda ela solta)')

// ---------------------------------------------------------------- métricas (ordem e regra do contrato §5)
assert.deepEqual(
  L.METRICAS.map((m) => [m.chave, m.rotulo, m.tipo, m.bom]),
  [
    ['vendas_afiliados', 'Vendas afiliados', 'dinheiro', 'sobe'],
    ['vendas_ads', 'Vendas Ads', 'dinheiro', 'sobe'],
    ['saldo_ads', 'Saldo Ads', 'dinheiro', 'neutro'],
    ['impressoes', 'Impressões', 'inteiro', 'sobe'],
    ['invest_afiliados', 'Invest. afiliados', 'dinheiro', 'neutro'],
    ['invest_ads', 'Invest. Ads', 'dinheiro', 'neutro'],
    ['pct', '% s/ vendas', 'percentual', 'desce'],
    ['vendas', 'Vendas', 'dinheiro', 'sobe'],
    // 07/10/2026: cliques, pedidos e conversão — no fim, a ordem antiga não muda.
    ['cliques_afiliados', 'Cliques afiliados', 'inteiro', 'neutro'],
    ['pedidos_afiliados', 'Pedidos afiliados', 'inteiro', 'sobe'],
    ['conversao_afiliados', 'Conversão afiliados', 'percentual', 'sobe'],
    ['cliques_ads', 'Cliques Ads', 'inteiro', 'neutro'],
    ['pedidos_ads', 'Pedidos Ads', 'inteiro', 'sobe'],
    ['conversao_ads', 'Conversão Ads', 'percentual', 'sobe'],
  ],
)

// ---------------------------------------------------------------- formatos
assert.equal(L.dinheiro(1234.56), 'R$ 1.234,56', 'dinheiro pt-BR com espaço comum')
assert.equal(L.dinheiro(1234567.891), 'R$ 1.234.567,89')
assert.equal(L.dinheiro(0), 'R$ 0,00', 'zero medido aparece')
assert.equal(L.dinheiro(0.005), 'R$ 0,01')
assert.equal(L.dinheiro(-12), '-R$ 12,00')
assert.equal(L.dinheiro(null), '—', 'sem dados vira travessão')
assert.equal(L.dinheiro(undefined), '—')
assert.equal(L.dinheiro(Number.NaN), '—')
assert.equal(L.inteiro(72388), '72.388')
assert.equal(L.inteiro(0), '0')
assert.equal(L.inteiro(1234.6), '1.235')
assert.equal(L.inteiro(null), '—')
assert.equal(L.percentual(8.2), '8,2%')
assert.equal(L.percentual(8.24), '8,2%')
assert.equal(L.percentual(0), '0,0%')
assert.equal(L.percentual(1234.5), '1.234,5%')
assert.equal(L.percentual(null), '—')
// Arredondamento IGUAL ao do servidor (calculo.meio_para_cima): sobre o
// número como se escreve, meio pra longe do zero — como o Excel mostra a
// célula. Pelo binário exato com empate pro par (o format do Python) daria
// "6,3%" pro 6,35 e "6,2%" pro 6,25, e a tela discordaria da planilha.
assert.equal(L.percentual(6.35), '6,4%', '6,35 escrito → 6,4 (o binário 6.3499… não manda)')
assert.equal(L.percentual(6.25), '6,3%', 'meio vai pra longe do zero')
assert.equal(L.percentual(8.75), '8,8%')
assert.equal(L.percentual(0.25), '0,3%')
assert.equal(L.percentual(2.675), '2,7%')
assert.equal(L.percentual(9.96), '10,0%', '"vai um" passa pro inteiro')
assert.equal(L.percentual(999.95), '1.000,0%', '"vai um" cria um dígito novo')
assert.equal(L.percentual(-0.04), '-0,0%', 'sinal mesmo arredondando pra zero (igual ao Python)')
assert.equal(L.dinheiro(0.125), 'R$ 0,13', 'meio centavo sobe')
assert.equal(L.dinheiro(2.675), 'R$ 2,68', '2,675 escrito → 2,68')
assert.equal(L.dinheiro(1.005), 'R$ 1,01')
assert.equal(L.dinheiro(999999.995), 'R$ 1.000.000,00')
assert.equal(L.dinheiro(-0.001), '-R$ 0,00', 'mesmo sinal do servidor')
assert.equal(L.inteiro(2.5), '2', 'sem casas o meio vai pro par, como o round() do Python: 2,5 → 2')
assert.equal(L.inteiro(3.5), '4')
assert.equal(L.inteiro(-0.4), '0', 'sem "-0"')
assert.equal(L.inteiro(-1234.6), '-1.235')
assert.equal(L.fmtValor(1500, 'dinheiro'), 'R$ 1.500,00')
assert.equal(L.fmtValor(1500, 'inteiro'), '1.500')
assert.equal(L.fmtValor(3.14159, 'percentual'), '3,1%')
// Planilha do Resumo (07/10/2026): % com 2 casas ("7,50%"); o resto igual.
assert.equal(L.percentual(7.5, 2), '7,50%')
assert.equal(L.percentual(null, 2), '—')
assert.equal(L.fmtPlanilha(7.5, 'percentual'), '7,50%')
assert.equal(L.fmtPlanilha(0, 'percentual'), '0,00%', 'zero medido aparece')
assert.equal(L.fmtPlanilha(1234.5, 'dinheiro'), 'R$ 1.234,50')
assert.equal(L.fmtPlanilha(72388, 'inteiro'), '72.388')
assert.equal(L.fmtPlanilha(null, 'percentual'), '—')
assert.equal(L.fmtPlanilha(undefined, 'dinheiro'), '—')

// ---------------------------------------------------------------- empates: os MESMOS do servidor
// tests/conferencia-arredondamento.json também é conferido por
// apps/api/tests/test_conferencia_shopee_calculo.py: um lado mudou a regra, o
// outro quebra.
{
  const casos = JSON.parse(fs.readFileSync(path.join(__dirname, 'conferencia-arredondamento.json'), 'utf8'))
  assert.ok(casos.formatos.length > 20 && casos.variacoes.length > 5)
  for (const [v, tipo, texto] of casos.formatos) assert.equal(L.fmtValor(v, tipo), texto, `${v} (${tipo})`)
  for (const [atual, anterior, tipo, bom, chave, texto, cor] of casos.variacoes) {
    const r = L.variacao(atual, anterior, tipo, bom, chave ?? undefined)
    assert.deepEqual([r.texto, r.cor], [texto, cor], `${atual} vs ${anterior} (${tipo})`)
  }
  // Variação da planilha: p.p. com 2 casas (no servidor, variacao(..., casas=2)).
  assert.equal(L.CASAS_PLANILHA, 2)
  assert.ok(casos.variacoes_2casas.length >= 8)
  for (const [atual, anterior, tipo, bom, chave, texto, cor] of casos.variacoes_2casas) {
    const r = L.variacao(atual, anterior, tipo, bom, chave ?? undefined, L.CASAS_PLANILHA)
    assert.deepEqual([r.texto, r.cor], [texto, cor], `${atual} vs ${anterior} (${tipo}, 2 casas)`)
  }
  // % com 2 casas da planilha do Resumo (07/10/2026); no servidor, percentual(v, 2).
  assert.ok(casos.percentual_2casas.length >= 8)
  for (const [v, texto] of casos.percentual_2casas) {
    assert.equal(L.percentual(v, 2), texto, `${v} (% 2 casas)`)
    assert.equal(L.fmtPlanilha(v, 'percentual'), texto, `${v} (célula da planilha)`)
  }
}

// ---------------------------------------------------------------- variação: dinheiro/inteiro
const v = (...a) => { const r = L.variacao(...a); return [r.texto, r.cor] }
assert.deepEqual(v(112.3, 100, 'dinheiro', 'sobe'), ['▲ 12,3%', 'verde'])
assert.deepEqual(v(95.9, 100, 'dinheiro', 'sobe'), ['▼ 4,1%', 'vermelho'])
assert.deepEqual(v(1500, 1000, 'inteiro', 'sobe'), ['▲ 50,0%', 'verde'])
assert.deepEqual(v(25000, 1000, 'dinheiro', 'sobe'), ['▲ 2.400,0%', 'verde'], 'milhar com ponto')
assert.deepEqual(v(10, 0, 'dinheiro', 'sobe'), ['novo', 'verde'], 'anterior 0 e atual > 0 → novo')
assert.deepEqual(v(0, 0, 'dinheiro', 'sobe'), ['=', 'cinza'], 'os dois 0 → =')
assert.deepEqual(v(100, 100, 'dinheiro', 'sobe'), ['=', 'cinza'], 'iguais → =')
assert.deepEqual(v(0, 100, 'dinheiro', 'sobe'), ['▼ 100,0%', 'vermelho'], 'caiu a zero')
assert.deepEqual(v(null, 100, 'dinheiro', 'sobe'), ['—', 'cinza'], 'atual null → —')
assert.deepEqual(v(100, null, 'dinheiro', 'sobe'), ['—', 'cinza'], 'anterior null → —')
assert.deepEqual(v(undefined, undefined, 'dinheiro', 'sobe'), ['—', 'cinza'])
assert.deepEqual(v(-5, 0, 'dinheiro', 'sobe'), ['—', 'cinza'], 'de 0 para negativo não é "novo"')
assert.deepEqual(v(50, -100, 'dinheiro', 'sobe'), ['▲ 150,0%', 'verde'], 'divide por |anterior|')
// investimentos e saldo: cinza sempre, nos dois sentidos
assert.deepEqual(v(200, 100, 'dinheiro', 'neutro'), ['▲ 100,0%', 'cinza'])
assert.deepEqual(v(50, 100, 'dinheiro', 'neutro'), ['▼ 50,0%', 'cinza'])
assert.deepEqual(v(10, 0, 'dinheiro', 'neutro'), ['novo', 'cinza'], 'investimento novo é "novo", em cinza')
// Saldo nunca é "novo"
assert.deepEqual(v(50, 0, 'dinheiro', 'neutro', 'saldo_ads'), ['—', 'cinza'], 'saldo nunca "novo"')
assert.deepEqual(v(0, 0, 'dinheiro', 'neutro', 'saldo_ads'), ['=', 'cinza'])
assert.deepEqual(v(120, 100, 'dinheiro', 'neutro', 'saldo_ads'), ['▲ 20,0%', 'cinza'])
// direção
assert.equal(L.variacao(2, 1, 'dinheiro', 'sobe').direcao, 'sobe')
assert.equal(L.variacao(1, 2, 'dinheiro', 'sobe').direcao, 'desce')
assert.equal(L.variacao(1, 1, 'dinheiro', 'sobe').direcao, null)
assert.equal(L.variacao(1, 0, 'dinheiro', 'sobe').direcao, 'sobe', '"novo" sobe')

// ---------------------------------------------------------------- variação: % s/ vendas (p.p., cair é bom)
assert.deepEqual(v(9.4, 8.2, 'percentual', 'desce'), ['▲ 1,2 p.p.', 'vermelho'], 'subir o % é ruim')
assert.deepEqual(v(7.4, 8.2, 'percentual', 'desce'), ['▼ 0,8 p.p.', 'verde'], 'cair o % é bom')
assert.deepEqual(v(8.2, 8.2, 'percentual', 'desce'), ['=', 'cinza'])
assert.deepEqual(v(5, 0, 'percentual', 'desce'), ['▲ 5,0 p.p.', 'vermelho'], '% nunca é "novo": é diferença')
assert.deepEqual(v(8.25, 8, 'percentual', 'desce'), ['▲ 0,3 p.p.', 'vermelho'], 'meio pra longe do zero, igual ao servidor')
assert.deepEqual(v(8.75, 8, 'percentual', 'desce'), ['▲ 0,8 p.p.', 'vermelho'])
assert.deepEqual(v(null, 8.2, 'percentual', 'desce'), ['—', 'cinza'])
assert.deepEqual(v(8.2, null, 'percentual', 'desce'), ['—', 'cinza'])

// ---------------------------------------------------------------- somas, investimento, %
assert.equal(L.soma([null, 2, undefined, 3]), 5, 'null + x = x')
assert.equal(L.soma([null, null]), null, 'tudo null = null')
assert.equal(L.soma([0, null]), 0, 'zero é número')
assert.equal(L.investimento({ invest_afiliados: 10, invest_ads: 5 }), 15)
assert.equal(L.investimento({ invest_afiliados: null, invest_ads: 3 }), 3)
assert.equal(L.investimento({ invest_afiliados: null, invest_ads: null }), null)
assert.equal(L.investimento(undefined), null)
assert.equal(L.pctDe(10, 200), 5)
assert.equal(L.pctDe(10, 0), null, 'sem vendas → null')
assert.equal(L.pctDe(null, 100), null, 'sem investimento → null')
assert.equal(L.pctDe(10, null), null)
assert.equal(L.conversaoDe(5, 200), 2.5, 'pedidos ÷ cliques × 100')
assert.equal(L.conversaoDe(5, 0), null, 'sem cliques → null')
assert.equal(L.conversaoDe(5, -10), null, 'cliques negativos → null (nunca conversão negativa)')
assert.equal(L.conversaoDe(-5, 10), null)
assert.equal(L.conversaoDe(5, null), null)
assert.equal(L.conversaoDe(null, 200), null)
assert.equal(L.conversaoDe(0, 200), 0, 'zero pedido é 0%')
assert.equal(L.valor({ vendas: 3 }, 'vendas'), 3)
assert.equal(L.valor({}, 'vendas'), null, 'ausente vira null')
assert.equal(L.valor({ vendas: 'x' }, 'vendas'), null, 'não-número vira null')

// ---------------------------------------------------------------- média das 3 semanas anteriores
{
  const s = [{ vendas: 100 }, { vendas: 50 }, { vendas: null }, { vendas: 150 }]
  assert.equal(L.media3(s, 'vendas'), 100, 'só os valores que existem entram')
  assert.equal(L.media3([{ vendas: 1 }, {}, {}, {}], 'vendas'), null, 'nenhum → null')
  assert.equal(L.media3([], 'vendas'), null)
  assert.equal(L.media3(null, 'vendas'), null)
  assert.equal(L.media3([{ vendas: 999 }, { vendas: 30 }], 'vendas'), 30, 'S1 nunca entra na média')
  // % s/ vendas: Σinvest ÷ Σvendas das 3, não a média dos percentuais
  const p = [
    { invest_afiliados: 999, invest_ads: 999, vendas: 1, pct: 99900 },
    { invest_afiliados: 10, invest_ads: 5, vendas: 100, pct: 15 },
    { invest_afiliados: 20, invest_ads: null, vendas: 300, pct: 6.67 },
    { invest_afiliados: null, invest_ads: null, vendas: null, pct: null },
  ]
  assert.equal(L.media3(p, 'pct'), 8.75, '(15 + 20) ÷ 400 × 100')
  assert.equal(L.media3([{}, { invest_ads: 3 }, {}, {}], 'pct'), null, 'sem vendas → null')
  assert.equal(L.media3([{}, { vendas: 100 }, {}, {}], 'pct'), null, 'sem investimento → null')
  // vs média: a mesma variação, contra a média
  const lq = L.linhaQuatroSemanas(s, L.METRICAS.find((m) => m.chave === 'vendas'))
  assert.deepEqual(lq.valores, ['R$ 100,00', 'R$ 50,00', '—', 'R$ 150,00'])
  assert.deepEqual([lq.vsAnterior.texto, lq.vsAnterior.cor], ['▲ 100,0%', 'verde'])
  assert.deepEqual([lq.vsMedia.texto, lq.vsMedia.cor], ['=', 'cinza'])
  const lqp = L.linhaQuatroSemanas(
    [{ pct: 10, invest_afiliados: 10, vendas: 100 }, ...p.slice(1)],
    L.METRICAS.find((m) => m.chave === 'pct'),
  )
  assert.equal(lqp.vsMedia.texto, '▲ 1,3 p.p.', '10 − 8,75 = 1,25: meio pra longe do zero, igual ao servidor')
  assert.equal(lqp.vsMedia.cor, 'vermelho')
  // conversão: Σpedidos ÷ Σcliques das 3, não a média dos percentuais
  const c = [
    { pedidos_ads: 99, cliques_ads: 100, conversao_ads: 99 },
    { pedidos_ads: 10, cliques_ads: 100, conversao_ads: 10 },
    { pedidos_ads: 10, cliques_ads: 900, conversao_ads: 1.11 },
    { pedidos_ads: null, cliques_ads: null, conversao_ads: null },
  ]
  assert.equal(L.media3(c, 'conversao_ads'), 2, '(10 + 10) ÷ (100 + 900) × 100 — a média dos % daria 5,56')
  assert.equal(L.media3([{}, { pedidos_afiliados: 3 }, {}, {}], 'conversao_afiliados'), null, 'sem cliques → null')
  assert.equal(L.media3([{}, {}, {}, {}], 'conversao_ads'), null, 'relatório antigo (sem as chaves) → null')
  // saldo: média sem "novo"
  const saldo = L.METRICAS.find((m) => m.chave === 'saldo_ads')
  const ls = L.linhaQuatroSemanas([{ saldo_ads: 80 }, { saldo_ads: 0 }, { saldo_ads: 0 }, {}], saldo)
  assert.equal(ls.vsAnterior.texto, '—', 'saldo 0 → 80 não é "novo"')
  assert.equal(ls.vsMedia.texto, '—')
}

// ---------------------------------------------------------------- célula e cartão
{
  const vendas = L.METRICAS.find((m) => m.chave === 'vendas')
  const c = L.celula([{ vendas: 1100 }, { vendas: 1000 }], vendas)
  assert.deepEqual([c.valor, c.anterior, c.variacao.texto, c.variacao.cor, c.vazia], ['R$ 1.100,00', 'R$ 1.000,00', '▲ 10,0%', 'verde', false])
  const vazia = L.celula([{ vendas: null }, {}], vendas)
  assert.equal(vazia.vazia, true, 'sem número nas duas semanas: sem linha "ant."')
  assert.equal(vazia.valor, '—')
  assert.equal(L.celula(undefined, vendas).vazia, true)
  const so1 = L.celula([{ vendas: 5 }, { vendas: null }], vendas)
  assert.equal(so1.vazia, false)
  assert.equal(so1.anterior, '—')
  assert.equal(so1.variacao.texto, '—')

  const card = L.resumoCartao({
    contas: 4, sem_dados: 0,
    semanas: [
      { vendas: 2000, invest_afiliados: 100, invest_ads: 60, pct: 8 },
      { vendas: 1600, invest_afiliados: 100, invest_ads: null, pct: 6.25 },
      {}, {},
    ],
  })
  assert.deepEqual([card.vendas.valor, card.vendas.anterior, card.vendas.variacao.texto, card.vendas.variacao.cor],
    ['R$ 2.000,00', 'R$ 1.600,00', '▲ 25,0%', 'verde'])
  assert.deepEqual([card.investimento.valor, card.investimento.anterior, card.investimento.variacao.texto, card.investimento.variacao.cor],
    ['R$ 160,00', 'R$ 100,00', '▲ 60,0%', 'cinza'], 'investimento = afiliados + Ads, em cinza')
  assert.deepEqual([card.pct.valor, card.pct.anterior, card.pct.variacao.texto, card.pct.variacao.cor],
    ['8,0%', '6,3%', '▲ 1,8 p.p.', 'vermelho'], '6,25 → 6,3 e 1,75 → 1,8: meio pra longe do zero')
  const nada = L.resumoCartao(null)
  assert.deepEqual([nada.vendas.valor, nada.vendas.variacao.texto], ['—', '—'])
}

// ---------------------------------------------------------------- datas e textos
assert.equal(L.ddmm('2026-09-28'), '28/09')
assert.equal(L.ddmmaaaa('2026-10-04'), '04/10/2026')
assert.equal(L.ddmm(null), '')
const SEMANAS = [
  { inicio: '2026-09-28', fim: '2026-10-04' },
  { inicio: '2026-09-21', fim: '2026-09-27', rotulo: '21/09–27/09' },
]
assert.equal(L.tituloRelatorio(SEMANAS), 'Conferência Shopee — 28/09 a 04/10/2026')
assert.equal(L.tituloRelatorio([]), 'Conferência Shopee')
assert.equal(L.tituloRelatorio(SEMANAS, 'ml'), 'Conferência Mercado Livre — 28/09 a 04/10/2026')
assert.equal(L.tituloRelatorio(SEMANAS, 'amazon'), 'Conferência Amazon — 28/09 a 04/10/2026')
assert.equal(L.tituloRelatorio(null, 'ml'), 'Conferência Mercado Livre')
assert.equal(L.tituloRelatorio(SEMANAS, 'outra'), 'Conferência Shopee — 28/09 a 04/10/2026', 'desconhecida = Shopee')
assert.equal(L.comparadoCom(SEMANAS), 'comparado com 21/09 a 27/09')
assert.equal(L.comparadoCom(SEMANAS.slice(0, 1)), '')
assert.equal(L.rotuloSemana(SEMANAS[0]), '28/09–04/10', 'monta das datas')
assert.equal(L.rotuloSemana(SEMANAS[1]), '21/09–27/09', 'usa o rótulo do relatório')
assert.equal(L.rotuloSemana(null), '—')
assert.equal(L.dataHoraBr('2026-10-06T16:41:02Z'), '06/10/2026 às 13:41', 'horário de Brasília')
assert.equal(L.dataHoraBr('2026-10-07T01:30:00Z'), '06/10/2026 às 22:30', 'virada do dia em UTC não muda o dia daqui')
assert.equal(L.dataHoraBr(null), '')
assert.equal(L.horaBr('2026-10-06T20:30:00Z'), '17:30')
assert.equal(
  L.rotuloExecucao({ id: 'x', tipo: 'semanal', origem: 'agenda', status: 'pronto', criado_em: '2026-10-06T16:30:00Z', finalizado_em: null, semanas: SEMANAS }),
  '06/10 às 13:30 · semanal · 28/09–04/10 · pronto',
)
assert.equal(L.contasTxt(1), '1 conta')
assert.equal(L.contasTxt(4), '4 contas')
assert.equal(L.contasTxt(null), '0 contas')

// ---------------------------------------------------------------- planilha do Resumo (07/10/2026)
// O desenho da planilha antiga do dono: métrica × (semana × Mala/Celular/Eletro/
// Geral), semanas da mais velha pra mais nova, e o bloco Variação (S1 × S2).
{
  const SEM4 = [
    { inicio: '2026-09-28', fim: '2026-10-04', rotulo: '28/09–04/10' },
    { inicio: '2026-09-21', fim: '2026-09-27', rotulo: '21/09–27/09' },
    { inicio: '2026-09-14', fim: '2026-09-20' },
    { inicio: '2026-09-07', fim: '2026-09-13' },
  ]
  // Cada semana com valores diferentes por grupo, pra a posição da célula importar.
  const sem = (base, over = {}) => ({
    vendas_afiliados: 1000 * base, vendas_ads: 500 * base, saldo_ads: 77, impressoes: 10000 * base,
    invest_afiliados: 50 * base, invest_ads: 25 * base, pct: 7.5, vendas: 1000 * base,
    cliques_afiliados: 400, pedidos_afiliados: 10, conversao_afiliados: 2.5,
    cliques_ads: 200, pedidos_ads: 5, conversao_ads: 2.5, ...over,
  })
  const tot = (semanas) => ({ contas: 1, sem_dados: 0, semanas })
  const rel = {
    semanas: SEM4,
    grupos: [
      { chave: 'mala', rotulo: 'Mala', linhas: [], total: tot([sem(4), sem(3), sem(2), sem(1)]) },
      { chave: 'celular', rotulo: 'Celular', linhas: [], total: tot([sem(2, { pct: 8.25, conversao_ads: 3 }), sem(2, { pct: 8, conversao_ads: 2.5 }), sem(2), sem(2)]) },
      // Eletro sem nada numa semana e sem Ads em outra: "—", nunca 0.
      { chave: 'eletro', rotulo: 'Eletro', linhas: [], total: tot([sem(1, { vendas_ads: null, invest_ads: null }), {}, sem(1), sem(1)]) },
    ],
    geral: tot([sem(10, { pct: 7.25 }), sem(5, { pct: 7.5 }), sem(6), sem(7)]),
  }
  const p = L.planilhaResumo(rel)

  // Cabeçalho: semanas da mais VELHA pra mais nova; Variação no fim.
  assert.deepEqual(p.semanas.map((s) => [s.indice, s.rotulo]), [
    [3, '07/09 a 13/09'], [2, '14/09 a 20/09'], [1, '21/09 a 27/09'], [0, '28/09 a 04/10'],
  ])
  // M-23 (23/11/2026): categorias em ordem alfabética (Celular, Eletro, Mala) e o Geral por último.
  assert.deepEqual(p.grupos.map((g) => g.rotulo), ['Celular', 'Eletro', 'Mala', 'Geral'])
  assert.equal(p.variacao, 'Variação (28/09–04/10 × 21/09–27/09)')

  // Linhas: categoria mesclada nas 2 linhas dela + sub-rótulo, na ordem da planilha.
  assert.deepEqual(p.linhas.map((l) => [l.categoria, l.sub, l.span]), [
    ['Vendas', 'afiliados', 2], ['Vendas', 'Ads', 0],
    ['Impressões', 'afiliados', 2], ['Impressões', 'Ads', 0],
    ['Conversão', 'afiliados', 2], ['Conversão', 'Ads', 0],
    ['Investimento', 'afiliados', 2], ['Investimento', 'Ads', 0],
    ['Resumo', '% investimento / vendas', 2], ['Resumo', 'Vendas no período', 0],
  ])
  assert.equal(new Set(p.linhas.map((l) => l.chave)).size, p.linhas.length, 'chave única por linha')
  assert.ok(!p.linhas.some((l) => l.chave === 'saldo_ads'), 'Saldo Ads não entra na planilha')
  const lin = (cat, sub) => p.linhas.find((l) => l.categoria === cat && l.sub === sub)

  // Valores: [semana velha→nova][Celular, Eletro, Mala, Geral] (M-23).
  const va = lin('Vendas', 'afiliados')
  assert.equal(va.valores.length, 4)
  assert.deepEqual(va.valores[0], ['R$ 2.000,00', 'R$ 1.000,00', 'R$ 1.000,00', 'R$ 7.000,00'], 'S4 primeiro')
  assert.deepEqual(va.valores[3], ['R$ 2.000,00', 'R$ 1.000,00', 'R$ 4.000,00', 'R$ 10.000,00'], 'S1 por último')
  assert.deepEqual(va.valores[2][1], '—', 'Eletro sem a semana → "—"')
  assert.deepEqual(lin('Vendas', 'Ads').valores[3], ['R$ 1.000,00', '—', 'R$ 2.000,00', 'R$ 5.000,00'], 'Eletro sem Ads → "—"')
  assert.deepEqual(lin('Impressões', 'Ads').valores[3], ['20.000', '10.000', '40.000', '100.000'])
  // Impressões de afiliados não existem na Shopee: "—" em tudo, variação "—" cinza.
  const ia = lin('Impressões', 'afiliados')
  assert.ok(ia.valores.every((s) => s.every((x) => x === '—')))
  assert.deepEqual(ia.variacoes.map((v) => [v.texto, v.cor]), Array(4).fill(['—', 'cinza']))
  // % com 2 casas.
  assert.deepEqual(lin('Conversão', 'Ads').valores[3], ['3,00%', '2,50%', '2,50%', '2,50%'])
  assert.deepEqual(lin('Resumo', '% investimento / vendas').valores[3], ['8,25%', '7,50%', '7,50%', '7,25%'])
  assert.deepEqual(lin('Resumo', 'Vendas no período').valores[0], ['R$ 2.000,00', 'R$ 1.000,00', 'R$ 1.000,00', 'R$ 7.000,00'])
  assert.deepEqual(lin('Investimento', 'Ads').valores[3], ['R$ 50,00', '—', 'R$ 100,00', 'R$ 250,00'])

  // Variação S1 × S2 por grupo, com as regras de sempre.
  const vv = (cat, sub) => lin(cat, sub).variacoes.map((v) => [v.texto, v.cor])
  assert.deepEqual(vv('Vendas', 'afiliados'), [['=', 'cinza'], ['—', 'cinza'], ['▲ 33,3%', 'verde'], ['▲ 100,0%', 'verde']])
  assert.deepEqual(vv('Investimento', 'afiliados')[2], ['▲ 33,3%', 'cinza'], 'investimento: cinza')
  // p.p. com 2 casas, como o % da planilha (com 1 casa, 8,25 − 8 sairia "▲ 0,3").
  assert.deepEqual(vv('Resumo', '% investimento / vendas'), [['▲ 0,25 p.p.', 'vermelho'], ['—', 'cinza'], ['=', 'cinza'], ['▼ 0,25 p.p.', 'verde']], '% em p.p.; cair é bom')
  assert.deepEqual(vv('Conversão', 'Ads')[0], ['▲ 0,50 p.p.', 'verde'], 'conversão em p.p.; subir é bom')
  {
    // Conversão pequena (0,44% → 0,43%): "▼ 0,01 p.p.", nunca "▼ 0,0 p.p." dizendo zero.
    const r2 = JSON.parse(JSON.stringify(rel))
    r2.geral.semanas[0].conversao_afiliados = 0.43
    r2.geral.semanas[1].conversao_afiliados = 0.44
    const v2 = L.planilhaResumo(r2).linhas.find((l) => l.chave === 'conversao_afiliados').variacoes[3]
    assert.deepEqual([v2.texto, v2.cor], ['▼ 0,01 p.p.', 'vermelho'])
  }

  // Relatório de ANTES de 07/10 (sem cliques/pedidos/conversão): "—", nunca 0, nunca erro.
  const antigo = JSON.parse(JSON.stringify(rel))
  for (const t of [...antigo.grupos.map((g) => g.total), antigo.geral]) {
    for (const s of t.semanas) for (const k of Object.keys(s)) if (/cliques|pedidos|conversao/.test(k)) delete s[k]
  }
  const pa = L.planilhaResumo(antigo)
  for (const sub of ['afiliados', 'Ads']) {
    const l = pa.linhas.find((x) => x.categoria === 'Conversão' && x.sub === sub)
    assert.ok(l.valores.every((s) => s.every((x) => x === '—')), `conversão ${sub} sem dados → "—"`)
    assert.ok(l.variacoes.every((v) => v.texto === '—'))
  }
  assert.deepEqual(pa.linhas.find((x) => x.sub === 'Vendas no período').valores[3], ['R$ 2.000,00', 'R$ 1.000,00', 'R$ 4.000,00', 'R$ 10.000,00'], 'o resto continua')

  // Grupo faltando, semanas a menos, lixo: não quebra.
  const torto = L.planilhaResumo({ semanas: SEM4.slice(0, 1), grupos: [{ chave: 'mala', rotulo: 'Mala', linhas: [], total: null }], geral: null })
  assert.deepEqual(torto.semanas.map((s) => s.rotulo), ['28/09 a 04/10'])
  assert.equal(torto.variacao, 'Variação', 'sem S2 não diz contra o quê')
  assert.ok(torto.linhas.every((l) => l.valores.length === 1 && l.valores[0].every((x) => x === '—')))
  assert.ok(torto.linhas.every((l) => l.variacoes.length === 4 && l.variacoes.every((v) => v.texto === '—')))
  assert.equal(L.planilhaResumo(null), null)
  const vazio = L.planilhaResumo({ semanas: undefined, grupos: undefined, geral: undefined })
  assert.deepEqual([vazio.semanas, vazio.linhas.length], [[], 10])
  assert.equal(L.semanaPlanilha(null), '—')
}

// ---------------------------------------------------------------- plataformas e estados (07/10/2026)
// Um relatório por marketplace. O que o marketplace não dá vem em
// relatorio.estados e a planilha mostra o texto do estado na linha inteira.
{
  assert.deepEqual(L.PLATAFORMAS.map((p) => [p.chave, p.rotulo]), [
    ['shopee', 'Shopee'], ['ml', 'Mercado Livre'], ['amazon', 'Amazon'],
  ], 'ordem do seletor da tela')
  assert.equal(L.plataformaValida('ml'), 'ml')
  assert.equal(L.plataformaValida('amazon'), 'amazon')
  assert.equal(L.plataformaValida('shopee'), 'shopee')
  for (const lixo of ['', 'ML', 'tiktok', 'constructor', '__proto__', 'toString', null, undefined, 1, ['ml'], {}]) {
    assert.equal(L.plataformaValida(lixo), null, `plataforma inválida: ${String(lixo)}`)
  }
  assert.equal(L.rotuloPlataforma('ml'), 'Mercado Livre')
  // Com o artigo certo (a tela escreve "Nenhum relatório da Amazon", "bloqueada pelo Mercado Livre").
  assert.deepEqual(L.PLATAFORMAS.map((p) => [p.da, p.pela]), [
    ['da Shopee', 'pela Shopee'], ['do Mercado Livre', 'pelo Mercado Livre'], ['da Amazon', 'pela Amazon'],
  ])
  assert.equal(L.infoPlataforma('amazon').da, 'da Amazon')
  assert.equal(L.infoPlataforma('xyz').chave, 'shopee', 'desconhecida = Shopee')
  assert.equal(L.infoPlataforma(undefined).rotulo, 'Shopee')
  assert.equal(L.rotuloPlataforma(undefined), 'Shopee', 'sem plataforma = Shopee (relatório de antes)')
  assert.deepEqual(L.ROTULO_ESTADO, {
    nao_coletado: 'não coletado', nao_se_aplica: 'não se aplica', aguardando_acesso: 'aguardando acesso',
  })
  assert.equal(L.rotuloEstado('nao_coletado'), 'não coletado')
  assert.equal(L.rotuloEstado('sem_api'), 'sem api', 'estado novo aparece legível, não some')
  assert.equal(L.rotuloEstado('constructor'), 'constructor', 'nada do protótipo vira rótulo')
  assert.equal(L.rotuloStatusColeta('constructor', 'ml'), 'constructor')
  assert.equal(L.estadoDe({}, 'constructor'), null)
  assert.equal(L.estadoDe({}, 'toString'), null)
  assert.equal(L.rotuloEstado(null), '—')
  assert.equal(L.estadoDe({ vendas_afiliados: 'nao_coletado' }, 'vendas_afiliados'), 'nao_coletado')
  assert.equal(L.estadoDe({ vendas_afiliados: 'nao_coletado' }, 'vendas_ads'), null)
  assert.equal(L.estadoDe({ vendas_afiliados: '' }, 'vendas_afiliados'), null, 'estado vazio = sem estado')
  assert.equal(L.estadoDe({ vendas_afiliados: 3 }, 'vendas_afiliados'), null, 'estado que não é texto = sem estado')
  assert.equal(L.estadoDe(null, 'vendas'), null)
  assert.equal(L.estadoDe([], 'vendas'), null)
  assert.equal(L.estadoDe({ vendas: 'nao_se_aplica' }, null), null)

  // Os MESMOS textos do servidor (tests/conferencia-arredondamento.json, "plataformas").
  const casos = JSON.parse(fs.readFileSync(path.join(__dirname, 'conferencia-arredondamento.json'), 'utf8'))
  assert.deepEqual(casos.plataformas, L.PLATAFORMAS.map((p) => [p.chave, p.rotulo]))
  assert.ok(casos.estados.length >= 4)
  for (const [e, texto] of casos.estados) assert.equal(L.rotuloEstado(e), texto, e)
  for (const [p, ini, fim, texto] of casos.titulos) {
    assert.equal(L.tituloRelatorio([{ inicio: ini, fim }], p ?? undefined), texto, `título ${p}`)
  }
  for (const [p, ini, fim, fmt, nome] of casos.nomes_arquivo) {
    assert.equal(L.nomeArquivo([{ inicio: ini, fim }], fmt, p ?? undefined), nome, `arquivo ${p}`)
  }

  // A planilha com estados. Mesmos números em todo lugar: o que muda é só o estado.
  const SEM = [
    { inicio: '2026-09-28', fim: '2026-10-04', rotulo: '28/09–04/10' },
    { inicio: '2026-09-21', fim: '2026-09-27', rotulo: '21/09–27/09' },
  ]
  const s = (over = {}) => ({
    vendas_afiliados: null, vendas_ads: 300, impressoes: 9000, invest_afiliados: null, invest_ads: 40,
    pct: 4, vendas: 1000, cliques_afiliados: null, pedidos_afiliados: null, conversao_afiliados: null,
    cliques_ads: 300, pedidos_ads: 6, conversao_ads: 2, ...over,
  })
  const tot = () => ({ contas: 2, sem_dados: 0, semanas: [s({ vendas: 1100 }), s()] })
  const base = {
    semanas: SEM,
    grupos: [
      { chave: 'mala', rotulo: 'Mala', linhas: [], total: tot() },
      { chave: 'celular', rotulo: 'Celular', linhas: [], total: tot() },
      { chave: 'eletro', rotulo: 'Eletro', linhas: [], total: tot() },
    ],
    geral: tot(),
  }
  const linha = (p, cat, sub) => p.linhas.find((l) => l.categoria === cat && l.sub === sub)
  const todas = (l, texto) => l.valores.every((sem) => sem.length === 4 && sem.every((x) => x === texto))
    && l.variacoes.length === 4 && l.variacoes.every((v) => v.texto === texto && v.cor === 'cinza' && v.direcao === null)

  // Mercado Livre: os afiliados (sem API) ficam "não coletado" — inclusive as
  // impressões de afiliados, que não têm métrica e procuram 'impressoes_afiliados'.
  const ml = L.planilhaResumo({
    ...base,
    plataforma: 'ml',
    estados: {
      vendas_afiliados: 'nao_coletado', impressoes_afiliados: 'nao_coletado', conversao_afiliados: 'nao_coletado',
      invest_afiliados: 'nao_coletado', cliques_afiliados: 'nao_coletado', pedidos_afiliados: 'nao_coletado',
      saldo_ads: 'nao_se_aplica',
    },
  })
  for (const cat of ['Vendas', 'Impressões', 'Conversão', 'Investimento']) {
    const l = linha(ml, cat, 'afiliados')
    assert.equal(l.estado, 'nao_coletado', `${cat} afiliados: estado`)
    assert.ok(todas(l, 'não coletado'), `${cat} afiliados: "não coletado" nas semanas e na Variação`)
  }
  const vAds = linha(ml, 'Vendas', 'Ads')
  assert.equal(vAds.estado, null, 'Ads do ML tem número')
  assert.deepEqual(vAds.valores[1], ['R$ 300,00', 'R$ 300,00', 'R$ 300,00', 'R$ 300,00'])
  assert.deepEqual(linha(ml, 'Conversão', 'Ads').valores[1], ['2,00%', '2,00%', '2,00%', '2,00%'])
  assert.deepEqual(linha(ml, 'Resumo', 'Vendas no período').variacoes.map((v) => v.texto), Array(4).fill('▲ 10,0%'))
  assert.equal(ml.linhas.length, 10, 'mesmas 10 linhas da Shopee')
  assert.deepEqual(ml.linhas.map((l) => [l.categoria, l.sub, l.span]), L.planilhaResumo(base).linhas.map((l) => [l.categoria, l.sub, l.span]), 'mesmo desenho')

  // Amazon: afiliados "não se aplica"; Ads "aguardando acesso" (a API de Ads ainda não foi liberada).
  const amz = L.planilhaResumo({
    ...base,
    plataforma: 'amazon',
    estados: {
      vendas_afiliados: 'nao_se_aplica', impressoes_afiliados: 'nao_se_aplica', conversao_afiliados: 'nao_se_aplica',
      invest_afiliados: 'nao_se_aplica', vendas_ads: 'aguardando_acesso', impressoes: 'aguardando_acesso',
      conversao_ads: 'aguardando_acesso', invest_ads: 'aguardando_acesso',
    },
  })
  for (const cat of ['Vendas', 'Impressões', 'Conversão', 'Investimento']) {
    assert.ok(todas(linha(amz, cat, 'afiliados'), 'não se aplica'), `${cat} afiliados: "não se aplica"`)
    // O estado ganha do número: a métrica não existe (ainda) naquele marketplace.
    assert.ok(todas(linha(amz, cat, 'Ads'), 'aguardando acesso'), `${cat} Ads: "aguardando acesso"`)
  }
  assert.equal(linha(amz, 'Resumo', 'Vendas no período').estado, null, 'Vendas sai do Bling: tem número')
  assert.deepEqual(linha(amz, 'Resumo', 'Vendas no período').valores[1], ['R$ 1.100,00', 'R$ 1.100,00', 'R$ 1.100,00', 'R$ 1.100,00'])

  // Estado só onde o relatório diz; chave única continua única; estado desconhecido legível.
  const outro = L.planilhaResumo({ ...base, estados: { pct: 'sem_api' } })
  assert.ok(todas(linha(outro, 'Resumo', '% investimento / vendas'), 'sem api'))
  assert.equal(new Set(outro.linhas.map((l) => l.chave)).size, 10)
  // Shopee (sem estados, ou estados vazios/tortos): igual a antes, "—" nas impressões de afiliados.
  for (const estados of [undefined, null, {}, [], 'nao_coletado', { vendas_afiliados: 7 }]) {
    const p = L.planilhaResumo({ ...base, estados })
    assert.ok(p.linhas.every((l) => l.estado === null), `sem estado: ${JSON.stringify(estados)}`)
    assert.ok(todas(linha(p, 'Impressões', 'afiliados'), '—'))
  }
}

// ---------------------------------------------------------------- arquivos
assert.equal(L.nomeArquivo(SEMANAS, 'xlsx'), 'conferencia-shopee-2026-09-28_2026-10-04.xlsx', 'mesmo nome do servidor')
assert.equal(L.nomeArquivo([], 'csv'), 'conferencia-shopee.csv')
// Um por marketplace (07/10/2026): a plataforma no nome; sem ela, o nome de antes.
assert.equal(L.nomeArquivo(SEMANAS, 'xlsx', 'ml'), 'conferencia-ml-2026-09-28_2026-10-04.xlsx')
assert.equal(L.nomeArquivo(SEMANAS, 'html', 'amazon'), 'conferencia-amazon-2026-09-28_2026-10-04.html')
assert.equal(L.nomeArquivo([], 'csv', 'amazon'), 'conferencia-amazon.csv')
assert.equal(L.nomeArquivo(SEMANAS, 'md', 'tiktok'), 'conferencia-shopee-2026-09-28_2026-10-04.md', 'desconhecida = Shopee')
assert.equal(L.nomeArquivo(SEMANAS, 'md', '../x'), 'conferencia-shopee-2026-09-28_2026-10-04.md', 'nada de fora entra no nome')
assert.equal(L.nomeDoCabecalho('attachment; filename="conferencia-shopee-2026-09-28_2026-10-04.csv"'), 'conferencia-shopee-2026-09-28_2026-10-04.csv')
assert.equal(L.nomeDoCabecalho('attachment; filename=relatorio.md'), 'relatorio.md')
assert.equal(L.nomeDoCabecalho("attachment; filename=\"x.csv\"; filename*=UTF-8''confer%C3%AAncia.csv"), 'conferência.csv', 'filename* ganha')
assert.equal(L.nomeDoCabecalho("attachment; filename*=UTF-8''%E0%A4%A.csv; filename=\"ok.csv\""), 'ok.csv', 'filename* quebrado cai no comum')
assert.equal(L.nomeDoCabecalho('inline'), null)
assert.equal(L.nomeDoCabecalho(null), null)

// ---------------------------------------------------------------- status
assert.equal(L.rotuloStatusColeta('sem_automacao'), 'perfil Firefox, o robô não abre')
assert.equal(L.rotuloStatusColeta('pendente'), 'na fila')
assert.equal(L.rotuloStatusColeta('expirada'), 'não coletada a tempo')
assert.equal(L.rotuloStatusColeta('status_novo'), 'status novo', 'desconhecido aparece legível')
// "bloqueada" diz por quem (07/10/2026); sem plataforma, a Shopee de sempre.
assert.equal(L.rotuloStatusColeta('bloqueada'), 'bloqueada pela Shopee')
assert.equal(L.rotuloStatusColeta('bloqueada', 'shopee'), 'bloqueada pela Shopee')
assert.equal(L.rotuloStatusColeta('bloqueada', 'ml'), 'bloqueada pelo Mercado Livre')
assert.equal(L.rotuloStatusColeta('bloqueada', 'amazon'), 'bloqueada pela Amazon')
assert.equal(L.rotuloStatusColeta('bloqueada', 'xyz'), 'bloqueada pela Shopee')
assert.equal(L.rotuloStatusColeta('erro', 'ml'), 'erro')
assert.equal(L.tomStatusColeta('ok'), 'ok')
assert.equal(L.tomStatusColeta('parcial'), 'alerta')
assert.equal(L.tomStatusColeta('coletando'), 'andamento')
assert.equal(L.tomStatusColeta('pendente'), 'neutro')
for (const s of ['deslogada', 'sem_automacao', 'bloqueada', 'interrompida', 'erro']) {
  assert.equal(L.tomStatusColeta(s), 'erro', s)
}
assert.equal(L.coletaTerminou('pendente'), false)
assert.equal(L.coletaTerminou('coletando'), false)
assert.equal(L.coletaTerminou('ok'), true)
assert.equal(L.coletaTerminou('expirada'), true)
assert.equal(L.rotuloStatusExecucao('pronto'), 'pronto')
assert.equal(L.ERROS_CONFERENCIA.conferencia_em_andamento.includes('coletando'), true)

// ---------------------------------------------------------------- 04/12/2026: Conferência na Tabela de Preços
// Por departamento (só a coluna dele, sem o Geral) e a plataforma por caixinha (o ?conf=).
{
  const SEM4 = [
    { inicio: '2026-11-22', fim: '2026-11-28' }, { inicio: '2026-11-15', fim: '2026-11-21' },
    { inicio: '2026-11-08', fim: '2026-11-14' }, { inicio: '2026-11-01', fim: '2026-11-07' },
  ]
  const sem = (base, over = {}) => ({
    vendas_afiliados: 1000 * base, vendas_ads: 500 * base, saldo_ads: 77 * base, impressoes: 10000 * base,
    invest_afiliados: 50 * base, invest_ads: 25 * base, pct: 7.5 + base, vendas: 1500 * base,
    cliques_afiliados: 400 * base, pedidos_afiliados: 10 * base, conversao_afiliados: 2.5,
    cliques_ads: 200 * base, pedidos_ads: 5 * base, conversao_ads: 2.5, ...over,
  })
  const tot = (semanas) => ({ contas: 1, sem_dados: 0, semanas })
  const lin = (conta) => ({ conta, semanas: [] })
  const rel = {
    semanas: SEM4,
    grupos: [
      { chave: 'mala', rotulo: 'Mala', linhas: [lin('Poofy'), lin('KFA')], total: tot([sem(4), sem(3), sem(2), sem(1)]) },
      { chave: 'celular', rotulo: 'Celular', linhas: [lin('Aguiar'), lin('Atlas')], total: tot([sem(20), sem(19), sem(18), sem(17)]) },
      { chave: 'eletro', rotulo: 'Eletro', linhas: [], total: tot([sem(0.5, { vendas_ads: null }), {}, sem(0.25), sem(0.125)]) },
    ],
    geral: tot([sem(24.5), sem(22), sem(20.25), sem(18.125)]),
    estados: {},
    contas_sem_dados: [{ conta: 'Atlas', motivo: 'deslogada' }, { conta: 'KFA', motivo: 'erro' }, { conta: 'Sumida', motivo: 'erro' }],
    afiliados_incompletos: [{ conta: 'Aguiar', semanas: ['22/11–28/11'] }, { conta: 'Poofy', semanas: ['22/11–28/11'] }],
  }
  const cheia = L.planilhaResumo(rel)
  assert.deepEqual(cheia.grupos.map((g) => g.chave), L.GRUPOS_PLANILHA.map((g) => g.chave), 'sem departamento: a planilha de sempre')
  assert.equal(cheia.grupos.length, 4, 'os três grupos e o Geral')
  assert.deepEqual(L.planilhaResumo(rel, null), cheia)
  assert.deepEqual(L.planilhaResumo(rel, undefined), cheia)
  for (const grupo of ['celular', 'eletro', 'mala']) {
    const so = L.planilhaResumo(rel, grupo)
    const i = cheia.grupos.findIndex((g) => g.chave === grupo)
    // Só a coluna do departamento (sem o Geral), com o mesmo desenho de linhas e semanas.
    assert.deepEqual(so.grupos.map((g) => g.chave), [grupo])
    assert.equal(so.grupos[0].rotulo, L.rotuloGrupo(grupo))
    assert.deepEqual(so.semanas, cheia.semanas)
    assert.equal(so.variacao, cheia.variacao)
    assert.deepEqual(so.linhas.map((l) => [l.chave, l.categoria, l.sub, l.span, l.estado]), cheia.linhas.map((l) => [l.chave, l.categoria, l.sub, l.span, l.estado]))
    // Os números são EXATAMENTE os da coluna dele na planilha de 4 colunas (valores e variação).
    so.linhas.forEach((l, k) => {
      assert.deepEqual(l.valores, cheia.linhas[k].valores.map((semana) => [semana[i]]), `${grupo}/${l.chave}: valores`)
      assert.deepEqual(l.variacoes, [cheia.linhas[k].variacoes[i]], `${grupo}/${l.chave}: variação`)
    })
  }
  // Não mistura: o Celular não leva número da Mala nem do Geral.
  const va = (grupo) => L.planilhaResumo(rel, grupo).linhas.find((l) => l.chave === 'vendas_afiliados').valores.at(-1)
  assert.deepEqual([va('celular'), va('eletro'), va('mala')], [['R$ 20.000,00'], ['R$ 500,00'], ['R$ 4.000,00']])
  // Eletro: semana sem nada e métrica sem número continuam "—" (nunca 0).
  const ele = L.planilhaResumo(rel, 'eletro')
  assert.deepEqual(ele.linhas.find((l) => l.chave === 'vendas_ads').valores.at(-1), ['—'])
  assert.deepEqual(ele.linhas.find((l) => l.chave === 'vendas_afiliados').valores.at(-2), ['—'])
  // Métrica com estado (ML/Amazon): o texto do estado na coluna do departamento também.
  const comEstado = L.planilhaResumo({ ...rel, estados: { vendas_afiliados: 'nao_coletado' } }, 'mala')
  const linhaEstado = comEstado.linhas.find((l) => l.chave === 'vendas_afiliados')
  assert.deepEqual(linhaEstado.valores, [['não coletado'], ['não coletado'], ['não coletado'], ['não coletado']])
  assert.deepEqual(linhaEstado.variacoes.map((v) => v.texto), ['não coletado'])
  // Grupo que não existe no relatório: a coluna dele toda em "—".
  const semEletro = L.planilhaResumo({ ...rel, grupos: rel.grupos.filter((g) => g.chave !== 'eletro') }, 'eletro')
  assert.ok(semEletro.linhas.every((l) => l.valores.every((v) => v.length === 1 && v[0] === '—')))

  // O departamento da Tabela de Preços (o slug do ?dept=) → o grupo; outro departamento não tem conferência.
  assert.deepEqual(['celular', 'eletro', 'mala'].map(L.grupoDoDepartamento), ['celular', 'eletro', 'mala'])
  for (const v of ['geral', 'Celular', '', null, undefined, 'outro', 3]) assert.equal(L.grupoDoDepartamento(v), null, String(v))
  assert.deepEqual(['celular', 'eletro', 'mala'].map(L.rotuloGrupo), ['Celular', 'Eletro', 'Mala'])
  assert.equal(L.rotuloGrupo(null), '')
  // Eletro não é conta: sai dos produtos de eletro das contas de Celular.
  assert.deepEqual(['celular', 'eletro', 'mala'].map(L.grupoDasContas), ['celular', 'celular', 'mala'])

  // Avisos por departamento: só as contas de onde saem os números dele; conta que não está em
  // linha nenhuma continua no aviso (sumir com um aviso seria pior).
  const nomes = (a) => [a.semDados.map((c) => c.conta), a.afiliadosIncompletos.map((c) => c.conta)]
  assert.deepEqual(nomes(L.avisosDoGrupo(rel)), [['Atlas', 'KFA', 'Sumida'], ['Aguiar', 'Poofy']], 'sem departamento: todos')
  assert.deepEqual(nomes(L.avisosDoGrupo(rel, 'celular')), [['Atlas', 'Sumida'], ['Aguiar']])
  assert.deepEqual(nomes(L.avisosDoGrupo(rel, 'eletro')), [['Atlas', 'Sumida'], ['Aguiar']], 'Eletro = as contas de Celular')
  assert.deepEqual(nomes(L.avisosDoGrupo(rel, 'mala')), [['KFA', 'Sumida'], ['Poofy']])
  assert.deepEqual(nomes(L.avisosDoGrupo(null, 'mala')), [[], []])
  assert.deepEqual(nomes(L.avisosDoGrupo({ grupos: rel.grupos }, 'mala')), [[], []], 'relatório antigo, sem as listas')

  // O arquivo do departamento: conferencia-<plataforma>-<grupo>-<S1>.<ext> (o mesmo do servidor).
  assert.equal(L.nomeArquivo(SEM4, 'xlsx', 'shopee', 'celular'), 'conferencia-shopee-celular-2026-11-22_2026-11-28.xlsx')
  assert.equal(L.nomeArquivo(SEM4, 'xlsx', 'ml', 'mala'), 'conferencia-ml-mala-2026-11-22_2026-11-28.xlsx')
  assert.equal(L.nomeArquivo([], 'xlsx', 'amazon', 'eletro'), 'conferencia-amazon-eletro.xlsx')
  assert.equal(L.nomeArquivo(SEM4, 'xlsx', 'shopee', null), 'conferencia-shopee-2026-11-22_2026-11-28.xlsx', 'sem grupo, o nome de antes')
}

// O filtro "Plataforma ▾" (caixinhas, no lugar da fileira Shopee | Mercado Livre | Amazon) e o ?conf=.
{
  assert.equal(L.NENHUMA_PLATAFORMA, 'nenhuma')
  assert.deepEqual(L.PLATAFORMAS.map((p) => p.chave), ['shopee', 'ml', 'amazon'])
  // Sempre na ordem de sempre, sem repetir e só as que existem.
  assert.deepEqual(L.plataformasEmOrdem(['amazon', 'shopee', 'amazon', 'tiktok', null]), ['shopee', 'amazon'])
  assert.deepEqual(L.plataformasEmOrdem([]), [])
  // O que o endereço marca: sem nada (ou valor estranho) só a Shopee, a de sempre.
  for (const v of [undefined, null, '', 'tiktok', 'conferencia', ',', []]) assert.deepEqual(L.plataformasDoLink(v), ['shopee'], JSON.stringify(v))
  assert.deepEqual(L.plataformasDoLink('shopee'), ['shopee'])
  assert.deepEqual(L.plataformasDoLink('ml'), ['ml'], 'o link do Threema e os antigos (?conf=ml) continuam valendo')
  assert.deepEqual(L.plataformasDoLink('amazon'), ['amazon'])
  assert.deepEqual(L.plataformasDoLink('ml,shopee'), ['shopee', 'ml'])
  assert.deepEqual(L.plataformasDoLink(' amazon , ml ,x'), ['ml', 'amazon'])
  assert.deepEqual(L.plataformasDoLink('shopee,ml,amazon'), ['shopee', 'ml', 'amazon'])
  assert.deepEqual(L.plataformasDoLink(['ml', 'amazon']), ['ml', 'amazon'], '?conf= repetido no endereço')
  assert.deepEqual(L.plataformasDoLink('nenhuma'), [], '"Limpar": nenhuma marcada')
  // O que vai para o endereço: só a Shopee não escreve nada.
  assert.equal(L.linkDasPlataformas(['shopee']), undefined)
  assert.equal(L.linkDasPlataformas(['ml']), 'ml')
  assert.equal(L.linkDasPlataformas(['amazon', 'shopee']), 'shopee,amazon')
  assert.equal(L.linkDasPlataformas(['amazon', 'ml', 'shopee']), 'shopee,ml,amazon')
  assert.equal(L.linkDasPlataformas([]), 'nenhuma')
  // Ida e volta: o que se escreve é o que se lê.
  for (const m of [[], ['shopee'], ['ml'], ['amazon'], ['shopee', 'ml'], ['shopee', 'amazon'], ['ml', 'amazon'], ['shopee', 'ml', 'amazon']]) {
    assert.deepEqual(L.plataformasDoLink(L.linkDasPlataformas(m)), m, m.join('+') || 'nenhuma')
  }
  // O botão do filtro.
  assert.equal(L.rotuloFiltroPlataformas(['shopee']), 'Plataforma: Shopee')
  assert.equal(L.rotuloFiltroPlataformas(['ml']), 'Plataforma: Mercado Livre')
  assert.equal(L.rotuloFiltroPlataformas(['amazon', 'shopee']), 'Plataforma (2)')
  assert.equal(L.rotuloFiltroPlataformas([]), 'Plataforma (0)')
  assert.equal(L.rotuloFiltroPlataformas(['shopee', 'ml', 'amazon']), 'Plataforma', 'todas: só o nome, como os outros filtros')
}

console.log('conferencia-lib: ok')
