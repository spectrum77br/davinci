// Run from apps/web: node tests/pricing-layout-filtros.cjs
// Tabela de Preços — M-196 (30/11/2026): Layout com 7d, 30d, Estoque e
// Reposição separados (uma caixa por coluna, lembrada em chaves novas), "Filtrar"
// em cada item menos Kit, filtro Pendências (cartão vermelho nas contas da tela)
// e o Excel seguindo os filtros. Executa as funções e computeds reais da página
// (sem API nem DOM) com os números do pedido (Celular, 46 linhas) e confere o
// template; compila o SFC inteiro no fim.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (t) => {
  const out = ts.transpileModule(t, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const declaracao = (nome) => {
  const st = source.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
    || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
  assert.ok(st, `${nome} existe na página`)
  return js(st.getText(source))
}
const temDeclaracao = (nome) => source.statements.some((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
  || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })
function modulo(nomes, ctx, expor, extra = '') {
  const chaves = ['ref', 'computed', ...Object.keys(ctx)]
  const corpo = nomes.map(declaracao).join('\n')
  return new Function(...chaves, `${corpo}\n${extra}\nreturn { ${expor.join(', ')} }`)(ref, computed, ...Object.values(ctx))
}

// M-476 (04/12/2026): as colunas do menu Layout na ordem de fábrica (a ordem mudada: pricing-ordem-colunas.cjs).
const { COLUNAS_LAYOUT } = modulo(['LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
  'LARGURA_CONDICAO_VENDA', 'COLUNAS_LAYOUT'], {}, ['COLUNAS_LAYOUT'])
const colunasOrdenadas = ref(COLUNAS_LAYOUT)

// ---------- 1) os itens do Layout, na ordem da tabela (M-476; antes em A–Z), e as caixas das colunas
// M-289 (02/12/2026): + Produto modelo, Categoria de venda e Condição de venda (esta só ADM).
const ocultos = () => ({
  ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false),
  ocultarReposicao: ref(false), ocultarKits: ref(false), ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false),
  ocultarCondicaoVenda: ref(false),
})
{
  const o = ocultos()
  const department = ref('celular')
  const isAdmin = ref(true)
  // M-290 (02/12/2026): o "Filtrar" do Kit só existe com filtroKitExiste (ADM,
  // Celular e kits_cadastrados não vazio; o teste dele é o pricing-filtro-kit.cjs).
  const filtroKitExiste = ref(false)
  const m = modulo(['colunasDoLayout', 'itensLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'mostrarColunaLayout', 'marcarColunasLayout'],
    { ...o, department, isAdmin, filtroKitExiste, colunasOrdenadas }, ['itensLayout', 'colunaLayoutVisivel', 'mostrarColunaLayout', 'marcarColunasLayout'])
  assert.deepEqual(m.itensLayout.value.map((i) => i.rotulo), ['Condição', 'Produto modelo', 'Categoria de venda', 'Condição de venda',
    'Estoque', '7d', '30d', 'Reposição', 'Kit', 'Pendências'])
  // Sem o filtro por kit: "Filtrar" em todos menos Kit; Pendências só Filtrar (sem coluna).
  assert.deepEqual(m.itensLayout.value.filter((i) => !i.filtro).map((i) => i.rotulo), ['Kit'])
  // M-290: com ele, o Kit também tem "Filtrar" (e a caixinha), no mesmo lugar (o fim da tabela, antes de Pendências).
  filtroKitExiste.value = true
  assert.deepEqual(m.itensLayout.value.filter((i) => !i.filtro).map((i) => i.rotulo), [])
  assert.deepEqual(m.itensLayout.value.find((i) => i.chave === 'kit'), { chave: 'kit', rotulo: 'Kit', coluna: true, filtro: 'kit' })
  assert.deepEqual(m.itensLayout.value.map((i) => i.rotulo), ['Condição', 'Produto modelo', 'Categoria de venda', 'Condição de venda',
    'Estoque', '7d', '30d', 'Reposição', 'Kit', 'Pendências'])
  filtroKitExiste.value = false
  assert.deepEqual(m.itensLayout.value.filter((i) => !i.coluna).map((i) => i.rotulo), ['Pendências'])
  // M-289: quem não é administrador não tem a Condição de venda.
  isAdmin.value = false
  assert.deepEqual(m.itensLayout.value.map((i) => i.rotulo), ['Condição', 'Produto modelo', 'Categoria de venda', 'Estoque', '7d',
    '30d', 'Reposição', 'Kit', 'Pendências'])
  isAdmin.value = true
  department.value = 'mala'
  assert.deepEqual(m.itensLayout.value.map((i) => i.rotulo), ['Condição', 'Produto modelo', 'Categoria de venda', 'Condição de venda',
    'Estoque', '7d', '30d', 'Reposição', 'Pendências'])
  department.value = 'celular'
  // Uma caixa por coluna.
  m.mostrarColunaLayout('v7', false)
  assert.deepEqual(Object.entries(o).filter(([, r]) => r.value).map(([k]) => k), ['ocultar7d'])
  m.mostrarColunaLayout('reposicao', false)
  assert.equal(o.ocultarReposicao.value, true)
  assert.equal(o.ocultarEstoque.value, false, 'Estoque não leva mais as outras três junto')
  // Pendências não tem coluna: a caixa não existe e "mostrar" não faz nada.
  assert.equal(m.colunaLayoutVisivel('pendencias'), false)
  m.mostrarColunaLayout('pendencias', true)
  // "Marcar todas · Limpar" do alto: só as colunas.
  m.marcarColunasLayout(false)
  assert.ok(Object.values(o).every((r) => r.value === true), 'Limpar esconde as nove colunas (Kit no Celular; Condição de venda do ADM)')
  m.marcarColunasLayout(true)
  assert.ok(Object.values(o).every((r) => r.value === false), 'Marcar todas mostra as nove')
  // Na Mala o Limpar não mexe no Kit (lembrado para o Celular).
  department.value = 'mala'
  m.marcarColunasLayout(false)
  assert.equal(o.ocultarKits.value, false)
  console.log('pricing-layout-filtros: itens ok')
}

// ---------- 2) colunas fixas: cada uma some sozinha e as da direita encostam
{
  // M-289 (02/12/2026): as três colunas novas escondidas aqui (o teste delas é o pricing-colunas-cadastro.cjs).
  const montar = (oc) => modulo(
    ['LARGURA_PRODUTO', 'LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
      'LARGURA_CONDICAO_VENDA', 'colunasDoLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'colunasNaGrade', 'colunasFixas'],
    { ...ocultos(), colunasOrdenadas, ocultarModelo: ref(true), ocultarCategoriaVenda: ref(true), ocultarCondicaoVenda: ref(true),
      // M-290 (02/12/2026): kitsNaGrade é a lista dos kits à vista (era a quantidade).
      ...Object.fromEntries(Object.entries(oc).map(([k, v]) => [k, ref(v)])), department: ref('celular'), kitsNaGrade: ref([1]),
      isAdmin: ref(true) },
    ['colunasFixas'],
  ).colunasFixas.value.map((c) => `${c.chave}@${c.left}`)
  assert.deepEqual(montar({}), ['produto@0', 'condicao@216', 'estoque@288', 'v7@344', 'v30@400', 'reposicao@456', 'kit1@520'])
  assert.deepEqual(montar({ ocultar7d: true }), ['produto@0', 'condicao@216', 'estoque@288', 'v30@344', 'reposicao@400', 'kit1@464'])
  assert.deepEqual(montar({ ocultarEstoque: true, ocultarReposicao: true }), ['produto@0', 'condicao@216', 'v7@288', 'v30@344', 'kit1@400'])
  assert.deepEqual(montar({ ocultarEstoque: true, ocultar7d: true, ocultar30d: true, ocultarReposicao: true, ocultarCondicao: true }),
    ['produto@0', 'kit1@216'])
  console.log('pricing-layout-filtros: colunas fixas ok')
}

// ---------- 3) chaves novas no navegador; quem tinha precos.ocultarEstoque começa com as 4 desmarcadas
{
  const st = source.statements.find((s) => ts.isExpressionStatement(s) && s.getText(source).startsWith('onMounted(')
    && s.getText(source).includes('CHAVE_OCULTAR_COLUNA_7D'))
  assert.ok(st, 'onMounted que lê as caixas')
  const arrow = js(`const __montar = ${st.expression.arguments[0].getText(source)}`)
  const rodar = (guardado) => {
    const o = ocultos()
    const gravadas = {}
    const ctx = {
      ...o,
      lerPreferencia: (k) => (k in guardado ? guardado[k] : null),
      gravarPreferencia: (k, v) => { gravadas[k] = v },
      watch: (r, fn) => { r.__watch = fn },
      talvezCarregarMegaStatus: () => {},
      colunasOcultasContas: ref([]), lerColunasOcultasContas: () => [],
    }
    const m = modulo(['CHAVE_OCULTAR_KITS', 'CHAVE_OCULTAR_ESTOQUE_ANTIGA', 'CHAVE_OCULTAR_COLUNA_ESTOQUE', 'CHAVE_OCULTAR_COLUNA_7D',
      'CHAVE_OCULTAR_COLUNA_30D', 'CHAVE_OCULTAR_COLUNA_REPOSICAO', 'CHAVE_OCULTAR_CONDICAO', 'CHAVE_OCULTAR_MODELO',
      'CHAVE_OCULTAR_CATEGORIA_VENDA', 'CHAVE_OCULTAR_CONDICAO_VENDA', 'CHAVE_COLUNAS_OCULTAS_CONTAS'],
    ctx, ['__montar'], `let paginaMontada = false\n${arrow}`)
    m.__montar()
    return { o, gravadas }
  }
  const nomes = (o) => Object.entries(o).filter(([, r]) => r.value).map(([k]) => k).sort()
  // Nada guardado: tudo à mostra.
  assert.deepEqual(nomes(rodar({}).o), [])
  // Só a chave antiga ligada: as quatro começam desmarcadas (Condição e Kit não).
  assert.deepEqual(nomes(rodar({ 'precos.ocultarEstoque': '1' }).o), ['ocultar30d', 'ocultar7d', 'ocultarEstoque', 'ocultarReposicao'])
  // Chave nova vence a antiga, coluna a coluna.
  assert.deepEqual(nomes(rodar({ 'precos.ocultarEstoque': '1', 'precos.ocultarColuna7d': '0', 'precos.ocultarColunaEstoque': '0' }).o),
    ['ocultar30d', 'ocultarReposicao'])
  assert.deepEqual(nomes(rodar({ 'precos.ocultarColunaReposicao': '1' }).o), ['ocultarReposicao'])
  // M-289 (02/12/2026): uma chave nova por coluna; a antiga do Estoque não mexe nelas.
  assert.deepEqual(nomes(rodar({ 'precos.ocultarModelo': '1', 'precos.ocultarCategoriaVenda': '1', 'precos.ocultarCondicaoVenda': '1' }).o),
    ['ocultarCategoriaVenda', 'ocultarCondicaoVenda', 'ocultarModelo'])
  assert.deepEqual(nomes(rodar({ 'precos.ocultarCategoriaVenda': '1' }).o), ['ocultarCategoriaVenda'])
  // Grava cada uma na sua chave (a antiga não é mais gravada).
  const { o, gravadas } = rodar({})
  o.ocultar30d.__watch(true)
  o.ocultarEstoque.__watch(false)
  assert.deepEqual(gravadas, { 'precos.ocultarColuna30d': '1', 'precos.ocultarColunaEstoque': '0' })
  o.ocultarModelo.__watch(true)
  o.ocultarCategoriaVenda.__watch(false)
  o.ocultarCondicaoVenda.__watch(true)
  assert.deepEqual(gravadas, { 'precos.ocultarColuna30d': '1', 'precos.ocultarColunaEstoque': '0', 'precos.ocultarModelo': '1',
    'precos.ocultarCategoriaVenda': '0', 'precos.ocultarCondicaoVenda': '1' })
  assert.ok(!/gravarPreferencia\(CHAVE_OCULTAR_ESTOQUE_ANTIGA/.test(setup))
  console.log('pricing-layout-filtros: chaves ok')
}

// ---------- 4) os filtros, com os números do pedido (Celular, 46 linhas, 30/11/2026)
// Estoque: zerado 6, positivo 40. 7d: positivo 39, "—" 7 (15 acima de 10).
// 30d: positivo 43, "—" 3 (14 acima de 50). Reposição: negativa 17, zero 1,
// positiva 28 (13 acima de 100).
const lista = (partes) => partes.flatMap(([n, v]) => Array(n).fill(v))
const ESTOQUE = lista([[6, 0], [30, 25], [10, 3]])
const V7 = lista([[7, 0], [15, 12], [1, 10], [23, 4]])
const V30 = lista([[3, 0], [14, 60], [1, 50], [28, 20]])
const REPO = lista([[17, -3], [1, 0], [13, 150], [1, 100], [14, 40]])
assert.deepEqual([ESTOQUE, V7, V30, REPO].map((l) => l.length), [46, 46, 46, 46])
const PRODS = ESTOQUE.map((_, i) => ({ id: `p${String(i).padStart(2, '0')}`, name: `linha ${String(i).padStart(2, '0')}`, sku: `dg${i}`, condicao_nomes: i < 35 ? ['Novo'] : ['Avulso'] }))
const mapa = (valores) => Object.fromEntries(PRODS.map((p, i) => [p.id, valores[i]]))

// `estados`: o mesmo para os três mapas ('ok', 'carregando', 'erro') ou um por
// mapa ({ v7: 'erro' }). `tipoReposicao`: o estado da Reposição de todas as
// linhas ('carregando', 'erro'); sem ele, as linhas com número são 'ok' e as
// sem número, conjunto. `extras`/`expor`: declarações a mais da página.
function montarFiltros({ reposicao = REPO, cartoes = new Map(), contas = [], estados = 'ok', tipoReposicao = null, extras = [], expor = [] } = {}) {
  const est = typeof estados === 'string' ? { estoque: estados, v7: estados, v30: estados } : { estoque: 'ok', v7: 'ok', v30: 'ok', ...estados }
  const perguntas = []
  const enviados = []
  const ctx = {
    grid: ref({ products: PRODS, condicoes_cadastradas: ['Avulso', 'Novo', 'Salvado'] }),
    produtosDaBusca: ref(PRODS),
    estoqueEstado: ref(est.estoque), vendas7Estado: ref(est.v7), vendasEstado: ref(est.v30),
    reposicoes: ref(new Map(PRODS.map((p, i) => [p.id,
      tipoReposicao ? { tipo: tipoReposicao } : reposicao[i] == null ? { tipo: 'conjunto' } : { tipo: 'ok', valor: reposicao[i], titulo: '' }]))),
    // O mapa de vendas não traz quem não vendeu ("—" na tela): conta como zero.
    stockMap: ref(mapa(ESTOQUE)),
    salesMap7d: ref(Object.fromEntries(Object.entries(mapa(V7)).filter(([, v]) => v))),
    salesMap30d: ref(Object.fromEntries(Object.entries(mapa(V30)).filter(([, v]) => v))),
    reposicaoDe: (id) => mapa(reposicao)[id],
    cartoes: ref(cartoes), gridAccounts: ref(contas),
    // O envio em lote (Atualizar anúncio): toda célula com preço; o confirm()
    // e o envio de mentira guardam a pergunta e as células.
    cellOf: () => ({ price: '100.00', source: 'computed' }),
    separarBloqueadas: (items) => ({ items, bloqueadas: 0 }),
    confirm: (msg) => { perguntas.push(msg); return true },
    pushItemsBatch: async (items) => { enviados.push(...items.map((x) => `${x.pricing_product_id}::${x.pricing_account_id}`)) },
    // M-289 (02/12/2026): Produto modelo, Categoria de venda e Condição de venda (sem filtro aqui).
    isAdmin: ref(true),
  }
  const m = modulo(
    ['SEM_CONDICAO', 'EM_BRANCO', 'OPCAO_EM_BRANCO', 'filtrosLinhas', 'filtrosMaiorQue', 'filtroLayoutAberto', 'OPCAO_MAIOR_QUE',
      'OPCOES_ESTOQUE', 'OPCOES_VENDAS', 'OPCOES_PENDENCIAS', 'opcoesFiltroCondicao', 'ordenarNomes', 'opcoesFiltroModelo',
      'opcoesFiltroCategoriaVenda', 'LIMITE_BUSCA_MODELO', 'buscaFiltroModelo', 'ESPERA_PISO_CONDICAO_VENDA', 'textoPisoCondicaoVenda',
      'pisoCondicaoVendaAplicado', 'timerPisoCondicaoVenda', 'numeroPisoCondicaoVenda', 'pisoCondicaoVendaFiltro',
      'opcoesDoFiltro', 'desmarcadasDoFiltro', 'opcaoFiltroMarcada', 'marcarOpcaoFiltro',
      'marcarTodasDoFiltro', 'filtroLinhaLigado', 'FILTROS_LINHA', 'filtroLayoutLigado', 'alternarFiltroLayoutAberto',
      'zerarFiltrosLinhas', 'textoMaiorQue', 'definirMaiorQue', 'numeroMaiorQue', 'valorDaLinha', 'passaFiltroNumero', 'temPendencia',
      'chavesCondicaoDaLinha', 'chavesModeloDaLinha', 'chavesCategoriaVendaDaLinha', 'passaFiltroDeNomes', 'passaFiltroCondicaoVenda',
      'passaFiltrosLayout', ...['produtosDaBuscaOrdenados'].filter(temDeclaracao), 'filteredGridProducts',
      ...extras],
    ctx,
    ['opcoesDoFiltro', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'filtroLayoutLigado', 'definirMaiorQue',
      'textoMaiorQue', 'zerarFiltrosLinhas', 'filteredGridProducts', 'filtroLayoutAberto', 'alternarFiltroLayoutAberto', 'ctx', ...expor],
    'const ctx = { produtosDaBusca, cartoes, gridAccounts, estoqueEstado, vendas7Estado, vendasEstado }',
  )
  return { ...m, perguntas, enviados }
}
// Só as opções dadas marcadas no item.
const so = (f, item, ...marcadas) => {
  f.marcarTodasDoFiltro(item, false)
  for (const v of marcadas) f.marcarOpcaoFiltro(item, v, true)
}
const n = (f) => f.filteredGridProducts.value.length
{
  const f = montarFiltros()
  // As opções de cada item, na ordem do pedido.
  assert.deepEqual(f.opcoesDoFiltro('estoque').map((o) => o.label), ['Negativo', 'Positivo', 'Zerado', 'Maior que'])
  assert.deepEqual(f.opcoesDoFiltro('reposicao').map((o) => o.label), ['Negativo', 'Positivo', 'Zerado', 'Maior que'])
  assert.deepEqual(f.opcoesDoFiltro('v7').map((o) => o.label), ['Positivo', 'Zerado', 'Maior que'])
  assert.deepEqual(f.opcoesDoFiltro('v30').map((o) => o.label), ['Positivo', 'Zerado', 'Maior que'])
  assert.deepEqual(f.opcoesDoFiltro('pendencias').map((o) => o.label), ['Com pendência', 'Sem pendência'])
  // Todas marcadas = sem filtro.
  assert.equal(n(f), 46)
  assert.equal(f.filtroLayoutLigado.value, false)

  so(f, 'estoque', 'zerado'); assert.equal(n(f), 6)
  so(f, 'estoque', 'positivo'); assert.equal(n(f), 40)
  so(f, 'estoque', 'negativo'); assert.equal(n(f), 0)
  assert.equal(f.filtroLinhaLigado('estoque'), true)
  assert.equal(f.filtroLayoutLigado.value, true)
  f.marcarTodasDoFiltro('estoque', true)
  assert.equal(f.filtroLinhaLigado('estoque'), false)

  so(f, 'v7', 'positivo'); assert.equal(n(f), 39)
  so(f, 'v7', 'zerado'); assert.equal(n(f), 7, '"—" conta como zero')
  so(f, 'v7', 'maior'); f.definirMaiorQue('v7', '10'); assert.equal(n(f), 15, '"Maior que 10" não inclui o 10')
  f.marcarTodasDoFiltro('v7', true)

  so(f, 'v30', 'positivo'); assert.equal(n(f), 43)
  so(f, 'v30', 'zerado'); assert.equal(n(f), 3)
  so(f, 'v30', 'maior'); f.definirMaiorQue('v30', '50'); assert.equal(n(f), 14)
  // Campo vazio = 0: "Maior que" sozinho = os positivos.
  f.definirMaiorQue('v30', ''); assert.equal(n(f), 43)
  f.definirMaiorQue('v30', '  '); assert.equal(n(f), 43)
  // As opções do mesmo item somam (ou): zerado OU maior que 50.
  f.definirMaiorQue('v30', '50'); f.marcarOpcaoFiltro('v30', 'zerado', true); assert.equal(n(f), 17)
  f.marcarTodasDoFiltro('v30', true)

  so(f, 'reposicao', 'negativo'); assert.equal(n(f), 17)
  so(f, 'reposicao', 'zerado'); assert.equal(n(f), 1)
  so(f, 'reposicao', 'positivo'); assert.equal(n(f), 28)
  so(f, 'reposicao', 'maior'); f.definirMaiorQue('reposicao', '100'); assert.equal(n(f), 13)
  f.definirMaiorQue('reposicao', '99,5'); assert.equal(n(f), 14, 'vírgula decimal')
  f.marcarTodasDoFiltro('reposicao', true)

  // Itens diferentes juntam (e): Estoque positivo E 7d zerado.
  so(f, 'estoque', 'positivo'); so(f, 'v7', 'zerado')
  assert.equal(n(f), f.filteredGridProducts.value.filter((p) => ESTOQUE[Number(p.id.slice(1))] > 0 && V7[Number(p.id.slice(1))] === 0).length)
  assert.equal(n(f), 1)
  // E com a busca.
  f.ctx.produtosDaBusca.value = PRODS.slice(0, 7)
  assert.equal(n(f), 1)
  f.ctx.produtosDaBusca.value = PRODS.slice(0, 6)
  assert.equal(n(f), 0)
  f.ctx.produtosDaBusca.value = PRODS.slice(10)
  assert.equal(n(f), 0)
  f.ctx.produtosDaBusca.value = PRODS
  // Nenhuma marcada = nenhuma linha.
  f.marcarTodasDoFiltro('estoque', false)
  assert.equal(n(f), 0)
  // Zerar (troca de departamento): tudo marcado e o número do "Maior que" some.
  f.definirMaiorQue('v7', '10')
  f.zerarFiltrosLinhas()
  assert.equal(n(f), 46)
  assert.equal(f.textoMaiorQue('v7'), '')
  console.log('pricing-layout-filtros: números ok')
}
// Reposição "—" (null: conjunto, sem prazo) não aparece com o filtro ligado; sem filtro aparece.
{
  const repo = REPO.map((v, i) => (i < 4 ? null : v))
  const f = montarFiltros({ reposicao: repo })
  assert.equal(n(f), 46)
  so(f, 'reposicao', 'negativo', 'positivo', 'zerado')
  assert.equal(n(f), 42, 'as 4 linhas "—" saem')
  // Estoque/vendas que não carregaram: sem número, a linha não passa no filtro ligado.
  const g = montarFiltros({ estados: 'carregando' })
  so(g, 'estoque', 'zerado', 'positivo', 'negativo')
  assert.equal(n(g), 0)
  g.marcarTodasDoFiltro('estoque', true)
  assert.equal(n(g), 46)
  console.log('pricing-layout-filtros: "—" ok')
}
// Pendências: pelo menos um cartão vermelho nas contas da TELA (gridAccounts).
{
  // kia (Amazon): cartão em 32 linhas; fiore e victor mei (Shopee): nenhum;
  // "loja x": conta sem integração = cartão em TODAS as linhas.
  const contas = ['kia', 'fiore', 'victor mei', 'loja x'].map((id) => ({ id }))
  const cartoes = new Map()
  PRODS.forEach((p, i) => {
    if (i < 32) cartoes.set(`${p.id}::kia`, 'Anúncio pausado')
    cartoes.set(`${p.id}::loja x`, 'Conta sem integração')
  })
  const f = montarFiltros({ cartoes, contas })
  so(f, 'pendencias', 'com')
  assert.equal(n(f), 46, 'todas as contas na tela: 46 de 46')
  f.ctx.gridAccounts.value = [contas[0]]
  assert.equal(n(f), 32, 'só kia')
  f.ctx.gridAccounts.value = [contas[1], contas[2]]
  assert.equal(n(f), 0, 'só fiore e victor mei')
  so(f, 'pendencias', 'sem')
  assert.equal(n(f), 46)
  f.ctx.gridAccounts.value = [contas[0]]
  assert.equal(n(f), 14)
  so(f, 'pendencias')
  assert.equal(n(f), 0, 'nenhuma marcada = nenhuma linha')
  f.marcarTodasDoFiltro('pendencias', true)
  assert.equal(n(f), 46)
  // Grade ainda sem cartões (conferência carregando): ninguém tem pendência.
  const vazio = montarFiltros({ cartoes: new Map(), contas })
  so(vazio, 'pendencias', 'com')
  assert.equal(n(vazio), 0)
  console.log('pricing-layout-filtros: pendências ok')
}

// Revisão (30/11/2026): o "Atualizar anúncio" (envio em lote) NÃO segue os
// filtros do Layout — M-196 e M-197: "NÃO MEXER: o envio em lote". Manda as
// linhas da BUSCA, na ordem da tela (nome A–Z), como antes; a pergunta
// (confirm) é a de sempre. Os filtros valem para a tela, o Excel e as setas.
;(async () => {
  const contas = [{ id: 'kia' }, { id: 'fiore' }]
  const f = montarFiltros({ contas, extras: ['enviarPrecoDasContas'], expor: ['enviarPrecoDasContas'] })
  const todas = PRODS.flatMap((p) => contas.map((a) => `${p.id}::${a.id}`))
  // A busca chega fora de ordem: o lote anda pela ordem da tela (nome A–Z).
  f.ctx.produtosDaBusca.value = PRODS.slice().reverse()
  assert.equal(await f.enviarPrecoDasContas(['kia', 'fiore']), true)
  assert.deepEqual(f.enviados, todas, 'sem filtro: as 46 linhas × 2 contas, na ordem da tela')
  assert.deepEqual(f.perguntas, ['Enviar o preço de 92 célula(s) para 2 contas?'])
  // Estoque › só Positivo: a tela mostra 40 linhas, o lote continua com as 46.
  so(f, 'estoque', 'positivo')
  assert.equal(n(f), 40)
  f.enviados.length = 0; f.perguntas.length = 0
  await f.enviarPrecoDasContas(['kia', 'fiore'])
  assert.deepEqual(f.enviados, todas, 'o filtro do Layout não tira linha do lote')
  assert.deepEqual(f.perguntas, ['Enviar o preço de 92 célula(s) para 2 contas?'], 'a pergunta de sempre')
  // Pendências › Com pendência sem cartão nenhum: a tela fica vazia, o lote não.
  so(f, 'pendencias', 'com')
  assert.equal(n(f), 0)
  f.enviados.length = 0
  await f.enviarPrecoDasContas(['kia'])
  assert.equal(f.enviados.length, 46)
  // Filtro de 7d com as vendas ainda carregando: nenhuma linha na tela; o lote manda todas.
  const g = montarFiltros({ contas, estados: { v7: 'carregando' }, extras: ['enviarPrecoDasContas'], expor: ['enviarPrecoDasContas'] })
  so(g, 'v7', 'positivo', 'zerado')
  assert.equal(n(g), 0)
  await g.enviarPrecoDasContas(['kia', 'fiore'])
  assert.deepEqual(g.enviados, todas)
  // A busca continua valendo (como sempre).
  const h = montarFiltros({ contas, extras: ['enviarPrecoDasContas'], expor: ['enviarPrecoDasContas'] })
  h.ctx.produtosDaBusca.value = PRODS.slice(0, 7)
  so(h, 'estoque', 'positivo')
  await h.enviarPrecoDasContas(['kia'])
  assert.deepEqual(h.enviados, PRODS.slice(0, 7).map((p) => `${p.id}::kia`))
  console.log('pricing-layout-filtros: Atualizar anúncio sem os filtros do Layout ok')
})().catch((e) => { console.error(e); process.exit(1) })

// Revisão (30/11/2026): filtro ligado num número que não carregou ou ainda
// carrega — a linha não passa (não se sabe o número; o "—" de vendas que
// falharam não é zero) e a tabela vazia diz por quê.
{
  const aviso = (opts) => {
    const f = montarFiltros({ ...opts, extras: ['NOMES_FILTRO_NUMERO', 'estadoDoNumero', 'avisoFiltroSemNumero'], expor: ['avisoFiltroSemNumero'] })
    return f
  }
  // 7d com erro: só "Zerado" marcado — todas mostram "—", mas nenhuma passa; o aviso diz que 7d não carregou.
  const f = aviso({ estados: { v7: 'erro' } })
  assert.equal(f.avisoFiltroSemNumero.value, '', 'sem filtro ligado: nada a dizer')
  so(f, 'v7', 'zerado')
  assert.equal(n(f), 0)
  assert.equal(f.avisoFiltroSemNumero.value, '7d não carregou — recarregue a tabela.')
  // Filtro ligado em mapa que carregou: sem aviso (a tabela vazia é dos filtros mesmo).
  f.marcarTodasDoFiltro('v7', true)
  so(f, 'estoque', 'negativo')
  assert.equal(n(f), 0)
  assert.equal(f.avisoFiltroSemNumero.value, '')
  // Dois com erro (ordem do Layout: 7d, 30d, Estoque, Reposição).
  const g = aviso({ estados: 'erro', tipoReposicao: 'erro' })
  so(g, 'estoque', 'positivo'); so(g, 'v30', 'positivo')
  assert.equal(g.avisoFiltroSemNumero.value, '30d e Estoque não carregaram — recarregue a tabela.')
  so(g, 'reposicao', 'negativo'); so(g, 'v7', 'positivo')
  assert.equal(g.avisoFiltroSemNumero.value, '7d, 30d, Estoque e Reposição não carregaram — recarregue a tabela.')
  // Carregando: diz que ainda está carregando.
  const h = aviso({ estados: { estoque: 'carregando' } })
  so(h, 'estoque', 'positivo')
  assert.equal(h.avisoFiltroSemNumero.value, 'Estoque ainda carregando…')
  // Reposição "—" de conjunto ou sem prazo não é erro: sem aviso (o pedido tira essas linhas).
  const r = aviso({ reposicao: REPO.map(() => null) })
  so(r, 'reposicao', 'negativo', 'positivo', 'zerado')
  assert.equal(n(r), 0)
  assert.equal(r.avisoFiltroSemNumero.value, '')
  const rc = aviso({ tipoReposicao: 'carregando' })
  so(rc, 'reposicao', 'positivo')
  assert.equal(rc.avisoFiltroSemNumero.value, 'Reposição ainda carregando…')
  console.log('pricing-layout-filtros: aviso de número que não carregou ok')
}
// Vale com a coluna escondida: os filtros não olham ocultar*.
for (const nome of ['passaFiltrosLayout', 'passaFiltroNumero', 'valorDaLinha', 'temPendencia', 'filteredGridProducts',
  'passaFiltroDeNomes', 'passaFiltroCondicaoVenda', 'pisoCondicaoVendaFiltro', 'chavesModeloDaLinha', 'chavesCategoriaVendaDaLinha']) {
  assert.doesNotMatch(declaracao(nome), /ocultar/, `${nome} não depende da coluna à mostra`)
}

// ---------- 5) só na tela: não ficam lembrados; a troca de departamento zera
assert.doesNotMatch(setup, /(gravarPreferencia|localStorage)[^\n]*(filtrosLinhas|filtrosMaiorQue)/)
assert.match(setup.slice(setup.indexOf('watch(department, async')), /zerarFiltrosLinhas\(\)/)
// Excel: as linhas da tela (filteredGridProducts) e as colunas todas (cabeçalho fixo).
{
  const excel = declaracao('handleExportExcel')
  assert.match(excel, /const prods = filteredGridProducts\.value/)
  // M-289 (02/12/2026): "Descrição"; Produto modelo, Categoria de venda e (ADM) Condição de venda depois de "Condição".
  assert.match(excel, /const headers = \['SKU', 'Descrição', 'Condição', 'Produto modelo', 'Categoria de venda'\];?\s*if \(admin\)\s*headers\.push\('Condição de venda'\);?\s*headers\.push\('Estoque', '7d', '30d', 'Reposição',/)
  assert.doesNotMatch(excel, /ocultar/, 'as colunas do Excel não seguem o Layout')
}
// Sem linhas pelos filtros: "Nenhuma linha com estes filtros."
assert.match(tpl, /produtosDaBusca\.length && filtroLayoutLigado\s*\?\s*'Nenhuma linha com estes filtros\.' \+ \(avisoFiltroSemNumero \? ' ' \+ avisoFiltroSemNumero : ''\)/)
// O "Atualizar anúncio" anda pelas linhas da busca (produtosDaBuscaOrdenados), não pelas da tela.
assert.match(declaracao('enviarPrecoDasContas'), /for \(const p of produtosDaBuscaOrdenados\.value\)/)
assert.doesNotMatch(declaracao('enviarPrecoDasContas'), /filteredGridProducts/)
console.log('pricing-layout-filtros: tela ok')

// ---------- 6) template do menu Layout e das colunas
{
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
  const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
  const iMenu = tabela.indexOf('data-menu-layout')
  const menu = tabela.slice(iMenu, tabela.indexOf('</PopoverContent>', iMenu))
  assert.match(tabela.slice(tabela.lastIndexOf('<PopoverContent', iMenu), iMenu + 200), /class="z-\[70\] w-64 /, 'menu de 256px')
  // No alto, "Marcar todas · Limpar" das colunas; depois os itens.
  assert.ok(menu.indexOf('marcarColunasLayout(true)') < menu.indexOf('v-for="item in itensLayout"'))
  assert.match(menu, /data-acao="layout-marcar-todas" @click="marcarColunasLayout\(true\)">Marcar todas<[\s\S]*?data-acao="layout-limpar" @click="marcarColunasLayout\(false\)">Limpar</)
  // Opções 12px em linhas de 24px; caixinha azul de 16px.
  assert.match(menu, /class="flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted\/50" :data-layout-item="item\.chave"/)
  assert.ok((menu.match(/class="size-4 shrink-0 accent-primary"/g) || []).length >= 2)
  // Pendências: sem caixa de coluna (o nome alinhado por um espaço do tamanho da caixa).
  assert.match(menu, /<label v-if="item\.coluna"[\s\S]*?<span v-else class="flex min-w-0 flex-1 items-center gap-2">\s*<span class="size-4 shrink-0" aria-hidden="true" \/>/)
  // A caixa do filtro: cinza-clara (rgb(249,250,251) = gray-50), borda 0,75px, raio 4px; Marcar todas · Limpar e as caixas.
  assert.match(menu, /v-if="item\.filtro && filtroLayoutAberto === item\.filtro"\s*class="mx-1 mb-1 rounded border-\[0\.75px\] bg-gray-50 /)
  // "Maior que" com o campo de número de 64px.
  assert.match(menu, /v-if="o\.value === OPCAO_MAIOR_QUE"\s*type="number"[\s\S]*?class="h-5 w-16 /)
  assert.match(menu, /@input="definirMaiorQue\(item\.filtro, /)
  // As 4 colunas: um th e um td cada, no laço das colunas à vista (M-476: colunasNaGrade; antes um v-if="!ocultar…" cada).
  assert.equal((tabela.match(/<template v-for="col in colunasNaGrade" :key="col\.chave">/g) || []).length, 2)
  for (const chave of ['estoque', 'v7', 'v30', 'reposicao']) {
    const re = new RegExp(`v-else-if="col\\.chave === '${chave}'"[\\s\\S]{0,400}?estiloFixa\\('${chave}'\\)`, 'g')
    assert.equal((tabela.match(re) || []).length, 2, `${chave}: th e td no laço`)
  }
  assert.doesNotMatch(tabela, /ocultar(Estoque|7d|30d|Reposicao)/, 'a caixa Estoque não esconde mais as quatro')
  console.log('pricing-layout-filtros: template ok')
}

// ---------- 7) o SFC inteiro compila
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['marcarColunasLayout', 'textoMaiorQue', 'definirMaiorQue', 'OPCAO_MAIOR_QUE', 'colunasNaGrade', 'ocultar7d', 'ocultar30d', 'ocultarReposicao',
    'avisoFiltroSemNumero']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
}
console.log('pricing-layout-filtros: ok')
