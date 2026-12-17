// Run from apps/web: node tests/cadastros-contas-plataforma-m755-m756.cjs
// M-755 e M-756 (Prévia 144, 11/12/2026). Trava:
//  - M-755: a aba Contas da primeira fileira ganhou a fileira Contas | Celular | E-mail | Plataforma |
//    Servidor (TABS_CADASTROS_CONTAS; components/CadastrosContasAbas.vue), nos MESMOS endereços e com a
//    mesma permissão; Cadastros › Cadastros perdeu o grupo Contas; a aba E-mails saiu da primeira
//    fileira e virou Cadastros › Atendimento › E-mails (mesmo endereço /email-padroes); o Histórico com
//    os nomes novos;
//  - M-756: composables/usePlataformas.ts (lista, nome, ordem, símbolo, reserva das 11, apelido
//    mercadolivre) e useMarketplaces.ts lendo dele; a tela Cadastros › Contas › Plataforma DE VERDADE
//    (setup + HTML de SSR, topo de Cadastros e peça da M-550 de verdade, servidor dublê): as 11 na
//    ordem, Atualizar | + Incluir | Selecionar todos | lixeira | "11 plataformas · 0 selecionadas";
//    incluir (código do nome, no fim), renomear, mudar a ordem, a lixeira com a recusa de quem está em
//    uso; quem não é administrador só vê.
//  - M-783: a coluna Símbolo antes do Nome (components/PlataformaSimbolo.vue de verdade: a imagem
//    enviada ou o desenho; Shein e plataforma nova com "(sem símbolo)"); Trocar (PNG/JPG/SVG até
//    200 KB, a recusa antes de mandar) e Tirar, só para administrador; depois da troca a lista nova vale
//    na hora (o símbolo aparece em quem lê o cadastro, como Cadastros › Contas).
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { nav, ler, transpile } = require('./topo-cadastros.cjs')

const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
  [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((a) => (/aba-ativa/.test(a[1]) ? '*' : '') + texto(a[2])))
const contagem = (h) => texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, '')
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const semComentario = (s) => s.replace(/<!--[\s\S]*?-->/g, '')
const v = { view: true }

// Os composables de verdade (usePlataformas e useMarketplaces), sem navegador (fica a reserva).
const plat = {}
new Function('exports', 'require', transpile(ler('composables/usePlataformas.ts')))(plat, (n) => (n === 'vue' ? Vue : require(n)))
const mkts = {}
new Function('exports', 'require', transpile(ler('composables/useMarketplaces.ts')))(mkts, (n) => (n === 'vue' ? Vue : n === '~/composables/usePlataformas' ? plat : require(n)))

