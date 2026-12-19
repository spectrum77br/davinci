// node tests/conciliacao-filtro-plataforma-m1122.cjs — M-1122 (19/12/2026, Prévia 196, parte 1 de 4):
// na Conciliação, a plataforma passa a ser escolhida também por um filtro "Plataforma", antes do
// "Conta", no Extrato do dia e nos Pedidos. O que estas travas protegem:
//  - o menu lista as plataformas com loja em A–Z pelo nome (Amazon, ML, Shopee, Temu, TikTok), é o
//    <select v-model="tab"> (a mesma chave das abas, do ?tab= e do watch(tab)) e vem antes do Conta;
//  - a ordem das abas (marketplacesVisiveis, a do cadastro) NÃO muda e continua decidindo a
//    plataforma escolhida ao abrir (ML);
//  - no Extrato do dia, Plataforma e Conta ficam na barra de filtros do ConciliacaoExtrato (slot
//    "filtros"), o Conta sai do canto do título e continua sem "Todas as contas"; trocar a
//    plataforma troca as contas e nunca deixa "todas";
//  - "conta X" e "todas as contas" no título só nos Pedidos;
//  - Margem, Resumo e Gerente não ganham o filtro.
// Vue SSR com a API falsa (o molde de conciliacao-nome-conta-m760.cjs). Só dados FALSOS.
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
// o composable de verdade (fora do navegador fica a reserva, que é o cadastro de hoje)
const PLAT = modulo('../composables/usePlataformas.ts')
const RESERVA = PLAT.PLATAFORMAS_RESERVA.map((p) => ({ ...p }))
const voltarAoCadastro = () => assert.ok(PLAT.aplicarPlataformas(RESERVA))
const comCadastro = (troca) => RESERVA.map((p) => ({ ...p, ...(troca[p.codigo] || {}) }))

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

const paginaSfc = sfc('../pages/conciliacao.vue')
async function html(estado) {
  const app = Vue.createSSRApp({ setup: () => estado, render: renderDe(paginaSfc) })
  app.config.warnHandler = () => {}
  for (const nome of new Set([...paginaSfc.descriptor.template.content.matchAll(/<([A-Z][A-Za-z0-9]*)/g)].map((m) => m[1]))) {
    if (nome !== 'ConciliacaoExtrato') app.component(nome, icone(nome))
  }
  // o dublê do Extrato desenha o slot "filtros" dentro de uma marca própria
  app.component('ConciliacaoExtrato', { name: 'ConciliacaoExtrato', setup: (_, { slots }) => () => Vue.h('i', { 'data-icone': 'ConciliacaoExtrato' }, [Vue.h('b', { 'data-barra': 'extrato' }, slots.filtros ? slots.filtros() : [])]) })
  return semComentarios(await renderToString(app))
}

const LOJA = (conta, platform, extra = {}) => ({ conta, nome: conta, integration_id: `int-${conta}`, platform, inicio: '2026-10-24', ultimo_extrato_em: null, ultimo_fatura_em: null, ultimo_recalculo_em: null, ultimo_erro: null, modo_extrato: 'api', ...extra })
// de propósito fora da ordem: a ordem do menu é A–Z pelo nome; a das abas, a do cadastro
const LOJAS = [
  LOJA('tk1', 'tiktok'),
  LOJA('sp1', 'shopee'),
  LOJA('sp2', 'shopee'),
  LOJA('am1', 'amazon'),
  LOJA('ml1', 'ml'),
  LOJA('ml2', 'ml'),
  LOJA('tm1', 'temu'),
]
const RESUMO = { pedidos: 0, vendido: 0, tarifas_frete: 0, previsto: 0, recebido: 0, diferenca: 0, custo: 0, reembolso: 0, sobrou: 0, margem: null, liberados: 0, rateio: 0, com_rateio: 0, por_situacao: {}, por_etapa: {} }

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
        if (url === '/api/conciliacao/pedidos') return structuredClone({ itens: [], total: 0, resumo: RESUMO })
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
  return { estado, chamadas, enderecos, html: () => html({ ...LIB, ...estado }) }
}

