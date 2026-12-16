// Run from apps/web: node tests/pricing-tarefas-subaba.cjs
// Exercita as fileiras reais de Vendas e a navegação Tarefas › Resumo.
// A lista exigia tabela_precos_tarefas e o relatório era de quem vê Vendas. M-823 (Eduardo 12/12/2026): o Gerente é
// só do administrador — Tarefas, Resumo e a sub-aba nova Chamados (/pricing/chamados) só para ele (com a Tabela de
// Preços); a caixinha tabela_precos_tarefas não é mais lida (saiu do cadastro de grupos).
// Os links de cada tela e o departamento escolhido se mantêm ao trocar de sub-aba.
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
  // M-823: sem o podeTarefas (a caixinha tabela_precos_tarefas); com o auth e o verChamados.
  for (const b of ['TABS', 'naAreaTarefas', 'abasVisiveis', 'abaDeCima', 'auth', 'verTarefas', 'verResumo', 'verChamados', 'podeConferencia',
    'departamentosDasTarefas', 'verComissao', 'naAreaFaturamento']) {
    assert.ok(script.bindings[b], `${b} no script`)
  }
  assert.ok(!script.bindings.podeTarefas, 'M-823: o podeTarefas saiu')
  // M-395: o contador de Tarefas saiu inteiro (nada mais o lê). 04/12/2026: o id do
  // departamento aberto também (as Tarefas e o Resumo recebem a lista de todos).
  // M-427: e o nome dele (só o aviso da Conferência o lia).
  for (const b of ['totalTarefas', 'carregarTotalTarefas', 'DEPT_ICONS', 'segmentoAtualId', 'departamentoAtualNome']) {
    assert.ok(!script.bindings[b], `${b} saiu`)
  }
  const t = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true } })
  assert.deepEqual(t.errors, [])
}

// ---------------------------------------------------------------- TABS e o tipo Tab
// M-529 (06/12/2026): a sub-aba Produtos saiu (o link antigo /pricing/produtos abre Vendas).
// M-823: + a sub-aba Chamados do Gerente.
assert.match(setup, /^type Tab = 'tabela' \| 'contas' \| 'conferencia' \| 'tarefas' \| 'resumo' \| 'chamados' \| 'faturamento' \| 'comissao'$/m)
// M-395: os ícones que só serviam às abas saíram do import (o Tags fica: é usado na grade).
{
  const imp = setup.slice(0, setup.indexOf("} from 'lucide-vue-next'"))
  for (const n of ['Smartphone', 'Briefcase', 'Zap', 'DollarSign', 'Settings2', 'Upload', 'Coins', 'ListChecks', 'FileText']) {
    assert.doesNotMatch(imp, new RegExp(`\\b${n}\\b`), `${n} saiu do import`)
  }
  assert.match(imp, /\bTags\b/)
}

