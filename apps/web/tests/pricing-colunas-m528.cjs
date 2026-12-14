// Run from apps/web: node tests/pricing-colunas-m528.cjs
// Tela Vendas — M-528 (06/12/2026), a parte da tela: Código (largura fixa, uma linha, até 2 códigos
// e " +N"), Dimensões (as medidas reais do cadastro), Certificado, Modelo do certificado, Garantia
// meses, Centro de custo e Categoria, com o valor que diverge entre os códigos em cinza; o Layout com
// uma linha por coluna (cada kit e cada grupo de contas também), "Filtrar" por valor e a ordem; o Excel
// seguindo o Layout. Executa as funções e computeds reais da página (sem API), renderiza as células
// de verdade (Vue SSR), confere o template e compila o SFC. Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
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
const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')
const lib = {}
new Function('exports', js(fs.readFileSync(path.join(__dirname, '..', 'lib', 'ordemColunas.ts'), 'utf8'), ts.ModuleKind.CommonJS))(lib)
// M-768 (11/12/2026): as plataformas vêm do cadastro (M-756) pela peça comum da Vendas; aqui, as 11 de hoje.
const PV = require('./plataformas-vendas-duble.cjs')
const CAD_PLAT = { ...PV.vendas(), PLATAFORMAS_RESERVA: PV.ONZE, codigoNaVendas: PV.lib.codigoNaVendas, FORA_DA_VENDAS: PV.lib.FORA_DA_VENDAS }

// ---------- os dados do pedido
const campo = (valor, diferentes = []) => ({ valor, divergente: diferentes.length > 0, diferentes })
const vazio = campo(null)
// Celular: a linha com dg052, dg053, dg054 e dg115 (o dg115 sem medida).
const SEM_MEDIDA = ['dg115: sem medida']
const CELULAR = {
  id: 'p1', sku: 'dg052', name: 'Doogee S118 Pro 8.256', codigos: ['dg052', 'dg053', 'dg054', 'dg115'],
  comprimento_cm: campo(20, SEM_MEDIDA), largura_cm: campo(15, SEM_MEDIDA), altura_cm: campo(8, SEM_MEDIDA), peso_kg: campo(0.5, SEM_MEDIDA),
  certificado: campo('Anatel'), modelo_certificado: campo('USM003'), garantia: campo(12), centro_custo: campo('Celular'),
  categoria: campo('Celular'), condicao_nomes: ['Novo'], modelo_nomes: [], categoria_venda: 'regular', cost_kit1: 900, cost_kit2: 1800,
  // M-547 (06/12/2026): a Cor (o teste dela é o pricing-cor.cjs).
  cores: ['Cinza', 'Dourado', 'Preto'],
}
// Mala: um código só, tudo igual.
const MALA = {
  id: 'p2', sku: 'b113.20+a075+bp012', name: 'Kit Mala ABS 20', codigos: ['b113.20+a075+bp012', 'b113.24+a075+bp012', 'b113.28+a075+bp012',
    'b113.32+a075+bp012'],
  comprimento_cm: campo(28), largura_cm: campo(40), altura_cm: campo(58), peso_kg: campo(2.53), certificado: campo('Inmetro'),
  modelo_certificado: vazio, garantia: campo(0), centro_custo: campo('Mala'), categoria: campo('Mala'), condicao_nomes: ['Novo'],
  modelo_nomes: ['M1 Listrada'], categoria_venda: 'robusto', cost_kit1: 150,
}
// Sem nada do cadastro (o /grid de antes da M-528 nem manda os campos).
const SEM_CADASTRO = { id: 'p3', sku: 'x1', name: 'Sem cadastro', condicao_nomes: [], cost_kit1: 50 }

// ---------- 1) Código: até 2 inteiros e " +N", uma linha só; a dica com todos
{
  const m = modulo(['LARGURA_TEXTO_CODIGO', 'medidorDeTexto', 'larguraMedida', 'larguraDoTexto', 'codigosDaLinha', 'partesDoCodigo',
    'celulaCodigo', 'tituloCodigo'], {}, ['partesDoCodigo', 'celulaCodigo', 'tituloCodigo', 'larguraDoTexto', 'LARGURA_TEXTO_CODIGO'])
  // Sem como medir (aqui não há tela): 7px por letra; a coluna tem 152px, 144px para o texto.
  assert.equal(m.LARGURA_TEXTO_CODIGO, 144)
  assert.equal(m.larguraDoTexto('dg052, dg053 +2'), 15 * 7)
  assert.deepEqual(m.celulaCodigo(CELULAR), { codigos: 'dg052, dg053', mais: ' +2' })
  assert.equal(m.tituloCodigo(CELULAR), 'dg052, dg053, dg054, dg115', 'a dica lista os 4')
  assert.deepEqual(m.celulaCodigo({ codigos: ['dg052', 'dg053'] }), { codigos: 'dg052, dg053', mais: '' })
  assert.deepEqual(m.celulaCodigo({ codigos: ['dg052'] }), { codigos: 'dg052', mais: '' })
  assert.deepEqual(m.celulaCodigo({ codigos: ['dg052', 'dg053', 'dg054'] }), { codigos: 'dg052, dg053', mais: ' +1' })
  // Dois não cabem: 1 inteiro e " +N" (o código maior que a coluna corta com "…" na tela).
  assert.deepEqual(m.celulaCodigo(MALA), { codigos: 'b113.20+a075+bp012', mais: ' +3' })
  assert.equal(m.tituloCodigo(MALA), 'b113.20+a075+bp012, b113.24+a075+bp012, b113.28+a075+bp012, b113.32+a075+bp012')
  assert.deepEqual(m.partesDoCodigo(['um-codigo-bem-comprido-que-nao-cabe', 'b'], () => false), { codigos: 'um-codigo-bem-comprido-que-nao-cabe', mais: ' +1' })
  // Sem código (ou o /grid sem o campo, ou só espaços): "—".
  for (const p of [SEM_CADASTRO, { codigos: [] }, { codigos: ['', '  '] }]) {
    assert.deepEqual(m.celulaCodigo(p), { codigos: '—', mais: '' })
    assert.equal(m.tituloCodigo(p), '—')
  }
  console.log('pricing-colunas-m528: Código ok')
}

// ---------- 2) Dimensões, Certificado, Garantia, Centro de custo e Categoria
const NOMES_CADASTRO = ['CAMPO_DO_CADASTRO', 'ehColunaCadastro', 'COLUNAS_DO_ERP', 'numeroBr', 'campoDoCadastro', 'textoDoCadastro',
  'cadastroDivergente', 'dicaDoCabecalhoCadastro', 'tituloDoCadastro']
