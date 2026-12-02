// Run from apps/web: node tests/pricing-tarefas-subaba.cjs
// M-219/M-222 (01/12/2026): as sub-abas novas da Tabela de Preços no pages/pricing/[tab].vue.
// "Tarefas (N)" (ícone ListChecks) logo depois de "Produtos (N)", só para quem tem o ver de
// tabela_precos_tarefas (admin sempre); "Resumo" (ícone de documento, sem contador) depois
// dela, para todos que veem a Tabela de Preços. /pricing/tarefas sem a permissão cai na
// Tabela, como uma aba que não existe. N = quantas tarefas o departamento aberto tem
// (GET /api/pricing/tarefas?dept=, o slug: quem vê a Tabela sem a permissão segmentos não lê
// /api/segments e fica sem o id da raiz), relido ao trocar de departamento e no 'mudou'.
// O [tab].vue só chama <PrecosTarefas> e <PrecosResumo>; as outras sub-abas não mudam.
// Executa os trechos reais da página (TABS, abas visíveis, aba aberta, departamento e
// contador) e compila o SFC inteiro.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

function pegar(nome) {
  const node = source.statements.find((s) => (ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
    || (ts.isFunctionDeclaration(s) && s.name?.text === nome))
  assert.ok(node, `${nome} existe`)
  return node.getText(source)
}
const transpile = (codigo) => ts.transpileModule(codigo, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText

// ---------------------------------------------------------------- o SFC inteiro compila
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  for (const b of ['TABS', 'abasVisiveis', 'podeTarefas', 'segmentoAtualId', 'departamentoAtualNome', 'totalTarefas', 'carregarTotalTarefas']) {
    assert.ok(script.bindings[b], `${b} no script`)
  }
  const t = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true } })
  assert.deepEqual(t.errors, [])
}

// ---------------------------------------------------------------- TABS e o tipo Tab
assert.match(setup, /^type Tab = 'tabela' \| 'contas' \| 'produtos' \| 'tarefas' \| 'resumo' \| 'faturamento'$/m)
assert.match(setup, /ChevronDown, Download, Search, Tags, Camera, FolderPlus, ListChecks, FileText,\n\} from 'lucide-vue-next'/,
  'ícones ListChecks (Tarefas) e FileText (documento, Resumo), do lucide como os vizinhos')

function abas(user, tabDaRota) {
  const useCan = (recurso, acao) => Vue.computed(() => {
    if (!user) return false
    if (user.role === 'admin') return true
    return user.permissions?.[recurso]?.[acao] === true
  })
  const codigo = [
    'const DollarSign = "DollarSign", Settings2 = "Settings2", Upload = "Upload", ListChecks = "ListChecks", FileText = "FileText"',
    pegar('TABS'),
    pegar('podeTarefas'),
    pegar('abasVisiveis'),
    pegar('tab'),
    'return { TABS, abasVisiveis, tab, podeTarefas }',
  ].join('\n')
  return new Function('useCan', 'computed', 'route', transpile(codigo))(useCan, Vue.computed, { params: { tab: tabDaRota } })
}

{
  const { TABS } = abas({ role: 'admin' }, 'tabela')
  assert.deepEqual(TABS.map((t) => [t.key, t.label, t.icon]), [
    ['tabela', 'Tabela de Preços', 'DollarSign'],
    ['contas', 'Contas', 'Settings2'],
    ['produtos', 'Produtos', 'Upload'],
    ['tarefas', 'Tarefas', 'ListChecks'],
    ['resumo', 'Resumo', 'FileText'],
  ], 'as três de antes iguais; Tarefas depois de Produtos e Resumo depois de Tarefas')
}
const ADMIN = { role: 'admin', permissions: {} }
const COM = { role: 'user', permissions: { tabela_precos: { view: true }, tabela_precos_tarefas: { view: true } } }
const SEM = { role: 'user', permissions: { tabela_precos: { view: true } } }
assert.deepEqual(abas(ADMIN, 'tabela').abasVisiveis.value.map((t) => t.key), ['tabela', 'contas', 'produtos', 'tarefas', 'resumo'])
assert.deepEqual(abas(COM, 'tabela').abasVisiveis.value.map((t) => t.key), ['tabela', 'contas', 'produtos', 'tarefas', 'resumo'])
assert.deepEqual(abas(SEM, 'tabela').abasVisiveis.value.map((t) => t.key), ['tabela', 'contas', 'produtos', 'resumo'],
  'sem o ver da permissão nova, sem Tarefas; o Resumo fica')
assert.deepEqual(abas({ role: 'user', permissions: { tabela_precos: { view: true }, tabela_precos_tarefas: { edit: true } } }, 'tabela')
  .abasVisiveis.value.map((t) => t.key), ['tabela', 'contas', 'produtos', 'resumo'], 'só o ver abre')
