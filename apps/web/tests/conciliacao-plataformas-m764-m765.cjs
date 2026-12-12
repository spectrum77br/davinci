// node tests/conciliacao-plataformas-m764-m765.cjs — M-764/M-765 (11/12/2026, Prévia 144): a
// Conciliação, o Extrato do dia, o Resumo e a Margem seguem o cadastro de plataformas
// (Cadastros › Contas › Plataforma, via usePlataformas) em vez das listas fixas. O que estas travas
// protegem:
//  - abas: na ordem e com o nome do cadastro; só plataforma com loja; código fora do cadastro no fim
//    (A–Z, com o código); renomear/reordenar no cadastro muda a aba sem publicar; sem "ativo" nem
//    "entra depois do Mercado Livre"; a chave continua o código (tab, ?tab=, lojasDaAba);
//  - aba inicial: 'ml' quando existir; senão, a 1ª visível; o ?tab= aceita qualquer aba visível;
//  - "Venda {nome}" (fora do cadastro, "Venda {código}") e a dica do "Sincronizar agora";
//  - rodapé padrão do Extrato: ML "Mercado Pago"; Shopee (e quem cair nele) o nome do cadastro;
//  - Resumo: grupos e colunas do mês na ordem do cadastro, fora do cadastro no fim; sem "fase seguinte";
//  - Margem: o filtro mostra o nome (valor = o gravado; A–Z pelo nome) e a coluna o nome como está
//    escrito (maiúsculas só fora do cadastro).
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
// o composable de verdade (fora do navegador não lê nada: fica a reserva, que é o cadastro de hoje)
const PLAT = modulo('../composables/usePlataformas.ts')
const RESERVA = PLAT.PLATAFORMAS_RESERVA.map((p) => ({ ...p }))
const voltarAoCadastro = () => assert.ok(PLAT.aplicarPlataformas(RESERVA))
const comCadastro = (troca) => RESERVA.map((p) => ({ ...p, ...(troca[p.codigo] || {}) }))

