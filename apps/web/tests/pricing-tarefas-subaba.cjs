// Run from apps/web: node tests/pricing-tarefas-subaba.cjs
// M-219/M-222 (01/12/2026): as sub-abas novas da Tabela de Preços no pages/pricing/[tab].vue.
// "Tarefas" logo depois de "Produtos", só para quem tem o ver de tabela_precos_tarefas
// (admin sempre); "Resumo" depois dela, para todos que veem a Tabela de Preços.
// /pricing/tarefas sem a permissão cai na Tabela, como uma aba que não existe.
// M-395 (03/12/2026): as abas são só o nome — sem símbolo e sem contagem; saiu o
// "Tarefas (N)" e, com ele, a leitura de /api/pricing/tarefas ao abrir a página.
// O [tab].vue só chama <PrecosTarefas> e <PrecosResumo>; as outras sub-abas não mudam.
// Executa os trechos reais da página (TABS, abas visíveis, aba aberta, departamento) e
// compila o SFC inteiro.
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
  for (const b of ['TABS', 'abasVisiveis', 'podeTarefas', 'segmentoAtualId', 'departamentoAtualNome']) {
    assert.ok(script.bindings[b], `${b} no script`)
  }
  // M-395: o contador de Tarefas saiu inteiro (nada mais o lê).
  for (const b of ['totalTarefas', 'carregarTotalTarefas', 'DEPT_ICONS']) {
    assert.ok(!script.bindings[b], `${b} saiu`)
  }
  const t = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true } })
  assert.deepEqual(t.errors, [])
}

// ---------------------------------------------------------------- TABS e o tipo Tab
assert.match(setup, /^type Tab = 'tabela' \| 'contas' \| 'produtos' \| 'tarefas' \| 'resumo' \| 'faturamento'$/m)
// M-395: os ícones que só serviam às abas saíram do import (o Tags fica: é usado na grade).
{
  const imp = setup.slice(0, setup.indexOf("} from 'lucide-vue-next'"))
  for (const n of ['Smartphone', 'Briefcase', 'Zap', 'DollarSign', 'Settings2', 'Upload', 'Coins', 'ListChecks', 'FileText']) {
    assert.doesNotMatch(imp, new RegExp(`\\b${n}\\b`), `${n} saiu do import`)
  }
  assert.match(imp, /\bTags\b/)
}