// M-823: o verTarefas/verResumo/verChamados leem lib/gerentes.ts (só o administrador) — a lib de verdade.
const GERENTES = (() => {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', ts.transpileModule(fs.readFileSync(path.resolve(__dirname, '../lib/gerentes.ts'), 'utf8'), {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
  }).outputText)(mod, mod.exports, require)
  return mod.exports
})()
function abas(user, tabDaRota, query = {}, router) {
  const useCan = (recurso, acao) => Vue.computed(() => {
    if (!user) return false
    if (user.role === 'admin') return true
    return user.permissions?.[recurso]?.[acao] === true
  })
  const codigo = [
    pegar('TABS'),
    pegar('podePrecos'),
    pegar('podeFaturamento'),
    pegar('auth'),
    pegar('verTarefas'),
    pegar('verResumo'),
    pegar('verChamados'),
    pegar('verComissao'),
    pegar('podeConferencia'),
    pegar('abasVisiveis'),
    pegar('tab'),
    pegar('naAreaTarefas'),
    pegar('naAreaFaturamento'),
    pegar('abaDeCima'),
    pegar('SO_DA_CONFERENCIA'),
    pegar('queryPara'),
    pegar('setTab'),
    // M-797 (11/12/2026): a linha de cima — Gerente e, depois, departamentos e Faturamento em A–Z.
    pegar('abasDeCimaAZ'),
    'return { TABS, abasVisiveis, tab, podePrecos, podeFaturamento, verTarefas, verResumo, verChamados, verComissao, podeConferencia, naAreaTarefas, naAreaFaturamento, abaDeCima, setTab, abasDeCimaAZ }',
  ].join('\n')
  const DEPARTMENTS = Vue.ref([{ value: 'celular', label: 'Celular' }, { value: 'eletro', label: 'Eletro' }, { value: 'mala', label: 'Mala' }])
  return new Function('useCan', 'computed', 'route', 'router', 'DEPARTMENTS', 'useAuthStore', 'podeVerTarefas', 'podeVerResumo', 'temChamados', transpile(codigo))(
    useCan, Vue.computed, { params: { tab: tabDaRota }, query }, router, DEPARTMENTS, () => ({ user }),
    GERENTES.podeVerTarefas, GERENTES.podeVerResumo, GERENTES.temChamados,
  )
}

