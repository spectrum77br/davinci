// Run from apps/web: node tests/cadastro-marketing-insumos-m789.cjs
// M-789 (Prévia 145, 11/12/2026): Cadastros › Marketing › Insumos e Tipos. As páginas DE VERDADE
// (setup + HTML de SSR) com o topo de Cadastros de verdade, a peça da M-550 e o Layout comum
// (LayoutColunasMenu) de verdade; o servidor é um dublê (só dados falsos, nenhuma rede). Trava:
//  - as abas: Marketing em A–Z (Insumos | Marcas | Marcas x redes sociais | Redes sociais | Tipos),
//    Insumos e Tipos só administrador; o clique em Marketing leva o administrador a Insumos e quem
//    não é administrador continua indo a Marcas;
//  - a bolinha: 'insumos' na subaba Insumos, que sobe para Marketing e Cadastros (RouteTabs com o
//    useState 'davinci.pendentes.insumos'); o AppSidebar busca /api/marketing-insumos/vencendo-count
//    só para administrador, a cada 15 s, zerando na troca de usuário; o menu lateral não ganha
//    bolinha (pontoDe não muda);
//  - Tipos: Layout | Excel | Atualizar | + Incluir e, à direita, "3 tipos · 0 selecionados"; Nome em
//    A–Z; incluir e renomear; a recusa do servidor na janela; a lixeira mostra antes a recusa do tipo
//    em uso ("2 insumos usam este tipo.") e exclui de vez o sem uso;
//  - Insumos: colunas Tipo (centro), Nome, Vencimento (dd/mm/aaaa, centro), Valor (1.234,56 à
//    direita; zero e negativo como estão), Obs (quebra linha); vazio "—"; A–Z pelo Nome, empate pelo
//    Vencimento; Layout com Filtrar só em Tipo e Nome; "N insumos · 0 selecionados"; Incluir/editar
//    (Tipo* do cadastro, Nome*, Vencimento, Valor, Obs até 2000); salvar pede a bolinha de novo;
//  - quem não é administrador: a página barra (middleware `admin`) e, com a tela aberta, + Incluir
//    desligado ("Só administrador") e a linha não abre;
//  - o visual: .tabela-padrao, nenhuma cor escrita direto.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { nav, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
// As fileiras de abas: '*' = marcada; '•' = com a bolinha.
const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
  [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((a) =>
    (/aba-ativa/.test(a[1]) ? '*' : '') + texto(a[2]) + (/tem pendência/.test(a[2]) ? '•' : '')))
const contagem = (h) => texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, '')
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const semComentario = (s) => s.replace(/<!--[\s\S]*?-->/g, '')

const lib = {}
const filtrosLib = {}
new Function('exports', 'require', transpile(ler('lib/importacaoFiltros.ts')))(filtrosLib, require)
const imobilizado = {}
new Function('exports', 'require', transpile(ler('lib/imobilizado.ts')))(imobilizado, require)
new Function('exports', 'require', transpile(ler('lib/marketingInsumos.ts')))(lib, (n) => (n === '~/lib/imobilizado' ? imobilizado : require(n)))

// A peça da M-550 e o Layout comum, de verdade.
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { setup: () => () => null } }
const requererComp = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote, 'reka-ui': reka, '~/lib/importacaoFiltros': filtrosLib })[n] ?? require(n)
const COMPONENTES = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'LayoutColunasMenu'].map((nome) => {
  const { descriptor: d } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(compileScript(d, { id: nome, inlineTemplate: true }).content))(requererComp, mod, mod.exports)
  return [nome, mod.exports.default]
}))

// O topo de Cadastros de verdade, com o useState por chave (a bolinha de cada pendência).
function registrarTopo(app, { user, rota, estado }) {
  const globais = {
    useAuthStore: () => ({ user }),
    useRoute: () => ({ path: rota }),
    useState: (chave) => { if (!estado[chave]) estado[chave] = Vue.ref(0); return estado[chave] },
  }
  const requerer = (n) => {
    if (n === 'vue') return Vue
    if (n === '~/lib/navGroups') return nav
    throw new Error(`import inesperado no topo: ${n}`)
  }
  for (const nome of ['CadastrosTopo', 'RouteTabs', 'CadastrosSubAbas']) {
    const { descriptor } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports, ...Object.values(globais))
    app.component(nome, mod.exports.default)
  }
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
}