const CADASTRO = ['comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia', 'centroCusto', 'categoria']
{
  const grid = ref({ cadastro_erp_lido: true })
  const m = modulo(NOMES_CADASTRO, { grid }, ['textoDoCadastro', 'cadastroDivergente', 'tituloDoCadastro', 'dicaDoCabecalhoCadastro',
    'numeroBr', 'ehColunaCadastro'])
  const linha = (p) => CADASTRO.map((c) => m.textoDoCadastro(p, c))
  // Celular: as medidas em cinza (o dg115 sem medida), a dica diz quem difere; peso com 2 casas (0,50).
  assert.deepEqual(linha(CELULAR), ['20', '15', '8', '0,50', 'Anatel', 'USM003', '12', 'Celular', 'Celular'])
  assert.deepEqual(CADASTRO.map((c) => m.cadastroDivergente(CELULAR, c)), [true, true, true, true, false, false, false, false, false])
  for (const c of ['comprimento', 'largura', 'altura', 'peso']) assert.equal(m.tituloDoCadastro(CELULAR, c), 'dg115: sem medida')
  assert.equal(m.tituloDoCadastro(CELULAR, 'certificado'), 'Anatel', 'sem divergência a dica é o valor')
  // Mala: tudo igual, em preto.
  assert.deepEqual(linha(MALA), ['28', '40', '58', '2,53', 'Inmetro', '—', '0', 'Mala', 'Mala'], 'garantia 0 é "0"; vazio "—"')
  assert.ok(CADASTRO.every((c) => !m.cadastroDivergente(MALA, c)))
  // Sem o campo: "—" em tudo.
  assert.deepEqual(linha(SEM_CADASTRO), CADASTRO.map(() => '—'))
  // O número no formato brasileiro: até 3 casas, sem zero sobrando; peso no mínimo 2.
  assert.deepEqual([[28.5], [1.234], [0.1256], [2, 2], [0.125, 2], [40.0], [1000]].map(([v, c]) => m.numeroBr(v, c)),
    ['28,5', '1,234', '0,126', '2,00', '0,125', '40', '1000'])
  // Os códigos discordam e o mais comum é vazio: "—" em cinza, e a dica diz quem tem.
  const vazioDiverge = { comprimento_cm: { valor: null, divergente: true, diferentes: ['dg052: 20 cm'] } }
  assert.equal(m.textoDoCadastro(vazioDiverge, 'comprimento'), '—')
  assert.equal(m.cadastroDivergente(vazioDiverge, 'comprimento'), true)
  assert.equal(m.tituloDoCadastro(vazioDiverge, 'comprimento'), 'dg052: 20 cm')
  // Várias diferenças na dica, separadas por "; ".
  assert.equal(m.tituloDoCadastro({ garantia: campo(12, ['dg053: 6', 'dg115: sem garantia']) }, 'garantia'), 'dg053: 6; dg115: sem garantia')
  // O cadastro dos produtos não respondeu (cadastro_erp_lido false): a dica diz isso nas medidas e na Categoria.
  grid.value = { cadastro_erp_lido: false }
  for (const c of ['comprimento', 'peso', 'categoria']) {
    assert.equal(m.tituloDoCadastro(SEM_CADASTRO, c), 'O cadastro dos produtos não respondeu agora: atualize a planilha.')
  }
  assert.equal(m.tituloDoCadastro(CELULAR, 'certificado'), 'Anatel', 'o Certificado não depende dele')
  // Os títulos das colunas.
  assert.match(m.dicaDoCabecalhoCadastro('peso'), /^Medida real do cadastro do produto \(não a do anúncio\)\. Em cinza/)
  assert.match(m.dicaDoCabecalhoCadastro('certificado'), /^Do cadastro do produto\. Em cinza/)
  assert.match(m.dicaDoCabecalhoCadastro('codigo'), /Passe o mouse na célula para ver todos/)
  // Nenhum texto novo cita o ERP pelo nome.
  for (const n of [...NOMES_CADASTRO, 'celulaCodigo', 'tituloCodigo', 'ROTULO_GRUPO', 'COLUNAS_LAYOUT']) {
    assert.doesNotMatch(declaracao(n), /Bling/i, n)
  }
  console.log('pricing-colunas-m528: Dimensões, Certificado, Centro de custo e Categoria ok')
}

