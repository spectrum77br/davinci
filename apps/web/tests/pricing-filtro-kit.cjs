// Run from apps/web: node tests/pricing-filtro-kit.cjs
// Tabela de Preços — M-290 (02/12/2026): Layout › Kit ganha "Filtrar" com os
// kits de Cadastros › Produtos composição (kits_cadastrados, no /grid, M-288) e
// deixa só as contas dos kits marcados — só administrador, só Celular. Executa
// as funções e computeds reais da página (sem API nem DOM) com o exemplo do
// pedido (Celular, 43 colunas de conta, 46 linhas), confere o template e
// compila o SFC inteiro.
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
const indiceDe = (nome) => source.statements.findIndex((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
  || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
const declaracao = (nome) => {
  const i = indiceDe(nome)
  assert.ok(i >= 0, `${nome} existe na página`)
  return js(source.statements[i].getText(source))
}
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })
// As declarações vão na ordem da página (as constantes que usam outras vêm depois delas).
function modulo(nomes, ctx, expor) {
  const ordem = [...new Set(nomes)].sort((a, b) => indiceDe(a) - indiceDe(b))
  const chaves = ['ref', 'computed', ...Object.keys(ctx)]
  const corpo = ordem.map(declaracao).join('\n')
  return new Function(...chaves, `${corpo}\nreturn { ${expor.join(', ')} }`)(ref, computed, ...Object.values(ctx))
}

// M-476 (04/12/2026): as colunas do menu Layout na ordem de fábrica (a ordem mudada: pricing-ordem-colunas.cjs).
const { COLUNAS_LAYOUT } = modulo(['LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
  'LARGURA_CONDICAO_VENDA', 'COLUNAS_LAYOUT'], {}, ['COLUNAS_LAYOUT'])
const colunasOrdenadas = ref(COLUNAS_LAYOUT)

// ---------- o exemplo do pedido (Celular, 02/12/2026): 43 colunas de conta
// Kit 1 ao Kit 8: 20, 5, 3, 2, 1, 3, 7 e 2 (catálogo: atlas no 1, fiore no 7).
let seq = 0
const conta = (platform, name, kit, extra = {}) => ({
  id: `c${String(++seq).padStart(2, '0')}`, platform, name, kit_number: kit, canal: 'kit', listing_type: null,
  conta_base_id: null, equipes: [], department: 'celular', ...extra,
})
const ml = (name, kit, tipo) => conta('mercadolivre', name, kit, { listing_type: tipo })
const KIT1 = [
  conta('amazon', 'atlas', 1), conta('amazon', 'kia', 1), conta('amazon', 'nexus', 1),
  conta('magalu', 'vita', 1), conta('magalu', 'atlas', 1),
  ml('atlas', 1, 'classico'), ml('atlas', 1, 'premium'), ml('aguiar', 1, 'classico'), ml('aguiar', 1, 'premium'),
  conta('shopee', 'atlas', 1), conta('shopee', 'kia', 1), conta('shopee', 'nexus', 1), conta('shopee', 'jade', 1),
  conta('shein', 'atlas', 1), conta('temu', 'barbosa', 1), conta('temu', 'eron', 1), conta('aliexpress', 'atlas', 1),
  conta('tiktok', 'atlas', 1), conta('tiktok', 'kia', 1),
]
const mlAtlas = KIT1[5]
// Catálogo da atlas: o kit é o da conta base (ML atlas, kit 1); o próprio (6) não vale.
const catAtlas = conta('mercadolivre', 'atlas catálogo', 6, { canal: 'catalogo', conta_base_id: mlAtlas.id, listing_type: 'classico' })
const KIT2 = [conta('shopee', 'fiore', 2), conta('shopee', 'victor mei', 2), conta('shopee', 'vita', 2), conta('temu', 'jlas', 2),
  conta('tiktok', 'injox', 2)]
const KIT3 = [conta('shopee', 'aguiar', 3), conta('shopee', 'mini', 3), conta('tiktok', 'barbosa', 3)]
const KIT4 = [ml('vita', 4, 'classico'), ml('vita', 4, 'premium')]
const KIT5 = [ml('mini', 5, 'classico')]
const KIT6 = [conta('amazon', 'vortan', 6), conta('shopee', 'vortan', 6), conta('magalu', 'vortan', 6)]
const KIT7 = [ml('fiore', 7, 'classico'), ml('fiore', 7, 'premium'), conta('amazon', 'fiore', 7), conta('shopee', 'charlot', 7),
  conta('temu', 'atv', 7), conta('tiktok', 'fiore', 7)]
