// Run from apps/web: node tests/marketing-horarios-sfc.cjs
//
// Conferência › Horário (M-428, 04/12/2026): components/MarketingHorarios.vue, nas 4 plataformas.
//
// Trava o que a tela promete:
//  - a tabela Conta | Centro de custo | Saldo Ads com as contas de /horarios?platform=, com o nome e
//    a ordem do servidor, e o filtro dos centros marcados (a prop `centros`);
//  - o clique escolhe a conta, uma por plataforma; sem escolha (ou com ela escondida), a 1ª da lista;
//    o link guarda a escolhida (?horario=);
//  - conta sem horário: o mapa com "—", sem a frase e sem gravar;
//  - o que a barra usa (M-427): o evento `contas` e a função `ler`;
//  - o mapa 7×24 com as mesmas cores e a mesma dica de antes, sem a legenda;
//  - o clique liga/desliga a hora com o mesmo PUT de antes (a lista inteira, uma janela de 1 h por
//    célula), a tela muda na hora e os PUTs saem em fila; 23h vai até a meia-noite com fim 0 (o
//    servidor recusa 24);
//  - só quem tem marketing:edit clica (o PUT pede edit).
// Só dados FALSOS aqui; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileTemplate, compileScript } = require('vue/compiler-sfc')
const { renderToString } = require('vue/server-renderer')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

// ---------------------------------------------------------------- SFC compila
const ARQUIVO = path.join(__dirname, '..', 'components/MarketingHorarios.vue')
const fonte = fs.readFileSync(ARQUIVO, 'utf8')
const { descriptor, errors } = parse(fonte, { filename: ARQUIVO })
assert.deepEqual(errors, [], 'SFC parseia')
const compilado = compileTemplate({ source: descriptor.template.content, filename: ARQUIVO, id: 'horarios-check' })
assert.deepEqual(compilado.errors, [], 'template compila')
const render = (() => {
  const mod = {}
  new Function('exports', 'require', transpile(compilado.code))(mod, require)
  return mod.render
})()
compileScript(descriptor, { id: 'horarios-check' })
const script = descriptor.scriptSetup.content
const tpl = descriptor.template.content

