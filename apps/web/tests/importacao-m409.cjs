// Run from apps/web: node tests/importacao-m409.cjs
// M-409 (03/12/2026): a Importação no enquadramento da Tabela de Preços.
//  1. fonte e estilo: o título "Importação" em cima (PageHeader), um só; as abas sem símbolo e sem
//     contagem; a página sem recuo próprio; a barra (busca de 384px, prazo de 56px no centro, "+ Criar
//     lote" e a contagem da esquerda); linha de 34px, Descrição à esquerda com 8px, larguras de hoje como
//     mínimas; a rolagem por dentro (calc(100vh − 290px), a partir de 1024px, nunca menos que 240px) e o
//     painel do lote na mesma altura;
//  2. a página montada DE VERDADE no jsdom (API falsa): digitar uma Quant, trocar de campo e esperar:
//     grava, sem remontar a linha nem perder o que foi digitado; trocar de sub-aba ou ir à aba Lote antes
//     de gravar também grava; da Quant ao Valor e ao Custo do lote, a resposta de um não apaga o que se
//     digita no outro; a releitura de 60 s pula com gravação pendente ou cursor num campo; as leituras da
//     contagem (que cria as linhas novas, M-270) continuam.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

// O DOM antes do Vue: o runtime-dom pega o `document` quando carrega.
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement',
  'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'FocusEvent', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')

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
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem(), // M-473
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': lib('../utils/reposicao.ts'),
}
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const espera = (ms) => new Promise((r) => setTimeout(r, ms))
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await espera(0) } }

// ─── os componentes de verdade (a página e o PageHeader) ───────────────────────
function sfc(rel, id) {
  const filename = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], rel)
  const script = compileScript(descriptor, { id, inlineTemplate: false })
  const tpl = compileTemplate({
    source: descriptor.template.content, filename, id, compilerOptions: { isTS: true, bindingMetadata: script.bindings },
  })
  assert.deepEqual(tpl.errors, [], rel)
  const render = {}
  new Function('exports', 'require', transpile(tpl.code))(render, require)
  return { descriptor, codigo: transpile(script.content).replace(/import\.meta\.client/g, 'true'), render: render.render }
}
const PAGINA = sfc('../pages/importacao.vue', 'importacao')
const CABECALHO = sfc('../components/PageHeader.vue', 'cabecalho')
const TPL = semComentario(PAGINA.descriptor.template.content)
const SCRIPT = semComentario(PAGINA.descriptor.scriptSetup.content)