// Catálogo da fiore: sem kit próprio; vale o da base (ML fiore, kit 7).
const catFiore = conta('mercadolivre', 'fiore catálogo', null, { canal: 'catalogo', conta_base_id: KIT7[0].id, listing_type: 'classico' })
const KIT8 = [conta('amazon', 'eron', 8), conta('tiktok', 'eron', 8)]
const CONTAS = [...KIT1, catAtlas, ...KIT2, ...KIT3, ...KIT4, ...KIT5, ...KIT6, ...KIT7, catFiore, ...KIT8]
assert.equal(CONTAS.length, 43)
const KITS_DO_EXEMPLO = ['Kit 1', 'Kit 2', 'Kit 3', 'Kit 4', 'Kit 5', 'Kit 6', 'Kit 7', 'Kit 8']
// 46 linhas, cada uma com os 8 custos.
const PRODS = Array.from({ length: 46 }, (_, i) => ({
  id: `p${String(i).padStart(2, '0')}`, sku: `dg${i}`, name: `linha ${String(i).padStart(2, '0')}`, condicao_nomes: ['Novo'],
  ...Object.fromEntries(Array.from({ length: 8 }, (_, k) => [`cost_kit${k + 1}`, String(100 * (k + 1))])),
}))

const NOMES = [
  // contas, ordem e grupos (Plataforma, Contas e Equipes)
  'PLATFORMS', 'platformLabel', 'ehCatalogo', 'contasPorId', 'contaBase', 'contaParametros', 'nomeColuna', 'tipoDe', 'rotuloTipo',
  'ordemTipo', 'compararContasKit', 'gridAccountsOrdenadas', 'chavePlataforma', 'rotuloPlataforma', 'chaveConta',
  'equipesPorConta', 'chavesEquipeDaColuna', 'gridEquipeOptions', 'gridAccounts', 'gridPlatformOptions',
  'gridContaOptions', 'alternarFiltro', 'marcarEquipes', 'grupoDaConta', 'agruparContas', 'accountGroups',
  // M-528 (06/12/2026): as contas da tela (com os grupos do Layout; aqui nenhum escondido) e as do Excel
  'POSICAO_FORA', 'contasNaOrdemDoLayout', 'contasNaTela', 'gruposNaTela', 'contasPorGrupo',
  // filtros do Layout (os de linha e o do Kit)
  'SEM_CONDICAO', 'EM_BRANCO', 'OPCAO_EM_BRANCO', 'filtrosLinhas', 'filtrosMaiorQue', 'filtroLayoutAberto', 'OPCAO_MAIOR_QUE',
  'OPCOES_ESTOQUE', 'OPCOES_VENDAS', 'OPCOES_PENDENCIAS', 'opcoesFiltroCondicao', 'ordenarNomes', 'opcoesFiltroModelo',
  // M-547 (06/12/2026): o filtro da Cor (sem nada ligado aqui)
  'SEM_COR', 'opcoesFiltroCor', 'linhaTemCodigoSemCor', 'chavesCorDaLinha', 'textoCor',
  'opcoesFiltroCategoriaVenda', 'LIMITE_BUSCA_MODELO', 'buscaFiltroModelo', 'temBuscaFiltroModelo', 'semAcento', 'opcoesNaCaixa',
  'ESPERA_PISO_CONDICAO_VENDA', 'textoPisoCondicaoVenda', 'pisoCondicaoVendaAplicado', 'timerPisoCondicaoVenda',
  'numeroPisoCondicaoVenda', 'pisoCondicaoVendaFiltro', 'opcoesDoFiltro', 'desmarcadasDoFiltro', 'opcaoFiltroMarcada',
  'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'FILTROS_LINHA', 'filtroLayoutLigado', 'alternarFiltroLayoutAberto',
  'opcoesFiltroKit', 'filtroKitExiste', 'numeroDoKit', 'kitsMarcadosFiltro', 'kitDaColuna', 'contaNoFiltroKit', 'zerarFiltrosLinhas',
  'textoMaiorQue', 'definirMaiorQue', 'numeroMaiorQue', 'valorDaLinha', 'passaFiltroNumero', 'temPendencia', 'chavesCondicaoDaLinha',
  'chavesModeloDaLinha', 'chavesCategoriaVendaDaLinha', 'passaFiltroDeNomes', 'passaFiltroCondicaoVenda', 'passaFiltrosLayout',
  'produtosDaBuscaOrdenados', 'filteredGridProducts',
  // M-528: os filtros por valor (Código, as do cadastro, cada kit, custo e grupos de contas)
  'CAMPO_DO_CADASTRO', 'ehColunaCadastro', 'ehFiltroPorValor', 'filtrosDaCaixa', 'codigosDaLinha', 'numeroBr', 'campoDoCadastro',
  'textoDoCadastro', 'textoCatalogo', 'chavesPorValor', 'numeroDoValor', 'ordenarValores', 'opcoesPorValorCalculadas', 'opcoesPorValor',
  'filtrosPorValorLigados', 'buscaFiltroValor', 'temBuscaFiltroValor',
  // menu Layout e colunas fixas (custos de kit)
  'LARGURA_PRODUTO', 'larguraDescricao', 'LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO',
  'LARGURA_CATEGORIA_VENDA', 'LARGURA_CONDICAO_VENDA', 'ehColunaKit', 'numeroDaColunaKit', 'colunasDoLayout', 'itensLayout',
  'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'mostrarColunaLayout', 'marcarColunasLayout', 'kitsNaGrade', 'colunasNaGrade',
  'ESPACO_GRUPO', 'colunasComEspaco', 'colunasFixas', 'colunaFixaPorChave', 'COLUNAS_LARGURA_EXATA', 'estiloFixa',
  // Atualizar ▾ (não mexe: segue as contas da tela) e Excel (leva todas as contas)
  'contasMarcadasAtualizar', 'contasDoAtualizar', 'motivoAtualizarBloqueado', 'enviarPrecoDasContas', 'executarAtualizar',
  'textoCondicao', 'textoModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'textoCatalogo', 'textoExcelDaColuna', 'handleExportExcel',
]
// M-528 (06/12/2026): Código e as colunas do cadastro escondidas aqui (o teste delas é o pricing-colunas-m528.cjs).
// M-547 (06/12/2026): a Cor também (o teste dela é o pricing-cor.cjs).
const NOVAS_M528 = ['codigo', 'comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia', 'centroCusto', 'categoria',
  'cor']
