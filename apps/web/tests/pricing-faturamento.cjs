// Run from apps/web: node tests/pricing-faturamento.cjs
// Organização do DaVinci (13/11/2026), item 6: o Faturamento sai do menu e vira
// um botão da Tabela de Preços, depois de Eletro, em /pricing/faturamento. As
// sub-abas (Tabela de Preços · Contas · Produtos) somem enquanto ele está
// escolhido; o link antigo /faturamento redireciona (tests/faturamento-tipos.cjs).
// Executa o middleware real da página e confere o template e o menu.
// 04/12/2026 (pedido do Marco): Tarefas e Resumo subiram para a linha do
// Faturamento (as sub-abas somem nos três) e a Conferência, que era do
// Marketing, é sub-aba daqui na permissão dela (`marketing`): quem só a tem
// entra direto nela e quem não a tem não a abre.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const meta = source.statements.find((s) => ts.isExpressionStatement(s)
  && ts.isCallExpression(s.expression) && s.expression.expression.getText(source) === 'definePageMeta')
const compiled = ts.transpileModule(`const META = ${meta.expression.arguments[0].getText(source)}`, {
  compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true,
})
assert.deepEqual(compiled.diagnostics, [])
let usuario = null
const navegacoes = []
const navigateTo = (to, opts) => { navegacoes.push({ to, opts }); return to.path }
const { META } = new Function('navigateTo', 'useAuthStore',
  `${compiled.outputText}\nreturn { META }`)(navigateTo, () => ({ user: usuario }))

// Entra quem tem a Tabela de Preços, o Faturamento OU a Conferência (o 'permission' confere).
assert.deepEqual(META.permissionAny, [
  { resource: 'tabela_precos', action: 'view' },
  { resource: 'faturamento', action: 'view' },
  { resource: 'marketing', action: 'view' },
])
const iPerm = META.middleware.indexOf('permission')
assert.ok(iPerm >= 0)
const porPermissao = META.middleware[iPerm + 1]
assert.equal(typeof porPermissao, 'function', 'routing by permission runs after the permission check')
const ir = (tab, perms, role = 'user') => {
  usuario = { role, permissions: perms }
  navegacoes.length = 0
  const r = porPermissao({ params: { tab }, query: { dept: 'mala' }, hash: '' })
  if (r) assert.deepEqual(navegacoes[0].opts, { replace: true })
  if (r) assert.deepEqual(navegacoes[0].to.query, { dept: 'mala' }, 'keeps ?dept=')
  return r
}
const precos = { tabela_precos: { view: true } }
const fat = { faturamento: { view: true } }
const ambos = { ...precos, ...fat }
for (const tab of ['tabela', 'contas', 'produtos', 'faturamento']) {
  assert.equal(ir(tab, {}, 'admin'), undefined, `admin opens /pricing/${tab}`)
  assert.equal(ir(tab, ambos), undefined, `both permissions open /pricing/${tab}`)
}
assert.equal(ir('faturamento', precos), '/pricing/tabela', 'without Faturamento → Tabela de Preços')
for (const tab of ['tabela', 'contas', 'produtos']) {
  assert.equal(ir(tab, precos), undefined)
  assert.equal(ir(tab, fat), '/pricing/faturamento', 'only Faturamento → straight to it')
}
assert.equal(ir('faturamento', fat), undefined)
// M-956 (15/12/2026): /pricing/comissao (a outra subaba do Faturamento) com a regra do Faturamento.
assert.equal(ir('comissao', {}, 'admin'), undefined, 'admin opens /pricing/comissao')
assert.equal(ir('comissao', fat), undefined, 'quem tem o Faturamento entra (e, sem ser administrador, vê o Faturamento)')
assert.equal(ir('comissao', ambos), undefined)
assert.equal(ir('comissao', precos), '/pricing/tabela', 'sem o Faturamento: a 1ª aba que vê')
// A Conferência (`marketing`): quem só tem ela cai nela de qualquer aba e não abre mais nada;
// quem não tem e abre o link dela cai no que pode ver. Tarefas e Resumo seguem da Tabela de Preços.
const conf = { marketing: { view: true } }
assert.equal(ir('conferencia', {}, 'admin'), undefined, 'admin opens /pricing/conferencia')
assert.equal(ir('conferencia', conf), undefined)
assert.equal(ir('conferencia', { ...precos, ...conf }), undefined)
for (const tab of ['tabela', 'contas', 'produtos', 'tarefas', 'resumo', 'faturamento']) {
  assert.equal(ir(tab, conf), '/pricing/conferencia', `only Conferência → straight to it (${tab})`)
  if (tab !== 'faturamento') assert.equal(ir(tab, { ...precos, ...conf }), undefined, `${tab}: Tabela de Preços + Conferência`)
}
assert.equal(ir('conferencia', precos), '/pricing/tabela', 'without Conferência → Tabela de Preços')
assert.equal(ir('conferencia', ambos), '/pricing/tabela')
assert.equal(ir('conferencia', fat), '/pricing/faturamento', 'only Faturamento → stays out of the Conferência')
assert.equal(ir('faturamento', { ...fat, ...conf }), undefined)
assert.equal(ir('tabela', { ...fat, ...conf }), '/pricing/faturamento')
for (const tab of ['tarefas', 'resumo']) {
  assert.equal(ir(tab, precos), undefined)
  assert.equal(ir(tab, fat), '/pricing/faturamento', `${tab}: only Faturamento stays out`)
}

