// Run from apps/web: node tests/pricing-cor.cjs
// Tela Vendas — M-547 (06/12/2026): coluna "Cor" logo depois da Condição (240px, centralizada, corta
// com "…"), com "Filtrar" no Layout (as cores das linhas, A–Z sem acento, e "Sem cor" no fim) e no
// Excel. Executa as funções e computeds reais da página (sem API nem DOM), confere o template e
// compila o SFC. Só dados FALSOS (com os exemplos do pedido).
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

const js = (t, module) => {
  const compilerOptions = module == null ? { target: ts.ScriptTarget.ES2022 } : { target: ts.ScriptTarget.ES2022, module }
  const out = ts.transpileModule(t, { compilerOptions, reportDiagnostics: true })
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
// As declarações na ordem da página (as constantes que usam outras vêm depois delas).
function modulo(nomes, ctx, expor) {
  const ordem = [...new Set(nomes)].sort((a, b) => indiceDe(a) - indiceDe(b))
  const chaves = ['ref', 'computed', ...Object.keys(ctx)]
  return new Function(...chaves, `${ordem.map(declaracao).join('\n')}\nreturn { ${expor.join(', ')} }`)(
    ref, computed, ...Object.values(ctx))
}
const lib = {}
new Function('exports', js(fs.readFileSync(path.join(__dirname, '..', 'lib', 'ordemColunas.ts'), 'utf8'), ts.ModuleKind.CommonJS))(lib)

// ---------- os dados do pedido (Celular, 06/12/2026)
const linha = (id, nome, cores, porCodigo) => ({
  id, sku: Object.keys(porCodigo).join(','), name: nome, codigos: Object.keys(porCodigo).sort(), condicao_nomes: ['Novo'],
  modelo_nomes: [], categoria_venda: 'regular', cost_kit1: 100, cores, cores_por_codigo: porCodigo,
})
const S7 = linha('s7', 'S7 16.128', ['Cinza', 'Dourado', 'Preto'], { dg002: 'Preto', dg003: 'Dourado', dg004: 'Cinza' })
const F112 = linha('f112', 'F112 Pro 5G 24.256', ['Azul', 'Laranja', 'Preto', 'Verde', 'Vermelho'],
  { dg1016: 'Azul', dg1031: 'Laranja', dg1047: 'Preto', dg1050: 'Verde', dg1051: 'Vermelho' })
const A17 = linha('a17', 'A17 Pro Max 12.128 Salvado', ['Preto'], { z2825: 'Preto' })
const SEM = linha('z2827', 'Sem cor nenhuma', [], { 'z2827.us': null })
// Um código com cor e outro sem: cai na cor E em "Sem cor". Âmbar (com acento) vai antes de Azul.
const MISTA = linha('mista', 'A17 Pro Max 12.64', ['Âmbar', 'Vermelho'], { dg1100: 'Vermelho', dg1101: null, dg1102: 'Âmbar' })
const TODAS = [S7, F112, A17, SEM, MISTA]

// ---------- 1) o texto e a dica da célula
{
  const m = modulo(['textoCor', 'codigosDaCor', 'tituloCor'], {}, ['textoCor', 'tituloCor'])
  assert.equal(m.textoCor(S7), 'Cinza, Dourado, Preto')
  assert.equal(m.tituloCor(S7), 'dg002: Preto; dg003: Dourado; dg004: Cinza', 'a dica na ordem dos códigos')
  assert.equal(m.textoCor(F112), 'Azul, Laranja, Preto, Verde, Vermelho')
  assert.equal(m.tituloCor(F112), 'dg1016: Azul; dg1031: Laranja; dg1047: Preto; dg1050: Verde; dg1051: Vermelho')
  assert.equal(m.textoCor(A17), 'Preto')
  assert.equal(m.textoCor(SEM), '—', 'sem nenhuma cor: "—"')
  assert.equal(m.tituloCor(SEM), 'z2827.us: —')
  assert.equal(m.tituloCor(MISTA), 'dg1100: Vermelho; dg1101: —; dg1102: Âmbar')
  // Servidor sem os campos: "—".
  assert.equal(m.textoCor({}), '—')
  assert.equal(m.tituloCor({}), '—')
  // A ordem é a da coluna Código (`codigos`), não a do objeto.
  assert.equal(m.tituloCor({ codigos: ['dg1', 'dg2'], cores_por_codigo: { dg2: 'Preto', dg1: 'Azul' } }), 'dg1: Azul; dg2: Preto')
  // Sem `codigos` (servidor antigo da M-528): a ordem do objeto.
  assert.equal(m.tituloCor({ cores_por_codigo: { dg9: 'Rosa', dg8: null } }), 'dg9: Rosa; dg8: —')
  console.log('pricing-cor: texto e dica ok')
}

// ---------- 2) o filtro da Cor (Layout › Cor › Filtrar)
const NOMES_CADASTRO = ['CAMPO_DO_CADASTRO', 'ehColunaCadastro', 'COLUNAS_DO_ERP', 'numeroBr', 'campoDoCadastro', 'textoDoCadastro',
  'cadastroDivergente', 'dicaDoCabecalhoCadastro', 'tituloDoCadastro']
const NOMES_FILTROS = ['SEM_CONDICAO', 'SEM_COR', 'EM_BRANCO', 'OPCAO_EM_BRANCO', 'filtrosLinhas', 'filtrosMaiorQue', 'filtroLayoutAberto',
  'OPCAO_MAIOR_QUE', 'OPCOES_ESTOQUE', 'OPCOES_VENDAS', 'OPCOES_PENDENCIAS', 'opcoesFiltroCondicao', 'opcoesFiltroCor', 'ordenarNomes',
  'opcoesFiltroModelo', 'opcoesFiltroCategoriaVenda', 'LIMITE_BUSCA_MODELO', 'buscaFiltroModelo', 'temBuscaFiltroModelo', 'semAcento',
  'opcoesNaCaixa', 'ESPERA_PISO_CONDICAO_VENDA', 'textoPisoCondicaoVenda', 'pisoCondicaoVendaAplicado', 'timerPisoCondicaoVenda',
  'numeroPisoCondicaoVenda', 'pisoCondicaoVendaFiltro', 'opcoesDoFiltro', 'desmarcadasDoFiltro', 'opcaoFiltroMarcada',
  'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'FILTROS_LINHA', 'filtroLayoutLigado', 'alternarFiltroLayoutAberto',
  'zerarFiltrosLinhas', 'textoMaiorQue', 'definirMaiorQue', 'numeroMaiorQue', 'valorDaLinha', 'passaFiltroNumero', 'temPendencia',
  'chavesCondicaoDaLinha', 'linhaTemCodigoSemCor', 'chavesCorDaLinha', 'chavesModeloDaLinha', 'chavesCategoriaVendaDaLinha',
  'passaFiltroDeNomes', 'passaFiltroCondicaoVenda', 'ehColunaKit', ...NOMES_CADASTRO, 'ehFiltroPorValor', 'filtrosDaCaixa',
  'codigosDaLinha', 'textoCatalogo', 'chavesPorValor', 'numeroDoValor', 'ordenarValores', 'opcoesPorValorCalculadas', 'opcoesPorValor',
  'filtrosPorValorLigados', 'buscaFiltroValor', 'temBuscaFiltroValor', 'passaFiltrosLayout', 'filteredGridProducts']
function montarFiltros(produtos) {
  return modulo(NOMES_FILTROS, {
    grid: ref({ products: produtos, condicoes_cadastradas: ['Novo'], modelos_cadastrados: [], categorias_venda_cadastradas: [],
      cadastro_erp_lido: true }),
    produtosDaBusca: ref(produtos), produtosDaBuscaOrdenados: ref(produtos),
    estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
    stockMap: ref({}), salesMap7d: ref({}), salesMap30d: ref({}), reposicaoDe: () => null, reposicoes: ref(new Map()),
    cartoes: ref(new Map()), gridAccounts: ref([]), isAdmin: ref(true),
    liveCellLabel: () => '—', contasPorGrupo: ref(new Map()),
  }, ['SEM_COR', 'opcoesDoFiltro', 'opcoesNaCaixa', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'filtroLayoutLigado',
    'opcaoFiltroMarcada', 'filteredGridProducts', 'filtrosDaCaixa', 'zerarFiltrosLinhas'])
}
const so = (f, ...marcadas) => {
  f.marcarTodasDoFiltro('cor', false)
  for (const v of marcadas) f.marcarOpcaoFiltro('cor', v, true)
}
{
  const f = montarFiltros(TODAS)
  const ids = () => f.filteredGridProducts.value.map((p) => p.id)
  // Opções: só as cores que aparecem nas linhas, A–Z sem acento; "Sem cor" no fim.
  assert.deepEqual(f.opcoesDoFiltro('cor').map((o) => o.label),
    ['Âmbar', 'Azul', 'Cinza', 'Dourado', 'Laranja', 'Preto', 'Verde', 'Vermelho', 'Sem cor'])
  assert.equal(f.opcoesDoFiltro('cor').at(-1).value, f.SEM_COR)
  assert.deepEqual(f.filtrosDaCaixa('cor'), ['cor'], 'só as caixinhas (sem "Valores")')
  // Todas marcadas = sem filtro.
  assert.deepEqual(ids(), ['s7', 'f112', 'a17', 'z2827', 'mista'])
  assert.equal(f.filtroLinhaLigado('cor'), false)
  assert.equal(f.filtroLayoutLigado.value, false)
  // Só "Vermelho": a linha passa se QUALQUER cor dela estiver marcada.
  so(f, 'Vermelho')
  assert.deepEqual(ids(), ['f112', 'mista'])
  assert.equal(f.filtroLinhaLigado('cor'), true, '"Filtro ligado"')
  assert.equal(f.filtroLayoutLigado.value, true, 'o botão Layout cheio na cor do tema')
  // Só "Preto".
  so(f, 'Preto')
  assert.deepEqual(ids(), ['s7', 'f112', 'a17'])
  // Só "Sem cor": a linha com PELO MENOS UM código sem cor (mesmo que outros tenham).
  so(f, f.SEM_COR)
  assert.deepEqual(ids(), ['z2827', 'mista'])
  // Duas opções somam ("ou").
  so(f, 'Cinza', f.SEM_COR)
  assert.deepEqual(ids(), ['s7', 'z2827', 'mista'])
  // Limpar = nenhuma linha; Marcar todas = sem filtro.
  f.marcarTodasDoFiltro('cor', false)
  assert.deepEqual(ids(), [])
  f.marcarTodasDoFiltro('cor', true)
  assert.deepEqual(ids(), ['s7', 'f112', 'a17', 'z2827', 'mista'])
  assert.equal(f.filtroLayoutLigado.value, false)
  // Zerar (troca de departamento) volta tudo marcado, como os outros filtros.
  so(f, 'Azul')
  f.zerarFiltrosLinhas()
  assert.equal(ids().length, 5)
  console.log('pricing-cor: filtro ok')
}
{
  // Sem nenhuma linha com código sem cor: não aparece "Sem cor".
  const f = montarFiltros([S7, F112, A17])
  assert.deepEqual(f.opcoesDoFiltro('cor').map((o) => o.label), ['Azul', 'Cinza', 'Dourado', 'Laranja', 'Preto', 'Verde', 'Vermelho'])
  // Servidor sem os campos: a linha conta como "Sem cor" (e a opção aparece).
  const g = montarFiltros([S7, { id: 'velho', sku: 'x', name: 'velho' }])
  assert.deepEqual(g.opcoesDoFiltro('cor').map((o) => o.label), ['Cinza', 'Dourado', 'Preto', 'Sem cor'])
  // Os números do pedido (Celular): só "Sem cor" = 8 linhas; só "Vermelho" = 3 linhas.
  const semCor = Array.from({ length: 8 }, (_, i) => linha(`s${i}`, `sem ${i}`, [], { [`a${i}`]: null }))
  const vermelhas = Array.from({ length: 3 }, (_, i) => linha(`v${i}`, `vermelha ${i}`, ['Preto', 'Vermelho'], { [`b${i}`]: 'Vermelho', [`c${i}`]: 'Preto' }))
  const outras = Array.from({ length: 20 }, (_, i) => linha(`o${i}`, `outra ${i}`, ['Azul'], { [`d${i}`]: 'Azul' }))
  const h = montarFiltros([...semCor, ...vermelhas, ...outras])
  so(h, h.SEM_COR)
  assert.equal(h.filteredGridProducts.value.length, 8)
  so(h, 'Vermelho')
  assert.equal(h.filteredGridProducts.value.length, 3)
  console.log('pricing-cor: opções e números do pedido ok')
}

// ---------- 3) Layout: o item Cor logo depois da Condição, à mostra por padrão, com "Filtrar"
const { COLUNAS_LAYOUT } = modulo(['LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
  'LARGURA_CONDICAO_VENDA', 'COLUNAS_LAYOUT'], {}, ['COLUNAS_LAYOUT'])
{
  const chaves = COLUNAS_LAYOUT.map((c) => c.chave)
  assert.equal(chaves.indexOf('cor'), chaves.indexOf('condicao') + 1, 'Cor logo depois da Condição')
  assert.deepEqual(COLUNAS_LAYOUT.find((c) => c.chave === 'cor'), { chave: 'cor', rotulo: 'Cor', largura: 240 })
  const ocultos = {
    ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false), ocultarReposicao: ref(false),
    ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false), ocultarCondicaoVenda: ref(false),
  }
  for (const dept of ['celular', 'eletro', 'mala']) {
    const colunasOcultas = ref(new Set())
    const m = modulo(['ehColunaKit', 'colunasDoLayout', 'itensLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'mostrarColunaLayout'], {
      ...ocultos, department: ref(dept), isAdmin: ref(true), filtroKitExiste: ref(false), colunasOrdenadas: ref(COLUNAS_LAYOUT),
      gruposDoLayout: ref([]), colunasOcultas,
    }, ['itensLayout', 'colunaLayoutVisivel', 'mostrarColunaLayout'])
    const rotulos = m.itensLayout.value.map((i) => i.rotulo)
    assert.equal(rotulos[rotulos.indexOf('Condição') + 1], 'Cor', `${dept}: logo depois da Condição`)
    assert.deepEqual(m.itensLayout.value.find((i) => i.chave === 'cor'), { chave: 'cor', rotulo: 'Cor', coluna: true, filtro: 'cor', ordem: 'cor' })
    assert.equal(m.colunaLayoutVisivel('cor'), true, 'aparece por padrão (o Layout salvo de antes não a tem escondida)')
    m.mostrarColunaLayout('cor', false)
    assert.equal(m.colunaLayoutVisivel('cor'), false)
    assert.deepEqual([...colunasOcultas.value], ['cor'], 'lembrada na lista das escondidas (precos.colunasOcultas)')
  }
  // Layout com ordem salva (M-476): a Cor entra logo depois da Condição, onde ela estiver.
  const guardada = lib.moverColuna(chaves.filter((c) => c !== 'cor'), 'condicao', 'estoque')
  const lida = lib.lerOrdem(JSON.stringify(guardada), chaves)
  assert.equal(lida[lida.indexOf('condicao') + 1], 'cor')
  assert.equal(lida[lida.indexOf('cor') + 1], 'estoque')
  console.log('pricing-cor: Layout ok')
}

