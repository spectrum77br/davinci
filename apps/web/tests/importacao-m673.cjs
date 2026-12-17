// Run from apps/web: node tests/importacao-m673.cjs
// M-673 (09/12/2026) — Compras (Celular, Eletro e Mala): Descrição, Código e Cor iguais ao cadastro do
// Estoque › Produtos. O servidor manda `descricao` (o nome do cadastro), `codigo` (o código sem a tag de
// envio) e `cor_cadastro` (a Cor do cadastro) — apps/api/tests/test_compras_cadastro_m673.py — e a tabela
// mostra como vieram, sem o tituloLimpo. Aqui roda o <script setup> de verdade (API falsa) e renderiza a
// página (Vue SSR + jsdom):
//  - "a019.cd" / "Uranyx Tag UAT001" / sem cor na cópia, com descricao "Uranyx Tag", codigo "a019" e
//    cor_cadastro "Preto": a célula, a dica e o Excel da lista mostram "Uranyx Tag", "a019" e "Preto", sem
//    "UAT001"; o filtro Cor "Preto" do Layout acha a linha;
//  - a ordem A–Z é pela descricao; empate, a Cor e depois o Código (os da tela);
//  - sem os campos novos (ou null) a linha mostra o de antes (nome pelo tituloLimpo, código com a tag, a
//    cor da cópia) — só no campo que faltou; cor_cadastro "" mostra "—";
//  - a busca continua achando pelo nome antigo ("UAT001") e pelo código com a tag ("a019.cd");
//  - a dica do Estoque continua com o código com a tag; a dica_compras continua embaixo da Descrição.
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
  '~/lib/planilhaXlsx': lib('../lib/planilhaXlsx.ts'),
  '~/lib/importacaoFiltros': lib('../lib/importacaoFiltros.ts'),
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem(),
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}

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

const icone = { render: () => Vue.h('i') }
const VUE_DA_PAGINA = { ...Vue, onMounted: () => {} }
function requerer(nome) {
  if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
  if (nome === 'vue') return VUE_DA_PAGINA
  return LIBS[nome] || require(nome)
}
const AUTO = ['definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'useRouter', 'useToasts', 'onBeforeUnmount']
function componente(g) {
  const valores = {
    definePageMeta: () => {},
    useApi: () => ({ api: g.api, url: (u) => u }),
    useAuthStore: () => g.auth,
    useRoute: () => ({ query: { cat: g.cat } }),
    useRouter: () => ({ replace: async () => {} }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    onBeforeUnmount: () => {},
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...AUTO, codigo)(requerer, mod, mod.exports, ...AUTO.map((n) => valores[n]))
  return { ...mod.exports.default, render: render.render }
}

// ─── API falsa ───────────────────────────────────────────────────────────────────
const DICA = 'Compras desligado; fica até o lote fechar'
const produto = (id, o = {}) => ({
  id, sku: o.codigo_estoque || id, modelo_bling: `Produto ${id}`, categoria: 'celular', fornecedor: null, modelo_china: null,
  cor_china: null, fechamento: null, tsa: null, cor: null, custo_bling: '560.00', estoque_bling: 0, vendas_30d: 0,
  estoque_partes: null, duimp: null, ncm: null, nome_gerado: '', bling_sync_status: null, bling_sync_marked_at: null,
  bling_product_id: null, bling_sync_error: null, bling_sync_attempted_at: null, bling_sync_done_at: null,
  lote_quantidades: {}, valor_usd: null, valor_brl_realizado: null, frete_type: 'regular', lote_valores_usd: {},
  lote_custos_manuais: {}, lote_target_skus: {}, lote_item_ids: {}, codigo_estoque: null, nome_estoque: null,
  china: null, produto_modelo: null, produto_modelo_fabricante: null, centro_custo: null, dica_compras: null, ...o,
})
const lote = (id, nome, o = {}) => ({
  id, nome, abertura: '2026-11-01', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0,
  prazo: 113, is_aberto: true, transportadora: 'king', taxa: 5.6, frete_pct: 0.18, adicional: 12,
  bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0,
  di_numero: null, tem_simulacao_pdf: false, tem_di_pdf: false, di_pagamento: null, ...o,
})

function apiFalsa(cat, servidor, chamadas) {
  return async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    chamadas.push(`${metodo} ${url}`)
    const rota = url.split('?')[0]
    if (rota === '/api/importacao/config') return { categoria: cat, tempo_reposicao: 30, tempo_estoque: 30 }
    if (rota === '/api/importacao/products' && metodo === 'GET') return servidor.produtos.map((p) => JSON.parse(JSON.stringify(p)))
    if (rota === '/api/importacao/lotes' && metodo === 'GET') return servidor.lotes.map((l) => ({ ...l }))
    if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
    if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
    if (rota === '/api/importacao/categoria-counts') return { ...servidor.contagem }
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 7, previsto: '0', realizado: '0', saldo: '0', quantidade: 0 } }
    if (rota === '/api/importacao/cotacao/params') return { categoria: cat, taxa_cambio: 5.1, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
    if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
    throw new Error(`API não esperada: ${metodo} ${url}`)
  }
}
const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }

function app(C, setup) {
  const a = Vue.createSSRApp({ ...C, ...(setup ? { setup } : {}) })
  a.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
  // M-803 (11/12/2026): + o Gerente da Compras (a 1ª aba de cima), só o dublê.
  for (const nome of ['CertificacoesPainel', 'ImportacaoCaixas', 'ImportacaoLotePainel', 'ImportacaoLotes', 'GerenteArea', 'ImportacaoCotacao', 'ImportacaoSimulador']) {
    a.component(nome, { render: () => null })
  }
  return a
}
async function abrir({ cat, produtos, lotes }) {
  const chamadas = []
  const servidor = { produtos, lotes, contagem: { celular: 0, eletro: 0, mala: 0, [cat]: produtos.length } }
  const C = componente({ cat, auth: ADMIN, api: apiFalsa(cat, servidor, chamadas) })
  const caixa = { estado: null }
  const avisos = []
  const a = app(C, async (p, ctx) => {
    const s = await C.setup(p, ctx)
    caixa.estado = Vue.proxyRefs(s)
    return s
  })
  a.config.warnHandler = (msg) => avisos.push(msg)
  await renderToString(a)
  assert.deepEqual(avisos, [], `${cat}: render sem aviso do Vue`)
  assert.equal(caixa.estado.errorText, null, `${cat}: loadAll sem erro`)
  const desenhar = async () => new JSDOM(await renderToString(app(C, () => caixa.estado)), { pretendToBeVisual: true }).window.document
  return { estado: caixa.estado, servidor, chamadas, desenhar }
}

const texto = (el) => el.textContent.replace(/\s+/g, ' ').trim()
function linhas(doc) {
  const tabela = doc.querySelector('table.estoque-grid')
  assert.ok(tabela, 'grade da sub-aba Compras')
  const cab = [...tabela.querySelector('thead > tr').children].map(texto)
  const iCodigo = cab.indexOf('Código')
  assert.ok(iCodigo > 0, 'coluna Código')
  const porCodigo = {}
  for (const tr of tabela.querySelectorAll('tbody > tr')) porCodigo[texto(tr.children[iCodigo])] = tr
  return porCodigo
}
// As linhas da grade na ordem da tela: [{descricao, cor, codigo}] com o texto e a dica de cada célula.
function celulas(doc) {
  const tabela = doc.querySelector('table.estoque-grid')
  assert.ok(tabela, 'grade da sub-aba Compras')
  const cab = [...tabela.querySelector('thead > tr').children].map(texto)
  const de = (tr, nome) => {
    const td = tr.children[cab.indexOf(nome)]
    const alvo = nome === 'Descrição' ? td : td.querySelector('.texto-corte')
    return { texto: texto(td), dica: alvo.getAttribute('title') }
  }
  return [...tabela.querySelectorAll('tbody > tr')].map((tr) => ({
    tr, descricao: de(tr, 'Descrição'), cor: de(tr, 'Cor'), codigo: de(tr, 'Código'),
  }))
}
function excel(estado) {
  const [cab, ...corpo] = estado.linhasExcelLista()
  const i = (nome) => cab.indexOf(nome)
  return corpo.map((l) => [l[i('Descrição')], l[i('Cor')], l[i('Código')]])
}

