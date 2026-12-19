// Run from apps/web: node tests/cadastro-conta-financeira-m1119.cjs
// M-1119 (Prévia 202, 19/12/2026, pedido do dono: "Troque o nome da aba para banco. Crie uma subaba chamada
// categoria [...] Dessa forma, teremos categoria em contas, parceiro e contas financeiras"): Cadastros ›
// Financeiro › Conta financeira › Banco e › Categoria (pages/cadastro-conta-financeira-cadastros.vue), os cadastros
// da M-1118. O que este teste trava (o texto do pedido):
//   1. a quarta fileira da Conta financeira em A–Z (Banco | Categoria | Conta financeira), o clique na aba abre na
//      Conta financeira (o endereço de hoje); quatro fileiras = 390px; só administrador;
//   2. o Banco (/cadastros/financeiro-conta-banco): Banco (à esquerda, digitado) | Categoria (menu: só as ativas
//      que funcionam como banco ou carteira) | Ativo; busca, Layout, Atualizar, + Incluir, Selecionar todos, lixeira
//      e "11 bancos · 0 selecionados"; no Incluir, Banco * e Categoria *; sem coluna de contagem;
//   3. a Categoria (/cadastros/financeiro-conta-categoria): Categoria (digitada) | O que a conta pede ("Empresa,
//      banco, agência e conta", "Empresa", "Banco" = banco, caixa, carteira) | Ativa; no Incluir, Categoria * e O
//      que a conta pede *; "3 categorias · 0 selecionadas"; sem coluna de contagem;
//   5. excluir banco ou categoria em uso: o motivo e a oferta de desativar;
//   6. o caminho "Cadastros › Financeiro › Conta financeira › Banco" (e Categoria) no Histórico, na Ajuda e no grupo
//      de acesso.
// (O 4, a subaba Conta financeira: tests/bancos-sfc.cjs; o 7, os avisos: os testes do servidor.)
// A página de verdade (script e template), por SSR, com a API de mentira e o topo de Cadastros de verdade. Só dados
// FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, nav } = require('./topo-cadastros.cjs')

const ARQUIVO = 'pages/cadastro-conta-financeira-cadastros.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-conta-financeira-cadastros.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const script = compileScript(descriptor, { id: 'conta-cadastros' })
const template = compileTemplate({ source: tpl, filename: 'cadastro-conta-financeira-cadastros.vue', id: 'conta-cadastros', compilerOptions: { isTS: true, bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

const lib = {}
new Function('exports', transpile(ler('lib/importacaoFiltros.ts')))(lib)
const libOrdem = {}
new Function('exports', transpile(ler('lib/ordemColunas.ts')))(libOrdem)
const pecaDaOrdem = transpile(ler('composables/useOrdemColunas.ts'))
const fonteSelecao = transpile(ler('composables/useSelecaoLote.ts'))
const COMPONENTES_SELECAO = ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => {
  const { descriptor } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  return [nome, transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content)]
})
// Menus fechados não aparecem (só com `open`); o Layout ▾ (sem `open`), sempre.
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled, ...Object.fromEntries(Object.entries(attrs).filter(([k]) => k.startsWith('data-'))) }, slots.default?.()) }
const popover = { props: { open: { default: true } }, setup: (p, { slots }) => { Vue.provide('aberto', () => p.open); return () => slots.default?.() } }
const conteudo = { inheritAttrs: false, setup: (_, { slots, attrs }) => { const aberto = Vue.inject('aberto'); return () => (aberto() ? Vue.h('div', attrs, slots.default?.()) : null) } }
const reka = { PopoverRoot: popover, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: conteudo }

