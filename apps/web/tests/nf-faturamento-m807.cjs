// Run from apps/web: node tests/nf-faturamento-m807.cjs
// M-807 (11/12/2026, Prévia 146, 1 de 3): Faturador › Faturamento NF recebe as colunas da Logística ›
// Notas fiscais (uma linha por pedido, casando pelo número), sem as de Etiqueta e com a barra da Pedidos.
// DOM real (jsdom) com a API de mentira; nenhum dado real. Confere o que a pessoa vê e clica:
//  - as duas leituras (Faturamento e Notas fiscais) com o período da Data (abre em Dia da compra, 7 dias);
//  - uma linha de títulos só, as 20 colunas na ordem do pedido, os dois CNPJ desmarcados de fábrica;
//  - o exemplo 313988 (SKU, Produto, Valor e a NF embalagem com XML e PDF; Faturamento OK pela nota);
//  - pedido não enviado (SKU/Produto/Valor do próprio pedido, notas "—"), "· por CPF", PDF só com XML guardado;
//  - XML e PDF pela rota da Notas fiscais;
//  - a cerca: sem a permissão da Notas fiscais a tela nem pede as notas; a leitura das notas falhando não
//    derruba os pedidos;
//  - a barra: busca, Plataforma, Contas (com busca), Situação, Faturamento, Notas (Marcar todas · Limpar,
//    ligado = cheio), Data (Dia do envio junta os enviados que só a Notas fiscais tem; Hoje; De/Até; teto de
//    62 dias), Layout em grupos (Marcar todas · Limpar · Ordem original, título do grupo, guardado no
//    navegador), Excel (filtradas × marcadas no Layout, sem os botões), contador "N pedidos · N selecionados";
//  - saíram a Janela, o Recarregar e as colunas de Etiqueta; ficou a caixa no título da tabela.
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLOptionElement', 'HTMLAnchorElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) globalThis[n] = n === 'window' ? window : window[n]
const ts = require('typescript'), Vue = require('vue'), { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icons = new Proxy({}, { get: (_, n) => ({ render: () => Vue.h('i', { 'data-icon': String(n) }) }) })
const { pecaDaOrdem } = require('./topo-cadastros.cjs')

window.HTMLAnchorElement.prototype.click = function () { baixados.push(this.download) }
URL.createObjectURL = () => 'blob:teste'
URL.revokeObjectURL = () => {}
globalThis.confirm = () => true
Object.defineProperty(globalThis, 'localStorage', { value: window.localStorage, configurable: true })

const ARQUIVO = path.resolve(__dirname, '../pages/nf-faturamento.vue')
const caixa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const xlsx = {}
new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/planilhaXlsx.ts'), 'utf8')))(xlsx, require)
let planilhas = []
let baixados = []
let hojeFalso = '2026-12-11'
const pecas = {
  'reka-ui': { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', attrs, slots.default?.()) } },
  '~/lib/planilhaXlsx': { ...xlsx, gerarXlsx: (linhas, aba) => { planilhas.push({ linhas, aba }); return xlsx.gerarXlsx(linhas, aba) } },
  '~/lib/date': {
    isoToday: () => hojeFalso,
    isoDateBrt: (d) => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d),
  },
  '~/lib/navGroups': { TABS_NF: [] },
  'lucide-vue-next': icons,
  // M-772: o cadastro de Plataformas (o arquivo de verdade; sem $fetch aqui, fica a reserva da M-756: ML, Shopee…).
  '~/composables/usePlataformas': (() => {
    const m = {}
    new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../composables/usePlataformas.ts'), 'utf8')))(m, require)
    return m
  })(),
}

// ---------------------------------------------------------------- a API de mentira
let fat = []
let notas = []
let notasErro = null
let fatErro = null
let chamadas = []
let permissoes = { nf_faturamento: true, notas_fiscais: true }

function carregar() {
  const texto = fs.readFileSync(ARQUIVO, 'utf8')
  const { descriptor, errors } = parse(texto, { filename: ARQUIVO })
  assert.deepEqual(errors, [])
  assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename: ARQUIVO, id: 'nff', compilerOptions: { isTS: true } }).errors, [])
  const source = compileScript(descriptor, { id: 'nff', inlineTemplate: true }).content
  const globals = {
    definePageMeta: () => {},
    useApi: () => ({
      url: (p) => p,
      api: async (url, opts = {}) => {
        chamadas.push({ url, method: opts.method || 'GET' })
        if (url.startsWith('/api/nf-cadastro/faturamento?')) {
          if (fatErro) throw fatErro
          return structuredClone(fat)
        }
        if (url.startsWith('/api/notas-fiscais/pos-vendas?')) {
          if (notasErro) throw notasErro
          return { items: structuredClone(notas), total: notas.length }
        }
        if (/^\/api\/notas-fiscais\/pos-vendas\/nota\/[^/]+\/(xml|pdf)$/.test(url)) return {}
        throw Error(`${opts.method} ${url}`)
      },
    }),
    useToasts: () => ({ push() {}, success() {}, error() {}, warning() {}, info() {} }),
    useCan: (recurso) => Vue.computed(() => permissoes[recurso] === true),
    useAuthStore: () => ({ user: { role: 'admin', erp: true } }),
  }
  const mod = { exports: {} }
  const ordem = pecaDaOrdem({ localStorage: window.localStorage })
  const req = (n) => (n === '~/composables/useOrdemColunas' ? ordem : n in pecas ? pecas[n] : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(source))(req, mod, mod.exports, ...Object.values(globals))
  return mod.exports
}