// O botão: na linha dos departamentos, sem número. M-797 (11/12/2026): depois do Gerente, junto
// com os departamentos em A–Z (abasDeCimaAZ: Celular | Eletro | Faturamento | Mala).
const tpl = descriptor.template.content
const linha = tpl.slice(tpl.indexOf('<!-- ============================================ Department pills -->'),
  tpl.indexOf('<!-- ============================================ Sub-tabs -->'))
const iGerente = linha.indexOf('data-botao-tarefas')
const iDepts = linha.indexOf('<template v-for="a in abasDeCimaAZ" :key="a.chave">')
const iFat = linha.indexOf('data-botao-faturamento')
assert.ok(iGerente > 0 && iDepts > iGerente && iFat > iDepts, 'Gerente first, then departments and Faturamento together')
const botao = linha.slice(linha.lastIndexOf('<button', iFat), linha.indexOf('</button>', iFat))
assert.match(botao, /v-if="a\.faturamento"/)
// A lista: o Faturamento só com a permissão dele, os departamentos com a deles, tudo em A–Z.
{
  const st = setup.slice(setup.indexOf('const abasDeCimaAZ'), setup.indexOf('\n})', setup.indexOf('const abasDeCimaAZ')) + 3)
  const ts = require('typescript')
  const js = ts.transpileModule(st, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const montar = (precos, conf, fatur, depts) => new Function('computed', 'podePrecos', 'podeConferencia', 'podeFaturamento', 'DEPARTMENTS',
    `${js}\nreturn abasDeCimaAZ.value.map((a) => a.rotulo)`)((f) => ({ value: f() }), { value: precos }, { value: conf }, { value: fatur }, { value: depts })
  const D = [{ value: 'celular', label: 'Celular' }, { value: 'eletro', label: 'Eletro' }, { value: 'mala', label: 'Mala' }]
  assert.deepEqual(montar(true, false, true, D), ['Celular', 'Eletro', 'Faturamento', 'Mala'])
  assert.deepEqual(montar(true, false, false, D), ['Celular', 'Eletro', 'Mala'], 'sem Faturamento, sem o botão')
  assert.deepEqual(montar(false, false, true, D), ['Faturamento'], 'só Faturamento: só ele')
  assert.deepEqual(montar(false, true, false, D), ['Celular', 'Eletro', 'Mala'], 'só a Conferência: os departamentos')
  assert.deepEqual(montar(true, false, true, [...D, { value: 'brinquedos', label: 'Brinquedos' }, { value: 'games', label: 'Games' }]),
    ['Brinquedos', 'Celular', 'Eletro', 'Faturamento', 'Games', 'Mala'], 'departamento novo entra no lugar dele em A–Z')
}
// M-395 (03/12/2026): só o nome — sem o símbolo (Coins) e sem número.
assert.match(botao, />\s*Faturamento\s*$/, 'just the name, no count')
assert.doesNotMatch(botao, /<Coins|<component|\d/, 'no icon, no number')
// M-237 (02/12/2026): abas do tema (.aba-padrao; a escolhida, .aba-ativa).
// M-956 (15/12/2026): acesa também na subaba Comissão; o clique de lá volta para a subaba Faturamento.
assert.match(botao, /class="aba-padrao"\s*:class="naAreaFaturamento \? 'aba-ativa' : ''"/, 'same tab style as the departments')
assert.match(botao, /@click="tab !== 'faturamento' && setTab\('faturamento'\)"/)
assert.match(setup, /const naAreaFaturamento = computed\(\(\) => tab\.value === 'faturamento' \|\| tab\.value === 'comissao'\)/)
assert.match(setup, /const abaDeCima = computed\(\(\) => naAreaTarefas\.value \|\| naAreaFaturamento\.value\)/)
assert.match(linha, /:class="!abaDeCima && department === a\.departamento/, 'no department lit while Faturamento (or Tarefas/Resumo) is open')
assert.match(setup, /if \(podePrecos\.value \|\| podeConferencia\.value\) \{\s*for \(const d of DEPARTMENTS\.value\)/, 'departments are for whoever sees the Tabela de Preços (or only the Conferência)')
assert.match(setup, /if \(podeFaturamento\.value\) abas\.push\(\{ chave: 'faturamento'/)
// O Faturamento continua sem as sub-abas dos departamentos.
assert.match(tpl, /<!-- ============================================ Sub-tabs -->[\s\S]*?<div v-if="!abaDeCima" class="abas-padrao">/)
assert.match(tpl, /<\/section>\s*(<!--[\s\S]*?-->\s*)*<FaturamentoPainel v-else-if="tab === 'faturamento'" embutido \/>\s*(<!--[\s\S]*?-->\s*)*<ComissaoPainel v-else-if="tab === 'comissao'" \/>\s*<\/div>\s*$/,
  'Faturamento and Comissão (M-956) close the v-if chain of the sections')
// Escolher um departamento com o Faturamento aberto volta para a Tabela (quem só vê a
// Conferência, para ela: a 1ª sub-aba que a pessoa vê).
assert.match(setup, /if \(abaDeCima\.value\) \{\s*const destino = abasVisiveis\.value\[0\]\?\.key \?\? 'tabela'\s*router\.push\(\{ path: `\/pricing\/\$\{destino\}`, query: \{ \.\.\.queryPara\(destino\), dept: v \} \}\)/)
// Quem só tem Faturamento não carrega a Tabela de Preços; Tarefas, Resumo e Conferência não
// carregam produtos nem integrações. Quem só vê a Conferência lê os departamentos: são os centros
// de custo do Layout dela (M-427). M-529 (06/12/2026): ninguém mais carrega a lista de produtos (a
// sub-aba Produtos saiu; a grade vem do /grid).
assert.doesNotMatch(setup, /loadProducts/)
assert.match(setup, /if \(podePrecos\.value\) \{\s*await loadSegments\(\)\s*await loadAccounts\(\)\s*(?:\/\/[^\n]*\s*)?void carregarEquipesDoCadastro\(\)\s*if \(!abaDeCima\.value && tab\.value !== 'conferencia'\) \{\s*await loadIntegrations\(\)\s*\}\s*\} else if \(tab\.value === 'conferencia'\) \{\s*(?:\/\/[^\n]*\s*)?await loadSegments\(\)\s*\}/)

// /pricing (sem aba) deixa entrar quem /pricing/[tab] deixa. M-797 (11/12/2026): abre no Gerente —
// Tarefas para quem as vê (admin, ou tabela_precos + tabela_precos_tarefas), senão Resumo; com query
// (?dept=…) vai para /pricing/tabela levando a query. Quem só tem Faturamento (ou só a Conferência)
// cai no Resumo e o middleware de [tab].vue o leva ao Faturamento (ou à Conferência) — acima.
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — o admin abre nas Tarefas; os demais, na
// Tabela (/pricing/tabela), e dali o middleware de [tab].vue leva ao Faturamento ou à Conferência.
const indice = fs.readFileSync(path.resolve(__dirname, '../pages/pricing/index.vue'), 'utf8')
assert.match(indice, /permissionAny: \[\s*\{ resource: 'tabela_precos', action: 'view' \},\s*\{ resource: 'faturamento', action: 'view' \},\s*\{ resource: 'marketing', action: 'view' \},\s*\]/)
assert.doesNotMatch(indice, /permission: \{/, 'not only tabela_precos any more')
{
  // O desvio é um middleware da página (não o setup) e troca a entrada (replace): o Voltar do
  // navegador não cai de novo em /pricing (revisão da M-797; o modelo é pages/cadastros/index.vue).
  const ts = require('typescript')
  const sf = ts.createSourceFile('index.vue.ts', indice.slice(indice.indexOf('definePageMeta('), indice.indexOf('</script>')), ts.ScriptTarget.Latest, true)
  let meio = null
  const achar = (n) => {
    if (!meio && ts.isPropertyAssignment(n) && n.name.getText(sf) === 'middleware' && ts.isArrayLiteralExpression(n.initializer)) {
      assert.equal(n.initializer.elements[0].getText(sf), "'permission'", 'a cerca de acesso de sempre roda antes')
      meio = n.initializer.elements[1].getText(sf)
    }
    ts.forEachChild(n, achar)
  }
  achar(sf)
  assert.ok(meio, 'o desvio é o 2º middleware')
  const js = ts.transpileModule(`return (${meio})`, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const entra = (user, query = {}) => new Function('useAuthStore', 'navigateTo', js)(
    () => ({ user }), (para, opcoes) => (assert.deepEqual(opcoes, { replace: true }), para))({ query, hash: '' })
  assert.doesNotMatch(indice, /^await navigateTo/m, 'nada de desvio no setup')
  const P = (...rs) => ({ role: 'user', permissions: Object.fromEntries(rs.map((r) => [r, { view: true }])) })
  assert.deepEqual(entra({ role: 'admin', permissions: {} }), { path: '/pricing/tarefas', query: {}, hash: '' }, 'admin abre nas Tarefas')
  // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem não é abre na 1ª aba que vê, a Tabela
  // (/pricing/tabela; até aqui, as Tarefas com a caixinha tabela_precos_tarefas e o Resumo sem ela).
  assert.equal(entra(P('tabela_precos', 'tabela_precos_tarefas')).path, '/pricing/tabela', 'M-823: a caixinha não abre mais as Tarefas')
  assert.equal(entra(P('tabela_precos')).path, '/pricing/tabela')
  assert.equal(entra(P('tabela_precos_tarefas')).path, '/pricing/tabela', 'tarefas sem tabela_precos não vê as Tarefas')
  assert.equal(entra(P('faturamento')).path, '/pricing/tabela', 'só Faturamento: o middleware de [tab] desvia')
  assert.equal(entra(P('marketing')).path, '/pricing/tabela')
  assert.equal(entra(null).path, '/pricing/tabela')
  assert.deepEqual(entra(P('tabela_precos', 'tabela_precos_tarefas'), { dept: 'mala' }),
    { path: '/pricing/tabela', query: { dept: 'mala' }, hash: '' }, 'com ?dept=: o link de Vendas, com a query')
  assert.equal(entra({ role: 'admin', permissions: {} }, { x: '1' }).path, '/pricing/tabela')
  // O destino passa pelo middleware de [tab].vue: quem só tem Faturamento vai para ele. (M-823: o destino de quem
  // não é administrador é a Tabela; até aqui, o Resumo.)
  assert.equal(ir('tabela', fat), '/pricing/faturamento')
  assert.equal(ir('tabela', conf), '/pricing/conferencia')
  assert.equal(ir('tabela', precos), undefined)
  assert.equal(ir('resumo', fat), '/pricing/faturamento')
  assert.equal(ir('resumo', conf), '/pricing/conferencia')
}

// Menu: Faturamento saiu; Vendas fica marcada no Faturamento. M-797: o item aponta para /pricing
// (abre no Gerente).
const menu = fs.readFileSync(path.resolve(__dirname, '../components/AppSidebar.vue'), 'utf8')
assert.doesNotMatch(menu, /to: '\/faturamento'/)
assert.match(menu, /to: '\/pricing', label: 'Vendas'[^\n]*match: \['\/pricing', '\/faturamento'\]/)

console.log('pricing-faturamento: ok')
