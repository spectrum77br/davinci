// node tests/atendimento-metricas.cjs — a aba "Métricas" do Atendimento
// (`components/AtendimentoMetricas.vue`), refeita na M-729 (Prévia 138, 10/12/2026). O dono:
// "métricas: plataforma, conta, equipe, IA resposta (só o percentual), tempo-resposta, tempo resposta
// no prazo, IA aprovação; filtro por plataforma, conta, data (datas específicas ou 7, 15, 30 dias),
// layout (visualizar e filtrar) e Excel"; "visual semelhante à tabela de vendas". O que a tela tem de
// garantir:
//  - as ROTAS existem no backend: GET /metricas/equipes com `dias` OU `de`+`ate` (o intervalo de
//    datas entrou junto), o GET /metricas de sempre (quem não é admin); as contas por trás de cada %
//    (`tempo_soma_min`, `no_prazo`, `vencidas`) vêm em cada conta;
//  - 15/12/2026, o Marco: "não contar Carrefour e o que não responde automático pelo agente" — a
//    rota liga o `so_agente_auto` (só as contas em que o agente responde sozinho) e manda
//    `contas_fora`; a barra diz isso ao lado do "N contas", com o número só quando há conta fora;
//  - as funções puras: o % para baixo, a cor da IA resposta (verde a partir de 60%, vermelho
//    abaixo), o tempo "3 h 57 min", a ordem (Plataforma e depois Conta), a linha "Todas as contas
//    (N)" somando as contagens (nunca a média das %), as datas De/Até;
//  - saíram da tela a Análise do dia, o Período (24 h), o card "N% saíram sozinhas" e a tabela
//    Por equipe;
//  - a tela do admin (setup + SSR, API falsa): as 7 colunas, as linhas, o total em negrito, a barra
//    (busca, Plataforma, Conta, Data, Layout, Excel, Atualizar, "N contas"), o filtro de cada
//    coluna, a coluna escondida, as datas específicas e o Excel do que está na tela;
//  - quem não é admin (403 `admin_only`, a permissão de hoje): a tabela das contas de sempre, sem
//    chamar a rota de admin; o admin que leva 403 cai nela sem erro.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  return { descriptor, fonte, filename }
}
// O armazenamento do navegador (o Layout guarda as colunas escondidas e a ordem).
const guardado = new Map()
globalThis.localStorage = {
  getItem: (k) => (guardado.has(k) ? guardado.get(k) : null),
  setItem: (k, v) => guardado.set(k, String(v)),
  removeItem: (k) => guardado.delete(k),
}
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const cache = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (!nome.startsWith('~/')) return require(nome)
  if (nome.endsWith('.css')) return {}
  if (!cache.has(nome)) {
    const rel = nome.slice(2)
    const mod = { exports: {} }
    if (rel.endsWith('.vue')) {
      const { descriptor } = sfc(`../${rel}`)
      new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
    } else {
      const fonte = fs.readFileSync(path.resolve(__dirname, `../${rel}.ts`), 'utf8')
      new Function('require', 'module', 'exports', transpile(fonte))(requerer, mod, mod.exports)
    }
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
const api = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = (ms = 0) => new Promise((r) => setTimeout(r, ms))
const trecho = (html, re) => {
  const m = re.exec(html)
  assert.ok(m, String(re))
  return m[0]
}

const tela = sfc('../components/AtendimentoMetricas.vue')
const M = requerer('~/components/AtendimentoMetricas.vue')

// ------------------------------------------------ o contrato com o backend
{
  const equipesPy = api('routers/atendimento_metricas_equipe.py')
  const prefixo = /APIRouter\(\s*prefix="([^"]+)"/.exec(equipesPy)[1]
  const doBackend = new Set([...equipesPy.matchAll(/@router\.get\("([^"]+)"/g)].map((m) => `${prefixo}${m[1]}`))
  // A análise do dia saiu da TELA, mas a rota e a geração das 07:40 ficam.
  assert.deepEqual([...doBackend].sort(), ['/api/atendimento/metricas/analise', '/api/atendimento/metricas/equipes'])
  assert.ok(doBackend.has(M.ROTAS.contas({ dias: 30 }).split('?')[0]))
  assert.ok(doBackend.has(M.ROTAS.contas({ dias: 30, de: '2026-12-01', ate: '2026-12-09' }).split('?')[0]))
  assert.match(equipesPy, /de: Annotated\[date \| None, Query\(\)\] = None,\n\s+ate: Annotated\[date \| None, Query\(\)\] = None,/, 'a API aceita o intervalo de datas')
  assert.equal(Number(/^MAX_DIAS = (\d+)/m.exec(equipesPy)[1]), M.MAX_DIAS, 'o limite das datas é o da API')
  assert.match(api('main.py'), /app\.include_router\(atendimento_metricas_equipe_router\.router\)/)
  assert.match(api('routers/atendimento.py'), /@router\.get\("\/metricas", response_model=MetricasOut\)/)
  // As contas por trás das % (a soma da linha "Todas as contas").
  const numeros = api('services/atendimento/metricas_equipe.py')
  for (const chave of ['tempo_soma_min', 'no_prazo', 'vencidas', 'pct_sozinho', 'tempo_medio_min', 'pct_no_prazo', 'decisoes', 'acertos', 'respostas', 'respondidas', 'ia_enviou']) {
    assert.match(numeros, new RegExp(`"${chave}": `), chave)
  }
  // 15/12/2026: a rota da tela liga o filtro das contas do agente no automático, e o serviço
  // devolve quantas ficaram de fora (só com o filtro).
  assert.match(equipesPy, /metricas_equipe\.resumo\([^)]*\bso_agente_auto=True,?\s*\)/, 'a rota liga o filtro')
  assert.match(numeros, /so_agente_auto: bool = False,/, 'sem pedir, o resumo é o de sempre')
  assert.match(numeros, /if so_agente_auto:\n\s+saida\["contas_fora"\] = contas_fora/)
  assert.equal(M.ROTAS.lojas(15), '/api/atendimento/metricas?dias=15')
  assert.equal(M.ROTAS.contas({ dias: 7 }), '/api/atendimento/metricas/equipes?dias=7')
  assert.equal(M.ROTAS.contas({ dias: 30, de: '2026-12-01', ate: '2026-12-09' }), '/api/atendimento/metricas/equipes?de=2026-12-01&ate=2026-12-09')
  assert.deepEqual(M.PERIODOS, [7, 15, 30])
  assert.equal(M.DIAS_PADRAO, 30)
  assert.equal(M.META_SOZINHO, 0.6)
  // Toda chamada da tela usa as ROTAS; nada da análise, do 24 h nem das equipes.
  const setup = tela.descriptor.scriptSetup.content
  const chamadas = [...setup.matchAll(/\bapi<[^>]+>\(\s*([^,)]+)/g)].map((m) => m[1].trim())
  assert.ok(chamadas.length >= 2)
  for (const c of chamadas) assert.match(c, /^ROTAS\.(contas|lojas)\(/, c)
  // (fora dos comentários, que contam o que saiu)
  const codigo = (tela.descriptor.script.content + setup).replace(/^\s*\/\/.*$/gm, '') + semComentarios(tela.descriptor.template.content)
  assert.doesNotMatch(codigo, /ROTAS\.analise|analise|data-sozinho|data-equipes|Por equipe|saíram sozinhas|value="1"/)
  assert.deepEqual(M.COLUNAS.map((c) => c.rotulo), ['Plataforma', 'Conta', 'Equipe', 'IA resposta', 'Tempo de resposta', 'Resposta no prazo', 'IA aprovação'])
}

// ------------------------------------------------ as funções puras
{
  assert.equal(M.pct(null), '—')
  assert.equal(M.pct(0.6), '60%')
  assert.equal(M.pct(0.5999), '59%', 'para baixo: nunca a meta sem ter batido')
  assert.equal(M.pct(0.07), '7%')
  assert.equal(M.pct(1), '100%')
  assert.match(M.corSozinho(0.6), /emerald/)
  assert.match(M.corSozinho(0.95), /emerald/)
  assert.match(M.corSozinho(0.5999), /red/)
  assert.match(M.corSozinho(0), /red/)
  assert.equal(M.corSozinho(null), '')
  assert.equal(M.sozinho({ pct_sozinho: 0.42, ia_enviou: 1, respostas: 100 }), 0.42)
  assert.equal(M.sozinho({ ia_enviou: 3, respostas: 4 }), 0.75)
  assert.equal(M.sozinho({ ia_enviou: 0, respostas: 0 }), null)
  assert.equal(M.aprovacao({ decisoes: 0, acertos: 0 }), null)
  assert.equal(M.aprovacao({ decisoes: 4, acertos: 3 }), 0.75)
  assert.equal(M.pctPrazo(89.6), '89%')
  assert.equal(M.pctPrazo(100), '100%')
  assert.equal(M.pctPrazo(null), '—')
  assert.equal(M.tempoTexto(237), '3 h 57 min', 'o exemplo do pedido')
  assert.equal(M.tempoTexto(45), '45 min')
  assert.equal(M.tempoTexto(null), '—')
  assert.equal(M.rotuloTotal(37), 'Todas as contas (37)')
  assert.equal(M.contasTexto(1), '1 conta')
  assert.equal(M.contasTexto(37), '37 contas')
  // O aviso do que a tela conta: o número só quando há conta de fora.
  assert.equal(M.soAgenteTexto(9), 'Só as contas em que o agente responde sozinho · 9 fora')
  assert.equal(M.soAgenteTexto(1), 'Só as contas em que o agente responde sozinho · 1 fora')
  for (const semNumero of [0, null, undefined]) assert.equal(M.soAgenteTexto(semNumero), 'Só as contas em que o agente responde sozinho')
  const linha = { integration_id: 'i', loja: 'Kia', plataforma: 'shopee', equipe: null, decisoes: 0, acertos: 0, ia_enviou: 1, equipe_enviou: 0, respostas: 4, pct_sozinho: 0.25, tempo_medio_min: 237, pct_no_prazo: 92.4 }
  assert.deepEqual(M.COLUNAS.map((c) => M.textoDaCelula(linha, c.chave)), ['Shopee', 'Kia', '', '25%', '3 h 57 min', '92%', ''])
  // A ordem: Plataforma (pelo nome que aparece) e depois Conta.
  const ordem = M.ordenarContas([
    { integration_id: '1', loja: 'Zeta', plataforma: 'shopee' },
    { integration_id: '2', loja: 'beta', plataforma: 'ml' },
    { integration_id: '3', loja: 'Alfa', plataforma: 'shopee' },
    { integration_id: '4', loja: 'Ana', plataforma: 'ml' },
  ]).map((l) => l.loja)
  assert.deepEqual(ordem, ['Ana', 'beta', 'Alfa', 'Zeta'])
  // O total: as contagens somadas (nunca a média das %).
  const t = M.somarContas([
    { decisoes: 4, acertos: 3, ia_enviou: 3, equipe_enviou: 1, respostas: 4, respondidas: 2, tempo_soma_min: 60, no_prazo: 1, vencidas: 1 },
    { decisoes: 0, acertos: 0, ia_enviou: 0, equipe_enviou: 5, respostas: 6, respondidas: 1, tempo_soma_min: 30, no_prazo: 1, vencidas: 0 },
  ])
  assert.equal(t.pct_sozinho, 0.3, '3 de 10 respostas (a média das % daria 37,5%)')
  assert.equal(t.aprovacao, 0.75)
  assert.equal(t.tempo_medio_min, 30, '90 min sobre 3 respondidas')
  assert.equal(t.pct_no_prazo, 50, '2 no prazo sobre 3 respondidas + 1 vencida')
  // A API de antes (sem a soma): o médio vezes as respondidas.
  assert.equal(M.somarContas([{ decisoes: 0, acertos: 0, ia_enviou: 0, equipe_enviou: 0, respondidas: 2, tempo_medio_min: 15 }]).tempo_medio_min, 15)
  const vazio = M.somarContas([])
  assert.deepEqual([vazio.pct_sozinho, vazio.aprovacao, vazio.tempo_medio_min, vazio.pct_no_prazo], [null, null, null, null])
  // As datas De/Até.
  assert.equal(M.problemaDasDatas('', ''), 'Escolha as datas De e Até.')
  assert.equal(M.problemaDasDatas('2026-02-30', '2026-03-01'), 'Escolha as datas De e Até.')
  assert.equal(M.problemaDasDatas('2026-12-05', '2026-12-04'), 'A data Até vem antes da De.')
  assert.equal(M.problemaDasDatas('2026-09-01', '2026-12-01'), 'Escolha no máximo 90 dias entre De e Até.')
  assert.equal(M.problemaDasDatas('2026-09-03', '2026-12-01'), null, '90 dias cabem')
  assert.equal(M.problemaDasDatas('2026-12-09', '2026-12-09'), null, 'um dia só')
  assert.equal(M.periodoTexto({ dias: 30, de: '2026-12-01', ate: '2026-12-09' }), '01/12/2026 a 09/12/2026')
  assert.equal(M.periodoTexto({ dias: 15 }), '15 dias')
}

// ------------------------------------------------ a tela de verdade (setup + SSR, API falsa)
const script = compileScript(tela.descriptor, { id: 'metricas', inlineTemplate: false })
const tpl = compileTemplate({ source: tela.descriptor.template.content, filename: tela.filename, id: 'metricas', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
assert.deepEqual(tpl.errors, [], 'o template compila')

const PLATAFORMA = { props: ['codigo'], render() { return Vue.h('span', { 'data-plataforma': this.codigo }) } }
const LAYOUT = { props: ['colunas', 'ocultas', 'filtros', 'opcoes', 'ordem'], render() { return Vue.h('span', { 'data-layout': this.colunas.map((c) => c.chave).join(',') }) } }
const proibido = (status, code) => Object.assign(new Error(`HTTP ${status}`), { statusCode: status, data: { detail: { code } } })

function montar({ admin, respostas }) {
  const chamadas = []
  const montados = []
  const baixados = []
  const responder = async (url) => {
    chamadas.push(url)
    const chave = Object.keys(respostas).find((k) => url === k || url.startsWith(`${k}?`))
    if (!chave) throw new Error(`rota inesperada: ${url}`)
    const valor = typeof respostas[chave] === 'function' ? respostas[chave](url) : respostas[chave]
    if (valor instanceof Error) throw valor
    return structuredClone(valor)
  }
  const g = {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (fn) => montados.push(fn), onBeforeUnmount: () => {},
    useApi: () => ({ api: responder }),
    useIsAdmin: () => Vue.computed(() => admin),
    // O Excel: o arquivo que o navegador baixaria.
    URL: { createObjectURL: (b) => { baixados.push({ blob: b }); return 'blob:x' }, revokeObjectURL: () => {} },
    document: { createElement: () => { const a = { click: () => { baixados.at(-1).nome = a.download } }; return a } },
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const bruto = comp.setup({}, { emit: () => {}, expose: () => {}, attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  async function html() {
    const a = Vue.createSSRApp({ render: () => Vue.h(filho) })
    a.config.warnHandler = () => {}
    a.component('AtendimentoPlataforma', PLATAFORMA)
    a.component('LayoutColunasMenu', LAYOUT)
    return semComentarios(await renderToString(a))
  }
  return { estado, chamadas, baixados, html, async montar() { for (const fn of montados) await fn(); await esperar() } }
}

const N = (o) => ({ decisoes: 0, acertos: 0, ia_enviou: 0, equipe_enviou: 0, respostas: 0, fora: 0, pct_sozinho: null, aprovacao: null, respondidas: 0, tempo_medio_min: null, pct_no_prazo: null, tempo_soma_min: 0, no_prazo: 0, vencidas: 0, ...o })
const CONTAS = {
  dias: 30,
  equipes: [],
  sem_equipe: N({}),
  // A ordem da API é por equipe; a tela ordena por Plataforma e Conta.
  lojas: [
    { integration_id: 'i-kia', loja: 'Kia', plataforma: 'shopee', equipe: 'Londres', ...N({ decisoes: 4, acertos: 3, aprovacao: 0.75, ia_enviou: 7, respostas: 10, pct_sozinho: 0.7, respondidas: 2, tempo_medio_min: 237, tempo_soma_min: 474, pct_no_prazo: 66.6, no_prazo: 2, vencidas: 1 }) },
    { integration_id: 'i-mega', loja: 'Marquezini', plataforma: 'ml', equipe: 'Israel', ...N({ ia_enviou: 1, respostas: 10, pct_sozinho: 0.1, respondidas: 1, tempo_medio_min: 26, tempo_soma_min: 26, pct_no_prazo: 100, no_prazo: 1 }) },
    { integration_id: 'i-amz', loja: 'Atlas', plataforma: 'amazon', equipe: null, ...N({ respostas: 0 }) },
  ],
  total: N({}),
  // 15/12/2026: as contas com movimento em que o agente não responde sozinho (a API tirou).
  contas_fora: 9,
}
const linhasDe = (html) => [...html.matchAll(/<tr[^>]*data-conta="([^"]+)"[^>]*>([\s\S]*?)<\/tr>/g)].map((m) => [m[1], [...m[2].matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map((c) => c[1].trim())])
const totalDe = (html) => [...trecho(html, /<tr[^>]*data-total[^>]*>[\s\S]*?<\/tr>/).matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map((c) => c[1].trim())

async function principal() {
  // ── o admin: a tabela por conta
  {
    const t = montar({ admin: true, respostas: { '/api/atendimento/metricas/equipes': CONTAS } })
    await t.montar()
    assert.deepEqual(t.chamadas, [M.ROTAS.contas({ dias: 30 })], 'só a rota das contas, 30 dias por padrão')
    let html = await t.html()
    assert.doesNotMatch(html, /data-analise|data-sozinho|data-equipes|data-lojas-tempo|Análise do dia|saíram sozinhas|Por equipe/)
    const tabela = trecho(html, /<div[^>]*data-tabela-contas[\s\S]*<\/table>/)
    assert.match(tabela, /class="tabela-padrao/)
    const cabecalho = [...trecho(tabela, /<thead[\s\S]*?<\/thead>/).matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1])
    assert.deepEqual(cabecalho, ['Plataforma', 'Conta', 'Equipe', 'IA resposta', 'Tempo de resposta', 'Resposta no prazo', 'IA aprovação'])
    // Plataforma e depois Conta: Amazon, ML, Shopee (M-762: o nome do cadastro).
    const linhas = linhasDe(html)
    assert.deepEqual(linhas.map((l) => l[0]), ['i-amz', 'i-mega', 'i-kia'])
    assert.deepEqual(linhas[2][1], ['Shopee', 'Kia', 'Londres', '70%', '3 h 57 min', '66%', '75%'])
    assert.deepEqual(linhas[0][1], ['Amazon', 'Atlas', '—', '—', '—', '—', '—'], 'sem número: "—"')
    // A cor da IA resposta: verde a partir de 60%, vermelho abaixo.
    assert.match(trecho(html, /<tr[^>]*data-conta="i-kia"[\s\S]*?<\/tr>/), /class="[^"]*text-emerald-700[^"]*"[^>]*data-celula="ia_resposta"/)
    assert.match(trecho(html, /<tr[^>]*data-conta="i-mega"[\s\S]*?<\/tr>/), /class="[^"]*text-red-600[^"]*"[^>]*data-celula="ia_resposta"/)
    // A última linha, em negrito: "Todas as contas (3)", a soma das contagens.
    assert.match(html, /<tr class="font-semibold"[^>]*data-total/)
    assert.deepEqual(totalDe(html), ['Todas as contas (3)', '', '', '40%', '2 h 47 min', '75%', '75%'])
    assert.ok(html.indexOf('data-total') > html.lastIndexOf('data-conta='), 'o total é a última linha')
    // A barra.
    const barra = trecho(html, /<div[^>]*data-barra-metricas[\s\S]*?data-contador[^>]*>[^<]*<\/span>/)
    assert.match(barra, /placeholder="Buscar conta…"/)
    assert.match(barra, /data-filtro="plataforma"[\s\S]*data-filtro="conta"[\s\S]*data-filtro="data"[\s\S]*data-layout="plataforma,conta,equipe,ia_resposta,tempo,no_prazo,ia_aprovacao"[\s\S]*data-acao="excel"[\s\S]*data-acao="atualizar"/)
    assert.deepEqual([...trecho(barra, /data-filtro="data"[\s\S]*?<\/select>/).matchAll(/<option[^>]*>([^<]+)<\/option>/g)].map((m) => m[1]), ['7 dias', '15 dias', '30 dias', 'Datas específicas'])
    assert.equal(t.estado.escolhaData, '30', 'o padrão é 30 dias')
    assert.match(barra, /data-contador>3 contas</)
    // 15/12/2026: ao lado do "N contas", discreto, o que a tela conta e quantas ficaram de fora.
    assert.match(barra, /<span class="text-xs" title="[^"]+" data-so-agente>Só as contas em que o agente responde sozinho · 9 fora<\/span>\s*<span[^>]*data-contador/)
    assert.deepEqual([...trecho(barra, /data-filtro="plataforma"[\s\S]*?<\/select>/).matchAll(/<option[^>]*>([^<]+)<\/option>/g)].map((m) => m[1]), ['Plataforma', 'Amazon', 'ML', 'Shopee'])
    assert.doesNotMatch(barra, /data-campo="de"|Aplicar/, 'De/Até só com "Datas específicas"')

    // Plataforma: só as dela; o total e o contador seguem a tela.
    t.estado.plataforma = 'shopee'
    html = await t.html()
    assert.deepEqual(linhasDe(html).map((l) => l[0]), ['i-kia'])
    assert.equal(totalDe(html)[0], 'Todas as contas (1)')
    assert.match(html, /data-contador>1 conta</)
    assert.deepEqual([...trecho(html, /data-filtro="conta"[\s\S]*?<\/select>/).matchAll(/<option[^>]*>([^<]+)<\/option>/g)].map((m) => m[1]), ['Conta', 'Kia'])
    // A conta de outra plataforma sai da escolha.
    t.estado.plataforma = ''
    t.estado.conta = 'i-mega'
    await esperar()
    t.estado.plataforma = 'shopee'
    await esperar()
    assert.equal(t.estado.conta, '')
    t.estado.plataforma = ''
    // A busca (sem acento): conta, plataforma ou equipe.
    t.estado.busca = 'israel'
    assert.deepEqual(t.estado.naTela.map((l) => l.integration_id), ['i-mega'])
    // M-762: a busca acha a plataforma pelo nome do cadastro ("ML").
    t.estado.busca = 'ml'
    assert.deepEqual(t.estado.naTela.map((l) => l.integration_id), ['i-mega'])
    t.estado.busca = ''
    // O "Filtrar" do Layout em todas as colunas: desmarca a Equipe "(em branco)".
    assert.deepEqual(Object.keys(t.estado.opcoes).sort(), M.COLUNAS.map((c) => c.chave).sort(), 'Filtrar em todas as colunas')
    assert.deepEqual(t.estado.opcoes.equipe.map((o) => o.rotulo), ['Israel', 'Londres', '(em branco)'])
    t.estado.filtrar('equipe', [''])
    assert.deepEqual(t.estado.naTela.map((l) => l.integration_id), ['i-mega', 'i-kia'])
    t.estado.filtrar('ia_resposta', ['10%'])
    assert.deepEqual(t.estado.naTela.map((l) => l.integration_id), ['i-kia'])
    t.estado.filtrar('equipe', [])
    t.estado.filtrar('ia_resposta', [])
    assert.equal(t.estado.naTela.length, 3)
    // A coluna escondida pelo Layout some do cabeçalho e das linhas; o "Todas as contas" vai para a
    // primeira coluna de texto que sobrar.
    t.estado.colunasOcultas = ['plataforma', 'equipe']
    html = await t.html()
    const semPlataforma = [...trecho(html, /<thead[\s\S]*?<\/thead>/).matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1])
    assert.deepEqual(semPlataforma, ['Conta', 'IA resposta', 'Tempo de resposta', 'Resposta no prazo', 'IA aprovação'])
    assert.deepEqual(totalDe(html), ['Todas as contas (3)', '40%', '2 h 47 min', '75%', '75%'])
    await esperar()
    assert.equal(localStorage.getItem('atendimento.metricas.colunasOcultas'), 'plataforma,equipe', 'fica neste navegador')

    // O Excel: o que está na tela (as colunas visíveis e as linhas filtradas, com o total).
    t.estado.plataforma = 'ml'
    t.estado.baixarExcel()
    assert.equal(t.baixados.length, 1)
    assert.match(t.baixados[0].nome, /^atendimento-metricas-\d{4}-\d{2}-\d{2}\.csv$/)
    const csv = (await t.baixados[0].blob.text()).replace(/^﻿/, '').split('\n')
    assert.deepEqual(csv, [
      '"Conta","IA resposta","Tempo de resposta","Resposta no prazo","IA aprovação"',
      '"Marquezini","10%","26 min","100%","—"',
      '"Todas as contas (1)","10%","26 min","100%","—"',
    ])
    t.estado.plataforma = ''
    t.estado.colunasOcultas = []

    // A Data: 7 dias relê; "Datas específicas" espera o Aplicar; datas erradas não chamam.
    t.estado.escolhaData = '7'
    t.estado.mudarData()
    await esperar()
    assert.equal(t.chamadas.at(-1), M.ROTAS.contas({ dias: 7 }))
    const antes = t.chamadas.length
    t.estado.escolhaData = 'datas'
    t.estado.mudarData()
    await esperar()
    assert.equal(t.chamadas.length, antes, 'escolher "Datas específicas" não relê')
    html = await t.html()
    assert.match(html, /data-campo="de"[\s\S]*data-campo="ate"[\s\S]*data-acao="aplicar-datas"[^>]*>Aplicar</)
    t.estado.de = '2026-12-09'
    t.estado.ate = '2026-12-01'
    t.estado.aplicarDatas()
    await esperar()
    assert.equal(t.chamadas.length, antes)
    assert.match(await t.html(), /data-erro-datas>A data Até vem antes da De\.</)
    t.estado.de = '2026-12-01'
    t.estado.ate = '2026-12-09'
    t.estado.aplicarDatas()
    await esperar()
    assert.equal(t.chamadas.at(-1), '/api/atendimento/metricas/equipes?de=2026-12-01&ate=2026-12-09')
    assert.equal(t.estado.problemaData, null)
    // De volta aos 30 dias.
    t.estado.escolhaData = '30'
    t.estado.mudarData()
    await esperar()
    assert.equal(t.chamadas.at(-1), M.ROTAS.contas({ dias: 30 }))
    // Atualizar relê o mesmo período.
    t.estado.atualizar()
    await esperar()
    assert.equal(t.chamadas.at(-1), M.ROTAS.contas({ dias: 30 }))
  }

  // ── sem conta com movimento
  {
    const t = montar({ admin: true, respostas: { '/api/atendimento/metricas/equipes': { ...CONTAS, lojas: [], contas_fora: 0 } } })
    await t.montar()
    const html = await t.html()
    assert.match(html, /Nenhuma conta com movimento no período\./)
    assert.doesNotMatch(html, /data-total/)
    assert.match(html, /data-contador>0 contas</)
    // Nenhuma conta de fora: o aviso sem o número.
    assert.match(html, /data-so-agente>Só as contas em que o agente responde sozinho</)
  }

  // ── quem não é admin: só a tabela das contas de sempre, sem chamar a rota de admin
  const LOJAS_TEMPO = {
    dias: 30,
    lojas: [
      { integration_id: 'i-kia', conta: 'Kia', plataforma: 'shopee', recebidas: 40, respondidas: 38, mediana_primeira_resposta_min: 12, p90_primeira_resposta_min: 90, pct_no_prazo: 92.4 },
      { integration_id: 'i-mega', conta: 'Marquezini', plataforma: 'ml', recebidas: 10, respondidas: 6, mediana_primeira_resposta_min: 300, p90_primeira_resposta_min: 900, pct_no_prazo: 55 },
    ],
  }
  {
    const t = montar({ admin: false, respostas: { '/api/atendimento/metricas': LOJAS_TEMPO } })
    await t.montar()
    assert.deepEqual(t.chamadas, [M.ROTAS.lojas(30)])
    const html = await t.html()
    assert.doesNotMatch(html, /data-tabela-contas|data-acao="excel"|data-layout|Datas específicas|data-contador|data-so-agente/)
    const tabela = trecho(html, /<section[^>]*data-lojas-tempo[\s\S]*?<\/section>/)
    assert.match(tabela, /Esperas[\s\S]*Respondidas[\s\S]*Tempo típico[\s\S]*9 em 10 até[\s\S]*No prazo/)
    assert.ok(tabela.indexOf('Marquezini') < tabela.indexOf('Kia'), 'a pior no prazo primeiro')
    // A Data (7, 15, 30) vale para ele também.
    t.estado.escolhaData = '7'
    t.estado.mudarData()
    await esperar()
    assert.equal(t.chamadas.at(-1), M.ROTAS.lojas(7))
  }

  // ── o admin que leva 403 (o papel mudou): cai na tabela de sempre, sem erro
  {
    const t = montar({
      admin: true,
      respostas: { '/api/atendimento/metricas': LOJAS_TEMPO, '/api/atendimento/metricas/equipes': proibido(403, 'admin_only') },
    })
    await t.montar()
    assert.equal(t.estado.visaoAdmin, false)
    assert.equal(t.estado.erro, null, 'o 403 não é erro')
    assert.deepEqual(t.chamadas, [M.ROTAS.contas({ dias: 30 }), M.ROTAS.lojas(30)])
    const html = await t.html()
    assert.match(html, /data-lojas-tempo/)
    assert.doesNotMatch(html, /data-tabela-contas|Não consegui/)
    // Outro erro (o servidor caiu) aparece.
    const quebrado = montar({ admin: true, respostas: { '/api/atendimento/metricas/equipes': Object.assign(new Error('HTTP 500'), { statusCode: 500 }) } })
    await quebrado.montar()
    assert.match(await quebrado.html(), /Não consegui carregar as métricas[\s\S]*tentar de novo/)
  }
  console.log('ok — atendimento-metricas')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
