// Run from apps/web: node tests/cadastro-pedidos-servicos-m832.cjs
// M-832 (Devolução → Pedidos, parte A de 8; prévia aprovada pelo dono em 13/12/2026): Cadastros › Pedidos ›
// Serviços (Nome + Valor máximo) e a saída da aba Reembolso. A página de verdade (script e template), com a
// API de mentira, o topo de Cadastros de verdade (as três fileiras) e a peça da M-550 de verdade. Trava:
//  - as abas: grupo Pedidos = "Serviços | Situação | Transições" (A–Z), abre em Serviços, com a permissão das
//    vizinhas (`cadastro_produtos`, view); a aba Reembolso saiu e o endereço antigo só redireciona;
//  - a tela: "Cadastros" uma vez; três fileiras (Pedidos e Serviços marcados); barra Layout | Excel |
//    Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | "N serviços · 0 selecionados";
//    caixinha na frente; colunas Nome e Valor máximo (R$) com vírgula (40,00); A–Z; sem coluna Ações; sem
//    editar (clicar na linha não abre nada); começa vazio ("Nenhum serviço cadastrado");
//  - + Incluir: "Incluir serviço", o aviso do dono, Nome* (até 120) e Valor máximo (R$)*, Cancelar e Salvar;
//    a frase do servidor na janela; vazio/valor ruim nem chamam o servidor;
//  - a lixeira (só administrador): a janela pergunta antes (só conferir) e mostra o máximo; exclui de vez;
//  - quem não é administrador: vê a lista, marca as caixinhas; + Incluir e a lixeira desligados com
//    "Só administrador"; a janela não abre;
//  - Layout (filtro por Nome), Atualizar e Excel (todos, A–Z, Nome e Valor máximo com vírgula).
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

const ARQUIVO = 'pages/cadastro-pedidos-servicos.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-pedidos-servicos.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const tplSem = tpl.replace(/<!--[\s\S]*?-->/g, '')
const scriptSrc = descriptor.scriptSetup.content
const script = compileScript(descriptor, { id: 'pedidos-servicos' })
const template = compileTemplate({ source: tpl, filename: 'cadastro-pedidos-servicos.vue', id: 'pedidos-servicos', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

// A peça da M-550 de verdade (o composable e os três componentes).
const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
const COMPONENTES_LOTE = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => {
  const { descriptor: d } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  const mod = { exports: {} }
  const requerer = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote })[n] ?? require(n)
  new Function('require', 'module', 'exports', transpile(compileScript(d, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports)
  return [nome, mod.exports.default]
}))
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const popover = { props: { open: { default: true } }, setup: (p, { slots }) => { Vue.provide('aberto', () => p.open); return () => slots.default?.() } }
const conteudo = { inheritAttrs: false, setup: (_, { slots, attrs }) => { const aberto = Vue.inject('aberto'); return () => (aberto() ? Vue.h('div', attrs, slots.default?.()) : null) } }
const reka = { PopoverRoot: popover, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: conteudo }

const ROTA = '/api/pedido-servicos'
// Os serviços da foto (exemplo), fora de ordem, como o servidor poderia mandar.
const SERVICOS = () => [
  { id: 's-pel', nome: 'Troca de película', valor_maximo: 20 },
  { id: 's-lim', nome: 'Limpeza', valor_maximo: 40 },
  { id: 's-tel', nome: 'Troca de tela', valor_maximo: 1500.5 },
]
const ADMIN = { id: 'adm', role: 'admin', status: 'active' }
const COMUM = { id: 'u', role: 'user', status: 'active', permissions: { cadastro_produtos: { view: true } } }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
const az = (a, b) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })

function servidorDe(estado) {
  return (method, url, body) => {
    if (estado.recusar) throw estado.recusar
    if (method === 'GET' && url === ROTA) return { servicos: structuredClone(estado.servicos) }
    if (method === 'POST' && url === ROTA) {
      if (estado.recusarPost) throw estado.recusarPost
      const s = { id: `s-${estado.servicos.length + 1}`, nome: body.nome, valor_maximo: Number(String(body.valor_maximo).replace(/\./g, '').replace(',', '.')) }
      estado.servicos.push(s)
      return structuredClone(s)
    }
    if (method === 'POST' && url === `${ROTA}/excluir-varios`) {
      const achados = body.ids.filter((id) => estado.servicos.some((s) => s.id === id))
      const brl = (v) => v.toLocaleString('pt-BR', { minimumFractionDigits: 2 })
      if (body.so_conferir) return { detalhes: Object.fromEntries(achados.map((id) => [id, `máximo R$ ${brl(estado.servicos.find((s) => s.id === id).valor_maximo)}`])), recusados: [] }
      estado.servicos = estado.servicos.filter((s) => !achados.includes(s.id))
      return { excluidos: achados, recusados: [], notas: [] }
    }
    throw new Error(`api falsa não conhece ${method} ${url}`)
  }
}

async function pagina({ servicos = SERVICOS(), admin = true, recusar = null } = {}) {
  const chamadas = []
  const baixados = []
  const ajudas = []
  const estado = { servicos, recusar, recusarPost: null }
  const responder = servidorDe(estado)
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [structuredClone(body)] : [])])
    return responder(method, url, body)
  }
  const documento = { createElement: () => { const a = { click() { baixados.push({ nome: a.download, url: a.href }) } }; return a } }
  const blobs = new Map()
  const URLfalsa = { createObjectURL: (b) => { const u = `blob:${blobs.size}`; blobs.set(u, b); return u }, revokeObjectURL: () => {} }
  const globais = { definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: (a) => ajudas.push(a), useIsAdmin: () => Vue.ref(admin), document: documento, URL: URLfalsa }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/lib/date') return { isoToday: () => '2026-12-13' }
    if (n === 'reka-ui') return reka
    throw new Error(`import inesperado: ${n}`)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const p = Vue.proxyRefs(cru)
  const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user: admin ? ADMIN : COMUM, rota: '/cadastros/pedidos-servicos' })
    for (const [nome, c] of Object.entries(COMPONENTES_LOTE)) app.component(nome, c)
    app.component('Button', { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { 'data-acao': attrs['data-acao'], disabled: attrs.disabled, type: attrs.type }, slots.default?.()) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { p, chamadas, estado, html, assentar, baixados, blobs, ajudas }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const linhasDe = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((m) => m[0])
const celulas = (h, k) => linhasDe(h).map((tr) => texto(new RegExp(`data-celula="${k}"[^>]*>([\\s\\S]*?)</td>`).exec(tr)?.[1] ?? ''))
const contagem = (h) => texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, '')
const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
  [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([^<]*)/g)].map((a) => (/aba-ativa/.test(a[1]) ? '*' : '') + a[2].trim()))