// Os cadastros (nomes de bancos e categorias; nada de cliente). Fora de ordem de propósito: a tela põe em A–Z.
const CATEGORIAS = () => [
  { id: 'k-car', nome: 'carteira', funciona_como: 'carteira', ativa: true },
  { id: 'k-ban', nome: 'banco', funciona_como: 'banco', ativa: true },
  { id: 'k-cai', nome: 'caixa', funciona_como: 'caixa', ativa: true },
]
const BANCOS = () => [
  ['n-sto', 'stone', 'k-ban'], ['n-bb', 'bb', 'k-ban'], ['n-btg', 'btg', 'k-ban'], ['n-bmp', 'bmp', 'k-ban'],
  ['n-int', 'inter', 'k-ban'], ['n-san', 'santander', 'k-ban'], ['n-ita', 'itaú', 'k-ban'], ['n-bra', 'bradesco', 'k-ban'],
  ['n-nu', 'nubank', 'k-ban'], ['n-mp', 'mercado pago', 'k-car'], ['n-tt', 'tiktok', 'k-car'],
].map(([id, nome, categoria_id]) => ({ id, nome, categoria_id, categoria: CATEGORIAS().find((c) => c.id === categoria_id).nome, ativo: id !== 'n-btg' }))
// O que segura o Excluir (a frase do servidor da M-1118).
const EM_USO = { 'n-sto': 'Em uso em 4 contas financeiras.', 'n-ita': 'Em uso em 2 contas financeiras.', 'k-ban': 'Em uso em 9 bancos e 4 contas financeiras.' }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
const ROTA_CATEGORIAS = '/api/financeiro/contas-financeiras/categorias'
const ROTA_BANCOS = '/api/financeiro/contas-financeiras/bancos'

async function pagina(aba, { guardado = {}, admin = true, lista, categorias } = {}) {
  const ehBanco = aba === 'financeiro-conta-banco'
  const ROTA = ehBanco ? ROTA_BANCOS : ROTA_CATEGORIAS
  const chamadas = []
  const montados = []
  const ajudas = []
  const servidor = { lista: lista ?? (ehBanco ? BANCOS() : CATEGORIAS()), categorias: categorias ?? CATEGORIAS(), recusar: null }
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [structuredClone(Vue.toRaw(body))] : [])])
    if (servidor.recusar) { const r = servidor.recusar; servidor.recusar = null; throw r }
    if (ehBanco && url === ROTA_CATEGORIAS) return structuredClone(servidor.categorias)
    if (url === `${ROTA}/excluir-varios`) {
      if (body.so_conferir) return { detalhes: Object.fromEntries(body.ids.map((i) => [i, EM_USO[i] ? EM_USO[i].replace(/^Em/, 'em').replace(/\.$/, '') : 'sem uso'])), recusados: [] }
      const excluidos = []
      const recusados = []
      for (const i of body.ids) {
        if (EM_USO[i]) recusados.push({ id: i, nome: servidor.lista.find((c) => c.id === i).nome, motivo: EM_USO[i] })
        else { excluidos.push(i); servidor.lista = servidor.lista.filter((c) => c.id !== i) }
      }
      return { excluidos, recusados, notas: [] }
    }
    if (url !== ROTA && !url.startsWith(`${ROTA}/`)) throw new Error(`rota inesperada ${url}`)
    const id = url.split('/')[5]
    if (method === 'GET') return structuredClone(servidor.lista)
    if (method === 'POST') {
      const criado = { id: 'novo1', ...body, nome: body.nome.toLowerCase() }
      servidor.lista.push(criado)
      return structuredClone(criado)
    }
    const i = servidor.lista.findIndex((c) => c.id === id)
    Object.assign(servidor.lista[i], body)
    return structuredClone(servidor.lista[i])
  }
  const rota = `/cadastros/${aba}`
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useIsAdmin: () => Vue.computed(() => admin),
    useRoute: () => ({ path: rota, params: { aba } }), useAjuda: (a) => { ajudas.push(a) },
    localStorage: { getItem: (k) => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v }, removeItem: (k) => { delete guardado[k] } },
  }
  let ordem
  let selecao
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}], onMounted: (f) => montados.push(f), onBeforeUnmount: () => {} }
    if (n === '~/composables/useOrdemColunas') {
      const peca = {}
      new Function('exports', 'require', 'localStorage', pecaDaOrdem)(peca, requerer, globais.localStorage)
      return { useOrdemColunas: (...a) => (ordem = peca.useOrdemColunas(...a)) }
    }
    if (n === '~/composables/useSelecaoLote') {
      selecao ??= (() => { const m = {}; new Function('exports', 'require', fonteSelecao)(m, requerer); return m })()
      return selecao
    }
    if (n === 'lucide-vue-next') return new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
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
    registrarTopo(app, { user: { role: admin ? 'admin' : 'user', status: 'active' }, rota })
    for (const [nome, fonteC] of COMPONENTES_SELECAO) {
      const c = { exports: {} }
      new Function('require', 'module', 'exports', fonteC)(requerer, c, c.exports)
      app.component(nome, c.exports.default)
    }
    const ctx = {}
    const corpoDaPagina = await renderToString(app, ctx)
    return (corpoDaPagina + Object.values(ctx.teleports || {}).join('')).replace(/<!--[\s\S]*?-->/g, '')
  }
  const campo = () => ({ target: { value: '', defaultValue: '', blur() {} } })
  return {
    p, chamadas, servidor, guardado, html, assentar, ordem: () => ordem, ajudas,
    row: (id) => p.linhas.find((c) => c.id === id),
    async editarNome(id, valor) {
      const e = campo()
      p.preencher(this.row(id), e)
      e.target.value = valor
      p.aoSair(this.row(id), e)
      await assentar()
    },
    gravacoes: () => chamadas.filter(([m]) => m !== 'GET'),
  }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const corpo = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)]
  .map((tr) => [...tr[0].matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1])))
