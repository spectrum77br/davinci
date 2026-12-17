// Run from apps/web: node tests/importacao-m279.cjs
// M-279 (02/12/2026) — Importação, sub-aba Importação (Celular, Eletro e Mala). Roda o <script setup>
// de verdade (API falsa) e renderiza a página (Vue SSR + jsdom):
//  - título: a Descrição é o nome do Estoque (nome_estoque) sem a cor e sem o trecho do fabricante
//    (lib/tituloLimpo.ts; a regra em si: tests/importacao-titulo-limpo.cjs), com o nome inteiro na dica;
//  - só leitura: Descrição, Produto modelo, Produto modelo fabricante, Cor, Código e Custo ("630,00",
//    sem R$; vazio "—") são texto; Quant, Valor ("90,00") e Custo digitado (M-740: sem a setinha do destino) se
//    digitam; os EXEMPLOS do pedido (A17 12.128 Laranja com o AG299; Mala Arco P2 tamanho 14);
//  - ordem: A–Z da Descrição, número na ordem (12.64 antes de 12.128); empate, Cor e Código;
//  - a busca acha também por nome_estoque e codigo_estoque;
//  - o nome do lote (maiúsculas, sublinhado) abre e fecha o painel do lote; outro troca; trocar de
//    departamento ou sub-aba, ou excluir o lote, fecha;
//  - o que saiu: Criar produto (e a janela), coluna Bling (Enviar), lixeira do produto, Recarregar, os
//    dados do lote no cabeçalho e a releitura de 10 s;
//  - sem lote: o cabeçalho é uma linha só, com as colunas da esquerda;
//  - dicas: Estoque (cabeçalho e célula), Destino;
//  - releitura: a cada 60 s (montagem), as leituras da sub-aba à vista, sem piscar (loading), sem mexer
//    na busca e no filtro, erro calado; e cada pulo: aba escondida, já lendo, menu, painel ou janela
//    aberta, cursor em campo, gravação pendente (célula, lote, Cotação, gravação no ar) e a resposta
//    descartada quando alguém digitou (ou trocou de departamento) durante a leitura.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { JSDOM } = require('jsdom')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function lib(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, require)
  return mod.exports
}
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': lib('../lib/date.ts'),
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': lib('../lib/tituloLimpo.ts'),
  // M-281 (02/12/2026): o Excel da lista e as regras da barra nova.
  '~/lib/planilhaXlsx': lib('../lib/planilhaXlsx.ts'),
  '~/lib/importacaoFiltros': lib('../lib/importacaoFiltros.ts'),
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem(), // M-473
  // M-275 (02/12/2026): as regras do painel do lote (a página usa as contas da entrada de estoque).
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}

// ─── a página ──────────────────────────────────────────────────────────────────
const filename = path.resolve(__dirname, '../pages/importacao.vue')
const fonte = fs.readFileSync(filename, 'utf8')
const { descriptor, errors } = parse(fonte, { filename })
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

function elementos(no, saida = []) {
  if (no.type === 1) saida.push(no)
  for (const filho of no.children || []) elementos(filho, saida)
  return saida
}
const ELEMENTOS = elementos(descriptor.template.ast)
const diretiva = (el, nome, arg) => el.props.find((p) => p.type === 7 && p.name === nome && (arg == null || p.arg?.content === arg))

const icone = { render: () => Vue.h('i') }
// onMounted é do 'vue' (import explícito): o teste guarda o que a página monta para rodar à mão.
const montados = []
const VUE_DA_PAGINA = { ...Vue, onMounted: (fn) => { montados.push(fn) } }
function requerer(nome) {
  if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
  if (nome === 'vue') return VUE_DA_PAGINA
  return LIBS[nome] || require(nome)
}
const desmontados = []
const AUTO = ['definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'useRouter', 'useToasts', 'onBeforeUnmount']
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
  prazo: 113, is_aberto: true, transportadora: 'king', taxa: 5.6, frete_pct: 0.18, adicional: 12,
  bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0,
  di_numero: null, tem_simulacao_pdf: false, tem_di_pdf: false, di_pagamento: null, ...o,
})
// EXEMPLO (02/12): Uranyx A17 Pro Max 12.128 | — | — | Laranja | dg053.ci | 630,00 | 78 | 325 | −247;
// AG299: 93, 90,00, R$ 606,72 (90 × 5,6 × 1,18 + 12). Prazo da Reposição do Celular: 30 dias.
const A17 = produto('p1', {
  nome_estoque: 'Uranyx A17 Pro Max 12.128 - Laranja', cor: 'Laranja', codigo_estoque: 'dg053.ci', custo_bling: '630.00',
  estoque_bling: 78, vendas_30d: 325, estoque_partes: [{ sku: 'dg053.ci', estoque: 78 }, { sku: 'dg053.sp', estoque: 0 }],
  lote_quantidades: { ag299: 93 }, lote_valores_usd: { ag299: '90.00' }, lote_item_ids: { ag299: 'i1' },
})
const CELULAR = [
  A17,
  // 12.64 antes de 12.128 (número na ordem, não letra a letra).
  produto('p2', { nome_estoque: 'Uranyx A17 Pro Max 12.64 - Laranja', cor: 'Laranja', codigo_estoque: 'dg052.ci', estoque_bling: 5, vendas_30d: 1 }),
  // Mesma Descrição: a Cor desempata (Azul antes de Laranja) e, com a mesma Cor, o Código.
  produto('p3', { nome_estoque: 'Uranyx A17 Pro Max 12.128 - Azul', cor: 'Azul', codigo_estoque: 'dg054.ci' }),
  produto('p4', { nome_estoque: 'Uranyx A17 Pro Max 12.128 - Laranja', cor: 'Laranja', codigo_estoque: 'dg050.ci' }),
  // Sem cor no campo: a cor do nome fica na Descrição; custo 0 é dado ("0,00").
  produto('p5', { nome_estoque: 'Capa lisa', codigo_estoque: 'a001', custo_bling: 0, estoque_bling: null }),
  // Sem nome no Estoque: "—" e no fim; custo vazio "—".
  produto('p6', { nome_estoque: null, codigo_estoque: 'z900', custo_bling: null }),
  // A linha de código trocado (M-270): o sku gravado é dg087.pi; o código do Estoque, dg087.ci.
  produto('p7', { sku: 'dg087.pi', nome_estoque: 'Uranyx Z9 8.256 - Preto', cor: 'Preto', codigo_estoque: 'dg087.ci' }),
]
const ORDEM_CELULAR = ['a001', 'dg052.ci', 'dg054.ci', 'dg050.ci', 'dg053.ci', 'dg087.ci', 'z900']
// Mala Arco P2 tamanho 14 | P2 Arco | PP-DT804 | Azul Escuro | b067.14 | 59,00 | 61 | 3 | 49 (prazo 120).
const MALA = [
  produto('m1', {
    categoria: 'mala', nome_estoque: 'Mala Arco P2 tamanho 14 - Azul Escuro (DT - PPDT804 - DT02)', cor: 'Azul Escuro',
    china: { modelo: 'PP-DT804', cor: 'DT02', fornecedor: 'DT Luggage' }, produto_modelo: 'P2 Arco',
    produto_modelo_fabricante: 'PP-DT804', codigo_estoque: 'b067.14', custo_bling: '59.00', estoque_bling: 61, vendas_30d: 3,
  }),
]
const PRAZO = { celular: 30, mala: 120, eletro: 60 }