const COLUNAS_KIT = ['kit1', 'kit2', 'kit3', 'kit4', 'kit5', 'kit6', 'kit7', 'kit8']
const EXPOR = ['gridAccounts', 'gridPlatformOptions', 'gridContaOptions', 'alternarFiltro', 'marcarEquipes', 'accountGroups',
  'opcoesDoFiltro', 'opcoesNaCaixa', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'filtroLayoutLigado',
  'filtroKitExiste', 'numeroDoKit', 'kitsMarcadosFiltro', 'zerarFiltrosLinhas', 'filteredGridProducts', 'itensLayout',
  'marcarColunasLayout', 'kitsNaGrade', 'colunasFixas', 'contasDoAtualizar', 'motivoAtualizarBloqueado', 'executarAtualizar',
  'handleExportExcel', 'alternarFiltroLayoutAberto', 'filtrosLinhas', 'contasNaTela', 'gruposNaTela']

// `semCampo`: o /grid sem kits_cadastrados (servidor antes da M-288).
function montar({ contas = CONTAS, kits = KITS_DO_EXEMPLO, semCampo = false, admin = true, dept = 'celular', cartoes = new Map(), daAba = [] } = {}) {
  const grid = { accounts: contas, products: PRODS, cells: [{}], condicoes_cadastradas: ['Novo'] }
  if (!semCampo) grid.kits_cadastrados = kits
  const passos = []
  const perguntas = []
  const enviados = []
  let csv = ''
  const ctx = {
    // M-768: as plataformas vêm do cadastro (dublê com as 11 de hoje).
    ...require('./plataformas-vendas-duble.cjs').vendas(),
    grid: ref(grid), accounts: ref(daAba), isAdmin: ref(admin), department: ref(dept),
    // M-930: as equipes do cadastro (GET /api/equipes).
    equipesDoCadastro: ref([1, 2, 3].map((n) => ({ id: 100 + n, numero: n, nome: `Equipe ${n}` }))),
    plataformasDesmarcadas: ref(new Set()), contasDesmarcadas: ref(new Set()), equipesDesmarcadas: ref(new Set()),
    produtosDaBusca: ref(PRODS), cartoes: ref(cartoes),
    estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
    stockMap: ref({}), salesMap7d: ref({}), salesMap30d: ref({}), reposicaoDe: () => null, reposicoes: ref(new Map()),
    ocultarCondicao: ref(false), ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false), ocultarCondicaoVenda: ref(false),
    ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false), ocultarReposicao: ref(false),
    colunasOrdenadas, colunasOcultas: ref(new Set(NOVAS_M528)),
    // M-528: os grupos de contas do Layout na ordem de fábrica (nenhum escondido nem mudado de lugar aqui).
    gruposDoLayout: ref([]), posicaoDoGrupo: ref(new Map()), liveCellLabel: () => '—',
    // Atualizar ▾
    painelAtualizarAberto: ref(true), atualizarPlanilha: ref(false), atualizarConferir: ref(true), atualizarAnuncio: ref(true),
    atualizarModoContas: ref('geral'), atualizarContasMarcadas: ref(new Set()), atualizando: ref(false), atualizandoEtapa: ref(''),
    pushing: ref(false), podeEnviarPreco: ref(true), podeConferir: ref(true), conferenciaIniciando: ref(false),
    conferenciaRodando: ref(false), toast: { warning: () => {} },
    cellOf: () => ({ price: '100.00', source: 'computed' }),
    separarBloqueadas: (items) => ({ items, bloqueadas: 0 }),
    confirm: (msg) => { perguntas.push(msg); return true },
    pushItemsBatch: async (items) => { enviados.push(...items.map((x) => `${x.pricing_product_id}::${x.pricing_account_id}`)) },
    conferirAnuncios: async (contasDaConferencia) => { passos.push(['conferir', contasDaConferencia]) },
    loadGrid: async () => { passos.push(['planilha']) },
    // Excel: o CSV fica guardado (sem baixar nada).
    Blob: class { constructor(partes) { csv = partes.join('') } },
    URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
    document: { createElement: () => ({ click: () => {} }) },
    isoToday: () => '2026-12-02',
  }
  const m = modulo(NOMES, ctx, EXPOR)
  return { ...m, ctx, passos, perguntas, enviados, csv: () => csv }
}
// Só os kits dados marcados no filtro.
const so = (f, ...marcados) => {
  f.marcarTodasDoFiltro('kit', false)
  for (const v of marcados) f.marcarOpcaoFiltro('kit', v, true)
}
const nomes = (f) => f.gridAccounts.value.map((a) => a.name)
const grupos = (f) => f.accountGroups.value.map((g) => `${g.label}: ${g.accounts.map((a) => a.name).join(', ')}`)

