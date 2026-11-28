// Run from apps/web: node tests/erp-produtos-ajuda.cjs
// Ajuda do Produtos 2 (M-145, 28/11/2026): o mesmo "?" e o mesmo painel da Tabela de Preços, com o
// texto "Ajuda · Produtos 2" na lista. A moldura (ErpTelas) lê as marcas que o ERP põe no próprio
// <body> (data-product-editor e data-products-tab) dentro do quadro do Produtos 2 e acompanha as
// mudanças. O que este teste trava:
//  · a regra, nesta ordem: produto aberto → sem "?" (o texto do cadastro vem noutro pedido); aba
//    Anúncios → sem "?"; lista ou marca que não deu para ler → a ajuda da lista;
//  · a moldura lê o <body> do quadro do Produtos 2 a cada carga, acompanha as marcas (só elas), troca
//    de <body> ao recarregar o ERP e, sem conseguir ler, fica na lista;
//  · com o composable de verdade: o "?" some com o painel aberto → o painel fecha;
//  · o texto da página (seções, termos e frases do pedido).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const web = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const transpile = (source) => {
  const out = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
function novoEstado() {
  const estado = Vue.reactive({})
  return (chave, inicio) => {
    if (!(chave in estado)) estado[chave] = inicio()
    return Vue.toRef(estado, chave)
  }
}
function carregar(rel, useState, troca = (s) => s) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', 'useState', transpile(troca(web(rel))))(
    mod, mod.exports, (n) => (n === 'vue' ? Vue : require(n)), useState,
  )
  return mod.exports
}

