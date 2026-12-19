// node tests/conciliacao-nome-conta-m760.cjs — M-760 (11/12/2026): na Conciliação, o nome da
// conta que APARECE vem de Cadastros › Contas (o `nome` de GET /api/conciliacao/lojas), sem o
// "(plataforma)": "Atlas (shopee)" vira "jlas". O que estas travas protegem:
//  - menu Conta (Pedidos e Extrato), janela "Enviar transações", título "jlas · 211 pedidos",
//    "conta jlas" no topo, coluna Conta da lista e o "Conta" do Raio-X mostram o nome de Contas;
//  - a chave da loja NÃO muda: o valor do menu, o ?loja= do endereço, o ?loja= da leitura e o link
//    antigo (?loja=Atlas (shopee)) continuam com a `conta` de hoje;
//  - servidor antigo (sem `nome`) ou loja que não casou: o nome de hoje; pedido de loja que não está
//    na lista: a conta gravada no pedido.
// Vue SSR com a API falsa (o molde de conciliacao-gerente-m723.cjs). Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  const compiled = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true } })
  assert.deepEqual(compiled.errors, [], `${rel}: template compila`)
  const script = compileScript(descriptor, { id: path.basename(rel) })
  return { descriptor, fonte, filename, render: compiled.code, bindings: script.bindings }
}
const modulo = (rel) => {
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.join(__dirname, rel), 'utf8')))(require, mod, mod.exports)
  return mod.exports
}
const LIB = modulo('../lib/conciliacao.ts')
const DATA = modulo('../lib/date.ts')
const GERENTES = modulo('../lib/gerentes.ts')
// M-764/M-765: a lista de plataformas da tela (o composable de verdade; fora do Nuxt fica a reserva)
const PLAT = modulo('../composables/usePlataformas.ts')

const icone = (nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) })
function renderDe(sfcx) {
  const compilado = {}
  new Function('exports', 'require', transpile(sfcx.render))(compilado, require)
  return compilado.render
}
function nomesDoSetup(sfcx) {
  return Object.keys(sfcx.bindings).filter((n) => new RegExp(`^(?:const|let|function|async function) ${n}\\b`, 'm').test(sfcx.descriptor.scriptSetup.content))
}
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
function setupDe(sfcx, params) {
  const src = sfcx.descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
  const nomes = Object.keys(params)
  return new AsyncFunction(...nomes, transpile(src, ts.ModuleKind.ESNext) + `\nreturn { ${nomesDoSetup(sfcx).join(', ')} }`)(...nomes.map((n) => params[n]))
}
const semComentarios = (h) => h.replace(/<!--[\s\S]*?-->/g, '')
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&').replace(/[\s ]+/g, ' ').trim()
const esperar = () => new Promise((r) => setTimeout(r, 0))
const assentar = async () => { for (let i = 0; i < 4; i++) await esperar() }

async function html(sfcx, estado) {
  const app = Vue.createSSRApp({ setup: () => estado, render: renderDe(sfcx) })
  app.config.warnHandler = () => {}
  for (const nome of new Set([...sfcx.descriptor.template.content.matchAll(/<([A-Z][A-Za-z0-9]*)/g)].map((m) => m[1]))) {
    if (nome !== 'ConciliacaoExtrato') app.component(nome, icone(nome))
  }
  // M-1122: o menu Conta do Extrato está no slot "filtros" do ConciliacaoExtrato; o dublê o desenha
  app.component('ConciliacaoExtrato', { name: 'ConciliacaoExtrato', setup: (_, { slots }) => () => Vue.h('i', { 'data-icone': 'ConciliacaoExtrato' }, slots.filtros ? slots.filtros() : []) })
  return semComentarios(await renderToString(app))
}