// ---------- 1) o filtro existe: ADM, Celular e kits_cadastrados não vazio
{
  const f = montar()
  assert.equal(f.filtroKitExiste.value, true)
  // M-528 (06/12/2026): cada custo de kit é uma coluna do Layout ("kit 1"…"kit 8"); o filtro das contas
  // virou o item "Kit das contas" (sem caixinha nem alça), antes de Pendências.
  assert.deepEqual(f.itensLayout.value.find((i) => i.chave === 'kitContas'),
    { chave: 'kitContas', rotulo: 'Kit das contas', coluna: false, filtro: 'kit', ordem: null })
  assert.deepEqual(f.itensLayout.value.find((i) => i.chave === 'kit3'), { chave: 'kit3', rotulo: 'kit 3', coluna: true, filtro: 'kit3', ordem: 'kit3' })
  // Na ordem da tabela (M-476, 04/12/2026; antes em A–Z): …, Reposição, os kits e, no fim, Kit das contas e Pendências.
  assert.deepEqual(f.itensLayout.value.map((i) => i.rotulo), ['Código', 'Condição', 'Cor', 'Produto modelo', 'Comprimento real cm',
    'Largura real cm', 'Altura real cm', 'Peso real kg', 'Certificado', 'Modelo do certificado', 'Garantia meses', 'Centro de custo',
    'Categoria', 'Categoria de venda', 'Condição de venda', 'Estoque', '7d', '30d', 'Reposição', 'kit 1', 'kit 2', 'kit 3', 'kit 4',
    'kit 5', 'kit 6', 'kit 7', 'kit 8', 'Catálogo', 'Kit das contas', 'Pendências']) // M-529: + Catálogo
  // Equipe (não ADM): o /grid manda kits_cadastrados [] e nenhum kit_number; mesmo que mandasse, o filtro não existe.
  const equipe = montar({ admin: false, contas: CONTAS.map((a) => ({ ...a, kit_number: null })) })
  assert.equal(equipe.filtroKitExiste.value, false)
  assert.ok(!equipe.itensLayout.value.some((i) => i.chave === 'kitContas'), 'sem o Kit das contas: só as caixinhas dos kits')
  // "Não basta esconder": desmarcadas que sobrassem não ligam nada.
  equipe.filtrosLinhas.value = { kit: new Set(['Kit 1', 'Kit 2']) }
  assert.equal(equipe.filtroLinhaLigado('kit'), false)
  assert.equal(equipe.kitsMarcadosFiltro.value, null)
  assert.equal(equipe.filtroLayoutLigado.value, false)
  assert.equal(equipe.gridAccounts.value.length, 43)
  assert.deepEqual(equipe.kitsNaGrade.value, [1, 2, 3, 4, 5, 6, 7, 8])
  // /grid sem o campo, ou com a lista vazia: o filtro não existe, sem erro.
  for (const opcao of [{ semCampo: true }, { kits: [] }]) {
    const g = montar(opcao)
    assert.equal(g.filtroKitExiste.value, false, JSON.stringify(opcao))
    assert.ok(!g.itensLayout.value.some((i) => i.chave === 'kitContas'))
    g.filtrosLinhas.value = { kit: new Set(['Kit 1']) }
    assert.equal(g.gridAccounts.value.length, 43)
    assert.deepEqual(g.kitsNaGrade.value, [1, 2, 3, 4, 5, 6, 7, 8])
  }
  // Mala e Eletro: sem kits nem o item Kit.
  for (const dept of ['mala', 'eletro']) {
    const g = montar({ dept })
    assert.equal(g.filtroKitExiste.value, false)
    assert.equal(g.itensLayout.value.some((i) => i.chave === 'kitContas' || COLUNAS_KIT.includes(i.chave)), false)
    assert.deepEqual(g.kitsNaGrade.value, [])
  }
  console.log('pricing-filtro-kit: existe só para ADM no Celular com kits cadastrados ok')
}

// ---------- 2) ordem: A–Z com o número na ordem ("Kit 2" antes de "Kit 10"), sem repetir
{
  const f = montar({ kits: ['Kit 10', 'Kit 2', 'kit 3', 'Kit 1', 'Kit 2', 'Acessório'] })
  assert.deepEqual(f.opcoesDoFiltro('kit').map((o) => o.label), ['Acessório', 'Kit 1', 'Kit 2', 'kit 3', 'Kit 10'])
  // Na caixa, todas à vista (sem busca no Kit) e começam marcadas.
  assert.deepEqual(f.opcoesNaCaixa('kit').map((o) => o.value), ['Acessório', 'Kit 1', 'Kit 2', 'kit 3', 'Kit 10'])
  assert.equal(f.filtroLinhaLigado('kit'), false)
  console.log('pricing-filtro-kit: ordem ok')
}