function compilar(arq) {
  const { descriptor, errors } = parse(ler(arq), { filename: arq.split('/').pop() })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: arq })
  const template = compileTemplate({ source: descriptor.template.content, filename: arq, id: arq, compilerOptions: { bindingMetadata: script.bindings, comments: false } })
  assert.deepEqual(template.errors, [])
  return { tpl: descriptor.template.content, fonte: ler(arq), codigo: transpile(script.content), desenho: transpile(template.code) }
}

const ADMIN = { id: 'adm', role: 'admin', status: 'active' }
const TIPOS = () => [
  { id: 't-srv', nome: 'Servidor', insumos: 3 },
  { id: 't-dom', nome: 'Domínio', insumos: 2 },
  { id: 't-ia', nome: 'IA', insumos: 0 },
]
const INSUMOS = () => [
  { id: 'i-tuta', tipo_id: 't-srv', tipo: 'Servidor', nome: 'tuta', vencimento: '2026-12-04', valor: null, obs: null },
  { id: 'i-h2', tipo_id: 't-dom', tipo: 'Domínio', nome: 'hostinguer', vencimento: '2028-01-02', valor: '674.97', obs: 'a.com.br\nb.com.br' },
  { id: 'i-h1', tipo_id: 't-dom', tipo: 'Domínio', nome: 'hostinguer', vencimento: '2026-12-18', valor: null, obs: 'oukitel.com.br' },
  { id: 'i-ip', tipo_id: 't-srv', tipo: 'Servidor', nome: 'IP', vencimento: '2026-09-25', valor: '-14.10', obs: null },
  { id: 'i-mega', tipo_id: 't-srv', tipo: 'Servidor', nome: 'mega', vencimento: null, valor: '0', obs: null },
  { id: 'i-hig', tipo_id: 't-ia', tipo: 'IA', nome: 'higgsfield', vencimento: '2027-06-15', valor: '30714.39', obs: '3 planos' },
]

async function montar(arq, { admin = true, servidor, estado = {}, rota }) {
  const pag = compilar(arq)
  const chamadas = []
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [structuredClone(body)] : [])])
    return servidor(method, url, body)
  }
  const user = admin ? ADMIN : { id: 'u', role: 'user', status: 'active', permissions: { marcas: { view: true }, redes_sociais: { view: true } } }
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: () => {}, useIsAdmin: () => Vue.ref(admin),
    useState: (chave, ini) => { if (!estado[chave]) estado[chave] = Vue.ref(ini ? ini() : 0); return estado[chave] },
    document: { createElement: () => ({ click() {} }) }, URL: { createObjectURL: () => 'blob:0', revokeObjectURL() {} },
    Blob: class { constructor(partes) { this.partes = partes } },
  }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/composables/useOrdemColunas') return pecaDaOrdem()
    if (n === '~/lib/importacaoFiltros') return filtrosLib
    if (n === '~/lib/marketingInsumos') return lib
    if (n === '~/lib/date') return { isoToday: () => '2026-12-11' }
    if (n === 'reka-ui') return reka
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
    registrarTopo(app, { user, rota, estado })
    for (const [nome, c] of Object.entries(COMPONENTES)) app.component(nome, c)
    app.component('Button', { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { 'data-acao': attrs['data-acao'], disabled: attrs.disabled, type: attrs.type }, slots.default?.()) })
    return semComentario(await renderToString(app))
  }
  return { p, chamadas, html, pag, estado }
}

