// Run from apps/web: node tests/pricing-colunas-cadastro.cjs
// Tabela de Preços — M-289 (02/12/2026): título "Descrição" (era "Produto") e as
// colunas fixas Produto modelo (112px), Categoria de venda (100px) e Condição de
// venda (88px, só administrador) logo depois da Condição, com caixinha e
// "Filtrar" no Layout, no Excel e na Ajuda. Valor só do /grid (M-288). Executa
// as funções e computeds reais da página (sem API nem DOM) com os números do
// pedido (Celular 46 linhas, Mala 39), confere o template e compila o SFC.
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
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })
function modulo(nomes, ctx, expor, extra = '') {
  ctx = { fixasSoltas: ref(false), ...ctx } // tela larga (a estreita: pricing-fixas-tela-estreita.cjs)
  const chaves = ['ref', 'computed', ...Object.keys(ctx)]
  const corpo = nomes.map(declaracao).join('\n')
  return new Function(...chaves, `${corpo}\n${extra}\nreturn { ${expor.join(', ')} }`)(ref, computed, ...Object.values(ctx))
}

// ---------- 0) nenhum caractere invisível (o robô de Mudanças recusa)
{
  const invisiveis = [...texto].filter((ch) => /[\p{Cf}\p{Co}\p{Cn}]/u.test(ch) || (/\p{Cc}/u.test(ch) && ch !== '\n' && ch !== '\t'))
  assert.deepEqual(invisiveis.map((c) => c.codePointAt(0).toString(16)), [], 'sem caractere invisível no [tab].vue')
}

// M-476 (04/12/2026): as colunas do menu Layout na ordem de fábrica (a ordem mudada: pricing-ordem-colunas.cjs).
const { COLUNAS_LAYOUT } = modulo(['LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
  'LARGURA_CONDICAO_VENDA', 'COLUNAS_LAYOUT'], {}, ['COLUNAS_LAYOUT'])
const colunasOrdenadas = ref(COLUNAS_LAYOUT)

