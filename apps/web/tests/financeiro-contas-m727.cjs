// Run from apps/web: node tests/financeiro-contas-m727.cjs
// M-727 (Prévia 137, 10/12/2026): Financeiro › Contas — abas Pagar | Receber. A tabela de verdade
// (components/ContasTabela.vue, script e template) com a API de mentira, a peça da M-550 e o Layout
// comum (LayoutColunasMenu) de verdade. Trava:
//  - o menu: um item só, "Contas" (só administrador), com a bolinha; as abas Pagar (com a bolinha) e
//    Receber; os endereços antigos (/financeiro/contas-a-pagar, /financeiro/contas-a-receber e
//    /faturas) levam à aba certa;
//  - as colunas (caixinha, Centro de custo, Fornecedor/Cliente, Observação, Emissão, Vencimento,
//    Valor e Parcela; sem Status), vazio = "—"; na Pagar, também PIX / conta e Pago (15/12/2026, o
//    teste próprio é o conta-paga-1512.cjs);
//  - a barra: Buscar conta… | Centro de custo | Layout | Excel | Atualizar | + Incluir e, à direita,
//    "N contas · N selecionadas";
//  - o Filtrar da Parcela com os tipos Frequência, Parcelamento e Só conta;
//  - Incluir: a lista que será lançada vem do servidor (POST …/previa) e o POST leva o corpo limpo;
//    editar: o PATCH só o que mudou; quem não é administrador: + Incluir desligado e a linha não abre;
//  - Receber: a mesma tela com Cliente e a rota dele.
// M-1102 (18/12/2026): as colunas da conta completa (Empresa, Categoria, Histórico, Nº do documento, Mês de
// referência, Situação, Origem), o Em aberto | Pagas | Todas também na Receber, os filtros da barra e a janela com
// Empresa e Categoria (obrigatórias no Incluir) e as listas da /opcoes. O teste próprio: financeiro-contas-m1102.cjs.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { nav, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const filtrosLib = {}
new Function('exports', 'require', transpile(ler('lib/importacaoFiltros.ts')))(filtrosLib, require)
const imobLib = {}
new Function('exports', 'require', transpile(ler('lib/imobilizado.ts')))(imobLib, require)
const xlsxLib = {}
new Function('exports', 'require', transpile(ler('lib/planilhaXlsx.ts')))(xlsxLib, require)
const lib = {}
new Function('exports', 'require', transpile(ler('lib/financeiroContas.ts')))(lib, (n) => ({
  '~/lib/imobilizado': imobLib, '~/lib/importacaoFiltros': filtrosLib, '~/lib/planilhaXlsx': xlsxLib,
})[n] ?? require(n))

const CONTAS = () => [
  { id: 'c1', tipo: 'pagar', centro_custo_id: 'cc1', centro_custo: 'Celular', agente_id: 'f1', agente: 'parceiro um', observacao: 'site-falso.example', emissao: null, vencimento: '2026-12-18', valor: '59.90', parcela: '—', parcela_tipo: 'so_conta', parcela_numero: null, parcela_total: null, frequencia: null, grupo_id: null, origem: 'fatura', created_at: '', updated_at: '' },
  { id: 'c2', tipo: 'pagar', centro_custo_id: null, centro_custo: null, agente_id: 'f2', agente: 'parceiro dois', observacao: 'endereço fiscal: rua falsa - tatuapé (SP)\nlinha 2', emissao: '2026-12-01', vencimento: '2027-01-05', valor: '1152.90', parcela: '1/12', parcela_tipo: 'parcelamento', parcela_numero: 1, parcela_total: 12, frequencia: null, grupo_id: 'g1', origem: null, created_at: '', updated_at: '' },
  { id: 'c3', tipo: 'pagar', centro_custo_id: null, centro_custo: null, agente_id: 'f3', agente: 'parceiro tres', observacao: null, emissao: null, vencimento: '2027-01-10', valor: null, parcela: 'Pagamento mensal · jan.27', parcela_tipo: 'frequencia', parcela_numero: 1, parcela_total: 12, frequencia: 'mensal', grupo_id: 'g2', origem: null, created_at: '', updated_at: '' },
]

// M-1120 (19/12/2026): a Pagar sem a coluna Categoria (a Receber fica com ela).
const PAGAR_COLUNAS = ['Empresa', 'Centro de custo', 'Parceiro', 'PIX / conta', 'Histórico', 'Nº do documento', 'Emissão', 'Mês de referência', 'Vencimento', 'Valor', 'Parcela', 'Situação', 'Origem', 'Pago']
const RECEBER_COLUNAS = ['Empresa', 'Categoria', 'Centro de custo', 'Parceiro', 'Histórico', 'Nº do documento', 'Emissão', 'Mês de referência', 'Vencimento', 'Valor', 'Parcela', 'Situação', 'Origem']
// A Empresa e a Categoria (obrigatórias no Incluir, M-1102) e o Centro de custo (na Pagar, M-1120).
const O = { company_id: 'e1', categoria_id: 'k1', centro_custo_id: 'cc1' }
const SEM = { company_id: null, categoria_id: null, numero_documento: null, competencia: null, banco_id: null }

