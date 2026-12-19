// Run from apps/web: node tests/financeiro-contas-m1120.cjs
// M-1120 (Prévia 204, 19/12/2026): Financeiro › Contas › Pagar — a conta sem Empresa, Categoria ou Centro de custo não
// pode ser paga; o cartão vermelho na Empresa; sai a coluna Categoria; o copiar do PIX alinhado. A tela de verdade
// (ContasTabela com ContaPagoJanela, o Layout, o CopiarTexto e a peça de seleção de verdade) num navegador simulado
// (jsdom) e uma API de mentira que guarda o estado. Trava:
//  - o que falta numa função só (lib/financeiroContas.ts), na ordem empresa, categoria e centro de custo: as 7
//    combinações no texto do cartão (ao passar o mouse e no aria-label) e no aviso do Pago;
//  - o cartão: o MESMO da tela Vendas, sem texto, um só por conta, à direita da coluna Empresa (nome curto, comprido
//    e "—"), em Em aberto, Pagas e Todas; o clique nele abre a conta; no celular, com o texto ao lado; a Receber sem;
//  - o Pago da conta com item faltando abre o Editar com o aviso e as bordas, que somem conforme a pessoa preenche;
//    salvou, volta para a lista e o Pago abre a janela de sempre; a recusa "falta_obrigatorio" do servidor faz o mesmo;
//  - Empresa *, Categoria * e Centro de custo * no Editar da Pagar, sem obrigar o Salvar; o Incluir da Pagar pede o
//    Centro de custo; a Receber, não;
//  - a Categoria fora da tabela, do Layout, do cartão do celular e do Excel, com o botão Categoria ▾ e a busca valendo;
//    a ordem e as escondidas guardadas com a Categoria não quebram; a Receber com a coluna;
//  - o copiar do PIX / conta encostado na direita da coluna (CPF, CNPJ, e-mail e conta de banco).
// Só dados FALSOS (CPF e CNPJ de exemplo, com dígito válido); nenhuma rede.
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

const CPF = '52998224725' // CPF de exemplo (dígito válido), não é de ninguém
const CNPJ = '11222333000181' // CNPJ de exemplo (dígito válido)
const pix = (chave, documento) => ({ forma: 'pix', chave_pix: chave, banco: null, agencia: null, conta: null, documento })
const COMPLETA = { company_id: 'e1', empresa: 'emp', categoria_id: 'k1', categoria: 'Grupo Falso › Aluguel', centro_custo_id: 'cc1', centro_custo: 'centro falso' }
const SEM = { empresa: { company_id: null, empresa: null }, categoria: { categoria_id: null, categoria: null }, centro: { centro_custo_id: null, centro_custo: null } }
const conta = (id, mais = {}) => ({
  id, tipo: 'pagar', agente_id: 'p1', agente: 'parceiro alfa', observacao: null, emissao: null, vencimento: '2026-12-20', valor: '10.00',
  parcela: '—', parcela_tipo: 'so_conta', parcela_numero: null, parcela_total: null, frequencia: null, grupo_id: null, origem: null,
  pagamento: null, motivo: null, pago_em: null, pago_por: null, created_at: '', updated_at: '', numero_documento: null, competencia: null,
  banco_id: null, conta_financeira: null, origem_id: null, origem_rotulo: null, situacao: 'em_aberto', ...COMPLETA, ...mais,
})
const LONGO = 'empresa falsa com um nome bem comprido para ocupar a coluna inteira'
const CONTAS = () => [
  conta('k0', { pagamento: pix(CPF, CPF) }), // completa: sem cartão
  conta('k1', { ...SEM.categoria, pagamento: pix(CNPJ, CNPJ) }), // nome curto
  conta('k2', { ...SEM.empresa, ...SEM.centro, pagamento: { forma: 'transferencia', chave_pix: null, banco: 'Banco Falso', agencia: '0001', conta: '12345-6', documento: null } }), // "—"
  conta('k3', { empresa: LONGO, ...SEM.categoria, ...SEM.centro, pagamento: pix('parceiro@exemplo.com', null) }), // nome comprido
  conta('k4', { ...SEM.empresa, ...SEM.categoria, ...SEM.centro }),
  conta('k5', { ...SEM.categoria, pago_em: '2026-12-01', pago_por: 'Alguém Teste', situacao: 'paga' }), // paga, sem categoria
]
const OPCOES = () => ({
  empresas: [{ id: 'e1', nome: 'emp' }, { id: 'e2', nome: 'empresa dois' }],
  // M-1116: a Contas › Pagar escolhe a categoria pelo "Aparece em" do tipo dela (o /contas/opcoes manda os dois).
  categorias: [
    { id: 'k1', nome: 'Grupo Falso › Aluguel', grupo_id: 'g0', tipo: 'despesa', aparece_em: 'pagar' },
    { id: 'k7', nome: 'Grupo Falso › Luz', grupo_id: 'g0', tipo: 'despesa', aparece_em: 'pagar' },
    { id: 'k8', nome: 'Receita Falsa', grupo_id: null, tipo: 'receita', aparece_em: 'receber' },
  ],
  contas_financeiras: [],
  parceiros: [{ id: 'p1', nome: 'parceiro alfa', modelo_categoria_id: null }],
})
const CENTROS = [{ id: 'cc1', nome: 'centro falso' }, { id: 'cc2', nome: 'centro dois' }]
const NOMES = { company_id: ['empresa', OPCOES().empresas], categoria_id: ['categoria', OPCOES().categorias], centro_custo_id: ['centro_custo', CENTROS] }

