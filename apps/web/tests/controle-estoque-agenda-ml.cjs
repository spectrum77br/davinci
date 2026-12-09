// Run from apps/web: node tests/controle-estoque-agenda-ml.cjs
// Agenda de envio do ML (dono, 30/11/2026): o "envio dd/mm hh:mm" dos pedidos ML de
// agência sai da agenda da conta; a dica diz "Agenda da conta no ML: envie até 13:00 o que
// foi vendido até 08:00" e a folga do 23:59 (previsão "hoje") não vale para eles.
// Executa o SFC de verdade com uma API falsa (mesmo arnês do controle-estoque-mobile).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/controle-estoque.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'stock-agenda' })
const template = compileTemplate({ source: descriptor.template.content, filename, id: 'stock-agenda',
  compilerOptions: { bindingMetadata: script.bindings } })
assert.deepEqual(template.errors, [])
for (const style of descriptor.styles) {
  assert.deepEqual(compileStyle({ source: style.content, filename, id: 'stock-agenda', scoped: style.scoped }).errors, [])
}
function evaluate(source, globals = {}) {
  const output = ts.transpileModule(source, { compilerOptions: {
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS,
  }, reportDiagnostics: true })
  assert.deepEqual(output.diagnostics, [])
  const exports = {}
  const names = Object.keys(globals)
  new Function('exports', 'require', ...names, output.outputText)(exports,
    (name) => name.startsWith('~/')
      ? evaluate(fs.readFileSync(path.resolve(__dirname, '..', `${name.slice(2)}.ts`), 'utf8'))
      : require(name), ...names.map((name) => globals[name]))
  return exports
}
const render = evaluate(template.code).render
function app(component) {
  return Vue.createSSRApp(component)
    .component('InformarThreemaModal', { render: () => null })
    .component('NuxtLink', { props: ['to'], setup: (props, { slots }) => () => {
      const href = typeof props.to === 'string' ? props.to
        : `${props.to.path}${props.to.query ? `?${new URLSearchParams(props.to.query)}` : ''}`
      return Vue.h('a', { href }, slots.default?.())
    } })
}
async function page(role = 'admin') {
  let instance
  let meta
  const calls = []
  const auth = Vue.reactive({ user: { role, name: 'Teste agenda', email: 'agenda@example.invalid', permissions: {} } })
  const component = evaluate(script.content, {
    definePageMeta: (value) => { meta = value },
    useAuthStore: () => auth,
    useRoute: () => ({ query: {} }),
    useApi: () => {
      instance = Vue.getCurrentInstance()
      return { api: async (url, options) => {
        calls.push({ url, options })
        if (url.includes('conferencia-hoje')) return { total: 1, conferido: 1, percent: 100 }
        return { data: [], total: 0 }
      } }
    },
  }).default
  component.render = render
  await renderToString(app(component))
  assert.deepEqual(meta, { middleware: ['permission'], permission: { resource: 'controle_estoque', action: 'view' } })
  const state = instance.setupState
  return { state, calls, auth, html: () => renderToString(app({ setup: () => state, render })) }
}