// ─────────────── a lib: textos, Filtrar, Excel e o formulário
{
  // M-1102 (1): Empresa | Categoria | Centro de custo | Parceiro | PIX / conta | Histórico | Nº do documento | Emissão |
  // Mês de referência | Vencimento | Valor | Parcela | Situação | Origem | Pago; a Receber sem PIX e sem Pago.
  assert.deepEqual(lib.colunasDa('pagar').map((c) => c.rotulo), PAGAR_COLUNAS)
  assert.deepEqual(lib.colunasDa('receber').map((c) => c.rotulo), RECEBER_COLUNAS)
  assert.deepEqual(lib.colunasDa('pagar').map((c) => c.chave).filter((k) => ['agente', 'observacao'].includes(k)), ['agente', 'observacao'], 'as chaves de antes ficam (o Layout guardado)')
  const [c1, c2, c3] = CONTAS()
  assert.equal(lib.celula(c1, 'parcela'), '—', 'Só conta = "—"')
  assert.equal(lib.celula(c1, 'emissao'), '—')
  assert.equal(lib.celula(c2, 'valor'), '1.152,90')
  assert.equal(lib.celula(c2, 'vencimento'), '05/01/2027')
  assert.equal(lib.celula(c3, 'valor'), '—')
  // A Parcela: os três tipos primeiro, depois os textos (sem o "—" da Só conta), na ordem dos tipos
  // e, dentro do tipo, pelo vencimento (não A–Z: "dez.26" antes de "abr.27"; "1/12" antes de "2/12").
  assert.deepEqual(lib.opcoesDaColuna(CONTAS(), 'parcela').map((o) => o.rotulo), ['Frequência', 'Parcelamento', 'Só conta', 'Pagamento mensal · jan.27', '1/12'])
  const mais = [
    ...CONTAS(),
    { ...CONTAS()[2], id: 'c4', vencimento: '2027-04-10', parcela: 'Pagamento mensal · abr.27' },
    { ...CONTAS()[2], id: 'c5', vencimento: '2026-12-10', parcela: 'Pagamento mensal · dez.26' },
    { ...CONTAS()[1], id: 'c6', vencimento: '2027-02-05', parcela: '2/12', parcela_numero: 2 },
    { ...CONTAS()[1], id: 'c7', vencimento: '2026-11-05', parcela: '1/12', grupo_id: 'g0' },
  ]
  assert.deepEqual(lib.opcoesDaColuna(mais, 'parcela').slice(3).map((o) => o.rotulo), ['Pagamento mensal · dez.26', 'Pagamento mensal · jan.27', 'Pagamento mensal · abr.27', '1/12', '2/12'])
  assert.equal(lib.passaFiltro(c3, 'parcela', ['tipo:frequencia']), false)
  assert.equal(lib.passaFiltro(c2, 'parcela', ['tipo:frequencia']), true)
  assert.equal(lib.passaFiltro(c1, 'parcela', ['tipo:so_conta']), false)
  assert.equal(lib.passaFiltro(c2, 'parcela', ['1/12']), false)
  assert.equal(lib.passaFiltro(c1, 'parcela', ['1/12']), true, 'desmarcar um texto não esconde a Só conta')
  // Datas e valores na ordem deles (não A–Z); "(em branco)" no fim.
  assert.deepEqual(lib.opcoesDaColuna(CONTAS(), 'valor').map((o) => o.rotulo), ['59,90', '1.152,90', '(em branco)'])
  assert.deepEqual(lib.opcoesDaColuna(CONTAS(), 'vencimento').map((o) => o.rotulo), ['18/12/2026', '05/01/2027', '10/01/2027'])
  assert.equal(lib.passaFiltro(c3, 'valor', ['']), false, '(em branco)')
  assert.equal(lib.passaBuscaConta(c2, 'TATUAPE'), true, 'busca sem acento e sem caixa')
  assert.equal(lib.passaBuscaConta(c1, 'tatuape'), false)
  // Excel: datas como data, Valor como número, vazio = vazio.
  const ex = lib.linhasExcel([c1, c3], lib.colunasDa('pagar'))
  assert.deepEqual(ex[0], PAGAR_COLUNAS)
  assert.deepEqual(ex[1], [null, 'Celular', 'parceiro um', null, 'site-falso.example', null, null, null, { data: '2026-12-18' }, 59.9, null, null, null, null])
  assert.deepEqual(ex[2], [null, null, 'parceiro tres', null, null, null, null, null, { data: '2027-01-10' }, null, 'Pagamento mensal · jan.27', null, null, null])
  assert.equal(lib.nomeArquivoExcel('receber', '2026-12-10'), 'contas-a-receber-2026-12-10.xlsx')
  assert.deepEqual(lib.totalDa(CONTAS()), { reais: 'R$ 1.212,80', semValor: 1 })
  // O formulário → o corpo.
  const f = { ...lib.formularioVazio(), ...O, agente_id: 'f1', vencimento: '2026-12-18', valor: '1.500,00', observacao: '  x  ' }
  assert.deepEqual(lib.corpoDo(f, 'pagar'), { corpo: { ...SEM, ...O, agente_id: 'f1', emissao: null, vencimento: '2026-12-18', observacao: 'x', valor: '1500.00' } })
  // M-1120 (6): sem Centro de custo, a Pagar recusa no Incluir (depois da Categoria); a Receber e o Editar, não.
  assert.deepEqual(lib.corpoDo({ ...f, centro_custo_id: '' }, 'pagar'), { erro: 'Escolha o centro de custo.' })
  assert.deepEqual(lib.corpoDo({ ...f, centro_custo_id: '', categoria_id: '' }, 'pagar'), { erro: 'Escolha a categoria.' })
  assert.equal(lib.corpoDo({ ...f, centro_custo_id: '' }, 'receber').corpo.centro_custo_id, null)
  assert.equal(lib.corpoDo({ ...f, centro_custo_id: '' }, 'pagar', { incluir: false }).corpo.centro_custo_id, null)
  assert.deepEqual(lib.corpoDo({ ...f, repeticao: 'frequencia', frequencia: 'semanal' }, 'pagar').corpo.repeticao, { frequencia: 'semanal' })
  assert.deepEqual(lib.corpoDo({ ...f, repeticao: 'parcelamento', parcelas: '3', valor_e: 'parcela' }, 'pagar').corpo.repeticao, { parcelamento: { parcelas: 3, intervalo: 'mensal', valor_e: 'parcela' } })
  assert.deepEqual(lib.corpoDo({ ...f, agente_id: '' }, 'receber'), { erro: 'Escolha o parceiro.' })
  assert.deepEqual(lib.corpoDo({ ...f, vencimento: '', repeticao: 'frequencia' }, 'pagar'), { erro: 'Digite o 1º vencimento.' })
  assert.deepEqual(lib.corpoDo({ ...f, repeticao: 'parcelamento', parcelas: '1' }, 'pagar'), { erro: 'O nº de parcelas vai de 2 a 120.' })
  assert.deepEqual(lib.corpoDo({ ...f, repeticao: 'parcelamento', valor: '' }, 'pagar'), { erro: 'Digite o valor para parcelar.' })
  assert.equal(lib.corpoDo({ ...f, valor: '' }, 'pagar').corpo.valor, null, 'Só conta pode ficar sem valor')
  // A Pagar aceita zero e negativo (crédito), como a Contas a pagar de antes; a Receber, não.
  assert.equal(lib.corpoDo({ ...f, valor: '0' }, 'pagar').corpo.valor, '0.00')
  assert.equal(lib.corpoDo({ ...f, valor: '-14,10' }, 'pagar').corpo.valor, '-14.10')
  assert.deepEqual(lib.corpoDo({ ...f, valor: '0' }, 'receber'), { erro: 'O valor deve ser maior que zero.' })
  assert.deepEqual(lib.corpoDo({ ...f, valor: '-1' }, 'receber'), { erro: 'O valor deve ser maior que zero.' })
  // A Receber pede o valor (como a Contas a receber de antes); a Pagar, não.
  assert.deepEqual(lib.corpoDo({ ...f, valor: '  ' }, 'receber'), { erro: 'Digite o valor.' })
  // Até 12 dígitos antes da vírgula (o que o servidor guarda), com a frase da tela de antes.
  assert.equal(lib.corpoDo({ ...f, valor: '999.999.999.999,99' }, 'receber').corpo.valor, '999999999999.99')
  assert.equal(lib.corpoDo({ ...f, valor: '-999999999999,99' }, 'pagar').corpo.valor, '-999999999999.99')
  for (const tipo of ['pagar', 'receber']) {
    assert.deepEqual(lib.corpoDo({ ...f, valor: '1.000.000.000.000,00' }, tipo), { erro: 'O valor máximo é R$ 999.999.999.999,99.' })
  }
  assert.deepEqual(lib.corpoDo({ ...f, valor: '-1000000000000' }, 'pagar'), { erro: 'O valor máximo é R$ 999.999.999.999,99.' })
  assert.deepEqual(lib.corpoDo({ ...f, valor: '-14,10', repeticao: 'parcelamento' }, 'pagar'), { erro: 'Para parcelar, o valor deve ser maior que zero.' })
  assert.deepEqual(lib.FREQUENCIAS.map((x) => [x.rotulo, x.contas]), [['Semanal', 52], ['Quinzenal', 24], ['Mensal', 12], ['Semestral', 2], ['Anual', 1]])
  // Editar: só o que mudou.
  const a = lib.formularioDe(CONTAS()[1])
  assert.equal(a.valor, '1.152,90')
  const d = { ...a, observacao: 'nova' }
  assert.deepEqual(lib.mudancasDa(a, d, lib.corpoDo(d, 'pagar', { incluir: false }).corpo), { observacao: 'nova' })
}