// ---------- 4) colunas fixas: 240px exatos, as da direita andam 240px
{
  // Mala; Código e as do cadastro escondidos (a posição delas: pricing-colunas-m528.cjs).
  const montar = (ocultas) => modulo(['LARGURA_PRODUTO', 'larguraDescricao', 'LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO',
    'LARGURA_CATEGORIA_VENDA', 'LARGURA_CONDICAO_VENDA', 'ehColunaKit', 'numeroDaColunaKit', 'colunasDoLayout',
    'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'colunasNaGrade', 'ESPACO_GRUPO', 'colunasComEspaco', 'colunasFixas', 'colunaFixaPorChave',
    'COLUNAS_LARGURA_EXATA', 'estiloFixa'], {
    ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false), ocultarReposicao: ref(false),
    ocultarModelo: ref(true), ocultarCategoriaVenda: ref(true), ocultarCondicaoVenda: ref(true), isAdmin: ref(true),
    department: ref('mala'), kitsMarcadosFiltro: ref(null), fixasSoltas: ref(false), colunasOrdenadas: ref(COLUNAS_LAYOUT),
    colunasOcultas: ref(new Set(ocultas)),
  }, ['colunasFixas', 'estiloFixa'])
  const CADASTRO = ['codigo', 'comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia', 'centroCusto', 'categoria']
  const pos = (m) => m.colunasFixas.value.map((c) => `${c.chave}@${c.left}`)
  const com = montar(CADASTRO)
  assert.deepEqual(pos(com).slice(0, 4), ['produto@0', 'condicao@216', 'cor@288', 'estoque@528'])
  assert.deepEqual(com.estiloFixa('cor'), { left: '288px', minWidth: '240px', width: '240px', maxWidth: '240px' }, 'largura exata')
  const sem = montar([...CADASTRO, 'cor'])
  assert.deepEqual(pos(sem).slice(0, 3), ['produto@0', 'condicao@216', 'estoque@288'], 'escondida: as da direita encostam')
  assert.deepEqual(sem.estiloFixa('cor'), {})
  console.log('pricing-cor: colunas fixas ok')
}