// As 7 combinações do que falta, com o texto do cartão e o aviso do Pago.
const COMBINACOES = [
  [['company_id'], 'Falta empresa', 'Para pagar, preencha: empresa.'],
  [['categoria_id'], 'Falta categoria', 'Para pagar, preencha: categoria.'],
  [['centro_custo_id'], 'Falta centro de custo', 'Para pagar, preencha: centro de custo.'],
  [['company_id', 'categoria_id'], 'Falta empresa e categoria', 'Para pagar, preencha: empresa e categoria.'],
  [['company_id', 'centro_custo_id'], 'Falta empresa e centro de custo', 'Para pagar, preencha: empresa e centro de custo.'],
  [['categoria_id', 'centro_custo_id'], 'Falta categoria e centro de custo', 'Para pagar, preencha: categoria e centro de custo.'],
  [['company_id', 'categoria_id', 'centro_custo_id'], 'Falta empresa, categoria e centro de custo', 'Para pagar, preencha: empresa, categoria e centro de custo.'],
]
const semOs = (campos) => Object.assign({}, ...campos.map((c) => ({ [c]: null, [NOMES[c][0]]: null })))

// ─────────────── a lib
{
  // A função única, na ordem empresa, categoria e centro de custo; vale para a conta (null) e o formulário ('').
  assert.deepEqual(lib.OBRIGATORIOS_PARA_PAGAR.map((o) => [o.campo, o.nome]), [['company_id', 'empresa'], ['categoria_id', 'categoria'], ['centro_custo_id', 'centro de custo']])
  assert.deepEqual(lib.faltaParaPagar(conta('x')), [])
  assert.equal(lib.textoDoCartao([]), '')
  assert.equal(lib.avisoParaPagar([]), '')
  for (const [campos, cartao, aviso] of COMBINACOES) {
    const c = conta('x', semOs(campos))
    assert.deepEqual(lib.faltaParaPagar(c), campos)
    assert.equal(lib.textoDoCartao(lib.faltaParaPagar(c)), cartao)
    assert.equal(lib.avisoParaPagar(lib.faltaParaPagar(c)), aviso)
    const f = { ...lib.formularioDe(conta('x')), ...Object.fromEntries(campos.map((k) => [k, ''])) }
    assert.deepEqual(lib.faltaParaPagar(f), campos, 'o formulário (vazio = "")')
  }
  // A ordem é sempre a mesma, seja qual for a ordem de quem pergunta.
  assert.equal(lib.textoDoCartao(['centro_custo_id', 'company_id']), 'Falta empresa e centro de custo')
  // A Categoria saiu das colunas da Pagar (tabela, Layout, cartão do celular e Excel), mas continua no filtro.
  assert.ok(!lib.colunasDa('pagar').some((c) => c.chave === 'categoria'))
  assert.deepEqual(lib.colunasDa('receber').map((c) => c.chave).slice(0, 3), ['empresa', 'categoria', 'centro'])
  assert.deepEqual(lib.chavesDoFiltro('pagar'), [...lib.colunasDa('pagar').map((c) => c.chave), 'categoria'])
  assert.deepEqual(lib.chavesDoFiltro('receber'), lib.colunasDa('receber').map((c) => c.chave))
  const ex = lib.linhasExcel(CONTAS(), lib.colunasDa('pagar'))
  assert.equal(ex[0].includes('Categoria'), false, 'o Excel da Pagar sem a Categoria')
  assert.deepEqual(ex.slice(1, 4).map((l) => l[ex[0].indexOf('Empresa')]), ['emp', 'emp', null], 'o Excel com o nome da empresa (sem cartão)')
  // A busca continua achando pela categoria.
  assert.equal(lib.passaBuscaConta(CONTAS()[0], 'aluguel'), true)
  assert.equal(lib.passaBuscaConta(CONTAS()[1], 'aluguel'), false)
  // O Incluir da Pagar pede o Centro de custo (depois da Categoria); a Receber e o Editar, não.
  const f = { ...lib.formularioVazio(), company_id: 'e1', agente_id: 'p1', categoria_id: 'k1', vencimento: '2027-01-10' }
  assert.deepEqual(lib.corpoDo(f, 'pagar'), { erro: 'Escolha o centro de custo.' })
  assert.equal(lib.corpoDo({ ...f, centro_custo_id: 'cc1' }, 'pagar').corpo.centro_custo_id, 'cc1')
  assert.equal(lib.corpoDo({ ...f, valor: '5' }, 'receber').corpo.centro_custo_id, null)
  assert.ok('corpo' in lib.corpoDo({ ...f, company_id: '', categoria_id: '' }, 'pagar', { incluir: false }), 'o Editar não obriga')
  // O código da recusa do servidor.
  assert.equal(lib.codigoDoErro({ data: { detail: { code: 'falta_obrigatorio', mensagem: 'x' } } }), 'falta_obrigatorio')
  assert.equal(lib.codigoDoErro({ data: { detail: 'texto' } }), '')
  assert.equal(lib.codigoDoErro(new Error('rede')), '')
}

