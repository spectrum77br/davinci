// node tests/gerente-chamados-casos.cjs — Marco 14/12/2026: Pós-venda › Chamados › Gerente › Casos, a lista do
// que o Gerente de Chamados RESPONDERIA em cada chamado (enquanto a IA de Chamado responde). O que estas travas
// protegem:
//  - components/GerenteChamadosCasos.vue montado de verdade (jsdom): lê GET /api/chamados/ia/propostas, mostra a
//    conta "N de M lidos", ordena pela ficha (Pare, Mude, Espere, Livre) e pela próxima olhada, filtra pela ficha,
//    abre o detalhe só com os campos preenchidos, e não tem botão que envie ou decida (só "atualizar");
//  - components/GerenteArea.vue: a sub-aba Casos só na área 'chamados', na frente, e ?gerente=casos abre nela;
//  - components/ChamadosPainel.vue: o Gerente da Chamados abre em Casos e o ?search= mudando com a tela aberta
//    filtra a lista (o link do pedido). Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/',
  pretendToBeVisual: true,
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const esperar = async () => {
  for (let i = 0; i < 6; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

let resposta = null
const chamadas = []
const Casos = (() => {
  const rel = '../components/GerenteChamadosCasos.vue'
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [])
  const s = compileScript(descriptor, { id: 'gerente-chamados-casos', inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', 'useApi', transpile(s.content))(
    (n) => (n === 'vue' ? Vue : require(n)), mod, mod.exports,
    () => ({ api: async (url) => { chamadas.push(url); if (resposta instanceof Error) throw resposta; return resposta } }),
  )
  return mod.exports.default
})()

const p = (pedido, ficha, extra = {}) => ({
  chamado_id: `id-${pedido}`, pedido_bling: pedido, plataforma: 'shopee', conta: 'loja-a', origem: 'devolucao', resolvido: false,
  aberto_em: '2026-12-01T12:00:00Z', valor_sugerido: '100.00', valor_recuperado: null, gerente: 'Gerente de Chamados', ficha,
  trava: null, faria: `faria ${pedido}`, texto: null, prova: null, por_onde: null, diferente: null, se_nao: null,
  proxima_olhada: null, atualizada_em: '2026-12-14T23:00:00Z', ...extra,
})

async function montar() {
  chamadas.length = 0
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Casos) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  app.component('NuxtLink', { props: ['to'], setup: (pr, { slots }) => () => Vue.h('a', { 'data-para': JSON.stringify(pr.to) }, slots.default?.()) })
  // M-1029: o símbolo da plataforma (o de verdade lê o cadastro): guarda o código e o tamanho
  app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho'], setup: (pr) => () => Vue.h('i', { 'data-simbolo': pr.plataforma, 'data-tamanho': pr.tamanho }) })
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  return {
    $, $$,
    casos: () => $$('tr[data-caso]').map((tr) => tr.dataset.caso),
    clicar: async (s) => { $(s).dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await esperar() },
    fim: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ── a lista: ordem, conta, filtro, detalhe
  resposta = {
    abertos: 6, sem_proposta: 2,
    propostas: [
      p('104', 'LIVRE', { proxima_olhada: '2026-12-15' }),
      p('103', 'ESPERE', { proxima_olhada: '2026-12-18' }),
      p('105', 'MUDE', { proxima_olhada: '2026-12-16' }),
      p('102', 'MUDE', { proxima_olhada: '2026-12-15', trava: 'três respostas iguais', texto: 'Seguem as medidas.', se_nao: 'subir pelo formulário' }),
      p('101', 'PARE', { valor_recuperado: '40.00' }),
    ],
  }
  let t = await montar()
  assert.deepEqual(chamadas, ['/api/chamados/ia/propostas'])
  assert.deepEqual(t.casos(), ['101', '102', '105', '103', '104'], 'Pare, Mude (olhada mais perto primeiro), Espere, Livre')
  assert.match(texto(t.$('[data-resumo-casos]')), /^4 de 6 chamados abertos lidos pelo gerente · última leitura /)
  assert.deepEqual(t.$$('[data-filtros-ficha] button').map(texto), ['Todos 5', 'Pare 1', 'Mude 2', 'Espere 1', 'Livre 1'])
  assert.match(texto(t.$('[data-aviso-casos]')), /Nada desta lista foi enviado às lojas/)
  assert.equal(t.$('tr[data-caso="102"] a').dataset.para, JSON.stringify({ path: '/chamados', query: { search: '102' } }))
  await t.clicar('[data-ficha="MUDE"]')
  assert.deepEqual(t.casos(), ['102', '105'])
  await t.clicar('[data-ficha="ESPERE"]')
  assert.deepEqual(t.casos(), ['103'])
  await t.clicar('[data-ficha="todas"]')
  assert.equal(t.casos().length, 5)
  // o detalhe: só os campos preenchidos, e fecha no segundo clique
  assert.equal(t.$('[data-detalhe]'), null)
  await t.clicar('tr[data-caso="102"]')
  assert.deepEqual(t.$$('[data-detalhe="102"] dt').map(texto), ['O que trava', 'O que o gerente faria', 'Texto que enviaria', 'Se a plataforma responder não'])
  assert.equal(texto(t.$('[data-detalhe="102"] [data-campo="texto"]')), 'Seguem as medidas.')
  await t.clicar('tr[data-caso="101"]')
  assert.equal(t.$('[data-detalhe="102"]'), null, 'um detalhe por vez')
  assert.match(texto(t.$('[data-detalhe="101"]')), /No DaVinci consta recuperado R\$\s40,00 neste chamado\./)
  await t.clicar('tr[data-caso="101"]')
  assert.equal(t.$('[data-detalhe]'), null)
  // só leitura: o único botão de ação é o "atualizar", que relê
  assert.deepEqual(t.$$('button[data-acao]').map((b) => b.dataset.acao), ['atualizar'])
  await t.clicar('[data-acao="atualizar"]')
  assert.equal(chamadas.length, 2)
  t.fim()
  console.log('PASS Casos: conta, ordem pela ficha, filtro, detalhe e nenhum botão de envio')

  // ── vazio e erro
  resposta = { abertos: 3, sem_proposta: 3, propostas: [] }
  t = await montar()
  assert.match(texto(t.$('[data-casos-vazio]')), /ainda não gravou o que responderia/)
  assert.match(texto(t.$('[data-resumo-casos]')), /^0 de 3 chamados abertos lidos pelo gerente$/)
  t.fim()
  resposta = Object.assign(new Error('403'), { data: { detail: { code: 'admin_only' } } })
  t = await montar()
  assert.equal(texto(t.$('[data-erro]')), 'Só o administrador vê o Gerente.')
  t.fim()
  console.log('PASS Casos: lista vazia e recusa do servidor')

  // ── as duas telas que a abrem (fonte)
  const area = ler('../components/GerenteArea.vue')
  assert.match(area, /const verCasos = computed\(\(\) => props\.area === 'chamados' && \(verTarefas\.value \|\| verResumo\.value\)\)/)
  assert.match(area, /if \(escolhida\.value === 'casos' && verCasos\.value\) return 'casos'/)
  assert.ok(area.indexOf('data-subaba-casos') < area.indexOf('data-subaba-tarefas'), 'Casos na frente')
  assert.match(area, /resolveComponent\('GerenteChamadosCasos'\)/)
  const painel = ler('../components/ChamadosPainel.vue')
  assert.match(painel, /const gerenteAba = ref\(typeof rota\.query\.gerente === 'string' \? rota\.query\.gerente : 'casos'\)/)
  assert.match(painel, /watch\(\(\) => rota\.query\.search, \(s\) => \{\n\s+if \(ehGerente\.value \|\| typeof s !== 'string' \|\| !s\.trim\(\)\) return\n\s+search\.value = s\.trim\(\)\n\s+statusMarcados\.value = \[\.\.\.STATUS_TODOS\]\n\s+tab\.value = 'chamados'/)
  console.log('PASS GerenteArea e ChamadosPainel: a Casos só na Chamados, na frente; o link do pedido filtra a lista')
  console.log('ok: gerente-chamados-casos')
})().catch((e) => { console.error(e); process.exit(1) })