// Horários em Brasília (UTC-3, sem horário de verão) a partir do "hoje" de Brasília.
function brt(diasAPartirDeHoje, hhmm) {
  const hoje = new Date(Date.now() - 3 * 3600_000).toISOString().slice(0, 10)
  const d = new Date(`${hoje}T${hhmm}:00-03:00`)
  d.setUTCDate(d.getUTCDate() + diasAPartirDeHoje)
  return d.toISOString()
}
function ddmm(iso) {
  const d = new Date(new Date(iso).getTime() - 3 * 3600_000).toISOString().slice(0, 10)
  return `${d.slice(8)}/${d.slice(5, 7)}`
}
const BASE = {
  data: '2026-11-30', data_pedido: '2026-11-30', data_envio: '2026-11-30', loja: 'ML marquezini',
  cliente: 'Cliente de teste', quantidade: 1, status: 'nao_enviado', conferido: false, observacao: null,
  bling_id: 1, etiqueta_disponivel: true, nf_caixa: false, estoque_compartilhado: false,
  etiqueta_em: null, etiqueta_impressa_em: null, enviado_em: null, chamado_atraso: null,
  previsao_impressa_em: null, pede_video: false, video: null, sku: 'a001.ci', produto: 'Mala',
}
async function run() {
  const admin = await page()
  const s = admin.state
  const agenda = { vendido_ate: '08:00', envie_ate: '13:00' }

  // 1) Rótulo igual ("envio dd/mm hh:mm"), agora com a hora da agenda; a dica diz de onde veio.
  const comAgenda = { ...BASE, id: 'a', pedido_bling: '310351', pedido_marketplace: '2000016239224593',
    ship_deadline: brt(1, '13:00'), ship_deadline_agenda: agenda }
  const info = s.corteInfo(comAgenda)
  assert.equal(info.label, `envio ${ddmm(comAgenda.ship_deadline)} 13:00`)
  assert.equal(info.title, 'Agenda da conta no ML: envie até 13:00 o que foi vendido até 08:00')
  assert.equal(info.cls, 'text-muted-foreground', 'prazo de amanhã: discreto')

  // Sem agenda (outra plataforma, SLA): a dica de sempre.
  const semAgenda = { ...comAgenda, id: 'b', pedido_bling: '9', loja: 'SHOPEE vortan', ship_deadline_agenda: null }
  assert.equal(s.corteInfo(semAgenda).title, 'Despachar até (prazo do marketplace)')
  const semCampo = { ...semAgenda }
  delete semCampo.ship_deadline_agenda
  assert.equal(s.corteInfo(semCampo).title, 'Despachar até (prazo do marketplace)', 'API antiga sem o campo')

  // Vencido hoje às 13:00 (já passou): vermelho, mesma dica.
  const vencido = { ...comAgenda, id: 'c', ship_deadline: new Date(Date.now() - 5 * 60_000).toISOString() }
  assert.match(s.corteInfo(vencido).cls, /text-red-600/)
  assert.match(s.corteInfo(vencido).title, /^Agenda da conta no ML/)

  // 2) Previsão hoje/amanhã: com agenda o dia já é o de verdade — amanhã 13:00 é adiantamento.
  const prev = { ...comAgenda, status: 'previsao' }
  assert.equal(s.previsaoDia(prev), 'amanha')
  assert.equal(s.previsaoDia({ ...prev, ship_deadline: brt(0, '13:00') }), 'hoje')
  // ML SEM agenda com o 23:59 de amanhã (SLA + 1 dia): segue contando como HOJE (como antes).
  const sla2359 = { ...prev, ship_deadline: brt(1, '23:59'), ship_deadline_agenda: null }
  assert.equal(s.previsaoDia(sla2359), 'hoje')
  // ...e a mesma hora 23:59 vinda da agenda (envie até 23:59) é amanhã de verdade.
  assert.equal(s.previsaoDia({ ...sla2359, ship_deadline_agenda: { vendido_ate: '20:00', envie_ate: '23:59' } }), 'amanha')

  // 3) A tela: a dica vai no title do rótulo (tabela e cartão do celular).
  s.tab = 'pedidos'
  s.pedidos = [comAgenda, semAgenda]
  const html = await admin.html()
  const rotulo = `envio ${ddmm(comAgenda.ship_deadline)} 13:00`
  assert.ok(html.includes(rotulo), 'rótulo continua "envio dd/mm hh:mm"')
  const dica = 'title="Agenda da conta no ML: envie até 13:00 o que foi vendido até 08:00"'
  assert.ok(html.split(dica).length - 1 >= 2, 'dica na tabela e no cartão')
  assert.ok(html.includes('title="Despachar até (prazo do marketplace)"'), 'pedido sem agenda mantém a dica antiga')
}
run().then(() => console.log('PASS: prazo do ML pela agenda — rótulo "envio dd/mm hh:mm", dica da agenda (tabela e celular), previsão hoje/amanhã sem a folga do 23:59'))
  .catch((error) => { console.error(error); process.exitCode = 1 })