// ---------- 3) as células de verdade (Vue SSR): Código numa linha e o cinza
const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
const corpo = semComentarios(tabela.slice(tabela.indexOf('<tbody'), tabela.indexOf('</tbody>')))
const cab = semComentarios(tabela.slice(tabela.indexOf('<thead'), tabela.indexOf('</thead>')))
const tdDe = (marca) => {
  const i = corpo.indexOf(marca)
  assert.ok(i >= 0, marca)
  const ini = corpo.lastIndexOf('<td', i)
  return corpo.slice(ini, corpo.indexOf('</td>', i) + 5).replace('v-else-if=', 'v-if=')
}
function compilar(fonte, nome) {
  const { code, errors: errs } = compileTemplate({ source: fonte, filename: nome, id: nome, compilerOptions: { isTS: true } })
  assert.deepEqual(errs, [], `${nome}: compila`)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', js(code, ts.ModuleKind.CommonJS))(require, mod, mod.exports)
  return mod.exports.render
}
async function renderizar(render, ctx) {
  const app = Vue.createSSRApp({ setup: () => ctx, render })
  app.config.warnHandler = (msg) => { throw new Error(msg) }
  return semComentarios(await renderToString(app))
}
const celulas = (async () => {
  const td = `${tdDe(`v-else-if="col.chave === 'codigo'"`)}${tdDe('v-else-if="ehColunaCadastro(col.chave)"')}`
  const render = compilar(`<table><tbody><tr v-for="prod in linhas" :key="prod.id"><template v-for="col in colunas" :key="col.chave">${td}</template></tr></tbody></table>`, 'celulas')
  const grid = ref({ cadastro_erp_lido: true })
  const c = modulo(['LARGURA_TEXTO_CODIGO', 'medidorDeTexto', 'larguraMedida', 'larguraDoTexto', 'codigosDaLinha', 'partesDoCodigo',
    'celulaCodigo', 'tituloCodigo', ...NOMES_CADASTRO], { grid }, ['celulaCodigo', 'tituloCodigo', 'ehColunaCadastro', 'textoDoCadastro',
    'cadastroDivergente', 'tituloDoCadastro'])
  const colunas = [{ chave: 'codigo', largura: 152 }, { chave: 'comprimento', largura: 80 }, { chave: 'peso', largura: 64 },
    { chave: 'certificado', largura: 80 }]
  const html = await renderizar(render, { ...c, linhas: [CELULAR, MALA], colunas, estiloFixa: () => ({}) })
  const linhas = html.split('</tr>')
  // Código: largura fixa, uma linha (sem quebra), os códigos cortam e o " +N" fica à vista.
  assert.ok(linhas[0].includes('title="dg052, dg053, dg054, dg115" data-coluna="codigo"'), linhas[0])
  assert.ok(linhas[0].includes('<div class="flex w-[144px] justify-center whitespace-nowrap"><span class="min-w-0 truncate">dg052, dg053</span><span class="shrink-0 whitespace-pre"> +2</span></div>'))
  assert.ok(linhas[1].includes('<span class="min-w-0 truncate">b113.20+a075+bp012</span><span class="shrink-0 whitespace-pre"> +3</span>'))
  // Medida divergente em cinza, com a dica; o Certificado igual em preto.
  assert.ok(linhas[0].includes('title="dg115: sem medida" data-coluna="comprimento"'))
  assert.ok(linhas[0].includes('<div class="truncate text-muted-foreground" style="width:72px;" data-divergente="1">20</div>'))
  assert.ok(linhas[0].includes('<div class="truncate text-muted-foreground" style="width:56px;" data-divergente="1">0,50</div>'))
  assert.ok(linhas[0].includes('<div class="truncate" style="width:72px;">Anatel</div>'))
  assert.ok(linhas[1].includes('<div class="truncate" style="width:56px;">2,53</div>'))
  // As células: 12px, centralizadas, sem negrito nem linha vertical.
  for (const t of [tdDe(`v-else-if="col.chave === 'codigo'"`), tdDe('v-else-if="ehColunaCadastro(col.chave)"')]) {
    assert.match(t, /class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"/)
    assert.doesNotMatch(t, /border-[lr]\b|font-bold|font-bold/)
  }
  console.log('pricing-colunas-m528: células renderizadas ok')
})()

// ---------- 4) o filtro da Categoria de venda e os "Filtrar" por valor
const NOMES_FILTROS = ['SEM_CONDICAO', 'SEM_COR', 'EM_BRANCO', 'OPCAO_EM_BRANCO', 'filtrosLinhas', 'filtrosMaiorQue', 'filtroLayoutAberto', 'OPCAO_MAIOR_QUE',
  'OPCOES_ESTOQUE', 'OPCOES_VENDAS', 'OPCOES_PENDENCIAS', 'opcoesFiltroCondicao', 'opcoesFiltroCor', 'linhaTemCodigoSemCor', 'chavesCorDaLinha',
  'ordenarNomes', 'opcoesFiltroModelo',
  'opcoesFiltroCategoriaVenda', 'LIMITE_BUSCA_MODELO', 'buscaFiltroModelo', 'temBuscaFiltroModelo', 'semAcento', 'opcoesNaCaixa',
  'ESPERA_PISO_CONDICAO_VENDA', 'textoPisoCondicaoVenda', 'pisoCondicaoVendaAplicado', 'timerPisoCondicaoVenda',
  'numeroPisoCondicaoVenda', 'pisoCondicaoVendaFiltro', 'opcoesDoFiltro', 'desmarcadasDoFiltro', 'opcaoFiltroMarcada',
  'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'FILTROS_LINHA', 'filtroLayoutLigado', 'alternarFiltroLayoutAberto',
  'zerarFiltrosLinhas', 'textoMaiorQue', 'definirMaiorQue', 'numeroMaiorQue', 'valorDaLinha', 'passaFiltroNumero', 'temPendencia',
  'chavesCondicaoDaLinha', 'chavesModeloDaLinha', 'chavesCategoriaVendaDaLinha', 'passaFiltroDeNomes', 'passaFiltroCondicaoVenda',
  'ehColunaKit', ...NOMES_CADASTRO, 'ehFiltroPorValor', 'filtrosDaCaixa', 'codigosDaLinha', 'textoCatalogo', 'chavesPorValor', 'numeroDoValor',
  'ordenarValores', 'opcoesPorValorCalculadas', 'opcoesPorValor', 'filtrosPorValorLigados', 'buscaFiltroValor', 'temBuscaFiltroValor',
  'passaFiltrosLayout', 'filteredGridProducts']
function montarFiltros(produtos, { categorias = [], estoque = {}, precos = {}, grupos = new Map() } = {}) {
  return modulo(NOMES_FILTROS, {
    grid: ref({ products: produtos, condicoes_cadastradas: ['Novo'], modelos_cadastrados: [], categorias_venda_cadastradas: categorias,
      cadastro_erp_lido: true }),
    produtosDaBusca: ref(produtos), produtosDaBuscaOrdenados: ref(produtos),
    estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
    stockMap: ref(estoque), salesMap7d: ref({}), salesMap30d: ref({}), reposicaoDe: () => null, reposicoes: ref(new Map()),
    cartoes: ref(new Map()), gridAccounts: ref([]), isAdmin: ref(true),
    // O preço da célula (o texto da tela) e as contas de cada grupo.
    liveCellLabel: (p, acc) => precos[`${p.id}::${acc.id}`] ?? '—', contasPorGrupo: ref(grupos),
  }, ['opcoesDoFiltro', 'opcoesNaCaixa', 'marcarOpcaoFiltro', 'marcarTodasDoFiltro', 'filtroLinhaLigado', 'filtroLayoutLigado',
    'filteredGridProducts', 'filtrosDaCaixa', 'temBuscaFiltroValor', 'buscaFiltroValor', 'zerarFiltrosLinhas', 'EM_BRANCO'])
}
const so = (f, item, ...marcadas) => {
  f.marcarTodasDoFiltro(item, false)
  for (const v of marcadas) f.marcarOpcaoFiltro(item, v, true)
}
{
  const linha = (id, categoria, extra = {}) => ({ id, sku: id, name: `linha ${id}`, condicao_nomes: ['Novo'], modelo_nomes: [], categoria_venda: categoria,
    ...extra })
  const prods = [linha('r1', 'regular'), linha('r2', 'regular'), linha('r3', 'regular'), linha('b1', 'robusto'), linha('b2', 'robusto'),
    linha('s1', 'salvado'), linha('s2', 'salvado'), linha('a1', 'acessórios')]
  const f = montarFiltros(prods, { categorias: ['acessórios', 'regular', 'robusto', 'salvado'] })
  const ids = () => f.filteredGridProducts.value.map((p) => p.id)
  assert.deepEqual(f.opcoesDoFiltro('categoriaVenda').map((o) => o.label), ['acessórios', 'regular', 'robusto', 'salvado'])
  // regular + robusto: saem os salvados e os acessórios.
  so(f, 'categoriaVenda', 'regular', 'robusto')
  assert.deepEqual(ids(), ['r1', 'r2', 'r3', 'b1', 'b2'])
  assert.equal(f.filtroLinhaLigado('categoriaVenda'), true)
  assert.equal(f.filtroLayoutLigado.value, true, 'o botão Layout fica cheio na cor do tema')
  f.marcarTodasDoFiltro('categoriaVenda', true)
  assert.equal(ids().length, 8)
  assert.equal(f.filtroLayoutLigado.value, false)
  console.log('pricing-colunas-m528: filtro da Categoria de venda ok')
}
{
  const outra = { ...CELULAR, id: 'p4', codigos: ['dg060'], comprimento_cm: campo(8), peso_kg: campo(0.2), certificado: campo('Anatel'),
    cost_kit1: 950, cost_kit2: null }
  const prods = [CELULAR, MALA, SEM_CADASTRO, outra]
  const grupos = new Map([['shopee-kit1', [{ id: 'c1' }, { id: 'c2' }]]])
  // O texto da célula, como na tela (inteiro, sem ponto de milhar).
  const precos = { 'p1::c1': '1299', 'p1::c2': '1349', 'p2::c1': '199', 'p4::c2': '1299' }
  const f = montarFiltros(prods, { estoque: { p1: 3, p2: 0, p3: 12, p4: 3 }, precos, grupos })
  const ids = () => f.filteredGridProducts.value.map((p) => p.id)
  const rotulos = (item) => f.opcoesDoFiltro(item).map((o) => o.label)
  // Números em ordem numérica (8 antes de 20), textos A–Z; "(em branco)" no fim.
  assert.deepEqual(rotulos('comprimento'), ['8', '20', '28', '(em branco)'])
  assert.deepEqual(rotulos('peso'), ['0,20', '0,50', '2,53', '(em branco)'])
  assert.deepEqual(rotulos('certificado'), ['Anatel', 'Inmetro', '(em branco)'])
  assert.deepEqual(rotulos('garantia'), ['0', '12', '(em branco)'])
  // Código: cada código da linha é uma opção (a linha passa se algum código marcado for dela).
  assert.deepEqual(rotulos('codigo'), ['b113.20+a075+bp012', 'b113.24+a075+bp012', 'b113.28+a075+bp012', 'b113.32+a075+bp012', 'dg052', 'dg053',
    'dg054', 'dg060', 'dg115', '(em branco)'])
  assert.equal(f.temBuscaFiltroValor('codigo'), true, 'mais de 8 valores: "Buscar…"')
  assert.equal(f.temBuscaFiltroValor('certificado'), false)
  so(f, 'codigo', 'dg115', 'dg060')
  assert.deepEqual(ids(), ['p1', 'p4'])
  f.marcarTodasDoFiltro('codigo', true)
  // Peso 0,50 e Certificado Anatel juntos ("e").
  so(f, 'peso', '0,50', '0,20')
  so(f, 'certificado', 'Anatel')
  assert.deepEqual(ids(), ['p1', 'p4'])
  so(f, 'peso', '0,50')
  assert.deepEqual(ids(), ['p1'])
  assert.equal(f.filtroLayoutLigado.value, true)
  f.zerarFiltrosLinhas()
  assert.deepEqual(ids(), ['p1', 'p2', 'p3', 'p4'])
  // Custo de um kit (o número da célula).
  assert.deepEqual(rotulos('kit2'), ['1800', '(em branco)'])
  so(f, 'kit2', '1800')
  assert.deepEqual(ids(), ['p1'])
  f.zerarFiltrosLinhas()
  // Um grupo de contas: os preços das colunas dele (a linha passa se alguma conta do grupo tiver o marcado).
  assert.deepEqual(rotulos('grupo:shopee-kit1'), ['199', '1299', '1349', '(em branco)'])
  so(f, 'grupo:shopee-kit1', '1299')
  assert.deepEqual(ids(), ['p1', 'p4'])
  so(f, 'grupo:shopee-kit1', f.EM_BRANCO)
  assert.deepEqual(ids(), ['p2', 'p3', 'p4'], 'em branco = alguma conta do grupo sem preço')
  f.zerarFiltrosLinhas()
  // Estoque: as opções de sempre e, embaixo, os valores (as duas partes juntam: "e").
  assert.deepEqual(f.filtrosDaCaixa('estoque'), ['estoque', 'valores:estoque'])
  assert.deepEqual(f.filtrosDaCaixa('codigo'), ['codigo'])
  assert.deepEqual(rotulos('valores:estoque'), ['0', '3', '12'])
  so(f, 'valores:estoque', '3', '12')
  assert.deepEqual(ids(), ['p1', 'p3', 'p4'])
  so(f, 'estoque', 'zerado')
  assert.deepEqual(ids(), [])
  f.zerarFiltrosLinhas()
  console.log('pricing-colunas-m528: Filtrar por valor ok')
}

// ---------- 5) Layout: a ordem pedida, esconder e reordenar; os grupos do cabeçalho
const { COLUNAS_LAYOUT } = modulo(['LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
  'LARGURA_CONDICAO_VENDA', 'COLUNAS_LAYOUT'], {}, ['COLUNAS_LAYOUT'])
const KITS = ['kit1', 'kit2', 'kit3', 'kit4', 'kit5', 'kit6', 'kit7', 'kit8']
// M-547 (06/12/2026): + Cor logo depois da Condição (240px).
const ORDEM_PEDIDA = ['codigo', 'condicao', 'cor', 'modelo', ...CADASTRO, 'categoriaVenda', 'condicaoVenda', 'estoque', 'v7', 'v30', 'reposicao']
// M-529 (06/12/2026): + Catálogo (digitado na grade), logo depois do custo (Celular: depois do kit 8).
assert.deepEqual(COLUNAS_LAYOUT.map((c) => c.chave), [...ORDEM_PEDIDA, ...KITS, 'custo', 'catalogo'])
const NOMES_LAYOUT = ['LARGURA_PRODUTO', 'larguraDescricao', 'LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
  'LARGURA_CONDICAO_VENDA', 'ehColunaKit', 'numeroDaColunaKit', 'colunasDoLayout', 'itensLayout', 'secoesLayout', 'OCULTAR_COLUNA',
  'colunaLayoutVisivel', 'mostrarColunaLayout', 'marcarColunasLayout', 'colunasNaGrade', 'ESPACO_GRUPO', 'colunasComEspaco', 'colunasFixas',
  'colunaFixaPorChave', 'ROTULO_GRUPO', 'segmentosCabecalho', 'COLUNAS_LARGURA_EXATA', 'estiloFixa']
const ocultos = () => ({
  ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false), ocultarReposicao: ref(false),
  ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false), ocultarCondicaoVenda: ref(false),
})
function montarLayout({ dept = 'celular', admin = true, ordem = null, soltas = false } = {}) {
  const colunasOrdenadas = ref(COLUNAS_LAYOUT)
  if (ordem) {
    const porChave = new Map(COLUNAS_LAYOUT.map((c) => [c.chave, c]))
    colunasOrdenadas.value = lib.lerOrdem(JSON.stringify(ordem), COLUNAS_LAYOUT.map((c) => c.chave)).map((c) => porChave.get(c))
  }
  const ctx = {
    ...ocultos(), colunasOrdenadas, colunasOcultas: ref(new Set()), isAdmin: ref(admin), department: ref(dept),
    filtroKitExiste: ref(false), kitsMarcadosFiltro: ref(null), fixasSoltas: ref(soltas),
    gruposDoLayout: ref([{ chave: 'amazon-kit1', rotulo: 'Amazon kit 1' }, { chave: 'shopee-kit1', rotulo: 'Shopee kit 1' }]),
  }
  return { ...modulo(NOMES_LAYOUT, ctx, ['itensLayout', 'secoesLayout', 'colunaLayoutVisivel', 'mostrarColunaLayout', 'marcarColunasLayout',
    'colunasNaGrade', 'colunasComEspaco', 'colunasFixas', 'segmentosCabecalho', 'estiloFixa']), ctx }
}
const chaves = (m) => m.colunasNaGrade.value.map((c) => c.chave)
const segs = (m) => m.segmentosCabecalho.value.map((s) => `${s.rotulo || '·'}×${s.colspan}`)
{
  // A ordem pedida: Descrição | Código | Condição | Produto modelo | Dimensões | Certificado | Centro de custo | Categoria |
  // Categoria de venda | Condição de venda | Estoque | 7d | 30d | Reposição | kits | contas.
  const m = montarLayout()
  assert.deepEqual(chaves(m), [...ORDEM_PEDIDA, ...KITS, 'catalogo'])
  assert.deepEqual(m.itensLayout.value.map((i) => i.rotulo), ['Código', 'Condição', 'Cor', 'Produto modelo', 'Comprimento real cm', 'Largura real cm',
    'Altura real cm', 'Peso real kg', 'Certificado', 'Modelo do certificado', 'Garantia meses', 'Centro de custo', 'Categoria',
    'Categoria de venda', 'Condição de venda', 'Estoque', '7d', '30d', 'Reposição', 'kit 1', 'kit 2', 'kit 3', 'kit 4', 'kit 5', 'kit 6',
    'kit 7', 'kit 8', 'Catálogo', 'Amazon kit 1', 'Shopee kit 1', 'Pendências'])
  // Cada linha com caixinha e "Filtrar"; as colunas e os grupos com alça (cada lista arrasta só as dela).
  const kit3 = m.itensLayout.value.find((i) => i.chave === 'kit3')
  assert.deepEqual(kit3, { chave: 'kit3', rotulo: 'kit 3', coluna: true, filtro: 'kit3', ordem: 'kit3' })
  assert.deepEqual(m.itensLayout.value.find((i) => i.chave === 'grupo:shopee-kit1'),
    { chave: 'grupo:shopee-kit1', rotulo: 'Shopee kit 1', coluna: true, filtro: 'grupo:shopee-kit1', ordem: 'shopee-kit1', grupoContas: true })
  assert.deepEqual(m.secoesLayout.value.map((s) => [s.titulo, s.itens.length]), [['', 28], ['Contas', 3]])
  // Os grupos do cabeçalho: Dimensões (4) e Certificado (3), 16px antes de cada um e da coluna depois.
  assert.deepEqual(segs(m), ['·×5', 'Dimensões×4', 'Certificado×3', '·×17'])
  assert.deepEqual([...m.colunasComEspaco.value], ['comprimento', 'certificado', 'centroCusto'])
  // M-547: a Cor (240px, largura exata) empurra as da direita: 216 + 152 + 72 + 240 + 112 = 792.
  assert.deepEqual(m.estiloFixa('cor'), { left: '440px', minWidth: '240px', width: '240px', maxWidth: '240px' })
  assert.deepEqual(m.estiloFixa('comprimento'), { left: '792px', paddingLeft: '20px', minWidth: '96px', width: '96px', maxWidth: '96px' })
  assert.deepEqual(m.estiloFixa('largura'), { left: '888px', minWidth: '64px', width: '64px', maxWidth: '64px' })
  assert.deepEqual(m.segmentosCabecalho.value[1].estilo, { left: '792px', paddingLeft: '20px' })
  // Esconder: a coluna sai da tela, as da direita encostam, o grupo encolhe; fica lembrada (colunasOcultas).
  m.mostrarColunaLayout('peso', false)
  m.mostrarColunaLayout('kit5', false)
  assert.ok(!chaves(m).includes('peso') && !chaves(m).includes('kit5'))
  assert.deepEqual([...m.ctx.colunasOcultas.value], ['peso', 'kit5'])
  assert.equal(m.colunaLayoutVisivel('peso'), false)
  assert.deepEqual(segs(m), ['·×5', 'Dimensões×3', 'Certificado×3', '·×16'])
  // O grupo inteiro escondido: sem o nome e sem o espaço.
  for (const c of ['comprimento', 'largura', 'altura']) m.mostrarColunaLayout(c, false)
  for (const c of ['certificado', 'modeloCertificado', 'garantia']) m.mostrarColunaLayout(c, false)
  assert.deepEqual(segs(m), ['·×21'])
  assert.equal(m.colunasComEspaco.value.size, 0)
  m.marcarColunasLayout(true)
  assert.equal(m.ctx.colunasOcultas.value.size, 0)
  assert.deepEqual(chaves(m), [...ORDEM_PEDIDA, ...KITS, 'catalogo'])
  // Os grupos de contas também têm caixinha (somem da tela e do Excel), na mesma lista.
  m.mostrarColunaLayout('grupo:shopee-kit1', false)
  assert.equal(m.colunaLayoutVisivel('grupo:shopee-kit1'), false)
  assert.deepEqual(chaves(m), [...ORDEM_PEDIDA, ...KITS, 'catalogo'], 'as colunas fixas não mudam')
  // Tela estreita: a Descrição num pedaço só dela (a única presa).
  const estreita = montarLayout({ soltas: true })
  assert.deepEqual(segs(estreita), ['·×1', '·×4', 'Dimensões×4', 'Certificado×3', '·×17'])
  assert.deepEqual(estreita.segmentosCabecalho.value.map((s) => s.fixa), [true, false, false, false, false])
  // Mala: sem os kits, com o Custo; quem não é ADM, sem a Condição de venda.
  assert.deepEqual(chaves(montarLayout({ dept: 'mala', admin: false })), [...ORDEM_PEDIDA.filter((c) => c !== 'condicaoVenda'), 'custo', 'catalogo'])
  console.log('pricing-colunas-m528: Layout (ordem pedida e esconder) ok')
}
{
  // Reordenar: a Categoria antes do Código, um kit no meio e a Garantia longe do Certificado.
  let ordem = COLUNAS_LAYOUT.map((c) => c.chave)
  ordem = lib.moverColuna(ordem, 'categoria', 'codigo')
  ordem = lib.moverColuna(ordem, 'kit3', 'estoque')
  ordem = lib.moverColuna(ordem, 'garantia', 'reposicao')
  const m = montarLayout({ ordem })
  assert.deepEqual(chaves(m), ['categoria', 'codigo', 'condicao', 'cor', 'modelo', 'comprimento', 'largura', 'altura', 'peso', 'certificado',
    'modeloCertificado', 'centroCusto', 'categoriaVenda', 'condicaoVenda', 'kit3', 'estoque', 'v7', 'v30', 'garantia', 'reposicao', 'kit1',
    'kit2', 'kit4', 'kit5', 'kit6', 'kit7', 'kit8', 'catalogo'])
  // O cabeçalho e as células andam pela mesma lista; a Garantia longe leva o nome do grupo por cima.
  assert.deepEqual(segs(m), ['·×6', 'Dimensões×4', 'Certificado×2', '·×7', 'Certificado×1', '·×9'])
  assert.deepEqual(m.colunasFixas.value.slice(0, 3).map((c) => `${c.chave}@${c.left}`), ['produto@0', 'categoria@216', 'codigo@304'])
  // O menu segue a ordem.
  assert.deepEqual(m.itensLayout.value.slice(0, 2).map((i) => i.rotulo), ['Categoria', 'Código'])
  console.log('pricing-colunas-m528: Layout (reordenar) ok')
}
{
  // O Layout guardado antes desta mudança continua valendo: "kit" vira kit1…kit8 no mesmo lugar, o custo no fim;
  // as colunas novas entram no lugar de fábrica (Código no começo, as do cadastro depois do Produto modelo).
  const { ordemComKitsSeparados: conv } = modulo(['ordemComKitsSeparados'], {}, ['ordemComKitsSeparados'])
  const antiga = ['kit', 'estoque', 'condicao', 'modelo', 'categoriaVenda', 'condicaoVenda', 'v7', 'v30', 'reposicao']
  const convertida = JSON.parse(conv(JSON.stringify(antiga)))
  assert.deepEqual(convertida, [...KITS, 'estoque', 'condicao', 'modelo', 'categoriaVenda', 'condicaoVenda', 'v7', 'v30', 'reposicao', 'custo'])
  // M-547: a Cor entra logo depois da Condição, onde ela estiver.
  assert.deepEqual(lib.lerOrdem(JSON.stringify(convertida), COLUNAS_LAYOUT.map((c) => c.chave)), ['codigo', ...KITS, 'estoque', 'condicao',
    'cor', 'modelo', ...CADASTRO, 'categoriaVenda', 'condicaoVenda', 'v7', 'v30', 'reposicao', 'custo', 'catalogo'])
  // A nova (sem "kit"), estragada ou vazia: nada a converter.
  for (const t of [JSON.stringify([...KITS, 'estoque']), '{{{', '', null, '[]']) assert.equal(conv(t), null, String(t))
  // A conversão roda antes da leitura da peça comum (o onMounted dela vem logo depois).
  const iConv = setup.indexOf('const nova = ordemComKitsSeparados(localStorage.getItem(CHAVE_COLUNAS_ORDEM))')
  const iPeca = setup.indexOf('} = useOrdemColunas(COLUNAS_LAYOUT, { chave: CHAVE_COLUNAS_ORDEM })')
  assert.ok(iConv > 0 && iPeca > iConv)
  // A caixa "Kit" de antes desmarcada = os 8 kits escondidos (só quando ainda não há a lista nova).
  assert.match(setup, /: new Set\(lerPreferencia\(CHAVE_OCULTAR_KITS\) === '1' \? \[1, 2, 3, 4, 5, 6, 7, 8\]\.map\(\(k\) => `kit\$\{k\}`\) : \[\]\)/)
  assert.match(setup, /watch\(colunasOcultas, \(v\) => gravarPreferencia\(CHAVE_COLUNAS_OCULTAS, \[\.\.\.v\]\.join\(','\)\)\)/)
  console.log('pricing-colunas-m528: Layout de antes ok')
}