{
  const { TABS } = abas({ role: 'admin' }, 'tabela')
  assert.deepEqual(TABS, [
    { key: 'tabela', label: 'Vendas' },
    { key: 'contas', label: 'Contas' },
    { key: 'conferencia', label: 'Ads' },
  ], 'as sub-abas; só a chave e o nome (M-395: sem ícone)')
}
const ADMIN = { role: 'admin', permissions: {} }
const COM = { role: 'user', permissions: { tabela_precos: { view: true }, tabela_precos_tarefas: { view: true } } }
const SEM = { role: 'user', permissions: { tabela_precos: { view: true } } }
// A Conferência é da permissão `marketing`: com a Tabela de Preços e sozinha.
const COM_CONF = { role: 'user', permissions: { ...COM.permissions, marketing: { view: true } } }
const SO_CONF = { role: 'user', permissions: { marketing: { view: true }, tabela_precos_tarefas: { view: true } } }
const SO_FAT = { role: 'user', permissions: { faturamento: { view: true } } }
const chaves = (u, t = 'tabela') => abas(u, t).abasVisiveis.value.map((x) => x.key)
assert.deepEqual(chaves(ADMIN), ['tabela', 'contas', 'conferencia'])
assert.deepEqual(chaves(COM), ['tabela', 'contas'], 'quem não via a Conferência não ganha a aba')
assert.deepEqual(chaves(SEM), ['tabela', 'contas'])
assert.deepEqual(chaves(COM_CONF), ['tabela', 'contas', 'conferencia'])
assert.deepEqual(chaves(SO_CONF), ['conferencia'], 'quem só tem a Conferência não vê mais nada da Tabela de Preços')
assert.deepEqual(chaves(SO_FAT), [])
// As sub-abas da área de Tarefas (o Gerente). M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — até aqui
// a lista era da caixinha tabela_precos_tarefas (COM via) e o Resumo de quem vê a Vendas (COM e SEM viam).
const ve = (u) => { const a = abas(u, 'tabela'); return [a.verTarefas.value, a.verResumo.value, a.verChamados.value] }
assert.deepEqual(ve(ADMIN), [true, true, true])
assert.deepEqual(ve(COM), [false, false, false], 'M-823: a caixinha tabela_precos_tarefas não abre mais')
assert.deepEqual(ve(SEM), [false, false, false], 'M-823: a Tabela de Preços sozinha não abre o Resumo')
assert.deepEqual(ve({ role: 'user', permissions: { tabela_precos: { view: true }, tabela_precos_tarefas: { view: true, edit: true, delete: true } } }), [false, false, false])
assert.deepEqual(ve(SO_CONF), [false, false, false], 'sem a Tabela de Preços, nem Tarefas (mesmo com a permissão dela) nem Resumo')
assert.deepEqual(ve(SO_FAT), [false, false, false])
assert.deepEqual(ve(null), [false, false, false])
// A aba aberta.
assert.equal(abas(ADMIN, 'tarefas').tab.value, 'tarefas')
assert.equal(abas(ADMIN, 'resumo').tab.value, 'resumo')
assert.equal(abas(ADMIN, 'chamados').tab.value, 'chamados', 'M-823: /pricing/chamados')
// M-823: quem não é administrador cai na Tabela (até aqui, COM abria as Tarefas e SEM o Resumo).
assert.equal(abas(COM, 'tarefas').tab.value, 'tabela', 'M-823: /pricing/tarefas de quem não é administrador cai na Tabela')
assert.equal(abas(COM, 'chamados').tab.value, 'tabela')
assert.equal(abas(SEM, 'tarefas').tab.value, 'tabela', '/pricing/tarefas sem permissão cai na Tabela')
assert.equal(abas(SEM, 'resumo').tab.value, 'tabela', 'M-823: /pricing/resumo de quem não é administrador cai na Tabela')
assert.equal(abas(SEM, 'coisa').tab.value, 'tabela', 'aba que não existe: Tabela, como antes')
assert.equal(abas(SEM, 'faturamento').tab.value, 'faturamento')
// M-956 (15/12/2026): a Comissão é só do administrador; quem não é, e abre o link dela, vê o Faturamento.
assert.equal(abas(ADMIN, 'comissao').tab.value, 'comissao')
for (const u of [SO_FAT, { role: 'user', permissions: { ...COM_CONF.permissions, faturamento: { view: true, edit: true, delete: true } } }]) {
  assert.equal(abas(u, 'comissao').tab.value, 'faturamento')
  assert.equal(abas(u, 'comissao').verComissao.value, false)
}
assert.equal(abas(null, 'tabela').verComissao.value, false)
assert.equal(abas(SEM, 'contas').tab.value, 'contas')
assert.equal(abas(SEM, 'produtos').tab.value, 'tabela', 'M-529: /pricing/produtos (a sub-aba saiu) cai em Vendas')
assert.equal(abas(SEM, 'conferencia').tab.value, 'tabela', '/pricing/conferencia sem a permissão cai na Tabela')
assert.equal(abas(COM_CONF, 'conferencia').tab.value, 'conferencia')
assert.equal(abas(ADMIN, 'conferencia').tab.value, 'conferencia')
for (const k of ['tabela', 'contas', 'produtos', 'tarefas', 'resumo', 'chamados', 'coisa', 'conferencia']) {
  assert.equal(abas(SO_CONF, k).tab.value, 'conferencia', `só a Conferência: /pricing/${k} abre nela`)
}
// As sub-abas de departamento somem no Faturamento, nas Tarefas, no Resumo e (M-823) nos Chamados.
for (const [k, deCima] of [['tabela', false], ['contas', false], ['conferencia', false], ['faturamento', true], ['tarefas', true], ['resumo', true], ['chamados', true], ['comissao', true]]) {
  assert.equal(abas(ADMIN, k).abaDeCima.value, deCima, `${k}: ${deCima ? 'sem' : 'com'} as sub-abas`)
}
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (lib/gerentes.ts), com a Tabela de Preços.
assert.match(setup, /const verTarefas = computed\(\(\) => podePrecos\.value && podeVerTarefas\(auth\.user, 'vendas'\)\)/)
assert.match(setup, /const verResumo = computed\(\(\) => podePrecos\.value && podeVerResumo\(auth\.user, 'vendas'\)\)/)
assert.match(setup, /const podeConferencia = useCan\('marketing', 'view'\)/, 'a Conferência segue na permissão dela (a mesma da API)')
// Até 12/12 a permissão era o "ver" de tabela_precos_tarefas; a caixinha não é mais lida (o tipo fica no useCan.ts).
assert.doesNotMatch(setup, /useCan\('tabela_precos_tarefas'/)
assert.match(fs.readFileSync(path.resolve(__dirname, '../composables/useCan.ts'), 'utf8'), /\| 'tabela_precos_tarefas'/)

// ---------------------------------------------------------------- departamentos (o que vai ao PrecosTarefas e ao PrecosResumo)
{
  const allSegments = Vue.ref([
    { id: 'raiz-cel', parent_id: null, slug: 'celular', name: 'Celular' },
    { id: 'filho', parent_id: 'raiz-cel', slug: 'acessorios', name: 'Acessórios' },
    { id: 'raiz-ele', parent_id: null, slug: 'eletro', name: 'Eletro' },
  ])
  const DEPARTMENTS = Vue.ref([{ value: 'celular', label: 'Celular' }, { value: 'eletro', label: 'Eletro' }, { value: 'mala', label: 'Mala' }])
  const codigo = [
    pegar('departamentosDasTarefas'),
    'return { departamentosDasTarefas }',
  ].join('\n')
  // Sem o departamento aberto: a lista não depende dele (nenhuma tarefa some ao trocar de botão).
  const s = new Function('computed', 'allSegments', 'DEPARTMENTS', transpile(codigo))(
    Vue.computed, allSegments, DEPARTMENTS,
  )
  // Todos os botões de departamento, na ordem deles, com a raiz de cada um (o segment_id das
  // contas, para criar a tarefa); quem não tem a raiz em /api/segments fica sem o id.
  assert.deepEqual(s.departamentosDasTarefas.value, [
    { slug: 'celular', nome: 'Celular', segmentId: 'raiz-cel' },
    { slug: 'eletro', nome: 'Eletro', segmentId: 'raiz-ele' },
    { slug: 'mala', nome: 'Mala', segmentId: '' },
  ])
  // Sem /api/segments (quem vê a Tabela sem a permissão segmentos): sem o id da raiz, mas
  // com o slug, que é com o que as listas leem.
  allSegments.value = []
  assert.deepEqual(s.departamentosDasTarefas.value.map((d) => [d.slug, d.segmentId]), [['celular', ''], ['eletro', ''], ['mala', '']])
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
  assert.match(fileira, /<div v-if="!abaDeCima" class="abas-padrao">\s*<button\s*v-for="t in abasVisiveis"/,
    'a fileira mostra só as abas que a pessoa pode ver')
  // M-395 (03/12/2026): só o nome — saíram o ícone e os três <span> das contagens.
  const semComentarios = fileira.replace(/<!--[\s\S]*?-->/g, '')
  assert.doesNotMatch(semComentarios, /<span|<component|data-contador-tarefas|accountsCurrent|productsByDept|totalTarefas/)
  assert.match(semComentarios, /@click="setTab\(t\.key\)"\s*>\s*\{\{ t\.label \}\}\s*<\/button>/)
}

// ---------------------------------------------------------------- M-395: as duas fileiras desenhadas
// Desenha (SSR) as duas fileiras de verdade do template, com TABS/abasVisiveis/tab reais,
// em Celular, Eletro, Mala e no Faturamento/Tarefas/Resumo, para quem vê e quem não vê Tarefas
// e a Conferência: nenhuma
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
    const navegacoes = []
    const a = abas(user, tabDaRota, { dept: department }, { push: (rota) => navegacoes.push(rota) })
    const cliques = new Map()
    function obterCliques(node) {
      if (node?.type === 'button') {
        for (const marca of Object.keys(node.props).filter((prop) => prop.startsWith('data-'))) {
          cliques.set(marca, node.props.onClick)
        }
      }
      if (Array.isArray(node?.children)) node.children.forEach(obterCliques)
    }
    const app = Vue.createSSRApp({
      setup: () => ({
        podePrecos: a.podePrecos.value, podeFaturamento: a.podeFaturamento.value, podeConferencia: a.podeConferencia.value,
        verTarefas: a.verTarefas.value, verResumo: a.verResumo.value, verChamados: a.verChamados.value, verComissao: a.verComissao.value, naAreaTarefas: a.naAreaTarefas.value, naAreaFaturamento: a.naAreaFaturamento.value, abaDeCima: a.abaDeCima.value,
        DEPARTMENTS: DEPTS, department, tab: a.tab.value, abasVisiveis: a.abasVisiveis.value, abasDeCimaAZ: a.abasDeCimaAZ.value,
        setTab: a.setTab,
      }),
      render() {
        const arvore = mod.render(this, [])
        obterCliques(arvore)
        return arvore
      },
    })
    const html = (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
    const botoes = [...html.matchAll(/<button([^>]*)>([\s\S]*?)<\/button>/g)].map((m) => ({ attrs: m[1], texto: m[2].trim() }))
    return { html, botoes, cliques, navegacoes }
  }
  const textos = (botoes) => botoes.map((b) => b.texto)
  const semSimbolo = (html, botoes, onde) => {
    assert.doesNotMatch(html, /<svg|<i\b|<span/, `${onde}: sem símbolo`)
    for (const b of botoes) {
      assert.doesNotMatch(b.texto, /\d/, `${onde}: "${b.texto}" sem número`)
      assert.doesNotMatch(b.attrs, /\b(title|aria-label|aria-description|data-contador-tarefas)=/, `${onde}: sem dica nem texto de leitor de tela`)
      assert.match(b.attrs, /class="aba-padrao/, 'o padrão do tema (.aba-padrao)')
    }
  }
  const acesas = (botoes) => botoes.filter((b) => /aba-ativa/.test(b.attrs)).map((b) => b.texto)
  const NOME_DEPT = { celular: 'Celular', eletro: 'Eletro', mala: 'Mala' }
  const NOME = { tabela: 'Vendas', contas: 'Contas', conferencia: 'Ads' }

  ;(async () => {
    // [quem, vê o Gerente, vê a Conferência] — todos com o Faturamento (o botão dele é da permissão dele).
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, COM e COM_CONF viam Tarefas e Resumo, e SEM
    // o Resumo).
    const comFat = (u) => ({ ...u, permissions: { ...u.permissions, faturamento: { view: true } } })
    const QUEM = [[ADMIN, true, true], [comFat(COM), false, false], [comFat(SEM), false, false], [comFat(COM_CONF), false, true]]
    for (const dept of ['celular', 'eletro', 'mala']) {
      for (const [user, comGerente, comConferencia] of QUEM) {
        // M-717: o botão de cima se chama Gerente (as sub-abas continuam Tarefas | Resumo; M-823: + Chamados).
        // M-797 (11/12/2026): o Gerente é o 1º e o resto vem em A–Z, com o Faturamento no meio.
        const cima = [...(comGerente ? ['Gerente'] : []), 'Celular', 'Eletro', 'Faturamento', 'Mala']
        // 2ª fileira: Vendas | Contas | Ads (a Conferência até a M-914, pela permissão dela; M-529: sem Produtos).
        const sub = ['Vendas', 'Contas', ...(comConferencia ? ['Ads'] : [])]
        for (const aba of ['tabela', 'contas', 'conferencia']) {
          const { html, botoes } = await desenhar(user, aba, dept)
          assert.deepEqual(textos(botoes), [...cima, ...sub], `${dept}/${aba}: as duas fileiras, só os nomes`)
          semSimbolo(html, botoes, `${dept}/${aba}`)
          // A aba aberta continua acesa (a Conferência sem a permissão cai na Tabela).
          const aberta = !comConferencia && aba === 'conferencia' ? 'Vendas' : NOME[aba]
          assert.deepEqual(acesas(botoes), [NOME_DEPT[dept], aberta], `${dept}/${aba}: abas acesas`)
        }
        // Tarefas, Resumo e Chamados acendem o mesmo pai. M-956 (15/12/2026): o Faturamento ganhou a fileira Comissão |
        // Faturamento (A–Z), só para o administrador; para os outros ele continua sem segunda fileira.
        for (const [aba, nome] of [['faturamento', 'Faturamento'], ['comissao', comGerente ? 'Comissão' : 'Faturamento'], ['tarefas', 'Tarefas'], ['resumo', 'Resumo'], ['chamados', 'Chamados']]) {
          const { html, botoes } = await desenhar(user, aba, dept)
          const doFaturamento = aba === 'faturamento' || aba === 'comissao'
          if (!doFaturamento && !comGerente) {
            // /pricing/tarefas|resumo|chamados de quem não vê o Gerente (M-823: quem não é administrador): a Tabela
            // de Preços do departamento.
            assert.deepEqual(textos(botoes), [...cima, ...sub])
            assert.deepEqual(acesas(botoes), [NOME_DEPT[dept], 'Vendas'])
            continue
          }
          const internas = !doFaturamento ? ['Tarefas', 'Resumo', 'Chamados'] : comGerente ? ['Comissão', 'Faturamento'] : []
          assert.deepEqual(textos(botoes), [...cima, ...internas], `${aba}: sub-abas conforme o acesso`)
          semSimbolo(html, botoes, aba)
          assert.doesNotMatch(html, /\d/)
          assert.deepEqual(acesas(botoes), !doFaturamento ? ['Gerente', nome] : comGerente ? ['Faturamento', nome] : [nome], `${aba}: botão e sub-aba ativos`)
        }
      }
    }
    // Sem Faturamento: até aqui o Resumo abria sob o botão Gerente (M-717). M-823 (Eduardo 12/12/2026): o Gerente é só
    // do administrador — quem não é cai na Tabela do departamento, sem o botão Gerente.
    {
      const { botoes } = await desenhar(COM, 'resumo', 'celular')
      assert.deepEqual(textos(botoes), ['Celular', 'Eletro', 'Mala', 'Vendas', 'Contas'])
      assert.deepEqual(acesas(botoes), ['Celular', 'Vendas'])
    }
    // Cliques reais do template, com o roteamento da página e o departamento preservado. M-823: com o administrador
    // (até aqui, com COM e SEM, que não veem mais o Gerente).
    for (const [user, de, marca, destino] of [
      [ADMIN, 'tabela', 'data-botao-tarefas', 'tarefas'],
      [ADMIN, 'tarefas', 'data-botao-resumo', 'resumo'],
      [ADMIN, 'resumo', 'data-subaba-tarefas', 'tarefas'],
      [ADMIN, 'tarefas', 'data-subaba-chamados', 'chamados'],
      [ADMIN, 'chamados', 'data-botao-resumo', 'resumo'],
      // M-956: as subabas do Faturamento; o botão de cima volta para a subaba Faturamento.
      [ADMIN, 'tabela', 'data-botao-faturamento', 'faturamento'],
      [ADMIN, 'faturamento', 'data-subaba-comissao', 'comissao'],
      [ADMIN, 'comissao', 'data-subaba-faturamento', 'faturamento'],
      [ADMIN, 'comissao', 'data-botao-faturamento', 'faturamento'],
    ]) {
      const { cliques, navegacoes } = await desenhar(user, de, 'mala')
      assert.ok(cliques.has(marca), `${de}: ${marca} disponível`)
      cliques.get(marca)()
      assert.deepEqual(navegacoes, [{ path: `/pricing/${destino}`, query: { dept: 'mala' } }])
    }
    // M-823: quem não é administrador não tem o botão Gerente nem as sub-abas (nem pelo endereço).
    for (const [user, de] of [[COM, 'tabela'], [SEM, 'tabela'], [COM, 'tarefas'], [SEM, 'resumo'], [COM_CONF, 'chamados']]) {
      const { cliques } = await desenhar(user, de, 'mala')
      for (const marca of ['data-botao-tarefas', 'data-subaba-tarefas', 'data-botao-resumo', 'data-subaba-chamados']) {
        assert.ok(!cliques.has(marca), `${de}: sem ${marca}`)
      }
    }
    // Quem só tem a Conferência: os departamentos (para escolher o dela) e a sub-aba dela, mais nada.
    for (const aba of ['tabela', 'conferencia', 'tarefas', 'resumo', 'chamados']) {
      const { html, botoes } = await desenhar(SO_CONF, aba, 'mala')
      assert.deepEqual(textos(botoes), ['Celular', 'Eletro', 'Mala', 'Ads'], `só a Conferência (${aba}): nada novo da Tabela de Preços`)
      semSimbolo(html, botoes, 'só a Conferência')
      assert.deepEqual(acesas(botoes), ['Mala', 'Ads'])
    }
    // Quem só tem o Faturamento continua só com ele.
    {
      for (const aba of ['faturamento', 'comissao']) {
        const { html, botoes } = await desenhar(SO_FAT, aba, 'celular')
        assert.deepEqual(textos(botoes), ['Faturamento'], `${aba}: quem não é administrador não vê a Comissão`)
        assert.deepEqual(acesas(botoes), ['Faturamento'])
        assert.doesNotMatch(html, /data-subabas-faturamento|data-subaba-comissao/)
      }
    }
    console.log('pricing-tarefas-subaba: ok')
  })().catch((e) => {
    console.error(e)
    process.exit(1)
  })
}

// ---------------------------------------------------------------- as chamadas
{
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'" class="space-y-3">`)
  const iConf = tpl.indexOf(`<section v-else-if="tab === 'conferencia'">`)
  const iTarefas = tpl.indexOf(`<section v-else-if="tab === 'tarefas'">`)
  const iResumo = tpl.indexOf(`<section v-else-if="tab === 'resumo'">`)
  const iFat = tpl.indexOf(`<FaturamentoPainel v-else-if="tab === 'faturamento'" embutido />`)
  assert.ok(iTabela > 0 && iConf > iTabela && iTarefas > iConf && iResumo > iTarefas && iFat > iResumo, 'na corrente v-if, antes do Faturamento')
  // M-956: a Comissão fecha a corrente, depois do Faturamento.
  assert.ok(tpl.indexOf(`<ComissaoPainel v-else-if="tab === 'comissao'" />`) > iFat)
  // A Conferência: o departamento aberto (o slug do ?dept=) e todos, para o Layout dela (M-427).
  assert.match(tpl.slice(iConf, iTarefas), /^<section v-else-if="tab === 'conferencia'">\s*<PrecosConferencia :departamento="department" :centros="departamentosDasTarefas" \/>\s*<\/section>/)
  // Tarefas e Resumo: todos os departamentos (o filtro Departamento ▾ é de dentro).
  assert.match(tpl.slice(iTarefas, iResumo), /^<section v-else-if="tab === 'tarefas'">\s*<PrecosTarefas :departamentos="departamentosDasTarefas" \/>\s*<\/section>/,
    'M-395: sem o @mudou (ele só relia o "Tarefas (N)")')
  assert.match(tpl.slice(iResumo, iFat), /^<section v-else-if="tab === 'resumo'">\s*<PrecosResumo :departamentos="departamentosDasTarefas" \/>\s*<\/section>/)
  // M-823: os Chamados (depois do Resumo, antes do Faturamento): a tabela da tela Chamados só com as origens da Vendas.
  const iChamados = tpl.indexOf(`<section v-else-if="tab === 'chamados'" data-gerente-chamados>`)
  assert.ok(iChamados > iResumo && iFat > iChamados, 'os Chamados entre o Resumo e o Faturamento')
  assert.match(tpl.slice(iChamados, iFat), /^<section v-else-if="tab === 'chamados'" data-gerente-chamados>\s*<ChamadosPainel :origens="origensDoGerente\('vendas'\)" modo="gerente" :origens-abrir="origensParaAbrir\('vendas'\)" \/>\s*<\/section>/)
  assert.equal((tpl.match(/<ChamadosPainel\b/g) || []).length, 1)
  assert.deepEqual(GERENTES.origensDoGerente('vendas'), ['margem', 'vendas'])
  assert.deepEqual(GERENTES.origensParaAbrir('vendas'), ['margem', 'vendas'])
  assert.equal((tpl.match(/<PrecosTarefas\b/g) || []).length, 1)
  assert.equal((tpl.match(/<PrecosResumo\b/g) || []).length, 1)
  assert.equal((tpl.match(/<PrecosConferencia\b/g) || []).length, 1)
  // As outras sub-abas continuam onde estavam.
  assert.equal((tpl.match(/<section v-if="tab === 'contas'" class="space-y-3">/g) || []).length, 1)
  assert.doesNotMatch(tpl, /tab === 'produtos'/, 'M-529: a seção da sub-aba Produtos saiu')
  assert.equal((tpl.match(/<section v-else-if="tab === 'tabela'" class="space-y-3">/g) || []).length, 1)
  // Os componentes existem com as props do contrato.
  const comp = fs.readFileSync(path.resolve(__dirname, '../components/PrecosTarefas.vue'), 'utf8')
  assert.match(comp, /type DepartamentoDasTarefas = \{ slug: string; nome: string; segmentId: string \}/)
  // M-718: + a área do Gerente e a frase da lista vazia (as duas opcionais; a Vendas não manda).
  assert.match(comp, /defineProps<\{\s*segmentId\?: string\s*departamentoNome\?: string\s*departamento\?: string\s*departamentos\?: DepartamentoDasTarefas\[\]\s*\/\/[^\n]*\n\s*area\?: string\s*\/\/[^\n]*\n\s*vazio\?: string\s*\}>\(\)/)
  const resumo = fs.readFileSync(path.resolve(__dirname, '../components/PrecosResumo.vue'), 'utf8')
  assert.match(resumo, /departamentos\?: /, 'o Resumo também recebe a lista')
  const conf = fs.readFileSync(path.resolve(__dirname, '../components/PrecosConferencia.vue'), 'utf8')
  assert.match(conf, /defineProps<\{ departamento\?: string; centros: \{ slug: string; nome: string; segmentId: string \}\[\] \}>\(\)/)
}

// ---------------------------------------------------------------- trocar de aba e de departamento
// O que é só da Conferência (o marketplace, o relatório e a conta dos Horários) sai do link ao
// sair dela; o departamento (?dept=) fica.
{
  const rotas = []
  const route = { query: { dept: 'mala', conf: 'ml', execucao: 'e1', horario: 'h1', seg: 'mala', outra: 'x' } }
  const codigo = [pegar('SO_DA_CONFERENCIA'), pegar('queryPara'), pegar('setTab'), 'return { queryPara, setTab }'].join('\n')
  const f = new Function('route', 'router', transpile(codigo))(route, { push: (r) => rotas.push(r) })
  assert.deepEqual(f.queryPara('conferencia'), route.query, 'dentro da Conferência o link fica inteiro')
  for (const t of ['tabela', 'contas', 'tarefas', 'resumo', 'chamados', 'faturamento', 'comissao']) {
    assert.deepEqual(f.queryPara(t), { dept: 'mala', outra: 'x' }, `${t}: sem o que é só da Conferência`)
  }
  f.setTab('tarefas')
  f.setTab('conferencia')
  assert.deepEqual(rotas, [
    { path: '/pricing/tarefas', query: { dept: 'mala', outra: 'x' } },
    { path: '/pricing/conferencia', query: route.query },
  ])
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
