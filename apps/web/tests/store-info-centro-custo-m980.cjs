// Run from apps/web: node tests/store-info-centro-custo-m980.cjs
// M-980 (Prévia 173, Parte A2; Eduardo 16/12/2026: "troque a coluna tipo em contas por centro de custo"). Em Cadastros ›
// Contas › Contas a coluna "Tipo" vira "Centro de custo" (a chave `departments` é a mesma), com os nomes de Cadastros ›
// Centro de custo lidos de GET /api/pricing/store-info-centros (M-979). A página de verdade (setup + HTML de SSR) com o topo
// de Cadastros de verdade e a API falsa; só dados FALSOS, nenhuma rede. Trava:
//  - o cabeçalho, o Layout e o Filtrar com "Centro de custo"; a página lê a lista junto com as outras;
//  - a célula: texto simples com os nomes na ordem da lista ("Celular, Eletro"), sem etiquetas e sem "Cel"; o que não
//    está na lista (Catálogo, Shein) no fim, com o nome de sempre; vazio = "—"; title "Escolher o centro de custo" (só
//    para quem edita); a célula aberta com a borda na cor do tema (ring-primary);
//  - o menu: as opções são a lista (o centro novo aparece sozinho), mais "Catálogo (antigo)" só para desmarcar; marcar
//    grava o slug, como antes;
//  - sem a lista (erro ou resposta estranha): Celular, Eletro e Mala;
//  - o Faturador por tipo com o nome do centro ("Celular:") e só para Celular, Eletro, Mala e os antigos (o robô da nota
//    só conhece esses): o centro novo não ganha faturador próprio;
//  - o cartão do celular: os nomes, "Sem centro de custo" e aria-label "Centros de custo da conta";
//  - os erros com "centro de custo da conta";
//  - a janela da Restrição (M-676) não muda: a lista fixa Celular, Eletro e Mala.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, pecaDaOrdem, plataformasDeVerdade } = require('./topo-cadastros.cjs')

const REL = 'pages/store-info.vue'
const FONTE = ler(REL)
const { descriptor, errors } = parse(FONTE, { filename: REL })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'store-m980' })
const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'store-m980', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])

// ═══════════════════════════════════════════════ dados falsos
const conta = (id, platform, departments, extra = {}) => ({
  id, platform, account_name: id, user_id: null, departments, has_password: false, has_pricing: true, has_integration: false,
  integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id: null,
  nf_impressao_id: null, nf_impressao_extra_ids: [], etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null,
  uf_restrictions: [], excecoes: [], restricao_centros: null, commercial_team: 1, flex_tag: null, cpf_name: null, server: null, cnpj: null,
  email: null, phone: null, shipping_address: null, return_address: null, observation: null, bling_store_id: null, upseseller: null,
  archived_at: null, ...extra,
})
// Como a foto A1 do Harry: a Amazon com Celular e Eletro, contas sem centro, e as antigas com Catálogo e Shein.
const CONTAS = [
  conta('amazon-a', 'amazon', ['eletro', 'celular'], { nf_faturador_por_tipo: { celular: 'f1', eletro: 'f2' } }),
  conta('ml-sem', 'mercadolivre', [], { has_pricing: false }),
  conta('ml-tudo', 'mercadolivre', ['shein', 'catalogo', 'brinquedos', 'mala']),
  conta('sh-nova', 'shopee', ['brinquedos', 'celular'], { nf_faturador_por_tipo: { celular: 'f1' } }),
]
// A lista da M-979: Celular, Eletro, Mala e o centro novo (marcado em Vendas) de A a Z.
const LISTA = [
  { slug: 'celular', nome: 'Celular' }, { slug: 'eletro', nome: 'Eletro' }, { slug: 'mala', nome: 'Mala' },
  { slug: 'brinquedos', nome: 'Brinquedos' },
]

