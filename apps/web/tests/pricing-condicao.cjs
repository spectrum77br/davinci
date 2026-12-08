// Run from apps/web: node tests/pricing-condicao.cjs
// Tabela de Preços — M-195 (30/11/2026): coluna "Condição" (Avulso, Novo,
// Salvado…) fixa logo depois de Produto, com 72px, o "Filtrar" no Layout e a
// coluna no Excel. Executa as funções e computeds reais da página (sem API nem
// DOM), confere o template e compila o SFC inteiro. Números do pedido (Celular,
// 30/11/2026): 46 linhas, Novo 35, Avulso 11, Salvado 0, sem condição 0.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const texto = fs.readFileSync(filename, 'utf8')
const { descriptor, errors } = parse(texto, { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

// ---------- 0) nenhum caractere invisível/de controle no arquivo (o robô de
// Mudanças recusou a M-195 por um U+FEFF literal: o BOM do CSV vai por escape).
{
  const invisiveis = [...texto].filter((ch) => /[\p{Cf}\p{Co}\p{Cn}]/u.test(ch) || (/\p{Cc}/u.test(ch) && ch !== '\n' && ch !== '\t'))
  assert.deepEqual(invisiveis.map((c) => c.codePointAt(0).toString(16)), [], 'sem caractere invisível no [tab].vue')
  assert.match(setup, /new Blob\(\['\\ufeff' \+ csv\]/, "o BOM do CSV pelo escape '\\ufeff'")
}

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
// Monta um pedaço da página: as declarações reais, na ordem dada, com `ref` e
// `computed` de mentira (computed = getter preguiçoso) e o contexto pedido.
const ref = (v) => ({ value: v })
const computed = (fn) => (typeof fn === 'function' ? { get value() { return fn() } } : { get value() { return fn.get() }, set value(v) { fn.set(v) } })
function modulo(nomes, ctx, expor) {
  ctx = { fixasSoltas: ref(false), ...ctx } // tela larga (a estreita: pricing-fixas-tela-estreita.cjs)
  const chaves = ['ref', 'computed', ...Object.keys(ctx)]
  const corpo = nomes.map(declaracao).join('\n')
  return new Function(...chaves, `${corpo}\nreturn { ${expor.join(', ')} }`)(ref, computed, ...Object.values(ctx))
}

// M-476 (04/12/2026): as colunas do menu Layout na ordem de fábrica (a ordem mudada: pricing-ordem-colunas.cjs).
const { COLUNAS_LAYOUT } = modulo(['LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
  'LARGURA_CONDICAO_VENDA', 'COLUNAS_LAYOUT'], {}, ['COLUNAS_LAYOUT'])
const colunasOrdenadas = ref(COLUNAS_LAYOUT)

// ---------- 1) o texto e a dica da célula
{
  const m = modulo(['textoCondicao', 'tituloCondicao'], {}, ['textoCondicao', 'tituloCondicao'])
  assert.equal(m.textoCondicao({ condicao_nomes: ['Novo'] }), 'Novo')
  assert.equal(m.textoCondicao({ condicao_nomes: ['Avulso', 'Novo'] }), 'Avulso, Novo')
  assert.equal(m.textoCondicao({ condicao_nomes: [] }), '—')
  assert.equal(m.textoCondicao({}), '—', 'servidor sem o campo: "—"')
  assert.equal(m.tituloCondicao({ condicao_codigos: [{ codigo: 'dg019', nomes: ['Novo'] }, { codigo: 'dg020', nomes: ['Avulso'] }] }),
    'dg019: Novo; dg020: Avulso')
  assert.equal(m.tituloCondicao({ condicao_codigos: [{ codigo: 'dg020', nomes: ['Avulso', 'Vitrine'] }, { codigo: 'dg021', nomes: [] }] }),
    'dg020: Avulso, Vitrine; dg021: —')
  assert.equal(m.tituloCondicao({ condicao_codigos: [] }), '—')
  console.log('pricing-condicao: texto e dica ok')
}

// M-528 (06/12/2026): Código e as colunas do cadastro escondidas aqui (o teste delas é o
// pricing-colunas-m528.cjs).
const NOVAS_M528 = ['codigo', 'comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia', 'centroCusto', 'categoria']
// M-547 (06/12/2026): a Cor (logo depois da Condição) também escondida nas contas de posição (o
// teste dela é o pricing-cor.cjs).
const ESCONDIDAS = [...NOVAS_M528, 'cor']

// ---------- 2) colunas fixas: Condição depois de Produto, 72px; as da direita andam 72px
{
  const montar = ({ oculta = false, estoque = true, dept = 'celular' } = {}) => modulo(
    ['LARGURA_PRODUTO', 'larguraDescricao', 'LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
      'LARGURA_CONDICAO_VENDA', 'ehColunaKit', 'numeroDaColunaKit', 'colunasDoLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel',
      'colunasNaGrade', 'ESPACO_GRUPO', 'colunasComEspaco', 'colunasFixas', 'colunaFixaPorChave', 'COLUNAS_LARGURA_EXATA', 'estiloFixa'],
    {
      ocultarCondicao: ref(oculta), ocultarEstoque: ref(!estoque), ocultar7d: ref(!estoque), ocultar30d: ref(!estoque),
      // M-528: cada kit é uma coluna do Layout (os 8 à vista; o Kit das contas desligado).
      ocultarReposicao: ref(!estoque), department: ref(dept), colunasOcultas: ref(new Set(ESCONDIDAS)), kitsMarcadosFiltro: ref(null),
      // M-289 (02/12/2026): as três colunas novas escondidas aqui (o teste delas é o pricing-colunas-cadastro.cjs).
      ocultarModelo: ref(true), ocultarCategoriaVenda: ref(true), ocultarCondicaoVenda: ref(true), isAdmin: ref(false),
      colunasOrdenadas,
    },
    ['colunasFixas', 'estiloFixa'],
  )
  const com = montar()
  assert.deepEqual(com.colunasFixas.value.slice(0, 3).map((c) => [c.chave, c.left, c.largura]),
    [['produto', 0, 216], ['condicao', 216, 72], ['estoque', 288, 56]])
  assert.deepEqual(com.estiloFixa('condicao'), { left: '216px', minWidth: '72px', width: '72px', maxWidth: '72px' })
  assert.deepEqual(com.estiloFixa('estoque'), { left: '288px', minWidth: '56px' }, 'a largura das outras não muda')
  const sem = montar({ oculta: true })
  assert.deepEqual(sem.colunasFixas.value.slice(0, 2).map((c) => [c.chave, c.left]), [['produto', 0], ['estoque', 216]])
  assert.equal(com.colunasFixas.value.length, sem.colunasFixas.value.length + 1, 'o colspan das 2 linhas de cima conta a Condição')
  const kitDepois = com.colunasFixas.value.find((c) => c.chave === 'kit1').left - sem.colunasFixas.value.find((c) => c.chave === 'kit1').left
  assert.equal(kitDepois, 72)
  // Mala: Condição também (a coluna é de todas as categorias).
  assert.deepEqual(montar({ dept: 'mala', estoque: false }).colunasFixas.value.map((c) => c.chave), ['produto', 'condicao', 'custo', 'catalogo']) // M-529: + Catálogo
  console.log('pricing-condicao: colunas fixas ok')
}

// ---------- 3) o filtro da Condição (Layout › Condição › Filtrar)
const linha = (id, nomes) => ({ id, name: `linha ${id}`, sku: id, condicao_nomes: nomes })
function montarFiltro(produtos, cadastradas = ['Avulso', 'Novo', 'Salvado']) {
  const ctx = {
    grid: ref({ products: produtos, condicoes_cadastradas: cadastradas }),
    produtosDaBusca: ref(produtos),
    // Os outros itens do Layout (M-196) ficam sem filtro aqui.
    estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
    stockMap: ref({}), salesMap7d: ref({}), salesMap30d: ref({}), reposicaoDe: () => null,
    cartoes: ref(new Map()), gridAccounts: ref([]),
    // M-289 (02/12/2026): Produto modelo, Categoria de venda e Condição de venda (sem filtro aqui).
    isAdmin: ref(true),
  }
  return modulo(
    ['SEM_CONDICAO', 'SEM_COR', 'EM_BRANCO', 'OPCAO_EM_BRANCO', 'filtrosLinhas', 'filtrosMaiorQue', 'filtroLayoutAberto', 'OPCAO_MAIOR_QUE',
      'OPCOES_ESTOQUE', 'OPCOES_VENDAS', 'OPCOES_PENDENCIAS', 'opcoesFiltroCondicao', 'opcoesFiltroCor', 'ordenarNomes', 'opcoesFiltroModelo',
      'opcoesFiltroCategoriaVenda', 'LIMITE_BUSCA_MODELO', 'buscaFiltroModelo', 'ESPERA_PISO_CONDICAO_VENDA', 'textoPisoCondicaoVenda',
      'pisoCondicaoVendaAplicado', 'timerPisoCondicaoVenda', 'numeroPisoCondicaoVenda', 'pisoCondicaoVendaFiltro',
      'opcoesDoFiltro', 'desmarcadasDoFiltro',
      'opcaoFiltroMarcada', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'FILTROS_LINHA', 'filtroLayoutLigado',
      'alternarFiltroLayoutAberto', 'zerarFiltrosLinhas', 'textoMaiorQue', 'definirMaiorQue', 'numeroMaiorQue', 'valorDaLinha',
      'passaFiltroNumero', 'temPendencia', 'chavesCondicaoDaLinha', 'linhaTemCodigoSemCor', 'chavesCorDaLinha', 'chavesModeloDaLinha',
      'chavesCategoriaVendaDaLinha', 'passaFiltroDeNomes', 'passaFiltroCondicaoVenda',
      // M-528 (06/12/2026): os filtros por valor (sem nenhum ligado aqui).
      'ehColunaKit', 'CAMPO_DO_CADASTRO', 'ehColunaCadastro', 'ehFiltroPorValor', 'filtrosDaCaixa', 'codigosDaLinha', 'numeroBr',
      'campoDoCadastro', 'textoDoCadastro', 'textoCatalogo', 'chavesPorValor', 'numeroDoValor', 'ordenarValores', 'opcoesPorValorCalculadas',
      'opcoesPorValor', 'filtrosPorValorLigados', 'buscaFiltroValor', 'temBuscaFiltroValor',
      'passaFiltrosLayout', 'produtosDaBuscaOrdenados', 'filteredGridProducts'],
    { ...ctx, liveCellLabel: () => '—', contasPorGrupo: ref(new Map()) },
    ['SEM_CONDICAO', 'opcoesDoFiltro', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'filtroLayoutLigado',
      'opcaoFiltroMarcada', 'filtroLayoutAberto', 'alternarFiltroLayoutAberto', 'zerarFiltrosLinhas', 'filteredGridProducts'],
  )
}
{
  const prods = [linha('a', ['Novo']), linha('b', ['Avulso']), linha('c', ['Avulso', 'Novo']), linha('d', []), linha('e', ['Vitrine'])]
  const f = montarFiltro(prods)
  const ids = () => f.filteredGridProducts.value.map((p) => p.id)
  // Opções: as cadastradas e as que só aparecem nas linhas, A–Z; "Sem condição" por último.
  assert.deepEqual(f.opcoesDoFiltro('condicao').map((o) => o.label), ['Avulso', 'Novo', 'Salvado', 'Vitrine', 'Sem condição'])
  // Todas marcadas = sem filtro.
  assert.deepEqual(ids(), ['a', 'b', 'c', 'd', 'e'])
  assert.equal(f.filtroLinhaLigado('condicao'), false)
  assert.equal(f.filtroLayoutLigado.value, false)
  // Desmarcar Avulso: some só quem tem SÓ Avulso ("Avulso, Novo" passa pelo Novo).
  f.marcarOpcaoFiltro('condicao', 'Avulso', false)
  assert.deepEqual(ids(), ['a', 'c', 'd', 'e'])
  assert.equal(f.filtroLinhaLigado('condicao'), true, '"Filtro ligado"')
  assert.equal(f.filtroLayoutLigado.value, true, 'o botão Layout ganha a borda azul')
  // Limpar = nenhuma linha; só "Sem condição" = as linhas sem condição.
  f.marcarTodasDoFiltro('condicao', false)
  assert.deepEqual(ids(), [])
  f.marcarOpcaoFiltro('condicao', f.SEM_CONDICAO, true)
  assert.deepEqual(ids(), ['d'])
  f.marcarOpcaoFiltro('condicao', 'Novo', true)
  assert.deepEqual(ids(), ['a', 'c', 'd'])
  assert.equal(f.opcaoFiltroMarcada('condicao', 'Novo'), true)
  assert.equal(f.opcaoFiltroMarcada('condicao', 'Avulso'), false)
  // Marcar todas = sem filtro de novo.
  f.marcarTodasDoFiltro('condicao', true)
  assert.deepEqual(ids(), ['a', 'b', 'c', 'd', 'e'])
  assert.equal(f.filtroLayoutLigado.value, false)
  // Um aberto por vez; zerar (troca de departamento) fecha e volta tudo marcado.
  f.alternarFiltroLayoutAberto('condicao')
  assert.equal(f.filtroLayoutAberto.value, 'condicao')
  f.alternarFiltroLayoutAberto('condicao')
  assert.equal(f.filtroLayoutAberto.value, null)
  f.marcarOpcaoFiltro('condicao', 'Novo', false)
  f.alternarFiltroLayoutAberto('condicao')
  f.zerarFiltrosLinhas()
  assert.equal(f.filtroLayoutAberto.value, null)
  assert.deepEqual(ids(), ['a', 'b', 'c', 'd', 'e'])
  console.log('pricing-condicao: filtro ok')
}
// Os números do pedido (Celular, 30/11/2026): 46 linhas, Novo 35, Avulso 11.
{
  const prods = [
    ...Array.from({ length: 35 }, (_, i) => linha(`n${i}`, ['Novo'])),
    ...Array.from({ length: 11 }, (_, i) => linha(`v${i}`, ['Avulso'])),
  ]
  const f = montarFiltro(prods)
  const conta = (so) => {
    f.marcarTodasDoFiltro('condicao', false)
    f.marcarOpcaoFiltro('condicao', so, true)
    return f.filteredGridProducts.value.length
  }
  assert.equal(conta('Novo'), 35)
  assert.equal(conta('Avulso'), 11)
  assert.equal(conta('Salvado'), 0)
  assert.equal(conta(f.SEM_CONDICAO), 0)
  console.log('pricing-condicao: números do pedido ok')
}

// ---------- 4) Layout: o item Condição (na ordem da tabela), a caixa lembrada e o "Filtrar"
{
  const ocultarCondicao = ref(false)
  const ocultarEstoque = ref(false)
  const department = ref('celular')
  const m = modulo(['ehColunaKit', 'colunasDoLayout', 'itensLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'mostrarColunaLayout'],
    { ocultarCondicao, ocultarEstoque, department, ocultar7d: ref(false), ocultar30d: ref(false), ocultarReposicao: ref(false),
      // M-528 (06/12/2026): as colunas novas (lista das escondidas) e os grupos de contas (nenhum aqui).
      colunasOcultas: ref(new Set()), gruposDoLayout: ref([]),
      // M-289 (02/12/2026): as três colunas novas.
      ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false), ocultarCondicaoVenda: ref(false), isAdmin: ref(false),
      // M-290 (02/12/2026): sem o "Filtrar" do Kit (equipe).
      filtroKitExiste: ref(false), colunasOrdenadas },
    ['itensLayout', 'colunaLayoutVisivel', 'mostrarColunaLayout'])
  const rotulos = () => m.itensLayout.value.map((i) => i.rotulo)
  assert.ok(rotulos().includes('Condição'))
  // M-476 (04/12/2026): na ordem da tabela, Pendências no fim (antes em A–Z).
  // M-528 (06/12/2026): + Código antes, as do cadastro depois do Produto modelo e um "kit N" por coluna.
  // M-547 (06/12/2026): + Cor logo depois da Condição.
  assert.deepEqual(rotulos(), ['Código', 'Condição', 'Cor', 'Produto modelo', 'Comprimento real cm', 'Largura real cm', 'Altura real cm',
    'Peso real kg', 'Certificado', 'Modelo do certificado', 'Garantia meses', 'Centro de custo', 'Categoria', 'Categoria de venda',
    'Estoque', '7d', '30d', 'Reposição', 'kit 1', 'kit 2', 'kit 3', 'kit 4', 'kit 5', 'kit 6', 'kit 7', 'kit 8', 'Catálogo', 'Pendências'])
  assert.equal(m.itensLayout.value.find((i) => i.chave === 'condicao').filtro, 'condicao', 'Condição tem "Filtrar"')
  assert.equal(m.colunaLayoutVisivel('condicao'), true, 'começa marcada')
  m.mostrarColunaLayout('condicao', false)
  assert.equal(ocultarCondicao.value, true)
  assert.equal(m.colunaLayoutVisivel('condicao'), false)
  department.value = 'mala'
  assert.ok(!m.itensLayout.value.some((i) => /^kit\d$/.test(i.chave)), 'os kits só no Celular')
  assert.ok(m.itensLayout.value.some((i) => i.chave === 'condicao'))
  // Lembrada neste navegador, na chave nova precos.ocultarCondicao.
  assert.match(setup, /const CHAVE_OCULTAR_CONDICAO = 'precos\.ocultarCondicao'/)
  assert.match(setup, /ocultarCondicao\.value = lerPreferencia\(CHAVE_OCULTAR_CONDICAO\) === '1'/)
  assert.match(setup, /watch\(ocultarCondicao, \(v\) => gravarPreferencia\(CHAVE_OCULTAR_CONDICAO, v \? '1' : '0'\)\)/)
  // Não lembrado: os filtros de linhas (nem localStorage nem gravarPreferencia).
  assert.doesNotMatch(setup, /(gravarPreferencia|localStorage)[^\n]*filtrosLinhas/)
  // Troca de departamento volta tudo marcado.
  const troca = setup.slice(setup.indexOf('watch(department, async'))
  assert.match(troca, /zerarFiltrosLinhas\(\)/)
  console.log('pricing-condicao: layout ok')
}

// ---------- 5) Excel: "Condição" logo depois de "Produto", com o texto da tela
{
  let conteudo = null
  const blobs = []
  const ctx = {
    grid: ref({ products: [] }),
    gridAccountsOrdenadas: ref([]),
    filteredGridProducts: ref([
      { id: 'p1', sku: 'dg019,dg020', name: 'Linha "aspas"', cost_kit1: 100, condicao_nomes: ['Avulso', 'Novo'], cores: ['Azul', 'Preto'] },
      { id: 'p2', sku: 'dg021', name: 'Sem', cost_kit1: 50, condicao_nomes: [], cores: [] },
    ]),
    department: ref('mala'),
    estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
    stockMap: ref({ p1: 3 }), salesMap7d: ref({}), salesMap30d: ref({}),
    reposicaoDe: () => null,
    // M-289 (02/12/2026): quem não é administrador (a Condição de venda não vai ao Excel).
    isAdmin: ref(false),
    nomeColuna: (a) => a.name, rotuloTipo: () => '', ehCatalogo: () => false, cellOf: () => undefined,
    isoToday: () => '2026-11-30',
    // M-528 (06/12/2026): o Excel segue o Layout (aqui tudo à vista menos as colunas novas).
    colunasOrdenadas, ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false),
    ocultarReposicao: ref(false), ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false), ocultarCondicaoVenda: ref(false),
    colunasOcultas: ref(new Set(NOVAS_M528)), contasNaOrdemDoLayout: (accs) => accs,
    codigosDaLinha: () => [], ehColunaCadastro: () => false, textoDoCadastro: () => '—',
    Blob: class { constructor(partes) { conteudo = partes.join(''); blobs.push(this) } },
    URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
    document: { createElement: () => ({ click() {} }) },
  }
  const m = modulo(['textoCondicao', 'textoCor', 'textoModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'ehColunaKit', 'numeroDaColunaKit',
    'colunasDoLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'textoCatalogo', 'textoExcelDaColuna', 'handleExportExcel'], ctx, ['handleExportExcel'])
  ctx.grid.value = { products: ctx.filteredGridProducts.value }
  m.handleExportExcel()
  assert.equal(blobs.length, 1)
  assert.equal(conteudo.charCodeAt(0), 0xfeff, 'o arquivo começa com o BOM')
  const linhas = conteudo.slice(1).split('\n')
  // M-289 (02/12/2026): "Produto" virou "Descrição"; Produto modelo e Categoria de venda
  // logo depois de "Condição" ("—" com o /grid sem os campos). M-547: a Cor entre a Condição e o
  // Produto modelo, com o texto da tela ("—" sem cor).
  assert.equal(linhas[0], '"SKU","Descrição","Condição","Cor","Produto modelo","Categoria de venda","Estoque","7d","30d","Reposição","Custo","Catálogo"')
  assert.ok(linhas[1].startsWith('"dg019,dg020","Linha ""aspas""","Avulso, Novo","Azul, Preto","—","—","3",'), linhas[1])
  assert.ok(linhas[2].startsWith('"dg021","Sem","—","—","—","—",'), linhas[2])
  console.log('pricing-condicao: Excel ok')
}

// ---------- 6) template: cabeçalho e célula
{
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
  const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
  const cab = tabela.slice(tabela.indexOf('<thead'), tabela.indexOf('</thead>'))
  // M-289 (02/12/2026): o título "Produto" virou "Descrição".
  const thProduto = cab.indexOf('>Descrição</th>')
  const thCond = cab.indexOf('>Condição</th>')
  assert.ok(thProduto > 0 && thCond > thProduto, 'Condição logo depois de Produto')
  const entre = cab.slice(thProduto, thCond).replace(/<!--[\s\S]*?-->/g, '')
  assert.equal((entre.match(/<th\b/g) || []).length, 1, 'nenhuma coluna entre Produto e Condição')
  const th = cab.slice(cab.lastIndexOf('<th', thCond), thCond)
  for (const c of [`v-if="col.chave === 'condicao'"`, 'sticky', 'bg-background', 'h-6', 'text-center', 'text-[11px] font-bold leading-[14px]', "estiloFixa('condicao')"]) {
    assert.ok(th.includes(c), `th da Condição: ${c}`)
  }
  assert.doesNotMatch(th, /border-l/, 'sem linha vertical')
  const corpo = tabela.slice(tabela.indexOf('<tbody'))
  const iTd = corpo.indexOf('{{ textoCondicao(prod) }}')
  assert.ok(iTd > 0)
  const td = corpo.slice(corpo.lastIndexOf('<td', iTd), iTd)
  for (const c of [`v-if="col.chave === 'condicao'"`, 'sticky bg-background', 'text-center', 'text-xs', 'text-foreground', "estiloFixa('condicao')", ':title="tituloCondicao(prod)"', 'class="w-16 truncate"']) {
    assert.ok(td.includes(c), `td da Condição: ${c}`)
  }
  assert.doesNotMatch(td, /border-l|font-bold|font-bold|rounded|bg-(green|blue|amber|teal)/, 'sem negrito nem selo, branca')
  assert.ok(corpo.indexOf('{{ textoCondicao(prod) }}') < corpo.indexOf("estiloFixa('estoque')"), 'antes do Estoque no corpo')
  // Os colspan das 2 linhas de cima seguem colunasFixas (que conta a Condição). M-528: a 2ª em
  // pedaços (segmentosCabecalho, tirados de colunasFixas).
  assert.equal((cab.match(/:colspan="fixasSoltas \? 1 : colunasFixas\.length"/g) || []).length, 1)
  assert.match(cab, /v-for="seg in segmentosCabecalho"[\s\S]*?:colspan="seg\.colspan"/)
  // Layout: o "Filtrar" (11px, peso 500, azul) vira "Filtro ligado" (negrito); a borda azul no botão.
  const iMenu = tabela.indexOf('data-menu-layout')
  const menu = tabela.slice(iMenu, tabela.indexOf('</PopoverContent>', iMenu))
  // M-528 (06/12/2026): ligado = alguma parte da caixa ligada (Estoque etc. têm também "Valores").
  assert.match(menu, /text-\[11px\] text-primary[^"]*"\s*:class="filtrosDaCaixa\(item\.filtro\)\.some\(\(f\) => filtroLinhaLigado\(f\)\) \? 'font-bold' : 'font-medium'"/)
  assert.match(menu, /\{\{ filtrosDaCaixa\(item\.filtro\)\.some\(\(f\) => filtroLinhaLigado\(f\)\) \? 'Filtro ligado' : 'Filtrar' \}\}/)
  assert.match(menu, /class="mx-1 mb-1 rounded border-\[0\.75px\] bg-gray-50 /, 'caixa cinza-clara, borda 0,75px, raio 4px')
  // M-289: as opções à vista na caixa (o Produto modelo pode ter a busca).
  assert.match(menu, /Marcar todas[\s\S]*?Limpar[\s\S]*?v-for="o in opcoesNaCaixa\(sub\)"/)
  // M-237 (02/12/2026): filtro ligado cheio na cor do tema (fundo, borda, letra e seta).
  assert.match(tabela, /:class="filtroLayoutLigado \? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"\s*data-acao="layout"/)
  // Sem linhas pelos filtros.
  assert.match(tabela, /'Nenhuma linha com estes filtros\.'/)
  console.log('pricing-condicao: template ok')
}

// ---------- 7) o SFC inteiro compila (script + template).
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({
    source: tpl, filename, id: 'pricing-tab',
    compilerOptions: { isTS: true, bindingMetadata: script.bindings },
  })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['textoCondicao', 'tituloCondicao', 'itensLayout', 'colunaLayoutVisivel', 'mostrarColunaLayout',
    'opcoesDoFiltro', 'opcaoFiltroMarcada', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado',
    'filtroLayoutLigado', 'filtroLayoutAberto', 'alternarFiltroLayoutAberto', 'aoAbrirFecharLayout', 'ocultarCondicao']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
}
console.log('pricing-condicao: ok')
