// node tests/atendimento-gerente-m730.cjs — M-730 (10/12/2026, Prévia 138, 2 de 3): Atendimento › Gerente (Tarefas e
// Resumo) igual à Vendas › Gerente, com a lista PRÓPRIA do Atendimento (area = 'atendimento'). Aqui, o que não depende
// da tela do Atendimento da M-729:
//  · lib/gerentes.ts: quem vê (a chave `atendimento` do /me, a mesma do middleware/atendimento.ts) e as frases;
//  · components/GerenteArea.vue lê os centros (o Atendimento tem Centro de custo, Plataforma e Conta como a Vendas);
//  · o link do sino da API (services/gerentes.py) abre a aba Gerente › Resumo do Atendimento.
// A aba na página (pages/atendimento.vue) entra sobre a versão da M-729 (o patch fica na nota da M-730).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')

const web = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const transpile = (source) => {
  const out = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
function modulo(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(web(rel)))(mod, mod.exports, (n) => (n === 'vue' ? Vue : require(n)))
  return mod.exports
}

// ------------------------------------------------ lib/gerentes.ts
const G = modulo('lib/gerentes.ts')
assert.equal(G.ehAreaGerente('atendimento'), true)
assert.equal(G.ehAreaGerente('ATENDIMENTO'), false)
// Quem vê (item 5: "a mesma de quem vê o Atendimento"): a chave `atendimento` do /me. O administrador sempre.
const p = (extra = {}, role = 'user') => ({ role, permissions: {}, ...extra })
const casos = [
  [null, false],
  [p({}, 'admin'), true],
  [p({ atendimento: true }), true],
  [p({ atendimento: false }), false],
  [p({}), false],
  // As permissões das outras telas não abrem o Gerente do Atendimento.
  [p({ erp: true, erp_movimentacao: true, permissions: { tabela_precos: { view: true }, conciliacao: { view: true } } }), false],
]
for (const [pessoa, ve] of casos) {
  const tudo = [G.podeVerTarefas(pessoa, 'atendimento'), G.podeVerResumo(pessoa, 'atendimento'), G.podeVerGerente(pessoa, 'atendimento')]
  assert.deepEqual(tudo, [ve, ve, ve], JSON.stringify(pessoa))
}
// E quem vê o Atendimento não vê o Gerente das outras áreas por isso.
for (const area of ['estoque', 'pedidos', 'conciliacao', 'marketing']) {
  assert.equal(G.podeVerGerente(p({ atendimento: true }), area), false, area)
}
// A mesma chave do middleware da página.
assert.match(web('middleware/atendimento.ts'), /if \(u\.atendimento !== true\) return navigateTo\('\/403'\)/)
// Itens 2 e 3: as frases.
assert.equal(G.fraseTarefasVazia('atendimento'), 'Nenhuma tarefa do Atendimento ainda. Use Incluir para criar a primeira.')
assert.equal(G.fraseResumoVazio('atendimento'), 'Nenhuma linha. O resumo aparece quando as tarefas do Atendimento forem feitas.')

// ------------------------------------------------ GerenteArea: o Atendimento lê os centros (só a Marketing não)
assert.match(web('components/GerenteArea.vue'), /const centros = useCentrosDasTarefas\(props\.area !== 'marketing'\)/)

// ------------------------------------------------ o link do sino (API)
const servico = fs.readFileSync(path.resolve(__dirname, '../../api/app/services/gerentes.py'), 'utf8')
assert.match(servico, /AREA_ATENDIMENTO: "\/atendimento\?tab=gerente&gerente=resumo"/)

console.log('ok: atendimento-gerente-m730')