const paginaSfc = sfc('../pages/conciliacao.vue')
const LOJA = (conta, extra = {}) => ({ conta, integration_id: `int-${conta}`, platform: 'shopee', inicio: '2026-10-24', ultimo_extrato_em: null, ultimo_fatura_em: null, ultimo_recalculo_em: null, ultimo_erro: null, modo_extrato: 'api', ...extra })
const LOJAS = [
  LOJA('Atlas (shopee)', { nome: 'jlas' }),
  LOJA('Minas', { nome: 'Minas' }),
  // servidor antigo, sem `nome`: o nome de hoje
  LOJA('vortan'),
  LOJA('kfa (amazon)', { nome: 'kfa', platform: 'amazon', modo_extrato: 'upload' }),
]
const PEDIDO = (extra = {}) => ({
  id: 'id-1', integration_id: 'int-Atlas (shopee)', pedido_bling: '300001', numeroloja: '2511AAA', pack_id: null, conta: 'Atlas (shopee)', data_pedido: '2026-11-10T15:00:00Z', situacao_bling: 'Atendido',
  bling_total: 100, venda_valor: 100, venda_tarifa: 12, venda_frete: 10, venda_cupom: 0, venda_afiliados: 0, venda_frete_pago: null, venda_estorno: 0, venda_liquido: 78, venda_extras: 0,
  venda_status: null, previsao_liberacao: null, fatura_tarifa: null, fatura_parcelamento: null, fatura_frete: null, fatura_bonificacao: null, liberado_em: '2026-11-12T10:00:00Z',
  liberado_valor: 78, saidas_depois: 0, recebido: 78, custo: 40, custo_regra: 'cheio', custo_zerado_por: null, custo_zerado_em: null, custo_zerado_motivo: null,
  reembolso: 0, imposto: null, rateio: null, sobrou: 38, margem: 0.38, dif_bling_venda: 0, dif_previsto_recebido: 0, situacao: 'bateu', situacao_label: 'Bateu', motivo: null,
  etapa: 'conciliado', etapa_label: 'conciliado', etapa_em: null, etapa_por: null, etapa_motivo: null, conferido: false, conferido_por: null, conferido_em: null, observacao: null, ...extra,
})
const ITENS = [
  PEDIDO(),
  // loja sem `nome` (servidor antigo): a conta de hoje
  PEDIDO({ id: 'id-2', pedido_bling: '300002', integration_id: 'int-vortan', conta: 'vortan' }),
  // loja que não está na lista: a conta gravada no pedido
  PEDIDO({ id: 'id-3', pedido_bling: '300003', integration_id: 'int-sumiu', conta: 'Loja Antiga' }),
]
const RESUMO = { pedidos: 211, vendido: 0, tarifas_frete: 0, previsto: 0, recebido: 0, diferenca: 0, custo: 0, reembolso: 0, sobrou: 0, margem: null, liberados: 0, rateio: 0, com_rateio: 0, por_situacao: {}, por_etapa: {} }
const RAIOX = (pedido) => ({ pedido, versoes: { bling: {}, venda: {}, fatura: {}, extrato: {} }, comparativo: { linhas: [], real_rotulo: 'extrato', rodape: null, comparar: false, nota: null, frete_liquido_loja: null }, movimentos: [], frete_pago: [], troca: null, rateios: [] })

async function montar({ query = {}, lojas = LOJAS } = {}) {
  const chamadas = []
  const enderecos = []
  const estado = await setupDe(paginaSfc, {
    ...LIB,
    isoDateBrt: DATA.isoDateBrt,
    podeVerGerente: GERENTES.podeVerGerente, usePlataformas: PLAT.usePlataformas,
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {},
    definePageMeta: () => {},
    useApi: () => ({
      api: async (url, opts) => {
        chamadas.push({ url, query: opts && opts.query ? structuredClone(opts.query) : undefined })
        if (url === '/api/conciliacao/lojas') return structuredClone({ lojas })
        if (url === '/api/conciliacao/pedidos') return structuredClone({ itens: ITENS, total: ITENS.length, resumo: RESUMO })
        if (url.startsWith('/api/conciliacao/pedidos/')) return structuredClone(RAIOX(ITENS.find((p) => url.endsWith(p.pedido_bling))))
        throw new Error(`rota inesperada: ${url}`)
      },
    }),
    useCan: () => Vue.ref(true),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    useAuthStore: () => ({ user: { role: 'admin', permissions: {} } }),
    useRouter: () => ({ replace: async (r) => { enderecos.push(r.query) }, resolve: () => ({ href: '' }) }),
    useRoute: () => ({ query }),
    confirm: () => true,
  })
  await assentar()
  return { estado, chamadas, enderecos, html: () => html(paginaSfc, { ...LIB, ...estado }) }
}
const opcoes = (h, rotulo) => {
  const bloco = h.split(`<span class="font-semibold text-muted-foreground">${rotulo}</span>`)[1] || ''
  const sel = bloco.split('</select>')[0]
  return [...sel.matchAll(/<option value="([^"]*)"[^>]*>([^<]*)<\/option>/g)].map((m) => [m[1].replace(/&amp;/g, '&'), m[2]])
}

