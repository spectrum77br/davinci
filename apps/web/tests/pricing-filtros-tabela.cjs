// Run from apps/web: node tests/pricing-filtros-tabela.cjs
// Tabela de Preços (M-8, 18/11/2026): filtros Plataforma ▾ e Contas ▾ com
// caixas de marcar, cabeçalho igual (11px, 600, 14px, 24px por linha, só
// "Produto" — "Descrição" desde a M-289 — à esquerda), sem o aviãozinho no nome da conta e linhas de 34px.
// Executa as funções e computeds reais da página, sem API nem DOM, e compila
// o SFC inteiro.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (texto) => {
  const out = ts.transpileModule(texto, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
// Função de primeiro nível da página.
const funcao = (nome) => {
  const n = source.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === nome)
  assert.ok(n, `${nome} existe na página`)
  return js(n.getText(source))
}
// Corpo (a arrow) de um `const x = computed(() => ...)` da página.
const computado = (nome) => {
  const st = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
  assert.ok(st, `${nome} existe na página`)
  const dec = st.declarationList.declarations.find((d) => d.name.getText(source) === nome)
  const ini = dec.initializer
  assert.ok(ini && ts.isCallExpression(ini) && ini.expression.getText(source) === 'computed', `${nome} é computed`)
  return js(`const __f = ${ini.arguments[0].getText(source)}`)
}

// ---------- 1) chaves e rótulos
// M-768 (11/12/2026): o nome vem do cadastro de Plataforma ("ML" hoje); o rótulo do ML Kit/Catálogo segue ele.
const LABELS = { amazon: 'Amazon', mercadolivre: 'ML', shopee: 'Shopee', magalu: 'Magalu' }
const platformLabel = (p) => LABELS[p] ?? p
const nomeColuna = (a) => a.coluna ?? a.name
const ajudantes = new Function('platformLabel', 'nomeColuna', [
  funcao('ehCatalogo'), funcao('chavePlataforma'), funcao('rotuloPlataforma'), funcao('chaveConta'),
  'return { ehCatalogo, chavePlataforma, rotuloPlataforma, chaveConta }',
].join('\n'))(platformLabel, nomeColuna)
const { ehCatalogo, chavePlataforma, rotuloPlataforma, chaveConta } = ajudantes

const conta = (id, platform, name, extra = {}) => ({ id, platform, name, canal: 'kit', kit_number: 1, ...extra })
const amzAtlas = conta('a1', 'amazon', 'atlas')
const mgVita = conta('a2', 'magalu', 'vita')
const mlAtlas = conta('a3', 'mercadolivre', 'atlas')
const mlCatAtlas = conta('a4', 'mercadolivre', 'atlas catálogo', { canal: 'catalogo', coluna: 'atlas' })
const shpKia = conta('a5', 'shopee', 'kia')
const shpAtlas = conta('a6', 'shopee', 'Atlas ')
// Ordem da tabela (gridAccountsOrdenadas): Amazon, Magalu, ML kit, ML catálogo, Shopee.
const ordenadas = [amzAtlas, mgVita, mlAtlas, mlCatAtlas, shpKia, shpAtlas]

assert.equal(chavePlataforma(amzAtlas), 'amazon')
assert.equal(chavePlataforma(mlAtlas), 'ml_kit')
assert.equal(chavePlataforma(mlCatAtlas), 'ml_catalogo')
assert.equal(rotuloPlataforma(mlAtlas), 'ML Kit')
assert.equal(rotuloPlataforma(mlCatAtlas), 'ML Catálogo')
assert.equal(rotuloPlataforma(shpKia), 'Shopee')
{
  // Renomeado no cadastro para "Mercado Livre": "Mercado Livre Kit" e "Mercado Livre Catálogo"; a chave não muda.
  const r = new Function('platformLabel', 'nomeColuna', [funcao('ehCatalogo'), funcao('chavePlataforma'), funcao('rotuloPlataforma'),
    'return { chavePlataforma, rotuloPlataforma }'].join('\n'))((p) => (p === 'mercadolivre' ? 'Mercado Livre' : platformLabel(p)), nomeColuna)
  assert.equal(r.rotuloPlataforma(mlAtlas), 'Mercado Livre Kit')
  assert.equal(r.rotuloPlataforma(mlCatAtlas), 'Mercado Livre Catálogo')
  assert.equal(r.chavePlataforma(mlCatAtlas), 'ml_catalogo')
}
// Conta: pelo nome da coluna (o catálogo usa o nome da conta de kit), sem
// separar maiúscula/minúscula nem espaço sobrando.
assert.equal(chaveConta(mlCatAtlas), 'atlas')
assert.equal(chaveConta(shpAtlas), 'atlas')
console.log('pricing filtros: chaves ok')