// ═══════════════════════════════════════════════ a página de verdade
const libs = {}
function lib(nome) {
  if (!libs[nome]) new Function('exports', 'require', transpile(ler(`${nome.replace('~/', '')}.ts`)))(libs[nome] = {}, require)
  return libs[nome]
}
const tick = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)) }

// centros: a lista que a API manda; 'falha' = a rota dá erro; outro valor = a resposta como vier.
async function mount({ admin = true, centros = LISTA, contas = CONTAS, falhaDoTipo } = {}) {
  const banco = structuredClone(contas)
  const calls = [], montados = []
  const localStorage = { getItem: () => null, setItem() {}, removeItem() {} }
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', status: 'active', permissions: { lojas_info: { view: true } }, colunas: {} } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (f) => montados.push(f), onBeforeUnmount: () => {}, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth, useCan: () => Vue.computed(() => true),
    useApi: () => ({ api: async (url, options = {}) => {
      calls.push([options.method ?? 'GET', url, options.body])
      if (url === '/api/pricing/store-info-centros') {
        if (centros === 'falha') throw Object.assign(new Error('falhou'), { data: { detail: { code: 'erro' } } })
        return structuredClone(centros)
      }
      if (url.includes('/department')) {
        if (falhaDoTipo) throw falhaDoTipo
        const c = banco.find((x) => url.includes(`/${x.id}/`))
        if (options.method === 'POST') c.departments.push(options.body.department)
        else c.departments = c.departments.filter((d) => !url.endsWith(`/${d}`))
        return structuredClone(c)
      }
      if (url.startsWith('/api/pricing/store-info')) return structuredClone(banco)
      if (url === '/api/nf-cadastro/faturadores') return [{ id: 'f1', nome: 'Faturador Um' }, { id: 'f2', nome: 'Faturador Dois' }]
      return []
    } }),
    confirm: () => true, navigator: { clipboard: { writeText: async () => {} } },
    document: { addEventListener() {}, removeEventListener() {}, getElementById: () => null },
    window: { innerWidth: 1280, innerHeight: 800, addEventListener() {}, removeEventListener() {} },
    setTimeout: () => 1, localStorage,
  }
  const requireMock = (name) => {
    if (name === 'vue') return { ...Vue, withAsyncContext: (fn) => [fn(), () => {}] }
    if (name === '~/lib/menuCelula') return { vMenuCelula: {} }
    if (name === '~/composables/useOrdemColunas') return pecaDaOrdem({ onMounted: globals.onMounted, localStorage })
    if (name === '~/composables/useSelecaoLote') return lib(name)
    if (name.startsWith('~/lib/')) return lib(name)
    if (name === 'lucide-vue-next') return new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': icone }) }) })
    if (name === 'reka-ui') return new Proxy({}, { get: (_, nome) => ({ inheritAttrs: false, setup: (_p, { slots }) => () => Vue.h(nome.replace(/[A-Z]/g, (l, i) => (i ? '-' : '') + l.toLowerCase()), slots.default?.()) }) })
    if (name === '~/composables/usePlataformas') return plataformasDeVerdade()
    return require(name)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, mod, mod.exports, ...Object.values(globals))
  const raw = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  for (const f of montados) await f()
  await tick()
  const s = Vue.proxyRefs(raw)
  async function html() {
    const t = { exports: {} }
    new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => raw, render: t.exports.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user: auth.user, rota: '/store-info' })
    app.component('Button', { setup: (_p, { slots }) => () => Vue.h('button', slots.default?.()) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { s, html, calls, banco }
}

// ═══════════════════════════════════════════════ leitura do HTML
const limpa = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const cabecalho = (h) => [...h.match(/<thead[\s\S]*?<\/thead>/)[0].matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1].trim())
const linhaDe = (h, id) => h.match(new RegExp(`<tr id="store-row-${id}"[\\s\\S]*?</tr>`))[0]
const tdCentro = (h, id) => linhaDe(h, id).match(/<td[^>]*data-centro-celula[^>]*>[\s\S]*?<\/td>/)[0]
const abertura = (td) => td.match(/^<td[^>]*>/)[0]
// O texto da célula, sem o menu (que fica dentro dela quando aberto).
const textoDaCelula = (td) => limpa(td.replace(/<div[^>]*class="fixed[\s\S]*$/, ''))
const opcoesDoMenu = (td) => [...td.matchAll(/<label[^>]*>\s*<input[^>]*>\s*<span>([^<]*)<\/span>/g)].map((m) => m[1])
const cartao = (h, id) => h.match(new RegExp(`<article[^>]*data-cartao="${id}"[\\s\\S]*?</article>`))[0]
const rotulos = (s, chave) => s.opcoes[chave].map((o) => o.rotulo)

;(async () => {
  // ─────────────── 0) o código: saíram as etiquetas e a lista fixa; o nome da coluna é o mesmo do servidor
  {
    assert.match(FONTE, /\{ chave: 'departments', rotulo: 'Centro de custo', th: 'min-w-\[110px\] text-center' \}/)
    assert.doesNotMatch(FONTE, /DEPT_BADGE|TIPO_OPTIONS|tiposEmOrdem|Vincular departamentos|'Tipo de conta inválido\.'|Sem tipo<|aria-label="Tipos da conta"/)
    const servidor = ler('../api/app/services/acesso_colunas.py')
    assert.match(servidor, /^        Coluna\("departments", "Centro de custo"\),$/m, 'a janela do grupo com o mesmo nome (M-979)')
    // fatTipos não muda (o robô da nota só conhece Celular, Eletro, Mala e os antigos).
    assert.match(FONTE, /const DEPT_ORDER = \[\.\.\.ORDEM_CATEGORIAS, 'catalogo', 'shein'\]/)
    assert.match(FONTE, /function fatTipos\(row: StoreInfo\): string\[\] \{\n  return DEPT_ORDER\.filter\(\(d\) => row\.departments\.includes\(d\)\)\n\}/)
  }

  // ─────────────── 1) a página lê a lista; cabeçalho, Layout e Filtrar com "Centro de custo"
  {
    const { s, html, calls } = await mount()
    assert.ok(calls.some(([m, u]) => m === 'GET' && u === '/api/pricing/store-info-centros'), 'lê a lista da M-979')
    assert.deepEqual(s.centros, LISTA)
    const h = await html()
    const titulos = cabecalho(h)
    assert.ok(titulos.includes('Centro de custo') && !titulos.includes('Tipo'), 'o cabeçalho')
    assert.match(h, /data-layout-item="departments"[\s\S]*?<span class="truncate">Centro de custo<\/span>/, 'o Layout')

    // A célula: os nomes em texto simples, na ordem da lista; o que não está na lista no fim; vazio = "—".
    assert.equal(textoDaCelula(tdCentro(h, 'amazon-a')), 'Celular, Eletro', 'Amazon atlas da foto A1')
    assert.equal(textoDaCelula(tdCentro(h, 'ml-sem')), '—')
    assert.equal(textoDaCelula(tdCentro(h, 'ml-tudo')), 'Mala, Brinquedos, Catálogo, Shein')
    assert.equal(textoDaCelula(tdCentro(h, 'sh-nova')), 'Celular, Brinquedos', 'o centro novo pelo nome do cadastro')
    assert.match(tdCentro(h, 'ml-sem'), /<span class="text-muted-foreground cursor-pointer">—<\/span>/, 'o traço cinza')
    assert.match(tdCentro(h, 'amazon-a'), /<span class="cursor-pointer">Celular, Eletro<\/span>/, 'um texto só, sem etiquetas')
    assert.doesNotMatch(h, />\s*Cel\s*</, 'saiu o "Cel"')
    assert.doesNotMatch(tdCentro(h, 'amazon-a'), /rounded border|text-\[10px\]/, 'sem etiqueta')
    assert.match(abertura(tdCentro(h, 'amazon-a')), /title="Escolher o centro de custo"/)
    assert.match(abertura(tdCentro(h, 'amazon-a')), /class="px-2 py-1\.5 relative text-center"/, 'como as outras células de texto')

    // O Filtrar com os mesmos nomes (A–Z, "(em branco)" no fim).
    assert.equal(s.textoCelula(s.items[0], 'departments'), 'Celular, Eletro')
    assert.deepEqual(rotulos(s, 'departments'), ['Celular, Brinquedos', 'Celular, Eletro', 'Mala, Brinquedos, Catálogo, Shein', '(em branco)'])
    assert.equal(s.COLUNAS.find((c) => c.chave === 'departments').rotulo, 'Centro de custo')
  }

  // ─────────────── 2) o menu: a lista do cadastro (o centro novo sozinho) + "Catálogo (antigo)" só para desmarcar
  {
    const { s, html, calls, banco } = await mount()
    s.openTipoPopover('amazon-a')
    let h = await html()
    let td = tdCentro(h, 'amazon-a')
    assert.deepEqual(opcoesDoMenu(td), ['Celular', 'Eletro', 'Mala', 'Brinquedos'])
    assert.match(abertura(td), /ring-2 ring-primary ring-inset bg-background/, 'a borda na cor do tema')
    assert.doesNotMatch(abertura(td), /ring-blue-500/)
    assert.equal((td.match(/<input type="checkbox" class="accent-primary" checked/g) || []).length, 2, 'Celular e Eletro marcados')
    s.openTipoPopover('ml-tudo')
    h = await html()
    assert.deepEqual(opcoesDoMenu(tdCentro(h, 'ml-tudo')), ['Celular', 'Eletro', 'Mala', 'Brinquedos', 'Catálogo (antigo)'])

    // Marcar o centro novo grava o slug, como antes (a coluna nasce na Vendas); desmarcar também.
    const row = s.items.find((r) => r.id === 'amazon-a')
    await s.toggleDepartment(row, 'brinquedos', { checked: true })
    await tick()
    assert.deepEqual(calls.filter(([m]) => m !== 'GET').at(-1), ['POST', '/api/pricing/store-info/amazon-a/department', { department: 'brinquedos' }])
    assert.deepEqual(banco[0].departments, ['eletro', 'celular', 'brinquedos'])
    h = await html()
    assert.equal(textoDaCelula(tdCentro(h, 'amazon-a')), 'Celular, Eletro, Brinquedos', 'a lista relida')
    await s.toggleDepartment(s.items.find((r) => r.id === 'amazon-a'), 'brinquedos', { checked: false })
    assert.deepEqual(calls.filter(([m]) => m !== 'GET').at(-1), ['DELETE', '/api/pricing/store-info/amazon-a/department/brinquedos', undefined])
  }

  // ─────────────── 3) sem a lista: Celular, Eletro e Mala (lib/categorias)
  for (const centros of ['falha', null, [], [{ id: 'x', account_name: 'conta' }], { slug: 'celular', nome: 'Celular' }]) {
    const { s, html } = await mount({ centros })
    assert.deepEqual(s.centros.map((c) => c.nome), ['Celular', 'Eletro', 'Mala'], `reserva com ${JSON.stringify(centros)}`)
    assert.deepEqual(s.tipoOpcoes(s.items[0]).map((o) => o.label), ['Celular', 'Eletro', 'Mala'])
    const h = await html()
    assert.equal(textoDaCelula(tdCentro(h, 'amazon-a')), 'Celular, Eletro')
    // O slug que a reserva não conhece fica no fim, como veio.
    assert.equal(textoDaCelula(tdCentro(h, 'sh-nova')), 'Celular, brinquedos')
    assert.equal(s.error, null, 'a tela abre sem erro')
  }
  // Resposta com um item ruim: fica o que presta.
  {
    const { s } = await mount({ centros: [{ slug: 'celular', nome: ' Celular ' }, { slug: '', nome: 'X' }, { slug: 'y', nome: '' }, null] })
    assert.deepEqual(s.centros, [{ slug: 'celular', nome: 'Celular' }])
  }

  // ─────────────── 4) Faturador por tipo: o nome do centro; o centro novo não ganha faturador próprio
  {
    const { s, html } = await mount()
    const [amazon, , tudo, nova] = s.items
    assert.equal(s.textoCelula(amazon, 'nf_faturador_id'), 'Celular: Faturador Um, Eletro: Faturador Dois')
    assert.deepEqual(s.fatTipos(tudo), ['mala', 'catalogo', 'shein'], 'sem o Brinquedos')
    assert.deepEqual(s.fatTipos(nova), ['celular'], 'Celular + centro novo = um tipo só para o faturador')
    assert.equal(s.fatMulti(nova), false)
    const h = await html()
    assert.match(linhaDe(h, 'amazon-a'), /<span>Celular:<\/span>\s*Faturador Um/)
    assert.match(linhaDe(h, 'amazon-a'), /<span>Eletro:<\/span>\s*Faturador Dois/)
    assert.doesNotMatch(h, /<span>Cel:<\/span>/)
    s.openFatPopover('amazon-a')
    const menu = linhaDe(await html(), 'amazon-a')
    assert.match(menu, /<div class="text-\[10px\] font-semibold text-muted-foreground mb-0\.5">\s*Celular\s*<\/div>/, 'o menu do Faturador')
    // O cartão (celular) com o nome do centro.
    assert.match(cartao(h, 'amazon-a'), /<dd>Celular: Faturador Um<\/dd><dd>Eletro: Faturador Dois<\/dd>/)
  }

  // ─────────────── 5) o cartão do celular: os nomes, "Sem centro de custo", o aria-label novo
  {
    const { html } = await mount()
    const h = await html()
    const nomes = (id) => [...cartao(h, id).match(/aria-label="Centros de custo da conta">([\s\S]*?)<\/div>/)[1].matchAll(/<span[^>]*>([^<]*)<\/span>/g)].map((m) => m[1])
    assert.deepEqual(nomes('amazon-a'), ['Celular', 'Eletro'])
    assert.deepEqual(nomes('ml-tudo'), ['Mala', 'Brinquedos', 'Catálogo', 'Shein'])
    assert.deepEqual(nomes('ml-sem'), ['Sem centro de custo'])
  }

  // ─────────────── 6) os erros com "centro de custo da conta"
  for (const [code, esperado] of [
    ['invalid_department', 'Centro de custo inválido.'],
    ['store_info_platform_unsupported', 'Esta plataforma ainda não permite configurar o centro de custo da conta.'],
    [undefined, 'Não foi possível salvar o centro de custo da conta.'],
  ]) {
    const { s } = await mount({ falhaDoTipo: { data: { detail: { code } } } })
    const input = { checked: true }
    await s.toggleDepartment(s.items[0], 'mala', input)
    assert.equal(s.error, esperado)
    assert.equal(input.checked, false, 'a caixinha volta')
  }

  // ─────────────── 7) quem só vê: o mesmo texto, sem title, sem menu
  {
    const { s, html } = await mount({ admin: false })
    s.openTipoPopover('amazon-a')
    const h = await html()
    const td = tdCentro(h, 'amazon-a')
    assert.equal(textoDaCelula(td), 'Celular, Eletro')
    assert.doesNotMatch(abertura(td), /title="Escolher/)
    assert.match(td, /<span class="select-text">Celular, Eletro<\/span>/)
    assert.deepEqual(opcoesDoMenu(td), [], 'sem menu')
  }

  // ─────────────── 8) a Restrição (M-676) não muda: a lista fixa, mesmo com o centro novo
  {
    const { s } = await mount()
    assert.deepEqual(s.CENTROS_RESTRICAO.map((c) => c.label), ['Celular', 'Eletro', 'Mala'])
  }

  console.log('store-info-centro-custo-m980: ok')
})().catch((e) => { console.error(e); process.exit(1) })
