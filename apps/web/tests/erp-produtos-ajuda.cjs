// Run from apps/web: node tests/erp-produtos-ajuda.cjs
// Ajuda do Produtos 2 (M-145, 28/11/2026): o mesmo "?" e o mesmo painel da Tabela de Preços, com o
// texto "Ajuda · Produtos 2" na lista. A moldura (ErpTelas) lê as marcas que o ERP põe no próprio
// <body> (data-product-editor e data-products-tab) dentro do quadro do Produtos 2 e acompanha as
// mudanças. O que este teste trava:
//  · a regra, nesta ordem: produto aberto → "Ajuda · Cadastro do produto" (M-146); aba
//    Anúncios → sem "?"; lista ou marca que não deu para ler → a ajuda da lista;
//  · a moldura lê o <body> do quadro do Produtos 2 a cada carga, acompanha as marcas (só elas), troca
//    de <body> ao recarregar o ERP e, sem conseguir ler, fica na lista;
//  · com o composable de verdade: lista ↔ cadastro com o painel aberto só troca o texto; o "?" some
//    com o painel aberto → o painel fecha;
//  · o texto da página, da lista e do cadastro (seções, termos e frases do pedido).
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
  // M-256: a aba Movimentação tem a ajuda dela (o produto aberto continua vindo primeiro).
  assert.equal(telaDasMarcas({ dataset: { productEditor: 'false', productsTab: 'movimentacao' } }), 'movimentacao')
  assert.equal(telaDasMarcas({ dataset: { productEditor: 'true', productsTab: 'movimentacao' } }), 'cadastro')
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
    assert.equal(observadores[0].alvo, body1, 'lê o <body> do quadro do Estoque')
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
    // M-256: foi para a Movimentação.
    body1.dataset.productsTab = 'movimentacao'
    observadores[0].fn()
    assert.equal(tela.value, 'movimentacao')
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
    assert.match(setup, /definePageMeta\(\{ middleware: \['erp'\] \}\)/) // M-258: o middleware erp decide os dois níveis
    assert.match(setup, /\nconst telaProdutos = useTelaErpProdutos\(\)\n(?:\/\/[^\n]*\n)*const auth = useAuthStore\(\)\nuseAjuda\(\(\) => \(auth\.user\?\.erp !== true \? \(auth\.user\?\.erp_produtos === true && telaProdutos\.value !== 'movimentacao' \? AJUDA_CONSULTA : AJUDA_MOVIMENTACAO\) : telaProdutos\.value === 'lista' \? AJUDA_LISTA : telaProdutos\.value === 'cadastro' \? AJUDA_CADASTRO : telaProdutos\.value === 'movimentacao' \? AJUDA_MOVIMENTACAO : null\)\)\n/,
      'M-258: só a Movimentação (sem erp) → a dela sempre; lista (ou marca que não deu para ler) → a da lista; produto aberto → a do cadastro; Movimentação → a dela (M-256); Anúncios → nada')
    const fonte = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
    const constante = (nome) => {
      const st = fonte.statements.find((s) => ts.isVariableStatement(s)
        && s.declarationList.declarations.some((d) => d.name.getText(fonte) === nome))
      assert.ok(st, `${nome} existe na página`)
      return new Function(`${transpile(st.getText(fonte))}\nreturn ${nome}`)()
    }
    const AJUDA = constante('AJUDA_LISTA')
    const CADASTRO = constante('AJUDA_CADASTRO')
    const MOVIMENTACAO = constante('AJUDA_MOVIMENTACAO')
    // M-256: a ajuda própria da aba Movimentação. M-389: o texto exato do pedido, na ordem (o travessão é do painel).
    assert.equal(MOVIMENTACAO.titulo, 'Movimentação', 'o painel diz "Ajuda · Movimentação"')
    assert.deepEqual(MOVIMENTACAO.conteudo, [{ titulo: 'Como ler a lista', itens: [
      { termo: 'Estoque', texto: 'o disponível de cada tag de envio; Total soma as tags. Clique no número para ver só aquela tag; clique no Total para voltar.' },
      { termo: 'Entrada e Saída', texto: 'clique para ver quem lançou e os pedidos; na linha com várias tags, clique antes na tag.' },
      { termo: 'Saldo e Reserva', texto: 'os de agora' },
      { termo: 'Pedidos enviados', texto: 'pedidos das saídas do período.' },
      { termo: 'Pedidos conferidos', texto: 'só conta o pedido se o Conferido do código foi marcado no mesmo dia da saída.' },
      { termo: 'Conferido', texto: 'na linha com várias tags, clique na tag para conferir; o traço diz que só parte foi conferida.' },
      { termo: 'Layout', texto: 'o Filtrar escolhe o que aparece na lista. Em Estoque, cada tag de envio mostra o saldo; o Filtrar de Estoque escolhe as tags e as contas passam a ser só delas. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.' },
    ] }])
    assert.ok(!/Bling/.test(JSON.stringify(MOVIMENTACAO)), 'sem citar o Bling')
    assert.equal(AJUDA.titulo, 'Estoque', 'o painel diz "Ajuda · Estoque"')
    assert.deepEqual(AJUDA.conteudo.map((s) => s.titulo), ['Para que serve', 'Como ler a lista', 'Barra de botões', 'Passo a passo', 'Observação'])
    const secao = (t) => AJUDA.conteudo.find((s) => s.titulo === t)
    const termos = (t) => secao(t).itens.map((i) => i.termo)
    assert.deepEqual(secao('Para que serve').itens, [
      'Mostra todos os produtos e kits, com custo e estoque, e abre o cadastro de cada um.',
      'Aqui se consulta o cadastro e se completa o que fica no DaVinci (cor, condição, fotos).',
    ])
    // M-231: o item "Abaixo do mínimo" saiu (a lista não mostra mais o aviso).
    assert.deepEqual(termos('Como ler a lista'), ['Descrição', 'Condição', 'Custo', 'Estoque', 'Fotos e Embalagem'])
    assert.ok(!/Abaixo do mínimo|estoque mínimo/.test(JSON.stringify(AJUDA)), 'sem o item e sem o texto dele')
    // M-200: a Condição, logo depois da Descrição, com o texto exato do pedido; nada de selo Avulso/Salvado
    // nem de Bling na lista.
    assert.equal(secao('Como ler a lista').itens.find((i) => i.termo === 'Condição').texto,
      'fica logo depois da Descrição: Novo ou Salvado.')
    assert.ok(!/selo Avulso|selo "Avulso"|Bling/.test(JSON.stringify(AJUDA)), 'sem o selo ao lado do nome e sem citar o Bling')
    // M-231: Incluir logo depois de Configuração, com o texto exato do pedido.
    // M-629: sai o botão Categoria da barra; a categoria do produto se filtra no Layout (Produto categoria).
    // M-742 (10/12/2026): o Incluir tem só o Novo produto (o Copiar produto saiu da tela e da ajuda).
    assert.deepEqual(termos('Barra de botões'), ['Buscar', 'Estoque, Tags e Situação', 'Layout', 'Excel', 'Atualizar',
      'Configuração', 'Incluir', 'Selecionar todos', 'Lixeira'])
    assert.equal(secao('Barra de botões').itens.find((i) => i.termo === 'Incluir').texto,
      'Novo produto: o cadastro em branco de um produto novo, com os campos obrigatórios. Os kits do celular são criados sozinhos. Só administrador.')
    assert.ok(!/Copiar produto|copia um produto|outra tag de envio/.test(JSON.stringify(AJUDA)), 'a ajuda não oferece a cópia')
    {
      const lista = fs.readFileSync(path.resolve(__dirname, '../../api/app/erp_local/static/product-list.js'), 'utf8')
      assert.ok(lista.includes('data-bar-menu="incluir"') && lista.includes('data-novo-open') && !lista.includes('data-copy-open'),
        'a tela tem o Incluir com o Novo produto, sem o Copiar')
    }
    // M-529 (revisão): o MEGA saiu da sub-aba Produtos da tela Vendas e mora no fim do Configuração; o filtro
    // Mídias de lá virou a caixa "Sem pasta" do Filtrar de Fotos. Os nomes são os da tela (product-list.js).
    assert.equal(secao('Barra de botões').itens.find((i) => i.termo === 'Configuração').texto,
      'altera de uma vez, nos produtos marcados, Categoria ou Preço. O Preço daqui é um preço interno do cadastro: não muda os anúncios nem a tela Vendas. No fim do menu fica Fotos no MEGA: o selo da conta MEGA (desconectado, clique para conectar), "Vincular pastas pelo nome…" (mostra a prévia antes de ligar; na prévia, "Criar pastas no MEGA…") e "Recontar fotos e embalagens".')
    assert.equal(secao('Como ler a lista').itens.find((i) => i.termo === 'Fotos e Embalagem').texto,
      'colunas que se ligam no Layout; o selo ("3 fotos", "2 arquivos") abre a janela de arquivos e "—" quer dizer sem arquivo. No Filtrar do Layout, Fotos tem "Com fotos", "Sem fotos" e "Sem pasta" (sem pasta de fotos no MEGA).')
    {
      const lista = fs.readFileSync(path.resolve(__dirname, '../../api/app/erp_local/static/product-list.js'), 'utf8')
      for (const nome of ['>Fotos no MEGA<', 'Vincular pastas pelo nome…', 'Criar pastas no MEGA…', 'Recontar fotos e embalagens',
        'MEGA desconectado — Conectar', "photo:['Com fotos','Sem fotos','Sem pasta']"]) {
        assert.ok(lista.includes(nome), `a tela tem: ${nome}`)
      }
    }
    assert.equal(secao('Barra de botões').itens.find((i) => i.termo === 'Estoque, Tags e Situação').texto.split('. ')[1],
      'A categoria do produto se filtra no Layout, no "Filtrar" da coluna Produto categoria')
    {
      const lista = fs.readFileSync(path.resolve(__dirname, '../../api/app/erp_local/static/product-list.js'), 'utf8')
      assert.ok(lista.includes("${['stock','tag','situation'].map(catalogFilterMenu)"), 'a barra da tela não tem mais a Categoria')
      assert.ok(lista.includes("['category','Produto categoria','Produto categoria',"), 'a coluna do Layout chama-se Produto categoria')
    }
    for (const i of [...secao('Como ler a lista').itens, ...secao('Barra de botões').itens]) {
      assert.equal(typeof i.texto, 'string', `${i.termo}: termo em negrito + explicação`)
      assert.equal(i.cartao, undefined)
    }
    // M-229: o Layout diz que as seis colunas novas começam desmarcadas (o texto exato do pedido).
    // M-255: e, no fim, a frase da caixinha "Tabela de estoque" (o texto exato do pedido).
    // M-294: a Prioridade entra nas que começam desmarcadas.
    // M-481: e termina dizendo como mudar a ordem das colunas.
    assert.equal(secao('Barra de botões').itens.find((i) => i.termo === 'Layout').texto,
      'escolhe as colunas (fica lembrado neste navegador) e, em "Filtrar", filtra por coluna. Certificado, Composição, Dimensões, DUIMP, Formato, Garantia e Prioridade começam desmarcadas. Tabela de estoque deixa o quadro da direita sempre na tela; desligada, ele aparece ao clicar no estoque e some no segundo clique. Em Estoque, cada tag de envio mostra o saldo; o Filtrar vale para o Total (Geral) ou para uma tag. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.')
    // M-371: o Excel segue o filtro do Estoque (é o mesmo da tela) e nenhum outro. M-460: só ativos, uma linha por
    // número, e o Custo do composto.
    assert.equal(secao('Barra de botões').itens.find((i) => i.termo === 'Excel').texto,
      'baixa a lista em Excel, uma linha por número, como na tela. Leva só os ativos, ou o que estiver marcado em Situação; o que baixar é escolhido no próprio menu (não segue a busca nem os filtros da tela, só o do Estoque). No produto composto, o Custo é a soma das peças.')
    assert.equal(secao('Passo a passo').numerada, true)
    assert.deepEqual(secao('Passo a passo').itens, [
      'Busque o produto pelo código ou pelo nome.',
      'Se precisar, filtre por Estoque, Tags ou Situação; a categoria do produto, no Layout (Produto categoria › Filtrar).',
      'Em Layout, marque as colunas que quer ver. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.',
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
    for (const trecho of ['"—\\" quer dizer sem custo', 'no kit, quantos dá para montar', 'no kit, as peças dele',
      '(\\"3 fotos\\", \\"2 arquivos\\")', 'código (SKU), nome ou EAN',
      'Tags é a tag de envio: o fim do código ou, sem tag no código, a Tag de envio do cadastro', 'fica lembrado neste navegador', 'não segue a busca nem os filtros da tela',
      'não muda os anúncios nem a tela Vendas', '(até 100)',
      'a seleção continua ao trocar de página',
      'Produto com estoque ou que faz parte de kit ativo ou inativo nunca é excluído']) {
      assert.ok(tudo.includes(trecho), `o texto fala de: ${trecho}`)
    }
    assert.ok(!tudo.includes('exclusão é recusada'), 'M-460: o servidor aceita a exclusão')
    // Regra sem tag de armazém (10/12/2026): a Tag saiu do Configuração (a troca em massa foi desligada).
    assert.ok(!tudo.includes('Trocar a Tag') && !tudo.includes('Preço ou Tag'), 'a ajuda não oferece a troca de tag')

    // M-363 (03/12/2026): uma linha por produto; as tags de envio em Estoque e a soma em Total (a coluna
    // Tag de envio saiu da lista, então não há item dela aqui).
    const ler = secao('Como ler a lista').itens
    assert.equal(ler.find((i) => i.termo === 'Estoque').texto, 'o disponível de cada tag de envio (no kit, quantos dá para montar); Total soma as tags; clique no número para ver os lançamentos no quadro ao lado (no kit, as peças dele).')
    assert.ok(!ler.some((i) => /tag de envio/i.test(i.termo)))

    // M-146: o texto do cadastro do produto aberto.
    assert.equal(CADASTRO.titulo, 'Cadastro do produto', 'o painel diz "Ajuda · Cadastro do produto"')
    assert.deepEqual(CADASTRO.conteudo.map((s) => s.titulo), ['Para que serve', 'Como ler os campos', 'Arquivos', 'Passo a passo', 'Observação'])
    const secaoC = (t) => CADASTRO.conteudo.find((s) => s.titulo === t)
    assert.deepEqual(secaoC('Para que serve').itens, [
      'Mostra tudo do produto em uma tela: identificação, certificado, dimensões, venda e arquivos.',
      'Os campos de fundo cinza são travados nesta tela (Nome, Código, Situação, Custo, as medidas "Real", Número e Validade).',
    ])
    // M-186/M-187: o item "EAN, Modelo, Certificado, Número e Validade" virou 5, na ordem da tela.
    // M-211: na ordem da tela, Composição e Produto modelo antes da Cor (1ª linha: Nome | Composição |
    // Produto modelo | Cor | …) e o Modelo vira "Modelo do certificado", depois do Certificado.
    // M-251: o Produto modelo fabricante depois do Produto modelo (a ordem da tela).
    // M-276: o NCM entre Condição de venda e DUIMP padrão (a ordem da tela).
    // M-294: a Prioridade depois da Tag de envio (a ordem da tela); M-366: o item Tag de envio virou Envio.
    // M-533: a aba Fiscal, a última da ficha (depois da Estrutura): Origem fiscal (novo), NCM e DUIMP padrão, no fim.
    assert.deepEqual(secaoC('Como ler os campos').itens.map((i) => i.termo), ['Asterisco (*)', 'Composição', 'Produto modelo', 'Produto modelo fabricante', 'Cor',
      'EAN', 'Certificado', 'Modelo do certificado', 'Número e Validade', 'Garantia (meses)', 'Dimensões', 'Centro de custo e Categoria',
      'Categoria de venda', 'Envio', 'Prioridade', 'Regras de prioridade', 'Condição', 'Condição de venda', 'Origem fiscal', 'NCM', 'DUIMP padrão'])
    const item = (termo) => secaoC('Como ler os campos').itens.find((i) => i.termo === termo).texto
    assert.deepEqual(['EAN', 'Certificado', 'Modelo do certificado', 'Número e Validade', 'Garantia (meses)'].map(item), [
      'o administrador digita; grava ao sair do campo e vale em todas as tags.',
      'escolha no menu uma das certificações de Compras › Certificações.',
      'vem do certificado; sem certificado fica vazio.',
      'só leitura; vêm do certificado.',
      'o administrador digita, de 0 a 120 (0 = sem garantia); grava ao sair do campo e vale em todas as tags.',
    ])
    // M-211: os textos exatos do pedido (sem citar o Bling); o item antigo do Modelo saiu.
    assert.deepEqual(['Composição', 'Produto modelo'].map(item), [
      'grava na hora; uma só, das cadastradas para o centro de custo do produto (Cadastros › Estoque composição). No kit, vem sozinha quando o código bate com a estrutura.',
      'grava na hora; um só, dos cadastrados para o centro de custo do produto (Cadastros › Estoque modelo).',
    ])
    // M-655: as sub-abas de Cadastros com os nomes novos; nada mais cita "Cadastros › Produtos …".
    assert.ok(!/Cadastros › Produtos (composição|modelo|condições|cor|categoria)/.test(JSON.stringify(CADASTRO)), 'sem os nomes antigos das sub-abas')
    // M-366: o texto exato do pedido. M-463: e, no fim, a Tag de envio do produto sem tag no código.
    assert.equal(item('Envio'), 'o estoque de cada tag; Total soma todas. O que se salva vale para todas as tags. Passe o mouse na tag para ver o resumo e lançar Entrada, Saída ou Transferir. No produto sem tag no código (ex.: z0218), a Tag de envio, em cima da tabela, diz em qual tag o estoque dele conta; só o administrador muda, e o código continua igual.')
    // M-294: a Prioridade logo depois (a ordem da tela), com o texto exato do pedido.
    assert.equal(item('Prioridade'), 'o sistema envia primeiro a tag escolhida, se tiver estoque, e troca o produto nos pedidos Em aberto. Só em produto simples com o mesmo número em outra tag; vale para o número inteiro.')
    // M-372: as regras, depois da Prioridade, com o texto exato do pedido.
    assert.equal(item('Regras de prioridade'), 'a geral dá a ordem das tags; a específica vale mais, nos dias e horários marcados, pela hora em que o pedido entrou. Sai pela primeira tag com estoque.')
    // M-251: o texto exato do pedido. M-514: sem a frase do cinza (o campo mostra só o gravado).
    assert.equal(item('Produto modelo fabricante'), 'o administrador digita; grava ao sair do campo e vale em todas as tags.')
    // M-276: o texto exato do pedido; a DUIMP padrão continua igual.
    assert.equal(item('NCM'), 'o administrador digita os 8 números; grava ao sair do campo e vale em todas as tags. Em branco, mostra em cinza o do cadastro fiscal (só informa). A nota só usa este NCM nos faturadores liberados para isso.')
    assert.equal(item('DUIMP padrão'), 'grava ao sair do campo.')
    // M-533: o item novo, com a regra da aba Fiscal (o menu de Cadastros › Origem fiscal, só o administrador muda).
    assert.equal(item('Origem fiscal'), 'o administrador escolhe no menu uma das de Cadastros › Origem fiscal (0 a 8); grava na hora e vale em todas as tags.')
    assert.equal(secaoC('Como ler os campos').itens.find((i) => i.termo === 'Modelo'), undefined, 'o "Modelo" virou "Modelo do certificado"')
    assert.ok(!JSON.stringify(CADASTRO).includes('Com certificado que tem número, é o do certificado e trava'), 'o texto antigo do Modelo saiu')
    assert.ok(!/Bling/.test(JSON.stringify(CADASTRO)), 'sem citar o Bling')
    assert.deepEqual(secaoC('Arquivos').itens.map((i) => i.termo), ['Fotos e Embalagem', 'Fotos medidas e Fotos salvado', '+ Adicionar'])
    for (const i of [...secaoC('Como ler os campos').itens, ...secaoC('Arquivos').itens]) {
      assert.equal(typeof i.texto, 'string', `${i.termo}: termo em negrito + explicação`)
      assert.ok(!i.texto.startsWith('—') && !i.texto.startsWith(' '), `${i.termo}: o travessão é do painel`)
      assert.equal(i.cartao, undefined)
    }
    for (const t of ['Para que serve', 'Como ler os campos', 'Arquivos', 'Observação']) assert.equal(secaoC(t).numerada, undefined)
    assert.equal(secaoC('Passo a passo').numerada, true)
    assert.deepEqual(secaoC('Passo a passo').itens, [
      'Confira os campos com asterisco (*): os de fundo branco se preenchem aqui; os de fundo cinza são travados nesta tela.',
      'Preencha as medidas de Anúncio.',
      'Escolha Cor, Categoria e Condição.',
      'Envie as fotos, a embalagem e as fotos das medidas.',
      'Clique em Fechar para salvar e voltar à lista.',
    ])
    assert.deepEqual(secaoC('Observação').itens, [
      'Só mude a Categoria de venda se quiser mudar o preço da linha inteira.',
      'Cor, EAN, Garantia, Centro de custo, Condição, NCM, DUIMP padrão e as medidas de Anúncio valem para o mesmo código em qualquer tag (ex.: dg115.ci e dg115.sp).',
      'Fechar volta para a lista com a busca, os filtros e a página em que você estava.',
      'Com a Ajuda aberta, o botão Fechar fica atrás deste painel; clique no "?" para fechar a Ajuda.',
      'Nos kits, a aba Estrutura mostra os componentes.',
      'Esta tela é só para administradores.',
    ])
    // M-201: o texto exato da Condição (uma só); o "aceita mais de uma" saiu.
    assert.equal(item('Condição'), 'grava na hora; uma só: Novo ou Salvado (as de Cadastros › Estoque condições).')
    assert.ok(!JSON.stringify(CADASTRO).includes('aceita mais de uma'), 'o texto antigo da Condição saiu')
    const tudoC = JSON.stringify(CADASTRO)
    assert.ok(!JSON.stringify(CADASTRO).includes('só leitura; vêm da Tabela de Preços e do certificado do produto'), 'o texto antigo saiu')
    // M-529: o EAN da linha deixa de ser a reserva (a frase saiu).
    assert.ok(!tudoC.includes('vale o da linha da tela Vendas'), 'o EAN da linha não é mais a reserva')
    // M-529 (fechamento): a sub-aba Produtos de Vendas saiu; a Garantia é digitada no produto (M-525).
    assert.ok(!/Vendas › Produtos/.test(JSON.stringify([AJUDA, CADASTRO, MOVIMENTACAO])), 'nada manda à sub-aba que saiu')
    for (const trecho of ['É só um aviso: nada é recusado',
      'fica guardada aqui e grava ao sair do campo', 'pede confirmação, porque muda o preço da linha inteira',
      'Fica travada em produto sem linha ou quando o Centro de custo é de outro departamento',
      'O que se salva vale para todas as tags', 'uma só: Novo ou Salvado (as de Cadastros › Estoque condições)',
      'abre uma janela própria', 'duas linhas também podem dividir uma pasta', 'valem para o mesmo código em qualquer tag.']) {
      assert.ok(tudoC.includes(trecho), `o cadastro fala de: ${trecho}`)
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
    pagina.run(() => useAjuda(() => (telaProdutos.value === 'lista' ? AJUDA : telaProdutos.value === 'cadastro' ? CADASTRO : telaProdutos.value === 'movimentacao' ? MOVIMENTACAO : null)))
    assert.equal(Vue.toRaw(atual.value), AJUDA, 'na lista: o "?" com a Ajuda · Estoque')
    aberta.value = true
    telaProdutos.value = 'cadastro'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), CADASTRO, 'produto aberto: a Ajuda · Cadastro do produto')
    assert.equal(aberta.value, true, 'painel aberto: só troca o texto')
    telaProdutos.value = 'lista'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), AJUDA, 'fechou o produto: volta a ajuda da lista')
    assert.equal(aberta.value, true, 'painel aberto: só troca o texto')
    aberta.value = false
    telaProdutos.value = 'cadastro'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), CADASTRO, 'painel fechado: o "?" já abre o texto do cadastro')
    assert.equal(aberta.value, false, 'abrir o produto não abre o painel')
    aberta.value = true
    telaProdutos.value = 'anuncios'
    await Vue.nextTick()
    assert.equal(atual.value, null, 'do cadastro para Anúncios: sem "?"')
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
    // M-256: a aba Movimentação com a ajuda dela; com o painel aberto, ir à lista só troca o texto.
    telaProdutos.value = 'movimentacao'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), MOVIMENTACAO, 'aba Movimentação: a Ajuda · Movimentação')
    aberta.value = true
    telaProdutos.value = 'lista'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), AJUDA)
    assert.equal(aberta.value, true, 'painel aberto: só troca o texto')
    aberta.value = false
    telaProdutos.value = 'lista'
    await Vue.nextTick()
    pagina.stop()
    assert.equal(atual.value, null, 'saiu do Estoque: a ajuda sai')

    // O SFC inteiro continua compilando.
    const script = compileScript(descriptor, { id: 'erp-produtos', inlineTemplate: false })
    assert.ok(script.bindings.AJUDA_LISTA)
    assert.ok(script.bindings.AJUDA_CADASTRO)
    assert.ok(script.bindings.AJUDA_MOVIMENTACAO)
  }

  console.log('PASS: ajuda do Estoque — moldura lê e acompanha as marcas do ERP (lista, cadastro, Anúncios; sem ler = lista), "?" na lista e no cadastro (painel aberto só troca o texto), painel fecha quando o "?" some, textos dos pedidos')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