const ONZE = [['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'], ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site']]

// ═══════════════════════════════════════════════ 1) M-755: as fileiras
{
  const contas = nav.TABS_CADASTROS.find((t) => t.label === 'Contas')
  assert.equal(contas.abas, nav.TABS_CADASTROS_CONTAS, 'a aba Contas é um grupo com as abas dela')
  assert.deepEqual(nav.TABS_CADASTROS_CONTAS.map((t) => [t.label, t.to, t.resource, !!t.adminOnly]), [
    ['Contas', '/store-info', 'lojas_info', false],
    ['Celular', '/cadastros/lojas-celular', 'cadastro', false],
    ['E-mail', '/cadastros/lojas-email', 'cadastro', false],
    ['Plataforma', '/cadastros/plataforma', 'lojas_info', false],
    ['Servidor', '/cadastros/lojas-servidor', 'cadastro', false],
  ], 'Contas | Celular | E-mail | Plataforma | Servidor, nos endereços e permissões de antes')
  // A aba de cima acesa é Contas nas cinco telas (e só ela).
  assert.deepEqual(nav.tabRoutes(contas), nav.TABS_CADASTROS_CONTAS.map((t) => t.to))
  const cadastros = nav.TABS_CADASTROS.find((t) => t.label === 'Cadastros')
  for (const to of nav.TABS_CADASTROS_CONTAS.map((t) => t.to)) assert.ok(!nav.tabRoutes(cadastros).includes(to), `${to}: fora de Cadastros › Cadastros`)
  // M-857 (13/12/2026): a E-mails saiu (/email-padroes leva à Marcas x sites).
  assert.ok(!nav.tabRoutes(cadastros).includes('/email-padroes'), 'M-857: sem a E-mails')
  // Cadastros › Cadastros sem Contas; a primeira fileira sem E-mails.
  assert.deepEqual(nav.TABS_CADASTROS_GRUPO.map((g) => g.label), ['Conciliação', 'Estoque', 'Financeiro', 'Marketing', 'Pedidos', 'Venda', 'Atendimento'])
  assert.ok(!nav.TABS_CADASTROS.some((t) => t.label === 'E-mails'))
  assert.deepEqual(nav.TABS_CADASTROS_GRUPO.at(-1).abas.map((t) => t.label), ['Contas', 'Zap'], 'M-857: sem E-mails')
  // Cada um vê só o que já via; o clique em Contas leva à primeira que vê.
  const P = (permissions) => ({ role: 'user', status: 'active', permissions })
  const ve = (u) => nav.allowedTabs(nav.TABS_CADASTROS_CONTAS, u).map((t) => t.label)
  assert.deepEqual(ve({ role: 'admin', status: 'active' }), ['Contas', 'Celular', 'E-mail', 'Plataforma', 'Servidor'])
  assert.deepEqual(ve(P({ cadastro: v })), ['Celular', 'E-mail', 'Servidor'])
  assert.deepEqual(ve(P({ lojas_info: v })), ['Contas', 'Plataforma'], 'quem vê Contas vê a Plataforma (só de ver)')
  assert.deepEqual(ve(P({ empresa: v })), [])
  const abaContas = (u) => nav.allowedTabs(nav.TABS_CADASTROS, u).find((t) => t.label === 'Contas')
  assert.equal(abaContas(P({ cadastro: v })).to, '/cadastros/lojas-celular')
  assert.equal(abaContas(P({ lojas_info: v, cadastro: v })).to, '/store-info')
  assert.equal(abaContas(P({ empresa: v })), undefined)
  // As páginas: a fileira de Contas logo abaixo da primeira, sem a do grupo Cadastros; duas fileiras
  // (a moldura em 100vh − 290px).
  for (const arq of ['pages/store-info.vue', 'pages/cadastros/lojas.vue', 'pages/cadastro-plataforma.vue']) {
    const t = parse(ler(arq)).descriptor.template.content
    assert.match(t, /<CadastrosTopo>\s*(<!--[\s\S]*?-->\s*)?<CadastrosContasAbas \/>/, `${arq}: a fileira de Contas no topo`)
    assert.doesNotMatch(t, /CadastrosSubAbas/, arq)
    assert.ok(t.includes('calc(100vh-290px)'), `${arq}: duas fileiras`)
  }
  assert.match(ler('components/CadastrosContasAbas.vue'), /<RouteTabs :tabs="TABS_CADASTROS_CONTAS" aria-label="Abas de Contas" data-abas-contas \/>/, 'sem `mesmo-com-uma`: com uma só, a fileira some')
  // O Histórico.
  const nomes = ler('../api/app/historico/nomes.py')
  for (const [to, nome] of [
    ['/cadastros/lojas-celular', 'Cadastros › Contas › Celular'], ['/cadastros/lojas-email', 'Cadastros › Contas › E-mail'],
    ['/cadastros/lojas-servidor', 'Cadastros › Contas › Servidor'], ['/cadastros/plataforma', 'Cadastros › Contas › Plataforma'],
    ['/api/plataformas', 'Cadastros › Contas › Plataforma'],
    // M-857 (13/12/2026): a E-mails saiu; o endereço e o nome de antes seguem para a Marcas x sites.
    ['/email-padroes', 'Cadastros › Marketing › Marcas x sites'],
  ]) assert.ok(nomes.includes(`    "${to}": "${nome}",`), `nomes.py: ${to}`)
  assert.ok(nomes.includes('    "Cadastros › Atendimento › E-mails": "Cadastros › Marketing › Marcas x sites",'), 'M-857: o nome de antes da E-mails acha a Marcas x sites')
}

// ═══════════════════════════════════════════════ 2) M-756: usePlataformas e useMarketplaces
{
  const p = plat.usePlataformas()
  assert.deepEqual(p.lista().map((x) => [x.codigo, x.nome, x.ordem]), ONZE.map(([c, n], i) => [c, n, i + 1]), 'a reserva: as 11 de hoje, nesta ordem')
  assert.equal(p.nome('ml'), 'ML')
  assert.equal(p.nome('mercadolivre'), 'ML', 'o apelido vale para ml')
  assert.equal(p.nome(' Mercado Livre '), 'ML')
  assert.equal(p.nome('xyz'), 'xyz', 'fora do cadastro: o código')
  assert.equal(p.nome('xyz', 'Outra'), 'Outra')
  assert.equal(p.ordem('amazon'), 3)
  assert.equal(p.ordem('xyz'), 9999, 'fora do cadastro: no fim')
  assert.equal(p.simbolo('ml'), '')
  assert.deepEqual([...mkts.MARKETPLACES], ONZE.map(([c]) => c), 'useMarketplaces vem do cadastro')
  assert.equal(mkts.MARKETPLACE_LABELS.aliexpress, 'AliExpress')
  assert.equal(mkts.MARKETPLACE_SHORT.ml, 'ML')
  // Uma lista nova vale na hora (sem publicar código), nas duas peças.
  const nova = [...ONZE.map(([c, n], i) => ({ codigo: c, nome: c === 'ml' ? 'Mercado Livre' : n, ordem: i + 2, simbolo: '' })), { codigo: 'mercadopago', nome: 'Mercado Pago', ordem: 1, simbolo: '/api/plataformas/mercadopago/simbolo?v=1' }]
  assert.equal(plat.aplicarPlataformas(nova), true)
  assert.equal(p.lista()[0].codigo, 'mercadopago', 'na ordem do cadastro')
  assert.equal(p.nome('mercadolivre'), 'Mercado Livre')
  assert.equal(p.simbolo('mercadopago'), '/api/plataformas/mercadopago/simbolo?v=1')
  assert.equal(mkts.MARKETPLACES[0], 'mercadopago')
  assert.equal(mkts.MARKETPLACE_LABELS.mercadopago, 'Mercado Pago')
  assert.equal(plat.aplicarPlataformas([]), false, 'lista vazia não apaga a de agora')
  assert.equal(plat.aplicarPlataformas({ erro: 1 }), false)
  assert.equal(p.lista().length, 12)
  plat.aplicarPlataformas(ONZE.map(([c, n], i) => ({ codigo: c, nome: n, ordem: i + 1, simbolo: '' })))
  assert.equal(mkts.MARKETPLACES.length, 11)
  assert.equal(mkts.MARKETPLACE_LABELS.mercadopago, undefined, 'a que saiu some das peças')
}

// ═══════════════════════════════════════════════ 3) a tela Plataforma, de verdade
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { setup: () => () => null } }
const requererComp = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote, 'reka-ui': reka })[n] ?? require(n)
const COMPONENTES = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => {
  const { descriptor: d } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(compileScript(d, { id: nome, inlineTemplate: true }).content))(requererComp, mod, mod.exports)
  return [nome, mod.exports.default]
}))
// M-783: o PlataformaSimbolo de verdade; o desenho (AtendimentoIconePlataforma) por um dublê que diz qual.
const SIMBOLO = (() => {
  const { descriptor: d } = parse(ler('components/PlataformaSimbolo.vue'), { filename: 'PlataformaSimbolo.vue' })
  const mod = { exports: {} }
  const req = (n) => ({ vue: Vue, '~/composables/usePlataformas': plat })[n] ?? require(n)
  new Function('require', 'module', 'exports', transpile(compileScript(d, { id: 'PlataformaSimbolo', inlineTemplate: true }).content))(req, mod, mod.exports)
  return mod.exports.default
})()
const DESENHO = { props: { plataforma: String, tamanho: Number, decorativo: Boolean }, setup: (p) => () => Vue.h('i', { 'data-desenho': p.plataforma, 'data-tamanho': p.tamanho }) }
function registrarTopo(app, { user, rota }) {
  const globais = { useAuthStore: () => ({ user }), useRoute: () => ({ path: rota }), useState: () => Vue.ref(0) }
  const requerer = (n) => {
    if (n === 'vue') return Vue
    if (n === '~/lib/navGroups') return nav
    throw new Error(`import inesperado no topo: ${n}`)
  }
  for (const nome of ['CadastrosTopo', 'RouteTabs', 'CadastrosSubAbas', 'CadastrosContasAbas']) {
    const { descriptor } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports, ...Object.values(globais))
    app.component(nome, mod.exports.default)
  }
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
}
const ARQ = 'pages/cadastro-plataforma.vue'
const pag = (() => {
  const { descriptor, errors } = parse(ler(ARQ), { filename: 'cadastro-plataforma.vue' })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: ARQ })
  const template = compileTemplate({ source: descriptor.template.content, filename: ARQ, id: ARQ, compilerOptions: { bindingMetadata: script.bindings, comments: false } })
  assert.deepEqual(template.errors, [])
  return { tpl: descriptor.template.content, codigo: transpile(script.content), desenho: transpile(template.code) }
})()
const ADMIN = { id: 'adm', role: 'admin', status: 'active' }
const COMUM = { id: 'u', role: 'user', status: 'active', permissions: { lojas_info: v } }