// ═══════════════════════════════════════════ 1. fonte e estilo
{
  // O título é o PageHeader (o da Tabela de Preços: 22px/600, 27,5px, −0,55px, 20px até as abas).
  assert.match(TPL, /^\s*<div ref="raiz" class="space-y-4 lg:-mb-\[3px\]">\s*<PageHeader title="Compras" \/>/, 'o título é o 1º da página, sem recuo próprio')
  assert.equal((TPL.match(/<PageHeader\b/g) || []).length, 1)
  assert.doesNotMatch(TPL + semComentario(ler('../components/ImportacaoLotes.vue')), /<h1\b/, 'nenhum outro título (nem o "Lote")')
  // Abas: duas fileiras, só com o nome.
  const fileiras = [...TPL.matchAll(/<div class="abas-padrao">[\s\S]*?<\/div>/g)].map((m) => m[0])
  assert.equal(fileiras.length, 2)
  for (const f of fileiras) assert.doesNotMatch(f, /<component|size-4|<[A-Z]|countByCategoria|totalLotes/, 'sem símbolo e sem contagem')
  assert.doesNotMatch(SCRIPT, /Briefcase|Smartphone|Package|\bZap\b/)
  // A chamada que cria as linhas novas (M-270) continua: ao abrir, na aba Lote e na releitura.
  assert.equal((SCRIPT.match(/\/api\/importacao\/categoria-counts/g) || []).length, 3)

  const css = (d, id) => {
    const r = compileStyle({ source: d.styles.map((s) => s.content).join('\n'), filename: `${id}.vue`, id: `data-v-${id}`, scoped: true })
    assert.deepEqual(r.errors, [])
    return r.code.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\s+/g, ' ')
  }
  const estilo = css(PAGINA.descriptor, 'x')
  assert.match(estilo, /\.estoque-grid > tbody > tr\[data-v-x\] \{ height: 34px; \}/)
  assert.match(estilo, /\.estoque-grid th\.col-descricao\[data-v-x\], \.estoque-grid td\.col-descricao\[data-v-x\] \{ padding-left: 8px; text-align: left; \}/)
  // Rola por dentro só a partir de 1024px de largura; o painel do lote abre na mesma altura.
  const alturas = /@media \(min-width: 1024px\) \{ \.grade-e-painel\[data-v-x\] \{ --altura-grade: max\(240px, calc\(100vh - 290px\)\); \} \.grade-e-painel\[data-v-x\] > :first-child \{ max-height: var\(--altura-grade\); \}/
  assert.match(estilo, alturas)
  assert.doesNotMatch(estilo.replace(alturas, ''), /\.grade-e-painel[^{]*\{[^}]*max-height/, 'em tela estreita, a página rola')
  assert.match(TPL, /<div class="grade-e-painel">\s*<div class="border-\[0\.75px\] rounded overflow-auto">/, 'uma moldura só, sem altura própria')
  const painel = parse(ler('../components/ImportacaoLotePainel.vue')).descriptor
  assert.match(css(painel, 'x'), /\.painel-lote\[data-v-x\] \{[^}]*max-height: var\(--altura-grade, calc\(100vh - 220px\)\);/)
  // As larguras de hoje são as mínimas e a sobra se reparte (todas com width e min-width); a tabela vai
  // até a direita.
  assert.match(estilo, /\.grid-table\[data-v-x\] \{ width: auto; min-width: 100%; \}/)
  assert.match(SCRIPT, /function larguraColuna\(px: number\): Record<string, string> \{\s*return \{ width: `\$\{px\}px`, minWidth: `\$\{px\}px` \}/)
  assert.doesNotMatch(TPL, /style="min-width/)
  assert.match(estilo, /\.texto-corte\[data-v-x\] \{[^}]*width: 0; min-width: 100%; \}/, 'o "…" na largura de verdade da coluna')
  // A chave das linhas não mudou (ninguém perde o que digita).
  assert.match(TPL, /<tr v-for="row in \w+" :key="row\.id" :data-produto="row\.id">/)
  assert.match(TPL, /<template v-for="lote in \w+" :key="`cell-\$\{row\.id\}-\$\{lote\.id\}`">/)
}

// ═══════════════════════════════════════════ 2. a página montada
const produto = (id, o = {}) => ({
  id, sku: `${id}.ci`, modelo_bling: id, custo_bling: '630.00', estoque_bling: 74, vendas_30d: 316, estoque_partes: null, cor: null,
  duimp: null, ncm: null, lote_quantidades: {}, lote_valores_usd: {}, lote_custos_manuais: {}, lote_target_skus: {}, lote_item_ids: {},
  valor_usd: null, frete_type: 'regular', codigo_estoque: `${id}.ci`, nome_estoque: `Celular ${id}`, china: null, produto_modelo: null,
  produto_modelo_fabricante: null, centro_custo: null, ...o,
})
const lote = (id, nome) => ({
  id, nome, categoria: 'celular', abertura: '2026-11-30', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0,
  prazo: null, is_aberto: true, taxa: 5.6, frete_pct: 0.18, adicional: 12,
})
const PRAZO = { celular: 30, eletro: 120, mala: 120 }

;(async () => {
  const servidor = { produtos: [produto('p1', { lote_quantidades: { ag299: 93 }, lote_valores_usd: { ag299: '90.00' }, lote_item_ids: { ag299: 'i1' } }), produto('p2'), produto('p3')], lotes: [lote('ag299', 'AG299'), { ...lote('ag300', 'ag300'), taxa: null, frete_pct: null }] }
  const chamadas = []
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    chamadas.push(`${metodo} ${url}${opts.body ? ` ${JSON.stringify(opts.body)}` : ''}`)
    const [rota, qs] = url.split('?')
    const cat = new URLSearchParams(qs).get('categoria')
    if (/^\/api\/importacao\/lotes\/[^/]+\/items$/.test(rota)) {
      const p = servidor.produtos.find((x) => x.id === opts.body.product_id)
      p.lote_quantidades[rota.split('/')[4]] = opts.body.quantidade
      return { item_id: `i-${p.id}`, quantidade: opts.body.quantidade }
    }
    if (rota.startsWith('/api/importacao/lote_item/') && metodo === 'PATCH') return {}
    assert.equal(metodo, 'GET', url)
    const copia = (x) => JSON.parse(JSON.stringify(x))
    if (rota === '/api/importacao/config') return { categoria: cat, tempo_reposicao: PRAZO[cat], tempo_estoque: 30 }
    if (rota === '/api/importacao/products') return copia(cat === 'celular' ? servidor.produtos : [])
    if (rota === '/api/importacao/lotes') return copia(cat === 'celular' ? servidor.lotes : [])
    if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
    if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
    if (rota === '/api/importacao/categoria-counts') return { celular: 68, eletro: 19, mala: 371 }
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 15 } }
    if (rota === '/api/importacao/cotacao/params') return { categoria: cat, taxa_cambio: 5.7, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
    if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
  const REKA = { PopoverRoot: passa, PopoverTrigger: passa, PopoverPortal: passa, PopoverContent: { render: () => null } }
  const icone = { render: () => Vue.h('i') }
  const requerer = (nome) => nome === 'lucide-vue-next' ? new Proxy({}, { get: () => icone }) : nome === 'reka-ui' ? REKA : LIBS[nome] || require(nome)
  const auto = {
    definePageMeta: () => {},
    useApi: () => ({ api, url: (u) => u }),
    useAuthStore: () => ({ isAdmin: true, user: { role: 'admin', permissions: {} } }),
    // M-803 (11/12/2026): sem ?cat= a tela abre no Gerente; aqui o assunto é o Celular (o link direto).
    useRoute: () => ({ query: { cat: 'celular' } }),
    useRouter: () => ({ replace: async () => {} }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    onBeforeUnmount: Vue.onBeforeUnmount,
  }
  const carregar = (f) => {
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', ...Object.keys(auto), f.codigo)(requerer, mod, mod.exports, ...Object.values(auto))
    return { ...mod.exports.default, render: f.render }
  }
  const C = carregar(PAGINA)
  let estado
  const Pagina = { ...C, async setup(p, ctx) { const s = await C.setup(p, ctx); estado = Vue.proxyRefs(s); return s } }
  const raiz = document.createElement('main')
  document.body.appendChild(raiz)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  app.component('PageHeader', carregar(CABECALHO))
  for (const n of ['CertificacoesPainel', 'ImportacaoCaixas', 'ImportacaoLotePainel']) app.component(n, { render: () => null })
  app.component('ImportacaoLotes', { emits: ['total'], render: () => Vue.h('div', { 'data-aba-lote': '' }) })
  // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês.
  for (const n of ['ImportacaoCotacao', 'ImportacaoSimulador']) app.component(n, { render: () => null })
  // M-803: o Gerente da Compras (a aba de cima); aqui só o dublê.
  app.component('GerenteArea', { props: ['area', 'aba'], emits: ['update:aba'], render: () => Vue.h('div', { 'data-gerente': '' }) })
  const avisos = []
  app.config.warnHandler = (m) => avisos.push(m)
  app.mount(raiz)
  await tick()
  assert.deepEqual(avisos, [], 'sem aviso do Vue')

  const fileira = (n) => [...raiz.querySelectorAll('.abas-padrao')[n].children]
  const aba = (n, nome) => fileira(n).find((b) => texto(b) === nome)
  const clicar = async (el) => { el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
  const quant = (prod, i = 0) => raiz.querySelectorAll(`tr[data-produto="${prod}"] .lote-quant-cell input`)[i]
  const digitar = async (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }
  const gravacoes = () => chamadas.filter((c) => !c.startsWith('GET '))
  const titulos = () => [...raiz.querySelectorAll('h1')].map(texto)

  // ── um título só, o 1º da página; as abas só com o nome; a barra na ordem, da esquerda ──
  assert.ok(chamadas.includes('GET /api/importacao/categoria-counts'), 'a contagem (que cria as linhas novas) continua lida')
  // M-517 (05/12/2026): "Importação" virou "Compras" no título e na sub-aba (mesmo lugar, mesma ordem).
  assert.equal(raiz.firstElementChild.firstElementChild.querySelector('h1')?.textContent, 'Compras')
  // M-803: o Gerente na frente; os departamentos e o Lote em A–Z.
  assert.deepEqual(fileira(0).map(texto), ['Gerente', 'Celular', 'Eletro', 'Lote', 'Mala'])
  // M-990 (16/12/2026): + o Simulador, o último.
  assert.deepEqual(fileira(1).map(texto), ['Compras', 'Resumo', 'Cotação', 'Certificações', 'Frete', 'Simulador'])
  assert.deepEqual(fileira(1).map((b) => b.classList.contains('aba-ativa')), [true, false, false, false, false, false], 'M-517: abre na sub-aba Compras')
  assert.equal(raiz.querySelectorAll('.abas-padrao :is(i, svg)').length, 0, 'sem símbolo')
  for (const sub of ['Resumo', 'Cotação', 'Certificações', 'Frete', 'Simulador', 'Compras']) {
    await clicar(aba(1, sub))
    assert.deepEqual(titulos(), ['Compras'], sub)
  }
  const barra = raiz.querySelector('[data-barra-importacao]')
  // M-668 (08/12/2026): o "Lotes" logo depois do Estoque.
  assert.equal(texto(barra), 'Estoque Lotes Layout Excel Reposiçãodias Criar lote 3 produtos · 2 lotes', 'na ordem, da esquerda')
  assert.ok(barra.firstElementChild.querySelector('input').classList.contains('text-sm'), 'letra 14px')
  const prazo = barra.querySelector('[data-prazo-reposicao] input')
  assert.deepEqual([prazo.value, prazo.classList.contains('w-14'), prazo.classList.contains('text-center')], ['30', true, true], '56px, no centro')
  // EXEMPLO: AG299: 93, 90,00, R$ 606,72.
  // M-520 (06/12/2026): sem os campos DUIMP e NCM na linha, o Valor é o do data-lote do AG299.
  assert.deepEqual([quant('p1').value, raiz.querySelector('tr[data-produto="p1"] input[data-lote="ag299"]').value], ['93', '90,00'])
  assert.match(texto(raiz.querySelector('tr[data-produto="p1"]')), /R\$ 606,72/)

  // ── digitar uma Quant, trocar de campo e esperar: grava; a linha e o campo são os mesmos ──
  const [campo, outro, linha] = [quant('p2'), quant('p3'), raiz.querySelector('tr[data-produto="p2"]')]
  await digitar(campo, '12')
  assert.equal(await estado.releituraAutomatica(), 'campo', 'com o cursor num campo, a releitura pula')
  outro.focus()
  outro.blur()
  assert.equal(await estado.releituraAutomatica(), 'gravando', 'antes de gravar, a releitura pula')
  await espera(600)
  await tick()
  assert.deepEqual(gravacoes(), ['PUT /api/importacao/lotes/ag299/items {"product_id":"p2","quantidade":12}'])
  assert.ok(quant('p2') === campo && raiz.querySelector('tr[data-produto="p2"]') === linha, 'nada foi remontado')
  assert.equal(campo.value, '12')
  assert.equal(await estado.releituraAutomatica(), 'relida')
  await tick()
  assert.ok(quant('p2') === campo && campo.value === '12', 'a releitura não troca a linha nem o valor')

  // ── trocar de sub-aba, ou ir à aba Lote, antes de gravar: grava igual, e o valor está lá na volta ──
  await digitar(quant('p3'), '55')
  await clicar(aba(1, 'Resumo'))
  await espera(600)
  assert.equal(gravacoes().at(-1), 'PUT /api/importacao/lotes/ag299/items {"product_id":"p3","quantidade":55}')
  await clicar(aba(1, 'Compras'))
  assert.equal(quant('p3').value, '55')
  await digitar(quant('p3', 1), '7')
  await clicar(aba(0, 'Lote'))
  assert.ok(raiz.querySelector('[data-aba-lote]'))
  assert.deepEqual(titulos(), ['Compras'], 'na aba Lote também')
  assert.equal(raiz.querySelectorAll('.abas-padrao').length, 1, 'sem sub-abas')
  await espera(600)
  assert.equal(gravacoes().at(-1), 'PUT /api/importacao/lotes/ag300/items {"product_id":"p3","quantidade":7}')
  await clicar(aba(0, 'Celular'))
  assert.equal(quant('p3', 1).value, '7')
  assert.equal(gravacoes().length, 3, 'uma gravação por Quant')

  // ── da Quant ao Valor e ao Custo do lote: a resposta do campo de antes chega no meio da digitação e não a apaga ──
  const ITENS = 'PUT /api/importacao/lotes/ag300/items'
  const [valor, custo] = raiz.querySelectorAll('tr[data-produto="p2"] input[data-lote="ag300"]')
  const sair = async (el) => { el.dispatchEvent(new window.Event('change', { bubbles: true })); await tick() }
  await digitar(quant('p2', 1), '5')
  valor.focus()
  valor.value = '123,'
  await espera(600)
  await tick()
  assert.deepEqual([gravacoes().at(-1), valor.value], [`${ITENS} {"product_id":"p2","quantidade":5}`, '123,'], 'a Quant gravou e o Valor pela metade ficou')
  valor.value = '123,45'
  await sair(valor)
  custo.focus()
  custo.value = '6'
  await espera(600)
  await tick()
  assert.deepEqual([gravacoes().at(-1), valor.value, custo.value], [`${ITENS} {"product_id":"p2","quantidade":5,"valor_usd":123.45}`, '123,45', '6'])
  custo.value = '1600'
  await sair(custo)
  assert.equal(custo.value, '1.600', 'Enter, com o cursor ainda no campo: no formato de sempre')
  await espera(600)
  assert.equal(gravacoes().at(-1), 'PATCH /api/importacao/lote_item/i-p2 {"custo_manual":1600}')
  custo.blur()

  // ── o prazo gravado de cada departamento ──
  for (const dep of ['Eletro', 'Mala', 'Celular']) {
    await clicar(aba(0, dep))
    assert.equal(raiz.querySelector('[data-prazo-reposicao] input').value, String(PRAZO[dep.toLowerCase()]), dep)
  }
  assert.deepEqual(avisos, [], 'sem aviso do Vue')
  app.unmount()
  console.log('importacao-m409: título, abas sem símbolo e sem contagem, barra, tabela, altura; digitar, trocar de campo (Quant, Valor, Custo), de sub-aba e de aba: grava ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