// ═══════════════════════════════════════════════ 1) as abas, a bolinha e o menu
{
  const mkt = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Marketing')
  assert.deepEqual(mkt.abas.map((t) => [t.label, t.to, t.resource ?? null, !!t.adminOnly, t.ponto ?? null]), [
    ['Insumos', '/cadastros/marketing-insumos', null, true, 'insumos'],
    ['Marcas x redes sociais', '/cadastros/redes-sociais', 'redes_sociais', false, null],
    // M-857 (13/12/2026): "Marcas" virou "Marcas x sites" (só o nome).
    ['Marcas x sites', '/cadastros/marcas', 'marcas', false, null],
    ['Redes sociais', '/cadastros/redes-sociais-cadastro', 'redes_sociais', false, null],
    ['Tipos', '/cadastros/marketing-tipos', null, true, null],
  ], 'Marketing em A–Z, Insumos e Tipos só administrador, a bolinha em Insumos')
  assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/marketing-insumos').label, 'Marketing')
  assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/marketing-tipos').label, 'Marketing')
  // O clique em Marketing: o administrador vai a Insumos; quem não é ia a Marcas (M-857: com o nome
  // "Marcas x sites", vai à Marcas x redes sociais, a primeira em A–Z das que vê).
  const grupoPara = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).find((g) => g.label === 'Marketing')
  assert.equal(grupoPara(ADMIN).to, '/cadastros/marketing-insumos')
  assert.equal(nav.destinoDoGrupo(mkt.abas, ADMIN), '/cadastros/marketing-insumos')
  const tudo = { view: true, edit: true, delete: true }
  const usuario = { role: 'user', status: 'active', permissions: { marcas: tudo, redes_sociais: tudo, cadastro_produtos: tudo, cadastro: tudo } }
  assert.equal(grupoPara(usuario).to, '/cadastros/redes-sociais')
  assert.deepEqual(nav.allowedTabs(mkt.abas, usuario).map((t) => t.label), ['Marcas x redes sociais', 'Marcas x sites', 'Redes sociais'], 'quem não é administrador não vê Insumos nem Tipos')
  // A bolinha sobe: Marketing (o grupo) e Cadastros (a primeira fileira).
  assert.deepEqual(nav.tabPontos(mkt), ['insumos'])
  assert.ok(nav.tabPontos(nav.TABS_CADASTROS.find((t) => t.label === 'Cadastros')).includes('insumos'))
  // As 3 peças da bolinha (como a 'contas').
  assert.match(ler('lib/navGroups.ts'), /ponto\?: 'tarefas' \| 'contas' \| 'insumos'/)
  const abas = ler('components/RouteTabs.vue')
  assert.match(abas, /insumos: useState<number>\('davinci\.pendentes\.insumos', \(\) => 0\)/, 'sem isto a fileira quebra (pendentes[p] vazio)')
  const menu = ler('components/AppSidebar.vue')
  assert.match(menu, /const pendingInsumosCount = useState<number>\('davinci\.pendentes\.insumos', \(\) => 0\)/)
  assert.match(menu, /async function fetchPendingInsumos\(\) \{\n  if \(!auth\.user \|\| !auth\.isAdmin\) return\n  try \{\n    const r = await api<\{ count: number \}>\('\/api\/marketing-insumos\/vencendo-count'\)\n    pendingInsumosCount\.value = r\.count \?\? 0/, 'só administrador')
  assert.match(menu, /pendingInsumosCount\.value = 0\n    if \(uid && import\.meta\.client\) \{/, 'zerada na troca de usuário')
  assert.match(menu, /pendingPoll = setInterval\(\(\) => \{\n        void fetchPendingTarefas\(\)\n        void fetchPendingContas\(\)\n        void fetchPendingInsumos\(\)\n      \}, 15_000\)/, 'no mesmo intervalo de 15 s')
  const pontoDe = menu.slice(menu.indexOf('function pontoDe('), menu.indexOf('function isActive('))
  assert.doesNotMatch(pontoDe, /nsumo/, 'o menu lateral não ganha bolinha')
  // As páginas: só administrador (o middleware `admin` leva ao 403), no caminho do pedido.
  for (const [arq, caminho] of [['pages/cadastro-marketing-insumos.vue', '/cadastros/marketing-insumos'], ['pages/cadastro-marketing-tipos.vue', '/cadastros/marketing-tipos']]) {
    const f = ler(arq)
    assert.ok(f.includes(`definePageMeta({\n  path: '${caminho}',\n  middleware: ['admin'],\n})`), arq)
    assert.doesNotMatch(f, /middleware: \['permission'\]|resource: 'redes_sociais'/, arq)
  }
  // O servidor: os dois prefixos próprios, só administrador; o Histórico com os nomes das telas.
  const rotas = ler('../api/app/routers/marketing_insumos.py')
  assert.ok(rotas.includes('APIRouter(prefix="/api/marketing-tipos"') && rotas.includes('APIRouter(prefix="/api/marketing-insumos"'))
  assert.ok(rotas.includes('Admin = Annotated[User, Depends(require_admin)]'))
  assert.doesNotMatch(rotas, /require_permission/)
  const principal = ler('../api/app/main.py')
  assert.ok(principal.includes('app.include_router(marketing_insumos_router.router_tipos)') && principal.includes('app.include_router(marketing_insumos_router.router_insumos)'))
  const nomes = ler('../api/app/historico/nomes.py')
  assert.ok(nomes.includes('    "/cadastros/marketing-insumos": "Cadastros › Marketing › Insumos",'))
  assert.ok(nomes.includes('    "/cadastros/marketing-tipos": "Cadastros › Marketing › Tipos",'))
}

// ═══════════════════════════════════════════════ 2) a lib
{
  assert.equal(lib.valorBr('1234.5'), '1.234,50')
  assert.equal(lib.valorBr('0'), '0,00')
  assert.equal(lib.valorBr('-14.10'), '-14,10')
  assert.equal(lib.valorBr(null), '')
  assert.equal(lib.dataBr('2026-12-18'), '18/12/2026')
  assert.deepEqual(lib.valorDigitado(''), { valor: null })
  assert.deepEqual(lib.valorDigitado('1.234,56'), { valor: '1234.56' })
  assert.deepEqual(lib.valorDigitado('-14,10'), { valor: '-14.10' })
  assert.equal(Number(lib.valorDigitado('0').valor), 0, 'zero vale')
  assert.ok('erro' in lib.valorDigitado('abc'))
  assert.ok('erro' in lib.valorDigitado('1234567890123,00'), 'acima de numeric(14,2)')
  const f = { tipo_id: 't-ia', nome: '  canva ', vencimento: '', valor: '', obs: '  linha 1\nlinha 2  ' }
  assert.deepEqual(lib.corpoDo(f), { corpo: { tipo_id: 't-ia', nome: 'canva', vencimento: null, valor: null, obs: 'linha 1\nlinha 2' } })
  assert.deepEqual(lib.corpoDo({ ...f, tipo_id: '' }), { erro: 'Escolha o Tipo.' })
  assert.deepEqual(lib.corpoDo({ ...f, nome: ' ' }), { erro: 'Digite o nome.' })
  assert.deepEqual(lib.corpoDo({ ...f, obs: 'x'.repeat(2001) }), { erro: 'A Obs vai até 2.000 caracteres.' })
  const antes = lib.formularioDe(INSUMOS()[1])
  assert.deepEqual(antes, { tipo_id: 't-dom', nome: 'hostinguer', vencimento: '2028-01-02', valor: '674,97', obs: 'a.com.br\nb.com.br' })
  const depois = { ...antes, valor: '700', vencimento: '' }
  assert.deepEqual(lib.mudancas(antes, depois, lib.corpoDo(depois).corpo), { vencimento: null, valor: '700.00' })
  assert.deepEqual(lib.ordenarInsumos(INSUMOS()).map((i) => [i.nome, i.vencimento]), [
    ['higgsfield', '2027-06-15'], ['hostinguer', '2026-12-18'], ['hostinguer', '2028-01-02'], ['IP', '2026-09-25'], ['mega', null], ['tuta', '2026-12-04'],
  ], 'A–Z pelo nome (sem diferenciar maiúscula), empate pelo vencimento')
  assert.deepEqual(lib.ordenarInsumos([{ nome: 'a', vencimento: null }, { nome: 'a', vencimento: '2027-01-01' }]).map((i) => i.vencimento), ['2027-01-01', null], 'sem vencimento por último')
  const csv = lib.csvInsumos(lib.ordenarInsumos(INSUMOS()).slice(1, 3))
  assert.equal(csv, '"Tipo","Nome","Vencimento","Valor","Obs"\n"Domínio","hostinguer","18/12/2026","","oukitel.com.br"\n"Domínio","hostinguer","02/01/2028","674,97","a.com.br\nb.com.br"')
  assert.equal(lib.csvTipos([{ nome: 'IA' }, { nome: 'Do "x"' }]), '"Nome"\n"IA"\n"Do ""x"""')
}

;(async () => {
  // ═══════════════════════════════════════════════ 3) Tipos
  const servidorTipos = (estado) => (method, url, body) => {
    if (estado.recusar) throw estado.recusar
    if (method === 'GET' && url === '/api/marketing-tipos') return structuredClone(estado.tipos)
    if (method === 'POST' && url === '/api/marketing-tipos') {
      if (estado.tipos.some((t) => t.nome.toLowerCase() === body.nome.toLowerCase())) throw recusa(409, { code: 'tipo_ja_existe', mensagem: `Já existe o tipo “${body.nome}”.` })
      const t = { id: `t-${estado.tipos.length}`, nome: body.nome, insumos: 0 }
      estado.tipos.push(t)
      return structuredClone(t)
    }
    const m = /^\/api\/marketing-tipos\/(t-[a-z0-9]+)$/.exec(url)
    if (method === 'PATCH' && m) {
      const t = estado.tipos.find((x) => x.id === m[1])
      t.nome = body.nome
      return structuredClone(t)
    }
    if (method === 'POST' && url === '/api/marketing-tipos/excluir-varios') {
      const usado = (id) => estado.tipos.find((t) => t.id === id).insumos
      const frase = (n) => (n === 1 ? '1 insumo usa este tipo.' : `${n} insumos usam este tipo.`)
      const recusados = body.ids.filter(usado).map((id) => ({ id, nome: estado.tipos.find((t) => t.id === id).nome, motivo: frase(usado(id)) }))
      const livres = body.ids.filter((id) => !usado(id))
      if (body.so_conferir) return { detalhes: Object.fromEntries(livres.map((id) => [id, 'sem uso'])), recusados }
      estado.tipos = estado.tipos.filter((t) => !livres.includes(t.id))
      return { excluidos: livres, recusados, notas: [] }
    }
    throw new Error(`api falsa não conhece ${method} ${url}`)
  }
  const nomesTipos = (h) => [...tabela(h).matchAll(/data-celula="nome"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1]))
  {
    const dados = { tipos: TIPOS() }
    const t = await montar('pages/cadastro-marketing-tipos.vue', { servidor: servidorTipos(dados), rota: '/cadastros/marketing-tipos' })
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/marketing-tipos']])
    const f = fileiras(h)
    assert.equal(f.length, 3, 'três fileiras')
    assert.ok(f[1].includes('*Marketing'), f[1].join())
    assert.deepEqual(f[2], ['Insumos', 'Marcas x redes sociais', 'Marcas x sites', 'Redes sociais', '*Tipos'])
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.deepEqual([...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]).filter((a) => !/^nome-/.test(a)),
      ['layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.equal(contagem(h), '3 tipos · 0 selecionados')
    assert.deepEqual([...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1])), ['', 'Nome'])
    assert.deepEqual(nomesTipos(h), ['Domínio', 'IA', 'Servidor'], 'A–Z')
    assert.match(h, /<table class="tabela-padrao w-full border-collapse">/)
    assert.doesNotMatch(semComentario(t.pag.tpl), /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white/, 'cores só pelo tema')

    // + Incluir: grava e entra em A–Z.
    t.p.abrirCadastro()
    h = await t.html()
    assert.match(h, /data-janela="cadastro"[\s\S]*Incluir tipo[\s\S]*Nome \*[\s\S]*maxlength="60"/)
    t.p.cadNome = ' Banco de imagens '
    await t.p.salvarCadastro()
    h = await t.html()
    assert.deepEqual(t.chamadas.slice(1), [['POST', '/api/marketing-tipos', { nome: 'Banco de imagens' }], ['GET', '/api/marketing-tipos']])
    assert.doesNotMatch(h, /data-janela="cadastro"/)
    assert.deepEqual(nomesTipos(h), ['Banco de imagens', 'Domínio', 'IA', 'Servidor'])
    assert.equal(contagem(h), '4 tipos · 0 selecionados')
    // Repetido: a frase do servidor na janela, que fica aberta.
    t.p.abrirCadastro()
    t.p.cadNome = 'ia'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.match(h, /data-aviso="erro"[^>]*>[\s\S]*Já existe o tipo “ia”\./)
    // Vazio: nem chama o servidor.
    const n = t.chamadas.length
    t.p.cadNome = '  '
    await t.p.salvarCadastro()
    assert.equal(t.chamadas.length, n)
    assert.equal(t.p.cadErro, 'Digite o nome do tipo.')
    // Renomear (clicar na linha): PATCH só com o nome; a janela diz quantos insumos usam.
    t.p.abrirCadastro(t.p.visiveis.find((x) => x.nome === 'Servidor'))
    h = await t.html()
    assert.match(texto(h), /Editar tipo .* 3 insumos usam este tipo: o nome novo aparece neles\./)
    t.p.cadNome = 'Servidores'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['PATCH', '/api/marketing-tipos/t-srv', { nome: 'Servidores' }])
  }
  {
    // A lixeira: a janela mostra antes a recusa do tipo em uso; exclui de vez o sem uso.
    const dados = { tipos: TIPOS() }
    const t = await montar('pages/cadastro-marketing-tipos.vue', { servidor: servidorTipos(dados), rota: '/cadastros/marketing-tipos' })
    const dom = t.p.visiveis.find((x) => x.nome === 'Domínio')
    const ia = t.p.visiveis.find((x) => x.nome === 'IA')
    t.p.selecao.alternar(dom)
    t.p.selecao.alternar(ia)
    assert.equal(contagem(await t.html()), '3 tipos · 2 selecionados')
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await assentar()
    const [metodo, url, corpo] = t.chamadas.at(-1)
    assert.deepEqual([metodo, url, corpo.so_conferir], ['POST', '/api/marketing-tipos/excluir-varios', true], 'a janela pergunta antes (só conferir)')
    assert.equal(t.p.selecao.frase, 'Excluir os 2 tipos marcados?')
    assert.equal(t.p.selecao.detalheTexto(dom), '2 insumos usam este tipo.', 'a recusa aparece na janela, antes')
    assert.equal(t.p.selecao.detalheTexto(ia), 'sem uso')
    assert.match(t.pag.tpl, /data-aviso="de-vez"[\s\S]*?Excluir apaga o tipo de vez\. Tipo usado por algum insumo não sai/)
    await t.p.selecao.confirmar()
    await assentar()
    const h = await t.html()
    assert.match(t.p.selecao.textoResultado, /^1 excluído; 1 recusado:/)
    assert.match(texto(h), /Domínio[^]*2 insumos usam este tipo\./, 'a recusa com o motivo')
    assert.deepEqual(nomesTipos(h), ['Domínio', 'Servidor'], 'o sem uso saiu de vez')
    assert.ok(!t.chamadas.some(([m]) => m === 'DELETE'))
  }
  {
    // Quem deixa de ser administrador com a tela aberta: + Incluir desligado e a linha não abre.
    const t = await montar('pages/cadastro-marketing-tipos.vue', { admin: false, servidor: servidorTipos({ tipos: TIPOS() }), rota: '/cadastros/marketing-tipos' })
    const h = await t.html()
    assert.match(h, /<button[^>]*disabled[^>]*title="Só administrador"[^>]*data-acao="incluir"/)
    assert.doesNotMatch(tabela(h), /cursor-pointer/)
    t.p.abrirCadastro(t.p.visiveis[0])
    assert.doesNotMatch(await t.html(), /data-janela="cadastro"/)
    const e = await montar('pages/cadastro-marketing-tipos.vue', { servidor: servidorTipos({ tipos: [], recusar: recusa(403, { code: 'admin_only' }) }), rota: '/cadastros/marketing-tipos' })
    assert.match(await e.html(), /role="alert"[^>]*>[\s\S]*Só administrador\./)
  }

  // ═══════════════════════════════════════════════ 4) Insumos
  const servidorInsumos = (dados) => (method, url, body) => {
    if (method === 'GET' && url === '/api/marketing-insumos') return structuredClone(dados.insumos)
    if (method === 'GET' && url === '/api/marketing-tipos') {
      if (dados.tiposFalham) throw recusa(500, 'Internal Server Error')
      return structuredClone(dados.tipos)
    }
    if (method === 'GET' && url === '/api/marketing-insumos/vencendo-count') return { count: dados.vencendo }
    if (dados.recusar) throw dados.recusar
    if (method === 'POST' && url === '/api/marketing-insumos') {
      const tipo = dados.tipos.find((t) => t.id === body.tipo_id)
      const i = { id: `i-${dados.insumos.length}`, ...body, tipo: tipo.nome }
      dados.insumos.push(i)
      return structuredClone(i)
    }
    const m = /^\/api\/marketing-insumos\/(i-[a-z0-9]+)$/.exec(url)
    if (method === 'PATCH' && m) {
      const i = dados.insumos.find((x) => x.id === m[1])
      Object.assign(i, body)
      if (body.tipo_id) i.tipo = dados.tipos.find((t) => t.id === body.tipo_id).nome
      return structuredClone(i)
    }
    if (method === 'POST' && url === '/api/marketing-insumos/excluir-varios') {
      dados.insumos = dados.insumos.filter((i) => !body.ids.includes(i.id))
      return { excluidos: body.ids, recusados: [], notas: [] }
    }
    throw new Error(`api falsa não conhece ${method} ${url}`)
  }
  const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
  const linhas = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((m) =>
    [...m[0].matchAll(/<td\b[^>]*data-coluna="(?!selecao)[^"]*"[^>]*>([\s\S]*?)<\/td>/g)].map((c) => texto(c[1])))
  {
    const dados = { insumos: INSUMOS(), tipos: TIPOS(), vencendo: 2 }
    const estado = {}
    const t = await montar('pages/cadastro-marketing-insumos.vue', { servidor: servidorInsumos(dados), estado, rota: '/cadastros/marketing-insumos' })
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/marketing-insumos']])
    const f = fileiras(h)
    assert.equal(f.length, 3)
    assert.deepEqual(f[2], ['*Insumos', 'Marcas x redes sociais', 'Marcas x sites', 'Redes sociais', 'Tipos'])
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.deepEqual([...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]).filter((a) => !/^layout-/.test(a)),
      ['layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'], 'Layout | Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira')
    assert.equal(contagem(h), '6 insumos · 0 selecionados')
    assert.deepEqual(titulos(h), ['', 'Tipo', 'Nome', 'Vencimento', 'Valor', 'Obs'])
    assert.deepEqual(linhas(h), [
      ['IA', 'higgsfield', '15/06/2027', '30.714,39', '3 planos'],
      ['Domínio', 'hostinguer', '18/12/2026', '—', 'oukitel.com.br'],
      ['Domínio', 'hostinguer', '02/01/2028', '674,97', 'a.com.br b.com.br'],
      ['Servidor', 'IP', '25/09/2026', '-14,10', '—'],
      ['Servidor', 'mega', '—', '0,00', '—'],
      ['Servidor', 'tuta', '04/12/2026', '—', '—'],
    ], 'A–Z pelo Nome, empate pelo Vencimento; vazio "—"; zero e negativo como estão')
    // O alinhamento e a Obs que quebra linha (as quebras da Obs ficam).
    const tr = tabela(h).split('<tbody>')[1].match(/<tr\b[\s\S]*?<\/tr>/g)[2]
    assert.match(tr, /<td class="px-2 py-1 text-center whitespace-nowrap" data-coluna="tipo">/)
    assert.match(tr, /<td class="px-2 py-1 text-center whitespace-nowrap" data-coluna="vencimento">/)
    assert.match(tr, /<td class="px-2 py-1 text-right whitespace-nowrap" data-coluna="valor">/)
    assert.match(tr, /<td class="px-2 py-1 text-left whitespace-pre-line break-words min-w-\[12rem\]" data-coluna="obs">a\.com\.br\nb\.com\.br<\/td>/)
    assert.match(h, /<table class="tabela-padrao w-full min-w-\[760px\] border-collapse" data-tabela-insumos>/)
    assert.doesNotMatch(semComentario(t.pag.tpl), /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white/, 'cores só pelo tema')

    // Layout: o Filtrar só em Tipo e Nome; filtrar por Tipo esconde as linhas.
    assert.deepEqual(Object.entries(t.p.opcoes).filter(([, o]) => o.length).map(([k]) => k), ['tipo', 'nome'])
    assert.deepEqual(t.p.opcoes.tipo.map((o) => o.rotulo), ['Domínio', 'IA', 'Servidor'])
    t.p.filtrar('tipo', ['Servidor'])
    h = await t.html()
    assert.deepEqual(linhas(h).map((l) => l[1]), ['higgsfield', 'hostinguer', 'hostinguer'])
    assert.equal(contagem(h), '3 insumos · 0 selecionados')
    assert.equal(t.p.algumFiltro, true)
    t.p.filtrar('tipo', [])
    t.p.filtrar('nome', ['higgsfield', 'IP', 'mega', 'tuta'])
    assert.deepEqual(linhas(await t.html()).map((l) => l[1]), ['hostinguer', 'hostinguer'])
    t.p.filtrar('nome', [])

    // Incluir: o menu do Tipo vem do cadastro (A–Z); sem Tipo, a frase; o POST com o corpo limpo.
    t.p.abrir(null)
    await assentar()
    assert.deepEqual(t.chamadas.at(-1), ['GET', '/api/marketing-tipos'])
    h = await t.html()
    const janela = h.slice(h.indexOf('>', h.indexOf('data-janela="insumo"')) + 1)
    assert.match(texto(janela), /^Incluir insumo Tipo \* — Domínio IA Servidor Nome \* Vencimento Valor Obs O Valor pode ficar vazio, ser zero ou negativo\./)
    assert.match(janela, /<textarea[^>]*maxlength="2000"/)
    Object.assign(t.p.form, { nome: 'canva', valor: '-1.234,50', obs: ' plano anual \n 2 contas ' })
    await t.p.salvar()
    assert.equal(t.p.erroJanela, 'Escolha o Tipo.')
    t.p.form.tipo_id = 't-ia'
    await t.p.salvar()
    const post = t.chamadas.find(([m, u]) => m === 'POST' && u === '/api/marketing-insumos')
    assert.deepEqual(post[2], { tipo_id: 't-ia', nome: 'canva', vencimento: null, valor: '-1234.50', obs: 'plano anual \n 2 contas' })
    assert.equal(t.p.janela, false)
    await assentar()
    assert.deepEqual(t.chamadas.slice(-2).map(([m, u]) => `${m} ${u}`), ['GET /api/marketing-insumos', 'GET /api/marketing-insumos/vencendo-count'], 'depois de salvar: a lista e a bolinha de novo')
    assert.equal(estado['davinci.pendentes.insumos'].value, 2)
    // Editar (clicar na linha): o PATCH só com o que mudou.
    const tuta = t.p.visiveis.find((i) => i.nome === 'tuta')
    t.p.abrir(tuta)
    assert.deepEqual(t.p.form, { tipo_id: 't-srv', nome: 'tuta', vencimento: '2026-12-04', valor: '', obs: '' })
    t.p.form.vencimento = '2027-12-04'
    t.p.form.valor = '0'
    await t.p.salvar()
    assert.deepEqual(t.chamadas.find(([m]) => m === 'PATCH'), ['PATCH', '/api/marketing-insumos/i-tuta', { vencimento: '2027-12-04', valor: '0.00' }])
    // Valor errado: a frase, nada sai.
    t.p.abrir(tuta)
    t.p.form.valor = '12,345'
    const antes = t.chamadas.length
    await t.p.salvar()
    assert.equal(t.chamadas.length, antes)
    assert.equal(t.p.erroJanela, 'Use no máximo duas casas decimais.')
    // A recusa do servidor na janela, que fica aberta.
    dados.recusar = recusa(422, { code: 'tipo_nao_encontrado', mensagem: 'Escolha um Tipo do cadastro.' })
    t.p.form.valor = ''
    t.p.form.nome = 'tuta 2'
    await t.p.salvar()
    h = await t.html()
    assert.match(h, /data-janela="insumo"[\s\S]*data-aviso="erro"[^>]*>[\s\S]*Escolha um Tipo do cadastro\./)
    dados.recusar = null
    t.p.fechar()
    // A lista de Tipos não carregou: o motivo na janela (e não só o "Escolha o Tipo." no Salvar).
    dados.tiposFalham = true
    t.p.abrir(null)
    await assentar()
    assert.match(await t.html(), /data-janela="insumo"[\s\S]*data-aviso="erro"[^>]*>[\s\S]*Não carregou os Tipos: Internal Server Error/)
    dados.tiposFalham = false
    t.p.fechar()

    // A lixeira: exclui de vez os marcados e pede a bolinha de novo.
    t.p.selecao.alternar(t.p.visiveis.find((i) => i.nome === 'IP'))
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await t.p.selecao.confirmar()
    await assentar()
    const lote = t.chamadas.find(([m, u]) => m === 'POST' && u === '/api/marketing-insumos/excluir-varios')
    assert.deepEqual(lote[2].ids, ['i-ip'])
    assert.equal(t.chamadas.at(-1)[1], '/api/marketing-insumos/vencendo-count')
    assert.ok(!linhas(await t.html()).some((l) => l[1] === 'IP'))
  }
  {
    // A bolinha: com um insumo vencendo, ela aparece em Insumos, Marketing e Cadastros.
    const estado = { 'davinci.pendentes.insumos': Vue.ref(1) }
    const t = await montar('pages/cadastro-marketing-tipos.vue', { servidor: servidorTipos({ tipos: TIPOS() }), estado, rota: '/cadastros/marketing-tipos' })
    let f = fileiras(await t.html())
    assert.ok(f[0].includes('*Cadastros•'), f[0].join())
    assert.ok(f[1].includes('*Marketing•'), f[1].join())
    assert.deepEqual(f[2], ['Insumos•', 'Marcas x redes sociais', 'Marcas x sites', 'Redes sociais', '*Tipos'])
    assert.equal(f[1].filter((x) => x.endsWith('•')).length, 1, 'só Marketing na fileira dos grupos')
    // E some quando ele sai.
    estado['davinci.pendentes.insumos'].value = 0
    f = fileiras(await t.html())
    assert.ok(!f.flat().some((x) => x.endsWith('•')), f.flat().join())
  }
  {
    // Quem deixa de ser administrador com a tela aberta: + Incluir desligado e a linha não abre.
    const t = await montar('pages/cadastro-marketing-insumos.vue', { admin: false, servidor: servidorInsumos({ insumos: INSUMOS(), tipos: TIPOS(), vencendo: 0 }), rota: '/cadastros/marketing-insumos' })
    const h = await t.html()
    assert.match(h, /<button[^>]*disabled[^>]*title="Só administrador"[^>]*data-acao="incluir"/)
    assert.doesNotMatch(tabela(h), /cursor-pointer/)
    t.p.abrir(t.p.visiveis[0])
    assert.equal(t.p.janela, false)
    // Vazio.
    const v = await montar('pages/cadastro-marketing-insumos.vue', { servidor: servidorInsumos({ insumos: [], tipos: TIPOS(), vencendo: 0 }), rota: '/cadastros/marketing-insumos' })
    const hv = await v.html()
    assert.match(texto(hv), /Nenhum insumo\./)
    assert.equal(contagem(hv), '0 insumos · 0 selecionados')
  }

  console.log('cadastro-marketing-insumos-m789: ok')
})().catch((e) => { console.error(e); process.exit(1) })