// O servidor dublê: as regras do routers/plataformas.py (código do nome, repetidos, em uso).
function servidor(estado) {
  const lista = () => structuredClone([...estado.lista].sort((a, b) => a.ordem - b.ordem))
  const codigoDo = (nome) => nome.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]/g, '')
  return (method, url, body) => {
    if (estado.recusar) throw estado.recusar
    if (method === 'GET' && url === '/api/plataformas') return lista()
    if (method === 'POST' && url === '/api/plataformas') {
      const codigo = codigoDo(body.nome)
      if (estado.lista.some((p) => p.nome.toLowerCase() === body.nome.trim().toLowerCase())) throw recusa(409, { code: 'nome_repetido', mensagem: `Já existe a plataforma “${body.nome.trim()}”.` })
      if (estado.lista.some((p) => p.codigo === codigo)) throw recusa(409, { code: 'codigo_repetido', mensagem: `O código “${codigo}” já é de outra plataforma.` })
      const p = { codigo, nome: body.nome.trim(), ordem: Math.max(...estado.lista.map((x) => x.ordem)) + 1, simbolo: '' }
      estado.lista.push(p)
      return structuredClone(p)
    }
    let m = /^\/api\/plataformas\/([a-z0-9]+)$/.exec(url)
    if (method === 'PATCH' && m) {
      const p = estado.lista.find((x) => x.codigo === m[1])
      p.nome = body.nome.trim()
      return structuredClone(p)
    }
    m = /^\/api\/plataformas\/([a-z0-9]+)\/mover$/.exec(url)
    if (method === 'POST' && m) {
      const l = [...estado.lista].sort((a, b) => a.ordem - b.ordem)
      const i = l.findIndex((x) => x.codigo === m[1])
      const j = body.direcao === 'subir' ? i - 1 : i + 1
      if (j >= 0 && j < l.length) [l[i], l[j]] = [l[j], l[i]]
      l.forEach((x, k) => { x.ordem = k + 1 })
      estado.lista = l
      return lista()
    }
    if (method === 'POST' && url === '/api/plataformas/excluir-varios') {
      const uso = (c) => estado.uso[c]
      const recusados = body.ids.filter(uso).map((id) => ({ id, nome: estado.lista.find((p) => p.codigo === id).nome, motivo: `em uso em ${uso(id)}` }))
      const livres = body.ids.filter((id) => !uso(id))
      if (body.so_conferir) return { detalhes: Object.fromEntries(body.ids.map((id) => [id, uso(id) ? `em uso em ${uso(id)}` : 'sem uso'])), recusados: [] }
      estado.lista = estado.lista.filter((p) => !livres.includes(p.codigo))
      return { excluidos: livres, recusados, notas: [] }
    }
    m = /^\/api\/plataformas\/([a-z0-9]+)\/simbolo$/.exec(url)
    if (m && (method === 'PUT' || method === 'DELETE')) {
      const p = estado.lista.find((x) => x.codigo === m[1])
      estado.versao = (estado.versao || 0) + 1
      p.simbolo = method === 'PUT' ? `/api/plataformas/${p.codigo}/simbolo?v=${estado.versao}` : ''
      return structuredClone(p)
    }
    throw new Error(`api falsa não conhece ${method} ${url}`)
  }
}

