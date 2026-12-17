// Run from apps/web: node tests/importacao-m281.cjs
// M-281 (02/12/2026) — Importação, barra nova da sub-aba Importação (Celular, Eletro e Mala). Roda o
// <script setup> de verdade (API falsa) e renderiza a página (Vue SSR + jsdom), com os menus do
// reka-ui sempre abertos (dublês que desenham o conteúdo no lugar):
//  - barra: [Buscar por SKU ou nome...] (300px, 28px) [Estoque ▾] [Lotes ▾] (M-668, 08/12/2026) [Layout ▾]
//    [Excel ▾] "Reposição [N] dias" "68 produtos · 3 lotes" e [+ Criar lote] (quem edita); sem a moldura cinza; saíram
//    "mostrar lotes fechados", "reposição:" e, do alto, "Exportar lote…" e "Excel" (de todas as sub-abas);
//  - Buscar: codigo_estoque, sku, nome_estoque e Descrição, sem maiúscula nem acento (e só eles);
//  - cada filtro: Estoque (botão e Layout, o mesmo estado; os dois acendem), Produto modelo, Produto
//    modelo fabricante e Cor (nomes A–Z com número na ordem, "(em branco)" no fim, "Buscar modelo…" ou
//    "Buscar cor…" com mais de 8, nome novo entra marcado), Custo e 30d (Igual a, Maior que, Menor que;
//    vírgula decimal, ponto milhar; vazio ou inválido = sem filtro), Reposição (Falta, Sem dado, Sobra);
//  - juntos (e), com a coluna escondida, linha sem número, tudo marcado / nada marcado;
//  - Layout: as 8 caixinhas (começam marcadas), Descrição com a cor (e o trecho do fabricante) de volta,
//    "Filtrar" em todas menos Código, várias caixas abertas (M-668: Lote e Lotes fechados saíram do Layout;
//    o menu Lotes e as regras dele estão em importacao-m410.cjs);
//  - o que fica guardado (as colunas e a Situação dos lotes, uma chave de cada para os 3 departamentos) e
//    o que não (os filtros);
//  - sem linhas ("Nenhum produto com esse filtro. Limpar filtro", limpa tudo), sem lote;
//  - os dois arquivos do Excel ▾ (a lista da tela, .xlsx feito aqui, e o do lote, do servidor);
//  - menu aberto segura a releitura automática;
//  - M-473 (04/12/2026): a ordem das colunas pelo Layout ▾ (a peça comum, composables/useOrdemColunas.ts,
//    de verdade; as regras dela em ordem-colunas.cjs; o arrasto com o ponteiro, em importacao-m410.cjs);
//  - os EXEMPLOS do pedido: Celular 68 (Positivo 51, Zerado 17; Cor 12 nomes, Laranja 6, 6 em branco;
//    Custo Igual a 630: 4, Maior que 600: 54; 30d Maior que 100: 9; Falta 17, Sobra 51; "a17 pro max":
//    8) e Mala 371 (modelo 16 nomes e 13 em branco; fabricante 17 e 17; sem os lotes fechados, "371
//    produtos · 0 lotes").
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { JSDOM } = require('jsdom')
const { pecaDaOrdem } = require('./topo-cadastros.cjs')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function lib(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, require)
  return mod.exports
}
const F = lib('../lib/importacaoFiltros.ts')
const PLANILHA = lib('../lib/planilhaXlsx.ts')
const TITULO = lib('../lib/tituloLimpo.ts')
const DATA = lib('../lib/date.ts')
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': DATA,
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': TITULO,
  '~/lib/planilhaXlsx': PLANILHA,
  '~/lib/importacaoFiltros': F,
  // M-275 (02/12/2026): as regras do painel do lote (a página usa as contas da entrada de estoque).
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}

// M-473: a peça da ordem, uma por página; `ordem` = o que ela deu à tela (o `mover` é o soltar do
// arrasto) e o `montar`, que lê a guardada. `navegador` = o localStorage só dela.
let ordem
let navegador = {}
LIBS['~/composables/useOrdemColunas'] = {
  useOrdemColunas(...a) {
    let montar
    const peca = pecaDaOrdem({
      onMounted: (fn) => { montar = fn },
      localStorage: { getItem: (k) => navegador[k] ?? null, setItem: (k, v) => { navegador[k] = v }, removeItem: (k) => { delete navegador[k] } },
    })
    ordem = peca.useOrdemColunas(...a)
    ordem.montar = montar
    return ordem
  },
}

// Ícones e o Popover do reka-ui como dublês: o menu aparece no HTML, no lugar (sempre aberto).
const icone = { render: () => Vue.h('i') }
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const REKA = {
  PopoverRoot: passa,
  PopoverTrigger: passa,
  PopoverPortal: passa,
  PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', { ...attrs }, slots.default?.()) },
}
const montados = []
const VUE_DA_PAGINA = { ...Vue, onMounted: (fn) => { montados.push(fn) } }
function requerer(nome) {
  if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
  if (nome === 'reka-ui') return REKA
  if (nome === 'vue') return VUE_DA_PAGINA
  return LIBS[nome] || require(nome)
}

// ─── o componente das caixas (de verdade) ─────────────────────────────────────────
function componenteSfc(rel, id) {
  const filename = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], `${rel}: SFC parse`)
  const script = compileScript(descriptor, { id, inlineTemplate: false })
  const tpl = compileTemplate({
    source: descriptor.template.content, filename, id,
    compilerOptions: { isTS: true, bindingMetadata: script.bindings },
  })
  assert.deepEqual(tpl.errors, [], `${rel}: template compila`)
  const render = {}
  new Function('exports', 'require', transpile(tpl.code))(render, require)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))((n) => (n === 'vue' ? Vue : requerer(n)), mod, mod.exports)
  return { descriptor, C: { ...mod.exports.default, render: render.render } }
}
const CAIXAS = componenteSfc('../components/ImportacaoCaixas.vue', 'caixas')

// ─── a página ──────────────────────────────────────────────────────────────────
const filename = path.resolve(__dirname, '../pages/importacao.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [], 'SFC parse')
const script = compileScript(descriptor, { id: 'importacao', inlineTemplate: false })
const tpl = compileTemplate({
  source: descriptor.template.content, filename, id: 'importacao',
  compilerOptions: { isTS: true, bindingMetadata: script.bindings },
})
assert.deepEqual(tpl.errors, [], 'template compila')
const render = {}
new Function('exports', 'require', transpile(tpl.code))(render, require)
const codigo = transpile(script.content).replace(/import\.meta\.client/g, 'false')
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const TPL = semComentario(descriptor.template.content)
const SCRIPT = semComentario(descriptor.scriptSetup.content)

const AUTO = ['definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'useRouter', 'useToasts', 'onBeforeUnmount']
const desmontados = []
function componente(g) {
  const valores = {
    definePageMeta: () => {},
    useApi: () => ({ api: g.api, url: (u) => u }),
    useAuthStore: () => g.auth,
    useRoute: () => ({ query: { cat: g.cat } }),
    useRouter: () => ({ replace: async () => {} }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    onBeforeUnmount: (fn) => { desmontados.push(fn) },
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...AUTO, codigo)(requerer, mod, mod.exports, ...AUTO.map((n) => valores[n]))
  return { ...mod.exports.default, render: render.render }
}

// ─── API falsa ───────────────────────────────────────────────────────────────────
const produto = (id, o = {}) => ({
  id, sku: o.codigo_estoque || id, modelo_bling: `Produto ${id}`, categoria: 'celular', fornecedor: null, modelo_china: null,
  cor_china: null, fechamento: null, tsa: null, cor: null, custo_bling: '560.00', estoque_bling: 0, vendas_30d: 0,
  estoque_partes: null, duimp: null, ncm: null, nome_gerado: '', bling_sync_status: null, bling_sync_marked_at: null,
  bling_product_id: null, bling_sync_error: null, bling_sync_attempted_at: null, bling_sync_done_at: null,
  lote_quantidades: {}, valor_usd: null, valor_brl_realizado: null, frete_type: 'regular', lote_valores_usd: {},
  lote_custos_manuais: {}, lote_target_skus: {}, lote_item_ids: {}, codigo_estoque: null, nome_estoque: null,
  china: null, produto_modelo: null, produto_modelo_fabricante: null, centro_custo: null, ...o,
})
const lote = (id, nome, o = {}) => ({
  id, nome, abertura: '2026-05-11', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0,
  prazo: null, is_aberto: true, transportadora: 'king', taxa: 5.6, frete_pct: 0.18, adicional: 12,
  bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0,
  di_numero: null, tem_simulacao_pdf: false, tem_di_pdf: false, di_pagamento: null, ...o,
})
const PRAZO = { celular: 30, mala: 120, eletro: 60 }
function apiFalsa(cat, servidor, chamadas) {
  return async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    chamadas.push({ url, method: metodo, body: opts.body })
    const rota = url.split('?')[0]
    if (rota === '/api/importacao/config') return { categoria: cat, tempo_reposicao: PRAZO[cat], tempo_estoque: 30 }
    if (rota === '/api/importacao/products' && metodo === 'GET') return servidor.produtos.map((p) => JSON.parse(JSON.stringify(p)))
    if (rota === '/api/importacao/lotes' && metodo === 'GET') return servidor.lotes.map((l) => ({ ...l }))
    if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
    if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
    if (rota === '/api/importacao/categoria-counts') return { celular: 68, eletro: 19, mala: 371 }
    // M-280: o número da aba Lote (o resumo dos lotes, sem categoria).
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 14, previsto: '0', realizado: '0', saldo: '0', quantidade: 0 } }
    if (rota === '/api/importacao/cotacao/params') return { categoria: cat, taxa_cambio: 5.1, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
    if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
    if (metodo !== 'GET') return { ok: true }
    throw new Error(`API não esperada: ${metodo} ${url}`)
  }
}
const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }
const LEITOR = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } }

async function abrir({ cat, produtos, lotes, auth = ADMIN }) {
  const chamadas = []
  const servidor = { produtos: produtos.map((p) => JSON.parse(JSON.stringify(p))), lotes }
  montados.length = 0
  desmontados.length = 0
  const C = componente({ cat, auth, api: apiFalsa(cat, servidor, chamadas) })
  const caixa = { estado: null }
  const avisos = []
  const registrar = (app) => {
    app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
    app.component('CertificacoesPainel', { props: ['embutido'], render: () => Vue.h('div', { 'data-certificacoes': '' }) })
    app.component('ImportacaoCaixas', CAIXAS.C)
    // M-275: o painel do lote (testado em tests/importacao-m275.cjs).
    app.component('ImportacaoLotePainel', { render: () => null })
    // M-280: a aba Lote (testada em tests/importacao-m280.cjs).
    app.component('ImportacaoLotes', { render: () => null })
    // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês.
    for (const n of ['ImportacaoCotacao', 'ImportacaoSimulador']) app.component(n, { render: () => null })
    // M-803 (11/12/2026): o Gerente da Compras (a 1ª aba de cima); aqui só o dublê.
    app.component('GerenteArea', { render: () => null })
    app.config.warnHandler = (msg) => avisos.push(msg)
  }
  const app = Vue.createSSRApp({
    ...C,
    async setup(p, ctx) {
      const s = await C.setup(p, ctx)
      caixa.estado = Vue.proxyRefs(s)
      return s
    },
  })
  registrar(app)
  const html = await renderToString(app)
  assert.deepEqual(avisos, [], `${cat}: render sem aviso do Vue`)
  assert.equal(caixa.estado.errorText, null, `${cat}: loadAll sem erro`)
  const deNovo = async () => {
    const app2 = Vue.createSSRApp({ ...C, setup: () => caixa.estado })
    registrar(app2)
    const doc = new JSDOM(await renderToString(app2)).window.document
    assert.deepEqual(avisos, [], `${cat}: render sem aviso do Vue`)
    return doc
  }
  return { doc: new JSDOM(html).window.document, estado: caixa.estado, chamadas, deNovo, servidor, montados: [...montados], desmontados: [...desmontados] }
}

const texto = (el) => el.textContent.replace(/\s+/g, ' ').trim()
function grade(doc) {
  const tabela = doc.querySelector('table.estoque-grid')
  assert.ok(tabela, 'grade da aba Importação')
  const linhasCab = [...tabela.querySelectorAll('thead > tr')]
  const esquerda = [...linhasCab[0].children].filter((c) => !c.classList.contains('lote-nome'))
  const lotes = [...linhasCab[0].querySelectorAll('th.lote-nome')].map(texto)
  const corpo = [...tabela.querySelectorAll('tbody > tr')]
  return { tabela, linhasCab, esquerda, lotes, corpo }
}
const barra = (doc) => {
  const b = doc.querySelector('[data-barra-importacao]')
  assert.ok(b, 'barra da sub-aba Importação')
  return b
}
const menu = (doc, nome) => {
  const m = doc.querySelector(`[data-menu-${nome}]`)
  assert.ok(m, `menu ${nome}`)
  return m
}
const botao = (doc, acao) => doc.querySelector(`[data-acao="${acao}"]`)
const cheio = (b) => b.classList.contains('bg-primary') && b.classList.contains('border-primary') && b.classList.contains('text-primary-foreground')
const codigos = (estado) => estado.filteredProducts.map((p) => p.codigo_estoque)
const conta = (estado) => estado.filteredProducts.length
// Deixa marcadas só as caixas `marcadas` do filtro (o resto desmarcado).
const soMarcadas = (estado, f, ...marcadas) =>
  estado.definirDesmarcadas(f, estado.opcoesDoFiltro(f).map((o) => o.valor).filter((v) => !marcadas.includes(v)))
const MSG_FILTRO = 'Nenhum produto com esse filtro. Limpar filtro'
// "Marcar todas · Limpar" (o compilador tira o espaço entre os elementos; o gap da linha separa).
const MARCAR_LIMPAR = ['Marcar todas', '·', 'Limpar']
const partes = (el) => [...el.children].map(texto)

// ─── os exemplos do pedido ─────────────────────────────────────────────────────────
// Celular (68): Positivo 51 e Zerado 17; Cor 12 nomes (Laranja 6) e 6 em branco; Custo Igual a 630: 4 e
// Maior que 600: 54; 30d Maior que 100: 9; Reposição (prazo 30) Falta 17 e Sobra 51; "a17 pro max": 8.
const CORES = ['Laranja', 'Azul', 'Preto', 'Branco', 'Verde', 'Roxo', 'Rosa', 'Cinza', 'Dourado', 'Prata', 'Vermelho', 'Amarelo']
function celular68() {
  const ps = []
  for (let i = 0; i < 68; i++) {
    const cor = i < 6 ? 'Laranja' : i >= 62 ? null : CORES[1 + ((i - 6) % 11)]
    const nome = i < 8 ? `Uranyx A17 Pro Max 12.${100 + i}` : `Uranyx Z${i} 8.256`
    ps.push(produto(`c${i}`, {
      codigo_estoque: `dg${100 + i}.ci`,
      nome_estoque: cor ? `${nome} - ${cor}` : nome,
      cor,
      custo_bling: i < 4 ? '630.00' : i < 54 ? '700.00' : '500.00',
      estoque_bling: i < 9 ? 200 + i : i < 51 ? 10 + i : 0,
      vendas_30d: i < 9 ? 101 + i : 1 + (i % 5),
      fornecedor: 'Shenzhen Uranyx',
    }))
  }
  return ps
}
// Mala (371): Produto modelo com 16 nomes e 13 em branco; fabricante com 17 nomes e 17 em branco.
function mala371() {
  const modelos = Array.from({ length: 16 }, (_, k) => `Modelo ${k + 1}`)
  const fabricantes = Array.from({ length: 17 }, (_, k) => `PP-DT${800 + k}`)
  return Array.from({ length: 371 }, (_, i) => produto(`m${i}`, {
    categoria: 'mala', codigo_estoque: `b${String(i).padStart(3, '0')}.14`, nome_estoque: `Mala ${i} tamanho 14`,
    produto_modelo: i < 358 ? modelos[i % 16] : null,
    produto_modelo_fabricante: i < 354 ? fabricantes[i % 17] : null,
    estoque_bling: 5, vendas_30d: 1,
  }))
}
const LOTES_CELULAR = [lote('ag299', 'ag299'), lote('ag300', 'AG300', { taxa: null, frete_pct: null }), lote('ag232', 'AG232', { is_aberto: false, fechamento: '2026-09-01' })]

