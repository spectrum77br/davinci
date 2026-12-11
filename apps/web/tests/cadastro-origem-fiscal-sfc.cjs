// Run from apps/web: node tests/cadastro-origem-fiscal-sfc.cjs
// Cadastros › Origem fiscal (M-533, 06/12/2026): a página de verdade (script e template), com a API de
// mentira (as rotas da M-532, /api/origens-fiscais) e o topo de Cadastros de verdade. Só dados FALSOS;
// nenhuma rede. Teste (d) do pedido: 9 linhas, 0 a 8, e "9 origens" à direita; teste (e): quem não é
// administrador não vê a sub-aba (nem entra na página: middleware admin).
// M-553 (06/12/2026): sem a coluna Ações; a caixinha de seleção na frente; "+ Incluir" (branco) no lugar
// do "Nova origem"; à direita, a peça da M-550 (Selecionar todos | lixeira | "9 origens · 0
// selecionadas"). Os cliques da seleção e da lixeira: tests/cadastro-origem-fiscal-lote-m553.cjs.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

const ARQUIVO = 'pages/cadastro-origem-fiscal.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-origem-fiscal.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const script = compileScript(descriptor, { id: 'origem-fiscal' })
const template = compileTemplate({ source: tpl, filename: 'cadastro-origem-fiscal.vue', id: 'origem-fiscal', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

const lib = {}
new Function('exports', transpile(ler('lib/importacaoFiltros.ts')))(lib)
const libOrdem = {}
new Function('exports', transpile(ler('lib/ordemColunas.ts')))(libOrdem)
const pecaDaOrdem = transpile(ler('composables/useOrdemColunas.ts'))
// M-553: a peça da M-550 de verdade (o composable e os três componentes).
const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
const COMPONENTES_LOTE = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => {
  const { descriptor } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  const mod = { exports: {} }
  const requerer = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote })[n] ?? require(n)
  new Function('require', 'module', 'exports', transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports)
  return [nome, mod.exports.default]
}))
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const popover = { props: { open: { default: true } }, setup: (p, { slots }) => { Vue.provide('aberto', () => p.open); return () => slots.default?.() } }
const conteudo = { inheritAttrs: false, setup: (_, { slots, attrs }) => { const aberto = Vue.inject('aberto'); return () => (aberto() ? Vue.h('div', attrs, slots.default?.()) : null) } }
const reka = { PopoverRoot: popover, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: conteudo }

// As 9 do cadastro da M-532 (a carga da migration 0581), com o uso de mentira.
const DESCRICOES = [
  'Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8',
  'Estrangeira - Importação direta, exceto a indicada no código 6',
  'Estrangeira - Adquirida no mercado interno, exceto a indicada no código 7',
  'Nacional, mercadoria ou bem com Conteúdo de Importação superior a 40% e inferior ou igual a 70%',
  'Nacional, cuja produção tenha sido feita em conformidade com os processos produtivos básicos de que tratam as legislações citadas nos Ajustes',
  'Nacional, mercadoria ou bem com Conteúdo de Importação inferior ou igual a 40%',
  'Estrangeira - Importação direta, sem similar nacional, constante em lista da CAMEX',
  'Estrangeira - Adquirida no mercado interno, sem similar nacional, constante em lista da CAMEX',
  'Nacional, mercadoria ou bem com Conteúdo de Importação superior a 70%',
]
const USO = { 0: 120, 1: 3 }
const saida = (c, d) => ({ codigo: String(c), descricao: d, texto: `${c} - ${d}`, produtos: USO[c] ?? 0, pode_excluir: c !== 0 && !(USO[c] ?? 0) })
// O servidor manda na ordem do Código; aqui fora de ordem, para ver que a tela põe 0 a 8.
const ORIGENS = () => [3, 0, 8, 1, 2, 4, 5, 6, 7].map((c) => saida(c, DESCRICOES[c]))
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })

async function pagina(origens = ORIGENS(), { guardado = {}, recusar = null, user = { role: 'admin', status: 'active' } } = {}) {
  const chamadas = []
  const montados = []
  const baixados = []
  const ajudas = []
  const servidor = { origens, recusar }
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
    if (servidor.recusar) throw servidor.recusar
    const cod = url.split('/')[3]
    if (method === 'GET') {
      assert.equal(url, '/api/origens-fiscais')
      return { origens: structuredClone(servidor.origens), total: servidor.origens.length, pode_editar: user.role === 'admin' }
    }
    if (method === 'POST') {
      const criada = saida(Number(body.codigo), body.descricao)
      servidor.origens.push(criada)
      return structuredClone(criada)
    }
    const i = servidor.origens.findIndex((o) => o.codigo === cod)
    servidor.origens[i] = saida(Number(cod), body.descricao)
    return structuredClone(servidor.origens[i])
  }
  const documento = { createElement: () => { const a = { click() { baixados.push({ nome: a.download, url: a.href }) } }; return a } }
  const blobs = new Map()
  const URLfalsa = { createObjectURL: (b) => { const u = `blob:${blobs.size}`; blobs.set(u, b); return u }, revokeObjectURL: () => {} }
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: (a) => ajudas.push(a),
    useIsAdmin: () => Vue.computed(() => user.role === 'admin'),
    localStorage: { getItem: (k) => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v }, removeItem: (k) => { delete guardado[k] } },
    document: documento, URL: URLfalsa,
  }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}], onMounted: (f) => montados.push(f), onBeforeUnmount: () => {} }
    if (n === '~/composables/useOrdemColunas') {
      const peca = {}
      new Function('exports', 'require', 'localStorage', pecaDaOrdem)(peca, requerer, globais.localStorage)
      return peca
    }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/lib/date') return { isoToday: () => '2026-12-06' }
    return { 'reka-ui': reka, '~/lib/importacaoFiltros': lib, '~/lib/ordemColunas': libOrdem, '~/assets/css/ordemColunas.css': {} }[n] ?? require(n)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  montados.forEach((f) => f())
  const p = Vue.proxyRefs(cru)
  const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    registrarTopo(app, { user, rota: '/cadastros/origem-fiscal' })
    for (const [nome, c] of Object.entries(COMPONENTES_LOTE)) app.component(nome, c)
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  const campo = () => ({ target: { value: '', defaultValue: '', blur() {} } })
  const row = (c) => p.origens.find((o) => o.codigo === c)
  return {
    p, chamadas, servidor, guardado, html, assentar, baixados, blobs, ajudas, row,
    // Entrar na Descrição, digitar e sair dela (Enter também sai do campo).
    async editar(c, valor) { const e = campo(); p.preencher(row(c), e); e.target.value = valor; p.aoSair(row(c), e); await assentar() },
    gravacoes: () => chamadas.filter(([m]) => m !== 'GET'),
  }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const linhasDe = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((m) => m[0])
const corpo = (h) => linhasDe(h).map((tr) => [...tr.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1])))
// M-553: o contador da peça ("9 origens · 0 selecionadas"; o × só com marcadas).
const contagem = (h) => texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, '')