// ─────────────── o menu, as abas, a página e os endereços antigos
// M-728 (10/12/2026): + a aba Gerente (a tela dela em contas-gerente-resumo-m728.cjs).
// M-800 (11/12/2026): Gerente em 1º (e é ele que abre), as outras em A–Z.
// M-805 (11/12/2026): + a aba Consórcio (tests/contas-consorcio-m805.cjs): Gerente | Consórcio | Pagar | Receber.
{
  assert.deepEqual(nav.TABS_CONTAS.map((t) => [t.label, t.to, !!t.adminOnly, t.ponto ?? null, t.resource ?? null]), [
    ['Gerente', '/financeiro/contas/gerente', true, null, null],
    ['Consórcio', '/financeiro/contas/consorcio', false, null, 'financeiro_consorcio'],
    // M-974 (Prévia 172, 16/12/2026): Pagar e Receber pela caixinha do grupo; o Gerente segue do administrador.
    ['Pagar', '/financeiro/contas/pagar', false, 'contas', 'financeiro_pagar'],
    ['Receber', '/financeiro/contas/receber', false, null, 'financeiro_receber'],
  ])
  assert.equal(nav.allowedTabs(nav.TABS_CONTAS, { role: 'user', permissions: { faturas: { view: true } } }).length, 0, 'sem a caixinha, nada')
  const abas = (permissions) => nav.allowedTabs(nav.TABS_CONTAS, { role: 'user', permissions }).map((t) => t.label)
  assert.deepEqual(abas({ financeiro_pagar: { view: true } }), ['Pagar'])
  assert.deepEqual(abas({ financeiro_receber: { view: true }, financeiro_consorcio: { view: true } }), ['Consórcio', 'Receber'])
  assert.deepEqual(nav.allowedTabs(nav.TABS_CONTAS, { role: 'admin', permissions: {} }).map((t) => t.label), ['Gerente', 'Consórcio', 'Pagar', 'Receber'])
  const menu = ler('components/AppSidebar.vue')
  // O item Contas leva à 1ª aba da fileira que a pessoa vê (o administrador ao Gerente).
  assert.match(menu, /to: allowedTabs\(TABS_CONTAS, auth\.user\)\[0\]\?\.to \?\? '\/financeiro\/contas\/consorcio',\s*label: 'Contas', icon: ReceiptText, resource: 'financeiro_consorcio', tambemCom: \['financeiro_pagar', 'financeiro_receber'\],\s*soComPermissao: true, match: \['\/financeiro\/contas'\],/)
  assert.doesNotMatch(menu, /label: 'Contas a (pagar|receber)'/)
  assert.match(menu, /'\/api\/financeiro\/contas\/vencendo-count'/)
  assert.match(menu, /useState<number>\('davinci\.pendentes\.contas'/)
  const pagina = ler('pages/financeiro/contas.vue')
  assert.match(pagina, /path: '\/financeiro\/contas\/:aba\(gerente\|consorcio\|pagar\|receber\)\?'/)
  assert.match(pagina, /if \(u\?\.role === 'admin'\) return to\.params\.aba \? undefined : leva\('\/financeiro\/contas\/gerente'\)/)
  assert.match(pagina, /<RouteTabs :tabs="TABS_CONTAS" mesmo-com-uma \/>/)
  assert.match(pagina, /<ContasTabela v-else :key="aba" :tipo="aba" \/>/)
  // Sem a senha extra das telas de antes (decisão do Eduardo, 10/12): nem a página nem a tabela.
  assert.doesNotMatch(pagina, /FinanceiroContasAcesso|useAcessoValuation/)
  assert.doesNotMatch(ler('components/ContasTabela.vue'), /useFinanceiroContasApi|FinanceiroBloquear|valuation/i)
  for (const [arquivo, destino] of [
    ['pages/financeiro/contas-a-pagar.vue', '/financeiro/contas/pagar'],
    ['pages/financeiro/contas-a-receber.vue', '/financeiro/contas/receber'],
    ['pages/faturas.vue', '/financeiro/contas/pagar'],
  ]) {
    const f = ler(arquivo)
    assert.ok(f.includes(`navigateTo({ path: '${destino}', query: to.query, hash: to.hash }, { replace: true })`), arquivo)
    // M-974: sem o 'admin' antes de levar (a Contas confere a caixinha da aba).
    assert.doesNotMatch(f, /'admin'/, arquivo)
  }
  const nomes = ler('../api/app/historico/nomes.py')
  for (const linha of [
    '"/financeiro/contas/pagar": "Financeiro › Contas › Pagar"',
    '"/financeiro/contas/receber": "Financeiro › Contas › Receber"',
    '"/financeiro/contas/gerente": "Financeiro › Contas › Gerente"',
    '"/api/financeiro/contas/pagar": "Financeiro › Contas › Pagar"',
    '"Financeiro › Contas a pagar": "Financeiro › Contas › Pagar"',
    '"financeiro_contas": "Conta (Financeiro › Contas)"',
  ]) assert.ok(nomes.includes(linha), linha)
}

// ─────────────── a tabela por SSR
const ARQUIVO = 'components/ContasTabela.vue'
const { descriptor, errors } = parse(ler(ARQUIVO), { filename: 'ContasTabela.vue' })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'contas' })
const template = compileTemplate({ source: descriptor.template.content, filename: 'ContasTabela.vue', id: 'contas', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { setup: () => () => null } }
const requererComp = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote, 'reka-ui': reka, '~/lib/importacaoFiltros': filtrosLib })[n] ?? require(n)
const COMPONENTES = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'LayoutColunasMenu', 'FinanceiroBloquear', 'CopiarTexto'].map((nome) => {
  const { descriptor: d } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(compileScript(d, { id: nome, inlineTemplate: true }).content))(requererComp, mod, mod.exports)
  return [nome, mod.exports.default]
}))