// A aba aberta.
assert.equal(abas(ADMIN, 'tarefas').tab.value, 'tarefas')
assert.equal(abas(COM, 'tarefas').tab.value, 'tarefas')
assert.equal(abas(SEM, 'tarefas').tab.value, 'tabela', '/pricing/tarefas sem permissão cai na Tabela')
assert.equal(abas(SEM, 'resumo').tab.value, 'resumo')
assert.equal(abas(SEM, 'coisa').tab.value, 'tabela', 'aba que não existe: Tabela, como antes')
assert.equal(abas(SEM, 'faturamento').tab.value, 'faturamento')
for (const k of ['contas', 'produtos']) assert.equal(abas(SEM, k).tab.value, k)
// A permissão é o "ver" de tabela_precos_tarefas (a mesma da tela de Permissões e do servidor).
assert.match(setup, /const podeTarefas = useCan\('tabela_precos_tarefas', 'view'\)/)
assert.match(fs.readFileSync(path.resolve(__dirname, '../composables/useCan.ts'), 'utf8'), /\| 'tabela_precos_tarefas'/)

// ---------------------------------------------------------------- departamento e contador
{
  const allSegments = Vue.ref([
    { id: 'raiz-cel', parent_id: null, slug: 'celular', name: 'Celular' },
    { id: 'filho', parent_id: 'raiz-cel', slug: 'acessorios', name: 'Acessórios' },
    { id: 'raiz-ele', parent_id: null, slug: 'eletro', name: 'Eletro' },
  ])
  const DEPARTMENTS = Vue.ref([{ value: 'celular', label: 'Celular' }, { value: 'eletro', label: 'Eletro' }])
  const dept = Vue.ref('celular')
  const department = Vue.computed(() => dept.value)
  const calls = []
  const api = (url) => new Promise((resolve, reject) => calls.push({ url, resolve, reject }))
  const montados = []
  const pode = Vue.ref(true)
  const codigo = [
    pegar('segmentoAtualId'),
    pegar('departamentoAtualNome'),
    pegar('totalTarefas'),
    'let seqTotalTarefas = 0',
    pegar('carregarTotalTarefas'),
    "onMounted(() => { void carregarTotalTarefas() })\nwatch(department, () => { void carregarTotalTarefas() })",
    'return { segmentoAtualId, departamentoAtualNome, totalTarefas, carregarTotalTarefas }',
  ].join('\n')
  assert.ok(setup.includes("let seqTotalTarefas = 0\nasync function carregarTotalTarefas() {"))
  assert.ok(setup.includes("onMounted(() => { void carregarTotalTarefas() })\nwatch(department, () => { void carregarTotalTarefas() })"),
    'lê ao montar e ao trocar de departamento')
  const s = new Function('computed', 'ref', 'watch', 'onMounted', 'allSegments', 'department', 'DEPARTMENTS', 'api', 'podeTarefas', transpile(codigo))(
    Vue.computed, Vue.ref, Vue.watch, (fn) => montados.push(fn), allSegments, department, DEPARTMENTS, api, Vue.computed(() => pode.value),
  )
  const settle = () => new Promise(setImmediate)
  ;(async () => {
    assert.equal(s.segmentoAtualId.value, 'raiz-cel', 'a raiz do departamento (o segment_id das contas)')
    assert.equal(s.departamentoAtualNome.value, 'Celular')
    assert.equal(s.totalTarefas.value, null, 'sem número até a primeira leitura')
    montados[0]()
    assert.equal(calls[0].url, '/api/pricing/tarefas?dept=celular')
    calls[0].resolve([{}, {}, {}])
    await settle()
    assert.equal(s.totalTarefas.value, 3)
    // Troca de departamento: relê; a resposta velha não sobrescreve.
    s.carregarTotalTarefas()
    dept.value = 'eletro'
    await settle()
    assert.equal(s.departamentoAtualNome.value, 'Eletro')
    assert.equal(calls[2].url, '/api/pricing/tarefas?dept=eletro')
    calls[2].resolve([{}])
    calls[1].resolve([{}, {}, {}, {}])
    await settle()
    assert.equal(s.totalTarefas.value, 1, 'vale a do departamento aberto')
    // Erro: sem número.
    s.carregarTotalTarefas()
    calls[3].reject(new Error('fora do ar'))
    await settle()
    assert.equal(s.totalTarefas.value, null)
    // Sem a permissão: não pede nada.
    pode.value = false
    const antes = calls.length
    await s.carregarTotalTarefas()
    assert.equal(calls.length, antes)
    assert.equal(s.totalTarefas.value, null)
    // Sem /api/segments (quem vê a Tabela sem a permissão segmentos): sem o id da raiz,
    // mas o número vem pelo slug.
    pode.value = true
    allSegments.value = []
    dept.value = 'mala'
    await settle()
    assert.equal(s.segmentoAtualId.value, '')
    assert.equal(calls.length, antes + 1)
    assert.equal(calls[antes].url, '/api/pricing/tarefas?dept=mala')
    calls[antes].resolve([{}, {}])
    await settle()
    assert.equal(s.totalTarefas.value, 2)
    console.log('pricing-tarefas-subaba: ok')
  })().catch((e) => {
    console.error(e)
    process.exit(1)
  })
}

