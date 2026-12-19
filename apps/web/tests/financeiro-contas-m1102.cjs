// Run from apps/web: node tests/financeiro-contas-m1102.cjs
// M-1102 (Financeiro passo 3, 18/12/2026, prévias 189/190): a conta completa em Financeiro › Contas › Pagar e
// Receber. A tela de verdade (ContasTabela, com a peça de seleção, o Layout e o CopiarTexto de verdade) num navegador
// simulado (jsdom) e uma API de mentira. Trava:
//  - as colunas Empresa | Categoria | Centro de custo | Parceiro | PIX / conta | Histórico | Nº do documento | Emissão |
//    Mês de referência | Vencimento | Valor | Parcela | Situação | Origem | Pago (a Receber sem PIX e sem Pago); a
//    Situação em texto, sem cor; o Mês de referência "dez/2026" (Filtrar em ordem de data); a busca e o Excel com as
//    novas (a Origem só texto no Excel);
//  - a Origem com o link da tela de onde veio (o mapa num lugar só); o clique no link não abre o Editar (no celular
//    também); sem origem, fatura e conta_a_receber: "—" sem link;
//  - a barra: Em aberto | Pagas (Receber: Recebidas) | Todas, as duas abrindo em Em aberto; Buscar; Centro de custo,
//    Empresa, Categoria e Situação (as caixas do Filtrar da coluna);
//  - a janela em 2 colunas na ordem do pedido; as listas da /opcoes (a Categoria só do tipo da aba; a Conta
//    financeira só da Empresa); a Emissão com hoje (Brasília) e o Mês de referência atrás dela (e do Vencimento) até
//    ser mudado à mão; a Categoria sugerida do Parceiro modelo sem apagar a escolhida à mão; Empresa e Categoria
//    obrigatórias só no Incluir; no Editar, o que a conta tem (mesmo inativo) continua no campo e o PATCH leva só o
//    que mudou; o (+) do Parceiro só do administrador, que inclui pelo nome e volta com ele escolhido.
// M-1120 (19/12/2026): a Pagar sem a coluna Categoria (o botão Categoria ▾ e a busca continuam), Empresa *,
// Categoria * e Centro de custo * na janela da Pagar (no Editar também, sem obrigar no Salvar) e o Centro de custo
// obrigatório no Incluir da Pagar. O teste próprio: financeiro-contas-m1120.cjs.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')
const dom = new JSDOM('<!doctype html><body></body>', { url: 'https://teste.local/' })
for (const k of ['window', 'document', 'Node', 'Element', 'HTMLElement', 'SVGElement', 'Event', 'MouseEvent', 'KeyboardEvent', 'localStorage']) globalThis[k] = k === 'window' ? dom.window : dom.window[k]
Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true })
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const { ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const carregarLib = (arquivo, deps = {}) => {
  const m = {}
  new Function('exports', 'require', transpile(ler(arquivo)))(m, (n) => deps[n] ?? require(n))
  return m
}
const filtrosLib = carregarLib('lib/importacaoFiltros.ts')
const imobLib = carregarLib('lib/imobilizado.ts')
const xlsxLib = carregarLib('lib/planilhaXlsx.ts')
const lib = carregarLib('lib/financeiroContas.ts', { '~/lib/imobilizado': imobLib, '~/lib/importacaoFiltros': filtrosLib, '~/lib/planilhaXlsx': xlsxLib })
const pecaLote = carregarLib('composables/useSelecaoLote.ts')

const LOTE = '00000000-0000-4000-8000-000000000006'
const conta = (id, mais = {}) => ({
  id, tipo: 'pagar', centro_custo_id: null, centro_custo: null, agente_id: 'p1', agente: 'parceiro alfa', observacao: null, emissao: null,
  vencimento: '2026-12-20', valor: '10.00', parcela: '—', parcela_tipo: 'so_conta', parcela_numero: null, parcela_total: null, frequencia: null,
  grupo_id: null, origem: null, pagamento: null, motivo: null, pago_em: null, pago_por: null, created_at: '', updated_at: '',
  company_id: null, empresa: null, categoria_id: null, categoria: null, numero_documento: null, competencia: null, banco_id: null,
  conta_financeira: null, origem_id: null, origem_rotulo: null, situacao: 'em_aberto', ...mais,
})
const CONTAS = () => [
  conta('a1', {
    company_id: 'e1', empresa: 'empresa falsa um', categoria_id: 'k1', categoria: 'Grupo Falso › Aluguel', numero_documento: 'NF 77',
    emissao: '2026-12-01', competencia: '2026-12-01', vencimento: '2026-12-17', situacao: 'vencida', origem: 'compras', origem_id: LOTE,
    origem_rotulo: 'Compras · EL06', banco_id: 'b1', conta_financeira: 'conta falsa um',
  }),
  conta('a2', {
    company_id: 'e2', empresa: 'empresa falsa dois', categoria_id: 'k3', categoria: 'Fora Falso', competencia: '2027-01-01',
    vencimento: '2026-12-18', situacao: 'vencendo_hoje', origem: `importacao_lote:${LOTE}`, origem_id: LOTE, origem_rotulo: 'Compras · EL06',
  }),
  conta('a3', { vencimento: '2027-02-01', origem: 'fatura', situacao: 'em_aberto' }),
  conta('a4', { vencimento: '2026-11-01', pago_em: '2026-11-02', pago_por: 'Alguém Teste', situacao: 'paga', origem: 'reembolso', origem_rotulo: 'Reembolso' }),
]
const OPCOES = () => ({
  empresas: [{ id: 'e1', nome: 'empresa falsa um' }, { id: 'e2', nome: 'empresa falsa dois' }],
  // M-1116: a aba escolhe pelo "Aparece em" do tipo da categoria (o servidor manda; sem lista fixa de tipos na tela).
  categorias: [
    { id: 'k1', nome: 'Grupo Falso › Aluguel', grupo_id: 'k0', aparece_em: 'pagar' },
    { id: 'k2', nome: 'Receita Falsa', grupo_id: null, aparece_em: 'receber' },
    { id: 'k3', nome: 'Fora Falso', grupo_id: null, aparece_em: 'ambos' },
    { id: 'k4', nome: 'Grupo Falso › Luz', grupo_id: 'k0', aparece_em: 'pagar' },
  ],
  contas_financeiras: [
    { id: 'b1', nome: 'conta falsa um', company_id: 'e1', empresa: 'empresa falsa um' },
    { id: 'b2', nome: 'conta falsa dois', company_id: 'e2', empresa: 'empresa falsa dois' },
  ],
  parceiros: [
    { id: 'p1', nome: 'parceiro alfa', modelo_categoria_id: 'k1' },
    { id: 'p2', nome: 'parceiro beta', modelo_categoria_id: null },
    { id: 'p3', nome: 'parceiro gama', modelo_categoria_id: 'k4' },
  ],
})

// ─────────────── a lib
{
  // A Situação: o texto do servidor, na ordem dele; sem cor.
  assert.deepEqual(lib.SITUACOES.map((s) => s.rotulo), ['Em aberto', 'Vencendo hoje', 'Vencida', 'Paga'])
  assert.equal(lib.rotuloDaSituacao('vencendo_hoje'), 'Vencendo hoje')
  assert.equal(lib.rotuloDaSituacao(undefined), '')
  assert.deepEqual(lib.opcoesDaColuna(CONTAS(), 'situacao').map((o) => o.rotulo), ['Em aberto', 'Vencendo hoje', 'Vencida', 'Paga'])
  // O Estado (o filtro de antes, renomeado): Pagas na Pagar, Recebidas na Receber.
  assert.deepEqual(lib.estadosDa('pagar').map((e) => e.rotulo), ['Em aberto', 'Pagas', 'Todas'])
  assert.deepEqual(lib.estadosDa('receber').map((e) => e.rotulo), ['Em aberto', 'Recebidas', 'Todas'])
  assert.equal(lib.passaEstado(CONTAS()[3], 'pagas'), true)
  assert.equal(lib.passaEstado(CONTAS()[3], 'abertas'), false)
  // O Mês de referência: "dez/2026"; o Filtrar em ordem de data, não A–Z.
  assert.equal(lib.mesBr('2026-12-01'), 'dez/2026')
  assert.equal(lib.mesBr(null), '')
  assert.deepEqual(lib.opcoesDaColuna(CONTAS(), 'competencia').map((o) => o.rotulo), ['dez/2026', 'jan/2027', '(em branco)'])
  // Hoje em Brasília (23:30 de 18/12 lá = 02:30 de 19/12 em UTC).
  assert.equal(lib.hojeBrasilia(new Date('2026-12-19T02:30:00Z')), '2026-12-18')
  assert.equal(lib.hojeBrasilia(new Date('2026-12-19T03:30:00Z')), '2026-12-19')
  // A Origem: o mapa num lugar só; a antiga 'importacao_lote:<id>' é Compras; sem rótulo, sem link.
  const link = (origem, rotulo = 'x') => lib.linkDaOrigem({ origem, origem_rotulo: rotulo })
  assert.equal(link('compras'), '/importacao?cat=lote')
  assert.equal(link('duimp'), '/importacao?cat=lote')
  assert.equal(link(`importacao_lote:${LOTE}`), '/importacao?cat=lote')
  assert.equal(link('reembolso'), '/erp-pedidos?subaba=reembolsos')
  assert.equal(link('manutencao'), '/erp-pedidos')
  assert.equal(link('devolucao'), '/erp-pedidos')
  assert.equal(link('conferencia'), '/erp-produtos')
  assert.equal(link('comissao'), '/pricing/comissao')
  assert.equal(link(null, null), null)
  assert.equal(link('fatura', null), null)
  assert.equal(link('conta_a_receber', null), null)
  assert.equal(link('outra'), null)
  // Os textos das colunas novas; vazio = "—".
  const [a1, , a3] = CONTAS()
  assert.deepEqual(['empresa', 'categoria', 'documento', 'competencia', 'situacao', 'origem'].map((k) => lib.celula(a1, k)),
    ['empresa falsa um', 'Grupo Falso › Aluguel', 'NF 77', 'dez/2026', 'Vencida', 'Compras · EL06'])
  assert.deepEqual(['empresa', 'categoria', 'documento', 'competencia', 'origem'].map((k) => lib.celula(a3, k)), ['—', '—', '—', '—', '—'])
  // A busca acha pelas colunas novas.
  for (const q of ['EMPRESA FALSA UM', 'aluguel', 'nf 77', 'dez/2026', 'vencida', 'compras · el06']) assert.equal(lib.passaBuscaConta(a1, q), true, q)
  assert.equal(lib.passaBuscaConta(a3, 'aluguel'), false)
  // O Excel: as novas como na tela; a Origem só o texto. M-1120: a Pagar sem a Categoria; a Receber com ela.
  const ex = lib.linhasExcel([a1, a3], lib.colunasDa('pagar'))
  const col = (nome) => ex[0].indexOf(nome)
  assert.equal(col('Categoria'), -1)
  assert.deepEqual(['Empresa', 'Nº do documento', 'Mês de referência', 'Situação', 'Origem'].map((n) => ex[1][col(n)]),
    ['empresa falsa um', 'NF 77', 'dez/2026', 'Vencida', 'Compras · EL06'])
  assert.deepEqual(['Empresa', 'Origem'].map((n) => ex[2][col(n)]), [null, null])
  const exr = lib.linhasExcel([a1, a3], lib.colunasDa('receber'))
  assert.deepEqual([exr[1][exr[0].indexOf('Categoria')], exr[2][exr[0].indexOf('Categoria')]], ['Grupo Falso › Aluguel', null])
  // O formulário: Empresa e Categoria só no Incluir, nesta ordem (Empresa, Parceiro, Categoria, Vencimento).
  const f = { ...lib.formularioVazio(), vencimento: '2027-01-10', valor: '5' }
  assert.deepEqual(lib.corpoDo(f, 'pagar'), { erro: 'Escolha a empresa.' })
  assert.deepEqual(lib.corpoDo({ ...f, company_id: 'e1' }, 'pagar'), { erro: 'Escolha o parceiro.' })
  assert.deepEqual(lib.corpoDo({ ...f, company_id: 'e1', agente_id: 'p1' }, 'receber'), { erro: 'Escolha a categoria.' })
  assert.ok('corpo' in lib.corpoDo({ ...f, agente_id: 'p1' }, 'pagar', { incluir: false }), 'o Editar não pede')
  const cheio = { ...f, company_id: 'e1', agente_id: 'p1', categoria_id: 'k1', centro_custo_id: 'cc1', numero_documento: '  NF 9 ', emissao: '2026-12-05', competencia: '2026-11', banco_id: 'b1' }
  assert.deepEqual(lib.corpoDo(cheio, 'pagar').corpo, {
    company_id: 'e1', categoria_id: 'k1', centro_custo_id: 'cc1', agente_id: 'p1', numero_documento: 'NF 9', emissao: '2026-12-05',
    competencia: '2026-11-01', vencimento: '2027-01-10', banco_id: 'b1', observacao: null, valor: '5.00',
  })
  assert.deepEqual(lib.corpoDo({ ...cheio, numero_documento: '9'.repeat(61) }, 'pagar'), { erro: 'O Nº do documento vai até 60 letras.' })
  assert.equal(lib.corpoDo({ ...cheio, competencia: '' }, 'pagar').corpo.competencia, null, 'vazio: o servidor calcula')
  // O Mês de referência digitado como texto (o Safari do Mac mostra o campo de mês como texto): mm/aaaa vale.
  assert.equal(lib.corpoDo({ ...cheio, competencia: '3/2027' }, 'pagar').corpo.competencia, '2027-03-01')
  assert.deepEqual(lib.corpoDo({ ...cheio, competencia: '13/2027' }, 'pagar'), { erro: 'Mês de referência inválido: use mm/aaaa.' })
  assert.deepEqual(lib.corpoDo({ ...cheio, competencia: 'dez' }, 'pagar'), { erro: 'Mês de referência inválido: use mm/aaaa.' })
  assert.equal(lib.lerMes('2026-12'), '2026-12')
  // O Mês de referência padrão: o da Emissão, senão o do Vencimento.
  assert.equal(lib.competenciaPadrao({ emissao: '2026-12-05', vencimento: '2027-01-10' }), '2026-12')
  assert.equal(lib.competenciaPadrao({ emissao: '', vencimento: '2027-01-10' }), '2027-01')
  // Editar: os campos novos e só o que mudou.
  const antes = lib.formularioDe(CONTAS()[0])
  assert.deepEqual([antes.company_id, antes.categoria_id, antes.numero_documento, antes.competencia, antes.banco_id], ['e1', 'k1', 'NF 77', '2026-12', 'b1'])
  const depois = { ...antes, categoria_id: 'k4', competencia: '2026-10', banco_id: '' }
  assert.deepEqual(lib.mudancasDa(antes, depois, lib.corpoDo(depois, 'pagar', { incluir: false }).corpo), { categoria_id: 'k4', competencia: '2026-10-01', banco_id: null })
}

// ─────────────── a tela
const icones = new Proxy({}, { get: (_, nome) => ({ render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const caixa = { inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('span', slots.default?.()) }
// O conteúdo do popover aparece (a barra filtra pelas caixas dele).
const conteudo = { inheritAttrs: true, setup: (_, { slots }) => () => Vue.h('div', slots.default?.()) }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: conteudo }
const montar = (nome, globais, requerer) => {
  const { descriptor, errors } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  assert.deepEqual(errors, [])
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports, ...Object.values(globais))
  return mod.exports.default
}
const requerer = (n) => {
  const achado = { vue: Vue, 'lucide-vue-next': icones, 'reka-ui': reka, '~/composables/useSelecaoLote': pecaLote, '~/lib/importacaoFiltros': filtrosLib, '~/lib/planilhaXlsx': xlsxLib, '~/lib/financeiroContas': lib }[n]
  if (n === '~/composables/useOrdemColunas') return pecaDaOrdem()
  if (!achado) throw new Error(`import inesperado: ${n}`)
  return achado
}
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }

// O relógio da prévia (300 ms) fica preso: o teste o dispara.
const relogios = new Map()
let relogioN = 0
const RELOGIO = {
  setTimeout: (fn, ms, ...a) => {
    if (ms !== 300) return setTimeout(fn, ms, ...a)
    const id = `previa-${++relogioN}`
    relogios.set(id, fn)
    return id
  },
  clearTimeout: (id) => { if (!relogios.delete(id)) clearTimeout(id) },
}
const dispararPrevia = () => { const fs = [...relogios.values()]; relogios.clear(); fs.forEach((f) => f()) }

async function tela({ tipo = 'pagar', admin = true, permissoes = {}, contas = CONTAS(), opcoes = OPCOES() } = {}) {
  const banco = { contas, chamadas: [], parceiroFalha: null }
  const api = async (url, { method = 'GET', body } = {}) => {
    banco.chamadas.push([method, url, ...(body ? [body] : [])])
    const base = `/api/financeiro/contas/${tipo}`
    if (method === 'GET' && url === base) return structuredClone(banco.contas)
    if (method === 'GET' && url === '/api/financeiro/contas/opcoes') return structuredClone(opcoes)
    if (method === 'GET' && url === '/api/centros-custo') return [{ id: 'cc1', nome: 'centro falso' }]
    if (method === 'POST' && url === `${base}/previa`) return [{ parcela: '—', vencimento: body.vencimento, valor: body.valor }]
    if (method === 'POST' && url === base) return [conta('nova', { ...body })]
    if (method === 'PATCH' && url.startsWith(`${base}/`)) return conta(url.split('/').at(-1), body)
    if (method === 'POST' && url === '/api/financeiro/parceiros') {
      if (banco.parceiroFalha) { const e = banco.parceiroFalha; banco.parceiroFalha = null; throw e }
      return { id: 'p9', nome: body.nome, ativo: true }
    }
    throw new Error(`rota de teste não prevista: ${method} ${url}`)
  }
  const globais = {
    useApi: () => ({ api }),
    useIsAdmin: () => Vue.ref(admin),
    useCan: (r, a) => Vue.computed(() => admin || permissoes[r]?.[a] === true),
    setTimeout: RELOGIO.setTimeout,
    clearTimeout: RELOGIO.clearTimeout,
  }
  document.body.innerHTML = '<div id="app"></div>'
  const app = Vue.createApp(montar('ContasTabela', globais, requerer), { tipo })
  for (const n of ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'LayoutColunasMenu', 'CopiarTexto', 'ContaPagoJanela']) app.component(n, montar(n, globais, requerer))
  // O NuxtLink de mentira não navega (o jsdom não tem rota).
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots, attrs }) => () => Vue.h('a', { ...attrs, href: p.to, onClick: (e) => e.preventDefault() }, slots.default?.()) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.mount('#app')
  await assentar()
  const $ = (s) => document.querySelector(s)
  const $$ = (s) => [...document.querySelectorAll(s)]
  const ids = () => $$('tr[data-conta]').map((l) => l.dataset.conta)
  const cel = (id, coluna) => $(`tr[data-conta="${id}"] td[data-coluna="${coluna}"]`)
  const txt = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
  const clicar = async (el) => { assert.ok(el, 'o elemento existe'); el.click(); await assentar() }
  const mudar = async (el, valor) => {
    assert.ok(el, 'o campo existe')
    el.value = valor
    el.dispatchEvent(new dom.window.Event(el.tagName === 'SELECT' || el.type === 'month' ? 'change' : 'input'))
    await assentar()
  }
  const janela = () => $('[data-janela="conta"]')
  const campo = (nome) => $(`[data-janela="conta"] [data-campo="${nome}"]`)
  const opcoesDe = (nome) => [...campo(nome).querySelectorAll('option')].map((o) => [o.value, o.textContent.trim()])
  return { banco, $, $$, ids, cel, txt, clicar, mudar, janela, campo, opcoesDe, fim: () => app.unmount() }
}

