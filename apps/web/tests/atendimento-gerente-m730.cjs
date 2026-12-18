// node tests/atendimento-gerente-m730.cjs — M-730 (10/12/2026, Prévia 138, 2 de 3): Atendimento › Gerente (Tarefas e
// Resumo) igual à Vendas › Gerente, com a lista PRÓPRIA do Atendimento (area = 'atendimento'). Aqui, o que não depende
// da tela do Atendimento da M-729:
//  · lib/gerentes.ts: quem vê (a chave `atendimento` do /me, a mesma do middleware/atendimento.ts) e as frases;
//  · components/GerenteArea.vue lê os centros (o Atendimento tem Centro de custo, Plataforma e Conta como a Vendas);
//  · o link do sino da API (services/gerentes.py) abre a aba Gerente › Resumo do Atendimento.
// A aba na página (pages/atendimento.vue) entra sobre a versão da M-729 (o patch fica na nota da M-730).
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem vê o Atendimento (a chave `atendimento`) não vê mais
// o Gerente dele; a aba Gerente some para quem não é administrador e a tela abre na Caixa (a montagem das abas está em
// atendimento-email-lojas.cjs; aqui, a conta da página).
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
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — a chave `atendimento` não abre mais o Gerente.
const p = (extra = {}, role = 'user') => ({ role, permissions: {}, ...extra })
const casos = [
  [null, false],
  [p({}, 'admin'), true],
  [p({ atendimento: true }), false],
  [p({ atendimento: true, permissions: { atendimento: { view: true, edit: true, delete: true } } }), false],
  [p({ atendimento: false }), false],
  [p({}), false],
  // As permissões das outras telas não abrem o Gerente do Atendimento.
  [p({ erp: true, erp_movimentacao: true, permissions: { tabela_precos: { view: true }, conciliacao: { view: true } } }), false],
]
for (const [pessoa, ve] of casos) {
  const tudo = [G.podeVerTarefas(pessoa, 'atendimento'), G.podeVerResumo(pessoa, 'atendimento'), G.podeVerGerente(pessoa, 'atendimento')]
  assert.deepEqual(tudo, [ve, ve, ve], JSON.stringify(pessoa))
}
// E quem vê o Atendimento não vê o Gerente das outras áreas por isso; o administrador vê todas.
for (const area of ['estoque', 'pedidos', 'conciliacao', 'marketing']) {
  assert.equal(G.podeVerGerente(p({ atendimento: true }), area), false, area)
  assert.equal(G.podeVerGerente(p({}, 'admin'), area), true, area)
}
// M-823: a sub-aba Chamados do Atendimento: os chamados de origem Atendimento.
assert.deepEqual(G.origensDoGerente('atendimento'), ['atendimento'])
assert.deepEqual(G.origensParaAbrir('atendimento'), ['atendimento'])
// A mesma chave do middleware da página.
assert.match(web('middleware/atendimento.ts'), /if \(u\.atendimento !== true\) return navigateTo\('\/403'\)/)
// Itens 2 e 3: as frases.
assert.equal(G.fraseTarefasVazia('atendimento'), 'Nenhuma tarefa do Atendimento ainda. Use Incluir para criar a primeira.')
assert.equal(G.fraseResumoVazio('atendimento'), 'Nenhuma linha. O resumo aparece quando as tarefas do Atendimento forem feitas.')

// ------------------------------------------------ GerenteArea: o Atendimento lê os centros (só a Marketing não)
// M-728: a Contas também não lê os segments (o Centro de custo dela é o do cadastro de centros).
// M-801: + a Valuation e a Compras; M-825: + o Jurídico (na linha de baixo).
assert.match(web('components/GerenteArea.vue'), /const centros = useCentrosDasTarefas\(\s*props\.area !== 'marketing' && props\.area !== 'contas'(?: && props\.area !== 'valuation' && props\.area !== 'compras')?(?:\s*&& props\.area !== 'juridico')?,?\s*\)/)

