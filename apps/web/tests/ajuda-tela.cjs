// Run from apps/web: node tests/ajuda-tela.cjs
// Ajuda por tela (M-18, 23/11/2026): o "?" na barra do topo, à esquerda da engrenagem do tema (M-236; era a lua),
// só aparece quando a tela aberta registrou a sua ajuda (useAjuda); clicar abre
// e fecha o painel à direita (440px, abaixo da barra do topo, rolagem própria),
// "Ajuda · <tela>", sem X; Esc fecha. A primeira ajuda é a da aba Tabela de Preços.
// Aqui: o composable de verdade (com useState de mentira), o "?" e o painel
// renderizados (Vue SSR), o script do painel com dublês de window/document, o
// layout e o texto da página.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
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
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')

// useState do Nuxt: um estado reativo por chave (como o payload.state).
function novoEstado() {
  const estado = Vue.reactive({})
  return (chave, inicio) => {
    if (!(chave in estado)) estado[chave] = inicio()
    return Vue.toRef(estado, chave)
  }
}

function carregarComposable(useState, client = true) {
  const mod = { exports: {} }
  const fonte = web('composables/useAjuda.ts').replaceAll('import.meta.client', String(client))
  new Function('module', 'exports', 'require', 'useState', transpile(fonte))(
    mod, mod.exports, (n) => (n === 'vue' ? Vue : require(n)), useState,
  )
  return mod.exports
}

function compilarTemplate(fonte, nome) {
  const { code, errors } = compileTemplate({ source: fonte, filename: nome, id: nome, compilerOptions: { isTS: true } })
  assert.deepEqual(errors, [], `${nome}: o template compila`)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(code))(require, mod, mod.exports)
  return mod.exports.render
}
async function renderizar(render, ctx, components = {}) {
  const app = Vue.createSSRApp({ setup: () => ctx, render, components })
  app.config.warnHandler = () => {}
  return semComentarios(await renderToString(app))
}