// ---------- 5) Excel: "Cor" depois de "Condição", o texto da tela ("—" sem cor), seguindo o Layout e os filtros
{
  const rodar = (ocultas = []) => {
    let csv = ''
    const m = modulo(['textoCondicao', 'textoCor', 'textoModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'ehColunaKit',
      'numeroDaColunaKit', 'colunasDoLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'codigosDaLinha', ...NOMES_CADASTRO, 'textoCatalogo',
      'textoExcelDaColuna', 'handleExportExcel'], {
      ocultarCondicao: ref(false), ocultarEstoque: ref(true), ocultar7d: ref(true), ocultar30d: ref(true), ocultarReposicao: ref(true),
      ocultarModelo: ref(true), ocultarCategoriaVenda: ref(true), ocultarCondicaoVenda: ref(true),
      colunasOrdenadas: ref(COLUNAS_LAYOUT), isAdmin: ref(true), department: ref('celular'),
      colunasOcultas: ref(new Set(['codigo', 'comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia',
        'centroCusto', 'categoria', 'kit2', 'kit3', 'kit4', 'kit5', 'kit6', 'kit7', 'kit8', 'catalogo', ...ocultas])),
      // As linhas da tela (os filtros do Layout já aplicados): aqui sem a A17.
      grid: ref({ products: TODAS, cadastro_erp_lido: true }), filteredGridProducts: ref([S7, F112, SEM]), gridAccountsOrdenadas: ref([]),
      gruposOrdenados: ref([]), contasNaOrdemDoLayout: () => [], estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
      stockMap: ref({}), salesMap7d: ref({}), salesMap30d: ref({}), reposicaoDe: () => null, nomeColuna: (a) => a.name, rotuloTipo: () => '',
      cellOf: () => ({ price: null }), isoToday: () => '2026-12-06',
      Blob: class { constructor(partes) { csv = partes.join('') } },
      URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
      document: { createElement: () => ({ click() {} }) },
    }, ['handleExportExcel'])
    m.handleExportExcel()
    return csv.slice(1).split('\n').map((l) => l.slice(1, -1).split('","'))
  }
  const [cab, l1, l2, l3, l4] = rodar()
  assert.deepEqual(cab, ['SKU', 'Descrição', 'Condição', 'Cor', 'Kit1'])
  assert.deepEqual(l1.slice(2, 4), ['Novo', 'Cinza, Dourado, Preto'])
  assert.deepEqual(l2.slice(2, 4), ['Novo', 'Azul, Laranja, Preto, Verde, Vermelho'], 'a vírgula das cores fica dentro das aspas')
  assert.deepEqual(l3.slice(2, 4), ['Novo', '—'], 'sem cor: "—", como a tela')
  assert.equal(l4, undefined, 'só as linhas da tela (filtros)')
  const [cabSem] = rodar(['cor'])
  assert.deepEqual(cabSem, ['SKU', 'Descrição', 'Condição', 'Kit1'], 'escondida no Layout: fora do Excel')
  console.log('pricing-cor: Excel ok')
}