async function principal() {
  // ------------------------------------------------ a regra das marcas
  const useState = novoEstado()
  const { useTelaErpProdutos, telaDasMarcas } = carregar('composables/useTelaErpProdutos.ts', useState)
  assert.equal(useTelaErpProdutos().value, 'lista', 'antes de ler: a lista')
  assert.equal(telaDasMarcas({ dataset: { productEditor: 'true', productsTab: '' } }), 'cadastro')
  assert.equal(telaDasMarcas({ dataset: { productEditor: 'true', productsTab: 'listings' } }), 'cadastro', 'produto aberto vem primeiro')
  assert.equal(telaDasMarcas({ dataset: { productEditor: 'false', productsTab: 'listings' } }), 'anuncios')
  assert.equal(telaDasMarcas({ dataset: { productEditor: 'false', productsTab: 'products' } }), 'lista')
  assert.equal(telaDasMarcas({ dataset: {} }), 'lista', 'sem marca: a lista')
  assert.equal(telaDasMarcas({ dataset: { productEditor: 'sim', productsTab: 'outra' } }), 'lista', 'marca estranha: a lista')
  assert.equal(telaDasMarcas(null), 'lista', 'sem <body>: a lista')
  assert.equal(telaDasMarcas(undefined), 'lista')

  // ------------------------------------------------ a moldura lê e acompanha o quadro
  {
    const filename = path.join(__dirname, '../components/ErpTelas.vue')
    const { descriptor, errors } = parse(web('components/ErpTelas.vue'), { filename })
    assert.deepEqual(errors, [])
    const script = compileScript(descriptor, { id: 'erp-ajuda' })
    const template = compileTemplate({ source: descriptor.template.content, filename, id: 'erp-ajuda', compilerOptions: { bindingMetadata: script.bindings } })
    assert.deepEqual(template.errors, [])
    assert.match(descriptor.template.content, /class="erp-tela"\n\s*@load="aoCarregarQuadro\(caminho\)"/, 'cada carga do quadro')

    const observadores = []
    class Observador {
      constructor(fn) { this.fn = fn; this.ligado = false; observadores.push(this) }
      observe(alvo, opcoes) { this.alvo = alvo; this.opcoes = opcoes; this.ligado = true }
      disconnect() { this.ligado = false }
    }
    const desmontar = []
    const rota = Vue.reactive({ path: '/erp-produtos' })
    const win = { location: { origin: 'https://app.exemplo.test' }, addEventListener() {}, removeEventListener() {} }
    const tela = useTelaErpProdutos()
    const corpo = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
      'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver',
      transpile(descriptor.scriptSetup.content.replace(/^import .*$/gm, '')) + '\nreturn { abertas, quadros, aoCarregarQuadro }')
    const m = corpo(Vue.ref, Vue.computed, Vue.watch, () => {}, (fn) => desmontar.push(fn), () => rota, () => ({ user: { erp: true } }),
      () => {}, () => ({ api: async () => ({}) }), () => ({ error() {} }), win, useTelaErpProdutos, telaDasMarcas, Observador)

    const body1 = { dataset: { productEditor: 'false', productsTab: 'products' } }
    m.quadros['/erp-produtos'] = { contentDocument: { body: body1 } }
    m.aoCarregarQuadro('/erp-pedidos')
    assert.equal(observadores.length, 0, 'o quadro do Pedidos 2 não conta')
    m.aoCarregarQuadro('/erp-produtos')
    assert.equal(observadores.length, 1)
    assert.equal(observadores[0].alvo, body1, 'lê o <body> do quadro do Produtos 2')
    assert.deepEqual(observadores[0].opcoes, { attributes: true, attributeFilter: ['data-product-editor', 'data-products-tab'] }, 'só as duas marcas')
    assert.equal(tela.value, 'lista')

    // O ERP redesenha: abriu um produto, fechou, foi para Anúncios.
    body1.dataset.productEditor = 'true'
    body1.dataset.productsTab = ''
    observadores[0].fn()
    assert.equal(tela.value, 'cadastro')
    body1.dataset.productEditor = 'false'
    body1.dataset.productsTab = 'listings'
    observadores[0].fn()
    assert.equal(tela.value, 'anuncios')

    // Mesma carga de novo: não abre outro observador.
    m.aoCarregarQuadro('/erp-produtos')
    assert.equal(observadores.length, 1)
    assert.equal(tela.value, 'anuncios')

    // Recarregou o ERP: <body> novo, o observador antigo sai.
    const body2 = { dataset: { productEditor: 'false', productsTab: 'products' } }
    m.quadros['/erp-produtos'] = { contentDocument: { body: body2 } }
    m.aoCarregarQuadro('/erp-produtos')
    assert.equal(observadores[0].ligado, false)
    assert.equal(observadores[1].alvo, body2)
    assert.equal(tela.value, 'lista')

    // Não deu para ler o quadro (outro endereço): a lista, sem observador.
    m.quadros['/erp-produtos'] = { get contentDocument() { throw new Error('SecurityError') } }
    body2.dataset.productEditor = 'true'
    m.aoCarregarQuadro('/erp-produtos')
    assert.equal(observadores[1].ligado, false)
    assert.equal(observadores.length, 2)
    assert.equal(tela.value, 'lista')

    // Ao desmontar, o observador sai.
    m.quadros['/erp-produtos'] = { contentDocument: { body: body1 } }
    m.aoCarregarQuadro('/erp-produtos')
    assert.equal(observadores[2].ligado, true)
    desmontar.forEach((fn) => fn())
    assert.equal(observadores[2].ligado, false)
  }

  // ------------------------------------------------ a página: a ajuda e o texto
  {
    const filename = path.resolve(__dirname, '../pages/erp-produtos.vue')
    const { descriptor, errors } = parse(web('pages/erp-produtos.vue'), { filename })
    assert.deepEqual(errors, [])
    const setup = descriptor.scriptSetup.content
    assert.match(setup, /definePageMeta\(\{ middleware: \['admin', 'erp'\] \}\)/)
    assert.match(setup, /\nconst telaProdutos = useTelaErpProdutos\(\)\nuseAjuda\(\(\) => \(telaProdutos\.value === 'lista' \? AJUDA_LISTA : null\)\)\n/,
      'só na lista (ou marca que não deu para ler)')
    const fonte = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
    const st = fonte.statements.find((s) => ts.isVariableStatement(s)
      && s.declarationList.declarations.some((d) => d.name.getText(fonte) === 'AJUDA_LISTA'))
    assert.ok(st, 'AJUDA_LISTA existe na página')
    const AJUDA = new Function(`${transpile(st.getText(fonte))}\nreturn AJUDA_LISTA`)()
    assert.equal(AJUDA.titulo, 'Produtos 2', 'o painel diz "Ajuda · Produtos 2"')
    assert.deepEqual(AJUDA.conteudo.map((s) => s.titulo), ['Para que serve', 'Como ler a lista', 'Barra de botões', 'Passo a passo', 'Observação'])
    const secao = (t) => AJUDA.conteudo.find((s) => s.titulo === t)
    const termos = (t) => secao(t).itens.map((i) => i.termo)
    assert.deepEqual(secao('Para que serve').itens, [
      'Mostra todos os produtos e kits, com custo e estoque, e abre o cadastro de cada um.',
      'Aqui se consulta o cadastro e se completa o que fica no DaVinci (cor, condição, fotos).',
    ])
    assert.deepEqual(termos('Como ler a lista'), ['Descrição', 'Custo', 'Estoque', 'Abaixo do mínimo', 'Fotos e Embalagem'])
    assert.deepEqual(termos('Barra de botões'), ['Buscar', 'Estoque, Tags, Categoria e Situação', 'Layout', 'Excel', 'Atualizar',
      'Configuração', 'Selecionar todos', 'Lixeira'])
    for (const i of [...secao('Como ler a lista').itens, ...secao('Barra de botões').itens]) {
      assert.equal(typeof i.texto, 'string', `${i.termo}: termo em negrito + explicação`)
      assert.equal(i.cartao, undefined)
    }
    assert.equal(secao('Passo a passo').numerada, true)
    assert.deepEqual(secao('Passo a passo').itens, [
      'Busque o produto pelo código ou pelo nome.',
      'Se precisar, filtre por Estoque, Tags, Categoria ou Situação.',
      'Em Layout, marque as colunas que quer ver.',
      'Clique no nome para abrir o cadastro.',
      'Clique no número do estoque para ver os lançamentos.',
    ])
    assert.equal(secao('Observação').numerada, undefined)
    assert.deepEqual(secao('Observação').itens, [
      'Mudar um filtro volta para a primeira página e desmarca os produtos selecionados.',
      'Os filtros voltam ao normal quando a página é recarregada.',
      'A lista mostra 100 produtos por página (Anterior e Próxima).',
    ])
    const tudo = JSON.stringify(AJUDA)
    for (const trecho of ['"—\\" quer dizer sem custo', 'no kit, quantos kits dá para montar', 'no kit, as peças dele',
      'o estoque está menor que o estoque mínimo do produto', '(\\"3 fotos\\", \\"2 arquivos\\")', 'código (SKU), nome ou EAN',
      'Tags é a tag de envio (o fim do código)', 'fica lembrado neste navegador', 'não segue a busca nem os filtros da tela',
      'não muda os anúncios nem a Tabela de Preços', 'Trocar a Tag muda o código do produto', '(até 100)',
      'a seleção continua ao trocar de página', 'Hoje a exclusão é recusada com um aviso',
      'Produto com estoque ou que faz parte de kit nunca é excluído']) {
      assert.ok(tudo.includes(trecho), `o texto fala de: ${trecho}`)
    }

    // Com o composable de verdade: a regra pela tela e o painel que fecha quando o "?" some.
    const estado = novoEstado()
    const { useAjuda, useAjudaAtual, useAjudaAberta } = carregar('composables/useAjuda.ts', estado,
      (s) => s.replaceAll('import.meta.client', 'true'))
    const { useTelaErpProdutos: usarTela } = carregar('composables/useTelaErpProdutos.ts', estado)
    const atual = useAjudaAtual()
    const aberta = useAjudaAberta()
    const telaProdutos = usarTela()
    const pagina = Vue.effectScope()
    pagina.run(() => useAjuda(() => (telaProdutos.value === 'lista' ? AJUDA : null)))
    assert.equal(Vue.toRaw(atual.value), AJUDA, 'na lista: o "?" com a Ajuda · Produtos 2')
    aberta.value = true
    telaProdutos.value = 'cadastro'
    await Vue.nextTick()
    assert.equal(atual.value, null, 'produto aberto: sem "?" por enquanto')
    assert.equal(aberta.value, false, 'o "?" sumiu com o painel aberto: o painel fecha')
    telaProdutos.value = 'lista'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), AJUDA, 'voltou à lista: o "?" volta (fechado)')
    assert.equal(aberta.value, false)
    aberta.value = true
    telaProdutos.value = 'anuncios'
    await Vue.nextTick()
    assert.equal(atual.value, null, 'aba Anúncios: sem "?"')
    assert.equal(aberta.value, false)
    telaProdutos.value = 'lista'
    await Vue.nextTick()
    pagina.stop()
    assert.equal(atual.value, null, 'saiu do Produtos 2: a ajuda sai')

    // O SFC inteiro continua compilando.
    const script = compileScript(descriptor, { id: 'erp-produtos', inlineTemplate: false })
    assert.ok(script.bindings.AJUDA_LISTA)
  }

  console.log('PASS: ajuda do Produtos 2 — moldura lê e acompanha as marcas do ERP (lista, cadastro, Anúncios; sem ler = lista), "?" só na lista, painel fecha quando o "?" some, texto do pedido')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