// ---------------------------------------------------------------- a fileira das sub-abas
{
  const ini = tpl.indexOf('<!-- ============================================ Sub-tabs -->')
  const fileira = tpl.slice(ini, tpl.indexOf('<!-- ============================================ CONTAS -->'))
  // M-237 (02/12/2026): a fileira das abas do tema (.abas-padrao), sem o fundo em volta.
  assert.match(fileira, /<div v-if="tab !== 'faturamento'" class="abas-padrao">\s*<button\s*v-for="t in abasVisiveis"/,
    'a fileira mostra só as abas que a pessoa pode ver')
  const spans = [...fileira.matchAll(/<span v-(?:else-)?if="([^"]*)"[^>]*>\s*([^<]*?)\s*<\/span>/g)].map((m) => [m[1], m[2]])
  assert.deepEqual(spans, [
    ["t.key === 'contas'", '({{ accountsCurrent.length }})'],
    ["t.key === 'produtos'", '({{ productsByDept[department]?.length ?? 0 }})'],
    ["t.key === 'tarefas' && totalTarefas != null", '({{ totalTarefas }})'],
  ], 'Contas e Produtos como antes; Tarefas (N) depois; Tabela de Preços e Resumo sem contador')
}

// ---------------------------------------------------------------- as duas chamadas
{
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'" class="space-y-3">`)
  const iTarefas = tpl.indexOf(`<section v-else-if="tab === 'tarefas'">`)
  const iResumo = tpl.indexOf(`<section v-else-if="tab === 'resumo'">`)
  const iFat = tpl.indexOf(`<FaturamentoPainel v-else-if="tab === 'faturamento'" embutido />`)
  assert.ok(iTabela > 0 && iTarefas > iTabela && iResumo > iTarefas && iFat > iResumo, 'na corrente v-if, antes do Faturamento')
  assert.match(tpl.slice(iTarefas, iResumo), /^<section v-else-if="tab === 'tarefas'">\s*<PrecosTarefas\s+:segment-id="segmentoAtualId"\s+:departamento="department"\s+:departamento-nome="departamentoAtualNome"\s+@mudou="carregarTotalTarefas"\s*\/>\s*<\/section>/)
  assert.match(tpl.slice(iResumo, iFat), /^<section v-else-if="tab === 'resumo'">\s*<PrecosResumo :segment-id="segmentoAtualId" :departamento="department" :departamento-nome="departamentoAtualNome" \/>\s*<\/section>/)
  assert.equal((tpl.match(/<PrecosTarefas\b/g) || []).length, 1)
  assert.equal((tpl.match(/<PrecosResumo\b/g) || []).length, 1)
  // As outras sub-abas continuam onde estavam.
  assert.equal((tpl.match(/<section v-if="tab === 'contas'" class="space-y-3">/g) || []).length, 1)
  assert.equal((tpl.match(/<section v-else-if="tab === 'produtos'" class="space-y-3">/g) || []).length, 1)
  assert.equal((tpl.match(/<section v-else-if="tab === 'tabela'" class="space-y-3">/g) || []).length, 1)
  // O componente existe com as props do contrato (o PrecosResumo é de outra parte da M-222).
  const comp = fs.readFileSync(path.resolve(__dirname, '../components/PrecosTarefas.vue'), 'utf8')
  assert.match(comp, /defineProps<\{ segmentId: string; departamentoNome: string; departamento\?: string \}>\(\)/)
}

// ---------------------------------------------------------------- sem Ajuda nas novas
assert.match(setup, /useAjuda\(\(\) => \(tab\.value === 'tabela' \? AJUDA_TABELA : tab\.value === 'contas' \? AJUDA_CONTAS : null\)\)/,
  'o "?" continua só na Tabela e na Contas')
// O watch(tab) das outras sub-abas não ganhou nada.
{
  const i = setup.indexOf('watch(\n  tab,')
  const bloco = setup.slice(i, setup.indexOf('{ immediate: true }', i))
  assert.doesNotMatch(bloco, /tarefas|resumo/)
}