// ─────────────── a tela
const icones = new Proxy({}, { get: (_, nome) => ({ render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const caixa = { inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('span', slots.default?.()) }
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
  // A ordem guardada é lida ao montar (como no navegador).
  if (n === '~/composables/useOrdemColunas') return pecaDaOrdem({ onMounted: Vue.onMounted, localStorage: globalThis.localStorage })
  if (!achado) throw new Error(`import inesperado: ${n}`)
  return achado
}
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
const relogios = new Map()
const RELOGIO = {
  setTimeout: (fn, ms, ...a) => { if (ms !== 300) return setTimeout(fn, ms, ...a); const id = Symbol('previa'); relogios.set(id, fn); return id },
  clearTimeout: (id) => { if (!relogios.delete(id)) clearTimeout(id) },
}
const dispararPrevia = () => { const fs = [...relogios.values()]; relogios.clear(); fs.forEach((f) => f()) }
const erroHttp = (status, detail) => Object.assign(new Error('fetch'), { status, data: { detail } })

async function tela({ tipo = 'pagar', contas = CONTAS() } = {}) {
  const banco = { contas, chamadas: [], recusaPago: null }
  const api = async (url, { method = 'GET', body } = {}) => {
    banco.chamadas.push([method, url, ...(body ? [body] : [])])
    const base = `/api/financeiro/contas/${tipo}`
    if (method === 'GET' && url === base) return structuredClone(banco.contas)
    if (method === 'GET' && url === '/api/financeiro/contas/opcoes') return OPCOES()
    if (method === 'GET' && url === '/api/centros-custo') return structuredClone(CENTROS)
    if (method === 'POST' && url === `${base}/previa`) return [{ parcela: '—', vencimento: body.vencimento, valor: body.valor }]
    if (method === 'POST' && url === base) { const nova = conta(`nova${banco.contas.length}`, { tipo, ...body }); banco.contas.push(nova); return [nova] }
    const pago = url.match(/\/contas\/pagar\/([^/]+)\/pago$/)
    if (pago && method === 'POST') {
      if (banco.recusaPago) { const e = banco.recusaPago; banco.recusaPago = null; throw e }
      const c = banco.contas.find((x) => x.id === pago[1])
      Object.assign(c, { pago_em: body.pago_em, pago_por: 'Eu Teste', situacao: 'paga' })
      return structuredClone(c)
    }
    if (method === 'PATCH' && url.startsWith(`${base}/`)) {
      const c = banco.contas.find((x) => x.id === url.split('/').at(-1))
      for (const [k, v] of Object.entries(body)) {
        c[k] = v
        if (NOMES[k]) c[NOMES[k][0]] = NOMES[k][1].find((o) => o.id === v)?.nome ?? null
      }
      return structuredClone(c)
    }
    throw new Error(`rota de teste não prevista: ${method} ${url}`)
  }
  const globais = {
    useApi: () => ({ api }),
    useIsAdmin: () => Vue.ref(true),
    useCan: () => Vue.computed(() => true),
    setTimeout: RELOGIO.setTimeout,
    clearTimeout: RELOGIO.clearTimeout,
  }
  document.body.innerHTML = '<div id="app"></div>'
  const app = Vue.createApp(montar('ContasTabela', globais, requerer), { tipo })
  for (const n of ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'LayoutColunasMenu', 'CopiarTexto', 'ContaPagoJanela']) app.component(n, montar(n, globais, requerer))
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
  const mudar = async (el, valor) => { assert.ok(el, 'o campo existe'); el.value = valor; el.dispatchEvent(new dom.window.Event(el.tagName === 'SELECT' ? 'change' : 'input')); await assentar() }
  const janela = () => $('[data-janela="conta"]')
  const campo = (nome) => $(`[data-janela="conta"] [data-campo="${nome}"]`)
  const cartao = (id) => cel(id, 'empresa')?.querySelector('[data-cartao-falta]') ?? null
  return { banco, $, $$, ids, cel, txt, clicar, mudar, janela, campo, cartao, fim: () => app.unmount() }
}

;(async () => {
  {
    // A Pagar: sem a coluna Categoria; o cartão vermelho na Empresa.
    const t = await tela()
    const { $, $$, ids, cel, txt, clicar, cartao, janela } = t
    const cab = $$('table.tabela-padrao thead th').slice(1).map(txt)
    assert.equal(cab.includes('Categoria'), false)
    assert.equal(cab[0], 'Empresa')
    assert.equal($('td[data-coluna="categoria"]'), null)
    assert.deepEqual(ids(), ['k0', 'k1', 'k2', 'k3', 'k4'], 'Em aberto')
    // Nada faltando: sem cartão.
    assert.equal(cartao('k0'), null)
    // Um cartão só por conta, sem texto, com o que falta ao passar o mouse e no aria-label.
    const esperado = { k1: 'Falta categoria', k2: 'Falta empresa e centro de custo', k3: 'Falta categoria e centro de custo', k4: 'Falta empresa, categoria e centro de custo' }
    for (const [id, texto] of Object.entries(esperado)) {
      const td = cel(id, 'empresa')
      assert.equal(td.querySelectorAll('[data-cartao-falta]').length, 1, id)
      const c = cartao(id)
      assert.equal(c.getAttribute('title'), texto, id)
      assert.equal(c.getAttribute('aria-label'), texto, id)
      assert.equal(c.getAttribute('role'), 'img')
      assert.equal(c.textContent, '', 'sem texto')
      // O MESMO cartão da tela Vendas (pages/pricing/[tab].vue).
      for (const classe of ['h-[10px]', 'w-[7px]', 'rotate-12', 'rounded-[1px]', 'bg-red-600', 'shadow-sm']) assert.ok(c.classList.contains(classe), `${id}: ${classe}`)
      assert.ok(ler('pages/pricing/[tab].vue').includes('class="block h-[10px] w-[7px] rotate-12 rounded-[1px] bg-red-600 shadow-sm'), 'a classe da Vendas')
      // O nome (ou "—") à esquerda e o cartão encostado na direita da coluna, qualquer que seja o nome.
      const caixa = td.querySelector('[data-empresa]')
      assert.ok(['flex', 'items-center', 'justify-between'].every((k) => caixa.classList.contains(k)), id)
      assert.equal(caixa.lastElementChild, c, `${id}: o cartão é o último`)
      assert.ok(caixa.firstElementChild.classList.contains('min-w-0'), `${id}: o nome encolhe, o cartão não`)
      assert.ok(c.classList.contains('shrink-0'))
    }
    assert.equal(txt(cel('k1', 'empresa')), 'emp', 'o nome curto')
    assert.equal(txt(cel('k2', 'empresa')), '—', 'sem empresa: "—"')
    assert.equal(txt(cel('k3', 'empresa')), LONGO, 'o nome comprido')
    // Pagas e Todas também.
    await clicar($('[data-estado-opcao="pagas"]'))
    assert.deepEqual(ids(), ['k5'])
    assert.equal(cartao('k5').getAttribute('title'), 'Falta categoria')
    await clicar($('[data-estado-opcao="todas"]'))
    assert.equal(ids().length, 6)
    assert.equal($$('[data-cartao-falta]').filter((c) => c.closest('table')).length, 5)
    // O clique no cartão abre a conta, como o resto da linha (a aberta, o Editar; a paga, a janela do Pago).
    await clicar(cartao('k1'))
    assert.ok(janela(), 'o cartão abriu o Editar')
    assert.equal(txt(janela().querySelector('h3')), 'Editar conta a pagar')
    assert.equal($('[data-aviso="para-pagar"]'), null, 'pela linha, sem o aviso do Pago')
    await clicar([...janela().querySelectorAll('button')].find((b) => txt(b) === 'Cancelar'))
    await clicar(cartao('k5'))
    assert.ok($('[data-janela="pago"]'), 'a paga abre a janela do Pago (com o Desfazer)')
    await clicar($('[data-janela="pago"] button[title="Fechar"]'))
    // No celular: o mesmo cartão ao lado da empresa, com o texto do que falta (lá não há mouse).
    const cel1 = $('[data-cartao="k3"] [data-campo="empresa"]')
    assert.ok(cel1.querySelector('[data-cartao-falta]'))
    assert.equal(txt(cel1.querySelector('[data-cartao-texto]')), 'Falta categoria e centro de custo')
    assert.deepEqual([...cel1.querySelector('[data-empresa]').children].map((el) => el.textContent), [LONGO, '', 'Falta categoria e centro de custo'], 'o nome, o cartão e o texto')
    assert.equal($('[data-cartao="k0"] [data-cartao-falta]'), null)
    assert.equal($('[data-cartao="k0"] [data-campo="categoria"]'), null, 'o cartão do celular sem a Categoria')
    // O Layout sem a Categoria.
    const layout = $$('[data-menu-layout] [data-layout-item]').map((el) => el.dataset.layoutItem)
    assert.equal(layout.includes('categoria'), false)
    assert.equal(layout[0], 'empresa')
    // O botão Categoria ▾ da barra continua e filtra; a busca pela categoria também.
    assert.equal(txt($('[data-filtro-categoria]')), 'Categoria')
    assert.deepEqual([...$('[data-menu-categoria]').querySelectorAll('label')].map(txt), ['Grupo Falso › Aluguel', '(em branco)'])
    const branco = [...$('[data-menu-categoria]').querySelectorAll('label')].find((l) => txt(l) === '(em branco)').querySelector('input')
    branco.checked = false
    branco.dispatchEvent(new dom.window.Event('change'))
    await assentar()
    assert.deepEqual(ids(), ['k0', 'k2'], 'só as com categoria')
    assert.match($('[data-filtro-categoria]').className, /bg-primary/, 'o botão acende')
    const aluguel = [...$('[data-menu-categoria]').querySelectorAll('label')].find((l) => txt(l) === 'Grupo Falso › Aluguel').querySelector('input')
    aluguel.checked = false
    aluguel.dispatchEvent(new dom.window.Event('change'))
    await assentar()
    assert.equal(txt($('[data-vazio]')), 'Nenhuma conta com este filtro.', 'o filtro da categoria conta como filtro')
    await clicar([...$('[data-menu-categoria]').querySelectorAll('button')].find((b) => txt(b) === 'Marcar todos'))
    assert.equal(ids().length, 6)
    const busca = $('[data-campo="busca-contas"]')
    busca.value = 'aluguel'
    busca.dispatchEvent(new dom.window.Event('input'))
    await assentar()
    assert.deepEqual(ids(), ['k0', 'k2'], 'a busca acha pela categoria')
    t.fim()
  }
  {
    // As 7 combinações na tela: o texto ao passar o mouse e o aviso do Pago.
    const contas = COMBINACOES.map(([campos], i) => conta(`c${i}`, semOs(campos)))
    const t = await tela({ contas })
    for (const [i, [, cartaoTexto, aviso]] of COMBINACOES.entries()) {
      assert.equal(t.cartao(`c${i}`).getAttribute('title'), cartaoTexto)
      assert.equal(t.cartao(`c${i}`).getAttribute('aria-label'), cartaoTexto)
      await t.clicar(t.cel(`c${i}`, 'pago').querySelector('[data-acao="pago"]'))
      assert.equal(t.$('[data-janela="pago"]'), null, 'sem a janela do Pago')
      assert.equal(t.txt(t.$('[data-aviso="para-pagar"]')), aviso)
      await t.clicar([...t.janela().querySelectorAll('button')].find((b) => t.txt(b) === 'Cancelar'))
    }
    t.fim()
  }
  {
    // O Pago da conta com item faltando: o Editar com o aviso e as bordas; preenche, salva, e aí o Pago de sempre.
    const t = await tela()
    const { banco, $, cel, txt, clicar, mudar, janela, campo, cartao } = t
    const botao = cel('k4', 'pago').querySelector('[data-acao="pago"]')
    assert.equal(botao.disabled, false, 'o Pago continua clicável')
    await clicar(botao)
    assert.equal($('[data-janela="pago"]'), null)
    assert.ok(janela())
    assert.equal(txt(janela().querySelector('h3')), 'Editar conta a pagar')
    const aviso = () => txt($('[data-aviso="para-pagar"]'))
    assert.equal(aviso(), 'Para pagar, preencha: empresa, categoria e centro de custo.')
    // O aviso vem no alto (antes dos campos).
    const form = janela().querySelector('form')
    assert.ok(form.querySelector('[data-aviso="para-pagar"]').compareDocumentPosition(form.querySelector('[data-campos-conta]')) & dom.window.Node.DOCUMENT_POSITION_FOLLOWING)
    const borda = (k) => campo(k).classList.contains('border-destructive') && campo(k).getAttribute('aria-invalid') === 'true'
    assert.deepEqual(['company_id', 'categoria_id', 'centro_custo_id'].map(borda), [true, true, true])
    assert.deepEqual(['agente_id', 'valor', 'vencimento'].map(borda), [false, false, false])
    // Os três com asterisco no Editar da Pagar.
    const rotulos = txt(janela().querySelector('[data-campos-conta]'))
    for (const r of ['Empresa *', 'Categoria *', 'Centro de custo *']) assert.ok(rotulos.includes(r), r)
    // Some conforme preenche.
    await mudar(campo('company_id'), 'e1')
    assert.equal(aviso(), 'Para pagar, preencha: categoria e centro de custo.')
    assert.deepEqual(['company_id', 'categoria_id', 'centro_custo_id'].map(borda), [false, true, true])
    await mudar(campo('categoria_id'), 'k7')
    assert.equal(aviso(), 'Para pagar, preencha: centro de custo.')
    // O Salvar não obriga os três: salva o que já se sabe e volta para a lista.
    await clicar(janela().querySelector('[data-acao="salvar"]'))
    assert.equal(janela(), null, 'salvou e fechou')
    assert.deepEqual(banco.chamadas.filter(([m]) => m === 'PATCH').at(-1), ['PATCH', '/api/financeiro/contas/pagar/k4', { company_id: 'e1', categoria_id: 'k7' }])
    assert.equal(cartao('k4').getAttribute('title'), 'Falta centro de custo', 'a lista relida')
    // Ainda falta o centro: o Pago abre o Editar de novo; preenche tudo, o aviso some.
    await clicar(cel('k4', 'pago').querySelector('[data-acao="pago"]'))
    assert.equal(aviso(), 'Para pagar, preencha: centro de custo.')
    await mudar(campo('centro_custo_id'), 'cc2')
    assert.equal($('[data-aviso="para-pagar"]'), null, 'tudo preenchido: sem aviso')
    assert.equal(borda('centro_custo_id'), false)
    await clicar(janela().querySelector('[data-acao="salvar"]'))
    assert.equal(janela(), null)
    assert.equal(cartao('k4'), null, 'completa: sem cartão')
    assert.equal(banco.chamadas.some(([, u]) => u.endsWith('/pago')), false, 'nada de Pago até aqui')
    // Agora o Pago abre a janela de sempre e paga.
    await clicar(cel('k4', 'pago').querySelector('[data-acao="pago"]'))
    assert.ok($('[data-janela="pago"]'), 'a janela do Pago')
    assert.equal(janela(), null)
    $('[data-janela="pago"] form').dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true }))
    await assentar()
    assert.deepEqual(banco.chamadas.filter(([, u]) => u.endsWith('/pago')).map(([m, u]) => [m, u]), [['POST', '/api/financeiro/contas/pagar/k4/pago']])
    assert.match(txt($('[data-feito]')), /paga em/)
    t.fim()
  }
  {
    // A recusa do servidor (alguém tirou o centro de custo com a janela do Pago aberta): o mesmo Editar com o aviso.
    const t = await tela()
    const { banco, $, cel, txt, clicar, janela, campo } = t
    await clicar(cel('k0', 'pago').querySelector('[data-acao="pago"]'))
    assert.ok($('[data-janela="pago"]'), 'completa: a janela do Pago')
    Object.assign(banco.contas.find((c) => c.id === 'k0'), { centro_custo_id: null, centro_custo: null })
    banco.recusaPago = erroHttp(422, { code: 'falta_obrigatorio', mensagem: 'Para pagar, preencha: centro de custo.' })
    $('[data-janela="pago"] form').dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true }))
    await assentar()
    assert.equal($('[data-janela="pago"]'), null, 'a janela do Pago fechou')
    assert.ok(janela(), 'e abriu o Editar')
    assert.equal(txt($('[data-aviso="para-pagar"]')), 'Para pagar, preencha: centro de custo.')
    assert.ok(campo('centro_custo_id').classList.contains('border-destructive'))
    assert.equal($('[data-erro-pago]'), null, 'sem o erro solto na tela')
    assert.ok(t.cartao('k0'), 'a lista relida mostra o cartão')
    // Outra recusa (não a do que falta) continua como era: a janela do Pago com o erro.
    await t.clicar([...janela().querySelectorAll('button')].find((b) => txt(b) === 'Cancelar'))
    await clicar(cel('k1', 'pago').querySelector('[data-acao="pago"]'))
    await t.mudar(campo('categoria_id'), 'k1')
    await clicar(janela().querySelector('[data-acao="salvar"]'))
    await clicar(cel('k1', 'pago').querySelector('[data-acao="pago"]'))
    banco.recusaPago = erroHttp(409, { code: 'conta_mudou', mensagem: 'Esta conta mudou enquanto a janela estava aberta: confira o valor e o PIX.' })
    $('[data-janela="pago"] form').dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true }))
    await assentar()
    assert.ok($('[data-janela="pago"]'))
    assert.match(txt($('[data-janela="pago"] [data-erro-pago]')), /mudou/)
    assert.equal(janela(), null)
    t.fim()
  }
  {
    // O Incluir da Pagar pede o Centro de custo (na tela; o servidor confere de novo); a prévia não chama o servidor.
    const t = await tela({ contas: [] })
    const { banco, $, txt, clicar, mudar, janela, campo } = t
    await clicar($('[data-acao="incluir"]'))
    for (const r of ['Empresa *', 'Categoria *', 'Centro de custo *']) assert.ok(txt(janela().querySelector('[data-campos-conta]')).includes(r), r)
    await mudar(campo('company_id'), 'e1')
    await mudar(campo('agente_id'), 'p1')
    await mudar(campo('categoria_id'), 'k1')
    await mudar(campo('vencimento'), '2027-01-10')
    dispararPrevia(); await assentar()
    assert.equal(txt($('[data-previa-aviso]')), 'Escolha o centro de custo.')
    assert.equal(banco.chamadas.some(([, u]) => u.endsWith('/previa')), false)
    assert.equal($('[data-aviso="para-pagar"]'), null, 'o aviso do Pago só no Editar aberto pelo Pago')
    await mudar(campo('centro_custo_id'), 'cc1')
    dispararPrevia(); await assentar()
    await clicar(janela().querySelector('[data-acao="salvar"]'))
    assert.equal(banco.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/financeiro/contas/pagar').at(-1)[2].centro_custo_id, 'cc1')
    t.fim()
  }
  {
    // O copiar do PIX / conta encostado na direita da coluna, o número à esquerda: CPF, CNPJ, e-mail e conta.
    const t = await tela()
    for (const [id, rotulo, numero] of [['k0', 'PIX (CPF)', CPF], ['k1', 'PIX (CNPJ)', CNPJ], ['k3', 'PIX', 'parceiro@exemplo.com'], ['k2', 'Transferência', 'Banco Falso · Ag. 0001 · Conta 12345-6']]) {
      const caixa = t.cel(id, 'pagamento').querySelector('[data-pagamento]')
      assert.ok(['flex', 'items-center', 'justify-between'].every((k) => caixa.classList.contains(k)), id)
      assert.ok(caixa.lastElementChild.matches('[data-copiar]'), `${id}: o copiar por último (à direita)`)
      assert.equal(t.txt(caixa.firstElementChild), `${rotulo}${numero}`.replace(/\s+/g, ' '), id)
      assert.ok(caixa.firstElementChild.classList.contains('min-w-0'))
    }
    t.fim()
  }
  {
    // Quem tem a ordem ou as colunas escondidas guardadas com a Categoria continua sem erro.
    localStorage.setItem('financeiro.contas.pagar.colunasOrdem', JSON.stringify(['valor', 'categoria', 'empresa', 'agente', 'pago']))
    localStorage.setItem('financeiro.contas.pagar.colunasOcultas', 'categoria,observacao')
    const t = await tela()
    const cab = t.$$('table.tabela-padrao thead th').slice(1).map(t.txt)
    // A ordem guardada vale (a Categoria, que não é mais coluna, sai; as outras entram no lugar da fábrica).
    const ordemLib = carregarLib('lib/ordemColunas.ts')
    const fabrica = lib.colunasDa('pagar').map((c) => c.chave)
    const rotulo = Object.fromEntries(lib.colunasDa('pagar').map((c) => [c.chave, c.rotulo]))
    const esperada = ordemLib.lerOrdem(localStorage.getItem('financeiro.contas.pagar.colunasOrdem'), fabrica).filter((k) => k !== 'observacao')
    assert.deepEqual(cab, esperada.map((k) => rotulo[k]))
    assert.equal(cab[0], 'Valor')
    assert.ok(cab.indexOf('Empresa') < cab.indexOf('Parceiro'))
    assert.equal(cab.includes('Categoria') || cab.includes('Histórico'), false)
    assert.equal(localStorage.getItem('financeiro.contas.pagar.colunasOcultas'), 'categoria,observacao', 'nada regravado só por abrir')
    assert.ok(t.cartao('k1'))
    t.fim()
    localStorage.clear()
  }
  {
    // A Receber igual a hoje: a coluna Categoria, sem cartão, sem Pago e o Incluir sem o Centro de custo.
    const r1 = conta('r1', { tipo: 'receber', ...SEM.empresa, ...SEM.categoria, ...SEM.centro, situacao: 'vencida' })
    const t = await tela({ tipo: 'receber', contas: [r1] })
    const { banco, $, $$, txt, clicar, mudar, janela, campo } = t
    assert.deepEqual($$('table.tabela-padrao thead th').slice(1, 4).map(txt), ['Empresa', 'Categoria', 'Centro de custo'])
    assert.equal($('[data-cartao-falta]'), null)
    assert.equal($('[data-acao="pago"]'), null)
    assert.equal(txt(t.cel('r1', 'empresa')), '—')
    assert.ok($$('[data-menu-layout] [data-layout-item]').some((el) => el.dataset.layoutItem === 'categoria'))
    await clicar($('[data-acao="incluir"]'))
    await mudar(campo('company_id'), 'e1')
    await mudar(campo('agente_id'), 'p1')
    await mudar(campo('categoria_id'), 'k8')
    await mudar(campo('vencimento'), '2027-01-10')
    await mudar(campo('valor'), '5')
    dispararPrevia(); await assentar()
    assert.equal($('[data-previa-aviso]'), null)
    await clicar(janela().querySelector('[data-acao="salvar"]'))
    const post = banco.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/financeiro/contas/receber').at(-1)
    assert.equal(post[2].centro_custo_id, null, 'a Receber lança sem centro')
    t.fim()
  }
  console.log('financeiro-contas-m1120: ok')
})().catch((e) => { console.error(e); process.exit(1) })