// ---------------------------------------------------------------- ajudantes do DOM
const tick = async () => { for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const click = async (el) => { assert.ok(el, 'elemento existe'); el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const limpo = (s) => s.replace(/\s+/g, ' ').trim()
const marcarCaixa = async (cb, sim) => { assert.ok(cb, 'caixinha existe'); cb.checked = sim; cb.dispatchEvent(new window.Event('change', { bubbles: true })); await tick() }
const escrever = async (input, v) => { input.value = v; input.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }

async function montar() {
  chamadas = []
  planilhas = []
  baixados = []
  const M = carregar()
  const el = document.createElement('div'); document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(M.default) })
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
  app.component('RouteTabs', { props: ['tabs'], render: () => null })
  const avisos = []; app.config.warnHandler = (m) => avisos.push(m)
  app.mount(el); await tick()
  const titulos = () => [...el.querySelectorAll('thead th')].map((th) => limpo(th.textContent)).filter(Boolean)
  const linha = (n) => el.querySelector(`tbody tr[data-pedido="${n}"]`)
  const cel = (n, col) => linha(n)?.querySelector(`td[data-col="${col}"]`)
  const txt = (n, col) => limpo(cel(n, col).textContent)
  const pedidos = () => [...el.querySelectorAll('tbody tr[data-pedido]')].map((tr) => tr.dataset.pedido)
  const contador = () => limpo(el.querySelector('[data-contador]').textContent)
  const filtro = (chave) => el.querySelector(`[data-filtro="${chave}"]`)
  const menu = (chave) => el.querySelector(`[data-menu="${chave}"]`)
  const opcao = (chave, valor) => menu(chave).querySelector(`input[data-opcao="${CSS_ESC(valor)}"]`)
  const fim = () => { assert.deepEqual(avisos, []); app.unmount(); el.remove() }
  return { el, titulos, linha, cel, txt, pedidos, contador, filtro, menu, opcao, fim }
}
const CSS_ESC = (v) => v.replace(/"/g, '\\"')

// ---------------------------------------------------------------- dados inventados
const NF_EMB = { nota_id: 'n-emb-9748', emitente: 'KFA COMERCIO VAREJISTA DE CALCADOS LTDA', cnpj: '12345678000199', numero: '9748', valor: 3.18, data_emissao: '2026-12-11 10:00:00', via: 'pedido', xml_guardado: true }
const NF_PROD = { nota_id: 'n-prod-1355', emitente: 'COMERCIAL NASCIMENTO', cnpj: '67568697000172', numero: '1355', valor: 158.96, data_emissao: '2026-12-11 10:05:00', via: 'cpf', xml_guardado: false }
const linhaFat = (n, o = {}) => ({
  data: '2026-12-11', pedido_bling: String(n), pedido_marketplace: `MP${n}`, plataforma: 'Shopee', plataforma_codigo: 'shopee', conta: 'kfa',
  status_bling: 'Em andamento', status_faturamento: 'pendente', erro_faturamento: null, status_etiqueta: 'pendente',
  erro_etiqueta: null, status_impressao: 'pendente', erro_impressao: null, sku: 'x1', produto: 'Produto do pedido',
  valor: 10, data_envio: null, ...o,
})
const linhaNota = (n, o = {}) => ({
  pedido_bling: String(n), pedido_marketplace: `MP${n}`, data_envio: '2026-12-11T13:00:00+00:00', envio_com_hora: true,
  loja: 'kfa', plataforma: 'shopee', sku: 'x1', produto: 'Produto do pedido', valor: 10, nf_embalagem: null, nf_produto: null,
  etiqueta_emissao: null, etiqueta_impressao: null, pedido_cancelado: false, ...o,
})
function cenario() {
  fat = [
    linhaFat(313988, { pedido_marketplace: '261212N6U2QYYS', status_faturamento: 'erro', erro_faturamento: 'timeout no Bling', sku: 'b009.18', produto: 'Mala Lisa M2 tamanho 18 - Preto', valor: 158.96, data_envio: '2026-12-11' }),
    linhaFat(313990, { status_bling: 'Em aberto', sku: 'a001, b002', produto: 'Item A | Item B', valor: 300 }),
    linhaFat(313991, { data: '2026-12-10', plataforma: 'ML', plataforma_codigo: 'ml', conta: 'fiore', status_faturamento: 'ok', data_envio: '2026-12-11' }),
    linhaFat(313992, { data: '2026-12-09', plataforma: 'Amazon', plataforma_codigo: 'amazon', conta: 'kfa amz', status_faturamento: 'processando', data_envio: '2026-12-10' }),
  ]
  notas = [
    linhaNota(313988, { pedido_marketplace: '261212N6U2QYYS', sku: 'b009.18', produto: 'Mala Lisa M2 tamanho 18 - Preto', valor: 158.96, nf_embalagem: NF_EMB }),
    linhaNota(313991, { loja: 'fiore', plataforma: 'ml', nf_embalagem: { ...NF_EMB, nota_id: 'n2', emitente: 'FIORE EMBALAGENS LTDA', numero: '9749', xml_guardado: false }, nf_produto: NF_PROD }),
    linhaNota(313992, { loja: 'kfa amz', plataforma: 'amazon', nf_produto: { ...NF_PROD, nota_id: 'n3', numero: '1356', via: 'pedido', xml_guardado: true }, pedido_cancelado: true }),
    // enviado que só a Notas fiscais tem (conta sem cadastro de NF): entra só pelo Dia do envio
    linhaNota(313999, { loja: 'sem-nf', plataforma: 'carrefour', data_envio: '2026-12-10', envio_com_hora: false, sku: 'z9', produto: 'Só na Notas', valor: 50 }),
  ]
  notasErro = null
  fatErro = null
  hojeFalso = '2026-12-11'
  permissoes = { nf_faturamento: true, notas_fiscais: true }
  window.localStorage.clear()
}

// M-1084 (17/12/2026): saem as colunas Pedido e Situação; o pedido vai pelo nº da plataforma.
const ORDEM_COMPLETA = ['Data', 'Nº na plataforma', 'Plataforma', 'Conta', 'SKU', 'Produto', 'Valor', 'Faturamento',
  'Emitente embalagem', 'NF embalagem', 'CNPJ embalagem', 'Valor NF embalagem', 'XML · PDF embalagem',
  'Emitente produto', 'NF produto', 'CNPJ produto', 'Valor NF produto', 'XML · PDF produto']
const DE_FABRICA = ORDEM_COMPLETA.filter((c) => !c.startsWith('CNPJ'))

// ── 1) a carga, as colunas e o exemplo do pedido
async function colunasEExemplo() {
  cenario()
  const t = await montar()
  assert.deepEqual(chamadas.map((c) => c.url), [
    '/api/nf-cadastro/faturamento?por=compra&de=2026-12-05&ate=2026-12-11&limit=10000',
    '/api/notas-fiscais/pos-vendas?date_from=2026-12-05&date_to=2026-12-11',
  ], 'abre em Dia da compra, Últimos 7 dias (hoje e os 6 de antes); as notas do De até hoje')
  assert.equal(t.el.querySelectorAll('thead tr').length, 1, 'uma linha de títulos só')
  assert.deepEqual(t.titulos(), DE_FABRICA, 'as colunas na ordem do pedido, sem os dois CNPJ')
  assert.ok(!t.titulos().some((x) => /Etiqueta|Emissão|Impressão|Imprimir|Pedido Bling|Status Bling|Marketplace/.test(x)))
  assert.ok(t.el.querySelector('thead input[type="checkbox"][data-marcar-todos]'), 'fica a caixa no título')
  assert.equal(t.el.querySelector('select'), null, 'saiu a Janela')
  assert.ok(![...t.el.querySelectorAll('button')].some((b) => /Recarregar|Selecionar todos/.test(b.textContent)))
  assert.deepEqual(t.pedidos(), ['313988', '313990', '313991', '313992'], 'Dia da compra mais novo primeiro')
  assert.equal(t.contador(), '4 pedidos · 0 selecionados')

  // 313988 (Shopee kfa): SKU, Produto, Valor; NF embalagem 9748 com XML e PDF; Faturamento OK pela nota
  assert.equal(t.txt('313988', 'data'), '11/12/2026')
  assert.equal(t.cel('313988', 'pedido'), null, 'M-1084: saiu a coluna Pedido')
  assert.equal(t.txt('313988', 'pedido_marketplace'), '261212N6U2QYYS')
  assert.equal(t.txt('313988', 'plataforma'), 'Shopee')
  assert.equal(t.txt('313988', 'conta'), 'kfa')
  assert.equal(t.cel('313988', 'situacao'), null, 'M-1084: saiu a coluna Situação')
  assert.equal(t.txt('313988', 'sku'), 'b009.18')
  assert.equal(t.txt('313988', 'produto'), 'Mala Lisa M2 tamanho 18 - Preto')
  assert.equal(t.txt('313988', 'valor'), 'R$ 158,96')
  assert.equal(t.txt('313988', 'emb_emitente'), 'KFA COMERCIO VAREJISTA DE CALCADOS LTDA')
  assert.equal(t.txt('313988', 'emb_numero'), '9748')
  assert.equal(t.txt('313988', 'emb_valor'), 'R$ 3,18')
  assert.equal(t.txt('313988', 'emb_arquivos'), 'XML PDF')
  const selo = t.cel('313988', 'faturamento').querySelector('[data-selo-faturamento]')
  assert.equal(selo.textContent.trim(), 'OK', 'NF embalagem emitida + etapa Erro → OK')
  assert.ok(selo.classList.contains('bg-emerald-100'))
  assert.equal(selo.getAttribute('title'), 'NF embalagem 9748 já emitida (a etapa estava "Erro") · timeout no Bling')
  for (const c of ['prod_emitente', 'prod_numero', 'prod_valor', 'prod_arquivos']) assert.equal(t.txt('313988', c), '—', c)

  // não enviado: SKU/Produto/Valor do próprio pedido, notas "—", etapa como veio
  assert.equal(t.txt('313990', 'sku'), 'a001, b002')
  assert.equal(t.txt('313990', 'produto'), 'Item A | Item B')
  assert.equal(t.txt('313990', 'valor'), 'R$ 300,00')
  for (const c of ['emb_emitente', 'emb_numero', 'emb_valor', 'emb_arquivos', 'prod_emitente', 'prod_numero']) assert.equal(t.txt('313990', c), '—', c)
  assert.equal(t.cel('313990', 'faturamento').querySelector('[data-selo-faturamento]').textContent.trim(), 'Pendente', 'sem nota: a etapa')

  // "· por CPF"; PDF só com o XML guardado; a etapa "processando" com só a NF produto continua
  assert.equal(t.txt('313991', 'prod_numero'), '1355 · por CPF')
  assert.ok(t.cel('313991', 'prod_numero').querySelector('[data-por-cpf]'))
  assert.equal(t.txt('313991', 'emb_arquivos'), 'XML', 'XML guardado não: sem PDF')
  assert.equal(t.txt('313991', 'prod_arquivos'), 'XML')
  assert.equal(t.cel('313992', 'faturamento').querySelector('[data-selo-faturamento]').textContent.trim(), 'Processando', 'sem NF embalagem: a etapa')
  assert.equal(t.txt('313992', 'prod_arquivos'), 'XML PDF')
  // M-1084: o selo vai para a célula do nº da plataforma, com a dica sem Bling
  const cancelado = t.cel('313992', 'pedido_marketplace').querySelector('[data-pedido-cancelado]')
  assert.ok(cancelado, 'pedido cancelado com nota: conferir NF')
  assert.equal(limpo(t.cel('313992', 'pedido_marketplace').firstElementChild.textContent), 'MP313992')
  assert.equal(limpo(cancelado.textContent), 'Pedido cancelado — conferir NF')
  assert.equal(cancelado.getAttribute('title'), 'O pedido está cancelado. O DaVinci não sabe se a NF também foi cancelada: confira na SEFAZ.')
  assert.equal(t.cel('313990', 'pedido_marketplace').querySelector('[data-pedido-cancelado]'), null)
  assert.ok(!/bling/i.test(t.el.textContent), 'nunca "Bling" na tela')

  // XML e PDF pela rota da Notas fiscais
  await click(t.cel('313988', 'emb_arquivos').querySelector('[data-botao-xml]'))
  await click(t.cel('313988', 'emb_arquivos').querySelector('[data-botao-pdf]'))
  assert.deepEqual(chamadas.slice(-2).map((c) => c.url), [
    '/api/notas-fiscais/pos-vendas/nota/n-emb-9748/xml', '/api/notas-fiscais/pos-vendas/nota/n-emb-9748/pdf'])
  assert.deepEqual(baixados, ['NF_9748.xml', 'DANFE_NF_9748.pdf'])
  t.fim()
}

// ── 2) a cerca: sem a Notas fiscais, nem pede; a leitura das notas falhando não derruba os pedidos
async function cerca() {
  cenario()
  permissoes = { nf_faturamento: true, notas_fiscais: false }
  let t = await montar()
  assert.deepEqual(chamadas.map((c) => c.url.split('?')[0]), ['/api/nf-cadastro/faturamento'], 'sem a permissão da Notas fiscais: só o Faturamento')
  assert.equal(t.txt('313988', 'emb_numero'), '—')
  assert.equal(t.cel('313988', 'faturamento').querySelector('[data-selo-faturamento]').textContent.trim(), 'Erro', 'sem nota à vista: a etapa como veio')
  assert.equal(t.txt('313988', 'sku'), 'b009.18', 'SKU do próprio pedido')
  assert.equal(t.el.querySelector('[data-aviso-notas]'), null)
  t.fim()

  cenario()
  notasErro = Object.assign(new Error('[API] 403'), { data: { detail: { code: 'pedido_de_outra_equipe', message: 'nota de pedido de outra equipe' } } })
  t = await montar()
  assert.deepEqual(t.pedidos(), ['313988', '313990', '313991', '313992'])
  assert.match(limpo(t.el.querySelector('[data-aviso-notas]').textContent), /^As notas fiscais não carregaram \(nota de pedido de outra equipe\)/)
  assert.equal(t.txt('313991', 'emb_numero'), '—')
  t.fim()
}

// ── 3) busca e filtros da barra
async function barra() {
  cenario()
  const t = await montar()
  const busca = t.el.querySelector('input[data-busca]')
  assert.equal(busca.getAttribute('placeholder'), 'Buscar por número ou nome...')
  for (const [q, esperado] of [['9748', ['313988']], ['nascimento', ['313991', '313992']], ['B002', ['313990']], ['261212n6', ['313988']], ['fiore', ['313991']], ['1356', ['313992']], ['MP313990', ['313990']]]) {
    await escrever(busca, q)
    assert.deepEqual(t.pedidos(), esperado, `busca "${q}"`)
  }
  await escrever(busca, '')

  // ordem dos botões: busca | Plataforma | Contas | Faturamento | Notas | Data | Conferir frete | Enfileirar | Gerar planilha | Layout | Excel | Atualizar
  // (M-1084: sai o filtro Situação)
  const barra = t.el.querySelector('[data-barra]')
  const nomes = [...barra.children].map((c) => c.matches('label') ? 'busca' : c.matches('[data-contador]') ? 'contador' : limpo(c.textContent).split(' ')[0])
  assert.deepEqual(nomes.filter((n) => !/^Marcar|^Dia|^Hoje/.test(n)).slice(0, 13), ['busca', 'Plataforma', 'Contas', 'Faturamento', 'Notas', 'Data', 'Conferir', 'Enfileirar', 'Gerar', 'Layout', 'Excel', 'Atualizar', 'contador'])
  assert.equal(t.filtro('situacao'), null, 'M-1084: saiu o filtro Situação')

  // Plataforma: Limpar e marcar uma
  assert.equal(t.filtro('plataforma').dataset.ligado, undefined)
  // M-772: o valor é o código e o texto o Nome do cadastro, na ordem do cadastro (ML, Shopee, Amazon).
  assert.deepEqual([...t.menu('plataforma').querySelectorAll('input')].map((i) => i.dataset.opcao), ['ml', 'shopee', 'amazon'], 'na ordem do cadastro')
  assert.deepEqual([...t.menu('plataforma').querySelectorAll('label')].map((l) => limpo(l.textContent)), ['ML', 'Shopee', 'Amazon'])
  await click(t.menu('plataforma').querySelector('[data-acao="plataforma-limpar"]'))
  assert.deepEqual(t.pedidos(), [])
  assert.equal(t.filtro('plataforma').dataset.ligado, '1')
  assert.ok(t.filtro('plataforma').classList.contains('bg-primary'), 'ligado: cheio na cor do tema')
  assert.match(limpo(t.el.querySelector('[data-vazio]').textContent), /Nenhum pedido com esses filtros/)
  await marcarCaixa(t.opcao('plataforma', 'shopee'), true)
  assert.deepEqual(t.pedidos(), ['313988', '313990'])
  await click(t.menu('plataforma').querySelector('[data-acao="plataforma-marcar-todas"]'))
  assert.equal(t.pedidos().length, 4)
  assert.ok(!t.filtro('plataforma').classList.contains('bg-primary'))

  // Contas com busca: o Limpar vale para as encontradas
  const bc = t.menu('contas').querySelector('input[data-busca-contas]')
  await escrever(bc, 'kfa')
  assert.deepEqual([...t.menu('contas').querySelectorAll('input[data-opcao]')].map((i) => i.dataset.opcao), ['kfa', 'kfa amz'])
  await click(t.menu('contas').querySelector('[data-acao="contas-limpar"]'))
  assert.deepEqual(t.pedidos(), ['313991'])
  await escrever(bc, '')
  await click(t.menu('contas').querySelector('[data-acao="contas-marcar-todas"]'))

  // Faturamento: o OK pela nota é OK
  assert.deepEqual([...t.menu('faturamento').querySelectorAll('input')].map((i) => i.dataset.opcao), ['OK', 'Pendente', 'Processando'])
  await click(t.menu('faturamento').querySelector('[data-acao="faturamento-limpar"]'))
  await marcarCaixa(t.opcao('faturamento', 'OK'), true)
  assert.deepEqual(t.pedidos(), ['313988', '313991'])
  await click(t.menu('faturamento').querySelector('[data-acao="faturamento-marcar-todas"]'))

  // Notas: cada pedido em uma
  assert.deepEqual([...t.menu('notas').querySelectorAll('label')].map((l) => limpo(l.textContent)), ['Com as duas notas', 'Sem NF embalagem', 'Sem NF produto', 'Sem nenhuma nota'])
  for (const [valor, esperado] of [['duas', ['313991']], ['sem_embalagem', ['313992']], ['sem_produto', ['313988']], ['nenhuma', ['313990']]]) {
    await click(t.menu('notas').querySelector('[data-acao="notas-limpar"]'))
    await marcarCaixa(t.opcao('notas', valor), true)
    assert.deepEqual(t.pedidos(), esperado, `Notas: ${valor}`)
  }
  await click(t.menu('notas').querySelector('[data-acao="notas-marcar-todas"]'))
  assert.equal(t.pedidos().length, 4)

  // seleção: a caixa do título marca os filtrados; contador
  await escrever(busca, 'kfa')
  await marcarCaixa(t.el.querySelector('thead input[data-marcar-todos]'), true)
  assert.equal(t.contador(), '3 pedidos · 3 selecionados')
  assert.match(limpo([...t.el.querySelectorAll('button')].find((b) => /Enfileirar/.test(b.textContent)).textContent), /^Enfileirar \(3\)$/)
  await escrever(busca, '')
  assert.equal(t.contador(), '4 pedidos · 3 selecionados')
  await marcarCaixa(t.linha('313990').querySelector('td input[type="checkbox"]'), false)
  assert.equal(t.contador(), '4 pedidos · 2 selecionados')
  t.fim()
}

// ── 4) Data: Dia do envio (os mesmos pedidos da Notas fiscais), Hoje, De/Até e o teto de 62 dias
async function data() {
  cenario()
  const t = await montar()
  assert.equal(limpo(t.filtro('data').textContent), 'Data')
  assert.equal(t.filtro('data').dataset.ligado, undefined, 'de fábrica: apagado')
  chamadas = []
  await marcarCaixa(t.menu('data').querySelector('input[data-por="envio"]'), true)
  assert.deepEqual(chamadas.map((c) => c.url), [
    '/api/nf-cadastro/faturamento?por=envio&de=2026-12-05&ate=2026-12-11&limit=10000',
    '/api/notas-fiscais/pos-vendas?date_from=2026-12-05&date_to=2026-12-11',
  ])
  assert.equal(limpo(t.filtro('data').textContent), 'Data do envio')
  assert.equal(t.filtro('data').dataset.ligado, '1')
  // os 4 do Faturamento + o que só a Notas fiscais tem; pelo dia do envio, mais novo primeiro
  // (a API de mentira devolve o 313990, sem envio, também: vai para o fim)
  assert.deepEqual(t.pedidos(), ['313988', '313991', '313992', '313999', '313990'], 'entra o enviado que só a Notas fiscais tem')
  assert.equal(t.txt('313999', 'faturamento'), '—')
  assert.equal(t.txt('313999', 'plataforma'), 'Carrefour')
  assert.equal(t.txt('313999', 'conta'), 'sem-nf')
  assert.equal(t.txt('313999', 'data'), '10/12/2026', 'a Data é a do envio')
  assert.equal(t.txt('313991', 'data'), '11/12/2026')
  assert.equal(t.txt('313990', 'data'), '—', 'pelo dia do envio, o não enviado fica sem data')
  assert.equal(t.el.querySelector('th[data-th="data"]').getAttribute('title'), 'Dia do envio')

  // Hoje
  chamadas = []
  await marcarCaixa(t.menu('data').querySelector('input[data-data="hoje"]'), true)
  assert.deepEqual(chamadas.map((c) => c.url), [
    '/api/nf-cadastro/faturamento?por=envio&de=2026-12-11&ate=2026-12-11&limit=10000',
    '/api/notas-fiscais/pos-vendas?date_from=2026-12-11&date_to=2026-12-11',
  ])
  // volta ao Dia da compra: as notas do De até hoje
  chamadas = []
  await marcarCaixa(t.menu('data').querySelector('input[data-por="compra"]'), true)
  assert.deepEqual(chamadas.map((c) => c.url), [
    '/api/nf-cadastro/faturamento?por=compra&de=2026-12-11&ate=2026-12-11&limit=10000',
    '/api/notas-fiscais/pos-vendas?date_from=2026-12-11&date_to=2026-12-11',
  ])
  assert.ok(!t.pedidos().includes('313999'), 'pelo dia da compra, só os do Faturamento')

  // De / Até: período inteiro; mais de 62 dias não lê e avisa
  const de = t.menu('data').querySelector('input[data-campo="de"]')
  const ate = t.menu('data').querySelector('input[data-campo="ate"]')
  chamadas = []
  de.value = '2026-09-01'; de.dispatchEvent(new window.Event('input', { bubbles: true })); de.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  assert.equal(limpo(t.el.querySelector('[data-aviso-periodo]').textContent), 'Período máximo de 62 dias.')
  assert.deepEqual(chamadas, [], 'período longo demais: não lê')
  de.value = '2026-10-01'; de.dispatchEvent(new window.Event('input', { bubbles: true })); de.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  ate.value = '2026-10-31'; ate.dispatchEvent(new window.Event('input', { bubbles: true })); ate.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  assert.equal(t.el.querySelector('[data-aviso-periodo]'), null)
  assert.deepEqual(chamadas.map((c) => c.url).slice(-2), [
    '/api/nf-cadastro/faturamento?por=compra&de=2026-10-01&ate=2026-10-31&limit=10000',
    '/api/notas-fiscais/pos-vendas?date_from=2026-10-01&date_to=2026-12-02',
  ], 'pelo dia da compra, as notas até 62 dias depois do De')
  ate.value = '2026-09-30'; ate.dispatchEvent(new window.Event('input', { bubbles: true })); ate.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  assert.equal(limpo(t.el.querySelector('[data-aviso-periodo]').textContent), 'A data inicial precisa ser antes da final.')
  // Atualizar relê o mesmo período
  await click(t.menu('data').querySelector('input[data-data="dias30"]'))
  chamadas = []
  await click([...t.el.querySelectorAll('button')].find((b) => limpo(b.textContent) === 'Atualizar'))
  assert.deepEqual(chamadas.map((c) => c.url)[0], '/api/nf-cadastro/faturamento?por=compra&de=2026-11-12&ate=2026-12-11&limit=10000')
  t.fim()
}

// ── 5) Layout em grupos e o Excel
async function layoutEExcel() {
  cenario()
  let t = await montar()
  const layout = t.menu('layout')
  assert.deepEqual([...layout.querySelectorAll('[data-layout-grupo]')].map((g) => g.getAttribute('aria-label')), ['Pedido', 'Anúncio', 'Faturamento', 'NF embalagem', 'NF produto'])
  assert.deepEqual([...layout.querySelectorAll('[data-acao^="layout-"]')].map((b) => b.textContent.trim()), ['Marcar todas', 'Limpar', 'Ordem original'])
  assert.deepEqual([...layout.querySelectorAll('input[data-coluna]')].map((i) => limpo(i.parentElement.textContent)), ORDEM_COMPLETA, 'as 18, nos grupos')
  assert.deepEqual([...layout.querySelectorAll('input[data-coluna]')].filter((i) => !i.checked).map((i) => i.dataset.coluna), ['emb_cnpj', 'prod_cnpj'], 'os dois CNPJ desmarcados')
  assert.ok(layout.querySelectorAll('.ordem-alca').length === 18, 'cada coluna com a alça de arrastar')
  // marcar o CNPJ embalagem: entra no lugar dele
  await marcarCaixa(layout.querySelector('input[data-coluna="emb_cnpj"]'), true)
  assert.deepEqual(t.titulos().slice(8, 12), ['Emitente embalagem', 'NF embalagem', 'CNPJ embalagem', 'Valor NF embalagem'])
  assert.equal(t.txt('313988', 'emb_cnpj'), '12.345.678/0001-99')
  // o título do grupo desmarca o grupo todo
  const grupoProd = layout.querySelector('input[data-grupo="nf_produto"]')
  assert.equal(grupoProd.checked, false, 'grupo com coluna desmarcada: caixinha vazia')
  await marcarCaixa(layout.querySelector('input[data-grupo="nf_embalagem"]'), false)
  assert.ok(!t.titulos().some((x) => /embalagem/.test(x)))
  await marcarCaixa(layout.querySelector('input[data-grupo="nf_embalagem"]'), true)
  // Limpar e Marcar todas
  await click(layout.querySelector('[data-acao="layout-limpar"]'))
  assert.deepEqual(t.titulos(), [])
  await click(layout.querySelector('[data-acao="layout-marcar-todas"]'))
  assert.deepEqual(t.titulos(), ORDEM_COMPLETA)
  assert.deepEqual(JSON.parse(window.localStorage.getItem('nf-faturamento.colunasOcultas')), [], 'guardado no navegador')
  // Excel: as filtradas, nas colunas marcadas, sem os botões
  await marcarCaixa(layout.querySelector('input[data-coluna="emb_cnpj"]'), false)
  await marcarCaixa(layout.querySelector('input[data-coluna="sku"]'), false)
  await escrever(t.el.querySelector('input[data-busca]'), 'kfa')
  await click(t.el.querySelector('[data-acao="excel"]'))
  assert.equal(planilhas.length, 1)
  const [cab, ...corpo] = planilhas[0].linhas
  assert.equal(planilhas[0].aba, 'Faturamento NF')
  assert.deepEqual(cab, ['Data', 'Nº na plataforma', 'Plataforma', 'Conta', 'Produto', 'Valor', 'Faturamento',
    'Emitente embalagem', 'NF embalagem', 'Valor NF embalagem', 'Emitente produto', 'NF produto', 'CNPJ produto', 'Valor NF produto'])
  assert.deepEqual(corpo.map((l) => l[1]), ['261212N6U2QYYS', 'MP313990', 'MP313992'], 'só as filtradas, pelo nº da plataforma')
  assert.deepEqual(corpo[0], [{ data: '2026-12-11' }, '261212N6U2QYYS', 'Shopee', 'kfa', 'Mala Lisa M2 tamanho 18 - Preto', 158.96, 'OK',
    'KFA COMERCIO VAREJISTA DE CALCADOS LTDA', '9748', 3.18, null, null, null, null])
  assert.deepEqual(corpo[2].slice(10), ['COMERCIAL NASCIMENTO', '1356', '67.568.697/0001-72', 158.96])
  assert.deepEqual(baixados, ['faturamento-nf-2026-12-11.xlsx'])
  t.fim()

  // o Layout guardado vale na próxima visita
  t = await montar()
  assert.ok(!t.titulos().includes('SKU'))
  assert.ok(t.titulos().includes('CNPJ produto'))
  t.fim()
}

// ── 6) o que a revisão achou
async function revisao() {
  // a) Dia do envio: a linha que só a Notas fiscais tem não tem caixinha e o Marcar todos não a pega
  cenario()
  let t = await montar()
  await marcarCaixa(t.menu('data').querySelector('input[data-por="envio"]'), true)
  assert.ok(t.pedidos().includes('313999'))
  assert.equal(t.linha('313999').querySelector('td input[type="checkbox"]'), null, 'só-Notas: sem caixinha')
  assert.ok(t.linha('313988').querySelector('td input[type="checkbox"]'))
  await marcarCaixa(t.el.querySelector('thead input[data-marcar-todos]'), true)
  assert.equal(t.contador(), '5 pedidos · 4 selecionados', 'o Marcar todos não pega a só-Notas')
  assert.equal(t.el.querySelector('thead input[data-marcar-todos]').checked, true, 'todas as marcáveis marcadas: caixa do título cheia')
  assert.match(limpo([...t.el.querySelectorAll('button')].find((b) => /Enfileirar/.test(b.textContent)).textContent), /^Enfileirar \(4\)$/)
  // só a só-Notas à vista: nada para marcar
  await escrever(t.el.querySelector('input[data-busca]'), 'sem-nf')
  assert.deepEqual(t.pedidos(), ['313999'])
  assert.equal(t.el.querySelector('thead input[data-marcar-todos]').disabled, true)
  t.fim()

  // b) o Faturamento falhando no Dia do envio: as notas sozinhas não viram linhas
  cenario()
  t = await montar()
  fatErro = Object.assign(new Error('[API] 500'), { data: { detail: 'Internal Server Error' } })
  await marcarCaixa(t.menu('data').querySelector('input[data-por="envio"]'), true)
  assert.deepEqual(t.pedidos(), [], 'sem o Faturamento: nenhuma linha (nem as só-Notas)')
  assert.match(limpo(t.el.querySelector('[data-erro]').textContent), /Internal Server Error/)
  t.fim()

  // c) OK pela nota também com a etapa Pendente e Processando
  cenario()
  notas = [
    linhaNota(313990, { nf_embalagem: { ...NF_EMB, nota_id: 'n9', numero: '9750' } }),
    linhaNota(313992, { loja: 'kfa amz', plataforma: 'amazon', nf_embalagem: { ...NF_EMB, nota_id: 'n10', numero: '9751' } }),
  ]
  t = await montar()
  const selo = (n) => t.cel(n, 'faturamento').querySelector('[data-selo-faturamento]')
  assert.equal(selo('313990').textContent.trim(), 'OK', 'pendente + NF embalagem → OK')
  assert.equal(selo('313990').getAttribute('title'), 'NF embalagem 9750 já emitida (a etapa estava "Pendente")')
  assert.equal(selo('313992').textContent.trim(), 'OK', 'processando + NF embalagem → OK')
  assert.equal(selo('313992').getAttribute('title'), 'NF embalagem 9751 já emitida (a etapa estava "Processando")')
  t.fim()

  // d) só-Notas com etiqueta às 23:30 de Brasília (02:30 do dia seguinte em UTC): o dia é o de Brasília
  cenario()
  notas = [linhaNota(313999, { loja: 'sem-nf', plataforma: 'carrefour', data_envio: '2026-12-11T02:30:00+00:00', envio_com_hora: true })]
  t = await montar()
  await marcarCaixa(t.menu('data').querySelector('input[data-por="envio"]'), true)
  assert.equal(t.txt('313999', 'data'), '10/12/2026')
  t.fim()

  // e) clicar de novo na Data já marcada não a desmarca
  cenario()
  t = await montar()
  const dias7 = t.menu('data').querySelector('input[data-data="dias7"]')
  chamadas = []
  await marcarCaixa(dias7, false)
  assert.equal(dias7.checked, true, 'continua marcada')
  assert.deepEqual(chamadas, [], 'o mesmo período: não relê')

  // f) a tela aberta de um dia para o outro: o Atualizar traz o hoje de agora e regrava De/Até
  hojeFalso = '2026-12-12'
  chamadas = []
  await click([...t.el.querySelectorAll('button')].find((b) => limpo(b.textContent) === 'Atualizar'))
  assert.deepEqual(chamadas.map((c) => c.url), [
    '/api/nf-cadastro/faturamento?por=compra&de=2026-12-06&ate=2026-12-12&limit=10000',
    '/api/notas-fiscais/pos-vendas?date_from=2026-12-06&date_to=2026-12-12',
  ], 'uma leitura só, já com o dia novo')
  assert.equal(t.menu('data').querySelector('input[data-campo="de"]').value, '2026-12-06')
  assert.equal(t.menu('data').querySelector('input[data-campo="ate"]').value, '2026-12-12')
  // De/Até escolhidos à mão: o Atualizar relê o mesmo período, com as notas até o hoje novo
  const de = t.menu('data').querySelector('input[data-campo="de"]')
  de.value = '2026-12-01'; de.dispatchEvent(new window.Event('input', { bubbles: true })); de.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  hojeFalso = '2026-12-13'
  chamadas = []
  await click([...t.el.querySelectorAll('button')].find((b) => limpo(b.textContent) === 'Atualizar'))
  assert.deepEqual(chamadas.map((c) => c.url), [
    '/api/nf-cadastro/faturamento?por=compra&de=2026-12-01&ate=2026-12-12&limit=10000',
    '/api/notas-fiscais/pos-vendas?date_from=2026-12-01&date_to=2026-12-13',
  ])
  t.fim()

  // g) arrastar a coluna pelo cabeçalho da tabela, dentro do grupo dela
  cenario()
  t = await montar()
  const th = t.el.querySelector('th[data-th="data"]')
  assert.equal(th.dataset.ordemTh, 'data')
  assert.equal(th.dataset.ordemDe, 'nf-faturamento.colunasOrdem.pedido')
  assert.equal(t.el.querySelector('th[data-th="emb_numero"]').dataset.ordemDe, 'nf-faturamento.colunasOrdem.nf_embalagem')
  t.fim()
}

// ── 7) M-1084 (17/12/2026): balcão sem nº da plataforma, busca pelos dois números, Layout guardado antigo
async function m1084() {
  cenario()
  fat.push(linhaFat(313800, { data: '2026-12-08', pedido_marketplace: null, plataforma: null, plataforma_codigo: null, conta: 'balcao' }))
  // o Layout guardado antes da M-1084 tinha 'pedido' e 'situacao': ignorados sem erro
  window.localStorage.setItem('nf-faturamento.colunasOcultas', JSON.stringify(['pedido', 'situacao', 'emb_cnpj', 'prod_cnpj']))
  window.localStorage.setItem('nf-faturamento.colunasOrdem.pedido', JSON.stringify(['situacao', 'pedido', 'conta', 'data', 'pedido_marketplace', 'plataforma']))
  const t = await montar()
  assert.deepEqual(t.titulos().slice(0, 4), ['Data', 'Nº na plataforma', 'Plataforma', 'Conta'], 'as ocultas guardadas antigas não dão erro')
  assert.ok(!t.titulos().includes('Pedido') && !t.titulos().includes('Situação'))
  // a ordem guardada antiga: o useOrdemColunas aplica a fábrica ao ler (lerOrdem), sem 'pedido' e 'situacao'
  const libOrdem = {}
  new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/ordemColunas.ts'), 'utf8')))(libOrdem, require)
  assert.deepEqual(
    libOrdem.lerOrdem(window.localStorage.getItem('nf-faturamento.colunasOrdem.pedido'), ['data', 'pedido_marketplace', 'plataforma', 'conta']),
    ['conta', 'data', 'pedido_marketplace', 'plataforma'],
  )
  assert.equal(t.txt('313800', 'pedido_marketplace'), '313800', 'sem nº da plataforma: o nº que o pedido já tem')
  assert.equal(t.txt('313988', 'pedido_marketplace'), '261212N6U2QYYS')
  assert.ok(!/bling/i.test(t.el.textContent))
  // a busca acha pelos dois números
  const busca = t.el.querySelector('input[data-busca]')
  for (const [q, esperado] of [['313988', ['313988']], ['261212N6U2QYYS', ['313988']], ['313800', ['313800']]]) {
    await escrever(busca, q)
    assert.deepEqual(t.pedidos(), esperado, `busca "${q}"`)
  }
  // o Excel com a mesma reserva
  await click(t.el.querySelector('[data-acao="excel"]'))
  const [cab, ...corpo] = planilhas[0].linhas
  assert.ok(!cab.includes('Pedido') && !cab.includes('Situação'))
  assert.equal(corpo[0][cab.indexOf('Nº na plataforma')], '313800')
  t.fim()

  // Quem tinha escondido "Nº na plataforma" com o Pedido à mostra continua vendo o pedido (e o selo de
  // cancelado): a coluna volta na primeira visita depois da troca, uma vez só.
  const OCULTAS = 'nf-faturamento.colunasOcultas'
  cenario()
  window.localStorage.setItem(OCULTAS, JSON.stringify(['pedido_marketplace', 'emb_cnpj', 'prod_cnpj']))
  let u = await montar()
  assert.ok(u.titulos().includes('Nº na plataforma'), 'volta na primeira visita')
  assert.ok(u.cel('313992', 'pedido_marketplace').querySelector('[data-pedido-cancelado]'), 'com o selo de cancelado')
  assert.deepEqual(JSON.parse(window.localStorage.getItem(OCULTAS)), ['emb_cnpj', 'prod_cnpj'])
  // depois vale o que a pessoa marcar: escondida de novo, fica escondida
  await marcarCaixa(u.menu('layout').querySelector('input[data-coluna="pedido_marketplace"]'), false)
  u.fim()
  u = await montar()
  assert.ok(!u.titulos().includes('Nº na plataforma'), 'escondida depois da troca: fica escondida')
  u.fim()
  // quem escondia também o Pedido (não queria ver o nº) continua sem ela
  cenario()
  window.localStorage.setItem(OCULTAS, JSON.stringify(['pedido', 'pedido_marketplace', 'emb_cnpj', 'prod_cnpj']))
  u = await montar()
  assert.ok(!u.titulos().includes('Nº na plataforma'))
  u.fim()
}

;(async () => {
  await colunasEExemplo()
  await cerca()
  await barra()
  await data()
  await layoutEExcel()
  await revisao()
  await m1084()
  console.log('ok — nf-faturamento (M-1084): sem as colunas Pedido e Situação nem o filtro Situação, nº da plataforma (ou o de hoje) na célula e no Excel, selo de cancelado na célula, Layout guardado antigo')
  console.log('ok — nf-faturamento (M-807): só-Notas sem caixinha, Faturamento fora do ar, OK pela nota (pendente/processando), dia de Brasília, Data marcada, Atualizar no dia seguinte, arrasto pelo cabeçalho')
  console.log('ok — nf-faturamento (M-807): colunas da Notas fiscais, Faturamento OK pela nota, XML/PDF, cerca, barra da Pedidos (filtros, Data, Layout em grupos, Excel, contador)')
})().catch((e) => { console.error(e); process.exit(1) })