async function montar({ user = ADMIN, estado, naJanela = true }) {
  const chamadas = []
  const api = async (url, { method = 'GET', body } = {}) => {
    const corpo = body instanceof FormData ? { arquivo: body.get('file')?.name } : body
    chamadas.push([method, url, ...(corpo ? [structuredClone(corpo)] : [])])
    return servidor(estado)(method, url, body)
  }
  const auth = { user }
  // `window`: a página só espalha a lista nova no navegador (no SSR, o estado é de todos).
  const globais = { definePageMeta: () => {}, useApi: () => ({ api }), useAuthStore: () => auth, computed: Vue.computed, ref: Vue.ref, window: naJanela ? {} : undefined }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/composables/usePlataformas') return plat
    throw new Error(`import inesperado: ${n}`)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), pag.codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const p = Vue.proxyRefs(cru)
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', pag.desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user, rota: '/cadastros/plataforma' })
    for (const [nome, c] of Object.entries(COMPONENTES)) app.component(nome, c)
    app.component('Button', { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { 'data-acao': attrs['data-acao'], disabled: attrs.disabled }, slots.default?.()) })
    app.component('PlataformaSimbolo', SIMBOLO)
    app.component('AtendimentoIconePlataforma', DESENHO)
    return semComentario(await renderToString(app))
  }
  return { p, chamadas, html }
}
const ESTADO = () => ({ lista: ONZE.map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' })), uso: { ml: '28 contas, 5 empresas e 1.200 pedidos', shein: '3 contas' } })
const nomes = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<td [^>]*data-coluna="nome"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1]))