// ---------- 3) todas, uma por vez, duas e nenhuma (o exemplo do pedido)
{
  const f = montar()
  // Todas marcadas = sem filtro: as 43 contas e os 8 custos.
  assert.equal(f.gridAccounts.value.length, 43)
  assert.equal(f.kitsMarcadosFiltro.value, null)
  assert.equal(f.filtroLayoutLigado.value, false)
  // Um kit por vez: 20, 5, 3, 2, 1, 3, 7 e 2 (o catálogo conta no kit da base).
  const porKit = KITS_DO_EXEMPLO.map((k) => { so(f, k); return f.gridAccounts.value.length })
  assert.deepEqual(porKit, [20, 5, 3, 2, 1, 3, 7, 2])
  // Kit 2 + Kit 3 = 8: Shopee kit 2 (fiore, victor mei, vita) e 3 (aguiar, mini), Temu kit 2 (jlas), TikTok kit 2 (injox) e 3 (barbosa).
  so(f, 'Kit 2', 'Kit 3')
  assert.equal(f.gridAccounts.value.length, 8)
  assert.deepEqual(grupos(f), ['Shopee kit 2: fiore, victor mei, vita', 'Shopee kit 3: aguiar, mini', 'Temu kit 2: jlas',
    'TikTok kit 2: injox', 'TikTok kit 3: barbosa'])
  // "Filtro ligado" e o botão Layout cheio.
  assert.equal(f.filtroLinhaLigado('kit'), true)
  assert.equal(f.filtroLayoutLigado.value, true)
  // Sozinho não tira linha: ficam as 46.
  assert.equal(f.filteredGridProducts.value.length, 46)
  // A ordem das colunas não muda (a da tabela, só sem as outras).
  const ordemToda = montar().gridAccounts.value.map((a) => a.id)
  const ids = f.gridAccounts.value.map((a) => a.id)
  assert.deepEqual(ids, ordemToda.filter((id) => ids.includes(id)))
  // Nenhuma marcada = nenhuma conta: fica só a parte fixa, sem erro.
  f.marcarTodasDoFiltro('kit', false)
  assert.deepEqual(f.gridAccounts.value, [])
  assert.deepEqual(f.accountGroups.value, [])
  assert.deepEqual(f.kitsNaGrade.value, [])
  assert.equal(f.filteredGridProducts.value.length, 46)
  assert.equal(f.filtroLayoutLigado.value, true)
  // Marcar todas: volta tudo, sem filtro.
  f.marcarTodasDoFiltro('kit', true)
  assert.equal(f.gridAccounts.value.length, 43)
  assert.equal(f.filtroLinhaLigado('kit'), false)
  console.log('pricing-filtro-kit: todas, uma, duas e nenhuma ok')
}

// ---------- 4) catálogo: o kit da conta base; sem base, o dela
{
  const f = montar()
  so(f, 'Kit 1')
  assert.ok(nomes(f).includes('atlas catálogo'), 'atlas catálogo no Kit 1 (base ML atlas)')
  so(f, 'Kit 6')
  assert.deepEqual(nomes(f).sort(), ['vortan', 'vortan', 'vortan'], 'o kit próprio do catálogo (6) não vale')
  so(f, 'Kit 7')
  assert.ok(nomes(f).includes('fiore catálogo'), 'fiore catálogo no Kit 7 (base ML fiore)')
  assert.deepEqual(grupos(f).filter((g) => g.startsWith('ML Catálogo')), ['ML Catálogo: fiore catálogo'])
  // Catálogo sem base (ou com a base fora da lista): vale o kit dele.
  const semBase = conta('mercadolivre', 'solto catálogo', 2, { canal: 'catalogo', conta_base_id: null })
  const baseSumida = conta('mercadolivre', 'perdido catálogo', 3, { canal: 'catalogo', conta_base_id: 'nao-existe' })
  const g = montar({ contas: [...CONTAS, semBase, baseSumida] })
  so(g, 'Kit 2')
  assert.ok(nomes(g).includes('solto catálogo'))
  assert.ok(!nomes(g).includes('perdido catálogo'))
  so(g, 'Kit 3')
  assert.ok(nomes(g).includes('perdido catálogo'))
  // A base que só a aba Contas conhece (fora do /grid) também vale.
  const baseNaAba = ml('lote', 5, 'classico')
  const catLote = conta('mercadolivre', 'lote catálogo', 1, { canal: 'catalogo', conta_base_id: baseNaAba.id })
  const h = montar({ contas: [...CONTAS, catLote], daAba: [baseNaAba] })
  so(h, 'Kit 5')
  assert.ok(nomes(h).includes('lote catálogo'))
  console.log('pricing-filtro-kit: catálogo ok')
}