// ---------- 2) computeds e ações dos filtros, com refs falsas
const ref = (v) => ({ value: v })
// M-930 (15/12/2026): as equipes de Cadastros › Venda › Equipe (GET /api/equipes); null = não leu.
const equipe = (id, nome) => ({ id, numero: id - 100, nome })
const CADASTRO = [equipe(101, 'Equipe 1'), equipe(102, 'Equipe 2'), equipe(103, 'Equipe 3')]
// `contasDaAba`: a lista da aba Contas (/accounts), de onde vem a equipe da
// coluna (o /grid não traz). `admin`: o administrador vê todas as do cadastro.
function montar(contas, { contasDaAba = [], admin = true, cadastro = CADASTRO } = {}) {
  const plataformasDesmarcadas = ref(new Set())
  const contasDesmarcadas = ref(new Set())
  const equipesDesmarcadas = ref(new Set())
  const buscaContas = ref('')
  const gridAccountsOrdenadas = ref(contas)
  const accounts = ref(contasDaAba)
  const isAdmin = ref(admin)
  const equipesDoCadastro = ref(cadastro)
  const comp = (nome, deps) => {
    const nomes = Object.keys(deps)
    const fn = new Function(...nomes, `${computado(nome)}\nreturn __f`)(...nomes.map((n) => deps[n]))
    return { get value() { return fn() } }
  }
  const equipesPorConta = comp('equipesPorConta', { accounts })
  const chavesEquipeDaColuna = new Function('equipesPorConta',
    `${funcao('chavesEquipeDaColuna')}\nreturn chavesEquipeDaColuna`)(equipesPorConta)
  const gridEquipeOptions = comp('gridEquipeOptions', { isAdmin, accounts, equipesDoCadastro })
  // M-290 (02/12/2026): o filtro por kit (Layout › Kit) também entra no
  // gridAccounts; aqui ele começa desligado (null) — o teste dele é o
  // pricing-filtro-kit.cjs. O kit da coluna, com a conta de kit de verdade.
  const kitsMarcadosFiltro = ref(null)
  const { contaNoFiltroKit } = new Function('contaParametros',
    `${funcao('kitDaColuna')}\n${funcao('contaNoFiltroKit')}\nreturn { contaNoFiltroKit }`)((a) => a)
  const base = { chavePlataforma, rotuloPlataforma, chaveConta, nomeColuna, platformLabel, ehCatalogo,
    plataformasDesmarcadas, contasDesmarcadas, equipesDesmarcadas, buscaContas, gridAccountsOrdenadas,
    gridEquipeOptions, chavesEquipeDaColuna, kitsMarcadosFiltro, contaNoFiltroKit }
  const gridAccounts = comp('gridAccounts', base)
  const gridPlatformOptions = comp('gridPlatformOptions', base)
  const gridContaOptions = comp('gridContaOptions', base)
  const gridContaOptionsBuscadas = comp('gridContaOptionsBuscadas', { ...base, gridContaOptions })
  const rotuloContas = comp('rotuloContas', { ...base, gridContaOptions })
  const rotuloFiltroEquipes = comp('rotuloFiltroEquipes', base)
  const acoes = new Function('plataformasDesmarcadas', 'contasDesmarcadas', 'equipesDesmarcadas',
    'gridContaOptionsBuscadas', 'gridPlatformOptions', 'gridEquipeOptions', [
      funcao('alternarFiltro'), funcao('marcarContas'), funcao('marcarPlataformas'), funcao('marcarEquipes'),
      'return { alternarFiltro, marcarContas, marcarPlataformas, marcarEquipes }',
    ].join('\n'))(plataformasDesmarcadas, contasDesmarcadas, equipesDesmarcadas,
    gridContaOptionsBuscadas, gridPlatformOptions, gridEquipeOptions)
  return { plataformasDesmarcadas, contasDesmarcadas, equipesDesmarcadas, kitsMarcadosFiltro, buscaContas, gridAccounts,
    gridPlatformOptions, gridContaOptions, gridContaOptionsBuscadas, rotuloContas, gridEquipeOptions,
    rotuloFiltroEquipes, ...acoes }
}