const acoesDaBarra = (h) => [...h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table')).matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]).filter((a) => !/^nome-/.test(a))

;(async () => {
  // ─────────────── as abas (lib/navGroups), a rota, a permissão e o endereço antigo
  {
    const pedidos = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Pedidos')
    assert.deepEqual(pedidos.abas.map((t) => [t.label, t.to, t.resource]), [
      ['Serviços', '/cadastros/pedidos-servicos', 'cadastro_produtos'],
      ['Situação', '/cadastros/pedidos-situacao', 'cadastro_produtos'],
      ['Transições', '/cadastros/pedidos-transicoes', 'cadastro_produtos'],
    ], 'Serviços | Situação | Transições (A–Z); a aba Reembolso saiu')
    assert.equal(pedidos.to, '/cadastros/pedidos-servicos')
    assert.ok(!pedidos.abas.some((t) => t.label === 'Reembolso' || t.to === '/cadastros/pedidos-reembolso'))
    const grupoDe = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).find((g) => g.label === 'Pedidos')
    assert.equal(grupoDe({ role: 'admin' }).to, '/cadastros/pedidos-servicos', 'o grupo abre em Serviços')
    assert.equal(grupoDe(COMUM).to, '/cadastros/pedidos-servicos', 'quem vê as vizinhas vê Serviços')
    assert.equal(grupoDe({ role: 'user', status: 'active', permissions: { cadastro: { view: true } } }), undefined, 'sem cadastro_produtos, nem o grupo')
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/pedidos-servicos').label, 'Pedidos')
    assert.match(scriptSrc, /definePageMeta\(\{\s*path: '\/cadastros\/pedidos-servicos',\s*middleware: \['permission'\],\s*permission: \{ resource: 'cadastro_produtos', action: 'view' \},\s*\}\)/)
    // A aba antiga vira só um redirecionamento (definePageMeta com redirect), sem tela nem chamada.
    const antiga = ler('pages/cadastro-pedidos-reembolso.vue')
    assert.match(antiga, /definePageMeta\(\{\s*path: '\/cadastros\/pedidos-reembolso',\s*redirect: '\/cadastros\/pedidos-servicos',\s*\}\)/)
    assert.doesNotMatch(antiga.replace(/\/\/.*$/gm, ''), /useApi|reembolso-tipos|<table/, 'só o redirecionamento')
    // O Histórico: a tela nova, a rota nova e a antiga (que fica para o histórico).
    const nomes = ler('../api/app/historico/nomes.py')
    assert.ok(nomes.includes('    "/cadastros/pedidos-servicos": "Cadastros › Pedidos › Serviços",'))
    assert.ok(nomes.includes('    "/api/pedido-servicos": "Cadastros › Pedidos › Serviços",'))
    assert.ok(nomes.includes('    "/cadastros/pedidos-reembolso": "Cadastros › Pedidos › Reembolso",'))
    // O servidor: GET com a permissão das vizinhas; gravar, só administrador; sem PATCH. A tabela de
    // tipos e o GET /api/reembolso-tipos ficam (o + Incluir da Reembolsos ainda lê até a parte G).
    const rotaApi = ler('../api/app/routers/pedido_servicos.py')
    assert.match(rotaApi, /router = APIRouter\(prefix="\/api\/pedido-servicos"/)
    assert.match(rotaApi, /Ve = Annotated\[User, Depends\(require_permission\("cadastro_produtos", "view"\)\)\]/)
    assert.match(rotaApi, /@router\.get\(""\)\nasync def listar\(session: Sessao, _user: Ve\)/)
    for (const m of rotaApi.matchAll(/@router\.(post|delete)\([^)]*\)[^\n]*\nasync def \w+\(([^)]*)\)/g)) assert.match(m[2], /_admin: Admin/, m[0])
    assert.doesNotMatch(rotaApi, /@router\.(patch|put)/, 'sem editar')
    assert.match(ler('../api/app/routers/reembolso_tipos.py'), /prefix="\/api\/reembolso-tipos"/, 'o GET dos tipos fica')
  }

  // ─────────────── a tela (administrador)
  {
    const { html, chamadas, ajudas } = await pagina()
    const h = await html()
    assert.deepEqual(chamadas, [['GET', ROTA]])
    assert.equal((h.match(/<h1\b/g) || []).length, 1, '"Cadastros" uma vez')
    assert.match(h, /<h1 [^>]*>Cadastros<\/h1>/)
    const f = fileiras(h)
    assert.equal(f.length, 3, 'três fileiras')
    assert.ok(f[0].includes('*Cadastros'))
    assert.ok(f[1].includes('*Pedidos'), f[1].join())
    assert.deepEqual(f[2], ['*Serviços', 'Situação', 'Transições'])
    // A barra: Layout | Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | contador.
    assert.deepEqual(acoesDaBarra(h), ['layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.ok(barra.indexOf('data-acao="incluir"') < barra.indexOf('data-selecao'), 'a seleção à direita, depois dos botões')
    assert.match(barra, /<div class="ml-auto flex items-center gap-2 mr-\[max\(0px,calc\(100%_-_48rem\)\)\]" data-selecao>/, 'à direita, até a borda da tabela')
    assert.equal(contagem(h), '3 serviços · 0 selecionados')
    assert.match(h, /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="atualizar"[^>]*><i data-icone="RefreshCw"/, 'Atualizar cheio na cor do tema')
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="excel"[^>]*><i data-icone="Download"/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*title="Incluir um serviço"[^>]*data-acao="incluir"[^>]*><i data-icone="Plus"/)
    assert.doesNotMatch(h.slice(h.indexOf('data-acao="incluir"') - 120, h.indexOf('data-acao="incluir"')), /disabled/, '+ Incluir ligado para o administrador')
    // A tabela: caixinha + Nome + Valor máximo (R$), A–Z, com vírgula; sem Ações; a linha não abre nada.
    assert.deepEqual(titulos(h), ['', 'Nome', 'Valor máximo (R$)'])
    assert.deepEqual(celulas(h, 'nome'), ['Limpeza', 'Troca de película', 'Troca de tela'], 'A–Z')
    assert.deepEqual(celulas(h, 'valor-maximo'), ['40,00', '20,00', '1.500,50'], 'com vírgula, ex.: 40,00')
    assert.match(tabela(h), /<th class="h-\[34px\] whitespace-nowrap px-2 py-\[5px\] text-right" data-coluna="valor-maximo">Valor máximo \(R\$\)<\/th>/)
    for (const tr of linhasDe(h)) assert.match(tr, /data-caixa-selecao/, 'caixinha no começo da linha')
    assert.doesNotMatch(tplSem, /Ações|Trash2|data-acao="editar"/, 'sem coluna Ações e sem editar')
    assert.doesNotMatch(tplSem, /<tr\b[^>]*@click|<tr\b[^>]*cursor-pointer|<tr\b[^>]*tabindex/, 'clicar na linha não abre nada')
    assert.doesNotMatch(fonte, /method:\s*'(PATCH|PUT)'/, 'sem editar')
    assert.match(h, /<table class="tabela-padrao w-full border-collapse">/, 'o padrão do tema')
    assert.ok(tpl.includes('<div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl" data-tabela-servicos>'), 'moldura de três fileiras')
    assert.match(tpl, /<thead class="sticky top-0 z-10">/)
    assert.doesNotMatch(tplSem, /#[0-9a-fA-F]{3,6}\b|rgb\(|bg-(blue|yellow|sky|indigo)-\d|text-white|uppercase/, 'cores só pelo tema, sem maiúsculas')
    assert.doesNotMatch(texto(h), /bling|tipo de reembolso/i)
    assert.equal(ajudas.length, 1)
    assert.equal(ajudas[0].titulo, 'Cadastros')
  }

  // ─────────────── começa vazio
  {
    const t = await pagina({ servicos: [] })
    const h = await t.html()
    assert.match(tabela(h), /Nenhum serviço cadastrado/)
    assert.equal(contagem(h), '0 serviços · 0 selecionados')
    assert.match(h, /disabled[^>]*data-acao="excel"|data-acao="excel"[^>]*disabled/, 'Excel desligado sem serviço')
    t.p.baixarExcel()
    assert.equal(t.baixados.length, 0)
  }

  // ─────────────── + Incluir
  {
    const t = await pagina()
    t.p.abrirCadastro()
    let h = await t.html()
    const janela = h.slice(h.indexOf('data-janela="cadastro"'))
    assert.match(janela, /<h3[^>]*>Incluir serviço<\/h3>/)
    assert.match(janela, /data-aviso="incluir"[^>]*>Só serviços daqui podem ser escolhidos na Manutenção e no chamado; o valor lançado não passa do máximo\.<\/p>/)
    assert.match(janela, /Nome \*[\s\S]*maxlength="120"[\s\S]*data-campo="cadastro-nome"/)
    assert.match(janela, /Valor máximo \(R\$\) \*[\s\S]*placeholder="ex\.: 40,00"[\s\S]*data-campo="cadastro-valor"/)
    assert.deepEqual([...janela.matchAll(/<button[^>]*data-acao="([^"]+)"[^>]*>([\s\S]*?)<\/button>/g)].map((m) => [m[1], texto(m[2])]), [['cancelar-cadastro', 'Cancelar'], ['salvar-cadastro', 'Salvar']])
    // Vazio e valor ruim: nem chamam o servidor.
    t.p.cadNome = '  '
    t.p.cadValor = '40,00'
    await t.p.salvarCadastro()
    assert.equal(t.p.cadErro, 'Digite o nome do serviço.')
    for (const ruim of ['', '0', '0,00', '-5,00', 'abc', '100.000.000,00', '40,005']) {
      t.p.cadNome = 'Polimento'
      t.p.cadValor = ruim
      await t.p.salvarCadastro()
      assert.equal(t.p.cadErro, 'Valor máximo inválido: use um valor maior que zero, ex.: 40,00.', ruim)
    }
    assert.deepEqual(t.chamadas, [['GET', ROTA]], 'nada foi mandado')
    // Bom: grava (como digitado) e entra em A–Z; a janela fecha.
    t.p.cadNome = ' Ajuste de tampa '
    t.p.cadValor = '1.234,50'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.deepEqual(t.chamadas.slice(1), [['POST', ROTA, { nome: 'Ajuste de tampa', valor_maximo: '1.234,50' }], ['GET', ROTA]])
    assert.doesNotMatch(h, /data-janela="cadastro"/)
    assert.deepEqual(celulas(h, 'nome'), ['Ajuste de tampa', 'Limpeza', 'Troca de película', 'Troca de tela'])
    assert.equal(celulas(h, 'valor-maximo')[0], '1.234,50')
    assert.equal(contagem(h), '4 serviços · 0 selecionados')
    // Repetido: a frase do servidor na janela, que fica aberta.
    t.p.abrirCadastro()
    t.estado.recusarPost = recusa(409, { code: 'servico_ja_existe', mensagem: 'Já existe o serviço “Limpeza”.' })
    t.p.cadNome = 'limpeza'
    t.p.cadValor = '10'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.match(h, /data-aviso="erro"[^>]*>[\s\S]*Já existe o serviço “Limpeza”\./)
    assert.match(h, /data-janela="cadastro"/)
    t.p.fecharCadastro()
    assert.doesNotMatch(await t.html(), /data-janela="cadastro"/)
  }

  // ─────────────── a lixeira (administrador): pergunta antes, mostra o máximo, exclui de vez
  {
    const t = await pagina()
    const lim = t.p.visiveis.find((s) => s.nome === 'Limpeza')
    const tel = t.p.visiveis.find((s) => s.nome === 'Troca de tela')
    t.p.selecao.alternar(lim)
    t.p.selecao.alternar(tel)
    assert.equal(contagem(await t.html()), '3 serviços · 2 selecionados')
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await t.assentar()
    const [metodo, url, corpo] = t.chamadas.at(-1)
    assert.deepEqual([metodo, url, corpo.so_conferir], ['POST', `${ROTA}/excluir-varios`, true], 'a janela pergunta antes (só conferir)')
    assert.equal(t.p.selecao.frase, 'Excluir os 2 serviços marcados?')
    assert.equal(t.p.selecao.detalheTexto(lim), 'máximo R$ 40,00')
    assert.equal(t.p.selecao.detalheTexto(tel), 'máximo R$ 1.500,50')
    assert.match(tpl, /data-aviso="de-vez"[\s\S]*?Excluir apaga o serviço do cadastro\. O que já foi lançado na Manutenção guarda o nome e o valor\./)
    await t.p.selecao.confirmar()
    await t.assentar()
    const h = await t.html()
    assert.match(t.p.selecao.textoResultado, /^2 excluídos/)
    assert.deepEqual(celulas(h, 'nome'), ['Troca de película'])
    assert.ok(!t.chamadas.some(([m]) => m === 'DELETE'), 'pela rota de lote')
    // Um só: a frase no singular.
    t.p.selecao.alternar(t.p.visiveis[0])
    await t.p.selecao.abrir(t.p.selecao.excluir)
    assert.equal(t.p.selecao.frase, 'Excluir o serviço “Troca de película”?')
  }

  // ─────────────── quem não é administrador: vê e marca; não inclui nem exclui
  {
    const t = await pagina({ admin: false })
    let h = await t.html()
    assert.deepEqual(celulas(h, 'nome'), ['Limpeza', 'Troca de película', 'Troca de tela'])
    assert.match(h, /<button[^>]*disabled[^>]*title="Só administrador"[^>]*data-acao="incluir"/, '+ Incluir desligado com a dica')
    assert.match(h, /<button[^>]*disabled[^>]*title="Só administrador"[^>]*data-acao="excluir-selecionados"|<button[^>]*title="Só administrador"[^>]*disabled[^>]*data-acao="excluir-selecionados"/, 'lixeira desligada com a dica')
    t.p.abrirCadastro()
    assert.doesNotMatch(await t.html(), /data-janela="cadastro"/, 'a janela não abre')
    t.p.selecao.alternarTodos()
    h = await t.html()
    assert.equal(contagem(h), '3 serviços · 3 selecionados', 'as caixinhas marcam')
    assert.match(h, /<button[^>]*disabled[^>]*data-acao="excluir-selecionados"|data-acao="excluir-selecionados"[^>]*disabled/, 'com marcadas, a lixeira continua desligada')
    assert.deepEqual(t.chamadas, [['GET', ROTA]], 'nada além da leitura')
  }

  // ─────────────── Layout (filtro por Nome), a seleção e o Atualizar
  {
    const t = await pagina()
    let h = await t.html()
    const menu = h.slice(h.indexOf('data-menu-layout'), h.indexOf('data-acao="excel"'))
    assert.match(menu, />Nome<\/div>/)
    assert.deepEqual([...menu.matchAll(/data-valor="([^"]+)"/g)].map((m) => m[1]), ['Limpeza', 'Troca de película', 'Troca de tela'])
    t.p.selecao.alternarTodos()
    assert.equal(contagem(await t.html()), '3 serviços · 3 selecionados')
    t.p.alternarNome('Troca de tela', false)
    h = await t.html()
    assert.deepEqual(celulas(h, 'nome'), ['Limpeza', 'Troca de película'])
    assert.equal(contagem(h), '2 serviços · 0 selecionados', 'trocar o filtro limpa a seleção')
    assert.match(h, /class="btn btn-sm h-7 py-0 border-primary bg-primary text-primary-foreground[^"]*"[^>]*data-acao="layout"/, 'filtro ligado: botão cheio')
    t.p.marcarNomes(false)
    assert.match(tabela(await t.html()), /Nenhuma linha/)
    t.p.marcarNomes(true)
    t.p.selecao.alternar(t.p.visiveis[0])
    t.estado.servicos.push({ id: 's-novo', nome: 'Ajuste', valor_maximo: 5 })
    await t.p.atualizar()
    h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', ROTA], ['GET', ROTA]], 'Atualizar = buscar de novo')
    assert.equal(contagem(h), '4 serviços · 0 selecionados')
    assert.equal(celulas(h, 'nome')[0], 'Ajuste', 'o que chegou entra marcado e no lugar da A–Z')
  }

  // ─────────────── Excel: todos (com ou sem filtro), A–Z, Nome e Valor máximo com vírgula
  {
    const t = await pagina()
    t.p.alternarNome('Limpeza', false)
    await t.assentar()
    t.p.baixarExcel()
    assert.equal(t.baixados.length, 1)
    assert.equal(t.baixados[0].nome, 'cadastros-pedidos-servicos-2026-12-13.csv')
    const bytes = Buffer.from(await t.blobs.get(t.baixados[0].url).arrayBuffer())
    assert.deepEqual([...bytes.subarray(0, 3)], [0xef, 0xbb, 0xbf], 'o BOM para o Excel abrir os acentos')
    assert.equal(bytes.subarray(3).toString('utf8'), [
      '"Nome","Valor máximo (R$)"',
      '"Limpeza","40,00"',
      '"Troca de película","20,00"',
      '"Troca de tela","1.500,50"',
    ].join('\n'))
  }

  // ─────────────── erro na leitura: a frase, sem quebrar a tela
  {
    const t = await pagina({ recusar: recusa(403, { code: 'forbidden', resource: 'cadastro_produtos', action: 'view' }) })
    const h = await t.html()
    assert.match(h, /role="alert"[^>]*>[\s\S]*Você não tem permissão para esta tela\./)
    assert.deepEqual(celulas(h, 'nome'), [''])
  }

  assert.ok([...SERVICOS().map((s) => s.nome)].sort(az)[0] === 'Limpeza')
  console.log('cadastro-pedidos-servicos-m832: ok')
})().catch((e) => { console.error(e); process.exit(1) })