// ---------- 6) grupos de contas: ordem de fábrica, a ordem da pessoa e o escondido
const NOMES_GRUPOS = ['PLATFORMS', 'platformLabel', 'ehCatalogo', 'PLATAFORMAS_DA_FABRICA', 'chavePlataforma', 'rotuloPlataforma', 'grupoDaConta',
  'agruparContas', 'GRUPOS_FABRICA', 'posicaoDoGrupo', 'POSICAO_FORA', 'gruposDoLayout', 'contasNaOrdemDoLayout']
const CONTAS = [
  { id: 'a1', platform: 'amazon', name: 'atlas', kit_number: 1 }, { id: 'a2', platform: 'amazon', name: 'kia', kit_number: 1 },
  { id: 'm1', platform: 'mercadolivre', name: 'atlas', kit_number: 1 }, { id: 'm2', platform: 'mercadolivre', name: 'atlas cat', kit_number: 1, canal: 'catalogo' },
  { id: 's1', platform: 'shopee', name: 'atlas', kit_number: 1 }, { id: 's2', platform: 'shopee', name: 'fiore', kit_number: 2 },
]
function montarGrupos(ordem = null, ocultas = [], cadastro = CAD_PLAT) {
  const { GRUPOS_FABRICA } = modulo(['PLATAFORMAS_DA_FABRICA', 'GRUPOS_FABRICA'], cadastro, ['GRUPOS_FABRICA'])
  const fabrica = GRUPOS_FABRICA.value.map((g) => g.chave)
  const lista = ordem ? lib.lerOrdem(JSON.stringify(ordem), fabrica) : fabrica
  return modulo(NOMES_GRUPOS, {
    ...cadastro, gridAccountsOrdenadas: ref(CONTAS), gruposOrdenados: ref(lista.map((chave) => ({ chave }))), colunasOcultas: ref(new Set(ocultas)),
  }, ['GRUPOS_FABRICA', 'gruposDoLayout', 'contasNaOrdemDoLayout', 'agruparContas'])
}
{
  const g = montarGrupos()
  // Todos os grupos possíveis na fábrica (a peça lê a ordem antes de as contas chegarem).
  const fabrica = g.GRUPOS_FABRICA.value.map((x) => x.chave)
  // M-768 (11/12/2026): a fábrica segue o cadastro de Plataforma (ML, Shopee, Amazon, AliExpress, Temu,
  // TikTok, Shein, Magalu, Carrefour, Netshoes), sem o Site.
  assert.deepEqual(fabrica.slice(0, 10), ['mercadolivre-kit1', 'mercadolivre-kit2', 'mercadolivre-kit3', 'mercadolivre-kit4',
    'mercadolivre-kit5', 'mercadolivre-kit6', 'mercadolivre-kit7', 'mercadolivre-kit8', 'ml_kit', 'mercadolivre-catalogo'])
  assert.deepEqual([...new Set(fabrica.map((c) => c.replace(/-kit\d$|-catalogo$/, '').replace('ml_kit', 'mercadolivre')))],
    ['mercadolivre', 'shopee', 'amazon', 'aliexpress', 'temu', 'tiktok', 'shein', 'magalu', 'carrefour', 'netshoes'])
  assert.ok(!fabrica.some((c) => c.startsWith('site')), 'sem o Site (não tem tabela de preços)')
  assert.deepEqual(g.gruposDoLayout.value.map((x) => x.rotulo), ['ML kit 1', 'ML Catálogo', 'Shopee kit 1', 'Shopee kit 2', 'Amazon kit 1'])
  assert.deepEqual(g.contasNaOrdemDoLayout(CONTAS).map((a) => a.id), ['m1', 'm2', 's1', 's2', 'a1', 'a2'], 'sem mudança: a do cadastro')
  // A Shopee kit 1 para o começo; o ML Catálogo escondido (sai da tela e do Excel).
  const h = montarGrupos(lib.moverColuna(fabrica, 'shopee-kit1', 'mercadolivre-kit1'), ['grupo:mercadolivre-catalogo'])
  assert.deepEqual(h.gruposDoLayout.value.map((x) => x.rotulo), ['Shopee kit 1', 'ML kit 1', 'ML Catálogo', 'Shopee kit 2', 'Amazon kit 1'])
  assert.deepEqual(h.contasNaOrdemDoLayout(CONTAS).map((a) => a.id), ['s1', 'm1', 's2', 'a1', 'a2'])
  assert.deepEqual(h.agruparContas(h.contasNaOrdemDoLayout(CONTAS)).map((x) => `${x.label}: ${x.accounts.length}`),
    ['Shopee kit 1: 1', 'ML kit 1: 1', 'Shopee kit 2: 1', 'Amazon kit 1: 2'])
  // A ordem guardada de antes (Amazon primeiro, como era a fábrica fixa) continua valendo inteira.
  const antiga = ['amazon', 'magalu', 'mercadolivre', 'shopee', 'shein', 'temu', 'aliexpress', 'tiktok', 'carrefour', 'netshoes']
    .flatMap((p) => [...[1, 2, 3, 4, 5, 6, 7, 8].map((k) => `${p}-kit${k}`), p === 'mercadolivre' ? 'ml_kit' : p, `${p}-catalogo`])
  assert.deepEqual(lib.lerOrdem(JSON.stringify(antiga), fabrica), antiga, 'nada da ordem guardada é cortado')
  const a = montarGrupos(antiga)
  assert.deepEqual(a.gruposDoLayout.value.map((x) => x.rotulo), ['Amazon kit 1', 'ML kit 1', 'ML Catálogo', 'Shopee kit 1', 'Shopee kit 2'])
  // Plataforma nova no cadastro (depois da Shopee): ganha alça logo depois da Shopee, também na ordem guardada.
  const comNova = [...PV.ONZE.slice(0, 2), { codigo: 'kabum', nome: 'KaBuM', ordem: 3, simbolo: '' }, ...PV.ONZE.slice(2)]
  const CAD_NOVA = { ...CAD_PLAT, ...PV.vendas(comNova) }
  const { GRUPOS_FABRICA: fNova } = modulo(['PLATAFORMAS_DA_FABRICA', 'GRUPOS_FABRICA'], CAD_NOVA, ['GRUPOS_FABRICA'])
  const fabricaNova = fNova.value.map((x) => x.chave)
  assert.equal(fabricaNova.indexOf('kabum-kit1'), fabricaNova.indexOf('shopee-catalogo') + 1)
  const relida = lib.lerOrdem(JSON.stringify(antiga), fabricaNova)
  assert.equal(relida.indexOf('kabum-kit1'), relida.indexOf('shopee-catalogo') + 1, 'na ordem guardada, logo depois da Shopee')
  assert.equal(relida.length, antiga.length + 10)
  // Renomear o ml para "Mercado Livre": "Mercado Livre kit 1" e "Mercado Livre Catálogo".
  const ren = PV.ONZE.map((p) => (p.codigo === 'ml' ? { ...p, nome: 'Mercado Livre' } : p))
  const r = montarGrupos(null, [], { ...CAD_PLAT, ...PV.vendas(ren) })
  assert.deepEqual(r.gruposDoLayout.value.map((x) => x.rotulo), ['Mercado Livre kit 1', 'Mercado Livre Catálogo', 'Shopee kit 1', 'Shopee kit 2', 'Amazon kit 1'])
  // As contas da tela (cabeçalho e células) com o Layout; o Atualizar ▾ e as Pendências continuam com as da barra.
  assert.match(setup, /const contasNaTela = computed<Account\[\]>\(\(\) => contasNaOrdemDoLayout\(gridAccounts\.value\)\)/)
  assert.match(declaracao('temPendencia'), /gridAccounts\.value/)
  assert.doesNotMatch(declaracao('executarAtualizar') + declaracao('enviarPrecoDasContas'), /contasNaTela|contasNaOrdemDoLayout|colunasOcultas/)
  console.log('pricing-colunas-m528: grupos de contas ok')
}