// ---------- 5) nome fora do padrão, "Kit 9", conta sem kit e kit fora da lista
{
  assert.deepEqual(['Kit 1', ' KIT 3 ', 'kit 8', 'Kit 9', 'Kit 10', 'Kit 0', 'Kit Premium', 'Kit 2A', 'Kit'].map((n) => montar().numeroDoKit(n)),
    [1, 3, 8, null, null, null, null, null, null])
  const semKit = conta('shopee', 'sem kit', null)
  const f = montar({ contas: [...CONTAS, semKit], kits: ['Kit 1', 'Kit 2', ' KIT 3 ', 'Kit 9', 'Kit Premium'] })
  // Ficam na lista (A–Z), mesmo sem casar com conta.
  assert.deepEqual(f.opcoesDoFiltro('kit').map((o) => o.label), [' KIT 3 ', 'Kit 1', 'Kit 2', 'Kit 9', 'Kit Premium'])
  // Todas marcadas: todas as contas, até a sem kit e as dos kits 4 a 8 (fora da lista).
  assert.equal(f.gridAccounts.value.length, 44)
  assert.deepEqual(f.kitsNaGrade.value, [1, 2, 3, 4, 5, 6, 7, 8])
  // Só "Kit 9": nenhuma conta (nem custo de kit), sem erro.
  so(f, 'Kit 9')
  assert.deepEqual(f.gridAccounts.value, [])
  assert.deepEqual(f.kitsNaGrade.value, [])
  so(f, 'Kit Premium', 'Kit 2')
  assert.equal(f.gridAccounts.value.length, 5)
  so(f, ' KIT 3 ')
  assert.deepEqual(nomes(f), ['aguiar', 'mini', 'barbosa'], 'maiúscula e espaço nas pontas tanto faz')
  // Desmarcar só um: a conta sem kit e as dos kits fora da lista (4 a 8) saem.
  f.marcarTodasDoFiltro('kit', true)
  f.marcarOpcaoFiltro('kit', 'Kit Premium', false)
  assert.equal(f.gridAccounts.value.length, 20 + 5 + 3)
  assert.ok(!nomes(f).includes('sem kit'))
  console.log('pricing-filtro-kit: nome fora do padrão, Kit 9, sem kit e fora da lista ok')
}

// ---------- 6) com os três menus (Plataforma, Contas e Equipes): a conta passa nos quatro; os menus não mudam
{
  const daAba = [...KIT2, ...KIT3].map((a) => ({ id: a.id, equipes: [{ numero: a.name === 'barbosa' || a.name === 'mini' ? 101 : 102 }] }))
  const f = montar({ daAba })
  const plataformas = f.gridPlatformOptions.value
  const contasOp = f.gridContaOptions.value
  so(f, 'Kit 2', 'Kit 3')
  f.alternarFiltro('plataforma', 'shopee', false)
  assert.deepEqual(nomes(f), ['jlas', 'injox', 'barbosa'])
  f.alternarFiltro('conta', 'injox', false)
  assert.deepEqual(nomes(f), ['jlas', 'barbosa'])
  f.marcarEquipes(false)
  f.alternarFiltro('equipe', '101', true)
  assert.deepEqual(nomes(f), ['barbosa'])
  // Os três menus continuam com as mesmas opções.
  assert.deepEqual(f.gridPlatformOptions.value, plataformas)
  assert.deepEqual(f.gridContaOptions.value, contasOp)
  // Kit todo marcado de novo: valem só os outros três.
  f.marcarTodasDoFiltro('kit', true)
  f.marcarEquipes(true)
  assert.equal(f.gridAccounts.value.length, 43 - 11 /* as 11 da Shopee */ - 1 /* injox */)
  console.log('pricing-filtro-kit: com Plataforma, Contas e Equipes ok')
}

// ---------- 7) Pendências olha as contas da tela: com o Kit, tira linha
{
  const cartoes = new Map()
  PRODS.slice(0, 10).forEach((p) => cartoes.set(`${p.id}::${KIT4[0].id}`, 'Anúncio pausado'))
  PRODS.slice(10, 15).forEach((p) => cartoes.set(`${p.id}::${KIT2[0].id}`, 'Conta sem integração'))
  const f = montar({ cartoes })
  f.marcarTodasDoFiltro('pendencias', false)
  f.marcarOpcaoFiltro('pendencias', 'com', true)
  assert.equal(f.filteredGridProducts.value.length, 15, 'todas as contas: 15 linhas com pendência')
  so(f, 'Kit 2', 'Kit 3')
  assert.deepEqual(f.filteredGridProducts.value.map((p) => p.id), PRODS.slice(10, 15).map((p) => p.id), 'só as do Kit 2')
  // Sem o Pendências, o Kit sozinho não tira linha.
  f.marcarTodasDoFiltro('pendencias', true)
  assert.equal(f.filteredGridProducts.value.length, 46)
  // passaFiltrosLayout não olha o Kit.
  assert.doesNotMatch(declaracao('passaFiltrosLayout'), /'kit'|kitsMarcadosFiltro|contaNoFiltroKit/)
  console.log('pricing-filtro-kit: Pendências ok')
}

