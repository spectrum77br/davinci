// 15/12/2026 (Eduardo): Devoluções e Logística saem do menu (as telas ficam, pelo endereço) e a
// Conciliação muda de Operação para Financeiro, com a mesma permissão.
// M-960 (16/12/2026): as duas voltaram só para o administrador, em Retirar (tests/menu-ordem-m960.cjs).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse } = require('vue/compiler-sfc')

const web = (p) => path.resolve(__dirname, '..', p)
const ler = (p) => fs.readFileSync(web(p), 'utf8')
const js = (src, module) => ts.transpileModule(src, { compilerOptions: { module, target: ts.ScriptTarget.ES2022 } }).outputText
const modulo = (p) => {
  const m = { exports: {} }
  new Function('module', 'exports', 'require', js(ler(p), ts.ModuleKind.CommonJS))(m, m.exports, () => ({}))
  return m.exports
}
const nav = modulo('lib/navGroups.ts')
const can = modulo('composables/useCan.ts')

function menu(user, rota = '/') {
  const { descriptor } = parse(ler('components/AppSidebar.vue'))
  const bruto = descriptor.scriptSetup.content
  const icones = bruto.match(/import \{([^}]*)\} from 'lucide-vue-next'/)[1].split(',').map((s) => s.trim()).filter(Boolean)
  const params = {
    computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {}, onScopeDispose: () => {},
    ...nav, useState: (_k, ini) => Vue.ref(ini()),
    defineProps: () => ({}), withDefaults: (p, d) => ({ ...d, ...p, collapsed: false }), defineEmits: () => () => {},
    useAuthStore: () => ({ user, isAdmin: user.role === 'admin' }), useRoute: () => ({ path: rota }),
    useRuntimeConfig: () => ({ public: { enableMarketing: true } }), useApi: () => ({ api: async () => ({ count: 0 }) }),
  }
  for (const n of icones) params[n] = { icone: n }
  const nomes = Object.keys(params)
  const src = bruto.replace(/^import[\s\S]*?from '[^']+'$/gm, '')
  const m = new Function(...nomes, js(src, ts.ModuleKind.ESNext).replaceAll('import.meta.client', 'false').replace(/^export \{\};?$/m, '') + '\nreturn { visibleSections, isActive, sections }')(...nomes.map((n) => params[n]))
  // Todo item tem ícone: o import que sobra ou falta quebra aqui.
  for (const s of m.sections.value) for (const i of s.items) assert.ok(i.icon?.icone, `${i.label} com ícone`)
  return m
}
const grupos = (u) => Object.fromEntries(menu(u).visibleSections.value.map((s) => [s.label, s.items.map((i) => i.label)]))
const ve = (...chaves) => Object.fromEntries(chaves.map((c) => [c, { view: true }]))

const ADMIN = { id: 'a', role: 'admin', status: 'active', erp: true, atendimento: true, app_uranyx: true }
const CONC = { id: 'c', role: 'user', status: 'active', permissions: ve('conciliacao') }
const MARGEM = { id: 'm', role: 'user', status: 'active', permissions: ve('margem', 'devolucoes', 'logistica', 'chamados') }
const DEVOL = { id: 'd', role: 'user', status: 'active', permissions: ve('devolucoes', 'logistica', 'notas_fiscais') }

{
  const g = grupos(ADMIN)
  assert.deepEqual(g.Financeiro, ['Valuation', 'Contas', 'Conciliação'])
  assert.deepEqual(g['Operação'], ['Estoque', 'Marketing', 'Vendas', 'Pedidos', 'Atendimento', 'Chamados'])
}
// A permissão é a de antes: quem tem Conciliação ou só a Margem vê o item, em Financeiro; os outros não.
for (const u of [CONC, MARGEM]) assert.deepEqual(grupos(u).Financeiro, ['Conciliação'], u.id)
assert.equal(grupos(DEVOL).Financeiro, undefined, 'sem a permissão, sem o item (e sem o grupo vazio)')
for (const u of [ADMIN, CONC, MARGEM, DEVOL]) {
  const itens = menu(u).visibleSections.value.flatMap((s) => s.items)
  for (const rota of ['/devolucoes', '/logistica', '/notas-fiscais']) if (u !== ADMIN) assert.ok(!itens.some((i) => [i.to, ...(i.match ?? [])].includes(rota)), `${u.id}: ${rota} fora do menu`)
  assert.ok(itens.filter((i) => i.to === '/conciliacao').length <= 1, 'um item só')
}
{
  const m = menu(ADMIN, '/conciliacao')
  assert.deepEqual(m.visibleSections.value.flatMap((s) => s.items).filter((i) => m.isActive(i)).map((i) => i.label), ['Conciliação'])
}
// As telas ficam: a página e a permissão de cada uma, e os links que levam a elas.
assert.match(ler('pages/devolucoes.vue'), /permission: \{ resource: 'devolucoes'/)
assert.match(ler('pages/logistica.vue'), /permission/)
assert.match(ler('components/ChamadosPainel.vue'), /path: '\/devolucoes'/)
// Na janela do grupo, as caixinhas da Conciliação ficam em Financeiro, uma vez só, e as outras duas continuam.
{
  const de = (rotulo) => can.RESOURCE_GROUPS.find((g) => g.label === rotulo).resources
  // M-973/M-975 (16/12/2026): + Contas › Pagar e Receber e Celulares (só ver).
  assert.deepEqual(de('Financeiro'), ['financeiro_consorcio', 'financeiro_pagar', 'financeiro_receber', 'conciliacao', 'margem', 'celulares'])
  for (const r of ['conciliacao', 'margem', 'devolucoes', 'logistica', 'notas_fiscais']) assert.equal(can.RESOURCES.filter((x) => x === r).length, 1, r)
  for (const r of ['devolucoes', 'logistica', 'notas_fiscais']) assert.ok(de('Pós-venda').includes(r), r)
}
console.log('menu-conciliacao-financeiro-1512: ok')