const t = montar(ordenadas)
const ids = () => t.gridAccounts.value.map((a) => a.id)
// Começa tudo marcado: todas as colunas, na ordem da tabela.
assert.deepEqual(ids(), ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'])
// Plataforma ▾: uma opção por coluna de plataforma, na ordem da tabela.
assert.deepEqual(t.gridPlatformOptions.value.map((o) => o.label), ['Amazon', 'Magalu', 'ML Kit', 'ML Catálogo', 'Shopee'])
assert.ok(t.gridPlatformOptions.value.every((o) => !o.disabled))
// Contas ▾: nomes sem repetir, em ordem alfabética.
assert.deepEqual(t.gridContaOptions.value.map((o) => o.label), ['atlas', 'kia', 'vita'])
assert.equal(t.rotuloContas.value, 'Contas')

// Desmarcar a Shopee esconde as duas colunas dela.
t.alternarFiltro('plataforma', 'shopee', false)
assert.deepEqual(ids(), ['a1', 'a2', 'a3', 'a4'])
// Só a conta "atlas" marcada (Limpar + marcar atlas): todas as colunas da atlas
// que passam na plataforma — a plataforma E a conta.
t.marcarContas(false)
assert.deepEqual(ids(), [])
assert.equal(t.rotuloContas.value, 'Contas (0)')
t.alternarFiltro('conta', 'atlas', true)
assert.deepEqual(ids(), ['a1', 'a3', 'a4'])
t.alternarFiltro('conta', 'kia', true)
assert.equal(t.rotuloContas.value, 'Contas (2)')
// Voltar a Shopee: entram a kia e a Atlas da Shopee.
t.alternarFiltro('plataforma', 'shopee', true)
assert.deepEqual(ids(), ['a1', 'a3', 'a4', 'a5', 'a6'])
// Plataforma: Limpar tira tudo; Marcar todas volta tudo.
t.marcarPlataformas(false)
assert.deepEqual(ids(), [])
t.marcarPlataformas(true)
assert.deepEqual(ids(), ['a1', 'a3', 'a4', 'a5', 'a6'])
// Busca do Contas ▾: Marcar todas / Limpar valem só para as encontradas.
t.buscaContas.value = 'vi'
assert.deepEqual(t.gridContaOptionsBuscadas.value.map((o) => o.label), ['vita'])
t.marcarContas(true)
assert.deepEqual(ids(), ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'])
assert.equal(t.rotuloContas.value, 'Contas')
t.buscaContas.value = ''

// Sem nenhum catálogo ligado, "ML Catálogo" aparece apagado logo depois do ML Kit.
const semCat = montar([amzAtlas, mlAtlas, shpKia])
assert.deepEqual(semCat.gridPlatformOptions.value.map((o) => [o.value, !!o.disabled]),
  [['amazon', false], ['ml_kit', false], ['ml_catalogo', true], ['shopee', false]])
// "Limpar" não guarda a opção apagada.
semCat.marcarPlataformas(false)
assert.deepEqual([...semCat.plataformasDesmarcadas.value].sort(), ['amazon', 'ml_kit', 'shopee'])
console.log('pricing filtros: plataforma e contas ok')

// ---------- 2b) Equipes ▾ (M-26, 23/11/2026): as do cadastro pelo Nome (M-930); soma com os outros dois.
// A grade vem sem equipes (como o /grid); elas vêm da lista da aba Contas.
const eq = (...ns) => ns.map((n) => ({ numero: n, nome: `Equipe ${n - 100}` }))
const daAba = [
  { id: 'a1', equipes: eq(101) },      // Amazon atlas
  { id: 'a2', equipes: eq(102) },      // Magalu vita
  { id: 'a3', equipes: eq(101) },      // ML atlas
  { id: 'a4', equipes: eq(101) },      // ML catálogo atlas (com a da base)
  { id: 'a5', equipes: eq(101, 102) }, // Shopee kia, vista por duas equipes
  { id: 'a6', equipes: [] },           // Shopee Atlas, sem equipe
]
const e = montar(ordenadas.map((c) => ({ ...c, equipes: [] })), { contasDaAba: daAba })
const idsE = () => e.gridAccounts.value.map((a) => a.id)
// O administrador: todas as do cadastro, mesmo sem conta da equipe 3 no departamento.
const opcoesE = (m) => m.gridEquipeOptions.value.map((o) => [o.value, o.label])
assert.deepEqual(opcoesE(e), [['101', 'Equipe 1'], ['102', 'Equipe 2'], ['103', 'Equipe 3']])
assert.equal(e.rotuloFiltroEquipes.value, 'Equipes')
// Tudo marcado = sem filtro: todas as colunas, inclusive a conta sem equipe.
assert.deepEqual(idsE(), ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'])
// Só a 1: somem a da 2 e a sem equipe; a vista por duas equipes fica.
e.alternarFiltro('equipe', '102', false)
e.alternarFiltro('equipe', '103', false)
assert.deepEqual(idsE(), ['a1', 'a3', 'a4', 'a5'])
assert.equal(e.rotuloFiltroEquipes.value, 'Equipes (1)')
// Só a 3, sem conta dela aqui: a grade fica sem colunas de conta.
e.alternarFiltro('equipe', '101', false)
e.alternarFiltro('equipe', '103', true)
assert.deepEqual(idsE(), [])
// Limpar desmarca as três; só a 2 de volta, e soma com a Plataforma.
e.marcarEquipes(false)
assert.equal(e.rotuloFiltroEquipes.value, 'Equipes (0)')
assert.deepEqual(idsE(), [])
e.alternarFiltro('equipe', '102', true)
assert.deepEqual(idsE(), ['a2', 'a5'])
e.alternarFiltro('plataforma', 'magalu', false)
assert.deepEqual(idsE(), ['a5'])
e.alternarFiltro('plataforma', 'magalu', true)
// Marcar todas: volta tudo, inclusive a sem equipe.
e.marcarEquipes(true)
assert.equal(e.equipesDesmarcadas.value.size, 0)
assert.deepEqual(idsE(), ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'])
// Equipe que já venha na própria coluna da grade também vale.
const naGrade = montar([{ ...amzAtlas, equipes: eq(103) }, mgVita], { contasDaAba: [] })
naGrade.marcarEquipes(false)
naGrade.alternarFiltro('equipe', '103', true)
assert.deepEqual(naGrade.gridAccounts.value.map((a) => a.id), ['a1'])
// Não é permissão: quem é de equipe só recebe as contas dela, e a lista
// mostra só a(s) equipe(s) dela.
const vendedor = montar(ordenadas, { contasDaAba: [{ id: 'a2', equipes: eq(102) }, { id: 'a6', equipes: [] }], admin: false })
assert.deepEqual(vendedor.gridEquipeOptions.value.map((o) => o.label), ['Equipe 2'])
// Sem nenhuma equipe nas contas que vê: as do cadastro (nenhuma, se ele não veio).
const semEquipe = montar(ordenadas, { contasDaAba: [], admin: false })
assert.deepEqual(semEquipe.gridEquipeOptions.value.map((o) => o.label), ['Equipe 1', 'Equipe 2', 'Equipe 3'])
assert.deepEqual(opcoesE(montar(ordenadas, { contasDaAba: [], admin: false, cadastro: null })), [])
assert.deepEqual(opcoesE(montar(ordenadas, { contasDaAba: [], cadastro: null })), [])
// M-930: equipe nova e equipe renomeada aparecem sozinhas, em A–Z, com o número pelo valor; o valor é o código.
assert.deepEqual(opcoesE(montar(ordenadas, { contasDaAba: daAba, cadastro: [equipe(110, 'Equipe 10'), ...CADASTRO] })),
  [['101', 'Equipe 1'], ['102', 'Equipe 2'], ['103', 'Equipe 3'], ['110', 'Equipe 10']])
const renomeada = montar(ordenadas.map((c) => ({ ...c, equipes: [] })), { contasDaAba: daAba, cadastro: [equipe(101, 'Londres'), ...CADASTRO.slice(1)] })
assert.deepEqual(opcoesE(renomeada), [['102', 'Equipe 2'], ['103', 'Equipe 3'], ['101', 'Londres']])
renomeada.marcarEquipes(false)
renomeada.alternarFiltro('equipe', '101', true)
assert.deepEqual(renomeada.gridAccounts.value.map((a) => a.id), ['a1', 'a3', 'a4', 'a5'], 'a renomeada filtra pelo mesmo código')
// O administrador enquanto o cadastro não veio: as equipes das contas, com o nome que veio nelas.
const semCadastro = montar(ordenadas, {
  contasDaAba: [{ id: 'a1', equipes: [{ numero: 101, nome: 'Londres' }] }, { id: 'a5', equipes: [{ numero: 102, nome: 'Israel' }, { numero: 101, nome: 'Londres' }] }],
  cadastro: null,
})
assert.deepEqual(opcoesE(semCadastro), [['102', 'Israel'], ['101', 'Londres']])
// A leitura: GET /api/equipes, sem segurar a página; falhou, fica null. Nenhuma lista fixa de equipes na tela.
{
  assert.doesNotMatch(setup, /EQUIPES_DO_FILTRO|label: '[123]'/)
  assert.match(setup, /await loadAccounts\(\)\s*(?:\/\/[^\n]*\n\s*)*void carregarEquipesDoCadastro\(\)/)
  const equipesDoCadastro = ref([equipe(101, 'Equipe 1')])
  const ler = (api) => new Function('api', 'equipesDoCadastro',
    `${funcao('carregarEquipesDoCadastro')}\nreturn carregarEquipesDoCadastro()`)(api, equipesDoCadastro)
  const pedidas = []
  ler(async (url) => { pedidas.push(url); return CADASTRO })
    .then(() => {
      assert.deepEqual(pedidas, ['/api/equipes'])
      assert.equal(equipesDoCadastro.value, CADASTRO)
      return ler(async () => { throw new Error('caiu') })
    })
    .then(() => assert.equal(equipesDoCadastro.value, null))
    .catch((e) => { console.error(e); process.exit(1) })
}
console.log('pricing filtros: equipes ok')

// ---------- 2c) M-290 (02/12/2026): o Kit soma com Plataforma, Contas e Equipes
// (as opções desses três menus não mudam). Aqui todas as contas são do kit 1.
{
  const k = montar(ordenadas)
  const idsK = () => k.gridAccounts.value.map((a) => a.id)
  k.kitsMarcadosFiltro.value = new Set([1])
  assert.deepEqual(idsK(), ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'], 'só o Kit 1 marcado: todas (são do kit 1)')
  k.kitsMarcadosFiltro.value = new Set([2])
  assert.deepEqual(idsK(), [], 'só o Kit 2: nenhuma conta')
  k.kitsMarcadosFiltro.value = new Set([1])
  k.alternarFiltro('plataforma', 'shopee', false)
  assert.deepEqual(idsK(), ['a1', 'a2', 'a3', 'a4'], 'Kit E Plataforma')
  assert.deepEqual(k.gridPlatformOptions.value.map((o) => o.label), ['Amazon', 'Magalu', 'ML Kit', 'ML Catálogo', 'Shopee'])
  assert.deepEqual(k.gridContaOptions.value.map((o) => o.label), ['atlas', 'kia', 'vita'])
  console.log('pricing filtros: kit soma com os outros ok')
}

// ---------- 3) script: não é lembrado (recarregar volta tudo marcado), a troca
// de departamento limpa, e o "Enviar todas" usa só as colunas visíveis.
assert.doesNotMatch(setup, /gridPlatformFilter/)
assert.match(setup, /const plataformasDesmarcadas = ref<Set<string>>\(new Set\(\)\)/)
assert.match(setup, /const contasDesmarcadas = ref<Set<string>>\(new Set\(\)\)/)
assert.match(setup, /const equipesDesmarcadas = ref<Set<string>>\(new Set\(\)\)/)
assert.doesNotMatch(setup, /(gravarPreferencia|localStorage)[^\n]*(plataformasDesmarcadas|contasDesmarcadas|equipesDesmarcadas)/)
const iTroca = setup.indexOf('watch(department, async')
assert.ok(iTroca > 0, 'watch da troca de departamento')
const trocaDepto = setup.slice(iTroca)
assert.match(trocaDepto, /plataformasDesmarcadas\.value = new Set\(\)\s*contasDesmarcadas\.value = new Set\(\)\s*equipesDesmarcadas\.value = new Set\(\)/)
// M-26: o Atualizar trata o Equipes como os outros dois (Geral com filtro
// manda só as colunas visíveis); o Excel continua sem filtro nenhum.
assert.match(funcao('executarAtualizar'), /!contasDesmarcadas\.value\.size && !equipesDesmarcadas\.value\.size/)
// M-528 (06/12/2026): sem os filtros da barra, mas com os grupos de contas do Layout (caixa e ordem).
assert.match(funcao('handleExportExcel'), /const accs = contasNaOrdemDoLayout\(gridAccountsOrdenadas\.value\)/)
// M-14: o "Enviar todas" virou "Atualizar anúncio" do Atualizar ▾, pelas
// colunas visíveis (gridAccounts) e só as escolhidas.
assert.match(funcao('enviarPrecoDasContas'), /for \(const a of gridAccounts\.value\)/)
console.log('pricing filtros: script ok')

// ---------- 4) template
const tpl = descriptor.template.content
const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
assert.ok(iTabela > 0, 'aba Tabela de Preços no template')
const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
// Barra na ordem do pedido (sem os comentários, que citam os botões).
const barra = tabela.slice(0, tabela.indexOf('<table')).replace(/<!--[\s\S]*?-->/g, '')
// M-14 (18/11/2026): Recarregar e Conferir anúncios saíram (viraram opções do
// Atualizar ▾, que era o Enviar ▾).
// M-26: Equipes ▾ antes do Excel. M-104 (27/11/2026): o Layout ▾ fica logo
// antes do Excel, depois do Equipes ▾.
const ordem = ['v-model="gridSearch"', 'data-filtro="plataforma"', 'data-filtro="contas"', 'data-filtro="equipes"',
  'data-acao="layout"', 'handleExportExcel', 'data-acao="atualizar"', 'data-prazo-reposicao', 'data-acao="margem"']
let antes = -1
for (const marca of ordem) {
  const i = barra.indexOf(marca)
  assert.ok(i > antes, `barra: ${marca} na ordem`)
  antes = i
}
// M-104: nada entre o Layout ▾ e o Excel além do próprio menu do Layout (que
// vem junto do botão, no lugar novo).
{
  const iExcel = barra.lastIndexOf('<button', barra.indexOf('handleExportExcel'))
  const entre = barra.slice(barra.indexOf('data-acao="layout"'), iExcel)
  assert.ok(entre.includes('data-menu-layout'), 'o menu do Layout está junto do botão')
  assert.ok(!entre.includes('<PopoverRoot') && !/class="btn /.test(entre), 'Layout logo antes do Excel')
}
assert.ok(!barra.includes('Recarregar'), 'o Recarregar saiu da barra')
// M-26 (24/11/2026): sem a lista da aba Contas (quem não pode ver Contas,
// ex. churchill) não se sabe a equipe da coluna; o Equipes ▾ não aparece,
// senão desmarcar uma caixa esvaziaria a grade.
assert.match(tabela, /<PopoverRoot v-if="!accountsErr">\s*<PopoverTrigger as-child>\s*<button[^>]*data-filtro="equipes"/)
assert.ok(!barra.includes('conferir-anuncios') && !barra.includes('Conferir anúncios'), 'o Conferir anúncios saiu da barra')
assert.ok(!barra.includes('pushAllAndClose') && !barra.includes('showPushMenu'), 'o menu do Enviar saiu')
assert.doesNotMatch(barra, /<select/, 'Plataforma não é mais select')
assert.match(barra, /data-menu-plataforma[\s\S]*?Marcar todas[\s\S]*?Limpar[\s\S]*?type="checkbox"/)
assert.match(barra, /data-menu-contas[\s\S]*?v-model="buscaContas"[\s\S]*?Marcar todas[\s\S]*?Limpar[\s\S]*?type="checkbox"/)
assert.match(barra, /\{\{ rotuloContas \}\}/)
assert.match(barra, /data-menu-equipes[\s\S]*?Marcar todas[\s\S]*?Limpar[\s\S]*?v-for="o in gridEquipeOptions"[\s\S]*?type="checkbox"/)
assert.match(barra, /\{\{ rotuloFiltroEquipes \}\}/)
assert.match(barra, /alternarFiltro\('equipe', o\.value/)

// Cabeçalho: sem aviãozinho; todo <th> com 24px e o mesmo texto; só Produto à esquerda.
const cab = tabela.slice(tabela.indexOf('<thead'), tabela.indexOf('</thead>'))
assert.ok(!cab.includes('<Send') && !cab.includes('pushAccountColumn'), 'aviãozinho saiu do cabeçalho')
assert.doesNotMatch(cab, /text-\[10px\]|text-xs/)
const ths = [...cab.matchAll(/<th\b[\s\S]*?>/g)].map((m) => m[0])
assert.ok(ths.length >= 10)
for (const th of ths) {
  assert.match(th, /\bh-6\b/, `th com 24px: ${th.slice(0, 60)}`)
  if (th.trimEnd().endsWith('/>')) continue // canto vazio das colunas presas
  assert.match(th, /text-\[11px\] font-bold leading-\[14px\]/, `texto do th: ${th.slice(0, 60)}`)
  assert.match(th, /align-middle/)
}
const esquerda = ths.filter((th) => th.includes('text-left'))
assert.equal(esquerda.length, 1)
// M-289 (02/12/2026): o título "Produto" virou "Descrição" (como a tabela Estoque).
assert.match(cab, /text-left[^>]*>Descrição<\/th>/)
assert.doesNotMatch(cab, />Produto<\/th>/)
// M-289: Produto modelo, Categoria de venda e Condição de venda em até 2 linhas de 12px (no div de dentro).
for (const r of ['Produto modelo', 'Categoria de venda', 'Condição de venda']) {
  assert.ok(cab.includes(`><div class="line-clamp-2 leading-[12px]">${r}</div></th>`), r)
}
assert.match(cab, /:colspan="group\.accounts\.length"/)

// Linhas de 34px e o (!) no pé da célula, fora do fluxo.
const corpo = tabela.slice(tabela.indexOf('<tbody'))
assert.match(corpo, /class="h-\[34px\] border-t[^"]*"\s*data-linha-grade/)
assert.match(corpo, /class="absolute inset-x-1 bottom-px [^"]*text-\[9px\][^"]*"\s*:title="tituloDivergencia/)
console.log('pricing filtros: template ok')

// ---------- 5) o SFC inteiro compila (script + template).
const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
const out = compileTemplate({
  source: tpl, filename, id: 'pricing-tab',
  compilerOptions: { isTS: true, bindingMetadata: script.bindings },
})
assert.deepEqual(out.errors, [], 'template compila')
for (const b of ['gridPlatformOptions', 'gridContaOptionsBuscadas', 'rotuloContas', 'alternarFiltro', 'marcarContas',
  'marcarPlataformas', 'plataformasDesmarcadas', 'contasDesmarcadas', 'buscaContas',
  'gridEquipeOptions', 'rotuloFiltroEquipes', 'marcarEquipes', 'equipesDesmarcadas']) {
  assert.ok(script.bindings[b], `${b} exposto ao template`)
}
console.log('pricing-filtros-tabela: ok')