// ---------- 6) o servidor de antes e o filtro no lugar certo
{
  assert.match(declaracao('passaFiltrosLayout'), /passaFiltroDeNomes\('cor', chavesCorDaLinha\(prod\)\)/)
  assert.match(setup, /const FILTROS_LINHA: FiltroLinha\[\] = \['condicao', 'cor', /)
  assert.match(setup, /const COLUNAS_LARGURA_EXATA = new Set\(\['produto', 'codigo', 'condicao', 'cor', /)
  assert.match(setup, /case 'cor': return textoCor\(p\)/)
  // A Cor não entra no envio nem na busca (só filtra o que a tela mostra).
  for (const nome of ['produtosDaBusca', 'enviarPrecoDasContas', 'executarAtualizar']) {
    assert.doesNotMatch(declaracao(nome), /chavesCorDaLinha|cores_por_codigo|textoCor/, `${nome} não olha a Cor`)
  }
  console.log('pricing-cor: filtro no lugar ok')
}

// ---------- 7) template: cabeçalho e célula
{
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
  const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
  const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')
  const cab = semComentarios(tabela.slice(tabela.indexOf('<thead'), tabela.indexOf('</thead>')))
  const corpo = semComentarios(tabela.slice(tabela.indexOf('<tbody')))
  const thCond = cab.indexOf('>Condição</th>')
  const thCor = cab.indexOf('>Cor</th>')
  assert.ok(thCond > 0 && thCor > thCond, 'o th da Cor depois do da Condição')
  const th = cab.slice(cab.lastIndexOf('<th', thCor), thCor)
  for (const c of [`v-else-if="col.chave === 'cor'"`, 'sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30',
    ":style=\"estiloFixa('cor')\"", 'data-coluna="cor"',
    'title="Cor do produto, a mesma do Produtos 2. Linha com mais de um código mostra todas, em ordem alfabética; passe o mouse na célula para ver a de cada código."']) {
    assert.ok(th.includes(c), `th da Cor: ${c}`)
  }
  const iTd = corpo.indexOf('{{ textoCor(prod) }}')
  assert.ok(iTd > 0)
  const td = corpo.slice(corpo.lastIndexOf('<td', iTd), iTd)
  for (const c of [`v-else-if="col.chave === 'cor'"`, 'class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"',
    ":style=\"estiloFixa('cor')\"", ':title="tituloCor(prod)"', 'data-coluna="cor"', '<div class="w-[232px] truncate">']) {
    assert.ok(td.includes(c), `td da Cor: ${c}`)
  }
  assert.doesNotMatch(td, /border-l|font-bold|font-bold|rounded/, 'mesma letra da Condição, sem selo')
  assert.ok(corpo.indexOf('{{ textoCondicao(prod) }}') < iTd, 'a célula depois da Condição')
  // A lista de cores do Filtrar rola (na Mala passa de 20 cores).
  assert.match(tabela, /:class="sub === 'modelo' \|\| sub === 'cor' \|\| ehFiltroPorValor\(sub\) \? 'max-h-\[120px\] overflow-y-auto' : ''"/)
  console.log('pricing-cor: template ok')
}

// ---------- 8) o SFC inteiro compila; nenhum caractere invisível
{
  const invisiveis = [...texto].filter((ch) => /[\p{Cf}\p{Co}\p{Cn}]/u.test(ch) || (/\p{Cc}/u.test(ch) && ch !== '\n' && ch !== '\t'))
  assert.deepEqual(invisiveis.map((c) => c.codePointAt(0).toString(16)), [])
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['textoCor', 'tituloCor', 'opcoesDoFiltro', 'filtroLinhaLigado']) assert.ok(script.bindings[b], `${b} exposto ao template`)
}
console.log('pricing-cor: ok')