;(async () => {
  const DICA_ESTOQUE = (codigo, n) => `Estoque: ${codigo} ${n}`

  // ══════════════════════════════ Celular: a célula, a dica, o Excel, o filtro Cor, a ordem e a busca
  {
    const ag299 = lote('ag299', 'AG299')
    const produtos = [
      // O caso do pedido: o nome antigo e o código com a tag ficam só por dentro.
      produto('a019', {
        sku: 'a019.cd', codigo_estoque: 'a019.cd', nome_estoque: 'Uranyx Tag UAT001', cor: null, estoque_bling: 7,
        descricao: 'Uranyx Tag', codigo: 'a019', cor_cadastro: 'Preto',
      }),
      // Empate na descricao: decide a Cor e, com a mesma Cor, o Código — os do cadastro, não os da cópia.
      produto('w3', { codigo_estoque: 'dg300.pi', nome_estoque: 'Zeta antigo', cor: 'Azul', descricao: 'Uranyx WP60 4G 24.512', codigo: 'dg300', cor_cadastro: 'Verde' }),
      produto('w1', { codigo_estoque: 'dg112.pi', nome_estoque: 'Uranyx WP60 4G 24.512 - Preto (DT - X1)', cor: 'Verde', descricao: 'Uranyx WP60 4G 24.512', codigo: 'dg112', cor_cadastro: 'Azul' }),
      produto('w2', { codigo_estoque: 'dg020.sp', nome_estoque: 'Alfa antigo', cor: 'Azul', descricao: 'Uranyx WP60 4G 24.512', codigo: 'dg020', cor_cadastro: 'Verde' }),
      // Cadastro sem cor (""): "—", mesmo com cor na cópia; Compras desligado no lote aberto: a dica embaixo.
      produto('sc', {
        codigo_estoque: 'dg400.ci', nome_estoque: 'Uranyx Mini 4.64 - Rosa', cor: 'Rosa', lote_quantidades: { ag299: 3 },
        descricao: 'Uranyx Mini 4.64', codigo: 'dg400', cor_cadastro: '', dica_compras: DICA,
      }),
      // Sem os campos novos: tudo como antes (o tituloLimpo tira a cor do nome; o código com a tag).
      produto('v1', { codigo_estoque: 'dg500.ci', nome_estoque: 'Uranyx A17 Pro Max 12.128 - Laranja', cor: 'Laranja' }),
      // null no servidor (não leu): só o campo que faltou fica como antes.
      produto('v2', {
        codigo_estoque: 'dg600.pi', nome_estoque: 'Uranyx B9 8.256 - Cinza', cor: 'Cinza',
        descricao: null, codigo: 'dg600', cor_cadastro: null,
      }),
      produto('v3', {
        codigo_estoque: 'dg700.pi', nome_estoque: 'Nome antigo do C1', cor: null,
        descricao: 'Uranyx C1', codigo: null, cor_cadastro: 'Branco',
      }),
    ]
    const { estado, chamadas, desenhar } = await abrir({ cat: 'celular', produtos, lotes: [ag299] })
    let doc = await desenhar()
    let grade = celulas(doc)

    // A ordem A–Z pela descricao (a de antes, na linha sem ela); empate: a Cor e depois o Código.
    assert.deepEqual(grade.map((l) => [l.descricao.texto, l.cor.texto, l.codigo.texto]), [
      ['Uranyx A17 Pro Max 12.128', 'Laranja', 'dg500.ci'],
      ['Uranyx B9 8.256', 'Cinza', 'dg600'],
      ['Uranyx C1', 'Branco', 'dg700.pi'],
      ['Uranyx Mini 4.64', '—', 'dg400'],
      ['Uranyx Tag', 'Preto', 'a019'],
      ['Uranyx WP60 4G 24.512', 'Azul', 'dg112'],
      ['Uranyx WP60 4G 24.512', 'Verde', 'dg020'],
      ['Uranyx WP60 4G 24.512', 'Verde', 'dg300'],
    ])

    // A dica de cada célula é o texto dela; o nome antigo saiu da tela.
    const a019 = grade.find((l) => l.codigo.texto === 'a019')
    assert.deepEqual([a019.descricao.dica, a019.cor.dica, a019.codigo.dica], ['Uranyx Tag', 'Preto', 'a019'])
    const tabela = doc.querySelector('table.estoque-grid')
    assert.doesNotMatch(tabela.outerHTML, /UAT001/, 'o nome antigo não aparece na tabela (nem em dica)')
    assert.doesNotMatch(tabela.outerHTML, /Zeta antigo|Alfa antigo|Nome antigo do C1|DT - X1/)
    // Por dentro o código continua com a tag: a dica do Estoque diz a019.cd.
    const iEstoque = [...tabela.querySelector('thead > tr').children].map(texto).indexOf('Estoque')
    assert.equal(a019.tr.children[iEstoque].getAttribute('title'), DICA_ESTOQUE('a019.cd', 7))
    // Sem cor no cadastro: "—" e sem dica; a dica_compras continua embaixo do texto da célula, com o ícone.
    const sc = grade.find((l) => l.codigo.texto === 'dg400')
    assert.deepEqual([sc.cor.texto, sc.cor.dica], ['—', null])
    assert.equal(sc.descricao.dica, `Uranyx Mini 4.64\n${DICA}`)
    assert.ok(sc.tr.children[0].querySelector('[data-dica-compras]'), 'o ícone da dica_compras fica')
    // Sem a descricao (ausente ou null): a dica de antes (o nome inteiro).
    assert.equal(grade[0].descricao.dica, 'Uranyx A17 Pro Max 12.128 - Laranja')
    assert.equal(grade[1].descricao.dica, 'Uranyx B9 8.256 - Cinza')
    assert.deepEqual([grade[1].codigo.dica, grade[1].cor.dica], ['dg600', 'Cinza'])
    assert.deepEqual([grade[2].descricao.dica, grade[2].codigo.dica], ['Uranyx C1', 'dg700.pi'])

    // O Excel "A lista como está na tela": os mesmos três textos, na mesma ordem.
    assert.deepEqual(excel(estado), grade.map((l) => [l.descricao.texto, l.cor.texto === '—' ? '' : l.cor.texto, l.codigo.texto]))
    assert.ok(!JSON.stringify(estado.linhasExcelLista()).includes('UAT001'), 'Excel sem o nome antigo')

    // O filtro Cor do Layout: as opções são as Cores da tela e cada linha é conferida por ela.
    assert.deepEqual(estado.opcoesDoFiltro('cor').map((o) => o.valor), ['Azul', 'Branco', 'Cinza', 'Laranja', 'Preto', 'Verde', ''])
    const soCor = (...cores) => estado.definirDesmarcadas('cor', estado.opcoesDoFiltro('cor').map((o) => o.valor).filter((v) => !cores.includes(v)))
    soCor('Preto')
    assert.deepEqual(estado.filteredProducts.map((p) => p.id), ['a019'], 'Preto acha o a019 (sem cor na cópia)')
    soCor('Azul')
    assert.deepEqual(estado.filteredProducts.map((p) => p.id), ['w1'], 'Azul: só o do cadastro (w3 e w2 são Azul só na cópia)')
    soCor('')
    assert.deepEqual(estado.filteredProducts.map((p) => p.id), ['sc'], '(em branco): o cadastro sem cor')
    estado.definirDesmarcadas('cor', [])

    // A busca: pela Descrição e o Código da tela e também pelo nome antigo e pelo código com a tag.
    const acha = (q) => { estado.search = q; return estado.filteredProducts.map((p) => p.id) }
    assert.deepEqual(acha('UAT001'), ['a019'])
    assert.deepEqual(acha('a019.cd'), ['a019'])
    assert.deepEqual(acha('a019'), ['a019'])
    assert.deepEqual(acha('uranyx tag'), ['a019'])
    assert.deepEqual(acha('zeta antigo'), ['w3'])
    estado.search = ''

    // Com a Cor escondida no Layout, a Descrição do cadastro não muda (a de antes volta a levar a cor).
    estado.mostrarColuna('cor', false)
    assert.equal(estado.mostraColuna('cor'), false)
    doc = await desenhar()
    const textos = celulas0(doc)
    assert.ok(textos.includes('Uranyx Tag') && textos.includes('Uranyx WP60 4G 24.512'))
    assert.ok(textos.includes('Uranyx A17 Pro Max 12.128 - Laranja'), 'sem a descricao: a regra de antes')
    estado.mostrarColuna('cor', true)
    assert.deepEqual(chamadas.filter((c) => !c.startsWith('GET ')), [], 'a tela não grava nada')
  }

  // ══════════════════════════════ Mala e Eletro: o código sem tag fica igual
  for (const [cat, sku, antigo, descricao] of [
    ['mala', 'b007.8', 'Frasqueira ABS 8 (DT - DTLG014 - DT17)', 'Frasqueira ABS 8'],
    ['eletro', 'uaf002m1.110', 'Airfryer Barbecue 110V UAF002', 'airfryer barbecue'],
  ]) {
    const produtos = [
      produto(`${cat}-a`, { categoria: cat, sku, codigo_estoque: sku, nome_estoque: antigo, descricao, codigo: sku, cor_cadastro: '' }),
    ]
    const { estado, desenhar } = await abrir({ cat, produtos, lotes: [] })
    const [linha] = celulas(await desenhar())
    assert.deepEqual([linha.descricao.texto, linha.descricao.dica, linha.codigo.texto, linha.cor.texto], [descricao, descricao, sku, '—'], cat)
    assert.deepEqual(excel(estado), [[descricao, '', sku]], `${cat}: Excel da lista`)
  }

  console.log('importacao-m673: ok')
})().catch((e) => { console.error(e); process.exit(1) })

// A 1ª coluna (Descrição) de cada linha, em texto.
function celulas0(doc) {
  return [...doc.querySelectorAll('table.estoque-grid tbody > tr')].map((tr) => texto(tr.children[0]))
}