// ---------- 8) custos de kit: com a caixinha Kit marcada, só os dos kits marcados; colspan certo
{
  const f = montar()
  const pos = () => f.colunasFixas.value.map((c) => `${c.chave}@${c.left}`)
  const fixas = ['produto@0', 'condicao@216', 'modelo@288', 'categoriaVenda@400', 'condicaoVenda@500', 'estoque@588', 'v7@644',
    'v30@700', 'reposicao@756']
  assert.deepEqual(f.kitsNaGrade.value, [1, 2, 3, 4, 5, 6, 7, 8])
  // M-529 (06/12/2026): o Catálogo (digitado na grade) logo depois do último kit à vista; o filtro por kit não o esconde.
  assert.deepEqual(pos(), [...fixas, 'kit1@820', 'kit2@876', 'kit3@932', 'kit4@988', 'kit5@1044', 'kit6@1100', 'kit7@1156', 'kit8@1212',
    'catalogo@1268'])
  so(f, 'Kit 3', 'Kit 2')
  assert.deepEqual(f.kitsNaGrade.value, [2, 3])
  assert.deepEqual(pos(), [...fixas, 'kit2@820', 'kit3@876', 'catalogo@932'], 'cada custo na sua coluna, encostados')
  // O colspan das 2 linhas de cima é colunasFixas.length.
  assert.equal(f.colunasFixas.value.length, 12)
  // As caixinhas dos kits desmarcadas (M-528: uma por kit): nenhum custo, e o filtro continua valendo para as contas.
  f.ctx.colunasOcultas.value = new Set([...NOVAS_M528, ...COLUNAS_KIT])
  assert.deepEqual(f.kitsNaGrade.value, [])
  assert.deepEqual(pos(), [...fixas, 'catalogo@820'])
  assert.equal(f.gridAccounts.value.length, 8)
  // "Limpar" do alto do Layout mexe só nas colunas, não no filtro.
  f.ctx.colunasOcultas.value = new Set(NOVAS_M528)
  f.marcarColunasLayout(false)
  assert.equal(f.filtroLinhaLigado('kit'), true)
  assert.equal(f.gridAccounts.value.length, 8)
  console.log('pricing-filtro-kit: custos de kit ok')
}

// ---------- 9) Atualizar ▾ não mudou: segue as contas da tela (envio só a elas)
;(async () => {
  // Geral, só o Kit ligado: o anúncio vai só às 8 contas da tela; o Conferir
  // continua sem `contas` (como hoje: sem filtro em Plataforma, Contas e
  // Equipes, o servidor confere todas as contas que a pessoa vê).
  const f = montar()
  so(f, 'Kit 2', 'Kit 3')
  const oito = f.gridAccounts.value.map((a) => a.id)
  assert.deepEqual(f.contasDoAtualizar.value, oito)
  await f.executarAtualizar()
  assert.deepEqual(f.passos, [['conferir', undefined]])
  assert.deepEqual(f.perguntas, ['Enviar o preço de 368 célula(s) para 8 contas?'])
  assert.equal(f.enviados.length, 46 * 8)
  assert.ok(f.enviados.every((x) => oito.includes(x.split('::')[1])), 'envio só às contas da tela')
  // Com a Plataforma também filtrada, o Conferir vai com as contas da tela (como hoje).
  const g = montar()
  so(g, 'Kit 2', 'Kit 3')
  g.alternarFiltro('plataforma', 'shopee', false)
  await g.executarAtualizar()
  assert.deepEqual(g.passos, [['conferir', g.gridAccounts.value.map((a) => a.id)]])
  assert.equal(g.enviados.length, 46 * 3)
  // Nenhum kit marcado: "Escolha as contas." (nada roda).
  const h = montar()
  h.marcarTodasDoFiltro('kit', false)
  assert.equal(h.motivoAtualizarBloqueado.value, 'Escolha as contas.')
  await h.executarAtualizar()
  assert.deepEqual(h.passos, [])
  assert.deepEqual(h.enviados, [])
  // O executarAtualizar não foi mexido: o "sem filtro" continua sendo os três menus.
  assert.match(declaracao('executarAtualizar'),
    /const semFiltro = !plataformasDesmarcadas\.value\.size && !contasDesmarcadas\.value\.size && !equipesDesmarcadas\.value\.size;?\n/)
  assert.doesNotMatch(declaracao('executarAtualizar'), /kit/i)
  console.log('pricing-filtro-kit: Atualizar segue as contas da tela ok')
})().catch((e) => { console.error(e); process.exit(1) })