function abas(user, tabDaRota) {
  const useCan = (recurso, acao) => Vue.computed(() => {
    if (!user) return false
    if (user.role === 'admin') return true
    return user.permissions?.[recurso]?.[acao] === true
  })
  const codigo = [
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
  assert.deepEqual(TABS, [
    { key: 'tabela', label: 'Tabela de Preços' },
    { key: 'contas', label: 'Contas' },
    { key: 'produtos', label: 'Produtos' },
    { key: 'tarefas', label: 'Tarefas' },
    { key: 'resumo', label: 'Resumo' },
  ], 'mesma ordem; só a chave e o nome (M-395: sem ícone)')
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

// ---------------------------------------------------------------- departamento (o que vai ao PrecosTarefas)
{
  const allSegments = Vue.ref([
    { id: 'raiz-cel', parent_id: null, slug: 'celular', name: 'Celular' },
    { id: 'filho', parent_id: 'raiz-cel', slug: 'acessorios', name: 'Acessórios' },
    { id: 'raiz-ele', parent_id: null, slug: 'eletro', name: 'Eletro' },
  ])
  const DEPARTMENTS = Vue.ref([{ value: 'celular', label: 'Celular' }, { value: 'eletro', label: 'Eletro' }])
  const dept = Vue.ref('celular')
  const department = Vue.computed(() => dept.value)
  const codigo = [
    pegar('segmentoAtualId'),
    pegar('departamentoAtualNome'),
    'return { segmentoAtualId, departamentoAtualNome }',
  ].join('\n')
  const s = new Function('computed', 'allSegments', 'department', 'DEPARTMENTS', transpile(codigo))(
    Vue.computed, allSegments, department, DEPARTMENTS,
  )
  assert.equal(s.segmentoAtualId.value, 'raiz-cel', 'a raiz do departamento (o segment_id das contas)')
  assert.equal(s.departamentoAtualNome.value, 'Celular')
  dept.value = 'eletro'
  assert.equal(s.departamentoAtualNome.value, 'Eletro')
  // Sem /api/segments (quem vê a Tabela sem a permissão segmentos): sem o id da raiz.
  allSegments.value = []
  dept.value = 'mala'
  assert.equal(s.segmentoAtualId.value, '')
  // M-395: a página não lê mais /api/pricing/tarefas (era só para o "Tarefas (N)");
  // quem lê a lista é o PrecosTarefas, ao abrir a aba.
  assert.doesNotMatch(setup, /\/api\/pricing\/tarefas/, 'a página não pede as tarefas ao abrir')
  assert.doesNotMatch(setup, /totalTarefas|carregarTotalTarefas|seqTotalTarefas/)
}

// ---------------------------------------------------------------- a fileira das sub-abas
{
  const ini = tpl.indexOf('<!-- ============================================ Sub-tabs -->')
  const fileira = tpl.slice(ini, tpl.indexOf('<!-- ============================================ CONTAS -->'))
  // M-237 (02/12/2026): a fileira das abas do tema (.abas-padrao), sem o fundo em volta.
  assert.match(fileira, /<div v-if="tab !== 'faturamento'" class="abas-padrao">\s*<button\s*v-for="t in abasVisiveis"/,
    'a fileira mostra só as abas que a pessoa pode ver')
  // M-395 (03/12/2026): só o nome — saíram o ícone e os três <span> das contagens.
  const semComentarios = fileira.replace(/<!--[\s\S]*?-->/g, '')
  assert.doesNotMatch(semComentarios, /<span|<component|data-contador-tarefas|accountsCurrent|productsByDept|totalTarefas/)
  assert.match(semComentarios, /@click="setTab\(t\.key\)"\s*>\s*\{\{ t\.label \}\}\s*<\/button>/)
}

// ---------------------------------------------------------------- M-395: as duas fileiras desenhadas
// Desenha (SSR) as duas fileiras de verdade do template, com TABS/abasVisiveis/tab reais,
// em Celular, Eletro, Mala e no Faturamento, para quem vê e quem não vê Tarefas: nenhuma
// aba com símbolo (svg) ou com número — nem no texto, nem em dica (title) ou leitor de tela
// (aria-label).
{
  const ini = tpl.indexOf('<!-- ============================================ Department pills -->')
  const fim = tpl.indexOf('<!-- ============================================ CONTAS -->')
  assert.ok(ini > 0 && fim > ini)
  const trecho = tpl.slice(ini, fim)
  // Nenhum ícone nem contagem nas fileiras (texto do template).
  const semComentarios = trecho.replace(/<!--[\s\S]*?-->/g, '')
  assert.doesNotMatch(semComentarios, /<component|<Coins|<[A-Z][A-Za-z0-9]*[\s/>]|\.icon\b|accountsByDept|contas\)|<span/,
    'sem símbolo nem contagem nas duas fileiras')
  const compilado = compileTemplate({ source: `<div>${trecho}</div>`, filename, id: 'abas-m395' })
  assert.deepEqual(compilado.errors, [])
  const mod = {}
  new Function('exports', 'require', ts.transpileModule(compilado.code, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
  }).outputText)(mod, require)
  const { renderToString } = require('vue/server-renderer')
  const DEPTS = [{ value: 'celular', label: 'Celular' }, { value: 'eletro', label: 'Eletro' }, { value: 'mala', label: 'Mala' }]

  async function desenhar(user, tabDaRota, department) {
    const { abasVisiveis, tab } = abas(user, tabDaRota)
    const app = Vue.createSSRApp({
      setup: () => ({
        podePrecos: true, podeFaturamento: true, DEPARTMENTS: DEPTS, department, tab: tab.value, abasVisiveis: abasVisiveis.value,
        setTab: () => {},
      }),
      render: mod.render,
    })
    const html = (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
    const botoes = [...html.matchAll(/<button([^>]*)>([\s\S]*?)<\/button>/g)].map((m) => ({ attrs: m[1], texto: m[2].trim() }))
    return { html, botoes }
  }
  const textos = (botoes) => botoes.map((b) => b.texto)

  ;(async () => {
    for (const dept of ['celular', 'eletro', 'mala']) {
      for (const [user, comTarefas] of [[ADMIN, true], [COM, true], [SEM, false]]) {
        for (const aba of ['tabela', 'contas', 'produtos', 'tarefas', 'resumo']) {
          const { html, botoes } = await desenhar(user, aba, dept)
          const sub = comTarefas
            ? ['Tabela de Preços', 'Contas', 'Produtos', 'Tarefas', 'Resumo']
            : ['Tabela de Preços', 'Contas', 'Produtos', 'Resumo']
          assert.deepEqual(textos(botoes), ['Celular', 'Eletro', 'Mala', 'Faturamento', ...sub], `${dept}/${aba}: só os nomes`)
          assert.doesNotMatch(html, /<svg|<i\b|<span/, `${dept}/${aba}: sem símbolo`)
          for (const b of botoes) {
            assert.doesNotMatch(b.texto, /\d/, `${dept}/${aba}: "${b.texto}" sem número`)
            assert.doesNotMatch(b.attrs, /\b(title|aria-label|aria-description|data-contador-tarefas)=/, `${dept}/${aba}: sem dica nem texto de leitor de tela`)
          }
          // A aba aberta continua acesa (a de Tarefas sem a permissão cai na Tabela).
          const NOME = { tabela: 'Tabela de Preços', contas: 'Contas', produtos: 'Produtos', tarefas: 'Tarefas', resumo: 'Resumo' }
          const aberta = !comTarefas && aba === 'tarefas' ? 'Tabela de Preços' : NOME[aba]
          const acesas = botoes.filter((b) => /aba-ativa/.test(b.attrs)).map((b) => b.texto)
          assert.deepEqual(acesas, [{ celular: 'Celular', eletro: 'Eletro', mala: 'Mala' }[dept], aberta], `${dept}/${aba}: abas acesas`)
          for (const b of botoes) assert.match(b.attrs, /class="aba-padrao/, 'o padrão do tema (.aba-padrao)')
        }
      }
    }
    // Faturamento: só a 1ª fileira, só os nomes, Faturamento aceso.
    for (const user of [ADMIN, SEM]) {
      const { html, botoes } = await desenhar(user, 'faturamento', 'celular')
      assert.deepEqual(textos(botoes), ['Celular', 'Eletro', 'Mala', 'Faturamento'], 'Faturamento: sem as sub-abas')
      assert.doesNotMatch(html, /<svg|<i\b|<span|\d/)
      assert.deepEqual(botoes.filter((b) => /aba-ativa/.test(b.attrs)).map((b) => b.texto), ['Faturamento'])
    }
    console.log('pricing-tarefas-subaba: ok')
  })().catch((e) => {
    console.error(e)
    process.exit(1)
  })
}

// ---------------------------------------------------------------- as duas chamadas
{
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'" class="space-y-3">`)
  const iTarefas = tpl.indexOf(`<section v-else-if="tab === 'tarefas'">`)
  const iResumo = tpl.indexOf(`<section v-else-if="tab === 'resumo'">`)
  const iFat = tpl.indexOf(`<FaturamentoPainel v-else-if="tab === 'faturamento'" embutido />`)
  assert.ok(iTabela > 0 && iTarefas > iTabela && iResumo > iTarefas && iFat > iResumo, 'na corrente v-if, antes do Faturamento')
  assert.match(tpl.slice(iTarefas, iResumo), /^<section v-else-if="tab === 'tarefas'">\s*<PrecosTarefas\s+:segment-id="segmentoAtualId"\s+:departamento="department"\s+:departamento-nome="departamentoAtualNome"\s*\/>\s*<\/section>/,
    'M-395: sem o @mudou (ele só relia o "Tarefas (N)")')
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