;(async () => {
  // ---------- Pedidos: menu, título, topo e coluna com o nome de Contas; a chave fica
  {
    const m = await montar({ query: { visao: 'pedidos', tab: 'shopee', loja: 'Atlas (shopee)' } })
    assert.equal(m.estado.loja.value, 'Atlas (shopee)', 'o link antigo abre a loja (a chave é a conta de hoje)')
    const h = await m.html()
    assert.deepEqual(opcoes(h, 'Conta'), [
      ['todas', 'Todas as contas'],
      ['Atlas (shopee)', 'jlas'],
      ['Minas', 'Minas'],
      ['vortan', 'vortan'],
    ], 'menu Conta: o valor é a chave; o texto, o nome de Contas (o de hoje se o servidor não mandou)')
    const t = texto(h)
    assert.match(t, /conta jlas /, '"conta X" no topo')
    assert.match(t, /jlas · 211 pedidos/, 'o título da conta')
    assert.doesNotMatch(t, /Atlas \(shopee\)/, 'o nome antigo não aparece em lugar nenhum')
    const linhas = [...h.matchAll(/<td class="whitespace-nowrap px-1 py-1">([^<]*)<\/td>/g)].map((x) => x[1])
    assert.deepEqual(linhas.filter((x) => ['jlas', 'vortan', 'Loja Antiga', 'Atlas (shopee)'].includes(x)), ['jlas', 'vortan', 'Loja Antiga'], 'coluna Conta')
    // a leitura e o endereço continuam com a chave
    const leitura = m.chamadas.filter((c) => c.url === '/api/conciliacao/pedidos').at(-1)
    assert.equal(leitura.query.loja, 'Atlas (shopee)', '?loja= da leitura = a chave')
    const comLoja = m.enderecos.filter((e) => e.loja)
    assert.ok(comLoja.length && comLoja.every((e) => e.loja === 'Atlas (shopee)'), '?loja= do endereço = a chave')
    assert.equal(m.enderecos.at(-1).loja, 'Atlas (shopee)')
    console.log('PASS Pedidos: menu, título, topo e coluna com o nome de Contas; a chave fica')
  }

  // ---------- trocar de conta pelo menu: o endereço leva a chave, a tela mostra o nome
  {
    const m = await montar({ query: { visao: 'pedidos', tab: 'shopee', loja: 'Minas' } })
    m.estado.loja.value = 'Atlas (shopee)'
    await assentar()
    assert.equal(m.enderecos.at(-1).loja, 'Atlas (shopee)')
    assert.equal(m.estado.lojaRotulo.value, 'jlas')
    m.estado.loja.value = m.estado.TODAS
    await assentar()
    assert.equal(m.estado.lojaRotulo.value, 'todas as contas (3)', '"todas" como antes')
    console.log('PASS menu Conta: endereço com a chave, rótulo com o nome')
  }

  // ---------- Extrato: o menu Conta (M-1122: na barra de filtros do Extrato, não mais no cabeçalho)
  {
    const m = await montar({ query: { visao: 'extrato', tab: 'shopee', loja: 'Atlas (shopee)', dia: '2026-12-10' } })
    const h = await m.html()
    assert.deepEqual(opcoes(h, 'Conta'), [['Atlas (shopee)', 'jlas'], ['Minas', 'Minas'], ['vortan', 'vortan']])
    console.log('PASS Extrato: menu Conta com o nome de Contas')
  }

  // ---------- Raio-X: "Conta jlas"
  {
    const m = await montar({ query: { visao: 'pedidos', tab: 'shopee', loja: 'Atlas (shopee)' } })
    await m.estado.abrir(m.estado.itens.value[0])
    await assentar()
    assert.match(texto(await m.html()), /Conta jlas · vendido/)
    await m.estado.abrir(m.estado.itens.value[2])
    await assentar()
    assert.match(texto(await m.html()), /Conta Loja Antiga · vendido/, 'pedido de loja fora da lista: a conta gravada')
    console.log('PASS Raio-X: Conta com o nome de Contas')
  }

  // ---------- Amazon: a janela "Enviar transações" com o nome de Contas e a chave no valor
  {
    const m = await montar({ query: { visao: 'pedidos', tab: 'amazon', loja: 'kfa (amazon)' } })
    m.estado.abrirUpload()
    await assentar()
    const h = await m.html()
    assert.match(h, /<option value="kfa \(amazon\)"[^>]*>kfa<\/option>/)
    assert.equal(m.estado.upload.value.loja, 'kfa (amazon)', 'o envio continua pela chave')
    console.log('PASS Enviar transações: nome de Contas, chave no valor')
  }

  // ---------- o template: só a exibição usa o nome; a chave fica em :value e nos links
  {
    const tpl = paginaSfc.descriptor.template.content
    assert.equal((tpl.match(/:value="l\.conta">\{\{ l\.nome \|\| l\.conta \}\}<\/option>/g) || []).length, 3, 'os três menus de conta')
    assert.match(tpl, /conta <b>\{\{ nomeDaConta\(loja\) \}\}<\/b>/)
    assert.match(tpl, /<td class="whitespace-nowrap px-1 py-1">\{\{ nomeDoPedido\(p\) \}\}<\/td>/)
    assert.match(tpl, /Conta <b>\{\{ nomeDoPedido\(raiox\.pedido\) \}\}<\/b>/)
    assert.doesNotMatch(tpl, /\{\{ l\.conta \}\}|\{\{ p\.conta \}\}|\{\{ raiox\.pedido\.conta \}\}/, 'nenhum lugar mostra a chave crua')
    console.log('PASS template: nome só na exibição')
  }
  console.log('conciliacao-nome-conta-m760: ok')
})().catch((e) => { console.error(e); process.exit(1) })
