// Run from apps/web: node tests/pricing-sem-subaba-produtos-m529.cjs
// M-529 (06/12/2026, pedido do dono: "sai de vez"; Prévia 102, foto 8: "pode enviar"): a sub-aba
// Produtos da tela Vendas saiu nas três abas (Celular, Eletro e Mala). Confere, executando as
// funções reais da página e renderizando o template de verdade (Vue SSR), com dados falsos:
//  1) sub-abas Vendas | Contas | Conferência; o link antigo /pricing/produtos abre Vendas;
//  2) a coluna "Catálogo" (preco_catalogo) na grade, logo depois do kit 8 (Celular) e do custo
//     (Mala e Eletro), também no Layout (caixinha + Filtrar) e no Excel (segue o Layout);
//  3) a célula: vazio = "—"; clicar edita (mesma permissão e jeito das células de kit) e fica livre
//     depois da carga das linhas pelo cadastro (M-526); kit 1…kit 8 continuam só leitura com a dica;
//  4) gravar: PATCH /api/pricing/products/{id} com o preco_catalogo; vazio/0 = sem preço (null);
//     inválido avisa e não envia; igual não envia; as colunas ML Catálogo recalculam;
//  5) as pendências do acerto do cadastro (M-526) acima da grade, só quando há pendências, com o
//     mesmo texto e a mesma fonte (GET /api/pricing/linhas-do-cadastro);
//  6) a caixa de Pendências (sku-audit), o MEGA, a linha nova e a lixeira saíram da página;
//  7) os textos "coluna Catálogo em Vendas" (tela e servidor); nenhum texto novo cita o Bling;
//  8) o SFC inteiro compila.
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
function modulo(nomes, ctx, expor) {
  const ordem = [...new Set(nomes)].sort((a, b) => indiceDe(a) - indiceDe(b))
  const chaves = ['ref', 'computed', ...Object.keys(ctx)]
  return new Function(...chaves, `${ordem.map(declaracao).join('\n')}\nreturn { ${expor.join(', ')} }`)(
    ref, computed, ...Object.values(ctx))
}
const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')
const blocoDe = (txt, marca, tag) => {
  const i = txt.indexOf(marca)
  assert.ok(i >= 0, marca)
  const ini = txt.lastIndexOf(`<${tag}`, i)
  let n = 0
  const re = new RegExp(`<${tag}[\\s>]|</${tag}>`, 'g')
  re.lastIndex = ini
  for (let m = re.exec(txt); m; m = re.exec(txt)) {
    n += m[0].startsWith('</') ? -1 : 1
    if (n === 0) return txt.slice(ini, m.index + m[0].length)
  }
  throw new Error(`${marca}: sem fim`)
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
const lib = {}
new Function('exports', js(fs.readFileSync(path.join(__dirname, '..', 'lib', 'ordemColunas.ts'), 'utf8'), ts.ModuleKind.CommonJS))(lib)

const principal = async () => {
  // ---------- 1) as sub-abas e o link antigo
  {
    const { TABS } = modulo(['TABS'], {}, ['TABS'])
    assert.deepEqual(TABS.map((t) => [t.key, t.label]), [['tabela', 'Vendas'], ['contas', 'Contas'], ['conferencia', 'Ads']])
    // M-823 (13/12/2026): o Gerente da Vendas ganhou a sub-aba Chamados (Tarefas | Resumo | Chamados).
    assert.match(setup, /^type Tab = 'tabela' \| 'contas' \| 'conferencia' \| 'tarefas' \| 'resumo' \| 'chamados' \| 'faturamento' \| 'comissao'$/m)
    assert.match(setup, /if \(to\.params\.tab !== 'concorrencia' && to\.params\.tab !== 'produtos'\) return\s*return navigateTo\(\{ path: '\/pricing\/tabela', query: to\.query, hash: to\.hash \}, \{ replace: true \}\)/)
    assert.doesNotMatch(semComentarios(tpl), /tab === 'produtos'/, 'nenhuma seção da sub-aba Produtos')
    // A permissão continua (sustenta o Catálogo da grade, o MEGA, as fotos e a leitura do Produtos 2).
    assert.match(setup, /const canEditProdutos = useCan\('tabela_precos_produtos', 'edit'\)/)
    console.log('pricing-sem-subaba-produtos-m529: sub-abas ok')
  }

  // ---------- 2) a coluna Catálogo no Layout (depois do kit 8 / do custo) e no Filtrar
  const { COLUNAS_LAYOUT } = modulo(['LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
    'LARGURA_CONDICAO_VENDA', 'COLUNAS_LAYOUT'], {}, ['COLUNAS_LAYOUT'])
  {
    const chaves = COLUNAS_LAYOUT.map((c) => c.chave)
    assert.deepEqual(chaves.slice(-3), ['kit8', 'custo', 'catalogo'])
    assert.deepEqual(COLUNAS_LAYOUT.at(-1), { chave: 'catalogo', rotulo: 'Catálogo', largura: 64 })
    const ocultos = {
      ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false), ocultarReposicao: ref(false),
      ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false), ocultarCondicaoVenda: ref(false),
    }
    for (const [dept, antes] of [['celular', 'kit8'], ['eletro', 'custo'], ['mala', 'custo']]) {
      const m = modulo(['ehColunaKit', 'colunasDoLayout', 'itensLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'mostrarColunaLayout'], {
        ...ocultos, department: ref(dept), isAdmin: ref(true), filtroKitExiste: ref(false), colunasOrdenadas: ref(COLUNAS_LAYOUT),
        gruposDoLayout: ref([]), colunasOcultas: ref(new Set()),
      }, ['colunasDoLayout', 'itensLayout', 'colunaLayoutVisivel', 'mostrarColunaLayout'])
      const lista = m.colunasDoLayout.value.map((c) => c.chave)
      assert.deepEqual(lista.slice(-2), [antes, 'catalogo'], `${dept}: o Catálogo logo depois do ${antes}`)
      const item = m.itensLayout.value.find((i) => i.chave === 'catalogo')
      assert.deepEqual(item, { chave: 'catalogo', rotulo: 'Catálogo', coluna: true, filtro: 'catalogo', ordem: 'catalogo' }, `${dept}: caixinha e Filtrar`)
      assert.equal(m.colunaLayoutVisivel('catalogo'), true, 'começa à mostra')
      m.mostrarColunaLayout('catalogo', false)
      assert.equal(m.colunaLayoutVisivel('catalogo'), false, 'a caixinha esconde')
    }
    // Numa ordem guardada antes desta mudança, entra logo depois do custo (ordem de fábrica).
    const guardada = chaves.filter((c) => c !== 'catalogo')
    const movida = lib.moverColuna(guardada, 'custo', 'codigo')
    assert.deepEqual(lib.lerOrdem(JSON.stringify(movida), chaves).slice(0, 3), ['custo', 'catalogo', 'codigo'])
    const { ehFiltroPorValor } = modulo(['ehColunaKit', 'ehColunaCadastro', 'CAMPO_DO_CADASTRO', 'ehFiltroPorValor'], {}, ['ehFiltroPorValor'])
    assert.equal(ehFiltroPorValor('catalogo'), true, 'Filtrar por valor')
    console.log('pricing-sem-subaba-produtos-m529: Layout ok')
  }

  // ---------- 3) o texto da célula e o Filtrar por valor
  {
    const m = modulo(['textoCatalogo', 'EM_BRANCO'], {}, ['textoCatalogo', 'EM_BRANCO'])
    for (const [v, t] of [[null, '—'], [undefined, '—'], ['', '—'], ['0', '—'], ['0.00', '—'], ['1200.00', '1200'], ['674.50', '675'],
      [1349, '1349'], ['abc', '—']]) {
      assert.equal(m.textoCatalogo({ preco_catalogo: v }), t, String(v))
    }
    const f = modulo(['CAMPO_DO_CADASTRO', 'ehColunaCadastro', 'COLUNAS_DO_ERP', 'numeroBr', 'campoDoCadastro', 'textoDoCadastro',
      'codigosDaLinha', 'ehColunaKit', 'EM_BRANCO', 'textoCatalogo', 'chavesPorValor'],
    { grid: ref({ cadastro_erp_lido: true }), contasPorGrupo: ref(new Map()), liveCellLabel: () => '—', valorDaLinha: () => null },
    ['chavesPorValor', 'EM_BRANCO'])
    assert.deepEqual(f.chavesPorValor('catalogo', { preco_catalogo: '1200.00' }), ['1200'])
    assert.deepEqual(f.chavesPorValor('catalogo', { preco_catalogo: null }), [f.EM_BRANCO], 'sem preço = (em branco)')
    console.log('pricing-sem-subaba-produtos-m529: texto e filtro ok')
  }

  // ---------- 4) a célula de verdade: "—", o valor, o clique (com e sem permissão; livre depois da carga)
  const iGrade = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
  const grade = semComentarios(tpl.slice(iGrade))
  const thCatalogo = blocoDe(grade, `v-else-if="col.chave === 'catalogo'"`, 'th')
  const tdCatalogo = blocoDe(grade, 'data-grade-catalogo', 'td')
  const tdKit = blocoDe(grade, 'data-grade-kit', 'td')
  {
    assert.match(thCatalogo, /:title="TITULO_CATALOGO"[\s\S]*data-coluna="catalogo"[\s\S]*>\s*Catálogo\s*<\/th>$/)
    assert.match(tdCatalogo, /:style="estiloFixa\('catalogo'\)"/)
    assert.doesNotMatch(tdCatalogo, /soLeituraDoCadastro/, 'não vem do cadastro: livre depois da carga')
    // O mesmo jeito das células de kit: o mesmo <input> (Enter ou sair grava, Esc desiste).
    const input = (td) => td.slice(td.indexOf('<input'), td.indexOf('/>', td.indexOf('<input')) + 2).replace(/`cost_\$\{col\.chave\}`|'preco_catalogo'/g, 'X')
    assert.equal(input(tdCatalogo), input(tdKit))
    const render = compilar(`<table><tbody><tr v-for="prod in linhas" :key="prod.id"><template v-for="col in colunas" :key="col.chave">${
      tdCatalogo.replace(`v-else-if="col.chave === 'catalogo'"`, `v-if="col.chave === 'catalogo'"`)}</template></tr></tbody></table>`, 'catalogo')
    const linhas = [{ id: 'p1', preco_catalogo: null }, { id: 'p2', preco_catalogo: '1200.00' }]
    for (const pode of [true, false]) {
      const editados = []
      const ctx = {
        linhas, colunas: [{ chave: 'catalogo' }], canEditProdutos: pode, isEditing: () => false, isFlashed: () => false,
        estiloFixa: () => ({ left: '876px' }), setEditInputRef: () => {}, editValue: '', commitEditProduct: () => {}, cancelEdit: () => {},
        startEditProduct: (p, f) => { editados.push([p.id, f]); return true }, textoCatalogo: (p) => (p.preco_catalogo ? Number(p.preco_catalogo).toFixed(0) : '—'),
      }
      const html = await renderizar(render, ctx)
      const tds = html.match(/<td[^>]*data-grade-catalogo[^>]*>[\s\S]*?<\/td>/g)
      assert.equal(tds.length, 2)
      assert.match(tds[0], /<span>—<\/span>/, 'vazio = "—"')
      assert.match(tds[1], /<span>1200<\/span>/)
      for (const td of tds) assert.equal(/cursor-pointer/.test(td), pode, `mãozinha só com a permissão (${pode})`)
      const expr = /@click="([^"]+)"/.exec(tdCatalogo)[1].replace(/ as any/g, '')
      for (const prod of linhas) new Function('ctx', `with (ctx) { return (${expr}) }`)({ ...ctx, prod })
      assert.deepEqual(editados, pode ? [['p1', 'preco_catalogo'], ['p2', 'preco_catalogo']] : [], `clique (${pode})`)
    }
    // Editando: o <input> no lugar do texto.
    const editando = await renderizar(render, {
      linhas: [linhas[1]], colunas: [{ chave: 'catalogo' }], canEditProdutos: true, isEditing: () => true, isFlashed: () => false,
      estiloFixa: () => ({}), setEditInputRef: () => {}, editValue: '1200.00', commitEditProduct: () => {}, cancelEdit: () => {},
      startEditProduct: () => {}, textoCatalogo: () => '1200',
    })
    assert.match(editando, /<input[^>]*value="1200\.00"[^>]*inputmode="decimal"|<input[^>]*inputmode="decimal"[^>]*value="1200\.00"/)
    assert.match(editando, /ring-2 ring-blue-500 ring-inset/)
    // Depois da carga (M-526) os kits continuam só leitura com a dica (pricing-produtos-do-cadastro-m526.cjs
    // renderiza os dois casos); o startEditProduct real deixa o Catálogo abrir.
    const editing = ref(null)
    const s = modulo(['CODE_LINHAS_DO_CADASTRO', 'LINHAS_DO_CADASTRO', 'DICA_DO_CADASTRO', 'CAMPOS_DO_CADASTRO', 'linhasDoCadastro',
      'linhasDoCadastroLigado', 'pendenciasDoCadastro', 'soLeituraDoCadastro', 'loadLinhasDoCadastro', 'startEditProduct'], {
      api: async () => ({ ligado: true, mensagem: 'x', ultimo: null }), canEditProdutos: ref(true), editing, editValue: ref(''),
      commitEditProduct: () => {}, focusEditInput: () => {},
    }, ['loadLinhasDoCadastro', 'startEditProduct', 'soLeituraDoCadastro', 'DICA_DO_CADASTRO'])
    await s.loadLinhasDoCadastro()
    assert.equal(s.soLeituraDoCadastro('cost_kit8'), true)
    assert.equal(s.soLeituraDoCadastro('preco_catalogo'), false)
    s.startEditProduct({ id: 'p2', preco_catalogo: '1200.00' }, 'preco_catalogo')
    assert.deepEqual(editing.value, { id: 'p2', field: 'preco_catalogo' })
    assert.match(s.DICA_DO_CADASTRO, /^Vem do cadastro do produto/)
    assert.match(tdKit, /:title="soLeituraDoCadastro\(`cost_\$\{col\.chave\}`\) \? DICA_DO_CADASTRO : undefined"/, 'kit: a dica')
    console.log('pricing-sem-subaba-produtos-m529: célula ok')
  }

  // ---------- 5) gravar: o _patchProduct real com a API falsa
  {
    const montar = (resposta, { admin = true } = {}) => {
      const chamadas = []
      const avisos = []
      const recalculos = []
      const releituras = []
      const linha = { id: 'p1', sku: 'dg052', preco_catalogo: '674.50', cost_kit1: 900 }
      const ctx = {
        api: async (url, opts) => {
          chamadas.push([url, opts.method, opts.body])
          if (resposta instanceof Error) throw resposta
          return { ...linha, ...opts.body }
        },
        grid: ref({ products: [linha] }), toast: { error: (...a) => avisos.push(a) },
        recomputeCellsForProduct: (id) => recalculos.push(id), flash: () => {}, isAdmin: ref(admin),
        loadGrid: async () => { releituras.push('grid') },
        loadLinhasDoCadastro: async () => {},
      }
      const m = modulo(['CODE_LINHAS_DO_CADASTRO', 'LINHAS_DO_CADASTRO', 'parseDec', 'nomeDaCelula', '_patchProduct'], ctx, ['_patchProduct'])
      return { m, chamadas, avisos, recalculos, releituras, linha }
    }
    for (const [digitado, enviado] of [['1200', '1200.00'], ['1.200,50', '1200.50'], ['699,9', '699.90'], ['', null], ['—', null], ['0', null]]) {
      const t = montar()
      await t.m._patchProduct('p1', 'preco_catalogo', digitado)
      assert.deepEqual(t.chamadas, [['/api/pricing/products/p1', 'PATCH', { preco_catalogo: enviado }]], `"${digitado}"`)
      assert.equal(t.linha.preco_catalogo, enviado, 'aparece na linha')
      assert.ok(t.recalculos.length >= 1 && t.recalculos.every((id) => id === 'p1'), 'as colunas ML Catálogo recalculam')
      // Revisão: o bloqueio da célula de catálogo ("sem preço de catálogo", "mesmo anúncio") é do
      // servidor — a grade é relida também para o administrador, senão a célula recalculada
      // continuava bloqueada (não enviava) até recarregar a página.
      assert.deepEqual(t.releituras, ['grid'], `"${digitado}": a grade é relida depois de gravar`)
      assert.deepEqual(t.avisos, [])
    }
    {
      const t = montar(undefined, { admin: false })
      await t.m._patchProduct('p1', 'preco_catalogo', '1300')
      assert.deepEqual(t.releituras, ['grid'], 'quem não é administrador: a grade relida, como sempre')
    }
    {
      // O kit (antes da carga da M-526) continua como era: o administrador recalcula aqui, sem reler.
      const t = montar()
      await t.m._patchProduct('p1', 'cost_kit1', '950')
      assert.deepEqual(t.chamadas, [['/api/pricing/products/p1', 'PATCH', { cost_kit1: '950.00' }]])
      assert.deepEqual(t.releituras, [], 'kit do administrador: sem reler a grade')
    }
    // Igual ao salvo: não envia.
    for (const igual of ['674,50', '674.5']) {
      const t = montar()
      await t.m._patchProduct('p1', 'preco_catalogo', igual)
      assert.deepEqual(t.chamadas, [], igual)
    }
    // Inválido: avisa e não envia.
    for (const ruim of ['abc', '-5', '12x']) {
      const t = montar()
      await t.m._patchProduct('p1', 'preco_catalogo', ruim)
      assert.deepEqual(t.chamadas, [], ruim)
      assert.equal(t.avisos.length, 1)
      assert.equal(t.avisos[0][0], 'Não salvou o Catálogo')
      assert.match(t.avisos[0][1], /use só números, ex\.: 674,50\. Vazio tira o preço de catálogo\.$/)
      assert.equal(t.linha.preco_catalogo, '674.50', 'fica o salvo')
    }
    // Recusa do servidor: o aviso em português, com o nome da coluna.
    const t = montar(Object.assign(new Error('403'), { status: 403 }))
    await t.m._patchProduct('p1', 'preco_catalogo', '999')
    assert.deepEqual(t.avisos, [['Não salvou o Catálogo', 'Sem permissão para alterar o Catálogo.']])
    console.log('pricing-sem-subaba-produtos-m529: gravar ok')
  }

  // ---------- 6) as pendências do acerto do cadastro: acima da grade, só quando há pendências
  {
    const tabela = semComentarios(tpl.slice(iGrade, tpl.indexOf('</section>', iGrade)))
    const caixa = blocoDe(tabela, 'data-pendencias-do-cadastro', 'div')
    assert.ok(tabela.indexOf(caixa) < tabela.indexOf('<table class="tabela-padrao'), 'acima da grade')
    assert.ok(tabela.indexOf(caixa) < tabela.indexOf('data-aviso-margem-negativa'), 'antes dos outros avisos da grade')
    const render = compilar(`<div>${caixa}</div>`, 'pendencias')
    const FRASE = 'As linhas de Vendas nascem do cadastro do produto (Estoque › Produtos 2).'
    const PEND = ['Número com mais de uma Descrição (acerte o cadastro): dg900 — "Doogee X" / "Doogee Y"', 'Linha sem produto do cadastro: celular #12 dg901']
    // A mesma fonte: o GET /api/pricing/linhas-do-cadastro (a última volta do acerto).
    const chamadas = []
    const m = modulo(['CODE_LINHAS_DO_CADASTRO', 'LINHAS_DO_CADASTRO', 'linhasDoCadastro', 'linhasDoCadastroLigado', 'pendenciasDoCadastro',
      'loadLinhasDoCadastro'], {
      api: async (url) => { chamadas.push(url); return { ligado: true, mensagem: FRASE, ultimo: { situacao: 'acertado', pendencias: PEND } } },
    }, ['LINHAS_DO_CADASTRO', 'linhasDoCadastro', 'pendenciasDoCadastro', 'loadLinhasDoCadastro'])
    await m.loadLinhasDoCadastro()
    assert.deepEqual(chamadas, ['/api/pricing/linhas-do-cadastro'])
    const html = await renderizar(render, {
      pendenciasDoCadastro: m.pendenciasDoCadastro.value, linhasDoCadastro: m.linhasDoCadastro.value, LINHAS_DO_CADASTRO: m.LINHAS_DO_CADASTRO,
    })
    assert.ok(html.includes(`<strong>${FRASE}</strong>`))
    assert.match(html, /O SKU, a Descrição, a Categoria de venda e os kits só mudam lá \(a linha se acerta sozinha em alguns minutos\)\./)
    assert.match(html, /2 pendência\(s\) do último acerto — o que ficou como está/)
    for (const p of PEND) assert.ok(html.includes(`<li>${p.replace(/"/g, '&quot;')}</li>`), p)
    assert.doesNotMatch(html, /Bling/)
    for (const sem of [[], undefined]) {
      const vazio = await renderizar(render, { pendenciasDoCadastro: sem ?? [], linhasDoCadastro: null, LINHAS_DO_CADASTRO: FRASE })
      assert.doesNotMatch(vazio, /data-pendencias-do-cadastro|pendência/, 'sem pendências: nada aparece')
    }
    // Lida com a grade (carregarExtrasDaTabela), não mais com a lista da sub-aba.
    assert.match(setup, /function carregarExtrasDaTabela\(\) \{[\s\S]*?void loadLinhasDoCadastro\(\)\n\}/)
    console.log('pricing-sem-subaba-produtos-m529: pendências acima da grade ok')
  }

  // ---------- 7) o Excel segue o Layout: com o Catálogo à mostra, a coluna e o valor; escondido, nada
  {
    const NOMES_CADASTRO = ['CAMPO_DO_CADASTRO', 'ehColunaCadastro', 'COLUNAS_DO_ERP', 'numeroBr', 'campoDoCadastro', 'textoDoCadastro']
    const excel = ({ dept = 'celular', ocultas = [] } = {}) => {
      let csv = ''
      const P1 = { id: 'p1', sku: 'dg052', name: 'Doogee', condicao_nomes: ['Novo'], modelo_nomes: [], cost_kit1: 900, preco_catalogo: '1200.00' }
      const P2 = { id: 'p2', sku: 'dg060', name: 'Sem catálogo', condicao_nomes: [], modelo_nomes: [], cost_kit1: 500, preco_catalogo: null }
      const m = modulo(['textoCondicao', 'textoModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'ehColunaKit', 'numeroDaColunaKit',
        'colunasDoLayout', 'OCULTAR_COLUNA', 'colunaLayoutVisivel', 'codigosDaLinha', ...NOMES_CADASTRO, 'textoCatalogo', 'textoExcelDaColuna',
        'handleExportExcel'], {
        ocultarCondicao: ref(false), ocultarEstoque: ref(true), ocultar7d: ref(true), ocultar30d: ref(true), ocultarReposicao: ref(true),
        ocultarModelo: ref(true), ocultarCategoriaVenda: ref(true), ocultarCondicaoVenda: ref(true),
        colunasOrdenadas: ref(COLUNAS_LAYOUT), isAdmin: ref(true), department: ref(dept),
        // M-547 (06/12/2026): a Cor escondida aqui também (o teste dela é o pricing-cor.cjs).
        colunasOcultas: ref(new Set(['codigo', 'cor', 'comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia',
          'centroCusto', 'categoria', 'kit2', 'kit3', 'kit4', 'kit5', 'kit6', 'kit7', 'kit8', ...ocultas])),
        grid: ref({ products: [P1, P2], cadastro_erp_lido: true }), filteredGridProducts: ref([P1, P2]), gridAccountsOrdenadas: ref([]),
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
    const [cab, l1, l2] = excel()
    assert.deepEqual(cab, ['SKU', 'Descrição', 'Condição', 'Kit1', 'Catálogo'])
    assert.deepEqual(l1, ['dg052', 'Doogee', 'Novo', '900', '1200'])
    assert.deepEqual(l2.slice(-1), [''], 'sem preço de catálogo: em branco')
    const [cabMala, mala1] = excel({ dept: 'mala' })
    assert.deepEqual(cabMala.slice(-2), ['Custo', 'Catálogo'])
    assert.deepEqual(mala1.slice(-2), ['900', '1200'])
    const [cabSem] = excel({ ocultas: ['catalogo'] })
    assert.ok(!cabSem.includes('Catálogo'), 'escondido no Layout: fora do Excel')
    assert.equal((setup.match(/headers\.push\('Catálogo'\)/g) || []).length, 0, 'o Catálogo não é mais fixo no fim do Excel')
    console.log('pricing-sem-subaba-produtos-m529: Excel ok')
  }

  // ---------- 8) o que saiu da página junto com a sub-aba
  {
    for (const nome of ['products', 'productsErr', 'loadProducts', 'productsByDept', 'productsCurrent', 'auditRows', 'loadAudit',
      'dismissSku', 'undismissSku', 'submitNewProd', 'openAddProd', 'deleteProduct', 'toggleActive', 'filtroMidias', 'megaStatus',
      'abrirMidias', 'canDeleteProdutos', 'KIT_COUNT_BY_DEPT', 'kitCount', 'tabelaName', 'tabelaBadgeClass', 'fmtBRL']) {
      assert.ok(indiceDe(nome) < 0, `${nome} saiu`)
    }
    assert.doesNotMatch(setup, /\/api\/pricing\/sku-audit|\/api\/pricing\/mega\/|method: 'DELETE'[^\n]*products|'\/api\/pricing\/products', \{\s*method: 'POST'/)
    assert.doesNotMatch(semComentarios(tpl), /Adicionar Produto|Vincular pastas|Recontar|MidiasProdutoDrawer|data-filtro-midias/)
    console.log('pricing-sem-subaba-produtos-m529: o que saiu ok')
  }

  // ---------- 9) os textos
  {
    const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')
    const FRASE = 'Produto sem preço de catálogo (coluna Catálogo em Vendas)'
    assert.ok(setup.includes(`sem_preco_catalogo: '${FRASE}'`), '[tab].vue')
    assert.ok(ler('services/pricing/anuncios.py').includes(`"sem_preco_catalogo": "${FRASE}"`), 'anuncios.py')
    assert.ok(ler('services/pricing/push.py').includes(`detail="${FRASE}"`), 'push.py')
    for (const t of [setup, ler('services/pricing/anuncios.py'), ler('services/pricing/push.py')]) {
      assert.doesNotMatch(t, /Catálogo em Produtos/)
    }
    // Os textos novos da tela não citam o Bling.
    const { TITULO_CATALOGO, AJUDA_TABELA } = modulo(['TITULO_CATALOGO', 'AJUDA_TABELA'], {}, ['TITULO_CATALOGO', 'AJUDA_TABELA'])
    assert.doesNotMatch(TITULO_CATALOGO + JSON.stringify(AJUDA_TABELA), /Bling/)
    // M-704 (09/12/2026): as colunas ML Catálogo calculam sobre o custo da linha, não sobre o Catálogo.
    assert.match(TITULO_CATALOGO, /calculam sobre o custo da linha \(kit 1\), igual ao ML kit 1 — não sobre este valor\.$/)
    console.log('pricing-sem-subaba-produtos-m529: textos ok')
  }

  // ---------- 10) o SFC inteiro compila
  {
    const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
    const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
    assert.deepEqual(out.errors, [], 'template compila')
    for (const b of ['textoCatalogo', 'TITULO_CATALOGO', 'pendenciasDoCadastro', 'linhasDoCadastro', 'LINHAS_DO_CADASTRO']) {
      assert.ok(script.bindings[b], `${b} exposto ao template`)
    }
    const invisiveis = [...texto].filter((ch) => /[\p{Cf}\p{Co}\p{Cn}]/u.test(ch) || (/\p{Cc}/u.test(ch) && ch !== '\n' && ch !== '\t'))
    assert.deepEqual(invisiveis, [], 'sem caractere invisível')
    console.log('pricing-sem-subaba-produtos-m529: SFC compila ok')
  }
  console.log('pricing-sem-subaba-produtos-m529: ok')
}
principal().catch((e) => { console.error(e); process.exit(1) })