;(async () => {
  {
    // A Pagar: colunas, Situação, Mês de referência e Origem; abre em Em aberto.
    const t = await tela()
    const { $, $$, ids, cel, txt, clicar, janela } = t
    // M-1120: sem a coluna Categoria.
    assert.deepEqual($$('table.tabela-padrao thead th').slice(1).map(txt), ['Empresa', 'Centro de custo', 'Parceiro', 'PIX / conta', 'Histórico',
      'Nº do documento', 'Emissão', 'Mês de referência', 'Vencimento', 'Valor', 'Parcela', 'Situação', 'Origem', 'Pago'])
    assert.deepEqual(ids(), ['a1', 'a2', 'a3'], 'Em aberto')
    assert.deepEqual(['empresa', 'documento', 'competencia', 'situacao', 'origem'].map((k) => txt(cel('a1', k))),
      ['empresa falsa um', 'NF 77', 'dez/2026', 'Vencida', 'Compras · EL06'])
    assert.equal(cel('a1', 'categoria'), null)
    assert.equal(txt(cel('a2', 'situacao')), 'Vencendo hoje')
    assert.equal(cel('a1', 'situacao').innerHTML.replace(/<!---->/g, '').trim(), 'Vencida', 'só o texto, sem cor nem símbolo')
    // A Origem: o link da tela; a de lote antiga também; a fatura, "—" sem link.
    const ln = cel('a1', 'origem').querySelector('a[data-origem-link]')
    assert.equal(ln.getAttribute('href'), '/importacao?cat=lote')
    assert.equal(cel('a2', 'origem').querySelector('a').getAttribute('href'), '/importacao?cat=lote')
    assert.equal(txt(cel('a3', 'origem')), '—')
    assert.equal(cel('a3', 'origem').querySelector('a'), null)
    // Clicar no link não abre o Editar (a linha abriria); no celular também.
    await clicar(ln)
    assert.equal(janela(), null, 'o link não abre o Editar')
    await clicar($('[data-cartao="a1"] [data-campo="origem"] a[data-origem-link]'))
    assert.equal(janela(), null, 'no cartão também')
    await clicar(cel('a3', 'origem'))
    assert.ok(janela(), 'fora do link, a linha abre o Editar como sempre')
    await clicar([...janela().querySelectorAll('button')].find((b) => txt(b) === 'Cancelar'))
    // Pagas: a paga, com a Origem Reembolso levando à subaba Reembolsos.
    await clicar($('[data-estado-opcao="pagas"]'))
    assert.deepEqual(ids(), ['a4'])
    assert.equal(cel('a4', 'origem').querySelector('a').getAttribute('href'), '/erp-pedidos?subaba=reembolsos')
    assert.equal(txt(cel('a4', 'situacao')), 'Paga')
    await clicar($('[data-estado-opcao="todas"]'))
    assert.equal(ids().length, 4)

    // A barra: Em aberto | Pagas | Todas | Buscar | Centro de custo | Empresa | Categoria | Situação | Layout | …
    const barra = $('[data-barra-contas]').outerHTML
    const pos = ['data-estado', 'data-campo="busca-contas"', 'data-filtro-centro', 'data-filtro-empresa', 'data-filtro-categoria', 'data-filtro-situacao', 'data-acao="layout"', 'data-acao="excel"', 'data-acao="atualizar"', 'data-acao="incluir"']
      .map((m) => { const i = barra.indexOf(m); assert.ok(i >= 0, m); return i })
    assert.deepEqual([...pos].sort((a, b) => a - b), pos, 'a ordem da barra')
    assert.deepEqual(['centro', 'empresa', 'categoria', 'situacao'].map((k) => txt($(`[data-filtro-${k}]`))), ['Centro de custo', 'Empresa', 'Categoria', 'Situação'])
    // Situação ▾: desmarcar Vencida esconde a a1; o botão acende; é o mesmo filtro da coluna (Layout).
    const caixaDe = (menu, rotulo) => [...$(`[data-menu-${menu}]`).querySelectorAll('label')].find((l) => txt(l) === rotulo).querySelector('input')
    assert.deepEqual([...$('[data-menu-situacao]').querySelectorAll('label')].map(txt), ['Em aberto', 'Vencendo hoje', 'Vencida', 'Paga'])
    const vencida = caixaDe('situacao', 'Vencida')
    vencida.checked = false
    vencida.dispatchEvent(new dom.window.Event('change'))
    await assentar()
    assert.deepEqual(ids(), ['a2', 'a3', 'a4'])
    assert.match($('[data-filtro-situacao]').className, /bg-primary/)
    await clicar([...$('[data-menu-situacao]').querySelectorAll('button')].find((b) => txt(b) === 'Marcar todos'))
    assert.equal(ids().length, 4)
    // Empresa ▾ e Categoria ▾: as caixas da coluna (com "(em branco)").
    assert.deepEqual([...$('[data-menu-empresa]').querySelectorAll('label')].map(txt), ['empresa falsa dois', 'empresa falsa um', '(em branco)'])
    const branco = caixaDe('empresa', '(em branco)')
    branco.checked = false
    branco.dispatchEvent(new dom.window.Event('change'))
    await assentar()
    assert.deepEqual(ids(), ['a1', 'a2'])
    await clicar([...$('[data-menu-empresa]').querySelectorAll('button')].find((b) => txt(b) === 'Limpar'))
    assert.deepEqual(ids(), [])
    await clicar([...$('[data-menu-empresa]').querySelectorAll('button')].find((b) => txt(b) === 'Marcar todos'))
    const aluguel = caixaDe('categoria', 'Grupo Falso › Aluguel')
    aluguel.checked = false
    aluguel.dispatchEvent(new dom.window.Event('change'))
    await assentar()
    assert.deepEqual(ids(), ['a2', 'a3', 'a4'])
    t.fim()
  }
  {
    // Incluir: a janela em 2 colunas, as listas da /opcoes, os padrões e a Categoria sugerida.
    const t = await tela()
    const { $, $$, txt, clicar, mudar, janela, campo, opcoesDe, banco } = t
    await clicar($('[data-acao="incluir"]'))
    assert.ok(banco.chamadas.some(([m, u]) => m === 'GET' && u === '/api/financeiro/contas/opcoes'))
    assert.ok(!banco.chamadas.some(([, u]) => /\/api\/companies|\/api\/bancos|\/api\/financeiro\/agentes\//.test(u)), 'nem /api/companies nem /api/bancos/opcoes')
    // A ordem dos campos: Empresa | Parceiro; Categoria | Centro de custo; Valor | Nº do documento; Emissão | Mês de
    // referência; Vencimento | Conta financeira prevista; depois o Histórico.
    assert.deepEqual([...janela().querySelectorAll('[data-campos-conta] [data-campo]')].map((el) => el.dataset.campo),
      ['company_id', 'agente_id', 'categoria_id', 'centro_custo_id', 'valor', 'numero_documento', 'emissao', 'competencia', 'vencimento', 'banco_id'])
    assert.match(janela().querySelector('[data-campos-conta]').className, /\bgrid-cols-2\b/)
    const rotulos = txt(janela().querySelector('[data-campos-conta]'))
    for (const r of ['Empresa *', 'Parceiro *', 'Categoria *', 'Centro de custo *', 'Valor', 'Nº do documento', 'Emissão', 'Mês de referência', 'Vencimento *', 'Conta financeira prevista']) assert.ok(rotulos.includes(r), r)
    assert.ok(campo('observacao').closest('label').textContent.includes('Histórico'))
    // As listas: só da /opcoes; a Categoria só as que aparecem em Pagar (pagar e ambos; M-1116).
    assert.deepEqual(opcoesDe('company_id'), [['', '—'], ['e1', 'empresa falsa um'], ['e2', 'empresa falsa dois']])
    assert.deepEqual(opcoesDe('agente_id').map((o) => o[1]), ['—', 'parceiro alfa', 'parceiro beta', 'parceiro gama'])
    assert.deepEqual(opcoesDe('categoria_id').map((o) => o[0]), ['', 'k1', 'k3', 'k4'])
    // A Emissão com hoje (Brasília) e o Mês de referência atrás dela.
    const hoje = lib.hojeBrasilia()
    assert.equal(campo('emissao').value, hoje)
    assert.equal(campo('competencia').value, hoje.slice(0, 7))
    // Sem Empresa: a lista diz o que falta e a Conta financeira fica apagada.
    await mudar(campo('vencimento'), '2027-03-10')
    dispararPrevia(); await assentar()
    assert.equal(txt($('[data-previa-aviso]')), 'Escolha a empresa.')
    assert.equal(campo('banco_id').disabled, true)
    // Empresa: a Conta financeira só as dela.
    await mudar(campo('company_id'), 'e2')
    assert.equal(campo('banco_id').disabled, false)
    assert.deepEqual(opcoesDe('banco_id'), [['', '—'], ['b2', 'conta falsa dois']])
    await mudar(campo('banco_id'), 'b2')
    // Trocou a Empresa: a Conta financeira da outra sai.
    await mudar(campo('company_id'), 'e1')
    assert.equal(campo('banco_id').value, '')
    assert.deepEqual(opcoesDe('banco_id'), [['', '—'], ['b1', 'conta falsa um']])
    // O Parceiro traz a Categoria sugerida do modelo; outro parceiro troca; sem sugestão, esvazia.
    await mudar(campo('agente_id'), 'p1')
    assert.equal(campo('categoria_id').value, 'k1')
    await mudar(campo('agente_id'), 'p3')
    assert.equal(campo('categoria_id').value, 'k4')
    await mudar(campo('agente_id'), 'p2')
    assert.equal(campo('categoria_id').value, '')
    // Escolhida à mão: o Parceiro não apaga.
    await mudar(campo('categoria_id'), 'k3')
    await mudar(campo('agente_id'), 'p1')
    assert.equal(campo('categoria_id').value, 'k3', 'a escolha à mão fica')
    // O Mês de referência segue a Emissão; sem Emissão, o Vencimento; mudado à mão, fica.
    await mudar(campo('emissao'), '2026-10-15')
    assert.equal(campo('competencia').value, '2026-10')
    await mudar(campo('emissao'), '')
    assert.equal(campo('competencia').value, '2027-03')
    await mudar(campo('competencia'), '2026-08')
    await mudar(campo('emissao'), '2026-11-02')
    assert.equal(campo('competencia').value, '2026-08', 'mudado à mão, não segue mais')
    await mudar(campo('numero_documento'), 'NF 123')
    await mudar(campo('valor'), '99,90')
    // M-1120 (6): sem o Centro de custo, a Pagar não lança.
    dispararPrevia(); await assentar()
    assert.equal(txt($('[data-previa-aviso]')), 'Escolha o centro de custo.')
    await mudar(campo('centro_custo_id'), 'cc1')
    dispararPrevia(); await assentar()
    await clicar(janela().querySelector('[data-acao="salvar"]'))
    const post = banco.chamadas.find(([m, u]) => m === 'POST' && u === '/api/financeiro/contas/pagar')
    assert.deepEqual(post[2], {
      company_id: 'e1', categoria_id: 'k3', centro_custo_id: 'cc1', agente_id: 'p1', numero_documento: 'NF 123', emissao: '2026-11-02',
      competencia: '2026-08-01', vencimento: '2027-03-10', banco_id: null, observacao: null, valor: '99.90',
    })
    assert.equal(janela(), null, 'lançou e fechou')
    t.fim()
  }
  {
    // Editar a conta antiga (sem Empresa nem Categoria): salva sem elas e manda só o que mudou. M-1120 (5): na Pagar,
    // Empresa *, Categoria * e Centro de custo * também no Editar (são o que o Pago pede), sem obrigar no Salvar.
    const antiga = conta('v1', { agente_id: 'p2', agente: 'parceiro beta', vencimento: '2027-01-05', observacao: 'velha' })
    const t = await tela({ contas: [antiga] })
    const { $, txt, clicar, mudar, janela, campo, banco } = t
    await clicar($('tr[data-conta="v1"]'))
    const rotulos = txt(janela().querySelector('[data-campos-conta]'))
    for (const r of ['Empresa *', 'Categoria *', 'Centro de custo *']) assert.ok(rotulos.includes(r), r)
    assert.equal(campo('competencia').value, '2027-01', 'a conta sem Mês de referência mostra o do servidor')
    await mudar(campo('observacao'), 'nova')
    await clicar(janela().querySelector('[data-acao="salvar"]'))
    assert.deepEqual(banco.chamadas.filter(([m]) => m === 'PATCH'), [['PATCH', '/api/financeiro/contas/pagar/v1', { observacao: 'nova' }]])
    t.fim()
  }
  {
    // Editar com o que já saiu das listas (Empresa, Categoria, Conta financeira e Parceiro inativos): continuam.
    const c = conta('i1', {
      company_id: 'e9', empresa: 'empresa falsa antiga', categoria_id: 'k9', categoria: 'Categoria Falsa Inativa', banco_id: 'b9',
      conta_financeira: 'conta falsa inativa', agente_id: 'p9', agente: 'parceiro inativo', competencia: '2026-06-01', emissao: '2026-12-01',
    })
    const t = await tela({ contas: [c] })
    const { $, clicar, mudar, janela, campo, opcoesDe, banco } = t
    await clicar($('tr[data-conta="i1"]'))
    assert.equal(campo('company_id').value, 'e9')
    assert.deepEqual(opcoesDe('company_id').at(-1), ['e9', 'empresa falsa antiga'])
    assert.equal(campo('categoria_id').value, 'k9')
    assert.deepEqual(opcoesDe('categoria_id').at(-1), ['k9', 'Categoria Falsa Inativa'])
    assert.equal(campo('banco_id').value, 'b9')
    assert.deepEqual(opcoesDe('banco_id'), [['', '—'], ['b9', 'conta falsa inativa']])
    assert.equal(campo('agente_id').value, 'p9')
    assert.equal(campo('competencia').value, '2026-06', 'o Mês de referência mudado antes fica')
    // Mudar a Emissão não arrasta o Mês de referência que já era diferente do padrão.
    await mudar(campo('emissao'), '2026-12-02')
    assert.equal(campo('competencia').value, '2026-06')
    // Trocar o Parceiro não mexe na Categoria que a conta já tem.
    await mudar(campo('agente_id'), 'p1')
    assert.equal(campo('categoria_id').value, 'k9')
    await clicar(janela().querySelector('[data-acao="salvar"]'))
    assert.deepEqual(banco.chamadas.filter(([m]) => m === 'PATCH').map((c) => c[2]), [{ agente_id: 'p1', emissao: '2026-12-02' }])
    t.fim()
  }
  {
    // O (+) do Parceiro: só o administrador; inclui pelo nome (minúsculas) e volta com ele escolhido.
    const t = await tela()
    const { $, txt, clicar, mudar, janela, campo, opcoesDe, banco } = t
    await clicar($('[data-acao="incluir"]'))
    await clicar(janela().querySelector('[data-acao="incluir-parceiro"]'))
    const mini = $('[data-janela="parceiro"]')
    assert.ok(mini, 'a janelinha abriu')
    assert.equal(txt(mini.querySelector('h3')), 'Incluir parceiro')
    await clicar(mini.querySelector('[data-acao="confirmar-parceiro"]'))
    assert.equal(txt(mini.querySelector('[data-erro-parceiro]')), 'Digite o nome do parceiro.')
    const nome = mini.querySelector('[data-campo="nome-parceiro"]')
    await mudar(nome, 'Parceiro NOVO Falso')
    assert.equal(nome.value, 'parceiro novo falso', 'em minúsculas')
    banco.parceiroFalha = Object.assign(new Error('x'), { data: { detail: { code: 'nome_repetido', mensagem: 'Já existe um parceiro com este nome.' } } })
    await clicar(mini.querySelector('[data-acao="confirmar-parceiro"]'))
    assert.equal(txt($('[data-erro-parceiro]')), 'Já existe um parceiro com este nome.')
    await clicar($('[data-janela="parceiro"] [data-acao="confirmar-parceiro"]'))
    assert.deepEqual(banco.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/financeiro/parceiros').at(-1), ['POST', '/api/financeiro/parceiros', { nome: 'parceiro novo falso' }])
    assert.equal($('[data-janela="parceiro"]'), null, 'fechou')
    assert.equal(campo('agente_id').value, 'p9', 'volta com ele escolhido')
    assert.deepEqual(opcoesDe('agente_id').map((o) => o[1]), ['—', 'parceiro alfa', 'parceiro beta', 'parceiro gama', 'parceiro novo falso'])
    t.fim()
    // Quem não é administrador (com Editar da Pagar): sem o (+).
    const n = await tela({ admin: false, permissoes: { financeiro_pagar: { view: true, edit: true } } })
    await n.clicar(n.$('[data-acao="incluir"]'))
    assert.ok(n.janela())
    assert.equal(n.janela().querySelector('[data-acao="incluir-parceiro"]'), null)
    n.fim()
  }
  {
    // A Receber: Em aberto | Recebidas | Todas (abre em Em aberto), sem PIX e sem Pago; a Categoria só as que aparecem
    // em Receber (receber e ambos; M-1116).
    const r = conta('r1', { tipo: 'receber', situacao: 'vencida', vencimento: '2026-12-01', origem: 'comissao', origem_rotulo: 'Comissão' })
    const t = await tela({ tipo: 'receber', contas: [r] })
    const { $, $$, ids, cel, txt, clicar, campo, opcoesDe } = t
    assert.deepEqual($$('[data-estado] button').map(txt), ['Em aberto1', 'Recebidas0', 'Todas'])
    assert.equal($('[data-estado-opcao="abertas"]').getAttribute('aria-pressed'), 'true')
    assert.deepEqual($$('table.tabela-padrao thead th').slice(1).map(txt), ['Empresa', 'Categoria', 'Centro de custo', 'Parceiro', 'Histórico', 'Nº do documento',
      'Emissão', 'Mês de referência', 'Vencimento', 'Valor', 'Parcela', 'Situação', 'Origem'])
    assert.deepEqual(ids(), ['r1'])
    assert.equal(cel('r1', 'origem').querySelector('a').getAttribute('href'), '/pricing/comissao')
    await clicar($('[data-estado-opcao="pagas"]'))
    assert.equal(txt($('[data-vazio]')), 'Nenhuma conta recebida.')
    await clicar($('[data-acao="incluir"]'))
    assert.deepEqual(opcoesDe('categoria_id').map((o) => o[0]), ['', 'k2', 'k3'])
    assert.equal(campo('categoria_id').closest('label').textContent.includes('*'), true)
    // M-1120: a Receber como era — o Centro de custo sem asterisco; no Editar, nenhum dos três.
    assert.equal(campo('centro_custo_id').closest('label').textContent.includes('*'), false)
    await clicar([...t.janela().querySelectorAll('button')].find((b) => txt(b) === 'Cancelar'))
    await clicar($('[data-estado-opcao="todas"]'))
    await clicar($('tr[data-conta="r1"]'))
    for (const k of ['company_id', 'categoria_id', 'centro_custo_id']) assert.equal(campo(k).closest('label').textContent.includes('*'), false, k)
    t.fim()
  }
  console.log('financeiro-contas-m1102: ok')
})().catch((e) => { console.error(e); process.exit(1) })