// ---------------------------------------------------------------- higiene estática
for (const trecho of [
  '`/api/marketing/horarios?platform=${props.plataforma}`',
  '`/api/marketing/schedules/${id}`)',
  '`/api/marketing/schedules/${id}/heatmap`',
  '`/api/marketing/schedules/${id}`, {\n        method: \'PUT\',\n        body: blocks,',
]) assert.ok(script.includes(trecho), `endpoint: ${trecho}`)
assert.match(script, /const canEdit = useCan\('marketing', 'edit'\)/, 'clique atrás de marketing:edit (o PUT pede edit)')
// O que a M-427 usa: os centros marcados (a mesma prop da tabela do Resumo), a contagem e o reler.
// M-1001: os centros marcados (o nome e, com o /api/segments, o id da raiz), não mais só os ids.
assert.match(script, /  centros\?: \{ nome: string; segmentId\?: string \}\[\]\n\}>\(\)/)
assert.match(script, /defineEmits<\{ contas: \[total: number \| null\] \}>\(\)/)
assert.match(script, /defineExpose\(\{ ler \}\)/)
assert.ok(!/localStorage|sessionStorage|document\.cookie/.test(script + tpl), 'sem armazenamento do navegador')
{
  // O que ficou com as abas removidas não volta por aqui (comentário não conta).
  const codigo = script.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
  const tela = tpl.replace(/<!--[\s\S]*?-->/g, '')
  for (const fora of [
    '/schedule`', 'schedule_enabled', 'override', 'flash', 'credit', 'trigger', 'timeseries', 'metrics/summary',
    'agent/status', '/commands', 'setInterval', 'PATCH',
  ]) assert.ok(!codigo.includes(fora), `código sem: ${fora}`)
  for (const fora of [
    'Agenda automática', 'Pausar agora', 'Ligar agora', 'Voltar ao automático', 'Oferta Relâmpago', 'Duplicar',
    'Alertas de crédito', 'Últimos', 'Evolução', 'Executor local', 'rodar ciclo agora',
  ]) assert.ok(!tela.includes(fora), `tela sem: ${fora}`)
}
{
  // O quadro vermelho do dono: título, botões de segmento, lista antiga, legenda e frases.
  const tela = tpl.replace(/<!--[\s\S]*?-->/g, '')
  for (const fora of [
    'Horários dos anúncios', 'Clock', 'escolha o segmento', 'abas-padrao', 'Contas de', 'ACOS', 'Ligado, sem dados',
    'Desligado', 'saldo lido', 'sem leitura', 'robô do Mac', '<h2',
  ]) assert.ok(!tela.includes(fora), `saiu: ${fora}`)
}
// A tabela no padrão: 420px, uma moldura, Centro de custo com 140px e Saldo Ads com 110px; o mapa a 24px.
assert.match(tpl, /class="flex flex-col gap-6 lg:flex-row lg:items-start"/)
assert.match(tpl, /rounded border-\[0\.75px\] lg:w-\[420px\]">\s*<table class="tabela-padrao w-full table-fixed /)
assert.match(tpl, /<th class="w-\[140px\][^>]*>Centro de custo<\/th>\s*<th class="w-\[110px\][^>]*>Saldo Ads<\/th>/)
// Celular: a grade (24 colunas) rola pro lado.
assert.match(tpl, /<div v-else class="overflow-x-auto">\s*<table /, 'grade dentro de overflow-x-auto')
// Cor fixa de texto sempre com a variante do escuro.
for (const m of tpl.matchAll(/(?<!dark:)\btext-(?:emerald|red|amber|sky)-\d00\b(?![^"]*dark:)/g)) {
  assert.fail(`cor sem dark: perto de "${tpl.slice(m.index - 40, m.index + 40)}"`)
}
// As classes das células por extenso (o Tailwind só gera o que lê no componente).
for (const cls of [
  'bg-muted', 'bg-sky-400/60', 'bg-emerald-500/80', 'bg-amber-400/80', 'bg-red-500/80',
  'hover:bg-muted-foreground/30', 'hover:bg-sky-500/80', 'hover:bg-emerald-500', 'hover:bg-amber-500', 'hover:bg-red-600',
]) assert.ok(script.includes(`'${cls}'`), `classe por extenso: ${cls}`)

// ---------------------------------------------------------------- script setup com tudo falso
const semImports = (s) => s.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
const ICONES = ['AlertTriangle', 'Loader2']
const apiError = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/apiError.ts'), 'utf8')))(apiError)
const RETORNO = `return {
  props, DIAS, canEdit,
  contas, erroContas, lerContas, linhas, total, conta, contaId, chave, escolherConta, ler, fmtMoney, corSaldo,
  schedules, heatmap, mapaDe, erroMapa, carregarMapa, mapaPronto, scheduleSet, alvoAcos,
  heatmapCellClass, heatmapTooltip, toggleScheduleCell, salvando,
}`
// Uma página aberta: o <script> comum (a fila de gravação) vale para todas as telas montadas nela.
const abrirPagina = () => new Function(`${transpile(descriptor.script.content, ts.ModuleKind.ESNext)}
return async function (
  computed, onBeforeUnmount, onMounted, ref, watch,
  useApi, useToasts, useCan, useRoute, useRouter, useState, apiErrMsg, defineProps, defineEmits, defineExpose,
  ${ICONES.join(', ')},
) {
${transpile(semImports(script), ts.ModuleKind.ESNext)}
${RETORNO}
}`)()

const esperar = () => new Promise(setImmediate)
const esperarTudo = async () => { for (let i = 0; i < 6; i++) await esperar() }
/** Promessa segurada: a resposta chega quando o teste mandar. */
function segurada() {
  let resolve, reject
  const p = new Promise((res, rej) => { resolve = res; reject = rej })
  return { p, resolve, reject }
}

// Contas de mentira, como o servidor manda (nome da Conferência, A–Z; os ids são uuid na vida real).
const CELULAR = { id: 'c-celular', nome: 'Celular' }
const ELETRO = { id: 'c-eletro', nome: 'Eletro' }
const MALA = { id: 'c-mala', nome: 'Mala' }
// Os centros marcados no Layout, como o MarketingConferencia manda (M-1001): o nome e o id da raiz.
const marcados = (...cs) => cs.map((c) => ({ nome: c.nome, segmentId: c.id }))
const CONTAS = {
  shopee: [
    { horario_id: 'aguiar', nome: 'Aguiar', centros: [CELULAR, ELETRO], saldo: 4192.51 },
    { horario_id: 'atlas', nome: 'Atlas', centros: [CELULAR, ELETRO], saldo: 2952.62 },
    { horario_id: null, nome: 'Eron', centros: [CELULAR, ELETRO], saldo: null },
    { horario_id: 'fiore', nome: 'Fiore', centros: [CELULAR, ELETRO], saldo: 3518.57 },
    { horario_id: 'kfa', nome: 'KFA', centros: [MALA], saldo: 5495.03 },
    { horario_id: 'victor', nome: 'Victor', centros: [CELULAR, ELETRO], saldo: 0 },
  ],
  ml: [
    { horario_id: 'ml-forpaper', nome: 'Forpaper', centros: [MALA], saldo: null },
    { horario_id: 'ml-kfa', nome: 'KFA', centros: [MALA], saldo: null },
  ],
  amazon: [{ horario_id: null, nome: 'Kia', centros: [CELULAR], saldo: null }],
  tiktok: [{ horario_id: null, nome: 'Jlas', centros: [CELULAR], saldo: null }],
}
// aguiar: seg 18–22 (4 h) e dom 22→2 (vira a meia-noite: 22, 23, 0, 1).
const SCHEDULES = {
  aguiar: [
    { id: 's1', account_id: 'aguiar', day_of_week: 0, start_hour: 18, end_hour: 22 },
    { id: 's2', account_id: 'aguiar', day_of_week: 6, start_hour: 22, end_hour: 2 },
  ],
  atlas: [{ id: 's3', account_id: 'atlas', day_of_week: 1, start_hour: 9, end_hour: 10 }],
}
const HEATMAPS = {
  aguiar: {
    acos_target: 10,
    cells: {
      '0-18': { spend: 5, revenue: 100, impressions: 1234, acos: 5 },
      '0-19': { spend: 12, revenue: 100, impressions: 10, acos: 12 },
      '0-20': { spend: 30, revenue: 100, impressions: 10, acos: 30 },
      '0-21': { spend: 1, revenue: 0, impressions: 3, acos: null },
      '1-5': { spend: 2, revenue: 100, impressions: 1, acos: 2 },
    },
  },
}

// O "servidor" guarda o que o PUT mandou (como o replace_schedules).
async function montar({
  plataforma = 'shopee', canEdit = true, query = {}, contas = CONTAS, schedules = SCHEDULES, heatmaps = HEATMAPS,
  put, nuxt = new Map(), contasErro, mapaErro, centros, pagina = abrirPagina(),
} = {}) {
  const calls = []
  const toastLog = []
  const routerCalls = []
  const montados = []
  const desmontados = []
  const totais = []
  let exposto
  const route = { query: { ...query } }
  const servidor = Object.fromEntries(Object.entries(schedules).map(([k, v]) => [k, typeof v === 'function' ? v : JSON.parse(JSON.stringify(v))]))
  let seq = 0
  const api = (url, opts = {}) => {
    calls.push({ url, opts })
    const m = opts.method || 'GET'
    const acc = /^\/api\/marketing\/horarios\?platform=(\w+)$/.exec(url)
    if (m === 'GET' && acc) {
      const corpo = (l) => ({ plataforma: acc[1], contas: JSON.parse(JSON.stringify(l)) })
      if (contasErro) return contasErro(acc[1]).then(corpo)
      const l = contas[acc[1]]
      return typeof l === 'function' ? l().then(corpo) : Promise.resolve(corpo(l))
    }
    const hm = /^\/api\/marketing\/schedules\/([^/]+)\/heatmap$/.exec(url)
    if (m === 'GET' && hm) {
      if (mapaErro) return mapaErro(hm[1], 'heatmap')
      const h = heatmaps[hm[1]]
      if (typeof h === 'function') return h()
      return Promise.resolve(JSON.parse(JSON.stringify(h ?? { acos_target: 7, cells: {} })))
    }
    const sc = /^\/api\/marketing\/schedules\/([^/]+)$/.exec(url)
    if (m === 'GET' && sc) {
      if (mapaErro) return mapaErro(sc[1], 'schedules')
      const s = servidor[sc[1]]
      if (typeof s === 'function') return s()
      return Promise.resolve(JSON.parse(JSON.stringify(s ?? [])))
    }
    if (m === 'PUT' && sc) {
      // O ScheduleIn do servidor: dia 0–6, início e fim 0–23 (fim 24 = 422).
      for (const b of opts.body) {
        if (!(b.day_of_week >= 0 && b.day_of_week <= 6 && b.start_hour >= 0 && b.start_hour <= 23 && b.end_hour >= 0 && b.end_hour <= 23)) {
          return Promise.reject({ statusCode: 422, data: { detail: [{ loc: ['body', 0, 'end_hour'], msg: 'Input should be less than or equal to 23' }] } })
        }
      }
      const salvar = () => {
        servidor[sc[1]] = opts.body.map((b) => ({ id: `srv-${++seq}`, account_id: sc[1], ...b }))
        return JSON.parse(JSON.stringify(servidor[sc[1]]))
      }
      if (put) return put(sc[1], opts.body, salvar)
      return Promise.resolve(salvar())
    }
    return Promise.reject(new Error(`api falso não conhece ${m} ${url}`))
  }
  const f = (kind) => (...a) => toastLog.push([kind, ...a])
  const toasts = { success: f('success'), error: f('error'), warning: f('warning'), info: f('info') }
  const props = Vue.reactive({ plataforma, centros })
  const s = await pagina(
    Vue.computed, (fn) => desmontados.push(fn), (fn) => montados.push(fn), Vue.ref, Vue.watch,
    () => ({ api }), () => toasts,
    (recurso, acao) => {
      assert.equal(recurso, 'marketing')
      return Vue.ref(acao === 'edit' ? canEdit : true)
    },
    () => route,
    () => ({ replace: (alvo) => { routerCalls.push(alvo); route.query = { ...alvo.query }; return Promise.resolve() } }),
    (chave, ini) => {
      if (!nuxt.has(chave)) nuxt.set(chave, Vue.ref(ini()))
      return nuxt.get(chave)
    },
    apiError.apiErrMsg,
    () => props,
    () => (evento, n) => { assert.equal(evento, 'contas'); totais.push(n) },
    (o) => { exposto = o },
    ...ICONES.map((n) => ({ name: n })),
  )
  for (const fn of montados) fn()
  await esperarTudo()
  return { s, props, calls, toastLog, routerCalls, route, servidor, nuxt, totais, exposto, desmontar: () => desmontados.forEach((fn) => fn()) }
}
const urls = (calls) => calls.map((c) => `${c.opts?.method || 'GET'} ${c.url}`)
const abrir = (t, nome) => t.s.escolherConta(t.s.linhas.value.find((c) => c.nome === nome))
const puts = (calls) => calls.filter((c) => c.opts?.method === 'PUT')

/** As linhas da tabela: nome, centros, saldo (NBSP → espaço), se está em vermelho e se é a escolhida. */
function linhas(html) {
  return [...html.matchAll(/<tr class="([^"]*)" aria-selected="(true|false)">(.*?)<\/tr>/g)].map((m) => {
    const [conta, centro, saldo] = [...m[3].matchAll(/<td[^>]*>(.*?)<\/td>/g)].map((c) => c[1].replace(/<[^>]*>/g, '').replace(/\u00a0/g, ' '))
    const escolhida = m[2] === 'true'
    assert.equal(m[1].includes('bg-[hsl(var(--tema-cabecalho))] font-semibold'), escolhida, 'a escolhida no fundo do cabeçalho, letra 600')
    return [conta, centro, saldo, /text-red-600/.test(m[3]) && 'vermelho', escolhida && 'escolhida'].filter(Boolean).join(' | ')
  })
}
const texto = (html) => html.replace(/<!--.*?-->/g, '').replace(/<[^>]*>/g, ' ').replace(/[\s\u00a0]+/g, ' ').trim()

/** A tela inteira, renderizada (SSR) com o estado do componente. */
function renderizar(t) {
  const estado = {
    ...t.s,
    plataforma: Vue.computed(() => t.props.plataforma),
  }
  const app = Vue.createSSRApp({ setup: () => estado, render })
  for (const n of ICONES) app.component(n, { render: () => Vue.h('svg', { 'data-icone': n }) })
  return renderToString(app)
}

async function run() {
  // Shopee: as contas na ordem do servidor, com o nome da Conferência, todos os centros e o saldo. Abre
  // na 1ª, sem escrever no link, e lê as janelas e as cores dela.
  {
    const t = await montar()
    const { s } = t
    assert.deepEqual(urls(t.calls), [
      'GET /api/marketing/horarios?platform=shopee',
      'GET /api/marketing/schedules/aguiar',
      'GET /api/marketing/schedules/aguiar/heatmap',
    ])
    assert.deepEqual(t.routerCalls, [], 'abrir não escreve na URL')
    const html = await renderizar(t)
    assert.deepEqual(linhas(html), [
      'Aguiar | Celular, Eletro | R$ 4.192,51 | escolhida',
      'Atlas | Celular, Eletro | R$ 2.952,62',
      'Eron | Celular, Eletro | —',
      'Fiore | Celular, Eletro | R$ 3.518,57',
      'KFA | Mala | R$ 5.495,03',
      'Victor | Celular, Eletro | R$ 0,00 | vermelho',
    ])
    assert.match(texto(html), /^Conta Centro de custo Saldo Ads Aguiar /)
    assert.ok(texto(html).includes('Aguiar Saldo Ads R$ 4.192,51 · clique nas horas para ligar/desligar 0 1 2'), 'em cima do mapa')

    // A grade: seg 18–21 ligadas (fim 22 fora); dom 22→2 vira a meia-noite.
    const set = s.scheduleSet.value
    for (const k of ['0-18', '0-19', '0-20', '0-21', '6-22', '6-23', '6-0', '6-1']) assert.ok(set.has(k), `ligada: ${k}`)
    for (const k of ['0-17', '0-22', '6-2', '6-21', '1-5']) assert.ok(!set.has(k), `desligada: ${k}`)
    assert.equal(set.size, 8)

    // Cores pelo ACOS (alvo 10): <10 verde, <15 âmbar, senão vermelho; ligada sem
    // dado azul; desligada cinza (mesmo com dado).
    const cor = (d, h) => s.heatmapCellClass(d, h)
    assert.equal(cor(0, 18), 'bg-emerald-500/80 hover:bg-emerald-500 cursor-pointer')
    assert.equal(cor(0, 19), 'bg-amber-400/80 hover:bg-amber-500 cursor-pointer')
    assert.equal(cor(0, 20), 'bg-red-500/80 hover:bg-red-600 cursor-pointer')
    assert.equal(cor(0, 21), 'bg-sky-400/60 hover:bg-sky-500/80 cursor-pointer', 'ACOS nulo = ligado sem dados')
    assert.equal(cor(6, 23), 'bg-sky-400/60 hover:bg-sky-500/80 cursor-pointer', 'sem célula = ligado sem dados')
    assert.equal(cor(1, 5), 'bg-muted hover:bg-muted-foreground/30 cursor-pointer', 'desligada fica cinza')
    assert.equal(s.alvoAcos.value, 10)

    // Dica: dia, hora, ligado/desligado e os números (ou "sem dados").
    const dica = s.heatmapTooltip(0, 18).split('\n')
    assert.equal(dica[0], 'Seg 18:00 — ligado')
    assert.equal(dica[1], 'ACOS: 5.0%')
    assert.match(dica[2], /^Gasto: R\$\s?5,00$/)
    assert.match(dica[3], /^Faturamento: R\$\s?100,00$/)
    assert.equal(dica[4], 'Impressões: 1.234')
    assert.deepEqual(s.heatmapTooltip(6, 3).split('\n'), ['Dom 3:00 — desligado', 'Sem dados nesse horário'])
    assert.equal(s.heatmapTooltip(0, 21).split('\n')[1], 'ACOS: —')

    // A tela: 7 × 24 botões.
    assert.equal((html.match(/<button type="button" class="block size-6 rounded/g) || []).length, 7 * 24, '168 células')
    assert.equal((html.match(/aria-pressed="true"/g) || []).length, 8, '8 horas ligadas')
    for (const d of ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']) assert.ok(html.includes(`>${d}</th>`), `linha ${d}`)
    assert.ok(!html.includes('aria-disabled'), 'quem edita clica')

    // Clique liga uma hora: o mesmo PUT da aba antiga, com TODAS as horas ligadas,
    // 1 h por célula; a tela muda antes da resposta.
    const p = s.toggleScheduleCell(2, 10)
    assert.ok(s.scheduleSet.value.has('2-10'), 'liga na hora')
    await p
    const [put1] = puts(t.calls)
    assert.equal(put1.url, '/api/marketing/schedules/aguiar')
    assert.equal(put1.opts.method, 'PUT')
    const celulas = (body) => body.map((b) => `${b.day_of_week}-${b.start_hour}`).sort()
    assert.deepEqual(celulas(put1.opts.body), ['0-18', '0-19', '0-20', '0-21', '2-10', '6-0', '6-1', '6-22', '6-23'])
    for (const b of put1.opts.body) assert.equal(b.end_hour, (b.start_hour + 1) % 24, '1 h por célula')
    assert.deepEqual(Object.keys(put1.opts.body[0]).sort(), ['day_of_week', 'end_hour', 'start_hour'], 'mesmo corpo da aba antiga')
    assert.ok(s.schedules.value.every((x) => x.id.startsWith('srv-')), 'a resposta do servidor entra na tela')
    assert.ok(s.scheduleSet.value.has('2-10'))
    assert.equal(s.salvando.value, 0)

    // Clique desliga.
    await s.toggleScheduleCell(0, 18)
    assert.ok(!celulas(puts(t.calls)[1].opts.body).includes('0-18'), 'desligou 0-18')
    assert.ok(!s.scheduleSet.value.has('0-18'))

    // 23h liga com fim 0 (vira a meia-noite): o servidor aceita, e a tela relê como só 23h.
    // Com dom 23h já ligada (veio do 22→2), salvar qualquer coisa não pode dar 422.
    await s.toggleScheduleCell(3, 23)
    const put3 = puts(t.calls)[2]
    assert.ok(put3.opts.body.some((b) => b.day_of_week === 3 && b.start_hour === 23 && b.end_hour === 0), '23h → fim 0')
    assert.ok(put3.opts.body.every((b) => b.end_hour >= 0 && b.end_hour <= 23), 'nenhum fim 24')
    assert.equal(t.toastLog.length, 0, 'nenhum erro')
    assert.ok(s.scheduleSet.value.has('3-23'))
    assert.ok(!s.scheduleSet.value.has('3-0'), '23h não liga a meia-noite')

    // Clique em outra conta: fica escolhida, vai pro link e lê o mapa dela.
    abrir(t, 'Atlas')
    await esperarTudo()
    assert.equal(s.conta.value.nome, 'Atlas')
    assert.deepEqual(t.routerCalls.at(-1), { query: { horario: 'atlas' } })
    assert.deepEqual(urls(t.calls).slice(-2), ['GET /api/marketing/schedules/atlas', 'GET /api/marketing/schedules/atlas/heatmap'])
    assert.deepEqual([...s.scheduleSet.value], ['1-9'])
    assert.equal(s.alvoAcos.value, 7, 'alvo do heatmap da conta')
  }

  // Conta sem horário: 7 × 24 "—", sem a frase, sem pedir o mapa e sem gravar. Assim é a Amazon e o TikTok.
  {
    const t = await montar()
    abrir(t, 'Eron')
    await esperarTudo()
    assert.deepEqual(t.routerCalls.at(-1), { query: { horario: 'Eron' } }, 'sem id, o link guarda o nome')
    const tracos = async (x, nome) => {
      const html = await renderizar(x)
      assert.equal((html.match(/<span class="block size-6 text-center leading-6">—<\/span>/g) || []).length, 7 * 24, nome)
      assert.ok(!html.includes('size-6 rounded') && !html.includes('clique nas horas'), nome)
      await x.s.toggleScheduleCell(0, 1)
      assert.equal(puts(x.calls).length, 0, `${nome}: sem gravar`)
      return html
    }
    await tracos(t, 'Eron')
    assert.equal(urls(t.calls).filter((u) => u.includes('/schedules/')).length, 2, 'só o mapa da 1ª')
    for (const [plataforma, linha] of [['amazon', 'Kia | Celular | — | escolhida'], ['tiktok', 'Jlas | Celular | — | escolhida']]) {
      const x = await montar({ plataforma })
      const html = await tracos(x, plataforma)
      assert.deepEqual(linhas(html), [linha])
      assert.ok(texto(html).startsWith('Conta Centro de custo'))
      assert.deepEqual(urls(x.calls), [`GET /api/marketing/horarios?platform=${plataforma}`])
    }
  }

  // Layout (a prop `centros`): só as contas com um dos centros marcados; a escolhida escondida dá lugar à
  // 1ª da lista e volta com o centro dela. O evento `contas` diz quantas estão à vista.
  {
    const t = await montar()
    const { s, props } = t
    const nomes = () => s.linhas.value.map((c) => c.nome)
    abrir(t, 'Fiore')
    props.centros = marcados(MALA)
    await esperarTudo()
    assert.deepEqual([nomes(), s.conta.value.nome], [['KFA'], 'KFA'])
    // O link vai junto: o F5 abre a conta que está na tela, não a escondida.
    assert.equal(t.route.query.horario, 'kfa')
    assert.deepEqual(urls(t.calls).slice(-2), ['GET /api/marketing/schedules/kfa', 'GET /api/marketing/schedules/kfa/heatmap'])
    assert.ok(linhas(await renderizar(t))[0].startsWith('KFA | Mala'))
    props.centros = marcados(ELETRO, MALA)
    await esperarTudo()
    assert.deepEqual([s.conta.value.nome, t.route.query.horario], ['Fiore', 'fiore'])
    // M-1001: sem o id (quem não lê o /api/segments), pelo nome, sem olhar maiúsculas e acentos; com o
    // id, vale o id (o nome do botão pode ser outro).
    props.centros = [{ nome: 'MALA', segmentId: '' }]
    await esperarTudo()
    assert.deepEqual(nomes(), ['KFA'])
    props.centros = [{ nome: 'eletro' }]
    await esperarTudo()
    assert.deepEqual(nomes(), ['Aguiar', 'Atlas', 'Eron', 'Fiore', 'Victor'])
    props.centros = [{ nome: 'Malas e bolsas', segmentId: 'c-mala' }]
    await esperarTudo()
    assert.deepEqual(nomes(), ['KFA'])
    props.centros = [{ nome: 'Mala', segmentId: 'c-outro' }]
    await esperarTudo()
    assert.deepEqual(nomes(), [])
    props.centros = marcados(ELETRO, MALA)
    await esperarTudo()
    props.centros = []
    await esperarTudo()
    const html = await renderizar(t)
    assert.match(texto(html), /^Conta Centro de custo Saldo Ads Nenhuma conta\.$/, 'nenhum centro marcado: nem conta nem mapa')
    props.centros = undefined
    await esperarTudo()
    assert.equal(nomes().length, 6, 'sem a prop: todos os centros')
    assert.deepEqual(t.totais, [null, 6, 1, 6, 1, 5, 1, 0, 6, 0, 6])
    // Voltar ao Horário com a escolhida escondida: o link também é o da conta à vista.
    const volta = await montar({ centros: marcados(MALA), nuxt: t.nuxt })
    assert.deepEqual([volta.s.conta.value.nome, volta.route.query.horario], ['KFA', 'kfa'])
    // Sem conta escolhida, o Layout não escreve no link.
    const sem = await montar()
    sem.props.centros = marcados(MALA)
    await esperarTudo()
    assert.deepEqual(sem.routerCalls, [])
  }

  // O `ler` (Atualizar): relê as contas e o mapa, na conta escolhida; se falhar, avisa e a lista fica.
  {
    let falhar = false
    const t = await montar({ contasErro: (p) => (falhar ? Promise.reject({ statusCode: 500, message: 'boom' }) : Promise.resolve(CONTAS[p])) })
    abrir(t, 'Atlas')
    await esperarTudo()
    const antes = t.calls.length
    const releu = ['GET /api/marketing/horarios?platform=shopee', 'GET /api/marketing/schedules/atlas', 'GET /api/marketing/schedules/atlas/heatmap']
    await t.exposto.ler()
    await esperarTudo()
    assert.deepEqual(urls(t.calls.slice(antes)).sort(), releu)
    falhar = true
    await t.exposto.ler()
    await esperarTudo()
    assert.deepEqual(t.toastLog, [['error', 'Não consegui atualizar as contas', 'boom']])
    assert.deepEqual([t.s.linhas.value.length, t.s.conta.value.nome, t.s.mapaPronto.value], [6, 'Atlas', true])
  }

  // ?horario= do link manda; inválido cai na escolhida antes; sem ela, na 1ª.
  {
    const abre = async (horario, escolhida) => {
      const nuxt = new Map([['marketing:horarios-conta', Vue.ref({ shopee: escolhida })]])
      return (await montar({ query: { horario, dept: 'mala' }, nuxt })).s.conta.value.nome
    }
    assert.equal(await abre('victor', 'atlas'), 'Victor')
    assert.equal(await abre('Eron'), 'Eron')
    assert.equal(await abre('ml-kfa', 'atlas'), 'Atlas', 'conta de outra plataforma no link')
    assert.equal(await abre('lixo'), 'Aguiar')
  }

  // Uma escolha por plataforma: Shopee → Mercado Livre → Shopee volta na mesma conta, e o link também
  // (a Conferência tira o ?horario= na troca).
  {
    const t = await montar()
    const trocar = async (p) => {
      t.route.query = {}
      t.props.plataforma = p
      await esperarTudo()
    }
    abrir(t, 'Victor')
    await esperarTudo()
    await trocar('ml')
    assert.deepEqual(linhas(await renderizar(t)), ['Forpaper | Mala | — | escolhida', 'KFA | Mala | —'])
    assert.deepEqual(urls(t.calls).slice(-2), ['GET /api/marketing/schedules/ml-forpaper', 'GET /api/marketing/schedules/ml-forpaper/heatmap'])
    assert.deepEqual(t.route.query, {})
    abrir(t, 'KFA')
    await trocar('shopee')
    assert.equal(t.s.conta.value.nome, 'Victor')
    assert.deepEqual(t.route.query, { horario: 'victor' })
    await trocar('ml')
    assert.equal(t.s.conta.value.nome, 'KFA')
    assert.deepEqual(t.totais, [null, 6, null, 2, null, 6, null, 2], 'enquanto lê a outra, sem contagem')
  }

  // Só quem edita clica: sem marketing:edit, nada de PUT e a tela diz por quê.
  {
    const t = await montar({ canEdit: false })
    await t.s.toggleScheduleCell(2, 10)
    assert.equal(puts(t.calls).length, 0, 'sem PUT')
    assert.ok(!t.s.scheduleSet.value.has('2-10'))
    assert.equal(t.s.heatmapCellClass(0, 18), 'bg-emerald-500/80 cursor-default', 'sem hover de clique')
    const html = await renderizar(t)
    assert.ok(html.includes('só quem edita o Marketing liga/desliga'), 'dica pra quem só vê')
    assert.ok(!html.includes('clique nas horas'))
    assert.equal((html.match(/aria-disabled="true"/g) || []).length, 7 * 24)
  }

  // Cliques rápidos: o 2º PUT só sai depois do 1º e leva as duas horas; só a
  // resposta do último entra na tela.
  {
    const fila = []
    const t = await montar({ put: (id, body, salvar) => { const h = segurada(); fila.push({ h, salvar }); return h.p } })
    const a = t.s.toggleScheduleCell(2, 10)
    const b = t.s.toggleScheduleCell(2, 11)
    await esperarTudo()
    assert.equal(puts(t.calls).length, 1, 'um PUT por vez')
    assert.equal(t.s.salvando.value, 2)
    assert.ok(t.s.scheduleSet.value.has('2-10') && t.s.scheduleSet.value.has('2-11'), 'as duas já na tela')
    fila[0].h.resolve(fila[0].salvar())
    await esperarTudo()
    assert.equal(puts(t.calls).length, 2)
    assert.ok(t.s.scheduleSet.value.has('2-11'), 'resposta do 1º não apaga o 2º clique')
    const corpo2 = puts(t.calls)[1].opts.body.map((x) => `${x.day_of_week}-${x.start_hour}`)
    assert.ok(corpo2.includes('2-10') && corpo2.includes('2-11'), 'o 2º leva as duas')
    fila[1].h.resolve(fila[1].salvar())
    await Promise.all([a, b])
    assert.equal(t.s.salvando.value, 0)
    assert.deepEqual(t.servidor.aguiar.map((x) => `${x.day_of_week}-${x.start_hour}`).sort(),
      [...t.s.scheduleSet.value].sort(), 'tela = servidor')
  }

  // PUT falhou: avisa e a tela volta ao que está salvo.
  {
    const t = await montar({ put: () => Promise.reject({ statusCode: 403, data: { detail: { code: 'forbidden' } } }) })
    await t.s.toggleScheduleCell(2, 10)
    await esperarTudo()
    assert.deepEqual(t.toastLog, [['error', 'Não consegui salvar o horário', 'forbidden']])
    assert.ok(!t.s.scheduleSet.value.has('2-10'), 'voltou ao servidor')
    assert.equal(urls(t.calls).filter((u) => u === 'GET /api/marketing/schedules/aguiar').length, 2, 'releu as janelas')
    assert.equal(t.s.salvando.value, 0)
  }

  // PUT falhou com outros cliques esperando na fila: eles foram montados em cima
  // da hora que não salvou e NÃO saem (salvariam ela assim mesmo); um aviso só,
  // e a tela volta ao servidor (antes: o 2º PUT gravava a hora que "falhou" e a
  // releitura, correndo junto com ele, podia pintar desligado o que estava ligado).
  {
    const fila = []
    const t = await montar({ put: (id, body, salvar) => { const h = segurada(); fila.push({ h, salvar }); return h.p } })
    const servidorAntes = JSON.stringify(t.servidor.aguiar)
    const getsJanelas = () => urls(t.calls).filter((u) => u === 'GET /api/marketing/schedules/aguiar').length
    const a = t.s.toggleScheduleCell(2, 10)
    const b = t.s.toggleScheduleCell(2, 11)
    const c = t.s.toggleScheduleCell(2, 12)
    await esperarTudo()
    assert.equal(puts(t.calls).length, 1)
    assert.equal(t.s.salvando.value, 3)
    fila[0].h.reject({ statusCode: 500, message: 'boom' })
    await esperarTudo()
    assert.equal(puts(t.calls).length, 1, 'os cliques da fila não saem depois da falha')
    await Promise.all([a, b, c])
    assert.deepEqual(t.toastLog, [['error', 'Não consegui salvar o horário', 'boom']], 'um aviso só')
    assert.equal(JSON.stringify(t.servidor.aguiar), servidorAntes, 'servidor sem a hora que falhou')
    assert.equal(getsJanelas(), 2, 'releu as janelas')
    assert.equal(t.s.mapaPronto.value, true)
    for (const k of ['2-10', '2-11', '2-12']) assert.ok(!t.s.scheduleSet.value.has(k), `tela sem ${k}`)
    assert.equal(t.s.scheduleSet.value.size, 8, 'tela = servidor')
    assert.equal(t.s.salvando.value, 0)
    // Depois de reler, o clique novo sai normal, montado em cima do servidor.
    const d = t.s.toggleScheduleCell(2, 11)
    await esperarTudo()
    assert.equal(puts(t.calls).length, 2)
    const corpo = puts(t.calls)[1].opts.body.map((x) => `${x.day_of_week}-${x.start_hour}`)
    assert.ok(corpo.includes('2-11') && !corpo.includes('2-10'), 'o clique novo não leva a hora que falhou')
    fila[1].h.resolve(fila[1].salvar())
    await d
    assert.deepEqual(t.servidor.aguiar.map((x) => `${x.day_of_week}-${x.start_hour}`).sort(),
      [...t.s.scheduleSet.value].sort(), 'tela = servidor')
    assert.equal(t.toastLog.length, 1)
  }

  // Releitura com PUT na fila: o GET só sai depois que a fila esvazia (senão lê o
  // servidor de antes do clique) e, enquanto espera, a grade não aceita clique.
  {
    const fila = []
    const t = await montar({ put: (id, body, salvar) => { const h = segurada(); fila.push({ h, salvar }); return h.p } })
    const gets = () => urls(t.calls).filter((u) => u.startsWith('GET /api/marketing/schedules/')).length
    const p = t.s.toggleScheduleCell(2, 10)
    await esperarTudo()
    const antes = gets()
    abrir(t, 'Atlas')
    await esperarTudo()
    abrir(t, 'Aguiar')
    await esperarTudo()
    assert.equal(gets(), antes, 'nenhum GET com PUT na fila')
    assert.equal(t.s.mapaPronto.value, false, 'esqueleto enquanto espera')
    await t.s.toggleScheduleCell(3, 3)
    assert.equal(puts(t.calls).length, 1, 'sem clique enquanto relê')
    fila[0].h.resolve(fila[0].salvar())
    await p
    await esperarTudo()
    assert.deepEqual(urls(t.calls).slice(-2), ['GET /api/marketing/schedules/aguiar', 'GET /api/marketing/schedules/aguiar/heatmap'])
    assert.equal(t.s.mapaPronto.value, true)
    assert.ok(t.s.scheduleSet.value.has('2-10'), 'o clique salvo continua na tela')
    assert.deepEqual(t.servidor.aguiar.map((x) => `${x.day_of_week}-${x.start_hour}`).sort(),
      [...t.s.scheduleSet.value].sort(), 'tela = servidor')
  }

  // M-425: clicou nas horas, foi ao Resumo e voltou antes de salvar. A tela nova (outra
  // montagem) só lê o servidor depois desses cliques: o seguinte não apaga nenhuma hora.
  {
    const pagina = abrirPagina()
    const fila = []
    let salvas = []
    const put = (id, body) => { const h = segurada(); fila.push(() => { salvas = body; h.resolve(body) }); return h.p }
    const opcoes = { pagina, put, schedules: { aguiar: () => Promise.resolve(salvas) } }
    const t = await montar(opcoes)
    t.s.toggleScheduleCell(0, 8)
    t.s.toggleScheduleCell(0, 9)
    await esperarTudo()
    t.desmontar()
    const t2 = await montar(opcoes)
    assert.equal(t2.s.mapaPronto.value, false, 'espera os cliques da tela de antes')
    for (let i = 0; i < 2; i++) {
      fila[i]()
      await esperarTudo()
    }
    const horas = () => salvas.map((b) => b.start_hour).sort((a, b) => a - b)
    assert.deepEqual([...t2.s.scheduleSet.value].sort(), ['0-8', '0-9'])
    t2.s.toggleScheduleCell(0, 15)
    await esperarTudo()
    fila[2]()
    await esperarTudo()
    assert.deepEqual(horas(), [8, 9, 15], 'nenhuma hora some')
  }

  // Saiu do Horário com a lista de contas ainda vindo: ela não põe o ?horario= no endereço.
  {
    const nuxt = new Map()
    const antes = await montar({ nuxt })
    abrir(antes, 'Victor')
    const lenta = segurada()
    const t = await montar({ nuxt, contas: { ...CONTAS, shopee: () => lenta.p } })
    t.desmontar()
    lenta.resolve(CONTAS.shopee)
    await esperarTudo()
    assert.deepEqual(t.routerCalls, [])
  }

  // Trocou de conta com o mapa da outra ainda vindo: a resposta velha não escreve.
  {
    const lenta = segurada()
    const t = await montar({ schedules: { ...SCHEDULES, aguiar: () => lenta.p } })
    assert.equal(t.s.mapaPronto.value, false)
    const html = await renderizar(t)
    assert.ok(html.includes('aria-busy="true"'), 'esqueleto enquanto carrega')
    assert.ok(!html.includes('size-6 rounded'), 'sem grade de outra conta')
    abrir(t, 'Atlas')
    await esperarTudo()
    lenta.resolve(SCHEDULES.aguiar)
    await esperarTudo()
    assert.equal(t.s.contaId.value, 'atlas')
    assert.deepEqual([...t.s.scheduleSet.value], ['1-9'], 'o mapa da Atlas')
    // Clique antes do mapa chegar não manda nada (não sabe o que já está ligado).
    const lenta2 = segurada()
    const t2 = await montar({ schedules: { aguiar: () => lenta2.p } })
    await t2.s.toggleScheduleCell(0, 1)
    assert.equal(puts(t2.calls).length, 0)
  }

  // Trocou de marketplace com a lista da Shopee ainda vindo: a lista velha não escreve.
  {
    const lenta = segurada()
    const t = await montar({ contas: { ...CONTAS, shopee: () => lenta.p } })
    t.props.plataforma = 'ml'
    await esperarTudo()
    lenta.resolve(CONTAS.shopee)
    await esperarTudo()
    assert.deepEqual(t.s.linhas.value.map((c) => c.nome), ['Forpaper', 'KFA'])
  }

  // Erro nas contas: aviso com "Tentar de novo", que funciona.
  {
    let falhar = true
    const t = await montar({
      contasErro: (p) => (falhar ? Promise.reject({ statusCode: 500, message: 'boom' }) : Promise.resolve(CONTAS[p])),
    })
    assert.equal(t.s.erroContas.value, 'boom')
    let html = await renderizar(t)
    assert.ok(html.includes('Não consegui carregar as contas (boom).'))
    assert.ok(html.includes('Tentar de novo'))
    falhar = false
    await t.s.lerContas()
    await esperarTudo()
    assert.equal(t.s.erroContas.value, null)
    html = await renderizar(t)
    assert.ok(html.includes('size-6 rounded'), 'grade depois do "Tentar de novo"')
  }

  // Erro no mapa: aviso com o nome da conta e "Tentar de novo".
  {
    let falhar = true
    const t = await montar({
      mapaErro: (id, qual) => (falhar
        ? Promise.reject({ statusCode: 404, data: { detail: { code: 'account_not_found' } } })
        : Promise.resolve(qual === 'heatmap' ? HEATMAPS[id] : SCHEDULES[id])),
    })
    assert.equal(t.s.erroMapa.value, 'account_not_found')
    const html = await renderizar(t)
    assert.ok(html.includes('Não consegui carregar os horários de Aguiar (account_not_found).'))
    await t.s.toggleScheduleCell(0, 1)
    assert.equal(puts(t.calls).length, 0, 'sem mapa, sem clique')
    falhar = false
    await t.s.carregarMapa()
    assert.equal(t.s.mapaPronto.value, true)
    assert.equal(t.s.scheduleSet.value.size, 8)
  }


  terminou = true
  console.log('marketing-horarios-sfc: ok')
}

// Uma promessa segurada que nunca chega (um PUT a mais que o teste não esperava)
// esvazia o event loop e o node sai com 0 sem terminar: isso é falha.
let terminou = false
process.on('exit', (code) => {
  if (!terminou && code === 0) {
    console.error('marketing-horarios-sfc: parou no meio (promessa que nunca resolveu)')
    process.exitCode = 1
  }
})
run().catch((e) => {
  console.error(e)
  process.exit(1)
})