const icone = (nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) })
function renderDe(code) {
  const compilado = {}
  new Function('exports', 'require', transpile(code))(compilado, require)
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

async function htmlDe(render, template, estado) {
  const app = Vue.createSSRApp({ setup: () => estado, render })
  app.config.warnHandler = () => {}
  for (const nome of new Set([...template.matchAll(/<([A-Z][A-Za-z0-9]*)/g)].map((m) => m[1]))) app.component(nome, icone(nome))
  return semComentarios(await renderToString(app))
}

// ================================================================ a página (M-764)
const paginaSfc = sfc('../pages/conciliacao.vue')
const LOJA = (conta, platform, extra = {}) => ({ conta, nome: conta, integration_id: `int-${conta}`, platform, inicio: '2026-10-24', ultimo_extrato_em: null, ultimo_fatura_em: null, ultimo_recalculo_em: null, ultimo_erro: null, modo_extrato: 'api', ...extra })
// de propósito fora da ordem: a ordem vem do cadastro, não da lista de lojas
const LOJAS = [
  LOJA('tk1', 'tiktok'),
  LOJA('sp1', 'shopee'),
  LOJA('am1', 'amazon', { modo_extrato: 'upload' }),
  LOJA('ml1', 'ml'),
  LOJA('tm1', 'temu'),
]
const RESUMO = { pedidos: 0, vendido: 0, tarifas_frete: 0, previsto: 0, recebido: 0, diferenca: 0, custo: 0, reembolso: 0, sobrou: 0, margem: null, liberados: 0, rateio: 0, com_rateio: 0, por_situacao: {}, por_etapa: {} }

async function montar({ query = {}, lojas = LOJAS } = {}) {
  const chamadas = []
  const enderecos = []
  const aoMontar = []
  const estado = await setupDe(paginaSfc, {
    ...LIB,
    isoDateBrt: DATA.isoDateBrt,
    podeVerGerente: GERENTES.podeVerGerente,
    usePlataformas: PLAT.usePlataformas,
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (fn) => { aoMontar.push(fn) },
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
  return { estado, chamadas, enderecos, montar: async () => { aoMontar.forEach((fn) => fn()); await assentar() }, html: () => htmlDe(renderDe(paginaSfc.render), paginaSfc.descriptor.template.content, { ...LIB, ...estado }) }
}
const abas = (estado) => estado.marketplacesVisiveis.value.map((m) => [m.key, m.label])
// os botões de aba como aparecem (texto, classe e dica), na ordem da tela
function botoesDeAba(h) {
  return [...h.matchAll(/<button type="button" class="aba-padrao([^"]*)"([^>]*)>([^<]*)<\/button>/g)]
    .map((m) => ({ texto: m[3].trim(), ativa: /aba-ativa/.test(m[1]), atributos: m[2] }))
}

async function testarPagina() {
  voltarAoCadastro()
  // ---------- 1. abas na ordem e com o nome do cadastro; a chave é o código
  {
    const m = await montar({ query: { visao: 'pedidos' } })
    assert.deepEqual(abas(m.estado), [['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['temu', 'Temu'], ['tiktok', 'TikTok']],
      'as mesmas 5 abas; a 1ª vira "ML" (nome do cadastro) e a ordem segue o cadastro: ML, Shopee, Amazon, Temu, TikTok')
    assert.equal(m.estado.tab.value, 'ml', 'a aba inicial continua ml')
    assert.equal(m.estado.loja.value, 'ml1')
    const h = await m.html()
    const botoes = botoesDeAba(h)
    const plat = botoes.filter((b) => ['ML', 'Shopee', 'Amazon', 'Temu', 'TikTok'].includes(b.texto))
    assert.deepEqual(plat.map((b) => b.texto), ['ML', 'Shopee', 'Amazon', 'Temu', 'TikTok'], 'na tela, na mesma ordem')
    assert.deepEqual(plat.filter((b) => b.ativa).map((b) => b.texto), ['ML'], 'ML marcada')
    assert.ok(plat.every((b) => !/disabled/.test(b.atributos)), 'nenhuma aba desligada')
    assert.doesNotMatch(texto(h), /entra depois do Mercado Livre/, 'sai a dica do "ativo"')
    // trocar de aba: a chave é o código, as lojas da aba são as do código
    m.estado.escolherMarketplace('temu')
    await assentar()
    assert.equal(m.estado.tab.value, 'temu')
    assert.deepEqual(m.estado.lojasDaAba.value.map((l) => l.conta), ['tm1'])
    console.log('PASS abas: ordem e nome do cadastro; chave = código')
  }

  // ---------- 2. plataforma do cadastro sem loja não ganha aba; fora do cadastro, no fim e com o código
  {
    const m = await montar({ query: { visao: 'pedidos' }, lojas: [...LOJAS, LOJA('zz1', 'zeta'), LOJA('kw1', 'kwai')] })
    const chaves = abas(m.estado).map(([k]) => k)
    for (const semLoja of ['aliexpress', 'shein', 'magalu', 'carrefour', 'netshoes', 'site']) assert.ok(!chaves.includes(semLoja), `${semLoja}: sem loja, sem aba`)
    assert.deepEqual(abas(m.estado).slice(-2), [['kwai', 'kwai'], ['zeta', 'zeta']], 'fora do cadastro: no fim, A–Z, com o código')
    m.estado.escolherMarketplace('kwai')
    await assentar()
    assert.deepEqual(m.estado.lojasDaAba.value.map((l) => l.conta), ['kw1'])
    assert.equal(m.estado.nomeVenda.value, 'Venda kwai')
    console.log('PASS abas: sem loja não aparece; fora do cadastro no fim')
  }

  // ---------- 3. renomear e reordenar no cadastro: a aba muda sem publicar; e volta
  {
    const m = await montar({ query: { visao: 'pedidos' } })
    assert.ok(PLAT.aplicarPlataformas(comCadastro({ temu: { nome: 'Temu Brasil', ordem: 2 }, shopee: { ordem: 3 }, amazon: { ordem: 4 } })))
    await assentar()
    assert.deepEqual(abas(m.estado), [['ml', 'ML'], ['temu', 'Temu Brasil'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['tiktok', 'TikTok']], 'nome e ordem novos na hora')
    m.estado.escolherMarketplace('temu')
    await assentar()
    assert.equal(m.estado.nomeVenda.value, 'Venda Temu Brasil')
    assert.match(texto(await m.html()), /Temu Brasil/)
    voltarAoCadastro()
    await assentar()
    assert.deepEqual(abas(m.estado).map(([, l]) => l), ['ML', 'Shopee', 'Amazon', 'Temu', 'TikTok'], 'volta ao de antes')
    console.log('PASS cadastro: renomear/reordenar muda a aba; voltar volta')
  }

  // ---------- 4. aba inicial sem ML: a 1ª visível; ?tab=
  {
    const semMl = LOJAS.filter((l) => l.platform !== 'ml')
    const m = await montar({ query: { visao: 'pedidos' }, lojas: semMl })
    assert.equal(m.estado.tab.value, 'shopee', 'sem loja do ML: a 1ª aba visível')
    assert.equal(m.estado.loja.value, 'sp1', 'e a 1ª loja dela')
    assert.ok(!abas(m.estado).some(([k]) => k === 'ml'), 'sem loja do ML, sem aba do ML')

    const s = await montar({ query: { visao: 'pedidos', tab: 'shopee' } })
    assert.equal(s.estado.tab.value, 'shopee', '/conciliacao?visao=pedidos&tab=shopee abre a Shopee')
    assert.equal(s.estado.loja.value, 'sp1')
    assert.equal(s.chamadas.filter((c) => c.url === '/api/conciliacao/pedidos').at(-1).query.loja, 'sp1')

    const k = await montar({ query: { visao: 'pedidos', tab: 'kwai' }, lojas: [...LOJAS, LOJA('kw1', 'kwai')] })
    assert.equal(k.estado.tab.value, 'kwai', '?tab= aceita a aba fora do cadastro (visível)')

    const g = await montar({ query: { visao: 'pedidos', tab: 'magalu' } })
    assert.equal(g.estado.tab.value, 'ml', '?tab= de plataforma sem loja: ignorado')

    // o link do Vigia: ?loja=&visao=extrato&dia= abre a loja certa (na aba dela)
    const v = await montar({ query: { loja: 'tm1', visao: 'extrato', dia: '2026-12-10' } })
    assert.equal(v.estado.tab.value, 'temu')
    assert.equal(v.estado.loja.value, 'tm1')
    assert.equal(v.estado.visao.value, 'extrato')
    console.log('PASS aba inicial, ?tab= e o link do Vigia')
  }

  // ---------- 5. "Venda X" e a dica do "Sincronizar agora"
  {
    const m = await montar({ query: { visao: 'pedidos' }, lojas: [...LOJAS, LOJA('kw1', 'kwai')] })
    const SINC_ML = 'Lê a fatura do ML e o extrato do Mercado Pago agora e recalcula os pedidos desta conta'
    const SINC_TEMU = 'Pede ao robô do Mac mini pra ler a tela da Temu agora (extrato, previsto e saldo) e recalcula os pedidos desta conta'
    const esperado = {
      ml: ['Venda ML', SINC_ML],
      shopee: ['Venda Shopee', 'Lê os dados da Shopee agora e recalcula os pedidos desta conta'],
      amazon: ['Venda Amazon', 'Lê os dados da Amazon agora e recalcula os pedidos desta conta'],
      temu: ['Venda Temu', SINC_TEMU],
      tiktok: ['Venda TikTok', 'Lê os dados da TikTok agora e recalcula os pedidos desta conta'],
      kwai: ['Venda kwai', 'Lê os dados da kwai agora e recalcula os pedidos desta conta'],
    }
    for (const [tab, [venda, dica]] of Object.entries(esperado)) {
      m.estado.escolherMarketplace(tab)
      await assentar()
      assert.equal(m.estado.nomeVenda.value, venda, `${tab}: título da coluna de venda`)
      assert.equal(m.estado.dicaSincronizar.value, dica, `${tab}: dica do Sincronizar`)
      assert.notEqual(m.estado.loja.value, m.estado.TODAS, `${tab}: uma conta escolhida`)
      const h = await m.html()
      assert.ok(h.includes(`title="${dica.replace(/"/g, '&quot;')}"`), `${tab}: a dica no botão`)
    }
    // "todas as contas": a dica de sempre
    m.estado.loja.value = m.estado.TODAS
    await assentar()
    assert.match(await m.html(), /title="escolha uma conta no filtro pra sincronizar"/)
    console.log('PASS Venda X e a dica do Sincronizar')
  }

  // ---------- 5b. o servidor desenha com a reserva; depois de montar, as abas e o "Sincronizar" são
  // redesenhados (a :key muda), porque a hidratação não corrige class/title (revisão da M-764)
  {
    const m = await montar({ query: { visao: 'pedidos' } })
    assert.equal(m.estado.montado.value, false, 'no servidor: ainda não montado')
    await m.montar()
    assert.equal(m.estado.montado.value, true, 'no navegador: montado')
    const h = await m.html()
    assert.deepEqual(botoesDeAba(h).filter((b) => b.ativa).map((b) => b.texto), ['ML', 'Pedidos'], 'depois de montar, as mesmas abas marcadas')
    const tpl = paginaSfc.descriptor.template.content
    assert.match(tpl, /<div :key="montado \? 'plataformas' : 'plataformas-servidor'" class="abas-padrao">\s*<button\s*v-for="m in marketplacesVisiveis"/)
    assert.match(tpl, /v-if="canEdit && !semMarketplace"\s*:key="montado \? 'sincronizar' : 'sincronizar-servidor'"/)
    console.log('PASS abas e Sincronizar redesenhados depois de montar')
  }

  // ---------- 6. o template e o script: sem lista fixa, sem "ativo"
  {
    const src = paginaSfc.descriptor.scriptSetup.content
    const tpl = paginaSfc.descriptor.template.content
    assert.doesNotMatch(src, /const MARKETPLACES\b/, 'sai a lista fixa')
    assert.doesNotMatch(src + tpl, /m\.ativo|entra depois do Mercado Livre/)
    assert.doesNotMatch(src, /'Venda ML'/)
    assert.match(tpl, /:title="loja === TODAS \? 'escolha uma conta no filtro pra sincronizar' : dicaSincronizar"/)
    console.log('PASS página: sem lista fixa')
  }
}

// ================================================================ o Extrato do dia (M-764)
async function testarExtrato() {
  voltarAoCadastro()
  const s = fs.readFileSync(path.join(__dirname, '../components/ConciliacaoExtrato.vue'), 'utf8')
  const ini = s.indexOf('const plataformas = usePlataformas()')
  const fim = s.indexOf('\nconst notaRodape')
  assert.ok(ini > 0 && fim > ini, 'quemInforma e rodape no script')
  const montar = (plataforma) => {
    const props = Vue.reactive({ plataforma })
    const r = new Function('props', 'computed', 'usePlataformas', `${transpile(s.slice(ini, fim))}\nreturn { quemInforma, rodape }`)(props, Vue.computed, PLAT.usePlataformas)
    return { props, ...r }
  }
  const informado = (p) => montar(p).rodape.value.informado
  assert.equal(informado('ml'), 'Saldo informado pelo Mercado Pago', 'ML: Mercado Pago (o saldo é da carteira)')
  assert.equal(informado(undefined), 'Saldo informado pelo Mercado Pago', 'sem plataforma: como hoje')
  assert.equal(informado('shopee'), 'Saldo informado pelo Shopee', 'Shopee: o nome do cadastro')
  assert.equal(informado('kwai'), 'Saldo informado pelo kwai', 'fora do cadastro: o código')
  // rodapés próprios não mudam
  assert.equal(informado('tiktok'), 'Tem que dar')
  assert.equal(informado('amazon'), 'Saldo encadeado')
  assert.equal(informado('temu'), 'Saldo total da tela da Temu')
  // renomear no cadastro chega no rodapé (e o ML continua Mercado Pago)
  const sp = montar('shopee')
  PLAT.aplicarPlataformas(comCadastro({ shopee: { nome: 'Shopee BR' }, ml: { nome: 'Mercado Livre' } }))
  assert.equal(sp.rodape.value.informado, 'Saldo informado pelo Shopee BR')
  assert.equal(informado('ml'), 'Saldo informado pelo Mercado Pago')
  voltarAoCadastro()
  assert.equal(sp.rodape.value.informado, 'Saldo informado pelo Shopee')
  console.log('PASS Extrato: rodapé padrão com o nome do cadastro (ML = Mercado Pago)')
}

// ================================================================ o Resumo (M-765)
async function testarResumo() {
  voltarAoCadastro()
  const resumo = sfc('../components/ConciliacaoResumo.vue')
  const s = resumo.descriptor.scriptSetup.content
  const tpl = resumo.descriptor.template.content
  const ini = s.indexOf('function nomePlataforma(')
  const fim = s.indexOf('\nfunction nomeMes(')
  assert.ok(ini > 0 && fim > ini, 'nomePlataforma, grupos e plataformasDoMes no script')
  assert.match(s, /^const plataformas = usePlataformas\(\)$/m)
  const dados = Vue.ref(null)
  const r = new Function('dados', 'computed', 'plataformas', `${transpile(s.slice(ini, fim))}\nreturn { grupos, plataformasDoMes }`)(dados, Vue.computed, PLAT.usePlataformas())
  const L = (conta, platform) => ({ conta, platform, dia: { pendentes: 0 } })
  dados.value = {
    lojas: [L('t1', 'tiktok'), L('x1', 'xpto'), L('m1', 'ml'), L('e1', 'temu'), L('s1', 'shopee'), L('m2', 'ml'), L('a1', 'abc')],
    por_plataforma: { tiktok: {}, xpto: {}, ml: {}, shopee: {}, abc: {} },
  }
  assert.deepEqual(r.grupos.value.map((g) => [g.key, g.label, g.lojas.map((l) => l.conta)]), [
    ['ml', 'ML', ['m1', 'm2']],
    ['shopee', 'Shopee', ['s1']],
    ['temu', 'Temu', ['e1']],
    ['tiktok', 'TikTok', ['t1']],
    ['abc', 'abc', ['a1']],
    ['xpto', 'xpto', ['x1']],
  ], 'grupos: ordem e nome do cadastro; só quem tem loja; fora do cadastro no fim (A–Z, com o código)')
  assert.deepEqual(r.plataformasDoMes.value.map((p) => [p.key, p.label]), [['ml', 'ML'], ['shopee', 'Shopee'], ['tiktok', 'TikTok'], ['abc', 'abc'], ['xpto', 'xpto']],
    'colunas do mês: idem (só as que vieram nos dados)')
  PLAT.aplicarPlataformas(comCadastro({ tiktok: { nome: 'TikTok Shop', ordem: 1 }, ml: { ordem: 6 } }))
  assert.deepEqual(r.grupos.value.slice(0, 4).map((g) => g.label), ['TikTok Shop', 'Shopee', 'Temu', 'ML'], 'renomear/reordenar no cadastro chega no Resumo')
  voltarAoCadastro()
  assert.equal(r.grupos.value[0].label, 'ML')
  // a sobra "fase seguinte" saiu de vez
  assert.doesNotMatch(s + tpl, /FASE_SEGUINTE|faseSeguinte/)
  assert.doesNotMatch(tpl, /fase seguinte/)
  assert.doesNotMatch(s, /const PLATAFORMAS\b/, 'sai a lista fixa de 7')
  console.log('PASS Resumo: grupos e colunas do mês seguem o cadastro; sem "fase seguinte"')
}

// ================================================================ a Margem (M-765)
async function testarMargem() {
  voltarAoCadastro()
  const margem = parse(fs.readFileSync(path.join(__dirname, '../components/MargemPainel.vue'), 'utf8')).descriptor
  const s = margem.scriptSetup.content
  const tpl = margem.template.content
  const ini = s.indexOf('const plataformasDoCadastro = usePlataformas()')
  const fim = s.indexOf('\nconst contas = ref')
  assert.ok(ini > 0 && fim > ini, 'opções e doCadastro no script')
  const platforms = Vue.ref([])
  const r = new Function('platforms', 'computed', 'usePlataformas', 'ORDEM_FORA', `${transpile(s.slice(ini, fim))}\nreturn { plataformasDoCadastro, doCadastro, opcoesPlataforma }`)(platforms, Vue.computed, PLAT.usePlataformas, PLAT.ORDEM_FORA)
  // os valores crus como o servidor manda hoje (routers/margens.py): 'mercadolivre' vale ml
  platforms.value = ['tiktok', 'mercadolivre', 'shopee', 'Zoom', 'amazon', 'temu', 'balcao']
  assert.deepEqual(r.opcoesPlataforma.value.map((p) => [p.valor, p.nome]), [
    ['amazon', 'Amazon'],
    ['mercadolivre', 'ML'],
    ['shopee', 'Shopee'],
    ['temu', 'Temu'],
    ['tiktok', 'TikTok'],
    ['balcao', 'balcao'],
    ['Zoom', 'Zoom'],
  ], 'filtro: valor = o gravado; texto = nome do cadastro em A–Z; fora do cadastro no fim (A–Z), com o valor')

  // o <select> e a <td> de verdade (as linhas do template)
  const opcao = tpl.match(/<option v-for="p in opcoesPlataforma"[^\n]*<\/option>/)
  assert.ok(opcao, 'o <option> do filtro usa opcoesPlataforma')
  const hOpcoes = await htmlDe(renderDe(compileTemplate({ source: `<select>${opcao[0]}</select>`, filename: 'm.vue', id: 'm' }).code), '', { opcoesPlataforma: r.opcoesPlataforma })
  assert.match(hOpcoes, /<option value="mercadolivre">ML<\/option>/, 'a opção do ML: o valor gravado, o nome do cadastro')
  assert.match(hOpcoes, /<option value="balcao">balcao<\/option>/)

  const td = tpl.match(/<td class="px-2 py-1 whitespace-nowrap" :class="\[!doCadastro\(r\.plataforma\)[^\n]*<\/td>/)
  assert.ok(td, 'a coluna Plataforma')
  const renderTd = renderDe(compileTemplate({ source: `<table><tr>${td[0]}</tr></table>`, filename: 'm.vue', id: 'm' }).code)
  const celula = async (plataforma, embutido = true) => {
    const h = await htmlDe(renderTd, '', { r: { plataforma }, embutido, doCadastro: r.doCadastro, plataformasDoCadastro: r.plataformasDoCadastro })
    const m = h.match(/<td class="([^"]*)">([^<]*)<\/td>/)
    return { classe: m[1], texto: m[2] }
  }
  assert.deepEqual(await celula('mercadolivre'), { classe: 'px-2 py-1 whitespace-nowrap', texto: 'ML' }, 'ML: o nome como está escrito, sem uppercase')
  assert.deepEqual(await celula('tiktok'), { classe: 'px-2 py-1 whitespace-nowrap', texto: 'TikTok' })
  assert.deepEqual(await celula('balcao'), { classe: 'px-2 py-1 whitespace-nowrap uppercase', texto: 'balcao' }, 'fora do cadastro: como hoje (em maiúsculas)')
  assert.deepEqual(await celula(null), { classe: 'px-2 py-1 whitespace-nowrap uppercase', texto: '—' }, 'sem plataforma: o traço')
  assert.match((await celula('shopee', false)).classe, /border-l-\[3px\]/, 'fora da Conciliação: a borda de sempre')
  // renomear no cadastro chega no filtro e na coluna
  PLAT.aplicarPlataformas(comCadastro({ shopee: { nome: 'Shopee BR' } }))
  assert.equal((await celula('shopee')).texto, 'Shopee BR')
  assert.ok(r.opcoesPlataforma.value.some((p) => p.valor === 'shopee' && p.nome === 'Shopee BR'))
  voltarAoCadastro()
  console.log('PASS Margem: filtro e coluna com o nome do cadastro; o valor é o gravado')
}

;(async () => {
  await testarPagina()
  await testarExtrato()
  await testarResumo()
  await testarMargem()
  console.log('conciliacao-plataformas-m764-m765: ok')
})().catch((e) => { console.error(e); process.exit(1) })