async function principal() {
  // ------------------------------------------------ o composable
  {
    const { useAjuda, useAjudaAtual, useAjudaAberta } = carregarComposable(novoEstado())
    const atual = useAjudaAtual()
    const aberta = useAjudaAberta()
    assert.equal(atual.value, null, 'sem página com ajuda: o "?" não aparece')
    assert.equal(aberta.value, false)

    const A = { titulo: 'Tela A', conteudo: [] }
    const B = { titulo: 'Tela B', conteudo: [] }
    const paginaA = Vue.effectScope()
    paginaA.run(() => useAjuda(A))
    assert.equal(Vue.toRaw(atual.value), A, 'a página registra a ajuda dela')
    aberta.value = true

    // Navegou de A para B: B registra antes de A desmontar — A não apaga a de B.
    const paginaB = Vue.effectScope()
    paginaB.run(() => useAjuda(B))
    paginaA.stop()
    assert.equal(Vue.toRaw(atual.value), B, 'a página que sai não apaga a ajuda da que entrou')
    assert.equal(aberta.value, true)

    // Saiu para uma tela sem ajuda: a ajuda some e o painel fecha.
    paginaB.stop()
    assert.equal(atual.value, null, 'saiu da página: a ajuda some')
    assert.equal(aberta.value, false, 'e o painel fecha')

    // Por função: só numa aba da página (como a Tabela de Preços).
    const aba = Vue.ref('tabela')
    const pagina = Vue.effectScope()
    pagina.run(() => useAjuda(() => (aba.value === 'tabela' ? A : null)))
    assert.equal(Vue.toRaw(atual.value), A)
    aberta.value = true
    aba.value = 'contas'
    await Vue.nextTick()
    assert.equal(atual.value, null, 'outra aba sem ajuda: o "?" some')
    assert.equal(aberta.value, false)
    aba.value = 'tabela'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), A, 'voltou à aba: a ajuda volta (fechada)')
    assert.equal(aberta.value, false)
    pagina.stop()
    assert.equal(atual.value, null)

    // M-59: duas abas com ajuda (Tabela de Preços e Contas). Trocar de aba com
    // o painel aberto: continua aberto e o texto acompanha a aba.
    const C = { titulo: 'Contas', conteudo: [] }
    const aba2 = Vue.ref('tabela')
    const pagina2 = Vue.effectScope()
    pagina2.run(() => useAjuda(() => (aba2.value === 'tabela' ? A : aba2.value === 'contas' ? C : null)))
    aberta.value = true
    aba2.value = 'contas'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), C, 'aba Contas: a ajuda dela')
    assert.equal(aberta.value, true, 'o painel aberto continua aberto')
    aba2.value = 'tabela'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), A, 'voltou à Tabela: o texto acompanha')
    assert.equal(aberta.value, true)
    aba2.value = 'produtos'
    await Vue.nextTick()
    assert.equal(atual.value, null, 'aba Produtos: sem ajuda')
    assert.equal(aberta.value, false, 'e o painel fecha')
    aba2.value = 'contas'
    await Vue.nextTick()
    assert.equal(Vue.toRaw(atual.value), C)
    assert.equal(aberta.value, false, 'voltou de uma aba sem ajuda: fechado')
    pagina2.stop()
    assert.equal(atual.value, null)

    // No servidor não registra: a barra do topo já saiu sem o "?" (hidratação igual).
    const servidor = carregarComposable(novoEstado(), false)
    const escopo = Vue.effectScope()
    escopo.run(() => servidor.useAjuda(A))
    assert.equal(servidor.useAjudaAtual().value, null, 'no servidor: sem ajuda; o navegador registra')
    escopo.stop()
  }

  // ------------------------------------------------ o "?" da barra do topo
  {
    const fonte = web('components/AppTopbar.vue')
    const { descriptor, errors } = parse(fonte, { filename: 'AppTopbar.vue' })
    assert.deepEqual(errors, [])
    const setup = descriptor.scriptSetup.content
    assert.match(setup, /import \{[^}]*\bHelpCircle\b[^}]*\} from 'lucide-vue-next'/)
    assert.match(setup, /const ajuda = useAjudaAtual\(\)/)
    assert.match(setup, /const ajudaAberta = useAjudaAberta\(\)/)
    assert.match(setup, /function alternarAjuda\(\) \{\n {2}ajudaAberta\.value = !ajudaAberta\.value\n\}/, 'clicar de novo fecha (toggle)')
    const tpl = descriptor.template.content
    const a = tpl.indexOf('<button\n        v-if="ajuda"')
    const b = tpl.indexOf('</button>', a) + '</button>'.length
    assert.ok(a > 0, 'o "?" está na barra do topo')
    // M-236 (02/12/2026): a lua saiu; no lugar dela, a engrenagem "Tema" (logo à esquerda do sino).
    assert.ok(b < tpl.indexOf('<AppTemaEngrenagem />'), 'à esquerda da engrenagem do tema')
    assert.ok(a > tpl.indexOf('class="ml-auto'), 'no grupo da direita, junto da engrenagem e do sino')

    const render = compilarTemplate(tpl.slice(a, b), 'ajuda-botao.vue')
    const icone = { name: 'HelpCircle', render: () => Vue.h('svg', { 'data-icone': 'HelpCircle' }) }
    const ctx = (o = {}) => ({ ajuda: { titulo: 'Tabela de Preços', conteudo: [] }, ajudaAberta: false, alternarAjuda() {}, ...o })
    const fechado = await renderizar(render, ctx(), { HelpCircle: icone })
    assert.match(fechado, /class="rounded-lg h-11 w-11 lg:h-9 lg:w-9 grid place-items-center hover:text-foreground hover:bg-muted text-muted-foreground"/, 'mesmo tamanho e classe da engrenagem do tema')
    assert.match(fechado, /aria-label="Ajuda"/)
    assert.match(fechado, /title="Ajuda"/)
    assert.match(fechado, /aria-expanded="false"/)
    assert.match(fechado, /data-icone="HelpCircle"/)
    assert.doesNotMatch(fechado.replace(/<[^>]*>/g, ''), /Ajuda/, 'só o ícone, sem o texto "Ajuda"')
    const aberto = await renderizar(render, ctx({ ajudaAberta: true }), { HelpCircle: icone })
    assert.match(aberto, /hover:bg-muted text-foreground bg-muted"/, 'aberto: o ícone fica destacado')
    assert.match(aberto, /aria-expanded="true"/)
    assert.equal(await renderizar(render, ctx({ ajuda: null }), { HelpCircle: icone }), '', 'tela sem ajuda: sem o "?"')
  }

  // ------------------------------------------------ o painel (template)
  {
    const fonte = web('components/AppAjudaPainel.vue')
    const { descriptor, errors } = parse(fonte, { filename: 'AppAjudaPainel.vue' })
    assert.deepEqual(errors, [])
    const render = compilarTemplate(descriptor.template.content, 'AppAjudaPainel.vue')
    const ajuda = {
      titulo: 'Tabela de Preços',
      conteudo: [
        { titulo: 'Para que serve', itens: ['Mostra o preço.'] },
        { titulo: 'Barra', itens: [{ termo: 'Excel', texto: 'baixa tudo.' }] },
        { titulo: 'Passo a passo', numerada: true, itens: ['Um.', 'Dois.'] },
      ],
    }
    const html = await renderizar(render, { aberta: true, ajuda, topo: 57 })
    assert.match(html, /<aside id="davinci-ajuda" class="fixed right-0 bottom-0 z-\[35\] flex flex-col border-l bg-background shadow-xl"/, 'à direita, até o fim da tela, borda à esquerda e sombra')
    assert.match(html, /style="top:57px;width:min\(440px, 100vw\);"/, 'abaixo da barra do topo, 440px')
    assert.match(html, /aria-label="Ajuda · Tabela de Preços"/)
    assert.match(html, /<h2[^>]*>Ajuda · Tabela de Preços<\/h2>/)
    assert.match(html, /class="flex-1 overflow-y-auto/, 'rolagem própria')
    assert.match(html, /<h3[^>]*>Para que serve<\/h3><ul class="space-y-1 pl-5 text-muted-foreground list-disc"><li>Mostra o preço\.<\/li><\/ul>/)
    assert.match(html, /<li><strong class="font-semibold text-foreground">Excel<\/strong> — baixa tudo\.<\/li>/)
    assert.match(html, /<ol class="space-y-1 pl-5 text-muted-foreground list-decimal"><li>Um\.<\/li><li>Dois\.<\/li><\/ol>/, 'passo a passo numerado')
    assert.doesNotMatch(html, /<button/, 'sem botão X')
    assert.equal(await renderizar(render, { aberta: false, ajuda, topo: 57 }), '', 'fechado: nada')
    assert.equal(await renderizar(render, { aberta: true, ajuda: null, topo: 57 }), '', 'sem ajuda: nada')
    assert.doesNotMatch(descriptor.template.content, /v-html/, 'o texto é só texto')
  }

  // ------------------------------------------------ o painel (script): Esc fecha, mede o topo
  {
    const fonte = web('components/AppAjudaPainel.vue')
    const { descriptor } = parse(fonte, { filename: 'AppAjudaPainel.vue' })
    const script = compileScript(descriptor, { id: 'ajuda-painel' })
    const codigo = transpile(script.content.replaceAll('import.meta.client', 'true'))
    const desmontar = []
    const vue = { ...Vue, onBeforeUnmount: (fn) => desmontar.push(fn) }
    let escutas = []
    const win = {
      addEventListener: (ev, fn) => escutas.push([ev, fn]),
      removeEventListener: (ev, fn) => { escutas = escutas.filter(([e, f]) => e !== ev || f !== fn) },
    }
    let fimDaBarra = 92.4
    const doc = { querySelector: (sel) => (sel === '.app-topbar' ? { getBoundingClientRect: () => ({ bottom: fimDaBarra }) } : null) }
    const useState = novoEstado()
    const { useAjudaAtual, useAjudaAberta } = carregarComposable(useState)
    const mod = { exports: {} }
    new Function('module', 'exports', 'require', 'useAjudaAtual', 'useAjudaAberta', 'window', 'document', codigo)(
      mod, mod.exports, (n) => (n === 'vue' ? vue : require(n)), useAjudaAtual, useAjudaAberta, win, doc,
    )
    const escopo = Vue.effectScope()
    const s = escopo.run(() => mod.exports.default.setup({}, { expose: () => {} }))
    const atual = useAjudaAtual()
    const aberta = useAjudaAberta()
    const teclar = (o) => { for (const [ev, fn] of escutas) if (ev === 'keydown') fn({ key: '', defaultPrevented: false, ...o }) }

    assert.deepEqual(escutas, [], 'fechado: não escuta nada')
    atual.value = { titulo: 'Tabela de Preços', conteudo: [] }
    aberta.value = true
    await Vue.nextTick()
    assert.deepEqual(escutas.map(([e]) => e).sort(), ['keydown', 'resize'])
    assert.equal(s.topo.value, 92, 'começa onde a barra do topo termina (não a cobre)')
    fimDaBarra = 56
    for (const [ev, fn] of escutas) if (ev === 'resize') fn()
    assert.equal(s.topo.value, 56, 'mede de novo ao mudar o tamanho da janela')
    teclar({ key: 'a' })
    teclar({ key: 'Escape', defaultPrevented: true })
    assert.equal(aberta.value, true, 'outra tecla ou Esc já usado por outra coisa: continua aberto')
    teclar({ key: 'Escape' })
    assert.equal(aberta.value, false, 'Esc fecha')
    await Vue.nextTick()
    assert.deepEqual(escutas, [], 'fechou: as escutas vão embora')
    aberta.value = true
    await Vue.nextTick()
    assert.equal(escutas.length, 2)
    desmontar.forEach((fn) => fn())
    assert.deepEqual(escutas, [], 'desmontou: as escutas vão embora')
    escopo.stop()
  }

  // ------------------------------------------------ o layout
  {
    const layout = web('layouts/default.vue')
    assert.match(layout, /<AppTopbar v-show="!telaCheia" [^\n]*\/>\n[^\n]*<!--[^\n]*-->\n {6}<AppAjudaPainel v-if="!telaCheia" \/>/,
      'o painel logo depois da barra do topo; na tela cheia (sem barra do topo) não aparece')
  }

  // ------------------------------------------------ a Tabela de Preços
  {
    const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
    const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
    assert.deepEqual(errors, [])
    const setup = descriptor.scriptSetup.content
    assert.match(setup, /\nuseAjuda\(\(\) => \(tab\.value === 'tabela' \? AJUDA_TABELA : tab\.value === 'contas' \? AJUDA_CONTAS : null\)\)\n/,
      'nas abas Tabela de Preços e Contas (M-59); na Produtos, nada')
    const fonte = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
    const st = fonte.statements.find((s) => ts.isVariableStatement(s)
      && s.declarationList.declarations.some((d) => d.name.getText(fonte) === 'AJUDA_TABELA'))
    assert.ok(st, 'AJUDA_TABELA existe na página')
    const AJUDA = new Function(`${transpile(st.getText(fonte))}\nreturn AJUDA_TABELA`)()
    assert.equal(AJUDA.titulo, 'Vendas')
    assert.deepEqual(AJUDA.conteudo.map((s) => s.titulo), ['Para que serve', 'Como ler uma célula', 'Barra de botões', 'Passo a passo', 'Observação'])
    const secao = (t) => AJUDA.conteudo.find((s) => s.titulo === t)
    const termos = (t) => secao(t).itens.map((i) => i.termo)
    // M-195 (30/11/2026): a Condição na ordem da tela (Produto → Condição).
    // M-197 (30/11/2026): saiu o Aviãozinho; o Número diz que clicar envia.
    // M-289 (02/12/2026): Produto modelo, Categoria de venda e Condição de venda (ADM) logo depois da Condição.
    // M-291 (02/12/2026): saiu o "Olho" (o botão "Comparar com preço real" saiu da tela); o resto igual.
    // M-335 (03/12/2026): "(!) anúncio 3863 +2" virou "(!) 3863 +2"; logo abaixo, o "(1) 1175" verde.
    // M-528 (06/12/2026): Código, Dimensões, Certificado, Centro de custo e Categoria e o valor em cinza, depois da Condição de venda.
    // M-529 (06/12/2026): a sub-aba Produtos saiu — "kit 1 a kit 8 e custo" (só leitura, do cadastro) e o
    // "Catálogo" (digitado na grade) entram antes do "Valor em cinza".
    // M-547 (06/12/2026): a Cor logo depois da Condição, com o filtro "Sem cor".
    // M-864 (14/12/2026): a linha SUCATA (sem preço em conta nenhuma) logo depois do "—".
    assert.deepEqual(termos('Como ler uma célula'), ['Número', '"—"', 'Linha SUCATA', 'Cartão vermelho', '"(!) 3863 +2"', '"(1) 1175"', 'Condição', 'Cor',
      'Produto modelo', 'Categoria de venda', 'Condição de venda (ADM)', 'Código', 'Dimensões', 'Certificado',
      'Centro de custo e Categoria', 'kit 1 a kit 8 e custo', 'Catálogo', 'Valor em cinza', 'Cor de fundo'])
    assert.equal(secao('Como ler uma célula').itens.length, 19)
    assert.match(secao('Como ler uma célula').itens.find((i) => i.termo === 'Cor').texto, /Produtos 2[\s\S]*"Sem cor"/)
    assert.match(secao('Como ler uma célula').itens.find((i) => i.termo === 'Catálogo').texto, /clique para digitar/)
    assert.match(secao('Como ler uma célula').itens.find((i) => i.termo === 'kit 1 a kit 8 e custo').texto, /cadastro do produto/)
    assert.doesNotMatch(JSON.stringify(AJUDA), /aba Produtos|sub-aba Produtos|Bling/, 'a Ajuda não manda mais para a sub-aba Produtos nem cita o Bling')
    for (const [termo, txt] of [
      ['Código', 'os códigos da linha; "+2" = mais 2 códigos; passe o mouse para ver todos.'],
      ['Dimensões', 'comprimento, largura, altura (cm) e peso (kg) reais do cadastro do produto, não os do anúncio.'],
      ['Certificado', 'o certificado, o modelo dele e a garantia em meses, os da tela Estoque.'],
      ['Centro de custo e Categoria', 'os do cadastro do produto.'],
      ['Valor em cinza', 'os códigos da linha têm valores diferentes: aparece o mais comum; passe o mouse para ver quem difere.'],
    ]) {
      assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === termo).texto, txt)
    }
    assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === 'Número').texto,
      'é o preço da Tabela; clique nele para enviar ao anúncio (pede confirmação).')
    // M-291: os outros itens da seção com o texto de antes; nenhuma frase da Ajuda cita o olho ou o preço real.
    assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === '"—"').texto,
      'não dá para calcular: falta o custo do produto ou a comissão/margem da conta.')
    assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === 'Cartão vermelho').texto,
      'passe o mouse para ver o motivo; clique para conferir só aquela célula. Motivos: conta sem integração, sem anúncio vinculado, anúncio pausado/encerrado, último envio com erro ou preço do anúncio fora da margem.')
    assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === '"(!) 3863 +2"').texto,
      'o preço desse anúncio e de mais 2 anúncios está fora da margem.')
    assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === '"(1) 1175"').texto,
      'em verde: variação com outros acessórios no preço projetado (1 = quantos preços; 1175 = o do anúncio).')
    assert.ok(!JSON.stringify(AJUDA).includes('(!) anúncio'), 'a palavra "anúncio" saiu do (!)')
    assert.doesNotMatch(JSON.stringify(AJUDA), /\bolho\b|preço real|real no ar/i)
    assert.deepEqual(secao('Observação').itens, ['Enviar preço exige a permissão de editar a tela Vendas.'])
    assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === 'Condição').texto,
      'a mesma da tela Estoque; linha com mais de um código mostra todas; passe o mouse para ver a de cada um.')
    // M-289: os textos exatos das três colunas novas.
    for (const [termo, txt] of [['Produto modelo', 'o da tela Estoque; passe o mouse para ver por código.'], ['Categoria de venda', 'a da linha.'],
      ['Condição de venda (ADM)', 'a da tela Estoque, enquanto vale.']]) {
      assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === termo).texto, txt)
    }
    assert.equal(secao('Como ler uma célula').itens.find((i) => i.termo === 'Cor de fundo').texto, 'mostra só a plataforma.')
    // M-290 (02/12/2026): "Filtro por kit (ADM)" logo depois do Layout (para todos verem; o filtro é do ADM).
    assert.deepEqual(termos('Barra de botões'), ['Buscar', 'Plataforma e Contas', 'Layout', 'Filtro por kit (ADM)', 'Excel', 'Atualizar',
      'Reposição (ADM)', 'Margem (ADM)'])
    // M-196 (30/11/2026): os textos exatos do Layout e do Excel.
    const texto = (sec, termo) => secao(sec).itens.find((i) => i.termo === termo).texto
    // M-289 (02/12/2026): as três colunas novas nas duas listas, em A–Z. M-476 (04/12/2026): a frase da ordem, no fim.
    // M-528 (06/12/2026): uma linha por coluna (cada kit e cada grupo de contas), todas com "Filtrar"; o filtro
    // por kit virou "Kit das contas"; o Excel segue o Layout.
    assert.equal(texto('Barra de botões', 'Layout'), 'uma linha por coluna (cada kit e cada grupo de contas também): a caixinha mostra ou esconde a coluna e "Filtrar" escolhe os valores das linhas; Pendências filtra pelo cartão vermelho; as colunas ficam lembradas neste navegador. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.')
    assert.equal(texto('Barra de botões', 'Filtro por kit (ADM)'),
      'em Layout › Kit das contas › Filtrar, mostra só as contas dos kits marcados (Celular).')
    assert.equal(texto('Barra de botões', 'Excel'), 'baixa as colunas e os grupos de contas marcados no Layout, na ordem da tela; as linhas seguem a busca e os filtros do Layout.')
    assert.equal(secao('Passo a passo').numerada, true)
    assert.equal(secao('Passo a passo').itens.length, 5)
    const tudo = JSON.stringify(AJUDA)
    // M-291 (02/12/2026): "ML, Shopee, Amazon, TikTok" e "Não grava nada" eram só do item "Olho", que saiu.
    // M-529: 'aba Produtos' saiu (a sub-aba saiu); o Catálogo é digitado na coluna Catálogo.
    for (const trecho of ['custo do kit', 'coluna Catálogo', 'cadastro do produto', 'aba Contas', 'conta sem integração', 'sem anúncio vinculado',
      'anúncio pausado/encerrado', 'último envio com erro', 'fora da margem',
      'as linhas seguem a busca e os filtros do Layout', 'Geral ou Por conta', 'muda também a tela Compras', 'Atualizar › Conferir', 'Atualizar anúncio',
      'permissão de editar a tela Vendas', 'as colunas ficam lembradas neste navegador']) {
      assert.ok(tudo.includes(trecho), `o texto fala de: ${trecho}`)
    }
    // M-59: a ajuda da aba Contas, no mesmo formato.
    const stC = fonte.statements.find((s) => ts.isVariableStatement(s)
      && s.declarationList.declarations.some((d) => d.name.getText(fonte) === 'AJUDA_CONTAS'))
    assert.ok(stC, 'AJUDA_CONTAS existe na página')
    const CONTAS = new Function(`${transpile(stC.getText(fonte))}\nreturn AJUDA_CONTAS`)()
    assert.equal(CONTAS.titulo, 'Contas', 'o painel diz "Ajuda · Contas"')
    assert.deepEqual(CONTAS.conteudo.map((s) => s.titulo), ['Para que serve', 'Colunas', 'Barra de botões', 'Passo a passo', 'Observação'])
    const secaoC = (t) => CONTAS.conteudo.find((s) => s.titulo === t)
    const termosC = (t) => secaoC(t).itens.map((i) => i.termo)
    // M-586 (07/12/2026): a caixinha Salvado, logo depois do Catálogo ML.
    assert.deepEqual(termosC('Colunas'), ['Plataforma e Conta', 'Catálogo ML', 'Salvado', 'Equipe', 'Kit (ADM)', 'Comissão (ADM)',
      'marg e frete (ADM)', 'Afiliado e Desconto', 'Ads', 'Custo total (ADM)', 'Margem mínima (ADM)'])
    // M-104: na ordem da barra (Equipes antes do Layout, Layout logo antes do Excel).
    // M-572 (07/12/2026): "Adicionar Conta" virou "+ Incluir"; as caixinhas e a lixeira excluem várias.
    assert.deepEqual(termosC('Barra de botões'), ['Buscar', 'Plataforma e Contas', 'Equipes', 'Layout', 'Excel',
      'Vincular Integrações', '+ Incluir', 'Caixinhas e lixeira'])
    assert.match(secaoC('Barra de botões').itens.find((i) => i.termo === 'Caixinhas e lixeira').texto, /excluem várias contas de uma vez/)
    assert.doesNotMatch(JSON.stringify(CONTAS), /Adicionar Conta/)
    // M-477 (04/12/2026): a frase da ordem, no fim do Layout.
    assert.equal(secaoC('Barra de botões').itens.find((i) => i.termo === 'Layout').texto,
      'mostra ou esconde Catálogo ML, Salvado, Equipe, Kit, Comissão e Obs; fica lembrado neste navegador. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.')
    assert.equal(secaoC('Passo a passo').numerada, true)
    assert.equal(secaoC('Passo a passo').itens.length, 5)
    for (const i of [...secaoC('Colunas').itens, ...secaoC('Barra de botões').itens]) {
      assert.equal(typeof i.texto, 'string', `${i.termo}: termo em negrito + explicação`)
    }
    const tudoC = JSON.stringify(CONTAS)
    for (const trecho of ['vale para Clássico e Premium', 'só nas contas do Mercado Livre', 'Sem equipe',
      'nome, plataforma ou e-mail', 'busca e filtros', 'só com as colunas à mostra', 'não troca vínculo que já existe',
      'já nasce com Clássico e Premium', 'Atualizar › Conferir', 'não mudam o preço da Tabela', 'permissão de editar Contas',
      'fica lembrado neste navegador',
      // M-85/M-86 (26/11/2026): a Margem mínima da conta e o Custo total calculado por ela.
      'só o administrador vê e muda', 'arredondado para baixo', 'Frete não entra',
      'números de exemplo', 'Custo total 9%', 'é calculado e não se digita', 'borda vermelha até alguém corrigir',
      'baixar Afiliado, Desconto ou Ads um de cada vez', 'o que aumenta a soma continua recusado',
      // M-94: a venda vem por Ads ou por afiliado; o teto vale para o maior dos dois.
      'teto de Desconto + Afiliado ou de Desconto + Ads (vale o maior dos dois)',
      'Desconto + o maior entre Afiliado e Ads']) {
      assert.ok(tudoC.includes(trecho), `o texto da aba Contas fala de: ${trecho}`)
    }
    // M-323 (03/12/2026): a Margem mínima usa só as categorias que obedecem à margem mínima.
    {
      const mm = secaoC('Colunas').itens.find((i) => i.termo === 'Margem mínima (ADM)').texto
      for (const trecho of [
        'a menor marg das categorias que obedecem à margem mínima e a Margem mínima',
        'Muda sozinho quando mudam a Margem mínima, uma marg, a comissão ou a marcação da categoria.',
      ]) {
        assert.ok(mm.includes(trecho), `Margem mínima (ADM) fala de: ${trecho}`)
      }
      assert.ok(mm.endsWith('Categoria desmarcada em Cadastros › Venda categoria fica fora deste cálculo.'), 'a frase nova no fim do item (M-655: nome novo da sub-aba)')
      for (const antigo of ['a menor marg da conta e a Margem mínima', 'uma marg ou a comissão.']) {
        assert.ok(!tudoC.includes(antigo), `saiu: ${antigo}`)
      }
    }
    // M-536 (06/12/2026): a Margem mínima da conta é a que segura o pedido na Margem (M-497/M-506).
    // A ajuda é uma só para os três centros de custo (Celular, Eletro, Mala).
    {
      const mm = secaoC('Colunas').itens.find((i) => i.termo === 'Margem mínima (ADM)').texto
      const NOVA = 'É a menor margem aceita nos pedidos desta conta neste centro de custo: o item de pedido com margem abaixo dela não é liberado na tela Margem, salvo produto com Condição de venda vigente. Não vale para a categoria de venda com a caixinha Obedece a margem mínima desmarcada, que tem piso de 0%. Também entra no cálculo do Custo total.'
      assert.ok(mm.startsWith(`margem mínima (%) da conta; só o administrador vê e muda. ${NOVA} Preenchida, o Custo total sai do caso mais apertado da conta`),
        'a frase nova logo depois de "só o administrador vê e muda", e o resto como estava')
      for (const antigo of ['diferente da "Margem Mín"', 'seguram o pedido na Margem', 'esta define o Custo total']) {
        assert.ok(!mm.includes(antigo), `saiu: ${antigo}`)
      }
      for (const centro of ['Celular', 'Eletro', 'Mala']) {
        assert.ok(!mm.includes(centro), `a ajuda não muda por centro (${centro})`)
      }
    }
    // O SFC inteiro continua compilando.
    const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
    assert.ok(script.bindings.AJUDA_TABELA)
    assert.ok(script.bindings.AJUDA_CONTAS)
  }

  // ------------------------------------------------ o painel: o cartãozinho vermelho (M-24)
  {
    const fonte = web('components/AppAjudaPainel.vue')
    const { descriptor } = parse(fonte, { filename: 'AppAjudaPainel.vue' })
    const render = compilarTemplate(descriptor.template.content, 'AppAjudaPainel.vue')
    const ajuda = { titulo: 'Faturamento', conteudo: [{ titulo: 'Colunas', itens: [
      { termo: 'Pendências', cartao: true, texto: 'quantos cartões.' },
      { termo: 'Pedidos', texto: 'os pedidos.' },
    ] }] }
    const html = await renderizar(render, { aberta: true, ajuda, topo: 57 })
    assert.match(html, /<h2[^>]*>Ajuda · Faturamento<\/h2>/)
    assert.match(html, /<li><span class="mr-1\.5 inline-block h-\[10px\] w-\[7px\] rotate-12 rounded-\[1px\] bg-red-600 align-middle shadow-sm" role="img" aria-label="cartão vermelho" data-cartao><\/span><strong class="font-semibold text-foreground">Pendências<\/strong> — quantos cartões\.<\/li>/,
      'o cartãozinho vermelho antes de "Pendências"')
    assert.match(html, /<li><strong class="font-semibold text-foreground">Pedidos<\/strong> — os pedidos\.<\/li>/, 'sem `cartao`, como antes')
    assert.equal((html.match(/data-cartao/g) || []).length, 1)
    assert.match(web('composables/useAjuda.ts'), /export type AjudaItem = string \| \{ termo: string; texto: string; cartao\?: boolean \}/)
  }

  // ------------------------------------------------ a aba Faturamento (M-24)
  {
    const filename = path.resolve(__dirname, '../components/FaturamentoPainel.vue')
    const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
    assert.deepEqual(errors, [])
    const setup = descriptor.scriptSetup.content
    // Registra a ajuda antes do primeiro `await` (a página ainda está montando).
    const iAjuda = setup.indexOf('const ajuda = computed(() => ajudaFaturamento(isAdmin.value))\nuseAjuda(ajuda)\n')
    assert.ok(iAjuda > 0, 'o Faturamento registra a ajuda dele')
    assert.ok(iAjuda < setup.indexOf('\nawait load()'), 'antes do primeiro await')
    const fonte = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
    const fn = fonte.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === 'ajudaFaturamento')
    assert.ok(fn, 'ajudaFaturamento existe')
    const ajudaFaturamento = new Function(`${transpile(fn.getText(fonte))}\nreturn ajudaFaturamento`)()
    const ADM = ajudaFaturamento(true)
    const LEITOR = ajudaFaturamento(false)
    assert.equal(ADM.titulo, 'Faturamento', 'o painel diz "Ajuda · Faturamento"')
    assert.deepEqual(ADM.conteudo.map((s) => s.titulo), ['Para que serve', 'Como ler as colunas', 'Barra', 'Bom saber'])
    const secao = (A, t) => A.conteudo.find((s) => s.titulo === t)
    const termos = (A, t) => secao(A, t).itens.map((i) => i.termo)
    assert.deepEqual(termos(ADM, 'Como ler as colunas'), ['Conta, Plataforma, Equipe e Tipo', 'Pedidos', 'Faturamento', 'Ticket médio',
      'Pendências', 'Investimento', '% Investimento', 'Margem (só ADM)'])
    assert.deepEqual(termos(LEITOR, 'Como ler as colunas'), ['Conta, Plataforma, Equipe e Tipo', 'Pedidos', 'Faturamento', 'Ticket médio',
      'Pendências', 'Investimento', '% Investimento'], 'Margem (só ADM) só aparece para administrador')
    assert.equal(secao(ADM, 'Como ler as colunas').itens.find((i) => i.termo === 'Pendências').cartao, true, 'com o cartão vermelho')
    assert.deepEqual(termos(ADM, 'Barra'), ['Buscar', 'Período', 'Plataforma, Contas e Equipes', 'Atualizar'])
    assert.equal(secao(ADM, 'Bom saber').itens.length, 2)
    const tudo = JSON.stringify(ADM)
    for (const trecho of [
      'Mostra quanto cada conta vendeu no período: pedidos, faturamento e ticket médio, junto com as pendências da tela Vendas e o investimento (afiliados + Ads, do Marketing).',
      'pedidos Em aberto, Em andamento e Entregues. Cancelados e devolvidos não entram. Cada pedido conta uma vez.',
      'soma do total dos pedidos, como está no Bling. É o valor bruto: não desconta comissão nem reembolso.',
      'faturamento ÷ pedidos.',
      'quantos cartões vermelhos a conta tem na tela Vendas (Celular, Eletro e Mala).',
      // M-36 (24/11/2026): "afiliados + Ads, do Marketing".
      'afiliados + Ads, do Marketing, na conta no período. Shopee: as semanas fechadas da Conferência (a semana que cruza o período entra pelos dias; a semana atual entra quando fechar). Mercado Livre: o Ads de cada dia. Passe o mouse para ver as duas partes. \\"—\\" quer dizer sem dado.',
      'investimento ÷ faturamento da conta. Na linha Total, a soma dos investimentos ÷ o faturamento total.',
      // M-37 (24/11/2026): a Margem virou a margem real da Conciliação.
      'resultado das vendas no período, da Conciliação: (sobrou de todos os pedidos − Ads) ÷ custo dos produtos. Pedido ainda não pago entra pelo valor previsto; pedido sem valor de venda fica fora até a plataforma calcular a venda. Só o Ads é descontado: os afiliados já saem do valor de cada pedido. Negativa em vermelho. \\"—\\" quer dizer conta fora da Conciliação, sem pedido no período (fica fora do Total, com o Ads dela) ou período que começa antes do início dela (24/10/2026). Passe o mouse para ver a conta.',
      'pelo nome da conta.',
      'por mês ou personalizado (de/até). Vale a data da venda.',
      'marque o que quer ver. Quem tem equipe só vê as contas dela.',
      'relê os números. Os pedidos chegam sozinhos do Bling; o botão não busca pedido novo.',
      'Pedido com etiqueta emitida sai da conta e volta quando fica Em andamento ou Entregue. O total do mês pode cair e subir de novo.',
      'A linha Total soma só o que está filtrado.',
    ]) assert.ok(tudo.includes(trecho), `o texto do pedido: ${trecho}`)
    assert.ok(!JSON.stringify(LEITOR).includes('Margem'), 'nada de Margem para quem não é ADM')
    assert.ok(!JSON.stringify(LEITOR).includes('Conciliação'), 'nem da conta dela')
    assert.ok(!tudo.includes('aba Contas, da menor à maior'), 'a faixa da aba Contas saiu (M-37)')
    assert.doesNotMatch(descriptor.template.content, /v-html/)

    // Com o composable de verdade: na aba Faturamento a página (só Tabela) solta
    // a dela e o Faturamento registra a sua; ao voltar, fica a da Tabela.
    const { useAjuda, useAjudaAtual, useAjudaAberta } = carregarComposable(novoEstado())
    const atual = useAjudaAtual()
    const aberta = useAjudaAberta()
    const TABELA = { titulo: 'Tabela de Preços', conteudo: [] }
    const aba = Vue.ref('tabela')
    const pagina = Vue.effectScope()
    pagina.run(() => useAjuda(() => (aba.value === 'tabela' ? TABELA : null)))
    assert.equal(Vue.toRaw(atual.value), TABELA)
    aba.value = 'faturamento'
    await Vue.nextTick()
    const admin = Vue.ref(true)
    const painel = Vue.effectScope()
    painel.run(() => useAjuda(Vue.computed(() => ajudaFaturamento(admin.value))))
    assert.equal(atual.value.titulo, 'Faturamento', '"?" na aba Faturamento abre a Ajuda · Faturamento')
    aberta.value = true
    admin.value = false
    await Vue.nextTick()
    assert.ok(!JSON.stringify(atual.value).includes('Margem'), 'deixou de ser ADM: sem o item da Margem')
    aba.value = 'tabela'
    await Vue.nextTick()
    painel.stop()
    assert.equal(Vue.toRaw(atual.value), TABELA, 'voltou à Tabela: a ajuda dela')
    pagina.stop()
    assert.equal(atual.value, null)
  }

  console.log('PASS: ajuda por tela — "?" à esquerda da engrenagem do tema só com ajuda, abre/fecha (toggle), destacado aberto, painel 440px abaixo do topo com rolagem, Esc fecha, ajuda some ao sair, Tabela de Preços e Contas (M-59) com o texto, painel aberto acompanha a aba; Faturamento (M-24) com o texto do pedido, cartão vermelho e Margem só para ADM')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