const PREVIA = [
  { parcela: '1/3', vencimento: '2027-01-31', valor: '33.33' },
  { parcela: '2/3', vencimento: '2027-02-28', valor: '33.33' },
  { parcela: '3/3', vencimento: '2027-03-31', valor: '33.34' },
]

// O relógio da prévia (300 ms depois da última tecla) fica preso: o teste o dispara na hora certa,
// sem depender da velocidade da máquina. Os outros relógios correm normais.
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

async function tabela({ tipo = 'pagar', admin = true, contas = CONTAS(), permissoes = {} } = {}) {
  const chamadas = []
  const servidor = { previaFalha: null } // um erro para o próximo /previa (rede, 502…)
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
    if (url.endsWith('/previa') && servidor.previaFalha) {
      const e = servidor.previaFalha
      servidor.previaFalha = null
      throw e
    }
    if (method === 'GET' && url === `/api/financeiro/contas/${tipo}`) return structuredClone(contas)
    if (method === 'GET' && url === '/api/centros-custo') return [{ id: 'cc1', nome: 'Celular' }]
    // M-1102 (8): as listas da janela pela /opcoes.
    if (method === 'GET' && url === '/api/financeiro/contas/opcoes') {
      return {
        empresas: [{ id: 'e1', nome: 'empresa falsa' }],
        // M-1116: a aba escolhe pelo "Aparece em" do tipo da categoria (vem do servidor).
        categorias: [{ id: 'k1', nome: 'Grupo › Aluguel', grupo_id: 'k0', aparece_em: 'pagar' }, { id: 'k2', nome: 'Vendas', grupo_id: null, aparece_em: 'receber' }],
        contas_financeiras: [],
        parceiros: [{ id: 'f1', nome: 'parceiro um', modelo_categoria_id: null }],
      }
    }
    if (url.endsWith('/previa')) return structuredClone(PREVIA)
    return []
  }
  const globais = {
    setTimeout: RELOGIO.setTimeout,
    clearTimeout: RELOGIO.clearTimeout,
    useApi: () => ({ api }),
    useIsAdmin: () => Vue.ref(admin),
    // M-974: a regra do useCan (o administrador pode tudo; os outros, a caixinha).
    useCan: (r, a) => Vue.computed(() => admin || permissoes[r]?.[a] === true),
  }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, onMounted: (f) => f() }
    if (n === 'lucide-vue-next') return icones
    if (n === 'reka-ui') return reka
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/composables/useOrdemColunas') return pecaDaOrdem()
    if (n === '~/lib/importacaoFiltros') return filtrosLib
    if (n === '~/lib/planilhaXlsx') return xlsxLib
    if (n === '~/lib/financeiroContas') return lib
    throw new Error(`import inesperado: ${n}`)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = mod.exports.default.setup({ tipo }, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const p = Vue.proxyRefs(cru)
  const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    app.config.warnHandler = () => {}
    for (const [nome, c] of Object.entries(COMPONENTES)) app.component(nome, c)
    app.component('NuxtLink', { props: ['to'], setup: (pp, { slots }) => () => Vue.h('a', { href: pp.to }, slots.default?.()) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { p, chamadas, html, assentar, servidor }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabelaDe = (h) => h.slice(h.indexOf('<table class="tabela-padrao'), h.indexOf('</table>', h.indexOf('<table class="tabela-padrao')))
const titulos = (h) => [...tabelaDe(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const linhas = (h) => [...tabelaDe(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((m) => [...m[0].matchAll(/<td\b[^>]*data-coluna="(?!selecao)[^"]*"[^>]*>([\s\S]*?)<\/td>/g)].map((c) => texto(c[1])))

;(async () => {
  {
    const { html, chamadas, p, assentar, servidor } = await tabela()
    const h = await html()
    assert.deepEqual(chamadas, [['GET', '/api/financeiro/contas/pagar']])
    assert.deepEqual(titulos(h), ['', ...PAGAR_COLUNAS])
    // As contas de antes (sem Empresa, Categoria, Nº do documento, Mês de referência nem origem com rótulo): "—".
    assert.deepEqual(linhas(h), [
      ['—', 'Celular', 'parceiro um', '—', 'site-falso.example', '—', '—', '—', '18/12/2026', '59,90', '—', '—', '—', 'Pago'],
      ['—', '—', 'parceiro dois', '—', 'endereço fiscal: rua falsa - tatuapé (SP) linha 2', '—', '01/12/2026', '—', '05/01/2027', '1.152,90', '1/12', '—', '—', 'Pago'],
      ['—', '—', 'parceiro tres', '—', '—', '—', '—', '—', '10/01/2027', '—', 'Pagamento mensal · jan.27', '—', '—', 'Pago'],
    ])
    assert.doesNotMatch(texto(tabelaDe(h)), /Status|dias/, 'Status (dias) saiu')
    // A barra, na ordem do pedido; à direita o contador.
    const barra = h.slice(h.indexOf('data-barra-contas'))
    const pos = ['data-estado', 'data-campo="busca-contas"', 'data-filtro-centro', 'data-filtro-empresa', 'data-filtro-categoria', 'data-filtro-situacao', 'data-acao="layout"', 'data-acao="excel"', 'data-acao="atualizar"', 'data-acao="incluir"', 'data-acao="selecionar-todos"', 'data-acao="excluir-selecionados"', 'data-contador']
      .map((m) => { const i = barra.indexOf(m); assert.ok(i >= 0, m); return i })
    assert.deepEqual([...pos].sort((a, b) => a - b), pos, 'ordem da barra')
    assert.match(h, /placeholder="Buscar conta…"/)
    assert.match(texto(h), /3 contas · 0 selecionadas/)
    assert.doesNotMatch(barra.slice(0, barra.indexOf('data-acao="incluir"') + 200), /Só administrador/)
    assert.doesNotMatch(barra, /data-acao="bloquear"|Bloquear/, 'sem o Bloquear da senha extra')

    // O Filtrar da Parcela: desmarcar Frequência esconde a parceiro tres.
    p.filtrar('parcela', ['tipo:frequencia'])
    assert.deepEqual(p.visiveis.map((c) => c.id), ['c1', 'c2'])
    p.filtrar('parcela', [])
    // O Centro de custo da barra mexe no mesmo filtro da coluna.
    p.marcarCentro('', false)
    assert.deepEqual(p.visiveis.map((c) => c.id), ['c1'])
    assert.equal(p.filtroCentro, true)
    p.marcarCentro('', true)
    assert.equal(p.visiveis.length, 3)
    p.busca = 'parceiro tres'
    assert.deepEqual(p.visiveis.map((c) => c.id), ['c3'])
    p.busca = ''

    // Incluir com Parcelamento: a lista do servidor antes de lançar; o POST leva o corpo limpo.
    p.abrir(null)
    await assentar()
    assert.ok(chamadas.some((c) => c[1] === '/api/centros-custo') && chamadas.some((c) => c[1] === '/api/financeiro/contas/opcoes'))
    assert.ok(!chamadas.some((c) => c[1].startsWith('/api/financeiro/agentes/')), 'a lista do Parceiro vem da /opcoes')
    // A Emissão nasce com hoje (Brasília) e o Mês de referência a segue.
    const hoje = lib.hojeBrasilia()
    assert.equal(p.form.emissao, hoje)
    assert.equal(p.form.competencia, hoje.slice(0, 7))
    assert.equal(p.rotuloVencimento, 'Vencimento')
    p.marcarRepeticao('parcelamento', true)
    p.marcarRepeticao('frequencia', true)
    assert.equal(p.form.repeticao, 'frequencia', 'um de cada vez')
    p.marcarRepeticao('parcelamento', true)
    assert.equal(p.rotuloVencimento, '1º vencimento')
    Object.assign(p.form, { company_id: 'e1', agente_id: 'f1', centro_custo_id: 'cc1', vencimento: '2027-01-31', valor: '100,00', parcelas: '3', valor_e: 'total' })
    p.mudarCategoria('k1') // escolhida à mão: o Parceiro (sem Categoria sugerida) não apaga
    await p.atualizarPrevia()
    const corpo = { ...SEM, ...O, centro_custo_id: 'cc1', agente_id: 'f1', emissao: hoje, competencia: `${hoje.slice(0, 7)}-01`, vencimento: '2027-01-31', observacao: null, valor: '100.00', repeticao: { parcelamento: { parcelas: 3, intervalo: 'mensal', valor_e: 'total' } } }
    assert.deepEqual(chamadas.at(-1), ['POST', '/api/financeiro/contas/pagar/previa', corpo])
    assert.equal(p.previa.length, 3)
    const hj = await html()
    const janela = hj.slice(hj.indexOf('data-janela="conta"'))
    assert.match(texto(janela), /Incluir conta a pagar/)
    assert.match(texto(janela), /Contas que serão lançadas : 3 · total R\$ 100,00/)
    assert.match(texto(janela), /1\/3 31\/01\/2027 33,33 2\/3 28\/02\/2027 33,33 3\/3 31\/03\/2027 33,34/)
    assert.match(texto(janela), /Lançar 3 contas/)
    assert.doesNotMatch(janela, /<button[^>]*disabled[^>]*data-acao="salvar"/)
    // A lista tem de ser a do formulário de agora: mudou e apertou Enter antes de ela voltar →
    // o Lançar fica desligado; o Enter atualiza a lista e não grava (a pessoa confere e lança).
    const lancou = () => chamadas.filter((c) => c[0] === 'POST' && c[1] === '/api/financeiro/contas/pagar').length
    p.form.parcelas = '4'
    assert.equal(p.previaEmDia, false)
    const hd = await html()
    assert.match(hd.slice(hd.indexOf('data-janela="conta"')), /<button[^>]*disabled[^>]*data-acao="salvar"/)
    await p.salvar()
    assert.equal(lancou(), 0, 'não gravou com a lista velha')
    assert.equal(chamadas.at(-1)[1], '/api/financeiro/contas/pagar/previa')
    assert.equal(chamadas.at(-1)[2].repeticao.parcelamento.parcelas, 4, 'a lista do formulário de agora')
    assert.equal(p.previaEmDia, true)
    // O relógio de 300 ms (a pessoa parou de digitar) também traz a lista sozinho.
    p.form.parcelas = '5'
    await assentar()
    assert.equal(p.previaEmDia, false)
    const pedidas = chamadas.length
    dispararPrevia()
    await assentar()
    assert.equal(chamadas.length, pedidas + 1)
    assert.equal(chamadas.at(-1)[2].repeticao.parcelamento.parcelas, 5)
    assert.equal(p.previaEmDia, true)
    assert.equal(lancou(), 0)
    // A lista que falhou no servidor (rede, 502): o Lançar vira "Tentar de novo", não grava às
    // cegas; o clique pede a lista outra vez e, com ela na tela, a pessoa lança.
    p.form.parcelas = '3'
    servidor.previaFalha = Object.assign(new Error('fetch failed'), { data: { detail: 'Erro no servidor (502).' } })
    await p.atualizarPrevia()
    assert.equal(p.previaFalhou, true)
    const hf = await html()
    const jf = hf.slice(hf.indexOf('data-janela="conta"'))
    assert.match(texto(jf), /Tentar de novo/)
    assert.doesNotMatch(jf, /<button[^>]*disabled[^>]*data-acao="salvar"/, 'o Tentar de novo fica clicável')
    servidor.previaFalha = Object.assign(new Error('fetch failed'), { data: { detail: 'Erro no servidor (502).' } })
    await p.salvar()
    assert.equal(lancou(), 0, 'não grava sem a lista')
    assert.equal(p.erroJanela, 'Erro no servidor (502).')
    await p.salvar()
    assert.equal(lancou(), 0, 'o 2º clique só trouxe a lista')
    assert.equal(p.previaFalhou, false)
    assert.equal(p.erroJanela, null, 'com a lista de volta, a mensagem sai')
    assert.equal(p.previa.length, 3)
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'POST' && c[1] === '/api/financeiro/contas/pagar'), ['POST', '/api/financeiro/contas/pagar', corpo])
    assert.equal(p.janela, false)

    // Sem Empresa (M-1102), sem Parceiro ou sem Categoria, a prévia diz o que falta e não chama o servidor.
    p.abrir(null)
    const antes = chamadas.length
    await p.atualizarPrevia()
    assert.equal(p.previaAviso, 'Escolha a empresa.')
    p.form.company_id = 'e1'
    await p.atualizarPrevia()
    assert.equal(p.previaAviso, 'Escolha o parceiro.')
    p.form.agente_id = 'f1'
    await p.atualizarPrevia()
    assert.equal(p.previaAviso, 'Escolha a categoria.')
    // M-1120 (6): na Pagar, o Centro de custo também.
    p.mudarCategoria('k1')
    await p.atualizarPrevia()
    assert.equal(p.previaAviso, 'Escolha o centro de custo.')
    assert.ok(!chamadas.slice(antes).some((c) => c[1].endsWith('/previa')))
    await p.salvar()
    assert.equal(p.erroJanela, 'Escolha o centro de custo.')
    p.fechar()

    // Editar: o PATCH só com o que mudou; a Repetição não aparece.
    p.abrir(CONTAS()[1])
    p.form.observacao = 'outra'
    const he = await html()
    assert.match(texto(he.slice(he.indexOf('data-janela="conta"'))), /Editar conta a pagar .*Parcela: 1\/12/)
    assert.doesNotMatch(he, /data-repeticao>/)
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'PATCH'), ['PATCH', '/api/financeiro/contas/pagar/c2', { observacao: 'outra' }])
  }
  {
    // Quem não é administrador e não tem a caixinha da aba: + Incluir desligado ("Sem permissão") e a linha não abre.
    const { html, p } = await tabela({ admin: false, permissoes: { financeiro_receber: { view: true, edit: true, delete: true } } })
    const h = await html()
    assert.match(h, /<button[^>]*disabled[^>]*title="Sem permissão"[^>]*data-acao="incluir"/)
    assert.doesNotMatch(h, /Só administrador/)
    p.abrir(CONTAS()[0])
    assert.equal(p.janela, false)
    p.abrirPago(CONTAS()[0])
    assert.equal(p.pagando, null)
  }
  {
    // M-974: com a caixinha Pagar Editar (sem Excluir): Incluir e a linha abrem, o Pago liga; a lixeira não.
    const { html, p, assentar, chamadas } = await tabela({ admin: false, permissoes: { financeiro_pagar: { view: true, edit: true } } })
    const h = await html()
    assert.doesNotMatch(h, /<button[^>]*disabled[^>]*data-acao="incluir"/)
    assert.doesNotMatch(h, /Só administrador/)
    assert.doesNotMatch(h, /<button[^>]*disabled[^>]*data-acao="pago"/)
    p.abrir(CONTAS()[0])
    assert.equal(p.janela, true)
    await assentar()
    assert.ok(chamadas.some((c) => c[1] === '/api/financeiro/contas/opcoes'))
    assert.ok(chamadas.some((c) => c[1] === '/api/centros-custo'))
    p.fechar()
    // M-1120: a conta completa (Empresa, Categoria e Centro de custo) abre a janela do Pago; a que falta algo, o Editar.
    const completa = { ...CONTAS()[0], company_id: 'e1', empresa: 'empresa um', categoria_id: 'k1', categoria: 'Grupo › Aluguel' }
    p.abrirPago(completa)
    assert.equal(p.pagando?.id, CONTAS()[0].id)
    p.pagando = null
    p.abrirPago(CONTAS()[0])
    assert.equal(p.pagando, null)
    assert.equal(p.janela, true)
    p.fechar()
    assert.match(await html(), /<button[^>]*disabled[^>]*title="Sem permissão"[^>]*data-acao="excluir-selecionados"|<button[^>]*data-acao="excluir-selecionados"[^>]*disabled[^>]*title="Sem permissão"/)
  }
  {
    // Com o Excluir também: a lixeira liga.
    const { html } = await tabela({ admin: false, permissoes: { financeiro_pagar: { view: true, edit: true, delete: true } } })
    const h = await html()
    assert.doesNotMatch(h, /Sem permissão/)
  }
  {
    // Receber: a mesma tela, Cliente e a rota dele.
    const { html, chamadas, p, assentar } = await tabela({ tipo: 'receber', contas: [] })
    const h = await html()
    assert.deepEqual(chamadas, [['GET', '/api/financeiro/contas/receber']])
    assert.deepEqual(titulos(h), ['', ...RECEBER_COLUNAS])
    assert.match(texto(h), /Nenhuma conta\./)
    assert.match(texto(h), /0 contas · 0 selecionadas/)
    p.abrir(null)
    await assentar()
    assert.ok(chamadas.some((c) => c[1] === '/api/financeiro/contas/opcoes'))
    // A Categoria da Receber: só receita ou fora do resultado.
    assert.deepEqual(p.categoriasDaJanela.map((c) => c.id), ['k2'])
    assert.match(texto((await html()).slice(0)), /Incluir conta a receber/)
  }
  console.log('financeiro-contas-m727: ok')
})().catch((e) => { console.error(e); process.exit(1) })