// ---------- 10) só o Kit: linhas e Excel iguais (o Excel leva todas as contas)
{
  const f = montar()
  f.handleExportExcel()
  const antes = f.csv()
  so(f, 'Kit 2', 'Kit 3')
  assert.equal(f.filteredGridProducts.value.length, 46)
  f.handleExportExcel()
  assert.equal(f.csv(), antes, 'o mesmo Excel com e sem o filtro por kit')
  const cabecalho = antes.split('\n')[0]
  for (const k of [1, 2, 3, 4, 5, 6, 7, 8]) assert.ok(cabecalho.includes(`"Kit${k}"`), `Excel com o Kit${k}`)
  assert.equal(antes.split('\n').length, 1 + 46)
  // As 43 contas no cabeçalho (depois do Catálogo).
  assert.equal(cabecalho.split('","').length - cabecalho.split('","').indexOf('Catálogo') - 1, 43)
  // M-528: sem os filtros da barra nem o Kit das contas; só os grupos escondidos no Layout saem.
  assert.match(declaracao('handleExportExcel'), /const accs = contasNaOrdemDoLayout\(gridAccountsOrdenadas\.value\)/)
  console.log('pricing-filtro-kit: Excel igual ok')
}

// ---------- 11) zerar: não fica lembrado; troca de departamento volta tudo marcado
{
  const f = montar()
  so(f, 'Kit 2')
  f.alternarFiltroLayoutAberto('kit')
  f.zerarFiltrosLinhas()
  assert.equal(f.filtroLinhaLigado('kit'), false)
  assert.equal(f.gridAccounts.value.length, 43)
  assert.deepEqual(f.kitsNaGrade.value, [1, 2, 3, 4, 5, 6, 7, 8])
  // Kit novo (depois de recarregar a grade) entra marcado: guarda só as desmarcadas.
  const g = montar({ kits: ['Kit 1', 'Kit 2'] })
  g.marcarOpcaoFiltro('kit', 'Kit 1', false)
  assert.equal(g.gridAccounts.value.length, 5)
  g.ctx.grid.value = { ...g.ctx.grid.value, kits_cadastrados: ['Kit 1', 'Kit 2', 'Kit 3'] }
  assert.deepEqual(nomes(g), ['fiore', 'victor mei', 'vita', 'aguiar', 'mini', 'jlas', 'injox', 'barbosa'])
  assert.match(setup.slice(setup.indexOf('watch(department, async')), /zerarFiltrosLinhas\(\)/)
  assert.doesNotMatch(setup, /(gravarPreferencia|localStorage)[^\n]*(filtrosLinhas|kitsMarcadosFiltro)/)
  // M-528: a caixinha Kit de antes (precos.ocultarKits) vira as 8 caixinhas escondidas, uma vez, quando
  // ainda não há a lista nova (precos.colunasOcultas).
  assert.match(setup, /const CHAVE_OCULTAR_KITS = 'precos\.ocultarKits'/)
  assert.match(setup, /lerPreferencia\(CHAVE_OCULTAR_KITS\) === '1' \? \[1, 2, 3, 4, 5, 6, 7, 8\]\.map\(\(k\) => `kit\$\{k\}`\) : \[\]/)
  console.log('pricing-filtro-kit: zerar ok')
}

// ---------- 12) template: o "Filtrar" é o mesmo dos outros; custos e colspan pela lista
{
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
  const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
  const iMenu = tabela.indexOf('data-menu-layout')
  const menu = tabela.slice(iMenu, tabela.indexOf('</PopoverContent>', iMenu))
  // Botão e caixa genéricos (item.filtro), sem nada próprio do Kit.
  assert.match(menu, /v-if="item\.filtro"[\s\S]*?\{\{ filtrosDaCaixa\(item\.filtro\)\.some\(\(f\) => filtroLinhaLigado\(f\)\) \? 'Filtro ligado' : 'Filtrar' \}\}/)
  assert.match(menu, /v-for="o in opcoesNaCaixa\(sub\)"/)
  // O menu rola se não couber.
  assert.match(tabela.slice(tabela.lastIndexOf('<PopoverContent', iMenu), iMenu + 300), /overflow-y-auto/)
  // Custos de kit (M-528): uma coluna por kit na lista das colunas à vista (th e td).
  assert.equal((tabela.match(/v-else-if="ehColunaKit\(col\.chave\)"/g) || []).length, 2)
  assert.match(tabela, /isEditing\(prod\.id, `cost_\$\{col\.chave\}`\)/)
  // As 2 linhas de cima: colspan = as fixas à vista (a 2ª em pedaços, M-528).
  // (tela estreita, 02/12/2026: só a Descrição presa — pricing-fixas-tela-estreita.cjs)
  assert.equal((tabela.match(/:colspan="fixasSoltas \? 1 : colunasFixas\.length"/g) || []).length, 1)
  assert.match(tabela, /v-for="seg in segmentosCabecalho"/)
  // Colunas de conta e grupos (M-528): as da tela, com os grupos do Layout.
  assert.match(tabela, /v-for="group in gruposNaTela"/)
  assert.ok((tabela.match(/v-for="(\(acc, accIdx\)|acc) in contasNaTela"/g) || []).length >= 3)
  console.log('pricing-filtro-kit: template ok')
}

// ---------- 13) o SFC inteiro compila
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['kitsNaGrade', 'itensLayout', 'gridAccounts', 'accountGroups', 'opcoesNaCaixa', 'filtroLinhaLigado', 'contasNaTela',
    'gruposNaTela']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
}
console.log('pricing-filtro-kit: ok')