const fileiras = (h) => [...h.matchAll(/<nav\b[\s\S]*?<\/nav>/g)].map((m) => [...m[0].matchAll(/<a href="[^"]*" class="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((a) => (a[1].includes('aba-ativa') ? '*' : '') + texto(a[2])))
const ADMIN = { role: 'admin', status: 'active' }

// O topo sozinho (CadastrosTopo + CadastrosSubAbas de verdade) numa rota: as fileiras.
async function topo(rota, user = ADMIN) {
  const app = Vue.createSSRApp({ render: () => Vue.h(Vue.resolveComponent('CadastrosTopo'), null, { default: () => Vue.h(Vue.resolveComponent('CadastrosSubAbas')) }) })
  registrarTopo(app, { user, rota })
  return fileiras(await renderToString(app))
}

const menuItens = (h, campo) => [...h.split(`data-menu="${campo}"`)[1].split('</div>')[0].matchAll(/<span>([^<]*)<\/span>/g)].map((m) => m[1])

;(async () => {
  // ─────────────── 1. a quarta fileira, o clique na aba e só administrador
  {
    const fin = nav.TABS_CADASTROS_GRUPO.find((t) => t.label === 'Financeiro')
    const conta = fin.abas.find((t) => t.label === 'Conta financeira')
    assert.deepEqual(conta.abas.map((t) => [t.label, t.to, t.adminOnly, t.entrada]), [
      ['Banco', '/cadastros/financeiro-conta-banco', true, undefined],
      ['Categoria', '/cadastros/financeiro-conta-categoria', true, undefined],
      ['Conta financeira', '/cadastros/financeiro-conta-financeira', true, true],
    ], 'A–Z; abre na Conta financeira')
    assert.equal(nav.allowedTabs(fin.abas, ADMIN).find((t) => t.label === 'Conta financeira').to, '/cadastros/financeiro-conta-financeira', 'o clique na aba: o endereço de hoje')
    // O grupo Financeiro continua abrindo no Parceiro (a entrada da subaba só vale dentro da aba dela).
    assert.equal(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, ADMIN).find((g) => g.label === 'Financeiro').to, '/cadastros/financeiro-parceiro')
    assert.equal(nav.destinoDoGrupo(fin.abas, ADMIN), '/cadastros/financeiro-parceiro')
    assert.equal(nav.destinoDoGrupo(nav.TABS_CADASTROS, ADMIN), '/cadastros/centro-custo', 'o clique em Cadastros não muda')
    for (const [rota, quarta] of [
      ['/cadastros/financeiro-conta-banco', ['*Banco', 'Categoria', 'Conta financeira']],
      ['/cadastros/financeiro-conta-categoria', ['Banco', '*Categoria', 'Conta financeira']],
      ['/cadastros/financeiro-conta-financeira', ['Banco', 'Categoria', '*Conta financeira']],
    ]) {
      const f = await topo(rota)
      assert.equal(f.length, 4, rota)
      assert.ok(f[0].includes('*Cadastros'), rota)
      assert.ok(f[1].includes('*Financeiro'), rota)
      assert.deepEqual(f[2], ['*Conta financeira', 'Contas', 'Parceiro', 'Regra de lançamento'], rota)
      assert.deepEqual(f[3], quarta, rota)
    }
    // Quem não é administrador não vê o Financeiro (nem com todas as permissões dos Cadastros).
    const tudo = { view: true, edit: true, delete: true }
    const usuario = { role: 'user', status: 'active', permissions: { cadastro: tudo, cadastro_produtos: tudo, marcas: tudo, lojas_info: tudo } }
    assert.ok(!nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, usuario).some((g) => g.label === 'Financeiro'))
    assert.ok(!nav.allowedTabs(conta.abas, usuario).length)
  }

  // ─────────────── 1b. a página: um endereço por subaba, só administrador, quatro fileiras (390px)
  {
    assert.match(fonte, /definePageMeta\(\{\n  path: '\/cadastros\/:aba\(financeiro-conta-banco\|financeiro-conta-categoria\)',\n  \/\/ [^\n]*\n  key: \(r\) => r\.path,\n  middleware: \['admin'\],\n\}\)/)
    assert.match(tpl, /^\s*<div class="space-y-4 lg:-mb-\[3px\]">\s*<CadastrosTopo>\s*<CadastrosSubAbas \/>/)
    assert.ok(tpl.includes('lg:max-h-[max(240px,calc(100vh-390px))]'), 'quatro fileiras: 390px')
    assert.ok(!tpl.includes('calc(100vh-340px)'))
    assert.ok(ler('pages/cadastro-conta-financeira.vue').includes('lg:max-h-[max(240px,calc(100vh-390px))]'), 'a Conta financeira também')
    const { createRouter, createMemoryHistory } = require('vue-router')
    const caminho = /path: '([^']+)'/.exec(fonte)[1]
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: caminho, name: 'cad', component: {} }, { path: '/cadastros/financeiro-conta-financeira', name: 'cf', component: {} }] })
    assert.deepEqual(router.resolve('/cadastros/financeiro-conta-banco').matched.map((m) => m.name), ['cad'])
    assert.equal(router.resolve('/cadastros/financeiro-conta-banco').params.aba, 'financeiro-conta-banco')
    assert.deepEqual(router.resolve('/cadastros/financeiro-conta-categoria').matched.map((m) => m.name), ['cad'])
    assert.deepEqual(router.resolve('/cadastros/financeiro-conta-financeira').matched.map((m) => m.name), ['cf'])
    const aviso = console.warn
    console.warn = () => {}
    assert.deepEqual(router.resolve('/cadastros/financeiro-conta-outra').matched, [])
    console.warn = aviso
    assert.doesNotMatch(fonte, /bling/i)
    assert.doesNotMatch(tpl, /#[0-9a-fA-F]{6}\b|rgb\(|\b(bg|text|border|ring)-(white|black|blue|yellow|amber|sky|red|green|emerald|gray|slate)\b/)
  }

  // ─────────────── 2. o Banco: colunas, barra, A–Z, sem contagem, o menu Categoria
  {
    const t = await pagina('financeiro-conta-banco')
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', ROTA_CATEGORIAS], ['GET', ROTA_BANCOS]])
    const f = fileiras(h)
    assert.equal(f.length, 4)
    assert.deepEqual(f[3], ['*Banco', 'Categoria', 'Conta financeira'])
    assert.equal((h.match(/<h1\b/g) || []).length, 1)
    assert.deepEqual(titulos(h), ['', 'Banco', 'Categoria', 'Ativo'], 'Banco | Categoria | Ativo, sem coluna de contagem')
    assert.deepEqual(corpo(h), [
      ['', 'bb', 'banco', 'Sim'], ['', 'bmp', 'banco', 'Sim'], ['', 'bradesco', 'banco', 'Sim'], ['', 'btg', 'banco', 'Não'],
      ['', 'inter', 'banco', 'Sim'], ['', 'itaú', 'banco', 'Sim'], ['', 'mercado pago', 'carteira', 'Sim'], ['', 'nubank', 'banco', 'Sim'],
      ['', 'santander', 'banco', 'Sim'], ['', 'stone', 'banco', 'Sim'], ['', 'tiktok', 'carteira', 'Sim'],
    ], 'A–Z')
    assert.deepEqual([...tabela(h).matchAll(/<th class="[^"]*\btext-(left|center)\b/g)].map((m) => m[1]), ['left', 'center', 'center'], 'o Banco à esquerda')
    assert.doesNotMatch(texto(tabela(h)), /\d/, 'nada de contagem na tabela')
    assert.deepEqual([...h.matchAll(/data-(?:acao|campo)="(busca|layout|atualizar|incluir|selecionar-todos|excluir-selecionados)"/g)].map((m) => m[1]), ['busca', 'layout', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.match(h, /placeholder="buscar banco\.\.\."/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 11 bancos · 0 selecionados/)
    assert.match(h, /<table class="tabela-padrao w-full border-collapse" data-tabela-financeiro="financeiro-conta-banco"/)
    assert.doesNotMatch(tabela(h), /data-icone="ChevronDown"|<select\b|border-(l|r|x)\b/)
    // O menu Categoria: só as ativas que funcionam como banco ou carteira, A–Z (o caixa não entra).
    t.p.abrirMenu('categoria_id', t.row('n-sto'), true)
    h = await t.html()
    assert.deepEqual(menuItens(h, 'categoria_id'), ['banco', 'carteira'])
    // A busca olha o nome e a categoria.
    t.p.abrirMenu('categoria_id', t.row('n-sto'), false)
    t.p.busca = 'carteira'
    h = await t.html()
    assert.deepEqual(corpo(h).map((l) => l[1]), ['mercado pago', 'tiktok'])
    t.p.busca = 'ITAU'
    h = await t.html()
    assert.deepEqual(corpo(h).map((l) => l[1]), ['itaú'])
    t.p.busca = ''
    // O Layout: as colunas e o Filtrar; esconder fica neste navegador, numa chave só do Banco.
    h = await t.html()
    assert.deepEqual([...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1]), ['nome', 'categoria_id', 'ativo'])
    t.p.marcarValor('categoria_id', t.p.opcoes.categoria_id.find((o) => o.rotulo === 'banco').valor, false)
    await t.assentar()
    assert.deepEqual(t.p.visiveis.map((r) => r.nome), ['mercado pago', 'tiktok'])
    t.p.marcarValores('categoria_id', true)
    t.p.mostrarColuna('ativo', false)
    h = await t.html()
    assert.deepEqual(titulos(h), ['', 'Banco', 'Categoria'])
    assert.deepEqual(t.guardado, { 'contaFinanceiraBancos.colunasOcultas': 'ativo' })
    // A Ajuda com o caminho.
    assert.equal(t.ajudas.length, 1)
    assert.equal(t.ajudas[0].titulo, 'Cadastros')
    assert.ok(t.ajudas[0].conteudo[0].itens.some((i) => i.termo === 'Cadastros › Financeiro › Conta financeira › Banco'), JSON.stringify(t.ajudas[0]))
    assert.doesNotMatch(JSON.stringify(t.ajudas[0]), /bling/i)
    // Nenhum cadastrado; categoria inativa: a linha mostra o nome dela, o menu não a oferece.
    const v = await pagina('financeiro-conta-banco', { lista: [] })
    assert.match(texto(tabela(await v.html())), /Nenhum banco cadastrado/)
    const inativa = await pagina('financeiro-conta-banco', {
      lista: [{ id: 'n-x', nome: 'velho', categoria_id: 'k-old', categoria: 'antiga', ativo: true }],
      categorias: [...CATEGORIAS(), { id: 'k-old', nome: 'antiga', funciona_como: 'carteira', ativa: false }],
    })
    h = await inativa.html()
    assert.deepEqual(corpo(h), [['', 'velho', 'antiga', 'Sim']])
    inativa.p.abrirMenu('categoria_id', inativa.row('n-x'), true)
    h = await inativa.html()
    assert.deepEqual(menuItens(h, 'categoria_id'), ['banco', 'carteira'])
    assert.doesNotMatch(h, /role="alert"/)
    // Sem nenhuma categoria de banco ou carteira: o aviso no menu.
    const sem = await pagina('financeiro-conta-banco', { categorias: [{ id: 'k-cai', nome: 'caixa', funciona_como: 'caixa', ativa: true }] })
    sem.p.abrirNovo()
    sem.p.abrirMenu('categoria_id', sem.p.novo, true)
    h = await sem.html()
    assert.match(h, /data-aviso="menu-vazio">Nenhuma categoria de banco ou carteira cadastrada</)
  }

  // ─────────────── 2b. o Banco: incluir (Banco * e Categoria *), editar e a recusa
  {
    const t = await pagina('financeiro-conta-banco')
    const { p, gravacoes, servidor } = t
    p.abrirNovo()
    let h = await t.html()
    const novaLinha = (x) => tabela(x).split('data-linha="novo"')[1].split('</tr>')[0]
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Banco *'])
    assert.deepEqual(corpo(h)[0], ['', '', 'Categoria *', 'Salvar Cancelar'])
    assert.match(novaLinha(h), /data-celula="ativo"><div class="flex items-center justify-center gap-1"><input type="checkbox" class="size-4 shrink-0 accent-primary" aria-label="Ativo" data-novo-ativo checked><button[^>]*data-acao="salvar">Salvar<\/button><button[^>]*data-acao="cancelar">Cancelar<\/button><\/div>/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0" disabled[^>]*data-acao="incluir"/)
    p.novo.nome = 'Sicredi'
    p.salvarNovo()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Preencha o Banco e a Categoria\./)
    assert.deepEqual(gravacoes(), [])
    p.escolher(p.novo, 'categoria_id', 'k-ban')
    h = await t.html()
    assert.equal(corpo(h)[0][2], 'banco *')
    p.novo.nome = '  '
    p.salvarNovo()
    assert.deepEqual(gravacoes(), [], 'sem o Banco, nada')
    p.novo.nome = '  Sicredi  '
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(gravacoes(), [['POST', ROTA_BANCOS, { nome: 'Sicredi', categoria_id: 'k-ban', ativo: true }]])
    assert.doesNotMatch(h, /data-linha="novo"/)
    assert.ok(corpo(h).some((l) => l[1] === 'sicredi' && l[2] === 'banco'), 'o novo, em minúsculas pelo servidor')
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 12 bancos · 0 selecionados/)
    // Editar: o nome na célula, a Categoria e o Ativo pelo menu.
    await t.editarNome('n-bb', 'bb')
    assert.equal(gravacoes().length, 1, 'sem mudança, nada')
    await t.editarNome('n-bb', '')
    assert.match(await t.html(), /role="alert"[^>]*>.*O Banco é obrigatório\./)
    await t.editarNome('n-bb', ' banco do brasil ')
    p.escolher(t.row('n-tt'), 'categoria_id', 'k-car')
    p.escolher(t.row('n-tt'), 'categoria_id', 'k-ban')
    p.escolher(t.row('n-btg'), 'ativo', true)
    await t.assentar()
    assert.deepEqual(gravacoes().slice(1), [
      ['PATCH', `${ROTA_BANCOS}/n-bb`, { nome: 'banco do brasil' }],
      ['PATCH', `${ROTA_BANCOS}/n-tt`, { categoria_id: 'k-ban' }],
      ['PATCH', `${ROTA_BANCOS}/n-btg`, { ativo: true }],
    ])
    // A recusa do servidor (com uso, a categoria não muda) aparece com a frase dele e a célula volta.
    servidor.recusar = recusa(409, 'Banco em uso em 4 contas financeiras: a categoria não pode mudar.')
    p.escolher(t.row('n-sto'), 'categoria_id', 'k-car')
    await t.assentar()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Banco em uso em 4 contas financeiras: a categoria não pode mudar\./)
    assert.deepEqual(corpo(h).find((l) => l[1] === 'stone'), ['', 'stone', 'banco', 'Sim'])
    // Quem não é administrador: + Incluir desligado.
    const u = await pagina('financeiro-conta-banco', { admin: false })
    assert.match(await u.html(), /<button type="button" class="btn btn-sm h-7 py-0" disabled title="Só administrador" data-acao="incluir"/)
  }

  // ─────────────── 3. a Categoria: colunas, o que a conta pede, Incluir com os dois obrigatórios
  {
    const t = await pagina('financeiro-conta-categoria')
    const { p, gravacoes } = t
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', ROTA_CATEGORIAS]])
    assert.deepEqual(fileiras(h)[3], ['Banco', '*Categoria', 'Conta financeira'])
    assert.deepEqual(titulos(h), ['', 'Categoria', 'O que a conta pede', 'Ativa'], 'sem coluna de contagem')
    assert.deepEqual(corpo(h), [
      ['', 'banco', 'Empresa, banco, agência e conta', 'Sim'],
      ['', 'caixa', 'Empresa', 'Sim'],
      ['', 'carteira', 'Banco', 'Sim'],
    ])
    assert.deepEqual([...tabela(h).matchAll(/<th class="[^"]*\btext-(left|center)\b/g)].map((m) => m[1]), ['left', 'center', 'center'])
    assert.doesNotMatch(texto(tabela(h)), /\d/, 'nada de contagem na tabela')
    assert.match(h, /placeholder="buscar categoria\.\.\."/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 3 categorias · 0 selecionadas/)
    assert.deepEqual([...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1]), ['nome', 'funciona_como', 'ativo'])
    // O menu "O que a conta pede": os três, na ordem do pedido.
    p.abrirMenu('funciona_como', t.row('k-car'), true)
    h = await t.html()
    assert.deepEqual(menuItens(h, 'funciona_como'), ['Empresa, banco, agência e conta', 'Empresa', 'Banco'])
    p.abrirMenu('funciona_como', t.row('k-car'), false)
    // Incluir: Categoria * e O que a conta pede *.
    p.abrirNovo()
    h = await t.html()
    assert.deepEqual(corpo(h)[0], ['', '', 'O que a conta pede *', 'Salvar Cancelar'])
    assert.deepEqual([...tabela(h).split('data-linha="novo"')[1].split('</tr>')[0].matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Categoria *'])
    p.novo.nome = 'Corretora'
    p.salvarNovo()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Preencha a Categoria e O que a conta pede\./)
    assert.deepEqual(gravacoes(), [])
    p.escolher(p.novo, 'funciona_como', 'carteira')
    h = await t.html()
    assert.equal(corpo(h)[0][2], 'Banco *')
    p.novo.ativo = false
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(gravacoes(), [['POST', ROTA_CATEGORIAS, { nome: 'Corretora', funciona_como: 'carteira', ativa: false }]], 'a Ativa vai com o nome do servidor')
    assert.deepEqual(corpo(h).map((l) => [l[1], l[3]]), [['banco', 'Sim'], ['caixa', 'Sim'], ['carteira', 'Sim'], ['corretora', 'Não']])
    // Editar: o que a conta pede e a Ativa (o nome do servidor: `ativa`).
    p.escolher(t.row('k-cai'), 'funciona_como', 'caixa')
    p.escolher(t.row('k-cai'), 'funciona_como', 'carteira')
    p.escolher(t.row('k-cai'), 'ativo', false)
    await t.assentar()
    assert.deepEqual(gravacoes().slice(1), [
      ['PATCH', `${ROTA_CATEGORIAS}/k-cai`, { funciona_como: 'carteira' }],
      ['PATCH', `${ROTA_CATEGORIAS}/k-cai`, { ativa: false }],
    ])
    h = await t.html()
    assert.deepEqual(corpo(h)[1], ['', 'caixa', 'Banco', 'Não'])
    await t.editarNome('k-car', '')
    assert.match(await t.html(), /role="alert"[^>]*>.*A Categoria é obrigatória\./)
    p.mostrarColuna('funciona_como', false)
    await t.html()
    assert.deepEqual(t.guardado, { 'contaFinanceiraCategorias.colunasOcultas': 'funciona_como' })
    assert.ok(t.ajudas[0].conteudo[0].itens.some((i) => i.termo === 'Cadastros › Financeiro › Conta financeira › Categoria'))
    const v = await pagina('financeiro-conta-categoria', { lista: [] })
    assert.match(texto(tabela(await v.html())), /Nenhuma categoria cadastrada/)
  }

  // ─────────────── 5. excluir em uso: o motivo e a oferta de desativar
  {
    const t = await pagina('financeiro-conta-banco')
    const { p, gravacoes, servidor } = t
    for (const id of ['n-sto', 'n-ita', 'n-bb']) p.selecao.alternar(t.row(id))
    let h = await t.html()
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 11 bancos · 3 selecionados/)
    await p.selecao.abrir(p.selecao.excluir)
    h = await t.html()
    assert.deepEqual([...h.split('data-lista-selecao')[1].split('</ul>')[0].matchAll(/<li>([\s\S]*?)<\/li>/g)].map((m) => texto(m[1])), ['bb (sem uso)', 'itaú (em uso em 2 contas financeiras)', 'stone (em uso em 4 contas financeiras)'])
    assert.match(texto(h.split('data-aviso="em-uso"')[1]), /^>\s*O banco em uso não sai: continua na lista e pode ser desativado\./)
    await p.selecao.confirmar()
    h = await t.html()
    assert.deepEqual(gravacoes().map(([m, u, b]) => [m, u, b.so_conferir === true]), [
      ['POST', `${ROTA_BANCOS}/excluir-varios`, true],
      ['POST', `${ROTA_BANCOS}/excluir-varios`, false],
    ])
    assert.ok(!servidor.lista.some((b) => b.id === 'n-bb'), 'o sem uso saiu')
    assert.match(texto(h), /1 excluído; 2 recusados/)
    assert.match(texto(h), /Em uso em 4 contas financeiras\./)
    assert.match(texto(h.split('data-aviso="desativar-recusados"')[1]), /^> Os 2 bancos que não puderam sair podem ser desativados: ficam no cadastro, como inativos\. Desativar/)
    await p.desativarRecusados()
    await t.assentar()
    assert.deepEqual(gravacoes().slice(2).map(([m, u, b]) => [m, u, b]).sort((a, b) => a[1].localeCompare(b[1])), [
      ['PATCH', `${ROTA_BANCOS}/n-ita`, { ativo: false }],
      ['PATCH', `${ROTA_BANCOS}/n-sto`, { ativo: false }],
    ])
    h = await t.html()
    assert.doesNotMatch(h, /data-aviso="desativar-recusados"/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 10 bancos · 0 selecionados/)
    // A categoria, uma só: no singular e no feminino.
    const um = await pagina('financeiro-conta-categoria')
    um.p.selecao.alternar(um.row('k-ban'))
    await um.p.selecao.abrir(um.p.selecao.excluir)
    let h1 = await um.html()
    assert.match(texto(h1.split('data-aviso="em-uso"')[1]), /^>\s*A categoria em uso não sai: continua na lista e pode ser desativada\./)
    await um.p.selecao.confirmar()
    h1 = await um.html()
    assert.match(texto(h1), /Em uso em 9 bancos e 4 contas financeiras\./)
    assert.match(texto(h1.split('data-aviso="desativar-recusados"')[1]), /^> A categoria que não pôde sair pode ser desativada: fica no cadastro, como inativa\. Desativar/)
    await um.p.desativarRecusados()
    await um.assentar()
    assert.deepEqual(um.gravacoes().at(-1), ['PATCH', `${ROTA_CATEGORIAS}/k-ban`, { ativa: false }], 'a categoria: `ativa`')
  }

  // ─────────────── 6. o caminho no Histórico, na Ajuda e no grupo de acesso
  {
    const hnomes = ler('../api/app/historico/nomes.py')
    for (const [pag, nome] of [
      ['/cadastros/financeiro-conta-banco', 'Cadastros › Financeiro › Conta financeira › Banco'],
      ['/cadastros/financeiro-conta-categoria', 'Cadastros › Financeiro › Conta financeira › Categoria'],
      ['/cadastros/financeiro-conta-financeira', 'Cadastros › Financeiro › Conta financeira'],
    ]) assert.ok(hnomes.includes(`"${pag}": "${nome}"`), pag)
    assert.match(ler('lib/acessoGrupos.ts'), /inclui: 'Conta financeira › Banco, Conta financeira › Categoria, Conta financeira › Conta financeira, Contas › Categoria, /)
    assert.match(fonte, /const CAMINHO = `Cadastros › Financeiro › Conta financeira › \$\{sub\.titulo\}`/)
  }

  // ─────────────── 7. os avisos: "em Conta financeira" (o Consórcio) e "categoria"/"banco" nas recusas
  {
    assert.match(ler('components/ContasConsorcio.vue'), /'Nenhum banco cadastrado em Conta financeira'/)
    assert.doesNotMatch(ler('components/ContasConsorcio.vue'), /na aba Banco/)
    assert.match(ler('../api/app/routers/financeiro.py'), /"Esse banco não está cadastrado em Conta financeira"/)
    const servico = ler('../api/app/services/bancos.py')
    assert.match(servico, /MSG_TIPO = "Escolha a categoria: banco, caixa ou carteira"/)
    assert.match(servico, /MSG_NOME_COMPRIDO = f"Nome e banco: use até \{LIMITE\} letras"/)
    assert.doesNotMatch(servico, /o tipo não pode mudar|Escolha o tipo|Nome e plataforma|Plataforma e conta/)
  }

  console.log('cadastro-conta-financeira-m1119: ok')
})().catch((e) => { console.error(e); process.exit(1) })