;(async () => {
  // ─────────────── (d) a tela: topo, barra, 9 linhas de 0 a 8 e "9 origens"
  {
    const { html, chamadas, ajudas } = await pagina()
    const h = await html()
    assert.deepEqual(chamadas, [['GET', '/api/origens-fiscais']])
    // Sem título nem frase repetidos: só o "Cadastros" do topo; a sub-aba acesa na 2ª fileira.
    assert.equal((h.match(/<h1\b/g) || []).length, 1)
    assert.match(h, /<h1 [^>]*>Cadastros<\/h1>/)
    assert.doesNotMatch(h, /<h2\b|<h3\b|<p\b/, 'sem título nem frase da sub-aba')
    // M-692: três fileiras — a 1ª, a dos grupos (Estoque marcado) e a das abas de Estoque.
    assert.equal((h.match(/<nav\b/g) || []).length, 3, 'as três fileiras de Cadastros')
    assert.match(h, /<a href="\/cadastros\/produtos-categoria" class="[^"]*aba-ativa[^"]*"[^>]*>Estoque\s*<\/a>/)
    assert.match(h, /<a href="\/cadastros\/origem-fiscal" class="[^"]*aba-ativa[^"]*"[^>]*>Origem fiscal\s*<\/a>/)
    // A barra: Buscar | Layout | Excel | Atualizar | + Incluir e, à direita, a peça da M-553:
    // Selecionar todos | lixeira | "9 origens · 0 selecionadas" (sem marcadas: sem ×, lixeira desligada).
    const barra = h.slice(h.indexOf('data-campo-busca'), h.indexOf('data-selecao'))
    assert.deepEqual([...barra.matchAll(/data-(?:acao|campo)="(busca|layout|excel|atualizar|incluir)"/g)].map((m) => m[1]), ['busca', 'layout', 'excel', 'atualizar', 'incluir'])
    assert.match(h, /placeholder="buscar código, descrição\.\.\."/)
    assert.match(h, /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="atualizar"[^>]*><i data-icone="RefreshCw"/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir"><i data-icone="Plus"[^>]*><\/i> Incluir <\/button>/, '+ Incluir branco, ligado')
    assert.match(h, /class="btn btn-sm h-7 py-0"[^>]*data-acao="excel"[^>]*><i data-icone="Download"[^>]*><\/i> Excel/)
    assert.doesNotMatch(h, /Nova origem|data-acao="nova-origem"/, 'o "Nova origem" sai')
    const direita = h.slice(h.indexOf('data-selecao'))
    assert.deepEqual([...direita.matchAll(/data-acao="(selecionar-todos|excluir-selecionados)"/g)].map((m) => m[1]), ['selecionar-todos', 'excluir-selecionados'])
    assert.match(direita, /<button type="button" class="btn btn-sm h-7 w-7 p-0 max-lg:w-10" disabled title="Excluir selecionadas" aria-label="Excluir selecionadas" data-acao="excluir-selecionados">/)
    assert.doesNotMatch(h, /data-acao="limpar-selecao"/)
    assert.equal(contagem(h), '9 origens · 0 selecionadas')
    // A tabela no padrão da tela Vendas: a caixinha (cabeçalho vazio), Código (no centro, largura fixa)
    // e Descrição (à esquerda). Sem a coluna Ações.
    assert.match(h, /<table class="tabela-padrao /)
    assert.deepEqual(titulos(h), ['', 'Código', 'Descrição'])
    const ths = [...tabela(h).matchAll(/<th class="([^"]*)"/g)].map((m) => m[1])
    assert.match(ths[0], /\bw-8\b/)
    assert.match(ths[1], /\bw-24\b/)
    assert.match(ths[1], /\btext-center\b/)
    assert.match(ths[2], /\btext-left\b/)
    const linhas = corpo(h)
    assert.equal(linhas.length, 9, '9 linhas')
    assert.deepEqual(linhas.map((l) => l[1]), ['0', '1', '2', '3', '4', '5', '6', '7', '8'], 'na ordem do Código')
    assert.deepEqual(linhas.map((l) => l[2]), DESCRICOES, 'a Descrição inteira')
    for (const tr of linhasDe(h)) {
      assert.match(tr, /<td class="h-\[34px\] w-8 px-2 py-0 text-center" data-coluna="selecao"><span class="inline-flex align-middle" data-caixa-selecao><input type="checkbox" class="size-4 align-middle accent-primary cursor-pointer" aria-label="Selecionar \d - [^"]+" data-selecionar>/, 'a caixinha na frente, em todas as 9 (a 0 também)')
      assert.match(tr, /<td class="[^"]*\btext-center\b[^"]*" data-celula="codigo"/)
      assert.match(tr, /<td class="[^"]*\btext-left\b[^"]*" data-celula="descricao"/)
      assert.match(tr, /data-celula="descricao"[\s\S]*?<input type="text" maxlength="200"/, 'a Descrição muda na célula')
      assert.doesNotMatch(tr.slice(tr.indexOf('data-celula="codigo"'), tr.indexOf('data-celula="descricao"')), /<input/, 'o Código não muda')
      assert.equal((tr.match(/<td\b/g) || []).length, 3, 'caixinha, Código e Descrição')
    }
    // Sem lixeira por linha (nem a do servidor, nem a confirmação de antes).
    assert.doesNotMatch(tabela(h), /data-acao="excluir"|Trash2/)
    assert.doesNotMatch(fonte, /confirm\(|method: 'DELETE'/)
    // Cores só pelo tema; e a tela não cita o Bling.
    assert.doesNotMatch(tpl, /#[0-9a-fA-F]{6}\b|rgb\(|\b(bg|text|border|ring)-(white|black|blue|yellow|amber|sky|red|green|emerald|gray|slate)\b/)
    assert.doesNotMatch(fonte, /bling/i)
    assert.doesNotMatch(fonte, /Tabela de Preços/, 'a tela de preço é "Vendas"')
    // A ajuda da tela: o item "Origem fiscal".
    assert.equal(ajudas.length, 1)
    assert.equal(ajudas[0].titulo, 'Cadastros')
    const itens = ajudas[0].conteudo.flatMap((s) => s.itens)
    assert.match(itens.find((i) => i.termo === 'Origem fiscal')?.texto ?? '', /0 a 8/)
    assert.deepEqual(ajudas[0].conteudo.find((s) => s.titulo === 'Barra de botões').itens.map((i) => i.termo), ['Buscar', 'Layout', 'Excel', 'Atualizar', '+ Incluir', 'Selecionar todos', 'Lixeira'])
    assert.ok(!itens.some((i) => /só aparece/.test(i.texto ?? '')), 'a lixeira por linha saiu da ajuda')
  }

  // ─────────────── só administrador: a página (middleware admin) e a sub-aba
  {
    assert.match(fonte, /definePageMeta\(\{\s*path: '\/cadastros\/origem-fiscal',\s*middleware: \['admin'\],\s*\}\)/)
    assert.match(ler('middleware/admin.ts'), /auth\.user\?\.role !== 'admin'[\s\S]*navigateTo\('\/403'\)/)
    // M-692: dentro do grupo Estoque.
    const estoque = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Estoque')
    const aba = estoque.abas.find((t) => t.to === '/cadastros/origem-fiscal')
    assert.deepEqual(aba, { to: '/cadastros/origem-fiscal', label: 'Origem fiscal', adminOnly: true })
    const ve = (u) => nav.allowedTabs(estoque.abas, u).some((t) => t.to === '/cadastros/origem-fiscal')
    assert.ok(ve({ role: 'admin', status: 'active' }), 'o administrador vê')
    const todas = Object.fromEntries(['cadastro', 'cadastro_produtos', 'marcas', 'redes_sociais', 'tabela_precos_produtos', 'estoque_produtos'].map((r) => [r, { view: true, edit: true }]))
    for (const role of ['user', 'operator', 'viewer']) {
      assert.ok(!ve({ role, status: 'active', permissions: todas }), `${role} com todas as permissões não vê`)
    }
    // As fileiras de verdade, desenhadas para quem não é administrador: sem a aba (M-692: a 3ª, a de
    // Estoque, sem Origem fiscal; as outras abas continuam).
    const { html } = await pagina(ORIGENS(), { user: { role: 'user', status: 'active', permissions: todas } })
    const h = await html()
    assert.doesNotMatch(h, /href="\/cadastros\/origem-fiscal"/)
    assert.match(h, /href="\/cadastros\/tag-envio"/, 'as outras abas de Estoque continuam')
    assert.match(h, /href="\/cadastros\/pedidos-reembolso"[^>]*>Pedidos/, 'e os outros grupos')
  }

  // ─────────────── editar a Descrição na célula
  {
    const t = await pagina()
    await t.editar('3', DESCRICOES[3]) // sair sem mudar não grava
    assert.deepEqual(t.gravacoes(), [])
    await t.editar('3', '  Nacional, teste  ')
    assert.deepEqual(t.gravacoes(), [['PATCH', '/api/origens-fiscais/3', { descricao: 'Nacional, teste' }]])
    const h = await t.html()
    assert.deepEqual(corpo(h)[3].slice(1, 3), ['3', 'Nacional, teste'])
    assert.equal(contagem(h), '9 origens · 0 selecionadas')
  }

  // ─────────────── recusa do servidor: a frase dele e o gravado de volta
  {
    const t = await pagina()
    t.servidor.recusar = recusa(400, { code: 'descricao_vazia', message: 'A Descrição não pode ficar em branco.' })
    await t.editar('5', 'x')
    const h = await t.html()
    assert.match(h, /role="alert"[\s\S]*A Descrição não pode ficar em branco\./)
    assert.equal(corpo(h)[5][2], DESCRICOES[5], 'o gravado reaparece')
  }

  // ─────────────── + Incluir (a linha nova de antes, do "Nova origem")
  {
    const sem8 = ORIGENS().filter((o) => o.codigo !== '8')
    const t = await pagina(sem8)
    t.p.abrirNovo()
    let h = await t.html()
    assert.match(linhasDe(h)[0], /data-linha="novo"/, 'a linha nova no alto')
    assert.match(linhasDe(h)[0], /maxlength="1" inputmode="numeric"[^>]*placeholder="Código \*"/)
    assert.doesNotMatch(linhasDe(h)[0], /data-selecionar/, 'a linha nova sem caixinha')
    // Salvar e Cancelar na célula da Descrição (a coluna Ações saiu).
    const celulaDescricao = linhasDe(h)[0].slice(linhasDe(h)[0].indexOf('data-celula="descricao"'))
    assert.match(celulaDescricao, /placeholder="Descrição \*"[\s\S]*data-acao="salvar"[^>]*>Salvar<[\s\S]*data-acao="cancelar"[^>]*>Cancelar</)
    assert.match(h, /data-acao="incluir"[^>]*disabled|disabled[^>]*data-acao="incluir"/, 'uma linha nova por vez')
    assert.equal(contagem(h), '8 origens · 0 selecionadas', 'a linha nova não conta')
    t.p.novo.codigo = ' 8 '
    t.p.novo.descricao = DESCRICOES[8]
    t.p.salvarNovo()
    await t.assentar()
    assert.deepEqual(t.gravacoes(), [['POST', '/api/origens-fiscais', { codigo: '8', descricao: DESCRICOES[8] }]])
    h = await t.html()
    assert.equal(corpo(h).length, 9)
    assert.equal(corpo(h)[8][1], '8')
    assert.equal(contagem(h), '9 origens · 0 selecionadas')
  }
  {
    // Cancelar some com a linha nova, sem gravar.
    const t = await pagina()
    t.p.abrirNovo()
    t.p.novo.codigo = '7'
    t.p.cancelarNovo()
    const h = await t.html()
    assert.doesNotMatch(h, /data-linha="novo"/)
    assert.deepEqual(t.gravacoes(), [])
    assert.equal(contagem(h), '9 origens · 0 selecionadas')
  }

  // ─────────────── Buscar: "1 origem"
  {
    const t = await pagina()
    t.p.busca = 'camex'
    let h = await t.html()
    assert.deepEqual(corpo(h).map((l) => l[1]), ['6', '7'])
    assert.equal(contagem(h), '2 origens · 0 selecionadas')
    t.p.busca = 'superior a 70'
    h = await t.html()
    assert.deepEqual(corpo(h).map((l) => l[1]), ['8'])
    assert.equal(contagem(h), '1 origem · 0 selecionadas')
  }

  // ─────────────── Layout: esconder a Descrição fica neste navegador
  {
    const t = await pagina()
    t.p.mostrarColuna('descricao', false)
    let h = await t.html()
    assert.deepEqual(titulos(h), ['', 'Código'])
    assert.equal(t.guardado['origemFiscal.colunasOcultas'], 'descricao')
    const t2 = await pagina(ORIGENS(), { guardado: t.guardado })
    h = await t2.html()
    assert.deepEqual(titulos(h), ['', 'Código'])
  }

  // ─────────────── Excel: todas as origens, Código | Descrição
  {
    const t = await pagina()
    t.p.busca = 'camex'
    await t.assentar()
    t.p.baixarExcel()
    assert.equal(t.baixados.length, 1)
    assert.equal(t.baixados[0].nome, 'cadastros-origem-fiscal-2026-12-06.csv')
    const csv = await t.blobs.get(t.baixados[0].url).text()
    const linhas = csv.replace(/^﻿/, '').split('\n')
    assert.equal(linhas[0], '"Código","Descrição"')
    assert.equal(linhas.length, 10, 'as 9, com ou sem busca')
    assert.equal(linhas[1], `"0","${DESCRICOES[0]}"`)
  }

  // ─────────────── nenhuma origem
  {
    const { html } = await pagina([])
    const h = await html()
    assert.match(h, /Nenhuma origem cadastrada/)
    assert.equal(contagem(h), '0 origens · 0 selecionadas')
  }

  console.log('cadastro-origem-fiscal-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