// o bloco <div ...> que começa em `marca`, até o </div> que o fecha
function bloco(h, marca) {
  const ini = h.indexOf(marca)
  if (ini < 0) return ''
  const re = /<div\b|<\/div>/g
  re.lastIndex = ini
  let nivel = 0
  for (let m; (m = re.exec(h));) {
    nivel += m[0] === '</div>' ? -1 : 1
    if (nivel === 0) return h.slice(ini, m.index + 6)
  }
  return h.slice(ini)
}
const CABECALHO = '<div class="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-card px-3 py-2">'
const cabecalho = (h) => bloco(h, CABECALHO)
// a barra de filtros dos Pedidos (a 1ª depois do cabeçalho) e a do Extrato (o slot no dublê)
const barraPedidos = (h) => bloco(h.slice(h.indexOf(CABECALHO) + cabecalho(h).length), '<div class="flex flex-wrap items-center gap-2 text-xs">')
const barraExtrato = (h) => (h.split('<b data-barra="extrato">')[1] || '').split('</b>')[0]
const rotulos = (h) => [...h.matchAll(/<span class="font-semibold text-muted-foreground">([^<]*)<\/span>/g)].map((m) => m[1])
const opcoes = (h, rotulo) => {
  const blocoR = h.split(`<span class="font-semibold text-muted-foreground">${rotulo}</span>`)[1] || ''
  const sel = blocoR.split('</select>')[0]
  return [...sel.matchAll(/<option value="([^"]*)"[^>]*>([^<]*)<\/option>/g)].map((m) => [m[1], m[2]])
}
const A_Z = [['amazon', 'Amazon'], ['ml', 'ML'], ['shopee', 'Shopee'], ['temu', 'Temu'], ['tiktok', 'TikTok']]
const ORDEM_DO_CADASTRO = ['ml', 'shopee', 'amazon', 'temu', 'tiktok']