// ---------- 7) Excel: as colunas novas, na ordem da tela, seguindo o Layout
function excel({ ordem = null, ocultas = [], ocultasGrupos = [], dept = 'celular' } = {}) {
  let csv = ''
  const colunasOrdenadas = ref(COLUNAS_LAYOUT)
  if (ordem) {
    const porChave = new Map(COLUNAS_LAYOUT.map((c) => [c.chave, c]))
    colunasOrdenadas.value = lib.lerOrdem(JSON.stringify(ordem), COLUNAS_LAYOUT.map((c) => c.chave)).map((c) => porChave.get(c))
  }
  const { GRUPOS_FABRICA } = modulo(['PLATAFORMAS_DA_FABRICA', 'GRUPOS_FABRICA'], CAD_PLAT, ['GRUPOS_FABRICA'])
  const m = modulo(['textoCondicao', 'textoCor', 'textoModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'ehColunaKit', 'numeroDaColunaKit',
    'colunasDoLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'codigosDaLinha', ...NOMES_CADASTRO, ...NOMES_GRUPOS.filter((n) => n !== 'GRUPOS_FABRICA'),
    'textoCatalogo', 'textoExcelDaColuna', 'handleExportExcel'], {
    ...CAD_PLAT, ...ocultos(), colunasOrdenadas, colunasOcultas: ref(new Set([...ocultas, ...ocultasGrupos])), isAdmin: ref(true), department: ref(dept),
    grid: ref({ products: [CELULAR, SEM_CADASTRO], cadastro_erp_lido: true }), filteredGridProducts: ref([CELULAR, SEM_CADASTRO]),
    gridAccountsOrdenadas: ref(CONTAS.slice(0, 2).concat(CONTAS.slice(4))), gruposOrdenados: ref(GRUPOS_FABRICA.value),
    estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'), stockMap: ref({ p1: 3 }), salesMap7d: ref({}),
    salesMap30d: ref({}), reposicaoDe: () => null, nomeColuna: (a) => a.name, rotuloTipo: () => '',
    cellOf: (p, a) => ({ price: p === 'p1' ? (a === 's1' ? '1299' : '1349') : null }), isoToday: () => '2026-12-06',
    Blob: class { constructor(partes) { csv = partes.join('') } },
    URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
    document: { createElement: () => ({ click() {} }) },
  }, ['handleExportExcel'])
  m.handleExportExcel()
  return csv.slice(1).split('\n').map((l) => l.slice(1, -1).split('","'))
}
{
  const [cabecalho, l1, l2] = excel()
  const KIT_EXCEL = ['Kit1', 'Kit2', 'Kit3', 'Kit4', 'Kit5', 'Kit6', 'Kit7', 'Kit8']
  // M-547: a Cor depois da Condição, com o texto da célula ("—" sem cor).
  assert.deepEqual(cabecalho, ['SKU', 'Descrição', 'Código', 'Condição', 'Cor', 'Produto modelo', 'Comprimento real cm', 'Largura real cm',
    'Altura real cm', 'Peso real kg', 'Certificado', 'Modelo do certificado', 'Garantia meses', 'Centro de custo', 'Categoria',
    'Categoria de venda', 'Condição de venda', 'Estoque', '7d', '30d', 'Reposição', ...KIT_EXCEL, 'Catálogo', 'atlas', 'fiore', 'atlas', 'kia'])
  // M-768: as contas na ordem do cadastro de Plataforma (Shopee antes da Amazon).
  // O Código com todos os códigos; o texto da tela (o cinza não vai: só o valor); vazio em branco.
  assert.deepEqual(l1.slice(0, 17), ['dg052', 'Doogee S118 Pro 8.256', 'dg052, dg053, dg054, dg115', 'Novo', 'Cinza, Dourado, Preto', '—', '20',
    '15', '8', '0,50', 'Anatel', 'USM003', '12', 'Celular', 'Celular', 'regular', '—'])
  assert.deepEqual(l2.slice(2, 15), ['', '—', '—', '—', '', '', '', '', '', '', '', '', ''])
  assert.deepEqual(l1.slice(21, 23), ['900', '1800'])
  assert.deepEqual(l1.slice(-4), ['1299', '1349', '1349', '1349'])
  // Com o Layout: Peso e kits 3–8 escondidos, a Categoria antes do Código, o grupo Shopee kit 2 escondido.
  const ordem = lib.moverColuna(COLUNAS_LAYOUT.map((c) => c.chave), 'categoria', 'codigo')
  const [cab2, linha2] = excel({ ordem, ocultas: ['peso', 'kit3', 'kit4', 'kit5', 'kit6', 'kit7', 'kit8'], ocultasGrupos: ['grupo:shopee-kit2'] })
  assert.deepEqual(cab2.slice(0, 5), ['SKU', 'Descrição', 'Categoria', 'Código', 'Condição'])
  assert.ok(!cab2.includes('Peso real kg') && !cab2.includes('Kit3') && cab2.includes('Kit2'))
  assert.deepEqual(cab2.slice(-4), ['Catálogo', 'atlas', 'atlas', 'kia'], 'sem a fiore (Shopee kit 2 escondida)')
  assert.equal(linha2.length, cab2.length)
  assert.deepEqual(linha2.slice(2, 4), ['Celular', 'dg052, dg053, dg054, dg115'])
  // Mala: o Custo no lugar dele.
  const [cabMala] = excel({ dept: 'mala' })
  assert.deepEqual(cabMala.slice(19, 23), ['30d', 'Reposição', 'Custo', 'Catálogo'])
  console.log('pricing-colunas-m528: Excel ok')
}