;(async () => {
  {
    const estado = ESTADO()
    const t = await montar({ estado })
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/plataformas']], 'só a leitura ao abrir')
    const f = fileiras(h)
    assert.equal(f.length, 2, 'duas fileiras: a primeira e a de Contas')
    assert.ok(f[0].includes('*Contas'), 'a aba de cima acesa é Contas')
    assert.deepEqual(f[1], ['Contas', 'Celular', 'E-mail', '*Plataforma', 'Servidor'])
    assert.equal((h.match(/<h1\b/g) || []).length, 1)
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.deepEqual([...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]), ['atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'], 'Atualizar | + Incluir | Selecionar todos | lixeira')
    assert.equal(contagem(h), '11 plataformas · 0 selecionadas')
    assert.deepEqual([...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1])), ['', 'Símbolo', 'Nome', 'Ordem'])
    assert.deepEqual(nomes(h), ONZE.map(([, n]) => n), 'as 11, na ordem do cadastro')
    assert.match(h, /<table class="tabela-padrao w-full table-fixed text-sm border-collapse">/)
    assert.doesNotMatch(semComentario(pag.tpl), /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white/, 'cores só pelo tema')
    // As setas: a primeira não sobe, a última não desce.
    const linhas = tabela(h).split('<tbody>')[1].match(/<tr\b[\s\S]*?<\/tr>/g)
    assert.match(linhas[0], /<button[^>]* disabled [^>]*data-acao="subir"/)
    assert.doesNotMatch(linhas[0], /<button[^>]* disabled [^>]*data-acao="descer"/)
    assert.match(linhas.at(-1), /<button[^>]* disabled [^>]*data-acao="descer"/)

    // + Incluir: só o nome; o código sai do nome; entra no fim; vale na hora no usePlataformas.
    t.p.abrirCadastro()
    h = await t.html()
    assert.match(h, /data-janela="cadastro"[\s\S]*Nova plataforma[\s\S]*maxlength="40"/)
    assert.doesNotMatch(h, /data-aviso="codigo"/)
    t.p.cadNome = 'Mercado Pago'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.deepEqual(t.chamadas.slice(1), [['POST', '/api/plataformas', { nome: 'Mercado Pago' }], ['GET', '/api/plataformas']])
    assert.doesNotMatch(h, /data-janela="cadastro"/)
    assert.equal(nomes(h).at(-1), 'Mercado Pago')
    assert.equal(contagem(h), '12 plataformas · 0 selecionadas')
    assert.equal(plat.usePlataformas().nome('mercadopago'), 'Mercado Pago', 'as outras telas abertas já leem')
    assert.equal(mkts.MARKETPLACE_LABELS.mercadopago, 'Mercado Pago')
    // Repetido: a frase do servidor na janela, que fica aberta.
    t.p.abrirCadastro()
    t.p.cadNome = 'shopee'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.match(h, /data-janela="cadastro"[\s\S]*role="alert"[\s\S]*Já existe a plataforma “shopee”\./)
    // Vazio: nem chama o servidor.
    const n = t.chamadas.length
    t.p.cadNome = '   '
    await t.p.salvarCadastro()
    assert.equal(t.chamadas.length, n)
    assert.equal(t.p.cadErro, 'Digite o nome.')
    t.p.fecharCadastro()
    // Renomear (clique na linha): só o nome; o código não muda.
    t.p.abrirLinha(t.p.naOrdem.find((x) => x.codigo === 'ml'))
    h = await t.html()
    assert.match(texto(h), /Editar plataforma .* Código: ml \(não muda\)\./)
    t.p.cadNome = 'Mercado Livre'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['PATCH', '/api/plataformas/ml', { nome: 'Mercado Livre' }])
    assert.equal(nomes(await t.html())[0], 'Mercado Livre')
    // Mudar a ordem: a lista que o servidor devolve vale na hora.
    await t.p.mover(t.p.naOrdem.find((x) => x.codigo === 'shopee'), 'subir')
    h = await t.html()
    assert.deepEqual(t.chamadas.at(-1), ['POST', '/api/plataformas/shopee/mover', { direcao: 'subir' }])
    assert.deepEqual(nomes(h).slice(0, 3), ['Shopee', 'Mercado Livre', 'Amazon'])
    assert.equal(plat.usePlataformas().ordem('shopee'), 1)
  }
  {
    // A lixeira: a janela mostra antes quem está em uso; exclui só a sem uso.
    const estado = ESTADO()
    estado.lista.push({ codigo: 'teste', nome: 'Teste', ordem: 12, simbolo: '' })
    const t = await montar({ estado })
    const ml = t.p.naOrdem.find((x) => x.codigo === 'ml')
    const teste = t.p.naOrdem.find((x) => x.codigo === 'teste')
    t.p.selecao.alternar(ml)
    t.p.selecao.alternar(teste)
    assert.equal(contagem(await t.html()), '12 plataformas · 2 selecionadas')
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await assentar()
    const [metodo, url, corpo] = t.chamadas.at(-1)
    assert.deepEqual([metodo, url, corpo.so_conferir, corpo.ids], ['POST', '/api/plataformas/excluir-varios', true, ['ml', 'teste']], 'a janela pergunta antes (só conferir)')
    assert.equal(t.p.selecao.frase, 'Excluir as 2 plataformas marcadas?')
    assert.equal(t.p.selecao.detalheTexto(ml), 'em uso em 28 contas, 5 empresas e 1.200 pedidos')
    assert.equal(t.p.selecao.detalheTexto(teste), 'sem uso')
    await t.p.selecao.confirmar()
    await assentar()
    const h = await t.html()
    assert.match(t.p.selecao.textoResultado, /^1 excluída; 1 recusada:/)
    assert.match(texto(h), /ML[^]*em uso em 28 contas/, 'a recusa diz onde está em uso')
    assert.ok(!nomes(h).includes('Teste'), 'a sem uso saiu')
    assert.equal(nomes(h).length, 11)
    assert.ok(!t.chamadas.some(([m]) => m === 'DELETE'))
  }
  {
    // No servidor (SSR, sem window): a tela lê, mas não mexe na lista compartilhada do processo.
    {
      const antes = plat.usePlataformas().lista().map((x) => x.codigo).join()
      const s = await montar({ estado: { ...ESTADO(), lista: [{ codigo: 'so', nome: 'Só no SSR', ordem: 1, simbolo: '' }] }, naJanela: false })
      assert.deepEqual(s.p.naOrdem.map((x) => x.codigo), ['so'])
      assert.equal(plat.usePlataformas().lista().map((x) => x.codigo).join(), antes, 'a lista do processo não mudou')
    }
    // Quem não é administrador: vê a lista; + Incluir e a lixeira desligados; sem setas; a linha não abre.
    const t = await montar({ user: COMUM, estado: ESTADO() })
    const h = await t.html()
    assert.match(h, /<button[^>]*disabled[^>]*title="Só administrador"[^>]*data-acao="incluir"/)
    assert.doesNotMatch(tabela(h), /cursor-pointer|data-acao="subir"|data-acao="descer"/)
    assert.deepEqual([...tabela(h).split('<tbody>')[1].matchAll(/<td [^>]*data-coluna="ordem"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1])).slice(0, 3), ['1', '2', '3'], 'a ordem em número')
    t.p.abrirLinha(t.p.naOrdem[0])
    assert.doesNotMatch(await t.html(), /data-janela="cadastro"/)
    const n = t.chamadas.length
    await t.p.mover(t.p.naOrdem[1], 'subir')
    assert.equal(t.chamadas.length, n, 'mover nem chama o servidor')
    // Prévia 176 (M-995, 17/12/2026): sem a caixinha e sem bem, o Imobilizado sai; Contas é a única aba de Cadastros
    // dela e a 1ª fileira, de uma aba só, não aparece. Fica a das abas de Contas.
    assert.deepEqual(fileiras(h), [['Contas', '*Plataforma']], 'quem só vê Contas: Contas | Plataforma')
    // A recusa do servidor aparece no aviso da tela.
    const e = await montar({ estado: { ...ESTADO(), recusar: recusa(500, 'erro no servidor') } })
    assert.match(await e.html(), /role="alert"[^>]*>[\s\S]*erro no servidor/)
  }
  {
    // M-783: a coluna Símbolo.
    const celulas = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<td [^>]*data-coluna="simbolo"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => m[1])
    const estado = ESTADO()
    estado.lista.push({ codigo: 'mercadopago', nome: 'Mercado Pago', ordem: 12, simbolo: '' })
    const t = await montar({ estado })
    let h = await t.html()
    let c = celulas(h)
    assert.equal(c.length, 12)
    // Sem imagem enviada: o desenho de hoje, em 22 px; quem não tem desenho (Shein, nova) diz "(sem símbolo)".
    assert.deepEqual(c.map((x) => /data-desenho="([^"]+)"/.exec(x)?.[1]), ['ml', 'shopee', 'amazon', 'aliexpress', 'temu', 'tiktok', 'shein', 'magalu', 'carrefour', 'netshoes', 'site', 'mercadopago'])
    assert.ok(c.every((x) => /data-tamanho="22"/.test(x)))
    const semSimb = (cs) => cs.map((x, i) => (/\(sem símbolo\)/.test(x) ? i : -1)).filter((i) => i >= 0).map((i) => t.p.naOrdem[i].codigo)
    assert.deepEqual(semSimb(c), ['shein', 'mercadopago'])
    // Administrador: Trocar em todas; Tirar só onde há imagem própria (nenhuma ainda).
    assert.equal(c.filter((x) => /data-acao="trocar-simbolo"/.test(x)).length, 12)
    assert.equal(c.filter((x) => /data-acao="tirar-simbolo"/.test(x)).length, 0)
    assert.match(h, /<input[^>]*type="file"[^>]*accept="image\/png,image\/jpeg,image\/svg\+xml,\.png,\.jpg,\.jpeg,\.svg"/)
    // Recusas antes de mandar: tipo errado e maior que 200 KB.
    const shein = () => t.p.naOrdem.find((x) => x.codigo === 'shein')
    const n0 = t.chamadas.length
    t.p.escolherSimbolo(shein())
    await t.p.aoEscolherSimbolo({ target: { files: [new File(['GIF89a'], 'a.gif', { type: 'image/gif' })] } })
    assert.equal(t.p.error, 'Envie uma imagem PNG, JPG ou SVG.')
    t.p.escolherSimbolo(shein())
    await t.p.aoEscolherSimbolo({ target: { files: [new File([new Uint8Array(200 * 1024 + 1)], 'g.png', { type: 'image/png' })] } })
    assert.equal(t.p.error, 'A imagem passa de 200 KB. Envie uma menor.')
    assert.equal(t.chamadas.length, n0, 'recusado na tela: nada vai ao servidor')
    // Trocar: PUT com o arquivo, relê a lista; a imagem aparece no lugar do desenho e vale para quem lê o cadastro.
    t.p.escolherSimbolo(shein())
    assert.equal(t.p.error, null)
    await t.p.aoEscolherSimbolo({ target: { files: [new File([new Uint8Array(200 * 1024)], 'shein.png', { type: 'image/png' })] } })
    assert.deepEqual(t.chamadas.slice(n0), [['PUT', '/api/plataformas/shein/simbolo', { arquivo: 'shein.png' }], ['GET', '/api/plataformas']])
    h = await t.html()
    c = celulas(h)
    const iShein = t.p.naOrdem.findIndex((x) => x.codigo === 'shein')
    assert.match(c[iShein], /<img[^>]*src="\/api\/plataformas\/shein\/simbolo\?v=1"[^>]*width="22"[^>]*height="22"/)
    assert.match(c[iShein], /<img[^>]* alt(?:="")? [^>]*aria-hidden="true"/, 'decorativa: o nome já está ao lado')
    assert.doesNotMatch(c[iShein], /data-desenho|\(sem símbolo\)/)
    assert.equal(c.filter((x) => /data-acao="tirar-simbolo"/.test(x)).length, 1, 'Tirar só na que tem imagem')
    assert.equal(plat.usePlataformas().simbolo('shein'), '/api/plataformas/shein/simbolo?v=1', 'a lista nova vale na hora')
    // SVG pelo nome do arquivo (navegador que não diz o tipo) também vai.
    t.p.escolherSimbolo(t.p.naOrdem.find((x) => x.codigo === 'ml'))
    await t.p.aoEscolherSimbolo({ target: { files: [new File(['<svg/>'], 'ml.svg', { type: '' })] } })
    assert.equal(estado.lista.find((x) => x.codigo === 'ml').simbolo, '/api/plataformas/ml/simbolo?v=2')
    // Tirar: DELETE e volta ao desenho.
    const n1 = t.chamadas.length
    await t.p.tirarSimbolo(shein())
    assert.deepEqual(t.chamadas.slice(n1), [['DELETE', '/api/plataformas/shein/simbolo'], ['GET', '/api/plataformas']])
    h = await t.html()
    assert.match(celulas(h)[iShein], /data-desenho="shein"[\s\S]*\(sem símbolo\)/)
    assert.equal(plat.usePlataformas().simbolo('shein'), '')
    // Recusa do servidor aparece no aviso.
    estado.recusar = recusa(415, { code: 'simbolo_svg', mensagem: 'Este SVG tem partes que o sistema não aceita (script, link para fora ou código embutido). Exporte de novo como SVG simples ou envie em PNG.' })
    t.p.escolherSimbolo(shein())
    await t.p.aoEscolherSimbolo({ target: { files: [new File(['<svg onload=x>'], 'm.svg', { type: 'image/svg+xml' })] } })
    assert.equal(t.p.error, 'Este SVG tem partes que o sistema não aceita (script, link para fora ou código embutido). Exporte de novo como SVG simples ou envie em PNG.')
    delete estado.recusar
    // Quem não é administrador: vê os símbolos, sem Trocar nem Tirar nem a escolha de arquivo.
    const u = await montar({ user: COMUM, estado })
    const hu = await u.html()
    const cu = celulas(hu)
    assert.equal(cu.length, 12)
    assert.match(cu[0], /<img[^>]*src="\/api\/plataformas\/ml\/simbolo\?v=2"/)
    assert.doesNotMatch(tabela(hu), /data-acao="trocar-simbolo"|data-acao="tirar-simbolo"/)
    assert.doesNotMatch(hu, /type="file"/)
    const n2 = u.chamadas.length
    u.p.escolherSimbolo(u.p.naOrdem[0])
    await u.p.tirarSimbolo(u.p.naOrdem[0])
    assert.equal(u.chamadas.length, n2, 'quem não é administrador nem chama o servidor')
    // O PlataformaSimbolo sozinho (como o título dos grupos em Cadastros › Contas): sem o endereço em mãos,
    // pega do cadastro; "mercadolivre" é o ML; sem imagem, o desenho.
    const so = async (props) => semComentario(await renderToString(Vue.createSSRApp({ render: () => Vue.h(SIMBOLO, props) }).component('AtendimentoIconePlataforma', DESENHO)))
    assert.match(await so({ plataforma: 'mercadolivre', tamanho: 16, decorativo: true }), /^<img[^>]*src="\/api\/plataformas\/ml\/simbolo\?v=2"[^>]*width="16"[^>]*aria-hidden="true"/)
    assert.match(await so({ plataforma: 'ML' }), /^<img[^>]* alt="ML"/, 'não decorativa: o nome no alt')
    assert.match(await so({ plataforma: 'Shein', tamanho: 16 }), /^<i data-desenho="shein" data-tamanho="16"/)
    assert.match(await so({ plataforma: 'ml', simbolo: '' }), /^<i data-desenho="ml"/, 'o endereço dado ("" = sem imagem) vale sobre o cadastro')
  }
  console.log('cadastros-contas-plataforma-m755-m756: ok')
})().catch((e) => { console.error(e); process.exit(1) })