;(async () => {
  voltarAoCadastro()

  // ---------- 1. Pedidos: Plataforma (A–Z) antes de Conta; abre na ML; as abas ficam na ordem do cadastro
  {
    const m = await montar({ query: { visao: 'pedidos' } })
    assert.equal(m.estado.tab.value, 'ml', 'ao abrir, a mesma plataforma de hoje (ML)')
    assert.equal(m.estado.loja.value, 'ml1')
    assert.deepEqual(m.estado.marketplacesVisiveis.value.map((p) => p.key), ORDEM_DO_CADASTRO, 'as abas não mudam de ordem')
    assert.deepEqual(m.estado.plataformasDoFiltro.value.map((p) => [p.key, p.label]), A_Z, 'o menu em A–Z pelo nome')
    const h = await m.html()
    const barra = barraPedidos(h)
    assert.ok(barra, 'a barra de filtros dos Pedidos')
    assert.deepEqual(rotulos(barra).slice(0, 2), ['Plataforma', 'Conta'], 'Plataforma é o 1º filtro, logo antes de Conta')
    assert.deepEqual(opcoes(barra, 'Plataforma'), A_Z, 'Amazon, ML, Shopee, Temu, TikTok, nesta ordem')
    assert.deepEqual(opcoes(barra, 'Conta').map(([v]) => v), ['todas', 'ml1', 'ml2'], 'o Conta dos Pedidos segue com "Todas as contas"')
    assert.doesNotMatch(rotulos(cabecalho(h)).join('|'), /Plataforma|Conta/, 'nada de menu no título')
    assert.match(texto(cabecalho(h)), /conta ml1/, '"conta X" no título dos Pedidos')
    console.log('PASS Pedidos: Plataforma A–Z antes de Conta; abre na ML; abas na ordem do cadastro')
  }

  // ---------- 2. Pedidos: trocar a plataforma pelo menu escolhe a conta (o watch(tab) de sempre)
  {
    const m = await montar({ query: { visao: 'pedidos' } })
    m.estado.tab.value = 'shopee' // o que o <select v-model="tab"> faz
    await assentar()
    assert.equal(m.estado.loja.value, 'sp1', 'a 1ª conta da plataforma')
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/pedidos').at(-1).query.loja, 'sp1', 'e os pedidos dela')
    assert.equal(m.enderecos.at(-1).tab, 'shopee', '?tab= acompanha')
    assert.deepEqual(opcoes(barraPedidos(await m.html()), 'Conta').map(([v]) => v), ['todas', 'sp1', 'sp2'])
    // "todas as contas" continua valendo ao trocar de plataforma nos Pedidos (regra de hoje)
    m.estado.loja.value = m.estado.TODAS
    await assentar()
    assert.match(texto(cabecalho(await m.html())), /todas as contas \(2\)/, '"todas as contas" no título dos Pedidos')
    m.estado.tab.value = 'ml'
    await assentar()
    assert.equal(m.estado.loja.value, m.estado.TODAS)
    assert.match(texto(cabecalho(await m.html())), /todas as contas \(2\)/)
    console.log('PASS Pedidos: trocar a plataforma troca as contas; "todas as contas" no título')
  }

  // ---------- 3. Extrato do dia: Plataforma e Conta na barra de filtros (slot), nada no título
  {
    const m = await montar({ query: { visao: 'extrato', tab: 'shopee', loja: 'sp2', dia: '2026-12-10' } })
    assert.equal(m.estado.tab.value, 'shopee')
    assert.equal(m.estado.loja.value, 'sp2', 'o link do Vigia abre a conta')
    const h = await m.html()
    const barra = barraExtrato(h)
    assert.deepEqual(rotulos(barra), ['Plataforma', 'Conta'], 'Plataforma e Conta, nesta ordem, na barra do Extrato')
    assert.deepEqual(opcoes(barra, 'Plataforma'), A_Z)
    assert.deepEqual(opcoes(barra, 'Conta'), [['sp1', 'sp1'], ['sp2', 'sp2']], 'sem "Todas as contas"')
    const cab = cabecalho(h)
    assert.deepEqual(rotulos(cab), [], 'o Conta saiu do canto do título')
    assert.doesNotMatch(texto(cab), /conta sp2|todas as contas/, '"conta X" e "todas as contas" não aparecem no Extrato')
    assert.doesNotMatch(cab, /<select/)
    console.log('PASS Extrato: Plataforma e Conta na barra de filtros; o título sem menu nem "conta X"')
  }

  // ---------- 4. Extrato: trocar a plataforma troca as contas e nunca deixa "todas"
  {
    // chega dos Pedidos com "todas as contas": o Extrato fica com a 1ª conta (regra de hoje)
    const m = await montar({ query: { visao: 'pedidos', tab: 'ml', loja: 'todas' } })
    assert.equal(m.estado.loja.value, m.estado.TODAS)
    m.estado.visao.value = 'extrato'
    await assentar()
    assert.equal(m.estado.loja.value, 'ml1')
    for (const [tab, contas] of [['amazon', ['am1']], ['shopee', ['sp1', 'sp2']], ['tiktok', ['tk1']], ['temu', ['tm1']], ['ml', ['ml1', 'ml2']]]) {
      m.estado.tab.value = tab
      await assentar()
      assert.notEqual(m.estado.loja.value, m.estado.TODAS, `${tab}: nunca "todas"`)
      assert.equal(m.estado.loja.value, contas[0], `${tab}: a 1ª conta da plataforma`)
      assert.equal(m.estado.visao.value, 'extrato', `${tab}: continua no Extrato`)
      const h = await m.html()
      assert.deepEqual(opcoes(barraExtrato(h), 'Conta').map(([v]) => v), contas, `${tab}: as contas da plataforma, sem "todas"`)
      assert.doesNotMatch(texto(cabecalho(h)), /todas as contas|conta /, `${tab}: nada de conta no título`)
      const end = m.enderecos.at(-1)
      assert.deepEqual([end.visao, end.tab, end.loja], ['extrato', tab, contas[0]], `${tab}: o endereço acompanha`)
    }
    console.log('PASS Extrato: trocar a plataforma troca as contas e nunca deixa "todas"')
  }

  // ---------- 5. Margem, Resumo e Gerente: sem o filtro (nem "conta X" no título)
  for (const visao of ['margem', 'resumo', 'gerente']) {
    const m = await montar({ query: { visao } })
    assert.equal(m.estado.visao.value, visao)
    const h = await m.html()
    assert.ok(!rotulos(h).includes('Plataforma'), `${visao}: sem o filtro Plataforma`)
    assert.doesNotMatch(h, /<select v-model|data-barra/, `${visao}: sem o slot do Extrato`)
    assert.doesNotMatch(texto(cabecalho(h)), /todas as contas|conta ml1/, `${visao}: sem "conta X" no título`)
  }
  console.log('PASS Margem, Resumo e Gerente sem o filtro Plataforma')

  // ---------- 6. A–Z pelo nome (pt-BR, sem diferença de maiúscula/acento); fora do cadastro entra na
  // mesma ordem; renomear no cadastro reordena o menu, mas não as abas nem a escolha inicial
  {
    const m = await montar({ query: { visao: 'pedidos' }, lojas: [...LOJAS, LOJA('kw1', 'kwai')] })
    assert.deepEqual(m.estado.plataformasDoFiltro.value.map((p) => p.label), ['Amazon', 'kwai', 'ML', 'Shopee', 'Temu', 'TikTok'])
    assert.ok(PLAT.aplicarPlataformas(comCadastro({ temu: { nome: 'ágata' }, ml: { nome: 'Mercado Livre' } })))
    await assentar()
    assert.deepEqual(m.estado.plataformasDoFiltro.value.map((p) => p.label), ['ágata', 'Amazon', 'kwai', 'Mercado Livre', 'Shopee', 'TikTok'], 'acento e minúscula não empurram para o fim')
    assert.deepEqual(m.estado.marketplacesVisiveis.value.map((p) => p.key), [...ORDEM_DO_CADASTRO, 'kwai'], 'as abas continuam na ordem do cadastro')
    const n = await montar({ query: { visao: 'pedidos' } })
    assert.equal(n.estado.tab.value, 'ml', 'a escolha inicial não segue o A–Z (seria a Temu "ágata")')
    voltarAoCadastro()
    await assentar()
    console.log('PASS A–Z pelo nome (pt-BR); as abas e a escolha inicial não mudam')
  }

  // ---------- 7. o código: o menu é o <select v-model="tab"> nos dois lugares; Conta do Extrato no slot;
  // os textos do título presos aos Pedidos; nada de import/composable/prop novo
  {
    const tpl = paginaSfc.descriptor.template.content
    const src = paginaSfc.descriptor.scriptSetup.content
    assert.equal((tpl.match(/<select v-model="tab" class="bg-transparent outline-none">\s*<option v-for="m in plataformasDoFiltro" :key="m\.key" :value="m\.key">\{\{ m\.label \}\}<\/option>/g) || []).length, 2, 'Extrato e Pedidos')
    assert.match(src, /const plataformasDoFiltro = computed\(\(\) => \[\.\.\.marketplacesVisiveis\.value\]\.sort\(\(a, b\) => a\.label\.localeCompare\(b\.label, 'pt-BR', \{ sensitivity: 'base' \}\)\)\)/, 'cópia em A–Z')
    assert.match(tpl, /<ConciliacaoExtrato [^>]*>\s*(?:<!--[\s\S]*?-->\s*)?<template #filtros>/, 'o Extrato recebe os filtros pelo slot')
    assert.match(tpl, /<span v-if="visao === 'pedidos' && loja === TODAS" class="text-muted-foreground"><b>\{\{ lojaRotulo \}\}<\/b><\/span>\s*<span v-else-if="visao === 'pedidos' && lojaAtual" class="text-muted-foreground">conta <b>/)
    assert.doesNotMatch(tpl, /visao === 'extrato' && lojasDaAba\.length/, 'o Conta do título saiu')
    assert.match(src, /^const montado = ref\(false\)$/m)
    const origens = [...src.matchAll(/^import[\s\S]*?from\s+'([^']+)'\s*$/gm)].map((x) => x[1])
    assert.deepEqual(origens, ['lucide-vue-next', '~/lib/conciliacao', '~/lib/date', '~/lib/gerentes', '~/composables/usePlataformas'], 'nenhum import novo (os testes montam a página com uma lista fixa)')
    const ext = fs.readFileSync(path.join(__dirname, '../components/ConciliacaoExtrato.vue'), 'utf8')
    assert.match(ext, /<div class="flex flex-wrap items-center gap-2 text-xs">\s*(?:<!--[\s\S]*?-->\s*)?<slot name="filtros" \/>\s*<div class="inline-flex items-center gap-1 rounded-md border bg-card px-1 py-0\.5">/, 'o slot no começo da barra de filtros')
    assert.match(ext, /defineProps<\{ loja: string; canEdit: boolean; dia\?: string; plataforma\?: string; integrationId\?: string \| null \}>\(\)/, 'nenhuma prop nova')
    console.log('PASS código: select v-model="tab", slot "filtros", textos só nos Pedidos, nada novo')
  }

  console.log('conciliacao-filtro-plataforma-m1122: ok')
})().catch((e) => { console.error(e); process.exit(1) })