// ---------- 8) template: cabeçalho 11px negrito centralizado, células 12px, sem linha vertical, menus 256px
{
  // Descrição à esquerda; as colunas novas centralizadas, 11px negrito, até 2 linhas.
  assert.match(cab, /<th class="sticky left-0 bg-background h-6 px-2 py-0 align-middle text-left text-\[11px\] font-bold leading-\[14px\] z-30" :style="estiloFixa\('produto'\)">Descrição<\/th>/)
  assert.match(cab, /v-else-if="col\.chave === 'codigo' \|\| ehColunaCadastro\(col\.chave\)"\s*class="sticky bg-background h-6 px-1 py-0 align-middle text-center text-\[11px\] font-bold leading-\[14px\] z-30"\s*:style="estiloFixa\(col\.chave\)"\s*:title="dicaDoCabecalhoCadastro\(col\.chave\)"\s*:data-coluna="col\.chave"\s*v-bind="cabecalhoDaColuna\(col\.chave\)"\s*><div class="line-clamp-2 leading-\[12px\]">\{\{ col\.rotulo \}\}<\/div><\/th>/)
  // A 2ª linha: o nome do grupo por cima das colunas dele.
  assert.match(cab, /v-for="seg in segmentosCabecalho"[\s\S]*?class="bg-background h-6 px-1 py-0 align-middle text-center text-\[11px\] font-bold leading-\[14px\]"/)
  assert.match(cab, /<div v-if="seg\.rotulo" class="w-0 min-w-full overflow-hidden text-ellipsis">\{\{ seg\.rotulo \}\}<\/div>/)
  // Kits e custo no laço das colunas (cada um com a sua caixinha e o seu lugar).
  assert.match(cab, /v-else-if="ehColunaKit\(col\.chave\)"/)
  assert.match(cab, /v-else-if="col\.chave === 'custo'"/)
  assert.doesNotMatch(cab + corpo, /\bborder-[lr]\b|\bborder-x\b|divide-x/, 'nenhuma linha vertical')
  // As contas da tela (com o Layout) no cabeçalho e nas células.
  assert.match(cab, /v-for="group in gruposNaTela"/)
  assert.match(corpo, /v-for="\(acc, accIdx\) in contasNaTela"/)
  // Menu Layout com 256px; no alto Marcar todas · Limpar · Ordem original; as duas listas de arrasto.
  const iMenu = tabela.indexOf('data-menu-layout\n')
  const menu = semComentarios(tabela.slice(iMenu, tabela.indexOf('</PopoverContent>', iMenu)))
  assert.match(tabela.slice(tabela.lastIndexOf('<PopoverContent', iMenu), iMenu + 300), /class="z-\[70\] w-64 /)
  assert.match(menu, /Marcar todas<\/button>[\s\S]*?Limpar<\/button>[\s\S]*?@click="voltarOrdemOriginal\(\)">Ordem original<\/button>/)
  assert.match(menu, /<div v-for="secao in secoesLayout" :key="secao\.chave" :data-layout-secao="secao\.chave">/)
  assert.match(menu, /v-for="item in secao\.itens"[\s\S]*?:data-ordem-item="item\.ordem \?\? undefined"/)
  assert.match(menu, /@pointerdown="pegarItemLayout\(item, \$event\)"/)
  // A caixa do Filtrar: em cada parte, "Marcar todas · Limpar" e a lista (as por valor com 120px e rolagem).
  assert.match(menu, /<template v-for="sub in filtrosDaCaixa\(item\.filtro\)" :key="sub">[\s\S]*?:data-acao="`filtro-\$\{sub\}-marcar-todas`"[\s\S]*?:data-acao="`filtro-\$\{sub\}-limpar`"[\s\S]*?v-for="o in opcoesNaCaixa\(sub\)"/)
  assert.match(menu, /v-else-if="temBuscaFiltroValor\(sub\)"\s*v-model="buscaFiltroValor"[\s\S]*?placeholder="Buscar…"/)
  // O botão Layout cheio na cor do tema com filtro ligado; o "Filtrar" vira "Filtro ligado".
  assert.match(tabela, /:class="filtroLayoutLigado \? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"\s*data-acao="layout"/)
  assert.match(setup, /const filtroLayoutLigado = computed\([\s\S]*?filtrosPorValorLigados\.value\.length/)
  // Nenhum texto novo da tela cita o ERP pelo nome; a Ajuda diz "tela Vendas"/Layout.
  assert.doesNotMatch(menu, /Bling/)
  console.log('pricing-colunas-m528: template ok')
}

// ---------- 9) o SFC inteiro compila; nada do cálculo, do preço, do cartão vermelho, do aviãozinho, do Atualizar e da Conferência mudou
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['celulaCodigo', 'tituloCodigo', 'textoDoCadastro', 'cadastroDivergente', 'tituloDoCadastro', 'segmentosCabecalho',
    'secoesLayout', 'contasNaTela', 'gruposNaTela', 'filtrosDaCaixa', 'temBuscaFiltroValor', 'buscaFiltroValor', 'voltarOrdemOriginal']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
  // O texto da página na origem (antes da M-528), para comparar o que não pode mudar.
  const { execFileSync } = require('node:child_process')
  let antes = null
  try {
    antes = execFileSync('git', ['show', '74f7fa81:apps/web/pages/pricing/[tab].vue'], { cwd: path.join(__dirname, '..'), encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] })
  } catch { /* sem o histórico (cópia sem git): pula a comparação */ }
  if (antes) {
    const fonteAntes = ts.createSourceFile('antes.ts', parse(antes, { filename }).descriptor.scriptSetup.content, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
    const de = (src, s, nome) => s.statements.find((x) => (ts.isFunctionDeclaration(x) && x.name?.text === nome)
      || (ts.isVariableStatement(x) && x.declarationList.declarations.some((d) => d.name.getText(s) === nome)))?.getText(s)
    // M-529 (06/12/2026): o commitEditProduct mudou de propósito (a Validade saiu com a sub-aba Produtos;
    // o teste dele está em pricing-sem-subaba-produtos-m529.cjs).
    // M-864 (14/12/2026): o liveCellLabel mudou de propósito (a linha SUCATA em "—" com o custo sendo
    // digitado; o teste dele está em pricing-sucata-m864.cjs).
    const iguais = ['computePrice', 'cellLabel', 'cellOf', 'executarAtualizar', 'enviarPrecoDasContas', 'conferirAnuncios',
      'separarBloqueadas', 'temPendencia', 'pushItemsBatch', 'conferirCelula', 'divergenciaDe']
    for (const nome of iguais) {
      const a = de(antes, fonteAntes, nome)
      assert.ok(a, `${nome} existia antes`)
      assert.equal(de(setup, source, nome), a, `${nome} não mudou`)
    }
    console.log(`pricing-colunas-m528: ${iguais.length} funções do cálculo, do envio e da Conferência iguais às de antes ok`)
  }
}

celulas.then(() => console.log('pricing-colunas-m528: ok')).catch((e) => { console.error(e); process.exit(1) })