// `servidor` é o estado do lado de lá (a releitura lê de novo e vê o que mudou); `segurar` deixa
// uma chamada ("GET /api/importacao/products") pendurada até o teste soltar; `falhar` faz ela falhar.
function apiFalsa(cat, servidor, chamadas) {
  return async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    chamadas.push({ url, method: metodo, body: opts.body })
    const rota = url.split('?')[0]
    const chave = `${metodo} ${rota}`
    if (servidor.falhar?.has(chave)) throw Object.assign(new Error('500'), { status: 500, data: { detail: { code: 'erro_teste' } } })
    if (servidor.segurar?.[chave]) await servidor.segurar[chave].promessa
    if (rota === '/api/importacao/config') return { categoria: cat, tempo_reposicao: PRAZO[cat], tempo_estoque: 30 }
    if (rota === '/api/importacao/products' && metodo === 'GET') return servidor.produtos.map((p) => JSON.parse(JSON.stringify(p)))
    if (rota === '/api/importacao/lotes' && metodo === 'GET') return servidor.lotes.map((l) => ({ ...l }))
    if (rota === '/api/importacao/resumo') return { items: servidor.resumo ?? [], total: 0 }
    if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
    if (rota === '/api/importacao/categoria-counts') return { ...servidor.contagem }
    // M-280: o número da aba Lote (o resumo dos lotes, sem categoria), lido com os contadores.
    if (rota === '/api/importacao/lotes/resumo') return { items: servidor.resumoItens ?? [], totais: { lotes: servidor.totalLotes ?? 14, previsto: '0', realizado: '0', saldo: '0', quantidade: 0 } }
    // 02/12/2026: criar lote responde o lote; gravar a Quant ou o Valor responde o item (como o servidor:
    // com item_id; quantidade 0 sem valor, só { ok, quantidade: 0 }: o item foi apagado).
    if (rota === '/api/importacao/lotes' && metodo === 'POST') return lote(`novo-${opts.body.nome}`, opts.body.nome)
    if (/^\/api\/importacao\/lotes\/[^/]+\/items$/.test(rota) && metodo === 'PUT') {
      const b = opts.body
      if (b.quantidade === 0 && b.valor_usd == null) return { ok: true, quantidade: 0 }
      return { ok: true, quantidade: b.quantidade, valor_usd: b.valor_usd ?? null, item_id: `item-${b.product_id}` }
    }
    if (rota === '/api/importacao/cotacao/params') return { categoria: cat, taxa_cambio: 5.1, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
    if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
    if (metodo !== 'GET') return { ok: true }
    throw new Error(`API não esperada: ${metodo} ${url}`)
  }
}
function segura() {
  let soltar
  const promessa = new Promise((r) => { soltar = r })
  return { promessa, soltar }
}
const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }
const LEITOR = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } }

async function abrir({ cat, produtos, lotes, auth = ADMIN }) {
  const chamadas = []
  const servidor = { produtos: produtos.map((p) => JSON.parse(JSON.stringify(p))), lotes, contagem: { celular: 68, eletro: 19, mala: 371 } }
  montados.length = 0
  desmontados.length = 0
  const C = componente({ cat, auth, api: apiFalsa(cat, servidor, chamadas) })
  const caixa = { estado: null }
  const avisos = []
  const app = Vue.createSSRApp({
    ...C,
    async setup(p, ctx) {
      const s = await C.setup(p, ctx)
      caixa.estado = Vue.proxyRefs(s)
      return s
    },
  })
  app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
  app.component('CertificacoesPainel', { render: () => null })
  // M-281: as caixas dos filtros (testadas em tests/importacao-m281.cjs).
  app.component('ImportacaoCaixas', { render: () => null })
  // M-275: o painel do lote (testado em tests/importacao-m275.cjs).
  app.component('ImportacaoLotePainel', { render: () => null })
  // M-280: a aba Lote (testada em tests/importacao-m280.cjs).
  app.component('ImportacaoLotes', { render: () => null })
  // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês.
  for (const n of ['ImportacaoCotacao', 'ImportacaoSimulador']) app.component(n, { render: () => null })
  // M-803 (11/12/2026): o Gerente da Compras (a 1ª aba de cima); aqui só o dublê.
  app.component('GerenteArea', { render: () => null })
  app.config.warnHandler = (msg) => avisos.push(msg)
  const html = await renderToString(app)
  assert.deepEqual(avisos, [], `${cat}: render sem aviso do Vue`)
  assert.equal(caixa.estado.errorText, null, `${cat}: loadAll sem erro`)
  const deNovo = async () => {
    const app2 = Vue.createSSRApp({ ...C, setup: () => caixa.estado })
    app2.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
    app2.component('CertificacoesPainel', { props: ['embutido'], render: () => Vue.h('div', { 'data-certificacoes': '' }) })
    app2.component('ImportacaoCaixas', { render: () => null })
    app2.component('ImportacaoLotePainel', { props: ['lote'], render() { return Vue.h('aside', { 'data-painel-lote': this.lote.id }) } })
    app2.component('ImportacaoLotes', { render: () => null })
    // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês.
    for (const n of ['ImportacaoCotacao', 'ImportacaoSimulador']) app2.component(n, { render: () => null })
    app2.component('GerenteArea', { render: () => null })
    return new JSDOM(await renderToString(app2), { pretendToBeVisual: true }).window.document
  }
  return { doc: new JSDOM(html, { pretendToBeVisual: true }).window.document, estado: caixa.estado, chamadas, deNovo, servidor, montados: [...montados], desmontados: [...desmontados] }
}

const texto = (el) => el.textContent.replace(/\s+/g, ' ').trim()
function grade(doc) {
  const tabela = doc.querySelector('table.estoque-grid')
  assert.ok(tabela, 'grade da aba Importação')
  const linhasCab = [...tabela.querySelectorAll('thead > tr')]
  const esquerda = [...linhasCab[0].children].filter((c) => !c.classList.contains('lote-nome'))
  const corpo = [...tabela.querySelectorAll('tbody > tr')]
  return { tabela, linhasCab, esquerda, corpo }
}
const linhaDe = (corpo, codigo) => {
  const tr = corpo.find((r) => texto(r.children[4]) === codigo)
  assert.ok(tr, `linha ${codigo}`)
  return tr
}
// As 9 colunas da esquerda como texto.
const textosDaLinha = (tr) => [...tr.children].slice(0, 9).map(texto)
const espera = (ms) => new Promise((r) => setTimeout(r, ms))
// M-520 (06/12/2026): sem DUIMP e NCM depois da Reposição (o 1º lote vem logo depois).
const ROTULOS = ['Descrição', 'Produto modelo', 'Produto modelo fabricante', 'Cor', 'Código', 'Custo', 'Estoque', '30d', 'Reposição']