;(async () => {
  // ══════════════════════════════════ as regras (lib/importacaoFiltros.ts)
  {
    // Número digitado: vírgula decimal, ponto milhar; vazio ou inválido = null (sem filtro).
    for (const [t, n] of [['630', 630], ['630,5', 630.5], ['1.234', 1234], ['1.234,56', 1234.56], [' 600 ', 600], ['R$ 630,00', 630], ['0', 0], ['1.000.000', 1000000]]) {
      assert.equal(F.numeroDigitado(t), n, `"${t}"`)
    }
    for (const t of ['', '   ', 'abc', '630.50', '1.5', '1.23', '-5', '1e3', '6,3,0', null, undefined]) {
      assert.equal(F.numeroDigitado(t), null, `"${t}" = sem filtro`)
    }
    // Comparação: Maior e Menor não incluem o igual; sem número não passa; desligado passa.
    const f = (op, texto) => ({ op, texto })
    assert.equal(F.passaNumero(630, f('eq', '630')), true)
    assert.equal(F.passaNumero(630, f('gt', '630')), false, 'Maior que não inclui o igual')
    assert.equal(F.passaNumero(630, f('lt', '630')), false, 'Menor que não inclui o igual')
    assert.equal(F.passaNumero(631, f('gt', '630')), true)
    assert.equal(F.passaNumero(629, f('lt', '630')), true)
    assert.equal(F.passaNumero(null, f('gt', '0')), false, 'sem número não passa')
    assert.equal(F.passaNumero(null, f('gt', '')), true, 'vazio = sem filtro')
    assert.equal(F.passaNumero(null, f('gt', '630.50')), true, 'inválido = sem filtro')
    assert.equal(F.passaNumero(630.004, f('eq', '630'), 2), true, 'Custo em centavos, como a tela')
    assert.equal(F.passaNumero(630.004, f('eq', '630')), false)
    assert.equal(F.passaNumero(101, f('gt', '100,5')), true)
    assert.equal(F.numeroLigado(f('eq', '630')), true)
    assert.equal(F.numeroLigado(f('eq', 'x')), false)
    // Estoque e Reposição.
    assert.deepEqual([-1, 0, 3, null, undefined].map(F.chaveEstoque), ['negativo', 'zerado', 'positivo', null, null])
    assert.deepEqual([-1, 0, 3, null].map(F.chaveReposicao), ['falta', 'sobra', 'sobra', 'sem_dado'])
    assert.deepEqual(F.OPCOES_ESTOQUE.map((o) => o.rotulo), ['Negativo', 'Positivo', 'Zerado'])
    assert.deepEqual(F.OPCOES_REPOSICAO.map((o) => o.rotulo), ['Falta', 'Sem dado', 'Sobra'])
    // Nomes: A–Z com o número na ordem, sem repetir, "(em branco)" no fim.
    const ops = F.opcoesDeNomes(['Kit 10', 'Kit 2', null, 'Azul', ' Kit 2 ', '', 'ábaco'])
    assert.deepEqual(ops.map((o) => o.rotulo), ['ábaco', 'Azul', 'Kit 2', 'Kit 10', '(em branco)'])
    assert.equal(ops.at(-1).valor, '')
    assert.deepEqual(F.opcoesDeNomes(['B', 'A']).map((o) => o.rotulo), ['A', 'B'], 'sem branco, sem "(em branco)"')
    // Caixas: tudo marcado = sem filtro; nada = nenhuma; desmarcada que não existe mais não liga.
    const cores = F.opcoesDeNomes(['Azul', 'Preto', null])
    assert.equal(F.caixasLigado([], cores), false)
    assert.equal(F.caixasLigado(['Verde'], cores), false, 'só nome que não existe: desligado')
    assert.equal(F.caixasLigado(['Azul'], cores), true)
    assert.equal(F.passaCaixas('Azul', ['Azul'], cores), false)
    assert.equal(F.passaCaixas('Bege', ['Azul'], cores), true, 'nome novo entra marcado')
    assert.equal(F.passaCaixas(null, ['Azul'], cores), false, 'sem chave não passa com o filtro ligado')
    assert.equal(F.passaCaixas(null, [], cores), true)
    const nada = cores.map((o) => o.valor)
    assert.ok(['Azul', 'Preto', ''].every((c) => !F.passaCaixas(c, nada, cores)), 'nada marcado = nenhuma linha')
    // Busca: sem maiúscula nem acento; a busca de dentro da caixa só esconde nomes (o branco fica).
    assert.equal(F.passaBusca(['Uranyx A17 Pró Max'], 'a17 PRO max'), true)
    assert.equal(F.passaBusca(['Ação'], 'acao'), true)
    assert.equal(F.passaBusca([null, 'x'], ''), true)
    assert.equal(F.passaBusca([null, undefined], 'x'), false)
    assert.equal(F.nomeEscondido({ valor: 'Laranja', rotulo: 'Laranja' }, 'azu'), true)
    assert.equal(F.nomeEscondido({ valor: 'Azul Tiffany', rotulo: 'Azul Tiffany' }, 'AZU'), false)
    assert.equal(F.nomeEscondido({ valor: '', rotulo: '(em branco)' }, 'azu'), false, '"(em branco)" fica')
    // Layout: as caixinhas, na ordem; "Filtrar" em todas menos Código. M-668: sem Lote e Lotes fechados.
    assert.deepEqual(F.COLUNAS_LAYOUT.map((c) => c.rotulo), ['Produto modelo', 'Produto modelo fabricante', 'Cor', 'Código', 'Custo', 'Estoque', '30d', 'Reposição'])
    assert.deepEqual(F.COLUNAS_LAYOUT.filter((c) => !c.filtro).map((c) => c.chave), ['codigo'])
    assert.equal(F.CHAVE_COLUNAS_OCULTAS, 'importacao.colunasOcultas')
    assert.deepEqual(F.lerColunasOcultas('cor, lotes_fechados,xyz,cor,descricao,duimp,lote'), ['cor'], 'só as do Layout (Descrição, DUIMP e as duas dos lotes, não)')
    assert.equal(F.CHAVE_SITUACOES_LOTE_OCULTAS, 'importacao.situacoesLoteOcultas')
    assert.deepEqual(F.lerColunasOcultas(null), [])
    assert.deepEqual(F.PLACEHOLDER_BUSCA, { produto_modelo: 'Buscar modelo…', produto_modelo_fabricante: 'Buscar modelo…', cor: 'Buscar cor…' })
    assert.deepEqual(F.ROTULO_NUMERO, { custo: 'R$', vendas_30d: 'Vendas' })
    assert.deepEqual(F.COMPARACOES.map((c) => c.rotulo), ['Igual a', 'Maior que', 'Menor que'])
    assert.equal(F.textoContagem(68, 3), '68 produtos · 3 lotes')
    assert.equal(F.textoContagem(1, 1), '1 produto · 1 lote')
    assert.equal(F.textoContagem(371, 0), '371 produtos · 0 lotes')
    // M-517 (05/12/2026): o arquivo virou "compras-…".
    assert.equal(F.nomeArquivoLista('celular', '2026-12-02'), 'compras-celular-2026-12-02.xlsx')
    assert.deepEqual([null, '', 'x', '630.00', 0, -247].map(F.numeroOuVazio), ['', '', '', 630, 0, -247])
  }

  // ══════════════════════════════════ ImportacaoCaixas (o componente)
  {
    const setup = (props) => {
      const emitidos = []
      const s = CAIXAS.C.setup(Vue.shallowReactive(props), { emit: (ev, v) => emitidos.push([ev, v]), expose() {} })
      return { s, emitidos }
    }
    const nove = F.opcoesDeNomes(['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', null])
    let { s, emitidos } = setup({ chave: 'cor', opcoes: nove, desmarcadas: ['B'], placeholderBusca: 'Buscar cor…' })
    assert.equal(s.comBusca.value, true, '9 nomes: com a busca')
    s.marcar('B', true)
    s.marcar('C', false)
    s.marcarTodas(true)
    s.marcarTodas(false)
    assert.deepEqual(emitidos, [
      ['update:desmarcadas', []],
      ['update:desmarcadas', ['B', 'C']],
      ['update:desmarcadas', []],
      ['update:desmarcadas', ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', '']],
    ], 'marcar, desmarcar, Marcar todas e Limpar (todas, também as escondidas)')
    s.busca.value = 'c'
    assert.deepEqual(nove.filter((o) => s.escondido(o)).map((o) => o.valor), ['A', 'B', 'D', 'E', 'F', 'G', 'H', 'I'], 'a busca só esconde nomes; o "(em branco)" fica')
    // 8 nomes (+ o branco): sem busca; sem placeholder (Estoque, Reposição): sem busca.
    assert.equal(setup({ chave: 'cor', opcoes: F.opcoesDeNomes(['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', null]), desmarcadas: [], placeholderBusca: 'Buscar cor…' }).s.comBusca.value, false)
    assert.equal(setup({ chave: 'x', opcoes: nove, desmarcadas: [] }).s.comBusca.value, false)
    // O desenho: busca no alto, "Marcar todas · Limpar", as caixas (marcada = não desmarcada).
    const app = Vue.createSSRApp({ render: () => Vue.h(CAIXAS.C, { chave: 'cor', opcoes: nove, desmarcadas: ['B'], placeholderBusca: 'Buscar cor…' }) })
    const d = new JSDOM(await renderToString(app)).window.document
    const raiz = d.querySelector('[data-caixas="cor"]')
    assert.equal(raiz.querySelector('input[type="search"]').placeholder, 'Buscar cor…')
    assert.deepEqual(partes(raiz.children[1]), MARCAR_LIMPAR)
    const caixas = [...raiz.querySelectorAll('input[type="checkbox"]')]
    assert.deepEqual(caixas.map((c) => c.closest('label').textContent.trim()), ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', '(em branco)'])
    assert.deepEqual(caixas.map((c) => c.checked), [true, false, true, true, true, true, true, true, true, true])
    assert.ok(caixas.every((c) => c.classList.contains('accent-primary') && c.classList.contains('size-4')), 'caixinha de 16px na cor do tema')
  }

  // ══════════════════════════════════ fonte: barra, o que saiu, ligações
  {
    assert.doesNotMatch(TPL + SCRIPT, /showClosedLotes|mostrar lotes fechados|reposicaoFiltro|reposição:|loteExport|Exportar lote/, 'saíram "mostrar lotes fechados", "reposição:" e "Exportar lote…"')
    // A barra da sub-aba Importação (as das outras sub-abas não mudam).
    const barraTpl = TPL.slice(TPL.indexOf('data-barra-importacao'), TPL.indexOf('class="grade-e-painel"'))
    assert.ok(barraTpl.length > 1000, 'achou a barra')
    assert.doesNotMatch(TPL.slice(TPL.indexOf("v-if=\"tab === 'mala'\""), TPL.indexOf('data-barra-importacao')), /bg-muted\/30 border rounded-md px-3 py-2/, 'barra sem a moldura cinza')
    // Os quatro menus pelo estado (seguram a releitura) e o Excel zera a escolha ao abrir. M-668: o Lotes.
    assert.match(TPL, /<PopoverRoot :open="menuEstoqueAberto"/)
    assert.match(TPL, /<PopoverRoot :open="menuLotesAberto" @update:open="\(v: boolean\) => \(menuLotesAberto = v\)">/)
    assert.match(TPL, /<PopoverRoot :open="menuLayoutAberto"/)
    assert.match(TPL, /<PopoverRoot :open="menuExcelAberto" @update:open="aoAbrirFecharExcel">/)
    assert.match(SCRIPT, /if \(menuEstoqueAberto\.value \|\| menuLotesAberto\.value \|\| menuLayoutAberto\.value \|\| menuExcelAberto\.value\) return true/)
    // Trocar de departamento zera os filtros (o watch não roda no SSR do teste: conferido no fonte) e
    // não mexe na busca.
    const trocar = SCRIPT.slice(SCRIPT.indexOf('watch(categoria, (c) => {'), SCRIPT.indexOf('// ── Mala: cell editing'))
    assert.match(trocar, /fecharPainelLote\(\)\s*zerarFiltros\(\)/)
    assert.doesNotMatch(trocar, /search\.value = ''/, 'a busca fica')
    // As colunas ficam neste navegador; os filtros não (nada deles vai ao localStorage). M-668: e a
    // Situação dos lotes (a escolha dos lotes pelo nome, não).
    assert.match(SCRIPT, /localStorage\.getItem\(CHAVE_COLUNAS_OCULTAS\)/)
    assert.match(SCRIPT, /localStorage\.setItem\(CHAVE_COLUNAS_OCULTAS, v\.join\(','\)\)/)
    assert.match(SCRIPT, /localStorage\.getItem\(CHAVE_SITUACOES_LOTE_OCULTAS\)/)
    assert.match(SCRIPT, /localStorage\.setItem\(CHAVE_SITUACOES_LOTE_OCULTAS, v\.join\(','\)\)/)
    assert.equal((SCRIPT.match(/localStorage\./g) || []).length, 4, 'só as colunas e a Situação dos lotes vão ao navegador')
    // O Excel de um lote é a rota de sempre.
    assert.match(SCRIPT, /fetch\(url\(`\/api\/importacao\/lotes\/\$\{loteId\}\/excel`\)/)
    // Só variáveis do tema na barra e nos menus (nada de azul, cinza ou cor fixa).
    assert.doesNotMatch(barraTpl, /(bg|text|border|accent)-(blue|gray|slate|zinc|neutral|sky|indigo)-\d|#[0-9a-f]{3,6}\b|rgb\(/i, 'só as cores do tema')
  }

  // ══════════════════════════════════ Celular (68): barra, cada filtro, juntos, Layout
  {
    const { doc, estado, deNovo } = await abrir({ cat: 'celular', produtos: celular68(), lotes: LOTES_CELULAR })
    // Barra: na ordem, sem moldura; busca 384px e 28px; M-409 (03/12/2026): tudo da esquerda, o Criar
    // lote depois do prazo e a contagem no fim.
    const b = barra(doc)
    assert.ok(!/bg-muted|rounded-md|border\b/.test(b.className), 'sem a moldura cinza')
    assert.ok(b.classList.contains('flex-wrap'), 'em tela estreita, quebra a linha')
    const pecas = [...b.children].filter((el) => ![...el.attributes].some((a) => a.name.startsWith('data-menu-')))
    assert.deepEqual(pecas.map((el) => el.getAttribute('data-acao') || el.getAttribute('data-contagem') != null && 'contagem' || (el.hasAttribute('data-prazo-reposicao') && 'reposicao') || (el.querySelector('input[type="search"]') && 'busca')),
      ['busca', 'estoque', 'lotes', 'layout', 'excel', 'reposicao', 'criar-lote', 'contagem'])
    const busca = b.querySelector('input[type="search"]')
    assert.equal(busca.placeholder, 'Buscar por SKU ou nome...')
    assert.ok(busca.classList.contains('h-7'), '28px')
    assert.ok(['flex-1', 'min-w-[200px]', 'max-w-sm'].every((c) => pecas[0].classList.contains(c)), '384px (em tela menor, a largura que couber)')
    assert.deepEqual(pecas.slice(1, 5).map(texto), ['Estoque', 'Lotes', 'Layout', 'Excel'])
    for (const p of pecas.slice(1, 5)) assert.ok(p.classList.contains('h-7') && !cheio(p), `${texto(p)}: 28px, sem filtro`)
    assert.equal(texto(pecas[6]), 'Criar lote')
    assert.equal(texto(pecas[7]), '68 produtos · 3 lotes')
    // M-668: o Lotes é igual ao Estoque (as classes, a seta) e tem a dica dele.
    assert.deepEqual([pecas[2].className, pecas[2].children.length, pecas[2].title], [pecas[1].className, pecas[1].children.length, 'Filtrar os lotes pela Situação ou pelo nome'])
    assert.ok(pecas.every((p) => !p.classList.contains('ml-auto')), 'nada empurrado para a direita')
    assert.doesNotMatch(texto(doc.body), /mostrar lotes fechados|reposição:|Exportar lote/)
    // Estoque ▾: "Marcar todas · Limpar", Negativo, Positivo, Zerado (todas marcadas).
    const mEst = menu(doc, 'estoque')
    assert.deepEqual(partes(mEst.querySelector('[data-caixas="estoque"]').children[0]), MARCAR_LIMPAR)
    assert.deepEqual([...mEst.querySelectorAll('label')].map(texto), ['Negativo', 'Positivo', 'Zerado'])
    assert.ok([...mEst.querySelectorAll('input[type="checkbox"]')].every((c) => c.checked))
    assert.equal(mEst.querySelector('input[type="search"]'), null, 'sem busca no Estoque')
    assert.ok(mEst.classList.contains('w-64') && !mEst.classList.contains('w-56'), 'M-668: o menu do Estoque no padrão (256px)')
    // Lotes ▾ (M-668): um só "Marcar todas · Limpar"; LOTE (todos, A–Z, em maiúsculas, com a Situação) e SITUAÇÃO.
    const mLot = menu(doc, 'lotes')
    assert.equal(mLot.className, mEst.className, 'como o do Estoque')
    assert.deepEqual(partes(mLot.children[0]), MARCAR_LIMPAR)
    assert.equal(mLot.querySelectorAll('button').length, 2)
    assert.deepEqual([...mLot.children].slice(1).map((g) => [texto(g.children[0]), g.classList.contains('border-t')]), [['Lote', true], ['Situação', true]])
    assert.deepEqual([...mLot.querySelectorAll('input[type="checkbox"]')].map((c) => [c.getAttribute('data-opcao-filtro'), partes(c.closest('label')).join(' ').trim(), c.checked]), [
      ['lote:ag232', 'AG232 Fechado', true], ['lote:ag299', 'AG299 Aberto', true], ['lote:ag300', 'AG300 Aberto', true],
      ['situacao:aberto', 'Aberto', true], ['situacao:fechado', 'Fechado', true],
    ])
    // Layout ▾: "Marcar todas · Limpar" e as 8 caixinhas marcadas; "Filtrar" em todas menos Código (M-668: sem
    // Lote e sem Lotes fechados).
    const mLay = menu(doc, 'layout')
    assert.deepEqual(partes(mLay.children[0]), [...MARCAR_LIMPAR, '·', 'Ordem original'])
    const itens = [...mLay.querySelectorAll('[data-layout-item]')]
    assert.deepEqual(itens.map((i) => texto(i.querySelector('label'))), ['Produto modelo', 'Produto modelo fabricante', 'Cor', 'Código', 'Custo', 'Estoque', '30d', 'Reposição'])
    assert.ok(itens.every((i) => i.querySelector('input[type="checkbox"]').checked), 'começam marcadas')
    assert.deepEqual(itens.map((i) => i.querySelector('[data-filtrar]') ? texto(i.querySelector('[data-filtrar]')) : null),
      ['Filtrar', 'Filtrar', 'Filtrar', null, 'Filtrar', 'Filtrar', 'Filtrar', 'Filtrar'])
    assert.doesNotMatch(texto(mLay), /Descrição|DUIMP|NCM|Lote/, 'Descrição, DUIMP, NCM, Lote e Lotes fechados fora do Layout')
    assert.equal(mLay.querySelector('[data-nome-lote], [data-filtrar="lote"], [data-campo="layout-lote"], [data-campo="layout-lotes_fechados"]'), null)
    assert.ok(mLay.getAttribute('style').includes('max-height') && mLay.classList.contains('overflow-y-auto'), 'o menu rola por dentro')
    // Excel ▾: "Baixar em Excel", a lista (marcada) e "Um lote" com os lotes à vista; "Baixar".
    const mExc = menu(doc, 'excel')
    assert.equal(texto(mExc.children[0]), 'Baixar em Excel')
    const modos = [...mExc.querySelectorAll('[data-excel-modo]')]
    assert.deepEqual(modos.map((r) => texto(r.closest('label'))), ['A lista como está na tela', 'Um lote'])
    assert.deepEqual(modos.map((r) => r.checked), [true, false])
    assert.deepEqual([...mExc.querySelectorAll('[data-excel-lote]')].map((r) => texto(r.closest('label'))), ['ag299', 'AG300', 'AG232'])
    assert.ok(mExc.querySelector('[data-excel-lote] + span').classList.contains('uppercase'), 'nome do lote em maiúsculas, como no cabeçalho')
    assert.equal(texto(botao(doc, 'excel-baixar')), 'Baixar')
    assert.equal(botao(doc, 'excel-baixar').disabled, false)

    // ── Buscar: codigo_estoque, sku, nome_estoque e Descrição; sem maiúscula nem acento; só eles.
    estado.search = 'a17 pro max'
    assert.equal(conta(estado), 8, 'EXEMPLO: "a17 pro max" acha 8')
    estado.search = 'A17 PRÓ MÁX'
    assert.equal(conta(estado), 8, 'sem maiúscula nem acento')
    estado.search = 'dg105.ci'
    assert.deepEqual(codigos(estado), ['dg105.ci'], 'pelo código')
    estado.search = 'z20 8.256 - azul'
    assert.equal(conta(estado), 0, 'Z20 não é azul')
    estado.search = 'shenzhen'
    assert.equal(conta(estado), 0, 'o fornecedor não entra mais na busca')
    estado.search = 'Produto c0'
    assert.equal(conta(estado), 0, 'nem o nome digitado de antes (modelo_bling)')
    estado.search = ''
    assert.equal(conta(estado), 68)

    // ── Estoque (botão e Layout: o mesmo estado; os dois acendem).
    soMarcadas(estado, 'estoque', 'positivo')
    assert.equal(conta(estado), 51, 'EXEMPLO: Positivo 51')
    soMarcadas(estado, 'estoque', 'zerado')
    assert.equal(conta(estado), 17, 'EXEMPLO: Zerado 17')
    soMarcadas(estado, 'estoque', 'negativo')
    assert.equal(conta(estado), 0)
    soMarcadas(estado, 'estoque', 'positivo', 'zerado')
    assert.equal(conta(estado), 68, 'no mesmo filtro soma (ou)')
    assert.equal(estado.filtroLigado('estoque'), true, 'Negativo desmarcado: ligado')
    estado.alternarFiltroAberto('estoque')
    let d = await deNovo()
    assert.ok(cheio(botao(d, 'estoque')) && cheio(botao(d, 'layout')), 'os dois acendem')
    assert.equal(botao(d, 'estoque').getAttribute('data-filtro-ligado'), '1')
    const linkEst = menu(d, 'layout').querySelector('[data-filtrar="estoque"]')
    assert.equal(texto(linkEst), 'Filtro ligado')
    assert.ok(linkEst.classList.contains('font-bold'), '"Filtro ligado" em negrito')
    // A caixa do Layout mostra o mesmo estado do botão.
    const doLayout = [...menu(d, 'layout').querySelectorAll('[data-caixa-filtro="estoque"] input[type="checkbox"]')].map((c) => c.checked)
    const doBotao = [...menu(d, 'estoque').querySelectorAll('input[type="checkbox"]')].map((c) => c.checked)
    assert.deepEqual(doLayout, [false, true, true])
    assert.deepEqual(doBotao, doLayout, 'um muda o outro')
    // Linha sem número não passa no Estoque ligado (e passa sem filtro).
    estado.products.push(produto('sem-estoque', { codigo_estoque: 'zz1.ci', nome_estoque: 'Sem estoque', estoque_bling: null }))
    assert.ok(!codigos(estado).includes('zz1.ci'), 'sem número, fora com o Estoque ligado')
    estado.definirDesmarcadas('estoque', [])
    assert.ok(codigos(estado).includes('zz1.ci'), 'tudo marcado = sem filtro')
    assert.equal(estado.filtroLigado('estoque'), false)
    estado.products.pop()
    estado.alternarFiltroAberto('estoque')

    // ── Cor: 12 nomes A–Z e "(em branco)" no fim; Laranja 6; 6 em branco; "Buscar cor…".
    const opCor = estado.opcoesDoFiltro('cor')
    assert.deepEqual(opCor.map((o) => o.rotulo), ['Amarelo', 'Azul', 'Branco', 'Cinza', 'Dourado', 'Laranja', 'Prata', 'Preto', 'Rosa', 'Roxo', 'Verde', 'Vermelho', '(em branco)'])
    soMarcadas(estado, 'cor', 'Laranja')
    assert.equal(conta(estado), 6, 'EXEMPLO: Laranja 6')
    soMarcadas(estado, 'cor', '')
    assert.equal(conta(estado), 6, 'EXEMPLO: 6 em branco')
    soMarcadas(estado, 'cor')
    assert.equal(conta(estado), 0, 'nada marcado = nenhuma linha')
    estado.alternarFiltroAberto('cor')
    d = await deNovo()
    assert.ok(!cheio(botao(d, 'estoque')) && cheio(botao(d, 'layout')), 'só o Layout acende')
    let caixaCor = menu(d, 'layout').querySelector('[data-caixa-filtro="cor"]')
    assert.equal(caixaCor.previousElementSibling.getAttribute('data-layout-item'), 'cor', 'a caixa abre logo abaixo')
    assert.equal(caixaCor.querySelector('input[type="search"]').placeholder, 'Buscar cor…', '12 nomes: com a busca')
    assert.ok([...caixaCor.querySelectorAll('input[type="checkbox"]')].every((c) => !c.checked), 'Limpar: todas desmarcadas')
    // Nome novo entra marcado.
    soMarcadas(estado, 'cor', 'Laranja')
    estado.products.push(produto('novo', { codigo_estoque: 'dg999.ci', nome_estoque: 'Uranyx Novo - Bege', cor: 'Bege', estoque_bling: 1 }))
    assert.ok(estado.opcoesDoFiltro('cor').some((o) => o.valor === 'Bege'))
    assert.deepEqual(codigos(estado).filter((c) => c === 'dg999.ci'), ['dg999.ci'], 'Bege (novo) passa: entra marcado')
    estado.products.pop()
    estado.definirDesmarcadas('cor', [])

    // ── Custo: Igual a (já marcado), Maior que, Menor que e R$.
    estado.alternarFiltroAberto('custo')
    d = await deNovo()
    const caixaCusto = menu(d, 'layout').querySelector('[data-caixa-filtro="custo"]')
    assert.ok(menu(d, 'layout').querySelector('[data-caixa-filtro="cor"]'), 'várias caixas abertas')
    assert.equal(caixaCusto.previousElementSibling.getAttribute('data-layout-item'), 'custo')
    assert.deepEqual([...caixaCusto.querySelectorAll('input[type="radio"]')].map((r) => [texto(r.closest('label')), r.checked]), [['Igual a', true], ['Maior que', false], ['Menor que', false]])
    const campoCusto = caixaCusto.querySelector('[data-campo="filtro-custo-valor"]')
    assert.equal(texto(campoCusto.closest('label').querySelector('span')), 'R$')
    assert.equal(campoCusto.placeholder, '0,00')
    estado.definirNumero('custo', '630')
    assert.equal(conta(estado), 4, 'EXEMPLO: Igual a 630: 4')
    estado.definirComparacao('custo', 'gt')
    estado.definirNumero('custo', '600')
    assert.equal(conta(estado), 54, 'EXEMPLO: Maior que 600: 54')
    estado.definirComparacao('custo', 'lt')
    assert.equal(conta(estado), 14)
    estado.definirNumero('custo', '500')
    assert.equal(conta(estado), 0, 'Menor que não inclui o igual')
    estado.definirComparacao('custo', 'gt')
    estado.definirNumero('custo', '1.000')
    assert.equal(conta(estado), 0, 'ponto é milhar: 1.000 = mil')
    estado.definirNumero('custo', '629,99')
    assert.equal(conta(estado), 54, 'vírgula é decimal')
    estado.definirNumero('custo', '630.50')
    assert.equal(conta(estado), 68, 'inválido = sem filtro')
    assert.equal(estado.filtroLigado('custo'), false)
    estado.definirNumero('custo', '')
    assert.equal(estado.filtroLigado('custo'), false)
    estado.definirNumero('custo', '0')
    estado.products.push(produto('sem-custo', { codigo_estoque: 'zz2.ci', nome_estoque: 'Sem custo', custo_bling: null }))
    assert.ok(!codigos(estado).includes('zz2.ci'), 'sem custo não passa em filtro de número')
    estado.products.pop()
    estado.definirNumero('custo', '')
    estado.definirComparacao('custo', 'eq')

    // ── 30d: iguais, e "Vendas".
    estado.alternarFiltroAberto('vendas_30d')
    d = await deNovo()
    const caixa30 = menu(d, 'layout').querySelector('[data-caixa-filtro="vendas_30d"]')
    assert.equal(texto(caixa30.querySelector('[data-campo="filtro-vendas_30d-valor"]').closest('label').querySelector('span')), 'Vendas')
    assert.equal(caixa30.querySelectorAll('input[type="radio"]').length, 3)
    estado.definirComparacao('vendas_30d', 'gt')
    estado.definirNumero('vendas_30d', '100')
    assert.equal(conta(estado), 9, 'EXEMPLO: 30d Maior que 100: 9')
    estado.products.push(produto('sem-30d', { codigo_estoque: 'zz3.ci', nome_estoque: 'Sem 30d', vendas_30d: null }))
    estado.definirNumero('vendas_30d', '0')
    assert.ok(!codigos(estado).includes('zz3.ci'), 'sem 30d não passa')
    estado.products.pop()
    estado.definirNumero('vendas_30d', '')
    estado.definirComparacao('vendas_30d', 'eq')

    // ── Reposição: Falta, Sem dado, Sobra.
    soMarcadas(estado, 'reposicao', 'falta')
    assert.equal(conta(estado), 17, 'EXEMPLO: Falta 17')
    soMarcadas(estado, 'reposicao', 'sobra')
    assert.equal(conta(estado), 51, 'EXEMPLO: Sobra 51')
    soMarcadas(estado, 'reposicao', 'sem_dado')
    assert.equal(conta(estado), 0)
    estado.definirDesmarcadas('reposicao', [])

    // ── Juntos (e): Laranja e 30d > 100 → 6; + busca → 6; + Zerado → nenhuma ("Limpar filtro" limpa tudo).
    soMarcadas(estado, 'cor', 'Laranja')
    estado.definirComparacao('vendas_30d', 'gt')
    estado.definirNumero('vendas_30d', '100')
    assert.equal(conta(estado), 6)
    estado.search = 'a17'
    assert.equal(conta(estado), 6)
    soMarcadas(estado, 'estoque', 'zerado')
    assert.equal(conta(estado), 0)
    d = await deNovo()
    const vazia = grade(d).corpo
    assert.equal(vazia.length, 1)
    assert.equal(texto(vazia[0]), MSG_FILTRO, 'sem linhas: a mensagem e o Limpar filtro')
    assert.equal(texto(barra(d).querySelector('[data-contagem]')), '0 produtos · 3 lotes')
    estado.limparFiltro()
    assert.equal(estado.search, '')
    assert.deepEqual([estado.filtroLigado('cor'), estado.filtroLigado('estoque'), estado.filtroLigado('vendas_30d')], [false, false, false], 'limpa tudo')
    assert.deepEqual(estado.filtrosAbertos, [], 'e fecha as caixas')
    assert.equal(conta(estado), 68)

    // ── Coluna escondida: sai da grade; o filtro dela continua valendo; a cor volta à Descrição.
    soMarcadas(estado, 'cor', 'Laranja')
    estado.mostrarColuna('cor', false)
    assert.equal(conta(estado), 6, 'o filtro vale com a coluna escondida')
    d = await deNovo()
    let g = grade(d)
    // M-520 (06/12/2026): sem DUIMP e NCM.
    assert.deepEqual(g.esquerda.map(texto), ['Descrição', 'Produto modelo', 'Produto modelo fabricante', 'Código', 'Custo', 'Estoque', '30d', 'Reposição'])
    assert.equal(g.corpo[0].children.length, 8 + 3 * 3, 'a linha sem a célula da Cor')
    assert.equal(estado.colunasGrade, 8 + 3 * 3)
    assert.equal(texto(g.corpo[0].children[0]), 'Uranyx A17 Pro Max 12.100 - Laranja', 'Cor escondida: a Descrição volta a ter a cor')
    assert.equal(menu(d, 'layout').querySelector('[data-campo="layout-cor"]').checked, false)
    assert.ok(cheio(botao(d, 'layout')), 'o Layout acende pelo filtro da Cor, mesmo escondida')
    estado.definirDesmarcadas('cor', [])
    estado.mostrarColuna('cor', true)
    assert.equal(estado.descricaoDaLinha(estado.products[0]), 'Uranyx A17 Pro Max 12.100', 'Cor à vista: sem a cor')
    // Lotes fechados (M-668: a Situação "Fechado" desmarcada no menu Lotes; antes, a caixinha do Layout):
    // o AG232 (fechado) some da grade, da contagem e do Excel ▾; os abertos e todos os produtos ficam.
    estado.marcarSituacaoLote('fechado', false)
    d = await deNovo()
    assert.deepEqual(grade(d).lotes, ['ag299', 'AG300'])
    assert.equal(texto(barra(d).querySelector('[data-contagem]')), '68 produtos · 2 lotes')
    assert.deepEqual([...menu(d, 'excel').querySelectorAll('[data-excel-lote]')].map((r) => r.value), ['ag299', 'ag300'])
    assert.deepEqual([cheio(botao(d, 'lotes')), botao(d, 'lotes').getAttribute('data-filtro-ligado'), cheio(botao(d, 'layout'))], [true, '1', false], 'acende o Lotes, não o Layout')
    assert.equal(botao(d, 'lotes').className, botao(doc, 'lotes').className + ' border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground')
    assert.deepEqual([...menu(d, 'lotes').querySelectorAll('input[type="checkbox"]')].map((c) => [c.getAttribute('data-opcao-filtro'), c.checked]),
      [['lote:ag299', true], ['lote:ag300', true], ['situacao:aberto', true], ['situacao:fechado', false]])
    // Limpar (Layout): só a Descrição (M-520: DUIMP e NCM saíram da tabela). M-668: não esconde lote.
    // Marcar todas volta tudo.
    estado.marcarColunasLayout(false)
    d = await deNovo()
    g = grade(d)
    assert.deepEqual(g.esquerda.map(texto), ['Descrição'])
    assert.deepEqual(g.lotes, ['ag299', 'AG300'])
    assert.equal(g.corpo[0].children.length, 1 + 2 * 3)
    assert.equal(estado.colunasGrade, 1 + 2 * 3)
    estado.marcarColunasLayout(true)
    assert.deepEqual([estado.colunasOcultas, estado.situacoesLoteOcultas], [[], ['fechado']], 'o Layout não mexe na Situação')
    assert.deepEqual(grade(await deNovo()).lotes, ['ag299', 'AG300'])
    estado.marcarSituacaoLote('fechado', true)
    assert.deepEqual(grade(await deNovo()).lotes, ['ag299', 'AG300', 'AG232'])

    // ── Menu aberto segura a releitura automática (M-668: o Lotes também).
    for (const m of ['menuEstoqueAberto', 'menuLotesAberto', 'menuLayoutAberto', 'menuExcelAberto']) {
      estado[m] = true
      assert.equal(await estado.releituraAutomatica(), 'janela', `${m}: pula`)
      estado[m] = false
    }
  }

  // ══════════════════════════════════ Produto modelo fabricante escondido: o trecho do fabricante volta
  {
    const MALA = [produto('m1', {
      categoria: 'mala', nome_estoque: 'Mala Arco P2 tamanho 14 - Azul Escuro (DT - PPDT804 - DT02)', cor: 'Azul Escuro',
      china: { modelo: 'PP-DT804', cor: 'DT02', fornecedor: 'DT Luggage' }, produto_modelo: 'P2 Arco',
      produto_modelo_fabricante: 'PP-DT804', codigo_estoque: 'b067.14', custo_bling: '59.00', estoque_bling: 61, vendas_30d: 3,
    })]
    const { estado } = await abrir({ cat: 'mala', produtos: MALA, lotes: [] })
    const linha = estado.products[0]
    assert.equal(estado.descricaoDaLinha(linha), 'Mala Arco P2 tamanho 14')
    estado.mostrarColuna('produto_modelo_fabricante', false)
    assert.equal(estado.descricaoDaLinha(linha), TITULO.tituloLimpo(linha.nome_estoque, linha.cor, [], null).texto, 'sem a coluna, o trecho do fabricante volta')
    assert.match(estado.descricaoDaLinha(linha), /\(DT - PPDT804 - DT02\)$/)
    estado.mostrarColuna('cor', false)
    assert.equal(estado.descricaoDaLinha(linha), linha.nome_estoque, 'sem Cor e sem fabricante: o nome inteiro')
    estado.mostrarColuna('produto_modelo_fabricante', true)
    assert.equal(estado.descricaoDaLinha(linha), TITULO.tituloLimpo(linha.nome_estoque, '', [], linha.china).texto)
  }

  // ══════════════════════════════════ M-515: no Centro de custo Mala, sem o Produto modelo e sem o parêntese
  {
    const MALA = [
      produto('m1', {
        categoria: 'mala', nome_estoque: 'Mala Arco P2 tamanho 14 - Roxo Escuro (DT - PPDT804 - DT07)', cor: 'Roxo Escuro',
        china: { modelo: 'PP-DT804', cor: 'DT07', fornecedor: 'DT Luggage' }, produto_modelo: 'P2 Arco', centro_custo: 'Mala',
        produto_modelo_fabricante: 'DT - PPDT804 - DT07', codigo_estoque: 'b072.14', custo_bling: '59.00', estoque_bling: 61, vendas_30d: 3,
      }),
      produto('m2', {
        categoria: 'mala', nome_estoque: 'Mala Sinal P8 tamanho 20 - Preto (OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)', cor: 'Preto',
        china: { modelo: 'PPB012', cor: 'Black', fornecedor: 'Omaska' }, produto_modelo: 'P8 Sinal', centro_custo: 'Mala', codigo_estoque: 'b113.20',
      }),
      produto('m3', {
        categoria: 'mala', nome_estoque: 'Mala dt Executivo ME2 tamanho 20 - Preto (LAP-DT2588 - Black - Trava Tripla) tamanho 20', cor: 'Preto',
        produto_modelo: 'ME2 Executivo', centro_custo: 'Mala', codigo_estoque: 'b117.20',
      }),
      // Sem Produto modelo: só o parêntese sai.
      produto('m4', { categoria: 'mala', nome_estoque: 'Mala Arco P2 tamanho 14 (DT - PPDT804 - DT07)', centro_custo: 'Mala', codigo_estoque: 'z2836.mala' }),
      // Outro centro: como hoje.
      produto('m5', {
        categoria: 'mala', nome_estoque: 'Mala Arco P2 tamanho 14 - Roxo Escuro (DT - PPDT804 - DT07)', cor: 'Roxo Escuro',
        produto_modelo: 'P2 Arco', centro_custo: 'Usado', codigo_estoque: 'b072.14.us',
      }),
    ]
    const { estado } = await abrir({ cat: 'mala', produtos: MALA, lotes: [] })
    const desc = () => estado.products.map((l) => estado.descricaoDaLinha(l))
    assert.deepEqual(desc(), ['Mala tamanho 14', 'Mala tamanho 20 (Premium)', 'Mala tamanho 20 (Trava Tripla)', 'Mala Arco P2 tamanho 14', 'Mala Arco P2 tamanho 14 (DT - PPDT804 - DT07)'])
    // A busca continua no nome inteiro: "Arco" e "PPDT804" acham o b072.14.
    for (const q of ['Arco', 'PPDT804']) {
      estado.search = q
      assert.ok(codigos(estado).includes('b072.14'), q)
    }
    estado.search = ''
    // Com a Produto modelo (ou a Produto modelo fabricante) escondida, a Descrição de antes.
    estado.mostrarColuna('produto_modelo', false)
    assert.equal(estado.descricaoDaLinha(estado.products[0]), 'Mala Arco P2 tamanho 14')
    estado.mostrarColuna('produto_modelo', true)
    estado.mostrarColuna('produto_modelo_fabricante', false)
    assert.equal(estado.descricaoDaLinha(estado.products[0]), 'Mala Arco P2 tamanho 14 (DT - PPDT804 - DT07)')
    estado.mostrarColuna('produto_modelo_fabricante', true)
    assert.equal(estado.descricaoDaLinha(estado.products[0]), 'Mala tamanho 14')
  }

  // ══════════════════════════════════ Mala (371): modelo e fabricante, sem os lotes fechados
  {
    const lotes = [lote('ml25', 'ML25', { is_aberto: false, fechamento: '2026-10-01' }), lote('ml27', 'ML27', { is_aberto: false, fechamento: '2026-11-01' })]
    const { doc, estado, deNovo } = await abrir({ cat: 'mala', produtos: mala371(), lotes, auth: LEITOR })
    const modelo = estado.opcoesDoFiltro('produto_modelo')
    assert.equal(modelo.length, 16 + 1, 'EXEMPLO: modelo, 16 nomes e o "(em branco)"')
    assert.deepEqual(modelo.slice(0, 3).map((o) => o.rotulo), ['Modelo 1', 'Modelo 2', 'Modelo 3'], 'número na ordem')
    assert.deepEqual(modelo.slice(-2).map((o) => o.rotulo), ['Modelo 16', '(em branco)'])
    soMarcadas(estado, 'produto_modelo', '')
    assert.equal(conta(estado), 13, 'EXEMPLO: 13 em branco')
    estado.definirDesmarcadas('produto_modelo', [])
    const fab = estado.opcoesDoFiltro('produto_modelo_fabricante')
    assert.equal(fab.length, 17 + 1, 'EXEMPLO: fabricante, 17 nomes')
    soMarcadas(estado, 'produto_modelo_fabricante', '')
    assert.equal(conta(estado), 17, 'EXEMPLO: 17 em branco')
    estado.definirDesmarcadas('produto_modelo_fabricante', [])
    estado.alternarFiltroAberto('produto_modelo')
    estado.alternarFiltroAberto('produto_modelo_fabricante')
    let d = await deNovo()
    assert.equal(menu(d, 'layout').querySelector('[data-caixa-filtro="produto_modelo"] input[type="search"]').placeholder, 'Buscar modelo…')
    assert.equal(menu(d, 'layout').querySelector('[data-caixa-filtro="produto_modelo_fabricante"] input[type="search"]').placeholder, 'Buscar modelo…')
    // Sem os lotes fechados (M-668: menu Lotes, só "Aberto" marcado): "371 produtos · 0 lotes".
    assert.equal(texto(barra(doc).querySelector('[data-contagem]')), '371 produtos · 2 lotes')
    estado.marcarSituacaoLote('fechado', false)
    d = await deNovo()
    assert.equal(texto(barra(d).querySelector('[data-contagem]')), '371 produtos · 0 lotes', 'EXEMPLO')
    assert.ok(partes(menu(d, 'lotes').children[1].children[1]).includes('Nenhum lote em aberto'), 'o texto passou do Layout para o menu Lotes')
    assert.equal(grade(d).linhasCab.length, 1, 'sem lote à vista: o cabeçalho de uma linha')
    // Sem lote: "Um lote" apagado; a lista baixa.
    const mExc = menu(d, 'excel')
    assert.equal(mExc.querySelector('[data-excel-modo="lote"]').disabled, true)
    assert.equal(mExc.querySelectorAll('[data-excel-lote]').length, 0)
    assert.equal(botao(d, 'excel-baixar').disabled, false)
    // Quem só vê: sem "+ Criar lote"; a barra e os menus continuam; o prazo não se edita.
    assert.equal(botao(doc, 'criar-lote'), null)
    assert.ok(botao(doc, 'estoque') && botao(doc, 'layout') && botao(doc, 'excel'))
    assert.equal(barra(doc).querySelector('[data-prazo-reposicao] input').disabled, true)
    // Mala no Excel: Quant e Total.
    estado.marcarSituacaoLote('fechado', true)
    assert.deepEqual(estado.linhasExcelLista()[0].slice(-4), ['ML25 Quant', 'ML25 Total', 'ML27 Quant', 'ML27 Total'])
  }

  // ══════════════════════════════════ o que fica guardado (as colunas) e o que não (os filtros)
  {
    const guardado = {}
    const chamadasLs = []
    const original = { localStorage: Object.getOwnPropertyDescriptor(globalThis, 'localStorage'), setInterval: globalThis.setInterval, document: globalThis.document }
    Object.defineProperty(globalThis, 'localStorage', {
      value: {
        getItem: (k) => { chamadasLs.push(['get', k]); return k in guardado ? guardado[k] : null },
        setItem: (k, v) => { chamadasLs.push(['set', k, v]); guardado[k] = String(v) },
      },
      configurable: true, writable: true,
    })
    globalThis.setInterval = () => 0
    globalThis.document = new JSDOM('').window.document
    try {
      // M-668: "lote" e "lotes_fechados" (do Layout de antes) já guardadas são ignoradas: os lotes aparecem.
      const SITUACAO = 'importacao.situacoesLoteOcultas'
      guardado['importacao.colunasOcultas'] = 'cor,lote,lotes_fechados,xyz'
      const { estado, montados: mont, desmontados: desm } = await abrir({ cat: 'celular', produtos: celular68(), lotes: LOTES_CELULAR })
      for (const fn of mont) fn()
      assert.deepEqual(estado.colunasOcultas, ['cor'], 'lidas ao montar (só as que existem)')
      assert.deepEqual([estado.lotesNaTela.map((l) => l.id), estado.situacoesLoteOcultas], [['ag299', 'ag300', 'ag232'], []])
      estado.mostrarColuna('custo', false)
      await Vue.nextTick()
      assert.equal(guardado['importacao.colunasOcultas'], 'cor,custo', 'a escolha fica neste navegador')
      // M-668: a Situação dos lotes também fica (chave própria).
      estado.marcarSituacaoLote('fechado', false)
      await Vue.nextTick()
      assert.deepEqual([guardado[SITUACAO], estado.lotesNaTela.map((l) => l.id)], ['fechado', ['ag299', 'ag300']])
      // Os filtros não vão ao navegador (nem a escolha dos lotes pelo nome).
      const gravadas = chamadasLs.filter(([o]) => o === 'set').length
      soMarcadas(estado, 'estoque', 'positivo')
      estado.definirNumero('custo', '630')
      estado.definirDesmarcadas('lote', ['ag299'])
      estado.search = 'a17'
      await Vue.nextTick()
      assert.deepEqual([estado.lotesNaTela.map((l) => l.id), estado.filtroLigado('lote')], [['ag300'], true])
      assert.equal(chamadasLs.filter(([o]) => o === 'set').length, gravadas, 'nada mais gravado')
      assert.deepEqual([...new Set(chamadasLs.map(([, k]) => k))].sort(), ['importacao.colunasOcultas', SITUACAO], 'só as duas chaves')
      for (const fn of desm) fn()
      // Outro departamento (uma chave só para os 3): as colunas e a Situação valem; os filtros começam zerados.
      const m = await abrir({ cat: 'mala', produtos: mala371(), lotes: [] })
      for (const fn of m.montados) fn()
      assert.deepEqual([m.estado.colunasOcultas, m.estado.situacoesLoteOcultas], [['cor', 'custo'], ['fechado']])
      assert.deepEqual([m.estado.filtroLigado('estoque'), m.estado.filtroLigado('custo'), m.estado.desmarcadasDe('lote'), m.estado.search], [false, false, [], ''], 'recarregar zera os filtros')
      for (const fn of m.desmontados) fn()
      // Navegador sem armazenamento: tudo à mostra, sem erro.
      Object.defineProperty(globalThis, 'localStorage', { get() { throw new Error('bloqueado') }, configurable: true })
      const s = await abrir({ cat: 'celular', produtos: [], lotes: [] })
      for (const fn of s.montados) fn()
      assert.deepEqual([s.estado.colunasOcultas, s.estado.situacoesLoteOcultas], [[], []])
      s.estado.mostrarColuna('cor', false)
      s.estado.marcarSituacaoLote('aberto', false)
      await Vue.nextTick()
      for (const fn of s.desmontados) fn()
    } finally {
      if (original.localStorage) Object.defineProperty(globalThis, 'localStorage', original.localStorage)
      else delete globalThis.localStorage
      globalThis.setInterval = original.setInterval
      if (original.document === undefined) delete globalThis.document
      else globalThis.document = original.document
    }
    // zerarFiltros (o que o trocar de departamento chama): os filtros e as caixas abertas; a busca fica.
    const { estado } = await abrir({ cat: 'celular', produtos: celular68(), lotes: [] })
    soMarcadas(estado, 'cor', 'Laranja')
    estado.definirNumero('custo', '630')
    estado.alternarFiltroAberto('cor')
    estado.search = 'a17'
    estado.zerarFiltros()
    assert.deepEqual([estado.filtroLigado('cor'), estado.filtroLigado('custo'), estado.filtrosAbertos.length, estado.search], [false, false, 0, 'a17'])
  }

  // ══════════════════════════════════ M-473: a ordem das colunas (Celular e Eletro)
  {
    const CHAVE = 'importacao.colunasOrdem'
    const FABRICA = ['produto_modelo', 'produto_modelo_fabricante', 'cor', 'codigo', 'custo', 'estoque', 'vendas_30d', 'reposicao']
    // EXEMPLO: Custo arrastado para depois de Produto modelo.
    const NOVA = ['produto_modelo', 'custo', 'produto_modelo_fabricante', 'cor', 'codigo', 'estoque', 'vendas_30d', 'reposicao']
    const FIM = [] // M-668: Lote e Lotes fechados (as duas linhas paradas do fim) saíram do Layout
    const rotulos = (chaves) => chaves.map((c) => F.COLUNAS_LAYOUT.find((x) => x.chave === c).rotulo)
    // M-520 (06/12/2026): sem DUIMP e NCM depois da Reposição.
    const naTela = (chaves) => ['Descrição', ...rotulos(chaves)]
    const noMenu = (d) => [...menu(d, 'layout').querySelectorAll('[data-layout-item]')].map((i) => i.dataset.layoutItem)
    const titulos = (d) => grade(d).esquerda.map(texto)
    // O título e a célula (inteiros: largura, classe, dica e conteúdo) de cada coluna da esquerda.
    const retrato = (d) => {
      const g = grade(d)
      return Object.fromEntries(g.esquerda.map((th, i) => [texto(th), [th.outerHTML, g.corpo[0].children[i].outerHTML]]))
    }
    const P = produto('p1', {
      nome_estoque: 'Uranyx A17 12.128 - Laranja', produto_modelo: 'A17', produto_modelo_fabricante: 'PP-1', cor: 'Laranja',
      codigo_estoque: 'dg053.ci', custo_bling: '630.00', estoque_bling: 78, vendas_30d: 325, duimp: '26BR1', ncm: '8517',
      lote_quantidades: { a1: 93 },
    })
    const VALOR = { produto_modelo: 'A17', produto_modelo_fabricante: 'PP-1', cor: 'Laranja', codigo: 'dg053.ci', custo: 630, estoque: 78, vendas_30d: 325 }
    for (const [cat, doLote, repor] of [['celular', ['Quant', 'Valor', 'Custo'], -247], ['eletro', ['Quant', 'Total'], -572]]) {
      navegador = {}
      const pagina = { cat, produtos: [{ ...P, categoria: cat }], lotes: [lote('a1', 'AG299')] }
      const { doc, estado, chamadas, deNovo } = await abrir(pagina)
      ordem.montar()
      let d = await deNovo()
      assert.deepEqual([noMenu(d), titulos(d), titulos(doc), navegador], [[...FABRICA, ...FIM], naTela(FABRICA), naTela(FABRICA), {}], `${cat}: sem chave, a ordem de hoje; abrir não grava`)
      const antes = retrato(d)

      // Soltar: menu, títulos, células e Excel na hora, sem reler nada; a busca, o filtro e o painel ficam.
      estado.search = 'a17'
      soMarcadas(estado, 'estoque', 'positivo')
      estado.alternarPainelLote(estado.lotes[0])
      const lidas = chamadas.length
      ordem.mover('custo', 'produto_modelo_fabricante', FABRICA)
      d = await deNovo()
      assert.deepEqual([noMenu(d), titulos(d)], [[...NOVA, ...FIM], naTela(NOVA)], `${cat}: EXEMPLO`)
      assert.deepEqual(retrato(d), antes, `${cat}: cada célula sob o seu título, como era`)
      assert.deepEqual([...grade(d).corpo[0].children].slice(0, 8).map(texto), ['Uranyx A17 12.128', 'A17', '630,00', 'PP-1', 'Laranja', 'dg053.ci', '78', '325'])
      assert.deepEqual(grade(d).lotes, ['AG299'])
      const excel = estado.linhasExcelLista()
      assert.deepEqual(excel[0], [...naTela(NOVA), ...doLote.map((x) => `AG299 ${x}`)], `${cat}: Excel igual`)
      // M-520: a duimp e o ncm do produto (26BR1, 8517) não vão ao Excel; o Quant do AG299 vem logo depois.
      assert.deepEqual(excel[1].slice(0, 10), ['Uranyx A17 12.128', ...NOVA.map((c) => VALOR[c] ?? repor), 93])
      assert.deepEqual([chamadas.length, estado.search, estado.filtroLigado('estoque'), estado.painelLoteId], [lidas, 'a17', true, 'a1'])
      assert.deepEqual(navegador, { [CHAVE]: JSON.stringify(NOVA) }, 'só as 8 chaves, na ordem da tela')

      // As 8 têm alça (fora do label, com a dica) e arrastam; a caixa aberta do Filtrar anda com a linha.
      estado.alternarFiltroAberto('custo')
      d = await deNovo()
      const blocos = [...menu(d, 'layout').children[1].children]
      assert.deepEqual(blocos.map((b) => b.dataset.ordemItem ?? null), NOVA)
      for (const b of blocos) {
        const movel = b.hasAttribute('data-ordem-item')
        const linha = b.firstElementChild
        assert.equal(linha.classList.contains('ordem-linha'), movel)
        assert.equal(b.querySelectorAll('.ordem-alca').length, movel ? 1 : 0)
        if (movel) assert.deepEqual([linha.firstElementChild.className, linha.firstElementChild.title], ['ordem-alca', 'Arraste para mudar a ordem'])
      }
      assert.ok(blocos[1].querySelector('[data-caixa-filtro="custo"]'))
      estado.alternarFiltroAberto('custo')

      // A ordem não acende o Layout; as caixinhas não mudam a ordem: a coluna volta para o lugar dela.
      estado.limparFiltro()
      assert.ok(!cheio(botao(await deNovo(), 'layout')))
      estado.mostrarColuna('custo', false)
      d = await deNovo()
      assert.deepEqual([titulos(d), noMenu(d)], [naTela(NOVA.filter((c) => c !== 'custo')), [...NOVA, ...FIM]])
      estado.mostrarColuna('custo', true)
      assert.deepEqual(titulos(await deNovo()), naTela(NOVA))
      estado.marcarColunasLayout(false)
      d = await deNovo()
      assert.deepEqual([titulos(d), noMenu(d)], [['Descrição'], [...NOVA, ...FIM]])
      estado.marcarColunasLayout(true)
      assert.deepEqual([titulos(await deNovo()), navegador[CHAVE]], [naTela(NOVA), JSON.stringify(NOVA)])

      // Recarregar mantém, nos 3 departamentos (a mesma chave). Ordem original: a de hoje, sem a chave;
      // as caixinhas e os filtros ficam.
      const outra = await abrir({ ...pagina, cat: 'mala', produtos: [{ ...P, categoria: 'mala' }] })
      ordem.montar()
      assert.deepEqual(titulos(await outra.deNovo()), naTela(NOVA))
      outra.estado.mostrarColuna('cor', false)
      soMarcadas(outra.estado, 'estoque', 'positivo')
      navegador['importacao.colunasOcultas'] = 'cor'
      outra.estado.ordemOriginal()
      d = await outra.deNovo()
      assert.deepEqual([noMenu(d), titulos(d)], [[...FABRICA, ...FIM], naTela(FABRICA.filter((c) => c !== 'cor'))])
      assert.deepEqual([navegador, outra.estado.colunasOcultas, outra.estado.filtroLigado('estoque')], [{ 'importacao.colunasOcultas': 'cor' }, ['cor'], true])
    }

    // Guardada estragada, com desconhecida, repetida ou faltando (Lote e Descrição não entram); ler não grava.
    for (const [guardada, esperada] of [
      ['{{{', FABRICA], ['', FABRICA], ['"custo"', FABRICA], ['{"custo":1}', FABRICA],
      [JSON.stringify(['lote', 'coluna_velha', 'descricao', ...NOVA, 'custo']), NOVA],
      [JSON.stringify(NOVA.filter((c) => c !== 'cor' && c !== 'produto_modelo')), NOVA],
    ]) {
      navegador = { [CHAVE]: guardada }
      const { deNovo } = await abrir({ cat: 'celular', produtos: [P], lotes: [] })
      ordem.montar()
      const d = await deNovo()
      assert.deepEqual([noMenu(d), titulos(d), navegador], [[...esperada, ...FIM], naTela(esperada), { [CHAVE]: guardada }], guardada)
    }
    navegador = {}

    // No alto, numa linha, 6px entre eles. A peça é a comum: nada dela copiado na tela.
    assert.match(TPL, /<div class="flex h-6 items-center gap-\[6px\] whitespace-nowrap [^"]*">\s*<button type="button"[^>]*>Marcar todas<\/button>\s*<span[^>]*>·<\/span>\s*<button type="button"[^>]*>Limpar<\/button>\s*<span[^>]*>·<\/span>\s*<button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal\(\)">Ordem original<\/button>\s*<\/div>/)
    assert.doesNotMatch(TPL + SCRIPT, /draggable|@drag|pointermove|pointerup|Arraste para/)
  }

  // ══════════════════════════════════ os dois arquivos do Excel ▾
  {
    const A17 = produto('p1', {
      nome_estoque: 'Uranyx A17 Pro Max 12.128 - Laranja', cor: 'Laranja', codigo_estoque: 'dg053.ci', custo_bling: '630.00',
      estoque_bling: 78, vendas_30d: 325, duimp: '26BR1', lote_quantidades: { ag299: 93, ag300: 4 },
      lote_valores_usd: { ag299: '90.00' }, lote_item_ids: { ag299: 'i1' }, lote_custos_manuais: { ag300: '700.5' },
    })
    const VAZIO = produto('p2', { nome_estoque: null, codigo_estoque: 'z900', custo_bling: null, estoque_bling: null, vendas_30d: null })
    const lotes = [lote('ag299', 'ag299'), lote('ag300', 'AG300', { taxa: null, frete_pct: null })]
    const { estado, deNovo } = await abrir({ cat: 'celular', produtos: [A17, VAZIO], lotes })
    // A lista como está na tela: colunas e linhas à vista, números de verdade, vazio em branco.
    const linhas = estado.linhasExcelLista()
    // M-520 (06/12/2026): sem DUIMP e NCM (a duimp 26BR1 da linha não vai).
    assert.deepEqual(linhas[0], ['Descrição', 'Produto modelo', 'Produto modelo fabricante', 'Cor', 'Código', 'Custo', 'Estoque', '30d', 'Reposição',
      'AG299 Quant', 'AG299 Valor', 'AG299 Custo', 'AG300 Quant', 'AG300 Valor', 'AG300 Custo'])
    assert.deepEqual(linhas[1], ['Uranyx A17 Pro Max 12.128', '', '', 'Laranja', 'dg053.ci', 630, 78, 325, -247, 93, 90, 606.72, 4, '', 700.5])
    assert.deepEqual(linhas[2], ['', '', '', '', 'z900', '', '', '', '', '', '', '', '', '', ''])
    assert.equal(linhas.length, 3)
    // Com filtro e coluna escondida, como a tela.
    estado.mostrarColuna('cor', false)
    estado.mostrarColuna('produto_modelo', false)
    soMarcadas(estado, 'estoque', 'positivo')
    const filtradas = estado.linhasExcelLista()
    assert.deepEqual(filtradas[0].slice(0, 4), ['Descrição', 'Produto modelo fabricante', 'Código', 'Custo'])
    assert.equal(filtradas.length, 2, 'só as linhas à vista')
    assert.equal(filtradas[1][0], 'Uranyx A17 Pro Max 12.128 - Laranja', 'a Descrição como na tela (com a cor)')
    estado.limparFiltro()
    estado.marcarColunasLayout(true)

    const original = { document: globalThis.document, URL: globalThis.URL, fetch: globalThis.fetch, setTimeout: globalThis.setTimeout }
    const baixados = []
    globalThis.document = { createElement: () => ({ click() { baixados.push({ nome: this.download, href: this.href }) } }) }
    const blobs = new Map()
    globalThis.URL = { createObjectURL: (b) => { const u = `blob:${blobs.size}`; blobs.set(u, b); return u }, revokeObjectURL() {} }
    globalThis.setTimeout = () => 0
    try {
      // Baixar com a lista marcada: o .xlsx feito aqui, "compras-celular-<hoje>.xlsx" (M-517).
      estado.aoAbrirFecharExcel(true)
      assert.equal(estado.menuExcelAberto, true)
      assert.equal(estado.excelModo, 'lista')
      assert.equal(estado.podeBaixarExcel, true)
      await estado.baixarExcel()
      assert.equal(baixados.length, 1)
      assert.equal(baixados[0].nome, `compras-celular-${DATA.isoToday()}.xlsx`)
      const blob = blobs.get(baixados[0].href)
      assert.equal(blob.type, PLANILHA.TIPO_XLSX)
      const conteudo = Buffer.from(await blob.arrayBuffer()).toString('utf8')
      assert.match(conteudo, /<t xml:space="preserve">AG299 Quant<\/t>/)
      assert.match(conteudo, /<v>606\.72<\/v>/, 'número de verdade')
      assert.match(conteudo, /<sheet name="Compras"/)
      assert.equal(estado.menuExcelAberto, false, 'baixou, o menu fecha')
      // Um lote: "Baixar" apagado sem lote escolhido; com ele, o arquivo do servidor.
      estado.aoAbrirFecharExcel(true)
      estado.excelModo = 'lote'
      assert.equal(estado.podeBaixarExcel, false)
      let d = await deNovo()
      assert.equal(botao(d, 'excel-baixar').disabled, true, 'apagado sem lote escolhido')
      estado.escolherLoteExcel('ag300')
      assert.equal(estado.podeBaixarExcel, true)
      d = await deNovo()
      assert.deepEqual([...menu(d, 'excel').querySelectorAll('[data-excel-lote]')].map((r) => r.checked), [false, true], 'escolha única')
      assert.equal(menu(d, 'excel').querySelector('[data-excel-modo="lote"]').checked, true)
      const pedidos = []
      globalThis.fetch = async (u, o) => {
        pedidos.push([u, o])
        return { ok: true, blob: async () => new Blob(['x']), headers: { get: () => 'attachment; filename="lote_AG300.xlsx"' } }
      }
      await estado.baixarExcel()
      assert.deepEqual(pedidos, [['/api/importacao/lotes/ag300/excel', { credentials: 'include' }]])
      assert.equal(baixados.at(-1).nome, 'lote_AG300.xlsx')
      // Abrir de novo volta à lista marcada.
      estado.aoAbrirFecharExcel(true)
      assert.deepEqual([estado.excelModo, estado.excelLoteId], ['lista', ''])
      // Erro: como hoje.
      estado.escolherLoteExcel('ag299')
      globalThis.fetch = async () => ({ ok: false, status: 500 })
      await estado.baixarExcel()
      assert.equal(estado.errorText, 'Falha ao exportar o Excel do lote.')
      estado.errorText = null
    } finally {
      Object.assign(globalThis, original)
      if (original.document === undefined) delete globalThis.document
      if (original.fetch === undefined) delete globalThis.fetch
    }
  }

  // ══════════════════════════════════ "Exportar lote…" e "Excel" do alto: fora de todas as sub-abas
  {
    const { estado, deNovo } = await abrir({ cat: 'celular', produtos: celular68(), lotes: LOTES_CELULAR })
    for (const aba of ['resumo', 'cotacao', 'certificacoes', 'frete']) {
      estado.tab = aba
      const d = await deNovo()
      assert.ok(![...d.querySelectorAll('button')].some((b) => /\bExcel\b/.test(texto(b))), `${aba}: sem o Excel do alto`)
      assert.ok(![...d.querySelectorAll('option')].some((o) => /Exportar lote/.test(texto(o))), `${aba}: sem o Exportar lote…`)
      assert.equal(d.querySelector('[data-barra-importacao]'), null, `${aba}: a barra é só da sub-aba Importação`)
    }
    estado.tab = 'mala'
    const d = await deNovo()
    assert.equal([...d.querySelectorAll('button')].filter((b) => /\bExcel\b/.test(texto(b))).length, 1, 'só o Excel ▾ da barra')
  }

  console.log('importacao-m281: barra, busca, Estoque, Layout (colunas e Filtrar), juntos, coluna escondida, o que fica guardado, sem linhas, sem lote, os dois arquivos e os exemplos ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
