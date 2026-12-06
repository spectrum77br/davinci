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

// O botão: na linha dos departamentos, depois deles (Eletro), sem número.
const tpl = descriptor.template.content
const linha = tpl.slice(tpl.indexOf('<!-- ============================================ Department pills -->'),
  tpl.indexOf('<!-- ============================================ Sub-tabs -->'))
const iDepts = linha.indexOf('v-for="d in DEPARTMENTS"')
const iFat = linha.indexOf('data-botao-faturamento')
assert.ok(iDepts > 0 && iFat > iDepts, 'Faturamento comes after the department buttons')
const botao = linha.slice(linha.lastIndexOf('<button', iFat), linha.indexOf('</button>', iFat))
assert.match(botao, /v-if="podeFaturamento"/)
// M-395 (03/12/2026): só o nome — sem o símbolo (Coins) e sem número.
assert.match(botao, />\s*Faturamento\s*$/, 'just the name, no count')
assert.doesNotMatch(botao, /<Coins|<component|\d/, 'no icon, no number')
// M-237 (02/12/2026): abas do tema (.aba-padrao; a escolhida, .aba-ativa).
assert.match(botao, /class="aba-padrao"\s*:class="tab === 'faturamento' \? 'aba-ativa' : ''"/, 'same tab style as the departments')
assert.match(setup, /const ABAS_DE_CIMA: Tab\[\] = \['faturamento', 'tarefas', 'resumo'\]/)
assert.match(setup, /const abaDeCima = computed\(\(\) => ABAS_DE_CIMA\.includes\(tab\.value\)\)/)
assert.match(linha, /:class="!abaDeCima && department === d\.value/, 'no department lit while Faturamento (or Tarefas/Resumo) is open')
assert.match(linha, /<template v-if="podePrecos \|\| podeConferencia">/, 'departments are for whoever sees the Tabela de Preços (or only the Conferência)')
// As sub-abas somem no Faturamento (e nas Tarefas e no Resumo); a tela é a de antes.
assert.match(tpl, /<!-- ============================================ Sub-tabs -->[\s\S]*?<div v-if="!abaDeCima" class="abas-padrao">/)
assert.match(tpl, /<\/section>\s*(<!--[\s\S]*?-->\s*)*<FaturamentoPainel v-else-if="tab === 'faturamento'" embutido \/>/,
  'Faturamento panel closes the v-if chain of the sections')
// Escolher um departamento com o Faturamento aberto volta para a Tabela (quem só vê a
// Conferência, para ela: a 1ª sub-aba que a pessoa vê).
assert.match(setup, /if \(abaDeCima\.value\) \{\s*const destino = abasVisiveis\.value\[0\]\?\.key \?\? 'tabela'\s*router\.push\(\{ path: `\/pricing\/\$\{destino\}`, query: \{ \.\.\.queryPara\(destino\), dept: v \} \}\)/)
// Quem só tem Faturamento não carrega a Tabela de Preços; Tarefas, Resumo e Conferência não
// carregam produtos nem integrações. Quem só vê a Conferência lê os departamentos: são os centros
// de custo do Layout dela (M-427). M-529 (06/12/2026): ninguém mais carrega a lista de produtos (a
// sub-aba Produtos saiu; a grade vem do /grid).
assert.doesNotMatch(setup, /loadProducts/)
assert.match(setup, /if \(podePrecos\.value\) \{\s*await loadSegments\(\)\s*await loadAccounts\(\)\s*if \(!abaDeCima\.value && tab\.value !== 'conferencia'\) \{\s*await loadIntegrations\(\)\s*\}\s*\} else if \(tab\.value === 'conferencia'\) \{\s*(?:\/\/[^\n]*\s*)?await loadSegments\(\)\s*\}/)

// /pricing (sem aba) deixa entrar quem /pricing/[tab] deixa: o redirecionamento
// para /pricing/tabela leva quem só tem Faturamento ao Faturamento (acima).
const indice = fs.readFileSync(path.resolve(__dirname, '../pages/pricing/index.vue'), 'utf8')
assert.match(indice, /permissionAny: \[\s*\{ resource: 'tabela_precos', action: 'view' \},\s*\{ resource: 'faturamento', action: 'view' \},\s*\{ resource: 'marketing', action: 'view' \},\s*\]/)
assert.doesNotMatch(indice, /permission: \{/, 'not only tabela_precos any more')
assert.match(indice, /navigateTo\('\/pricing\/tabela'/)

// Menu: Faturamento saiu; a Tabela de preços fica marcada no Faturamento.
const menu = fs.readFileSync(path.resolve(__dirname, '../components/AppSidebar.vue'), 'utf8')
assert.doesNotMatch(menu, /to: '\/faturamento'/)
assert.match(menu, /to: '\/pricing\/tabela', label: 'Vendas'[^\n]*match: \['\/pricing', '\/faturamento'\]/)

console.log('pricing-faturamento: ok')