// ---------- 1) texto e dica das células (vários com ", "; vazio e /grid sem o campo = "—")
{
  const m = modulo(['textoModelo', 'tituloModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'tituloCondicaoVenda'], {},
    ['textoModelo', 'tituloModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'tituloCondicaoVenda'])
  // Produto modelo
  assert.equal(m.textoModelo({ modelo_nomes: ['M1 Listrada'] }), 'M1 Listrada')
  assert.equal(m.textoModelo({ modelo_nomes: ['M1 Listrada', 'M2 Lisa', 'M4 Losangulo'] }), 'M1 Listrada, M2 Lisa, M4 Losangulo')
  assert.equal(m.textoModelo({ modelo_nomes: [] }), '—')
  assert.equal(m.textoModelo({}), '—', '/grid sem o campo')
  assert.equal(m.tituloModelo({ modelo_codigos: [{ codigo: 'dg019', nomes: ['M1 Listrada'] }, { codigo: 'dg020', nomes: [] }] }),
    'dg019: M1 Listrada; dg020: —')
  assert.equal(m.tituloModelo({ modelo_codigos: [{ codigo: 'ab12', nomes: ['M1 Listrada', 'M2 Lisa'] }] }), 'ab12: M1 Listrada, M2 Lisa')
  assert.equal(m.tituloModelo({}), '—')
  // Categoria de venda: o nome (inteiro na dica, que é o mesmo texto)
  assert.equal(m.textoCategoriaVenda({ categoria_venda: 'mala despacho' }), 'mala despacho')
  assert.equal(m.textoCategoriaVenda({ categoria_venda: null }), '—')
  assert.equal(m.textoCategoriaVenda({}), '—')
  // Condição de venda
  assert.equal(m.textoCondicaoVenda({ condicao_venda_resumos: ['até 31/12 · piso 5%'] }), 'até 31/12 · piso 5%')
  assert.equal(m.textoCondicaoVenda({ condicao_venda_resumos: ['até 31/12 · piso 5%', 'piso 8%'] }), 'até 31/12 · piso 5%, piso 8%')
  assert.equal(m.textoCondicaoVenda({ condicao_venda_resumos: [] }), '—')
  assert.equal(m.textoCondicaoVenda({}), '—')
  // A dica por código: os códigos da linha (condicao_codigos/modelo_codigos), "—" nos sem condição que vale.
  assert.equal(m.tituloCondicaoVenda({
    condicao_codigos: [{ codigo: 'dg019', nomes: ['Novo'] }, { codigo: 'dg020', nomes: [] }],
    modelo_codigos: [{ codigo: 'dg019', nomes: [] }, { codigo: 'dg020', nomes: [] }],
    condicao_venda_codigos: [{ codigo: 'dg019', resumo: 'até 31/12 · piso 5%' }],
  }), 'dg019: até 31/12 · piso 5%; dg020: —')
  assert.equal(m.tituloCondicaoVenda({ condicao_venda_codigos: [{ codigo: 'dg019', resumo: 'piso 8%' }] }), 'dg019: piso 8%')
  assert.equal(m.tituloCondicaoVenda({ modelo_codigos: [{ codigo: 'dg019', nomes: [] }] }), 'dg019: —')
  assert.equal(m.tituloCondicaoVenda({}), '—')
  console.log('pricing-colunas-cadastro: texto e dica ok')
}

// ---------- 2) colunas fixas: ordem, posição, largura travada e colspan com coluna escondida
const ocultos = (o = {}) => ({
  ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false),
  ocultarReposicao: ref(false), ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false),
  ocultarCondicaoVenda: ref(false), ...Object.fromEntries(Object.entries(o).map(([k, v]) => [k, ref(v)])),
})
// M-528 (06/12/2026): Código e as colunas do cadastro (aqui escondidas: a posição delas está em
// pricing-colunas-m528.cjs) e um custo de kit por coluna (aqui só o kit 1 à vista).
// M-547 (06/12/2026): a Cor também escondida aqui (o teste dela é o pricing-cor.cjs).
const NOVAS_M528 = ['codigo', 'comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia', 'centroCusto', 'categoria',
  'cor']
const SO_KIT1 = ['kit2', 'kit3', 'kit4', 'kit5', 'kit6', 'kit7', 'kit8']
{
  const montar = ({ admin = true, dept = 'celular', ...oc } = {}) => modulo(
    ['LARGURA_PRODUTO', 'larguraDescricao', 'LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
      'LARGURA_CONDICAO_VENDA', 'ehColunaKit', 'numeroDaColunaKit', 'colunasDoLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel',
      'colunasNaGrade', 'ESPACO_GRUPO', 'colunasComEspaco', 'colunasFixas', 'colunaFixaPorChave', 'COLUNAS_LARGURA_EXATA', 'estiloFixa'],
    {
      ...ocultos(oc), colunasOrdenadas, isAdmin: ref(admin), department: ref(dept),
      colunasOcultas: ref(new Set([...NOVAS_M528, ...SO_KIT1])), kitsMarcadosFiltro: ref(null),
    },
    ['colunasFixas', 'estiloFixa'],
  )
  const pos = (m) => m.colunasFixas.value.map((c) => `${c.chave}@${c.left}`)
  // Administrador: Descrição (antes Produto, chave produto) · Condição · Produto modelo · Categoria de venda · Condição de venda · Estoque…
  const adm = montar()
  // M-529 (06/12/2026): o Catálogo (digitado na grade) logo depois do último kit à vista, 64px.
  assert.deepEqual(pos(adm), ['produto@0', 'condicao@216', 'modelo@288', 'categoriaVenda@400', 'condicaoVenda@500', 'estoque@588',
    'v7@644', 'v30@700', 'reposicao@756', 'kit1@820', 'catalogo@876'])
  assert.deepEqual(adm.estiloFixa('catalogo'), { left: '876px', minWidth: '64px' })
  // Largura travada (mínima = máxima), como a Condição.
  assert.deepEqual(adm.estiloFixa('modelo'), { left: '288px', minWidth: '112px', width: '112px', maxWidth: '112px' })
  assert.deepEqual(adm.estiloFixa('categoriaVenda'), { left: '400px', minWidth: '100px', width: '100px', maxWidth: '100px' })
  assert.deepEqual(adm.estiloFixa('condicaoVenda'), { left: '500px', minWidth: '88px', width: '88px', maxWidth: '88px' })
  assert.deepEqual(adm.estiloFixa('estoque'), { left: '588px', minWidth: '56px' }, 'a largura das outras não muda')
  // Equipe: sem a Condição de venda (mesmo com a caixa lembrada marcada).
  const equipe = montar({ admin: false })
  assert.deepEqual(pos(equipe), ['produto@0', 'condicao@216', 'modelo@288', 'categoriaVenda@400', 'estoque@500', 'v7@556', 'v30@612',
    'reposicao@668', 'kit1@732', 'catalogo@788'])
  assert.deepEqual(equipe.estiloFixa('condicaoVenda'), {})
  // Coluna escondida: as da direita encostam; o colspan (colunasFixas.length) conta só as visíveis.
  const semModelo = montar({ ocultarModelo: true })
  assert.deepEqual(pos(semModelo).slice(0, 4), ['produto@0', 'condicao@216', 'categoriaVenda@288', 'condicaoVenda@388'])
  assert.equal(semModelo.colunasFixas.value.length, adm.colunasFixas.value.length - 1)
  const semTres = montar({ ocultarModelo: true, ocultarCategoriaVenda: true, ocultarCondicaoVenda: true })
  assert.deepEqual(pos(semTres).slice(0, 3), ['produto@0', 'condicao@216', 'estoque@288'], 'sem as três: como antes da M-289')
  assert.equal(semTres.colunasFixas.value.length, adm.colunasFixas.value.length - 3)
  const semCondicao = montar({ ocultarCondicao: true, ocultarCategoriaVenda: true })
  assert.deepEqual(pos(semCondicao).slice(0, 3), ['produto@0', 'modelo@216', 'condicaoVenda@328'])
  // Mala e Eletro: as três também (custo e, M-529, o Catálogo logo depois dele, no fim).
  for (const dept of ['mala', 'eletro']) {
    assert.deepEqual(montar({ dept, ocultarEstoque: true, ocultar7d: true, ocultar30d: true, ocultarReposicao: true }).colunasFixas.value
      .map((c) => c.chave), ['produto', 'condicao', 'modelo', 'categoriaVenda', 'condicaoVenda', 'custo', 'catalogo'])
  }
  console.log('pricing-colunas-cadastro: colunas fixas ok')
}

// ---------- 3) Layout: itens na ordem da tabela (M-476; antes em A–Z), caixas lembradas, Condição de venda só ADM
{
  const o = ocultos()
  const department = ref('celular')
  const isAdmin = ref(true)
  const colunasOcultas = ref(new Set())
  const m = modulo(['ehColunaKit', 'colunasDoLayout', 'itensLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'mostrarColunaLayout',
    'marcarColunasLayout'],
  { ...o, department, isAdmin, filtroKitExiste: ref(false), colunasOrdenadas, gruposDoLayout: ref([]), colunasOcultas },
  ['itensLayout', 'colunaLayoutVisivel', 'mostrarColunaLayout', 'marcarColunasLayout'])
  const rotulos = () => m.itensLayout.value.map((i) => i.rotulo)
  // M-528 (06/12/2026): Código e as do cadastro entram no lugar pedido; um "kit N" por coluna.
  const CADASTRO = ['Comprimento real cm', 'Largura real cm', 'Altura real cm', 'Peso real kg', 'Certificado', 'Modelo do certificado',
    'Garantia meses', 'Centro de custo', 'Categoria']
  const KITS = ['kit 1', 'kit 2', 'kit 3', 'kit 4', 'kit 5', 'kit 6', 'kit 7', 'kit 8']
  // M-547: + Cor logo depois da Condição.
  assert.deepEqual(rotulos(), ['Código', 'Condição', 'Cor', 'Produto modelo', ...CADASTRO, 'Categoria de venda', 'Condição de venda', 'Estoque', '7d',
    '30d', 'Reposição', ...KITS, 'Catálogo', 'Pendências']) // M-529: + Catálogo
  for (const chave of ['modelo', 'categoriaVenda', 'condicaoVenda']) {
    const item = m.itensLayout.value.find((i) => i.chave === chave)
    assert.equal(item.coluna, true, `${chave}: caixinha`)
    assert.equal(item.filtro, chave, `${chave}: "Filtrar"`)
    assert.equal(m.colunaLayoutVisivel(chave), true, `${chave}: começa marcada`)
  }
  m.mostrarColunaLayout('modelo', false)
  assert.equal(o.ocultarModelo.value, true)
  m.mostrarColunaLayout('categoriaVenda', false)
  assert.equal(o.ocultarCategoriaVenda.value, true)
  m.mostrarColunaLayout('condicaoVenda', false)
  assert.equal(o.ocultarCondicaoVenda.value, true)
  m.marcarColunasLayout(true)
  assert.ok(Object.values(o).every((r) => r.value === false))
  assert.equal(colunasOcultas.value.size, 0)
  // Equipe: o item Condição de venda não existe (nem caixinha nem "Filtrar"); Limpar não mexe na caixa dela.
  isAdmin.value = false
  assert.deepEqual(rotulos(), ['Código', 'Condição', 'Cor', 'Produto modelo', ...CADASTRO, 'Categoria de venda', 'Estoque', '7d', '30d', 'Reposição',
    ...KITS, 'Catálogo', 'Pendências'])
  m.marcarColunasLayout(false)
  assert.equal(o.ocultarCondicaoVenda.value, false)
  assert.equal(o.ocultarModelo.value, true)
  assert.deepEqual([...colunasOcultas.value], ['codigo', 'cor', 'comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia',
    'centroCusto', 'categoria', 'kit1', 'kit2', 'kit3', 'kit4', 'kit5', 'kit6', 'kit7', 'kit8', 'catalogo'], 'as novas na lista das escondidas')
  m.marcarColunasLayout(true)
  // Mala/Eletro: sem os kits, com o Custo.
  isAdmin.value = true
  department.value = 'mala'
  assert.deepEqual(rotulos(), ['Código', 'Condição', 'Cor', 'Produto modelo', ...CADASTRO, 'Categoria de venda', 'Condição de venda', 'Estoque', '7d',
    '30d', 'Reposição', 'Custo', 'Catálogo', 'Pendências'])
  // Chaves novas, uma por coluna (precos.ocultar…), lidas e gravadas no onMounted.
  assert.match(setup, /const CHAVE_OCULTAR_MODELO = 'precos\.ocultarModelo'/)
  assert.match(setup, /const CHAVE_OCULTAR_CATEGORIA_VENDA = 'precos\.ocultarCategoriaVenda'/)
  assert.match(setup, /const CHAVE_OCULTAR_CONDICAO_VENDA = 'precos\.ocultarCondicaoVenda'/)
  for (const [r, c] of [['ocultarModelo', 'CHAVE_OCULTAR_MODELO'], ['ocultarCategoriaVenda', 'CHAVE_OCULTAR_CATEGORIA_VENDA'],
    ['ocultarCondicaoVenda', 'CHAVE_OCULTAR_CONDICAO_VENDA']]) {
    assert.match(setup, new RegExp(`${r}\\.value = lerPreferencia\\(${c}\\) === '1'`))
    assert.match(setup, new RegExp(`watch\\(${r}, \\(v\\) => gravarPreferencia\\(${c}, v \\? '1' : '0'\\)\\)`))
  }
  console.log('pricing-colunas-cadastro: layout ok')
}

// ---------- 4) os filtros (Produto modelo, Categoria de venda, Condição de venda)
const linha = (id, { modelos = [], categoria = null, piso = null, nome = `linha ${id}` } = {}) =>
  ({ id, name: nome, sku: id, condicao_nomes: ['Novo'], modelo_nomes: modelos, categoria_venda: categoria, condicao_venda_piso: piso })
function montarFiltros(produtos, { modelos = [], categorias = [], admin = true, contas = [] } = {}) {
  const timers = []
  const enviados = []
  const ctx = {
    grid: ref({ products: produtos, condicoes_cadastradas: ['Avulso', 'Novo'], modelos_cadastrados: modelos, categorias_venda_cadastradas: categorias }),
    produtosDaBusca: ref(produtos),
    estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
    stockMap: ref({}), salesMap7d: ref({}), salesMap30d: ref({}), reposicaoDe: () => null,
    cartoes: ref(new Map()), gridAccounts: ref(contas),
    isAdmin: ref(admin),
    // O relógio de mentira dos 250 ms.
    setTimeout: (fn, ms) => { const t = { fn, ms, vivo: true }; timers.push(t); return t },
    clearTimeout: (t) => { if (t) t.vivo = false },
    // O envio em lote (Atualizar anúncio), como no pricing-layout-filtros.cjs.
    cellOf: () => ({ price: '100.00', source: 'computed' }),
    separarBloqueadas: (items) => ({ items, bloqueadas: 0 }),
    confirm: () => true,
    pushItemsBatch: async (items) => { enviados.push(...items.map((x) => `${x.pricing_product_id}::${x.pricing_account_id}`)) },
  }
  const m = modulo(
    ['SEM_CONDICAO', 'SEM_COR', 'EM_BRANCO', 'OPCAO_EM_BRANCO', 'filtrosLinhas', 'filtrosMaiorQue', 'filtroLayoutAberto', 'OPCAO_MAIOR_QUE',
      'OPCOES_ESTOQUE', 'OPCOES_VENDAS', 'OPCOES_PENDENCIAS', 'opcoesFiltroCondicao', 'opcoesFiltroCor', 'ordenarNomes', 'opcoesFiltroModelo',
      'opcoesFiltroCategoriaVenda', 'LIMITE_BUSCA_MODELO', 'buscaFiltroModelo', 'temBuscaFiltroModelo', 'semAcento', 'opcoesNaCaixa',
      'ESPERA_PISO_CONDICAO_VENDA', 'textoPisoCondicaoVenda', 'pisoCondicaoVendaAplicado', 'timerPisoCondicaoVenda',
      'definirPisoCondicaoVenda', 'numeroPisoCondicaoVenda', 'pisoCondicaoVendaFiltro', 'opcoesDoFiltro', 'desmarcadasDoFiltro',
      'opcaoFiltroMarcada', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'FILTROS_LINHA', 'filtroLayoutLigado',
      'alternarFiltroLayoutAberto', 'zerarFiltrosLinhas', 'textoMaiorQue', 'definirMaiorQue', 'numeroMaiorQue', 'valorDaLinha',
      'passaFiltroNumero', 'temPendencia', 'chavesCondicaoDaLinha', 'linhaTemCodigoSemCor', 'chavesCorDaLinha', 'chavesModeloDaLinha',
      'chavesCategoriaVendaDaLinha', 'passaFiltroDeNomes', 'passaFiltroCondicaoVenda',
      // M-528 (06/12/2026): os filtros por valor (Código, as do cadastro, kits, custo e grupos de contas).
      'ehColunaKit', 'CAMPO_DO_CADASTRO', 'ehColunaCadastro', 'ehFiltroPorValor', 'filtrosDaCaixa', 'codigosDaLinha', 'numeroBr',
      'campoDoCadastro', 'textoDoCadastro', 'textoCatalogo', 'chavesPorValor', 'numeroDoValor', 'ordenarValores', 'opcoesPorValorCalculadas',
      'opcoesPorValor', 'filtrosPorValorLigados', 'buscaFiltroValor', 'temBuscaFiltroValor',
      'passaFiltrosLayout', 'produtosDaBuscaOrdenados', 'filteredGridProducts', 'enviarPrecoDasContas'],
    { ...ctx, liveCellLabel: () => '—', contasPorGrupo: ref(new Map()) },
    ['opcoesDoFiltro', 'opcoesNaCaixa', 'temBuscaFiltroModelo', 'buscaFiltroModelo', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro',
      'opcaoFiltroMarcada', 'filtroLinhaLigado', 'filtroLayoutLigado', 'zerarFiltrosLinhas', 'filteredGridProducts', 'definirPisoCondicaoVenda',
      'textoPisoCondicaoVenda', 'numeroPisoCondicaoVenda', 'pisoCondicaoVendaFiltro', 'EM_BRANCO', 'enviarPrecoDasContas', 'ctx'],
    'const ctx = { produtosDaBusca, isAdmin, grid }',
  )
  // Passa o relógio: roda os timers vivos que venceram.
  const esperar = (ms) => {
    for (const t of timers.splice(0)) {
      if (!t.vivo) continue
      if (t.ms <= ms) t.fn()
      else { t.ms -= ms; timers.push(t) }
    }
  }
  return { ...m, esperar, timers, enviados }
}
const so = (f, item, ...marcadas) => {
  f.marcarTodasDoFiltro(item, false)
  for (const v of marcadas) f.marcarOpcaoFiltro(item, v, true)
}
const ids = (f) => f.filteredGridProducts.value.map((p) => p.id)
const n = (f) => f.filteredGridProducts.value.length

// Celular (02/12/2026): 46 linhas — regular 23, robusto 17, acessórios 6; cadastradas
// essas e "salvado"; sem modelos. Só "robusto" = 17 de 46.
{
  const prods = [
    ...Array.from({ length: 23 }, (_, i) => linha(`r${String(i).padStart(2, '0')}`, { categoria: 'regular' })),
    ...Array.from({ length: 17 }, (_, i) => linha(`b${String(i).padStart(2, '0')}`, { categoria: 'robusto' })),
    ...Array.from({ length: 6 }, (_, i) => linha(`a${i}`, { categoria: 'acessórios' })),
  ]
  const f = montarFiltros(prods, { categorias: ['acessórios', 'regular', 'robusto', 'salvado'] })
  // Opções: cadastradas + das linhas, A–Z; sem "(em branco)" (toda linha tem categoria).
  assert.deepEqual(f.opcoesDoFiltro('categoriaVenda').map((o) => o.label), ['acessórios', 'regular', 'robusto', 'salvado'])
  // Produto modelo sem modelos: só "(em branco)".
  assert.deepEqual(f.opcoesDoFiltro('modelo').map((o) => o.label), ['(em branco)'])
  assert.equal(f.temBuscaFiltroModelo.value, false)
  assert.equal(n(f), 46)
  assert.equal(f.filtroLayoutLigado.value, false, 'tudo marcado = sem filtro')
  so(f, 'categoriaVenda', 'robusto')
  assert.equal(n(f), 17)
  assert.equal(f.filtroLinhaLigado('categoriaVenda'), true, '"Filtro ligado"')
  assert.equal(f.filtroLayoutLigado.value, true, 'Layout cheio')
  so(f, 'categoriaVenda', 'salvado')
  assert.equal(n(f), 0)
  so(f, 'categoriaVenda')
  assert.equal(n(f), 0, 'nada marcado = nenhuma linha')
  f.marcarTodasDoFiltro('categoriaVenda', true)
  assert.equal(n(f), 46)
  assert.equal(f.filtroLayoutLigado.value, false)
  // Com a busca (e): só as 6 primeiras na busca e "robusto" = nenhuma.
  f.ctx.produtosDaBusca.value = prods.slice(0, 6)
  so(f, 'categoriaVenda', 'robusto')
  assert.equal(n(f), 0)
  f.ctx.produtosDaBusca.value = prods.slice(20, 30)
  assert.equal(n(f), 7)
  f.ctx.produtosDaBusca.value = prods
  // Troca de departamento: zera.
  f.zerarFiltrosLinhas()
  assert.equal(n(f), 46)
  console.log('pricing-colunas-cadastro: Categoria de venda (Celular) ok')
}

// Mala (02/12/2026): 39 linhas — mala bordo 18, mala despacho 11, Acessórios 8,
// frasqueira 2; 32 com modelo, 16 modelos. "ABS 12" tem M1 Listrada, M2 Lisa, M4
// Losangulo, M5 Mista e M6 Sorriso. ME1 + ME2 Executivo = 4 de 39; só "(em branco)" = 7.
const MODELOS_MALA = ['M1 Listrada', 'M2 Lisa', 'M3 Classic', 'M4 Losangulo', 'M5 Mista', 'M6 Sorriso', 'M7 Ondas', 'M8 Trama',
  'M9 Fosca', 'M10 Brilho', 'ME1', 'ME2 Executivo', 'Frasqueira Luxo', 'Ônix', 'abs Clássica', 'Zíper']
const prodsMala = (() => {
  const out = []
  // 32 com modelo: "ABS 12" com 5; 2 linhas de ME1, 2 de ME2 Executivo; o resto um modelo cada (M3…Zíper).
  out.push(linha('abs12', { modelos: ['M1 Listrada', 'M2 Lisa', 'M4 Losangulo', 'M5 Mista', 'M6 Sorriso'], categoria: 'frasqueira', piso: 5, nome: 'ABS 12' }))
  out.push(linha('me1a', { modelos: ['ME1'], categoria: 'mala bordo' }), linha('me1b', { modelos: ['ME1'], categoria: 'mala bordo' }))
  out.push(linha('me2a', { modelos: ['ME2 Executivo'], categoria: 'mala despacho', piso: 0 }),
    linha('me2b', { modelos: ['ME2 Executivo'], categoria: 'mala despacho', piso: 8 }))
  const outros = ['M3 Classic', 'M7 Ondas', 'M8 Trama', 'M9 Fosca', 'M10 Brilho', 'Frasqueira Luxo', 'Ônix', 'abs Clássica', 'Zíper']
  const cats = [...Array(16).fill('mala bordo'), ...Array(9).fill('mala despacho'), ...Array(1).fill('frasqueira')]
  for (let i = 0; i < 27; i++) {
    out.push(linha(`m${String(i).padStart(2, '0')}`, { modelos: [outros[i % outros.length]], categoria: cats[i] ?? 'Acessórios', piso: i === 3 ? 5.5 : null }))
  }
  // 7 sem modelo (Acessórios).
  for (let i = 0; i < 7; i++) out.push(linha(`s${i}`, { categoria: 'Acessórios' }))
  return out
})()
assert.equal(prodsMala.length, 39)
assert.equal(prodsMala.filter((p) => p.modelo_nomes.length).length, 32)
{
  const f = montarFiltros(prodsMala, { modelos: MODELOS_MALA, categorias: ['Acessórios', 'frasqueira', 'mala bordo', 'mala despacho'] })
  // Opções: A–Z sem olhar maiúscula nem acento, com o número na ordem (M2 antes de M10); "(em branco)" por último.
  assert.deepEqual(f.opcoesDoFiltro('modelo').map((o) => o.label), ['abs Clássica', 'Frasqueira Luxo', 'M1 Listrada', 'M2 Lisa', 'M3 Classic',
    'M4 Losangulo', 'M5 Mista', 'M6 Sorriso', 'M7 Ondas', 'M8 Trama', 'M9 Fosca', 'M10 Brilho', 'ME1', 'ME2 Executivo', 'Ônix', 'Zíper',
    '(em branco)'])
  assert.equal(f.opcoesDoFiltro('modelo').length, 17, '16 modelos + (em branco)')
  // ME1 + ME2 Executivo = 4 de 39.
  so(f, 'modelo', 'ME1', 'ME2 Executivo')
  assert.equal(n(f), 4)
  // Só "(em branco)" = 7.
  so(f, 'modelo', f.EM_BRANCO)
  assert.equal(n(f), 7)
  // "ABS 12" passa por qualquer um dos seus 5 modelos.
  so(f, 'modelo', 'M6 Sorriso')
  assert.deepEqual(ids(f), ['abs12'])
  // Juntos (e): Produto modelo ME1/ME2 E Categoria "mala despacho" = 2.
  so(f, 'modelo', 'ME1', 'ME2 Executivo')
  so(f, 'categoriaVenda', 'mala despacho')
  assert.equal(n(f), 2)
  // E com a busca.
  f.ctx.produtosDaBusca.value = prodsMala.filter((p) => p.id !== 'me2b')
  assert.equal(n(f), 1)
  f.ctx.produtosDaBusca.value = prodsMala
  f.zerarFiltrosLinhas()
  assert.equal(n(f), 39)

  // "Buscar modelo…" com mais de 8 nomes: só esconde nomes (ignora maiúscula e acento).
  assert.equal(f.temBuscaFiltroModelo.value, true)
  f.buscaFiltroModelo.value = 'ONIX'
  assert.deepEqual(f.opcoesNaCaixa('modelo').map((o) => o.label), ['Ônix', '(em branco)'])
  f.buscaFiltroModelo.value = 'classica'
  assert.deepEqual(f.opcoesNaCaixa('modelo').map((o) => o.label), ['abs Clássica', '(em branco)'])
  f.buscaFiltroModelo.value = 'm1'
  assert.deepEqual(f.opcoesNaCaixa('modelo').map((o) => o.label), ['M1 Listrada', 'M10 Brilho', '(em branco)'])
  // 02/12/2026 (revisão TELAS-2): a faixa de acentos do semAcento vai com escape
  // (̀-ͯ), como o resto da página; o acento solto no código some no
  // editor e estraga sem aviso. Nenhum caractere combinante solto no arquivo.
  const semAcentoJs = declaracao('semAcento')
  assert.ok(semAcentoJs.includes('/[\\u0300-\\u036f]/g'), 'semAcento com a faixa escrita com escape')
  assert.equal(/\p{Mn}/u.test(texto), false, 'nenhum acento solto (caractere combinante) na página')
  const semAcento = new Function(`${semAcentoJs}; return semAcento`)()
  assert.equal(semAcento('M4 Losângulo ÔNIX Clássica'), 'm4 losangulo onix classica')
  assert.equal(n(f), 39, 'a busca do menu não filtra as linhas')
  assert.equal(f.filtroLinhaLigado('modelo'), false)
  // Limpar vale também para os escondidos: nenhuma linha; Marcar todas volta tudo.
  f.marcarTodasDoFiltro('modelo', false)
  assert.equal(n(f), 0)
  assert.equal(f.opcaoFiltroMarcada('modelo', 'ME1'), false, 'ME1 (escondido) também desmarcado')
  f.marcarTodasDoFiltro('modelo', true)
  assert.equal(n(f), 39)
  // A busca não mexe nas outras caixas (Categoria não tem busca).
  assert.equal(f.opcoesNaCaixa('categoriaVenda').length, f.opcoesDoFiltro('categoriaVenda').length)
  // Zerar (troca de departamento) limpa a busca.
  f.zerarFiltrosLinhas()
  assert.equal(f.buscaFiltroModelo.value, '')
  // Com até 8 nomes, sem busca (e a busca guardada não esconde nada).
  const g = montarFiltros([linha('x', { modelos: ['M1'] })], { modelos: ['M2', 'M3'] })
  assert.equal(g.temBuscaFiltroModelo.value, false)
  g.buscaFiltroModelo.value = 'zzz'
  assert.equal(g.opcoesNaCaixa('modelo').length, 4)
  console.log('pricing-colunas-cadastro: Produto modelo (Mala) ok')
}

// Categoria: inativa no meio (só nas linhas) entra; "(em branco)" só se alguma linha não tiver.
{
  const prods = [linha('a', { categoria: 'regular' }), linha('b', { categoria: 'antiga (inativa)' }), linha('c'), linha('d', { categoria: 'Kit 10' }),
    linha('e', { categoria: 'Kit 2' })]
  const f = montarFiltros(prods, { categorias: ['regular', 'Kit 2', 'Kit 10', 'Ácido'] })
  assert.deepEqual(f.opcoesDoFiltro('categoriaVenda').map((o) => o.label), ['Ácido', 'antiga (inativa)', 'Kit 2', 'Kit 10', 'regular', '(em branco)'])
  so(f, 'categoriaVenda', f.EM_BRANCO)
  assert.deepEqual(ids(f), ['c'])
  so(f, 'categoriaVenda', 'antiga (inativa)', 'Kit 2')
  assert.deepEqual(ids(f).sort(), ['b', 'e'])
  // /grid sem os campos (servidor antigo): tudo em branco, sem erro.
  const velho = montarFiltros([{ id: 'v1', name: 'v1', sku: 'v1' }, { id: 'v2', name: 'v2', sku: 'v2' }])
  assert.deepEqual(velho.opcoesDoFiltro('categoriaVenda').map((o) => o.label), ['(em branco)'])
  assert.deepEqual(velho.opcoesDoFiltro('modelo').map((o) => o.label), ['(em branco)'])
  so(velho, 'modelo', velho.EM_BRANCO)
  assert.equal(n(velho), 2)
  so(velho, 'modelo')
  assert.equal(n(velho), 0)
  console.log('pricing-colunas-cadastro: Categoria de venda ok')
}

// Condição de venda: "margem a partir de [ ] %" — o número, 250 ms depois.
{
  const f = montarFiltros(prodsMala)
  // O texto do campo vira número: "5,5", "5.5", "5%"; vazio ou texto = sem filtro.
  assert.equal(f.numeroPisoCondicaoVenda('5'), 5)
  assert.equal(f.numeroPisoCondicaoVenda('5,5'), 5.5)
  assert.equal(f.numeroPisoCondicaoVenda('5.5'), 5.5)
  assert.equal(f.numeroPisoCondicaoVenda('5%'), 5)
  assert.equal(f.numeroPisoCondicaoVenda(' 5,5 % '), 5.5)
  assert.equal(f.numeroPisoCondicaoVenda('0'), 0)
  assert.equal(f.numeroPisoCondicaoVenda(''), null)
  assert.equal(f.numeroPisoCondicaoVenda('   '), null)
  assert.equal(f.numeroPisoCondicaoVenda('abc'), null)
  assert.equal(f.numeroPisoCondicaoVenda('5x'), null)
  assert.equal(f.numeroPisoCondicaoVenda('-1'), null)
  // Pisos da Mala de teste: abs12 5, me2a 0, me2b 8, m03 5,5; o resto sem piso.
  const comPiso = (min) => f.definirPisoCondicaoVenda(min)
  comPiso('5')
  assert.equal(f.textoPisoCondicaoVenda.value, '5', 'o campo mostra na hora')
  assert.equal(n(f), 39, 'antes dos 250 ms nada muda')
  assert.equal(f.filtroLinhaLigado('condicaoVenda'), false)
  f.esperar(249)
  assert.equal(n(f), 39)
  f.esperar(1)
  assert.deepEqual(ids(f).sort(), ['abs12', 'm03', 'me2b'], '≥ 5 (o 5 entra)')
  assert.equal(f.filtroLinhaLigado('condicaoVenda'), true, '"Filtro ligado"')
  assert.equal(f.filtroLayoutLigado.value, true, 'Layout cheio com número também')
  // Cada tecla recomeça a espera.
  comPiso('5,'); f.esperar(200); comPiso('5,5'); f.esperar(200)
  assert.deepEqual(ids(f).sort(), ['abs12', 'm03', 'me2b'], 'ainda o 5')
  f.esperar(50)
  assert.deepEqual(ids(f).sort(), ['m03', 'me2b'], '≥ 5,5')
  comPiso('5.5'); f.esperar(250)
  assert.deepEqual(ids(f).sort(), ['m03', 'me2b'])
  comPiso('8%'); f.esperar(250)
  assert.deepEqual(ids(f), ['me2b'])
  // "0" = as linhas com piso (0 é piso).
  comPiso('0'); f.esperar(250)
  assert.deepEqual(ids(f).sort(), ['abs12', 'm03', 'me2a', 'me2b'])
  // Vazio e texto = sem filtro.
  comPiso(''); f.esperar(250)
  assert.equal(n(f), 39)
  assert.equal(f.filtroLinhaLigado('condicaoVenda'), false)
  comPiso('abc'); f.esperar(250)
  assert.equal(n(f), 39)
  assert.equal(f.filtroLayoutLigado.value, false)
  // Junto com o Produto modelo (e).
  comPiso('5'); f.esperar(250)
  so(f, 'modelo', 'ME2 Executivo')
  assert.deepEqual(ids(f), ['me2b'])
  // Zerar (troca de departamento): campo vazio, sem filtro, timer pendente cancelado.
  comPiso('1')
  f.zerarFiltrosLinhas()
  f.esperar(250)
  assert.equal(f.textoPisoCondicaoVenda.value, '')
  assert.equal(n(f), 39)
  // Piso que chega como texto ("5.00") também conta.
  const t = montarFiltros([linha('a', { piso: '5.00' }), linha('b', { piso: '4.99' })])
  t.definirPisoCondicaoVenda('5'); t.esperar(250)
  assert.deepEqual(ids(t), ['a'])
  console.log('pricing-colunas-cadastro: Condição de venda ok')
}

// Equipe (não ADM): o número não filtra (o filtro não existe para ela).
{
  const f = montarFiltros(prodsMala, { admin: false })
  f.definirPisoCondicaoVenda('5'); f.esperar(250)
  assert.equal(f.pisoCondicaoVendaFiltro.value, null)
  assert.equal(f.filtroLinhaLigado('condicaoVenda'), false)
  assert.equal(n(f), 39)
  // Produto modelo e Categoria de venda: todos.
  so(f, 'modelo', 'ME1')
  assert.equal(n(f), 2)
  console.log('pricing-colunas-cadastro: equipe ok')
}

// O "Atualizar anúncio" (envio em lote) não segue os filtros do Layout: envio igual com filtro ligado.
;(async () => {
  const contas = [{ id: 'kia' }, { id: 'fiore' }]
  const f = montarFiltros(prodsMala, { contas })
  await f.enviarPrecoDasContas(['kia', 'fiore'])
  const semFiltro = f.enviados.slice()
  assert.equal(semFiltro.length, 78)
  f.enviados.length = 0
  so(f, 'modelo', 'ME1')
  so(f, 'categoriaVenda', 'mala bordo')
  f.definirPisoCondicaoVenda('5'); f.esperar(250)
  assert.equal(n(f), 0)
  await f.enviarPrecoDasContas(['kia', 'fiore'])
  assert.deepEqual(f.enviados, semFiltro, 'as mesmas células, na mesma ordem')
  console.log('pricing-colunas-cadastro: envio igual com filtro ligado ok')
})().catch((e) => { console.error(e); process.exit(1) })

// Os filtros novos entram em passaFiltrosLayout, não na busca nem no Atualizar.
{
  assert.match(declaracao('passaFiltrosLayout'), /passaFiltroDeNomes\('modelo', chavesModeloDaLinha\(prod\)\)/)
  assert.match(declaracao('passaFiltrosLayout'), /passaFiltroDeNomes\('categoriaVenda', chavesCategoriaVendaDaLinha\(prod\)\)/)
  assert.match(declaracao('passaFiltrosLayout'), /passaFiltroCondicaoVenda\(prod\)/)
  for (const nome of ['produtosDaBusca', 'produtosDaBuscaOrdenados', 'enviarPrecoDasContas', 'executarAtualizar']) {
    assert.doesNotMatch(declaracao(nome), /modelo|categoriaVenda|condicaoVenda|CondicaoVenda|passaFiltrosLayout/, `${nome} não olha os filtros novos`)
  }
  // Só na tela: não ficam lembrados.
  assert.doesNotMatch(setup, /(gravarPreferencia|localStorage)[^\n]*(buscaFiltroModelo|PisoCondicaoVenda)/)
}

// ---------- 5) Excel: as três depois de "Condição", texto da tela; Condição de venda só ADM.
// M-528 (06/12/2026): as colunas seguem o Layout (as escondidas não vão; aqui as novas escondidas).
{
  const rodar = (admin, ocultas = NOVAS_M528, semModelo = false) => {
    let conteudo = null
    const ctx = {
      colunasOrdenadas, ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false),
      ocultarReposicao: ref(false), ocultarModelo: ref(semModelo), ocultarCategoriaVenda: ref(false), ocultarCondicaoVenda: ref(false),
      colunasOcultas: ref(new Set(ocultas)), contasNaOrdemDoLayout: (accs) => accs,
      codigosDaLinha: (p) => p.codigos ?? [p.sku], ehColunaCadastro: () => false, textoDoCadastro: () => '—',
      grid: ref({ products: [] }),
      gridAccountsOrdenadas: ref([]),
      filteredGridProducts: ref([
        { id: 'p1', sku: 'ab12', name: 'ABS 12', cost_kit1: 100, condicao_nomes: ['Novo'], modelo_nomes: ['M1 Listrada', 'M2 Lisa'],
          categoria_venda: 'frasqueira', condicao_venda_resumos: ['até 31/12 · piso 5%', 'piso 8%'] },
        { id: 'p2', sku: 'x1', name: 'Sem', cost_kit1: 50, condicao_nomes: [] },
      ]),
      department: ref('mala'),
      isAdmin: ref(admin),
      estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
      stockMap: ref({ p1: 3 }), salesMap7d: ref({}), salesMap30d: ref({}),
      reposicaoDe: () => null,
      nomeColuna: (a) => a.name, rotuloTipo: () => '', ehCatalogo: () => false, cellOf: () => undefined,
      isoToday: () => '2026-12-02',
      Blob: class { constructor(partes) { conteudo = partes.join('') } },
      URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
      document: { createElement: () => ({ click() {} }) },
    }
    const m = modulo(['textoCondicao', 'textoModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'ehColunaKit', 'numeroDaColunaKit',
      'colunasDoLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'textoCatalogo', 'textoExcelDaColuna', 'handleExportExcel'], ctx, ['handleExportExcel'])
    ctx.grid.value = { products: ctx.filteredGridProducts.value }
    m.handleExportExcel()
    return conteudo.slice(1).split('\n')
  }
  const adm = rodar(true)
  assert.equal(adm[0], '"SKU","Descrição","Condição","Produto modelo","Categoria de venda","Condição de venda","Estoque","7d","30d","Reposição","Custo","Catálogo"')
  // Vírgula dentro das aspas (não quebra o CSV).
  assert.ok(adm[1].startsWith('"ab12","ABS 12","Novo","M1 Listrada, M2 Lisa","frasqueira","até 31/12 · piso 5%, piso 8%","3",'), adm[1])
  assert.ok(adm[2].startsWith('"x1","Sem","—","—","—","—",'), adm[2])
  const equipe = rodar(false)
  assert.equal(equipe[0], '"SKU","Descrição","Condição","Produto modelo","Categoria de venda","Estoque","7d","30d","Reposição","Custo","Catálogo"')
  assert.ok(equipe[1].startsWith('"ab12","ABS 12","Novo","M1 Listrada, M2 Lisa","frasqueira","3",'), equipe[1])
  // M-528: escondida no Layout não vai (antes ia sempre); a Condição de venda continua só do ADM.
  const semModelo = rodar(true, NOVAS_M528, true)
  assert.equal(semModelo[0], '"SKU","Descrição","Condição","Categoria de venda","Condição de venda","Estoque","7d","30d","Reposição","Custo","Catálogo"')
  assert.match(declaracao('handleExportExcel'), /colunasDoLayout\.value\.filter\(\(c\) => colunaLayoutVisivel\(c\.chave\)\)/)
  console.log('pricing-colunas-cadastro: Excel ok')
}

// ---------- 6) template: cabeçalho, células e o menu Layout
{
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
  const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
  const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')
  const cab = semComentarios(tabela.slice(tabela.indexOf('<thead'), tabela.indexOf('</thead>')))
  const corpo = semComentarios(tabela.slice(tabela.indexOf('<tbody')))
  const abre = (texto, marca, tag) => {
    const i = texto.indexOf(marca)
    assert.ok(i >= 0, `${marca} no template`)
    const ini = texto.lastIndexOf(`<${tag}`, i)
    return texto.slice(ini, texto.indexOf('>', i) + 1)
  }
  // "Descrição" no título; o nome, a dica e a busca não mudam.
  assert.match(cab, /text-left[^>]*>Descrição<\/th>/)
  assert.doesNotMatch(cab, />Produto<\/th>/)
  assert.match(corpo, /:title="`\$\{prod\.sku\} — \$\{prod\.name\}`">\{\{ prod\.name \}\}</, 'célula do nome igual')
  // Ordem: Descrição, Condição, Produto modelo, Categoria de venda, Condição de venda, Estoque.
  const ordem = ['>Descrição</th>', '>Condição</th>', '>Produto modelo</div></th>', '>Categoria de venda</div></th>', '>Condição de venda</div></th>',
    ">Estoque</th>"]
  const posicoes = ordem.map((t) => cab.indexOf(t))
  assert.ok(posicoes.every((p) => p > 0), `cabeçalhos: ${posicoes}`)
  assert.deepEqual(posicoes, [...posicoes].sort((a, b) => a - b), 'na ordem')
  const tds = ['{{ textoCondicao(prod) }}', '{{ textoModelo(prod) }}', '{{ textoCategoriaVenda(prod) }}', '{{ textoCondicaoVenda(prod) }}',
    "estiloFixa('estoque')"].map((t) => corpo.indexOf(t))
  assert.ok(tds.every((p) => p > 0))
  assert.deepEqual(tds, [...tds].sort((a, b) => a - b), 'células na ordem')
  const COLUNAS = [
    ['modelo', `v-else-if="col.chave === 'modelo'"`, 'Produto modelo', '{{ textoModelo(prod) }}', ':title="tituloModelo(prod)"', 'w-[104px]'],
    ['categoriaVenda', `v-else-if="col.chave === 'categoriaVenda'"`, 'Categoria de venda', '{{ textoCategoriaVenda(prod) }}', ':title="textoCategoriaVenda(prod)"', 'w-[92px]'],
    ['condicaoVenda', `v-else-if="col.chave === 'condicaoVenda'"`, 'Condição de venda', '{{ textoCondicaoVenda(prod) }}', ':title="tituloCondicaoVenda(prod)"', 'w-[80px]'],
  ]
  for (const [chave, vif, rotulo, valor, dica, largura] of COLUNAS) {
    const th = abre(cab, `estiloFixa('${chave}')`, 'th')
    // Classes da Condição, até 2 linhas de 12px, sem dica, sem linha vertical.
    for (const c of [vif, 'sticky bg-background h-6 px-1 py-0 align-middle text-center text-[11px] font-bold leading-[14px] z-30',
      `data-coluna="${chave}"`]) assert.ok(th.includes(c), `th ${chave}: ${c}`)
    assert.doesNotMatch(th, /title=|border-l|whitespace-nowrap|truncate/, `th ${chave}: sem dica, sem linha vertical, quebra entre palavras`)
    // Até 2 linhas de 12px: o line-height no div de dentro (o 14px da .tabela-padrao vence a classe do th).
    assert.ok(cab.includes(`data-coluna="${chave}"\n                  v-bind="cabecalhoDaColuna(col.chave)"\n                ><div class="line-clamp-2 leading-[12px]">${rotulo}</div></th>`), `th ${chave}: até 2 linhas`)
    const iTd = corpo.indexOf(valor)
    const td = corpo.slice(corpo.lastIndexOf('<td', iTd), iTd)
    for (const c of [vif, 'class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"', `estiloFixa('${chave}')`, dica,
      `data-coluna="${chave}"`]) assert.ok(td.includes(c), `td ${chave}: ${c}`)
    // O texto corta com "…" na largura da coluna menos 8px.
    const px = Number(largura.slice(3, -3))
    assert.equal(px, { modelo: 112, categoriaVenda: 100, condicaoVenda: 88 }[chave] - 8)
    assert.ok(td.includes(`<div class="${largura} truncate">`), `td ${chave}: ${largura} truncate`)
  }
  // Os colspan das 2 linhas de cima seguem colunasFixas (as visíveis). M-528: a 2ª em pedaços
  // (segmentosCabecalho, também tirados de colunasFixas).
  assert.equal((cab.match(/:colspan="fixasSoltas \? 1 : colunasFixas\.length"/g) || []).length, 1)
  assert.match(cab, /v-for="seg in segmentosCabecalho"[\s\S]*?:colspan="seg\.colspan"/)
  // Menu Layout: rola se não couber; caixa da Condição de venda só com o número; Produto modelo com busca e lista de 120px.
  const iMenu = tabela.indexOf('data-menu-layout')
  const menu = tabela.slice(iMenu, tabela.indexOf('</PopoverContent>', iMenu))
  assert.match(menu, /class="z-\[70\] w-64 [^"]*max-h-\[var\(--reka-popover-content-available-height\)\] overflow-y-auto"/, 'o menu rola')
  const caixaCv = menu.slice(menu.indexOf(`v-if="item.filtro === 'condicaoVenda'"`), menu.indexOf('<template v-else>'))
  assert.ok(caixaCv.length > 0)
  assert.match(caixaCv, /<span>margem a partir de<\/span>\s*<input\s+type="text"/)
  assert.match(caixaCv, /class="h-5 w-16 rounded border bg-background px-1 text-right text-xs"/, 'o desenho do "Maior que"')
  assert.match(caixaCv, /@input="definirPisoCondicaoVenda\(\(\$event\.target as HTMLInputElement\)\.value\)"/)
  assert.match(caixaCv, /<span>%<\/span>/)
  assert.doesNotMatch(caixaCv, /Marcar todas|type="checkbox"/, 'sem caixinhas na Condição de venda')
  const resto = menu.slice(menu.indexOf('<template v-else>'))
  // M-528: a caixa anda pelas partes do filtro (sub: o próprio e, em Estoque/7d/30d/Reposição, "Valores").
  assert.match(resto, /<template v-for="sub in filtrosDaCaixa\(item\.filtro\)" :key="sub">/)
  assert.match(resto, /v-if="sub === 'modelo' && temBuscaFiltroModelo"\s*v-model="buscaFiltroModelo"[\s\S]*?placeholder="Buscar modelo…"/)
  assert.ok(resto.indexOf('Buscar modelo…') < resto.indexOf('Marcar todas'), 'a busca em cima')
  // M-547: a lista da Cor também rola.
  assert.match(resto, /:class="sub === 'modelo' \|\| sub === 'cor' \|\| ehFiltroPorValor\(sub\) \? 'max-h-\[120px\] overflow-y-auto' : ''"/)
  assert.match(resto, /v-for="o in opcoesNaCaixa\(sub\)"/)
  // O Excel continua com o botão de sempre; o Atualizar ▾ não mudou de lugar.
  assert.match(tabela, /@click="handleExportExcel"/)
  console.log('pricing-colunas-cadastro: template ok')
}

// ---------- 7) o SFC inteiro compila
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['textoModelo', 'tituloModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'tituloCondicaoVenda', 'ocultarModelo',
    'ocultarCategoriaVenda', 'colunasNaGrade', 'opcoesNaCaixa', 'temBuscaFiltroModelo', 'buscaFiltroModelo', 'textoPisoCondicaoVenda',
    'definirPisoCondicaoVenda']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
}
console.log('pricing-colunas-cadastro: ok')