;(async () => {
  // ══════════════════════════════════ fonte: o que saiu e as ligações do template
  {
    assert.doesNotMatch(TPL, /Recarregar|@click="loadAll"/, 'sem o Recarregar em nenhuma sub-aba')
    assert.doesNotMatch(TPL + SCRIPT, /Criar produto|openCreateModal|showCreateModal|saveNewProduct|newProduct\b/, 'sem o Criar produto e a janela dele')
    assert.doesNotMatch(TPL + SCRIPT, /sendToBling|sync-bling|removeProduct/, 'sem Enviar (coluna Bling) e sem a lixeira do produto')
    assert.doesNotMatch(SCRIPT, /malaPollHandle|10_000|bling_sync_status === 'pending'/, 'a releitura de 10 s saiu')
    assert.match(SCRIPT, /const RELEITURA_MS = 60_000/)
    assert.match(SCRIPT, /setInterval\(\(\) => \{ void releituraAutomatica\(\) \}, RELEITURA_MS\)/)
    // A da entrada de estoque (4 s) fica.
    assert.match(SCRIPT, /stockWatchTimers\[loteId\] = setTimeout\(tick, 4000\)/)
    // Avisos da entrada de estoque sem "Bling" e com "painel do lote" no lugar do selo azul.
    const vigia = SCRIPT.slice(SCRIPT.indexOf('function watchStockPush'), SCRIPT.indexOf('watch(lotes,'))
    assert.doesNotMatch(vigia, /Bling|selo azul/, 'avisos sem Bling')
    assert.match(vigia, /acompanhe pelo painel do lote ou recarregue a página\./)
    assert.match(vigia, /`Lote \$\{nome\}: entrada de estoque lançada ✓`/)
    // O nome do lote abre e fecha o painel; M-740 (10/12/2026): a setinha do destino saiu da grade.
    const link = ELEMENTOS.find((el) => el.tag === 'button' && el.props.some((p) => p.name === 'class' && /lote-link/.test(p.value?.content || '')))
    assert.ok(link, 'botão do nome do lote')
    assert.equal(diretiva(link, 'on', 'click')?.exp?.content, 'alternarPainelLote(lote)')
    assert.equal(ELEMENTOS.filter((el) => el.tag === 'select' && el.props.some((p) => p.name === 'class' && /quant-dest-overlay/.test(p.value?.content || ''))).length, 0)
    assert.doesNotMatch(SCRIPT, /setLoteItemTargetSku|loadSkuVariants|sku-variants|bling_stock_target_sku|pendingItemTargetPatches/)
    // Os campos digitáveis da linha: Quant, Valor e Custo digitado (M-520, 06/12/2026: DUIMP e
    // NCM saíram, e com elas o scheduleSave da linha do produto).
    const inputs = ELEMENTOS.filter((el) => el.tag === 'input' && diretiva(el, 'on', 'input') || el.tag === 'input' && diretiva(el, 'on', 'change'))
      .map((el) => (diretiva(el, 'on', 'input') || diretiva(el, 'on', 'change')).exp.content)
    for (const fn of ['scheduleLoteItem(row, lote.id', 'scheduleLoteItemValor(row, lote.id', 'scheduleLoteItemCustoManual(row, lote.id']) {
      assert.ok(inputs.some((c) => c.includes(fn)), `campo ${fn}`)
    }
    assert.ok(!inputs.some((c) => /scheduleSave\(row|'duimp'|'ncm'/.test(c)), 'sem DUIMP e NCM na linha')
    assert.ok(!inputs.some((c) => /'modelo_bling'|'sku'|'custo_bling'/.test(c)), 'Produto, SKU e Custo não se digitam mais')
  }

  // ══════════════════════════════════ Celular: título, só leitura, ordem, exemplo, dicas
  {
    const lotes = [lote('ag299', 'ag299'), lote('ag300', 'AG300', { taxa: null, frete_pct: null })]
    const { doc, estado, deNovo } = await abrir({ cat: 'celular', produtos: CELULAR, lotes })
    const { linhasCab, esquerda, corpo } = grade(doc)
    assert.deepEqual(esquerda.map(texto), ROTULOS)
    // Ordem: A–Z da Descrição (12.64 antes de 12.128); empate, Cor e Código; sem Descrição no fim.
    assert.deepEqual(corpo.map((tr) => texto(tr.children[4])), ORDEM_CELULAR)
    assert.deepEqual(estado.filteredProducts.map((p) => p.codigo_estoque), ORDEM_CELULAR)
    // EXEMPLO: a linha inteira, as 9 da esquerda e as 3 do AG299 (M-520: logo depois da Reposição).
    const a17 = linhaDe(corpo, 'dg053.ci')
    assert.deepEqual(textosDaLinha(a17), ['Uranyx A17 Pro Max 12.128', '—', '—', 'Laranja', 'dg053.ci', '630,00', '78', '325', '−247'])
    const [quant, valor, custo] = [...a17.children].slice(9, 12)
    assert.ok(quant.classList.contains('lote-inicio'), 'o 1º lote logo depois da Reposição, com os 16px')
    assert.equal(quant.querySelector('input').value, '93')
    assert.equal(valor.querySelector('input').value, '90,00', 'Valor no formato pt-BR')
    assert.equal(texto(custo), 'R$ 606,72')
    // Título: sem a cor; o nome inteiro na dica da Descrição.
    assert.equal(a17.children[0].title, 'Uranyx A17 Pro Max 12.128 - Laranja')
    assert.equal(texto(linhaDe(corpo, 'dg052.ci').children[0]), 'Uranyx A17 Pro Max 12.64')
    assert.equal(texto(linhaDe(corpo, 'a001').children[0]), 'Capa lisa')
    assert.equal(texto(linhaDe(corpo, 'z900').children[0]), '—', 'sem nome no Estoque')
    assert.ok(!linhaDe(corpo, 'z900').children[0].hasAttribute('title'), 'sem nome, sem dica')
    // Descrição à esquerda, numa linha só com "…" (o corte na largura da coluna).
    // M-409: a de verdade (com a sobra), no estilo (.texto-corte), sem largura máxima na célula.
    const corte = a17.children[0].querySelector('.whitespace-nowrap')
    assert.equal(a17.children[0].querySelector('.texto-corte'), null)
    assert.equal(corte.style.maxWidth, '')
    // Custo: "630,00" sem R$; 0 é "0,00"; vazio "—".
    assert.equal(texto(linhaDe(corpo, 'a001').children[5]), '0,00')
    assert.equal(texto(linhaDe(corpo, 'z900').children[5]), '—')
    // Só leitura: as 6 do Estoque (e Estoque, 30d, Reposição) sem campo nenhum.
    for (const tr of corpo) {
      for (const td of [...tr.children].slice(0, 9)) assert.equal(td.querySelector('input,select,textarea,button'), null, 'texto, sem campo')
    }
    // Quant, Valor e Custo digitado continuam campos; M-740: a célula da Quant fica só com a quantidade.
    assert.ok(quant.querySelector('input'), 'a quantidade')
    assert.equal(quant.querySelector('select'), null, 'sem a setinha do destino')
    const ag300 = [...a17.children].slice(12, 15)
    assert.ok(ag300[0].querySelector('input') && ag300[1].querySelector('input') && ag300[2].querySelector('input'), 'lote sem taxa: Custo digitado')
    // Dicas: Estoque (cabeçalho e célula); a do Destino saiu com a setinha (M-740).
    assert.equal(esquerda[6].title, 'Estoque, somando as tags do código.')
    assert.equal(a17.children[6].title, 'Estoque: dg053.ci 78 + dg053.sp 0 = 78')
    assert.equal(linhaDe(corpo, 'a001').children[6].title, 'Sem estoque lido.')
    assert.equal(linhaDe(corpo, 'dg052.ci').children[6].title, 'Estoque: dg052.ci 5')
    assert.doesNotMatch(texto(grade(doc).tabela) + [...doc.querySelectorAll('[title]')].map((e) => e.title).join(' '), /Bling/, 'grade sem "Bling"')
    // Cabeçalho: na 1ª linha o nome do lote em maiúsculas (classe), sublinhado; 2ª, Quant | Valor | Custo.
    const nomes = [...linhasCab[0].querySelectorAll('th.lote-nome button')]
    assert.deepEqual(nomes.map(texto), ['ag299', 'AG300'])
    for (const b of nomes) {
      assert.ok(b.classList.contains('uppercase') && b.classList.contains('underline') && b.classList.contains('lote-link'))
      assert.equal(b.getAttribute('aria-expanded'), 'false')
    }
    assert.deepEqual([...linhasCab[1].children].map(texto), ['Quant', 'Valor', 'Custo', 'Quant', 'Valor', 'Custo'])

    // A busca acha também pelo nome e pelo código do Estoque.
    estado.search = 'dg087.ci'
    assert.deepEqual(estado.filteredProducts.map((p) => p.id), ['p7'], 'código do Estoque (o sku gravado é dg087.pi)')
    estado.search = 'dg087.pi'
    assert.deepEqual(estado.filteredProducts.map((p) => p.id), ['p7'], 'o sku continua achando')
    estado.search = 'z9 8.256 - preto'
    assert.deepEqual(estado.filteredProducts.map((p) => p.id), ['p7'], 'o nome do Estoque, com a cor')
    estado.search = 'pro max 12.128'
    assert.deepEqual(estado.filteredProducts.map((p) => p.codigo_estoque), ['dg054.ci', 'dg050.ci', 'dg053.ci'], 'na ordem da Descrição')
    estado.search = ''

    // O nome do lote abre e fecha o painel; outro troca; aberto, nas cores da .aba-ativa.
    const [l1, l2] = estado.lotes
    estado.alternarPainelLote(l1)
    assert.equal(estado.painelLoteId, 'ag299')
    let b = [...grade(await deNovo()).linhasCab[0].querySelectorAll('th.lote-nome button')]
    assert.ok(b[0].classList.contains('aba-ativa') && !b[1].classList.contains('aba-ativa'))
    assert.equal(b[0].getAttribute('aria-expanded'), 'true')
    estado.alternarPainelLote(l2)
    assert.equal(estado.painelLoteId, 'ag300', 'outro lote troca')
    estado.alternarPainelLote({ ...l2 })
    assert.equal(estado.painelLoteId, null, 'o mesmo lote (pelo id) fecha')
    b = [...grade(await deNovo()).linhasCab[0].querySelectorAll('th.lote-nome button')]
    assert.ok(!b.some((x) => x.classList.contains('aba-ativa')))
    // Trocar de sub-aba ou de departamento fecha (os watch não rodam no SSR do
    // teste: conferidos no fonte; o fechar em si é o mesmo do X).
    assert.match(SCRIPT, /watch\(tab, \(\) => fecharPainelLote\(\)\)/, 'sub-aba fecha')
    assert.match(SCRIPT, /watch\(categoria, \(c\) => \{\s*fecharPainelLote\(\)/, 'departamento fecha')
    estado.alternarPainelLote(l1)
    estado.fecharPainelLote()
    assert.equal(estado.painelLoteId, null)
    // Excluir o lote fecha. M-275 (02/12/2026): o "Excluir lote" é do painel do lote, que
    // pergunta, apaga e avisa a página (aoExcluirLote; o painel em si: tests/importacao-m275.cjs).
    estado.alternarPainelLote(l2)
    estado.aoExcluirLote(l2)
    assert.equal(estado.painelLoteId, null, 'excluir o lote fecha')
    assert.ok(!estado.lotes.some((l) => l.id === 'ag300'), 'o lote sai da lista')
    // Excluir OUTRO lote não fecha o painel aberto.
    estado.alternarPainelLote(l1)
    estado.aoExcluirLote(lote('xx', 'XX'))
    assert.equal(estado.painelLoteId, 'ag299')
    estado.fecharPainelLote()
  }

  // ══════════════════════════════════ Mala e Eletro: o EXEMPLO, a dica e só leitura
  {
    const { doc } = await abrir({ cat: 'mala', produtos: MALA, lotes: [lote('ml25', 'ML25')], auth: LEITOR })
    const { esquerda, corpo } = grade(doc)
    assert.deepEqual(esquerda.map(texto), ROTULOS)
    assert.deepEqual(textosDaLinha(corpo[0]), ['Mala Arco P2 tamanho 14', 'P2 Arco', 'PP-DT804', 'Azul Escuro', 'b067.14', '59,00', '61', '3', '49'])
    assert.equal(corpo[0].children[0].title, 'Mala Arco P2 tamanho 14 - Azul Escuro (DT - PPDT804 - DT02)', 'o nome inteiro na dica')
    assert.equal(esquerda[6].title, 'Estoque do código.')
    assert.equal(corpo[0].children[6].title, 'Estoque: b067.14 61')
    assert.deepEqual([...corpo[0].children].slice(9).map((td) => td.tagName + (td.querySelector('input') ? ':campo' : '')), ['TD:campo', 'TD'], 'Quant | Total')
    // Quem só vê: os campos ficam desabilitados, como antes (M-520: só a Quant; DUIMP e NCM saíram).
    assert.equal(corpo[0].querySelectorAll('input').length, 1)
    assert.ok([...corpo[0].querySelectorAll('input')].every((i) => i.disabled))
    const { doc: d2 } = await abrir({ cat: 'eletro', produtos: [], lotes: [] })
    assert.deepEqual(grade(d2).esquerda.map(texto), ROTULOS)
    assert.equal(grade(d2).esquerda[6].title, 'Estoque do código.')
  }

  // ══════════════════════════════════ sem lote: uma linha só no cabeçalho
  {
    const { doc, estado } = await abrir({ cat: 'celular', produtos: CELULAR, lotes: [] })
    const { linhasCab, esquerda, corpo } = grade(doc)
    assert.equal(linhasCab.length, 1)
    assert.equal(linhasCab[0].className, 'cab-unica')
    assert.deepEqual(esquerda.map(texto), ROTULOS)
    assert.equal(linhasCab[0].querySelectorAll('.lote-nome').length, 0)
    for (const th of esquerda) assert.ok(!th.hasAttribute('rowspan'))
    for (const tr of corpo) assert.equal(tr.children.length, ROTULOS.length)
    assert.equal(estado.colunasGrade, ROTULOS.length)
    // Lista vazia: "Nenhum produto."
    const { doc: vazio } = await abrir({ cat: 'mala', produtos: [], lotes: [] })
    assert.equal(texto(grade(vazio).corpo[0]), 'Nenhum produto.')
  }

  // ══════════════════════════════════ releitura automática
  {
    const lotes = [lote('ag299', 'AG299')]
    const { doc, estado, chamadas, servidor, montados: mont, desmontados: desm } = await abrir({ cat: 'celular', produtos: CELULAR, lotes })
    // A montagem liga a releitura de 60 s e o "alguém digitou" no documento; a desmontagem desliga.
    {
      const intervalos = []
      const ouvintes = []
      const original = { setInterval: globalThis.setInterval, clearInterval: globalThis.clearInterval, document: globalThis.document }
      globalThis.setInterval = (fn, ms) => { intervalos.push([fn, ms]); return 77 }
      globalThis.clearInterval = (id) => intervalos.push(['limpou', id])
      globalThis.document = {
        addEventListener: (ev, fn, cap) => ouvintes.push(['+', ev, fn === estado.notarDigitacao, cap]),
        removeEventListener: (ev, fn, cap) => ouvintes.push(['-', ev, fn === estado.notarDigitacao, cap]),
      }
      // M-281: a montagem também lê as colunas do Layout guardadas neste navegador.
      const guardado = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
      Object.defineProperty(globalThis, 'localStorage', { value: { getItem: () => null, setItem() {} }, configurable: true, writable: true })
      try {
        for (const fn of mont) fn()
        assert.equal(intervalos.length, 1)
        assert.equal(intervalos[0][1], 60_000, 'a cada 60 s')
        assert.deepEqual(ouvintes, [['+', 'input', true, true], ['+', 'change', true, true]])
        for (const fn of desm) fn()
        assert.ok(intervalos.some((x) => x[0] === 'limpou' && x[1] === 77), 'desmontar para a releitura')
        assert.deepEqual(ouvintes.slice(2), [['-', 'input', true, true], ['-', 'change', true, true]])
      } finally {
        Object.assign(globalThis, original)
        if (original.document === undefined) delete globalThis.document
        if (guardado) Object.defineProperty(globalThis, 'localStorage', guardado)
        else delete globalThis.localStorage
      }
    }

    globalThis.document = doc
    const chamou = (desde) => chamadas.slice(desde).map((c) => `${c.method} ${c.url}`)
    try {
      // Lê a sub-aba à vista: o servidor mudou (estoque 78 → 80, linha nova); a busca e o filtro ficam
      // (M-281: o filtro da Reposição é o "Filtrar" do Layout ▾; aqui, só Falta).
      estado.search = 'a17'
      estado.definirDesmarcadas('reposicao', ['sem_dado', 'sobra'])
      servidor.produtos[0].estoque_bling = 80
      servidor.produtos.push(produto('p8', { nome_estoque: 'Uranyx A17 Pro Max 12.32 - Laranja', cor: 'Laranja', codigo_estoque: 'dg051.ci', vendas_30d: 30 }))
      servidor.contagem.celular = 69
      servidor.segurar = { 'GET /api/importacao/products': segura() }
      let antes = chamadas.length
      const lendo = estado.releituraAutomatica()
      await espera(5)
      assert.equal(estado.loading, false, 'não pisca: o loading não liga')
      assert.equal(estado.relendo, true)
      assert.equal(await estado.releituraAutomatica(), 'lendo', 'já lendo: pula')
      servidor.segurar['GET /api/importacao/products'].soltar()
      assert.equal(await lendo, 'relida')
      assert.deepEqual(chamou(antes).sort(), [
        'GET /api/importacao/categoria-counts', 'GET /api/importacao/config?categoria=celular',
        'GET /api/importacao/lotes/resumo', 'GET /api/importacao/lotes?categoria=celular',
        'GET /api/importacao/products?categoria=celular',
      ])
      assert.equal(estado.products.find((p) => p.id === 'p1').estoque_bling, 80)
      assert.equal(estado.countByCategoria.celular, 69)
      assert.equal(estado.search, 'a17', 'a busca fica')
      assert.deepEqual(estado.desmarcadasDe('reposicao'), ['sem_dado', 'sobra'], 'o filtro fica')
      assert.equal(estado.errorText, null)
      assert.equal(estado.loading, false)
      assert.deepEqual(estado.filteredProducts.map((p) => p.codigo_estoque), ['dg051.ci', 'dg053.ci'], 'a linha nova entra na ordem')
      estado.search = ''
      estado.definirDesmarcadas('reposicao', [])
      servidor.segurar = {}

      // As leituras de cada sub-aba (as do Recarregar que ela usa).
      for (const [aba, esperado] of [
        // M-280: o número da aba Lote (GET /lotes/resumo) vem com os contadores, em todas.
        ['resumo', ['GET /api/importacao/categoria-counts', 'GET /api/importacao/lotes/resumo', 'GET /api/importacao/resumo?categoria=celular']],
        // M-990 (16/12/2026): a Cotação e o Simulador se releem sozinhos (os componentes deles): aqui, só os contadores.
        ['cotacao', ['GET /api/importacao/categoria-counts', 'GET /api/importacao/lotes/resumo']],
        ['simulador', ['GET /api/importacao/categoria-counts', 'GET /api/importacao/lotes/resumo']],
        ['frete', ['GET /api/importacao/categoria-counts', 'GET /api/importacao/frete?categoria=celular&pago=false', 'GET /api/importacao/lotes/resumo']],
      ]) {
        estado.tab = aba
        antes = chamadas.length
        assert.equal(await estado.releituraAutomatica(), 'relida', aba)
        assert.deepEqual(chamou(antes).sort(), esperado, aba)
      }
      estado.tab = 'certificacoes'
      antes = chamadas.length
      assert.equal(await estado.releituraAutomatica(), 'certificacoes', 'Certificações tem as dela')
      assert.equal(chamadas.length, antes)
      estado.tab = 'mala'
      await Vue.nextTick()

      // Erro calado: a leitura que falhou não muda nada e não mostra erro; as outras entram.
      servidor.falhar = new Set(['GET /api/importacao/products'])
      servidor.produtos[0].estoque_bling = 99
      servidor.contagem.celular = 70
      assert.equal(await estado.releituraAutomatica(), 'relida em parte')
      assert.equal(estado.errorText, null, 'erro calado')
      assert.equal(estado.products.find((p) => p.id === 'p1').estoque_bling, 80, 'a lista fica a de antes')
      assert.equal(estado.countByCategoria.celular, 70)
      servidor.falhar = new Set()

      // ── cada pulo (nenhuma leitura sai) ──
      const pula = async (motivo, nome) => {
        const n = chamadas.length
        assert.equal(await estado.releituraAutomatica(), motivo, nome)
        assert.equal(chamadas.length, n, `${nome}: nada lido`)
      }
      Object.defineProperty(doc, 'visibilityState', { value: 'hidden', configurable: true })
      await pula('aba escondida', 'aba do navegador escondida')
      delete doc.visibilityState
      assert.equal(doc.visibilityState, 'visible')
      estado.loading = true
      await pula('lendo', 'carregando')
      estado.loading = false
      estado.painelLoteId = 'ag299'
      await pula('janela', 'painel do lote aberto')
      estado.painelLoteId = null
      estado.freteAjusteModalOpen = true
      await pula('janela', 'janela do ajuste de frete')
      estado.freteAjusteModalOpen = false
      // M-275: as janelas do PDF e do pagamento são do painel do lote (aberto, já pula; e são
      // aria-modal, que o "dialog aberto" abaixo também cobre).
      const pagamento = doc.createElement('div')
      pagamento.setAttribute('role', 'dialog')
      pagamento.setAttribute('aria-modal', 'true')
      doc.body.appendChild(pagamento)
      await pula('janela', 'janela do pagamento (aria-modal)')
      pagamento.remove()
      // Menu aberto na tela (aria-expanded="true"): os menus ▾ que vierem entram sozinhos.
      estado.raiz = doc.querySelector('div')
      const menu = doc.createElement('button')
      menu.setAttribute('aria-expanded', 'true')
      estado.raiz.appendChild(menu)
      await pula('janela', 'menu aberto')
      menu.setAttribute('aria-expanded', 'false')
      // Janela (dialog aberto) em qualquer lugar da página.
      const janela = doc.createElement('dialog')
      janela.setAttribute('open', '')
      doc.body.appendChild(janela)
      await pula('janela', 'dialog aberto')
      janela.remove()
      // Cursor num campo.
      const campo = doc.querySelector('table.estoque-grid input.cell-input')
      campo.focus()
      assert.equal(doc.activeElement, campo)
      await pula('campo', 'cursor em campo')
      campo.blur()
      // Gravação pendente: célula (Quant e Valor; M-520: DUIMP e NCM saíram), lote e Cotação.
      const linha = estado.products.find((p) => p.id === 'p1')
      const limpaTimers = () => {
        for (const k of Object.keys(estado.saveTimers)) { clearTimeout(estado.saveTimers[k]); delete estado.saveTimers[k] }
        estado.celulasPendentes.clear()
      }
      estado.scheduleLoteItemValor(linha, 'ag299', '90,00')
      await pula('gravando', 'célula (Valor)')
      limpaTimers()
      estado.scheduleLoteItem(linha, 'ag299', 94)
      await pula('gravando', 'célula (Quant)')
      limpaTimers()
      // M-275: o lote grava pelo painel, com o `api` da página (contado: a gravação do lote que
      // fica no ar depois de o painel fechar segura a releitura).
      servidor.segurar = { 'PATCH /api/importacao/lotes/ag299': segura() }
      const gravandoLote = estado.api('/api/importacao/lotes/ag299', { method: 'PATCH', body: { transportadora: 'king 2' } })
      await espera(5)
      await pula('gravando', 'lote (gravação do painel no ar)')
      servidor.segurar['PATCH /api/importacao/lotes/ag299'].soltar()
      await gravandoLote
      servidor.segurar = {}
      // M-990 (16/12/2026): a Cotação (components/ImportacaoCotacao.vue) grava com o `api` da página:
      // a gravação dela no ar segura a releitura daqui também (a espera dela: tests/importacao-cotacao-m990.cjs).
      servidor.segurar = { 'PATCH /api/importacao/cotacao-itens/c1': segura() }
      const gravandoCotacao = estado.api('/api/importacao/cotacao-itens/c1', { method: 'PATCH', body: { valor_usd: 91 } })
      await espera(5)
      await pula('gravando', 'Cotação (gravação no ar)')
      servidor.segurar['PATCH /api/importacao/cotacao-itens/c1'].soltar()
      await gravandoCotacao
      servidor.segurar = {}
      assert.equal('_cotacaoSaveTimers' in estado, false, 'a espera da Cotação de antes saiu da página')
      // Gravação no ar (o PUT da Quant ainda não voltou; M-520: era o PATCH do NCM).
      servidor.segurar = { 'PUT /api/importacao/lotes/ag299/items': segura() }
      const gravando = estado.persistLoteItem(linha, 'ag299', 93)
      await espera(5)
      await pula('gravando', 'gravação no ar')
      servidor.segurar['PUT /api/importacao/lotes/ag299/items'].soltar()
      await gravando
      servidor.segurar = {}
      assert.equal(await estado.releituraAutomatica(), 'relida', 'sem nada pendente, lê')

      // Alguém digitou durante a leitura: a resposta é jogada fora (nada muda).
      servidor.produtos[0].estoque_bling = 123
      servidor.segurar = { 'GET /api/importacao/products': segura() }
      let r = estado.releituraAutomatica()
      await espera(5)
      estado.notarDigitacao()
      servidor.segurar['GET /api/importacao/products'].soltar()
      assert.equal(await r, 'descartada')
      assert.equal(estado.products.find((p) => p.id === 'p1').estoque_bling, 99, 'a resposta foi jogada fora')
      // Começou a gravar durante a leitura: também.
      servidor.segurar = { 'GET /api/importacao/products': segura() }
      r = estado.releituraAutomatica()
      await espera(5)
      estado.scheduleLoteItem(linha, 'ag299', 95)
      servidor.segurar['GET /api/importacao/products'].soltar()
      assert.equal(await r, 'descartada', 'gravação começou durante a leitura')
      limpaTimers()
      // Trocou de departamento durante a leitura: a resposta é do outro.
      servidor.segurar = { 'GET /api/importacao/products': segura() }
      r = estado.releituraAutomatica()
      await espera(5)
      estado.categoria = 'mala'
      servidor.segurar['GET /api/importacao/products'].soltar()
      assert.equal(await r, 'descartada', 'trocou de departamento')
      servidor.segurar = {}
    } finally {
      delete globalThis.document
    }
  }

  // ══════════════════════════════════ correções da revisão (02/12/2026)
  {
    // Código morto que saiu.
    assert.doesNotMatch(SCRIPT, /\bisMala\b|showMalaCols/, 'sem isMala nem showMalaCols')
    // O aviso vermelho tem um X que fecha.
    const fecharAviso = ELEMENTOS.find((el) => el.props.some((p) => p.name === 'data-acao' && p.value?.content === 'fechar-aviso'))
    assert.ok(fecharAviso, 'o X do aviso')
    assert.equal(diretiva(fecharAviso, 'on', 'click')?.exp?.content, 'errorText = null')
    // O Valor (US$) passa o campo (para voltar o texto quando não é número).
    const campoValor = ELEMENTOS.find((el) => el.tag === 'input' && /scheduleLoteItemValor/.test(diretiva(el, 'on', 'change')?.exp?.content || ''))
    assert.match(diretiva(campoValor, 'on', 'change').exp.content, /scheduleLoteItemValor\(row, lote\.id, \(e\.target as HTMLInputElement\)\.value, e\.target as HTMLInputElement\)/)
    // 02/12/2026: o Custo digitado também.
    const campoCusto = ELEMENTOS.find((el) => el.tag === 'input' && /scheduleLoteItemCustoManual/.test(diretiva(el, 'on', 'change')?.exp?.content || ''))
    assert.match(diretiva(campoCusto, 'on', 'change').exp.content, /scheduleLoteItemCustoManual\(row, lote\.id, \(e\.target as HTMLInputElement\)\.value, e\.target as HTMLInputElement\)/)
    // M-409 (03/12/2026): pelo v-valor (a resposta da Quant não apaga o que se digita nele).
    assert.equal(diretiva(campoCusto, 'valor').exp.content, 'textoCustoManual(row.lote_custos_manuais?.[lote.id])')
    assert.doesNotMatch(SCRIPT, /parseBRNumber|lerNumero\(/, 'Valor e Custo pela leitura estrita (lerValor)')

    const lotes = [lote('ag299', 'AG299'), lote('ag232', 'AG232', { fechamento: '2026-09-01', is_aberto: false })]
    const { doc, estado, chamadas, servidor } = await abrir({ cat: 'celular', produtos: CELULAR, lotes })
    const chamou = (desde) => chamadas.slice(desde).map((c) => `${c.method} ${c.url}`)
    const limpaTimers = () => {
      for (const k of Object.keys(estado.saveTimers)) { clearTimeout(estado.saveTimers[k]); delete estado.saveTimers[k] }
    }
    globalThis.document = doc
    try {
      // ── Quant gravada: sem reler a lista inteira (a lista nova trocava o valor das Quant ainda sendo
      // digitadas em outras linhas); só o item da linha muda (o id do item).
      const a17 = estado.products.find((p) => p.id === 'p1')
      const outra = estado.products.find((p) => p.id === 'p2')
      const listaAntes = estado.products
      estado.scheduleLoteItem(outra, 'ag299', 5) // a outra linha, ainda sendo digitada (timer pendente)
      let antes = chamadas.length
      await estado.persistLoteItem(a17, 'ag299', 12)
      await espera(5)
      assert.deepEqual(chamou(antes), ['PUT /api/importacao/lotes/ag299/items', 'GET /api/importacao/lotes?categoria=celular'], 'sem GET /products')
      assert.equal(estado.products, listaAntes, 'a mesma lista')
      assert.equal(outra.lote_quantidades.ag299, 5, 'o que está sendo digitado na outra linha fica')
      assert.equal(a17.lote_item_ids.ag299, 'item-p1', 'o id do item da resposta')
      limpaTimers()
      // Quantidade 0: o servidor apagou o item (e o valor, o custo digitado e o destino daquele lote).
      a17.lote_valores_usd = { ag299: '90.00' }
      a17.lote_target_skus = { ag299: 'dg053.sp' }
      a17.lote_custos_manuais = { ag299: '10.00', ag232: '20.00' }
      await estado.persistLoteItem(a17, 'ag299', 0)
      assert.deepEqual([a17.lote_item_ids, a17.lote_valores_usd, a17.lote_target_skus, a17.lote_custos_manuais],
        [{}, {}, {}, { ag232: '20.00' }], 'só o lote gravado')
      // Lote fechado: o resumo é relido (os números do rodapé do painel).
      antes = chamadas.length
      await estado.persistLoteItem(a17, 'ag232', 3)
      await espera(5)
      assert.ok(chamou(antes).includes('GET /api/importacao/lotes/resumo'), 'lote fechado: relê o resumo')
      assert.ok(!chamou(antes).includes('GET /api/importacao/products?categoria=celular'))

      // ── Rodapé do painel: lote fechado, os números da rota (os mesmos da aba Lote); aberto, a grade.
      servidor.resumoItens = [
        { id: 'ag232', fechamento: '2026-09-01', produtos: 5, quantidade: 2500 },
        { id: 'ag299', fechamento: null, produtos: 9, quantidade: 999 },
      ]
      await estado.atualizarResumoLotes()
      estado.alternarPainelLote(estado.lotes.find((l) => l.id === 'ag232'))
      assert.deepEqual({ ...estado.quantidadesDoPainel }, { produtos: 5, pecas: 2500 }, 'fechado: a rota')
      estado.alternarPainelLote(estado.lotes.find((l) => l.id === 'ag299'))
      const daGrade = estado.products.reduce((s, p) => s + (Number(p.lote_quantidades?.ag299) > 0 ? 1 : 0), 0)
      assert.equal(estado.quantidadesDoPainel.produtos, daGrade, 'aberto: a grade')
      assert.notEqual(estado.quantidadesDoPainel.pecas, 999)
      estado.fecharPainelLote()

      // ── Valor (US$): o que não é número não grava, o campo volta e o aviso diz por quê.
      a17.lote_valores_usd = { ag299: '90.00' }
      for (const errado of ['abc', '9o']) {
        const campo = { value: errado }
        estado.scheduleLoteItemValor(a17, 'ag299', errado, campo)
        assert.equal(estado.errorText, `Valor: "${errado}" não é um número.`)
        assert.equal(campo.value, '90,00', 'o campo volta ao gravado')
        assert.equal(a17.lote_valores_usd.ag299, '90.00')
        assert.ok(!estado.saveTimers.item_valor_p1_ag299, 'não grava')
      }
      estado.scheduleLoteItemValor(a17, 'ag299', '1.234,56')
      assert.equal(a17.lote_valores_usd.ag299, 1234.56, 'o formato pt-BR continua')
      limpaTimers()
      estado.scheduleLoteItemValor(a17, 'ag299', '')
      assert.equal(a17.lote_valores_usd.ag299, null, 'vazio limpa')
      limpaTimers()
      // 02/12/2026: o campo mostra o milhar com ponto ("1.200,00"); editado no mesmo formato, o ponto
      // seguido de 3 dígitos é milhar (antes, "1.250" gravava 1,25 sem aviso). Ponto com outra conta
      // de dígitos continua decimal.
      assert.equal(estado.textoValorLote(1200), '1.200,00')
      for (const [digitado, gravado] of [['1.250', 1250], ['1.200,00', 1200], ['1.234.567', 1234567], ['90.5', 90.5], ['90,5', 90.5], ['1250', 1250]]) {
        estado.errorText = null
        estado.scheduleLoteItemValor(a17, 'ag299', digitado)
        assert.equal(a17.lote_valores_usd.ag299, gravado, `Valor "${digitado}"`)
        assert.ok(estado.saveTimers.item_valor_p1_ag299, `"${digitado}" grava`)
        assert.equal(estado.errorText, null)
        limpaTimers()
      }

      // ── Custo digitado (lote sem taxa/frete, ex.: I48): a mesma leitura estrita do Valor. O que não
      // é número não grava (antes, "6o0" gravava 6 e "63,5o", 63,5); o campo volta e o aviso diz por quê.
      a17.lote_custos_manuais = { ag299: '600.00' }
      for (const errado of ['6o0', '63,5o', 'abc']) {
        const campo = { value: errado }
        estado.scheduleLoteItemCustoManual(a17, 'ag299', errado, campo)
        assert.equal(estado.errorText, `Custo: "${errado}" não é um número.`)
        assert.equal(campo.value, '600', 'o campo volta ao gravado (como a tela mostra)')
        assert.equal(a17.lote_custos_manuais.ag299, '600.00')
        assert.ok(!estado.saveTimers.item_custo_p1_ag299, 'não grava')
      }
      for (const [digitado, gravado] of [['600', 600], ['63,5', 63.5], ['1.250', 1250], ['1.250,75', 1250.75], ['', null]]) {
        estado.errorText = null
        estado.scheduleLoteItemCustoManual(a17, 'ag299', digitado)
        assert.equal(a17.lote_custos_manuais.ag299, gravado, `Custo "${digitado}"`)
        assert.ok(estado.saveTimers.item_custo_p1_ag299, `"${digitado}" grava`)
        assert.equal(estado.errorText, null)
        limpaTimers()
      }
      assert.equal(estado.textoCustoManual(1250), '1.250', 'o campo mostra o milhar com ponto')
      assert.equal(estado.textoCustoManual(null), '')
      estado.errorText = null

      // ── O aviso vermelho: some quando a tela se relê inteira; relida em parte, fica.
      estado.errorText = 'Falha ao salvar quantidade: erro'
      servidor.falhar = new Set(['GET /api/importacao/products'])
      assert.equal(await estado.releituraAutomatica(), 'relida em parte')
      assert.equal(estado.errorText, 'Falha ao salvar quantidade: erro', 'relida em parte: fica')
      servidor.falhar = new Set()
      assert.equal(await estado.releituraAutomatica(), 'relida')
      assert.equal(estado.errorText, null, 'relida inteira: some')

      // ── Releitura: gravação que começou e terminou durante a leitura, ou painel aberto durante a
      // leitura: a resposta velha vai fora.
      servidor.segurar = { 'GET /api/importacao/products': segura() }
      let r = estado.releituraAutomatica()
      await espera(5)
      await estado.api('/api/importacao/lotes/ag299', { method: 'PATCH', body: { fechamento: '2026-12-02' } })
      assert.equal(estado.gravacaoPendente(), false, 'a gravação já voltou')
      servidor.segurar['GET /api/importacao/products'].soltar()
      assert.equal(await r, 'descartada', 'gravou durante a leitura')
      servidor.segurar = { 'GET /api/importacao/products': segura() }
      r = estado.releituraAutomatica()
      await espera(5)
      estado.painelLoteId = 'ag299'
      servidor.segurar['GET /api/importacao/products'].soltar()
      assert.equal(await r, 'descartada', 'abriu o painel durante a leitura')
      estado.painelLoteId = null
      servidor.segurar = {}

      // ── O número da aba Lote muda ao criar e ao excluir um lote (sem esperar a releitura).
      const promptAntes = globalThis.prompt
      globalThis.prompt = () => 'ml30'
      servidor.totalLotes = 15
      antes = chamadas.length
      await estado.addLote()
      await espera(5)
      assert.deepEqual(chamou(antes), ['POST /api/importacao/lotes', 'GET /api/importacao/lotes/resumo'])
      assert.equal(estado.totalLotes, 15)
      servidor.totalLotes = 14
      estado.aoExcluirLote({ id: 'novo-ml30' })
      await espera(5)
      assert.equal(estado.totalLotes, 14)
      // Falhou a leitura: fica o número de antes (erro calado).
      servidor.falhar = new Set(['GET /api/importacao/lotes/resumo'])
      await estado.addLote()
      await espera(5)
      assert.equal(estado.totalLotes, 14)
      servidor.falhar = new Set()
      globalThis.prompt = promptAntes
    } finally {
      delete globalThis.document
    }
  }

  // ══════════════════════════════════ rodapé do painel depois de "Fechar lote" e de "Reabrir" (02/12/2026)
  {
    const HOJE = LIBS['~/lib/date'].isoToday()
    // AG299 aberto: no carregamento, 1 produto (A17, 93). ML25 fechado: 2 produtos · 300 peças na rota,
    // mas só a A17 (100) vem no GET /products; a outra linha (p8, 200) só tem quantidade no ML25.
    const comMl25 = CELULAR.map((p) => (p.id === 'p1' ? { ...p, lote_quantidades: { ag299: 93, ml25: 100 } } : p))
    const P8 = produto('p8', { nome_estoque: 'Uranyx Z1 4.64 - Azul', cor: 'Azul', codigo_estoque: 'dg010.ci', lote_quantidades: { ml25: 200 } })
    const lotes = [lote('ag299', 'AG299'), lote('ml25', 'ML25', { fechamento: '2026-06-01', is_aberto: false })]
    const { estado, chamadas, servidor } = await abrir({ cat: 'celular', produtos: comMl25, lotes })
    const chamou = (desde) => chamadas.slice(desde).map((c) => `${c.method} ${c.url}`)
    const limpaTimers = () => {
      for (const k of Object.keys(estado.saveTimers)) { clearTimeout(estado.saveTimers[k]); delete estado.saveTimers[k] }
    }
    const rodape = () => ({ ...estado.quantidadesDoPainel })
    const doLote = (id) => estado.lotes.find((l) => l.id === id)
    servidor.resumoItens = [
      { id: 'ag299', fechamento: null, produtos: 1, quantidade: 93 },
      { id: 'ml25', fechamento: '2026-06-01', produtos: 2, quantidade: 300 },
    ]
    await estado.atualizarResumoLotes()
    assert.deepEqual(estado.numerosDosLotes.ag299, { produtos: 1, quantidade: 93, fechado: false })

    // ── Fechar lote: a Quant digitada com o lote aberto conta (antes, o rodapé voltava a 1 · 93).
    const p2 = estado.products.find((p) => p.id === 'p2')
    estado.scheduleLoteItem(p2, 'ag299', 50)
    limpaTimers()
    let antes = chamadas.length
    await estado.persistLoteItem(p2, 'ag299', 50)
    await espera(5)
    assert.ok(!chamou(antes).includes('GET /api/importacao/lotes/resumo'), 'lote aberto: o resumo não é relido')
    assert.equal(estado.numerosDosLotes.ag299, undefined, 'lote aberto: os números dele no resumo (velhos) saem')
    assert.ok(estado.numerosDosLotes.ml25, 'os dos outros lotes ficam')
    estado.alternarPainelLote(doLote('ag299'))
    assert.deepEqual(rodape(), { produtos: 2, pecas: 143 }, 'aberto: a grade')
    // Mesmo que a leitura de antes devolva os números velhos (lidos com o lote aberto)...
    await estado.atualizarResumoLotes()
    assert.deepEqual(estado.numerosDosLotes.ag299, { produtos: 1, quantidade: 93, fechado: false })
    // ...o painel fecha o lote: o resumo é relido na hora e, até ele chegar, vale a grade.
    servidor.segurar = { 'GET /api/importacao/lotes/resumo': segura() }
    const fechado = { ...doLote('ag299'), fechamento: HOJE, is_aberto: false }
    antes = chamadas.length
    estado.aoAtualizarLote(fechado)
    estado.aoMudarFechamento(fechado)
    await espera(5)
    assert.ok(chamou(antes).includes('GET /api/importacao/lotes/resumo'), 'Fechar lote relê o resumo')
    assert.deepEqual(rodape(), { produtos: 2, pecas: 143 }, 'fechou: a grade até o resumo novo chegar (não 1 · 93)')
    // Chega o resumo novo (lido com o lote fechado; a rota conta todos os itens).
    servidor.resumoItens = [
      { id: 'ag299', fechamento: HOJE, produtos: 3, quantidade: 150 },
      { id: 'ml25', fechamento: '2026-06-01', produtos: 2, quantidade: 300 },
    ]
    servidor.segurar['GET /api/importacao/lotes/resumo'].soltar()
    servidor.segurar = {}
    await espera(5)
    assert.deepEqual(rodape(), { produtos: 3, pecas: 150 }, 'fechado: a rota')
    // Uma leitura velha que chega depois da nova não a desfaz (a API falsa responde ao soltar: o
    // servidor "de antes" é posto de volta só para ela).
    const resumoNovo = servidor.resumoItens
    servidor.segurar = { 'GET /api/importacao/lotes/resumo': segura() }
    const velha = estado.atualizarResumoLotes()
    await espera(5)
    const seguraVelha = servidor.segurar['GET /api/importacao/lotes/resumo']
    servidor.segurar = {}
    await estado.atualizarResumoLotes()
    servidor.resumoItens = [{ id: 'ag299', fechamento: null, produtos: 1, quantidade: 93 }]
    seguraVelha.soltar()
    await velha
    servidor.resumoItens = resumoNovo
    assert.deepEqual(rodape(), { produtos: 3, pecas: 150 }, 'a resposta velha vai fora')
    assert.ok(estado.numerosDosLotes.ml25, 'inteira (o ML25 continua)')
    // Um lote criado nesta visita (0 · 0 no resumo, lido aberto) e fechado: a grade, não 0 · 0.
    servidor.resumoItens = [...servidor.resumoItens, { id: 'novo', fechamento: null, produtos: 0, quantidade: 0 }]
    estado.lotes = [...estado.lotes, lote('novo', 'NOVO')]
    await estado.atualizarResumoLotes()
    estado.scheduleLoteItem(p2, 'novo', 7)
    limpaTimers()
    estado.alternarPainelLote(doLote('novo'))
    servidor.segurar = { 'GET /api/importacao/lotes/resumo': segura() }
    const novoFechado = { ...doLote('novo'), fechamento: HOJE, is_aberto: false }
    estado.aoAtualizarLote(novoFechado)
    estado.aoMudarFechamento(novoFechado)
    await espera(5)
    assert.deepEqual(rodape(), { produtos: 1, pecas: 7 }, 'lote novo fechado: a grade (não 0 · 0)')
    servidor.segurar['GET /api/importacao/lotes/resumo'].soltar()
    servidor.segurar = {}
    await espera(5)

    // ── Reabrir: as linhas que só tinham quantidade em lote fechado voltam à grade; até a lista nova
    // chegar, o rodapé fica com os números da rota (antes, caía para 1 · 100 e a linha não voltava).
    servidor.resumoItens = [{ id: 'ml25', fechamento: '2026-06-01', produtos: 2, quantidade: 300 }]
    await estado.atualizarResumoLotes()
    estado.alternarPainelLote(doLote('ml25'))
    assert.deepEqual(rodape(), { produtos: 2, pecas: 300 }, 'fechado: a rota')
    assert.ok(!estado.products.some((p) => p.id === 'p8'), 'a linha só do ML25 não está na grade')
    servidor.produtos = [...comMl25, P8].map((p) => JSON.parse(JSON.stringify(p)))
    servidor.segurar = { 'GET /api/importacao/products': segura() }
    const reaberto = { ...doLote('ml25'), fechamento: null, is_aberto: true }
    antes = chamadas.length
    estado.aoAtualizarLote(reaberto)
    estado.aoMudarFechamento(reaberto)
    await espera(5)
    assert.ok(chamou(antes).includes('GET /api/importacao/products?categoria=celular'), 'Reabrir relê os produtos')
    assert.ok(chamou(antes).includes('GET /api/importacao/lotes/resumo'), 'e o resumo')
    assert.deepEqual(rodape(), { produtos: 2, pecas: 300 }, 'até a lista nova chegar: a rota (não 1 · 100)')
    servidor.segurar['GET /api/importacao/products'].soltar()
    servidor.segurar = {}
    await espera(5)
    assert.ok(estado.products.some((p) => p.id === 'p8'), 'a linha voltou à grade')
    assert.deepEqual(estado.lotesEsperandoLinhas, [])
    estado.scheduleLoteItem(estado.products.find((p) => p.id === 'p8'), 'ml25', 250)
    limpaTimers()
    assert.deepEqual(rodape(), { produtos: 2, pecas: 350 }, 'aberto: a grade, com a Quant digitada na linha que voltou')

    // Reabrir com uma Quant ainda sendo gravada em outra linha: só as linhas que faltam entram; a da
    // tela fica como está (o valor digitado não volta ao do servidor).
    estado.aoAtualizarLote({ ...doLote('ml25'), fechamento: '2026-06-01', is_aberto: false })
    estado.products = estado.products.filter((p) => p.id !== 'p8')
    const a17 = estado.products.find((p) => p.id === 'p1')
    estado.scheduleLoteItem(a17, 'ag299', 7) // timer pendente
    const listaAntes = estado.products
    servidor.segurar = { 'GET /api/importacao/products': segura() }
    const reabertoDeNovo = { ...doLote('ml25'), fechamento: null, is_aberto: true }
    estado.aoAtualizarLote(reabertoDeNovo)
    estado.aoMudarFechamento(reabertoDeNovo)
    await espera(5)
    servidor.segurar['GET /api/importacao/products'].soltar()
    servidor.segurar = {}
    await espera(5)
    assert.notEqual(estado.products, listaAntes)
    assert.ok(estado.products.some((p) => p.id === 'p8'), 'a linha que faltava entrou')
    assert.equal(estado.products.find((p) => p.id === 'p1'), a17, 'a linha da tela é a mesma')
    assert.equal(a17.lote_quantidades.ag299, 7, 'o digitado fica')
    limpaTimers()
    // Reaberto em outro departamento enquanto lia: nada entra.
    estado.aoAtualizarLote({ ...doLote('ml25'), fechamento: '2026-06-01', is_aberto: false })
    estado.products = estado.products.filter((p) => p.id !== 'p8')
    servidor.segurar = { 'GET /api/importacao/products': segura() }
    const deNovo = { ...doLote('ml25'), fechamento: null, is_aberto: true }
    estado.aoAtualizarLote(deNovo)
    estado.aoMudarFechamento(deNovo)
    await espera(5)
    estado.categoria = 'mala'
    servidor.segurar['GET /api/importacao/products'].soltar()
    servidor.segurar = {}
    await espera(5)
    assert.ok(!estado.products.some((p) => p.id === 'p8'), 'outro departamento: a resposta vai fora')
    assert.deepEqual(estado.lotesEsperandoLinhas, [])
    estado.fecharPainelLote()
  }

  console.log('importacao-m279: título, só leitura, ordem, exemplo, painel do lote, o que saiu, sem lote, releitura e cada pulo; correções da revisão ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