// ------------------------------------------------ o link do sino (API)
const servico = fs.readFileSync(path.resolve(__dirname, '../../api/app/services/gerentes.py'), 'utf8')
assert.match(servico, /AREA_ATENDIMENTO: "\/atendimento\?tab=gerente&gerente=resumo"/)

// ------------------------------------------------ a tela (pages/atendimento.vue)
// M-798 (11/12/2026): o Gerente é a 1ª aba e as demais em A–Z (Gerente | Caixa | E-mail | Garantia |
// Métricas); o quadro é o GerenteArea do Atendimento, com Tarefas | Resumo no endereço (?gerente=). As abas
// visíveis, a aba que abre e o ?tab=gerente estão em atendimento-email-lojas.cjs.
{
  const pagina = web('pages/atendimento.vue')
  assert.match(pagina, /const ABA_GERENTE_NA_TELA = true/)
  const abas = [...pagina.matchAll(/\{ value: '([a-z]+)', label: '([^']+)' \}/g)].map((m) => `${m[1]}:${m[2]}`)
  // M-798: Gerente primeiro; as demais em ordem alfabética. M-1060 (Prévia 186): + Mensagens.
  assert.deepEqual(abas, ['gerente:Gerente', 'caixa:Caixa', 'mail:E-mail', 'garantia:Garantia', 'mensagens:Mensagens', 'metricas:Métricas'], 'Gerente | Caixa | E-mail | Garantia | Mensagens | Métricas')
  const resto = abas.slice(1).map((a) => a.split(':')[1])
  assert.deepEqual(resto, [...resto].sort((a, b) => a.localeCompare(b, 'pt-BR')), 'depois do Gerente, A–Z')
  // O quadro: só na aba Gerente, a área do Atendimento e a sub-aba ligada ao endereço.
  const quadros = pagina.match(/<GerenteArea[^>]*\/>/g) || []
  assert.equal(quadros.length, 1)
  // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — o quadro só com a aba Gerente na tela.
  assert.match(quadros[0], /v-if="aba === 'gerente' && veAbaGerente"/)
  assert.match(quadros[0], /area="atendimento"/)
  assert.match(quadros[0], /v-model:aba="gerenteAba"/)
  // ?gerente=resumo (o link do sino) abre o Resumo; o resto, Tarefas; fora do Gerente o ?gerente= sai. M-823: + o
  // ?gerente=chamados (a sub-aba Chamados).
  const i0 = pagina.indexOf('const gerenteAba = ref<')
  assert.ok(i0 > 0)
  const gerenteAbaDe = (query) => new Function('ref', 'route', `${transpile(pagina.slice(i0, pagina.indexOf('\n)\n', i0) + 3))}\nreturn gerenteAba.value`)((v) => ({ value: v }), { query })
  assert.equal(gerenteAbaDe({ gerente: 'resumo' }), 'resumo')
  assert.equal(gerenteAbaDe({ gerente: 'chamados' }), 'chamados')
  assert.equal(gerenteAbaDe({ gerente: 'xyz' }), 'tarefas')
  assert.equal(gerenteAbaDe({}), 'tarefas')
  // A conta da aba Gerente: só o administrador (o watch fecha a aba de quem deixa de ser).
  assert.match(pagina, /const veAbaGerente = computed\(\(\) => ABA_GERENTE_NA_TELA && ehAdmin\.value\)/)
  // M-1060 (Prévia 186): a aba Mensagens, só o administrador.
  assert.match(pagina, /function abasDe\(veEmail: boolean, veGerente: boolean\) \{\s*return ABAS\.filter\(\(a\) => \(a\.value !== 'mail' \|\| veEmail\) && \(a\.value !== 'gerente' \|\| veGerente\) && \(a\.value !== 'mensagens' \|\| ehAdmin\.value\) && veDoGrupo\(a\.value\)\)/)
  assert.match(pagina, /watch\(veAbaGerente, \(v\) => \{\s*if \(!v && aba\.value === 'gerente'\) aba\.value = 'caixa'\s*\}\)/)
  assert.match(pagina, /if \(aba\.value === 'gerente'\) query\.gerente = gerenteAba\.value\s*\n\s*else delete query\.gerente/)
  assert.match(pagina, /watch\(\[aba, selecionada, emailConversa, gerenteAba\], sincronizarUrl\)/)
  // M-798 (11/12/2026): o endereço sem ?tab= é o Gerente; a Caixa grava ?tab=caixa; o ?gerente= vai junto
  // no Gerente e sai fora dele. (O sincronizarUrl de verdade, com uma rota de mentira.)
  const i = pagina.indexOf('function sincronizarUrl() {')
  const f = pagina.indexOf('\nwatch([aba, selecionada, emailConversa, gerenteAba], sincronizarUrl)', i)
  assert.ok(i > 0 && f > i)
  const ts = require('typescript')
  const codigo = ts.transpileModule(pagina.slice(i, f), { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const url = (abaAtual, query, extra = {}) => {
    let feita = null
    const router = { replace: ({ query: q }) => { feita = q } }
    new Function('route', 'router', 'aba', 'naCaixa', 'selecionada', 'emailConversa', 'gerenteAba', `${codigo}\nsincronizarUrl()`)(
      { query }, router, { value: abaAtual }, { value: abaAtual === 'caixa' || abaAtual === 'humano' },
      { value: extra.selecionada ?? null }, { value: extra.email ?? null }, { value: extra.gerente ?? 'tarefas' },
    )
    return feita
  }
  assert.deepEqual(url('gerente', { tab: 'caixa' }), { gerente: 'tarefas' }, 'Gerente: sem ?tab=, com ?gerente=')
  assert.deepEqual(url('gerente', {}, { gerente: 'resumo' }), { gerente: 'resumo' })
  assert.deepEqual(url('caixa', { gerente: 'resumo' }), { tab: 'caixa' }, 'Caixa: ?tab=caixa, sem ?gerente=')
  assert.deepEqual(url('caixa', {}, { selecionada: 'c-1' }), { tab: 'caixa', conversa: 'c-1' }, 'Caixa com a conversa aberta')
  assert.deepEqual(url('metricas', { conversa: 'c-1' }), { tab: 'metricas' })
  assert.deepEqual(url('mail', {}, { email: 'e-1' }), { tab: 'mail', conversa: 'e-1' })
  // M-798: o menu "Atendimento" com a página aberta (endereço sem ?tab= nem ?conversa=) volta à 1ª aba.
  assert.match(pagina, /\nwatch\(\(\) => \[route\.query\.tab, route\.query\.conversa\], aoVoltarAoEnderecoPuro\)\n/)
  const j = pagina.indexOf('function aoVoltarAoEnderecoPuro() {')
  const k = pagina.indexOf('\nwatch(() => [route.query.tab', j)
  assert.ok(j > 0 && k > j)
  const volta = ts.transpileModule(pagina.slice(j, k), { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const depois = (abaAtual, query, primeira = 'gerente') => {
    const aba = { value: abaAtual }
    new Function('route', 'aba', 'abasVisiveis', `${volta}\naoVoltarAoEnderecoPuro()`)({ query }, aba, { value: primeira ? [{ value: primeira }, { value: 'caixa' }] : [] })
    return aba.value
  }
  assert.equal(depois('caixa', {}), 'gerente', 'na Caixa, o menu leva ao Gerente')
  assert.equal(depois('metricas', { gerente: 'tarefas' }), 'gerente')
  assert.equal(depois('caixa', { tab: 'caixa' }), 'caixa', 'o endereço que a Caixa grava não mexe')
  assert.equal(depois('caixa', { conversa: 'c-1' }), 'caixa', 'link de conversa não tira da Caixa')
  assert.equal(depois('mail', { tab: 'mail', conversa: 'e-1' }), 'mail')
  assert.equal(depois('gerente', { gerente: 'resumo' }), 'gerente')
  assert.equal(depois('metricas', {}, 'caixa'), 'caixa', 'sem a aba Gerente na tela, a 1ª é a Caixa')
}

console.log('ok: atendimento-gerente-m730')
