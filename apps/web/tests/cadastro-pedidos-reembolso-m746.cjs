// Run from apps/web: node tests/cadastro-pedidos-reembolso-m746.cjs
// M-746 (Prévia 142, Parte A, 11/12/2026; pedido do dono): Cadastros › Pedidos › Reembolso, os tipos de
// reembolso, SÓ PARA VER, igual à vizinha Situação. A página de verdade (script e template), com a API
// de mentira, o topo de Cadastros de verdade (as três fileiras) e a peça da M-550 de verdade. Trava:
//  - a aba: grupo Pedidos, "Reembolso | Situação | Transições" (A–Z), em /cadastros/pedidos-reembolso,
//    com a permissão das vizinhas (`cadastro_produtos`, view); o grupo Pedidos abre nela;
//  - só leitura: a única chamada é GET /api/reembolso-tipos; nada de POST/PUT/PATCH/DELETE, + Incluir,
//    janela de editar (clicar na linha não abre nada), lixeira ou coluna Ações;
//  - a tela: "Cadastros" uma vez; três fileiras (Pedidos e Reembolso marcados); barra Layout | Excel |
//    Atualizar e, à direita, Selecionar todos | "5 tipos · 0 selecionados"; caixinha na frente; uma
//    coluna, Nome, à esquerda; os 5 em A–Z (o servidor manda fora de ordem; Logística, com acento,
//    entre Extraviado e Manutenção); moldura de três fileiras (100vh − 340px); cores só pelo tema;
//  - Layout: filtro por Nome com Marcar todas · Limpar (filtro ligado = botão cheio); trocar o filtro
//    limpa a seleção; Atualizar = buscar a lista de novo (e limpa a seleção); Excel = todos, A–Z, com o
//    nome do arquivo pela chave da aba (cadastros-pedidos-reembolso-<data>.csv);
//  - o nome no Histórico: "Cadastros › Pedidos › Reembolso".
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

const ARQUIVO = 'pages/cadastro-pedidos-reembolso.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-pedidos-reembolso.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
// O template sem os comentários (que explicam, por exemplo, que não há + Incluir).
const tplSem = tpl.replace(/<!--[\s\S]*?-->/g, '')
const scriptSrc = descriptor.scriptSetup.content
const script = compileScript(descriptor, { id: 'pedidos-reembolso' })
const template = compileTemplate({ source: tpl, filename: 'cadastro-pedidos-reembolso.vue', id: 'pedidos-reembolso', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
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

// Os 5 tipos do dono, fora de ordem, como o servidor poderia mandar.
const NOMES = ['Sucata', 'Manutenção', 'Logística', 'Cliente', 'Extraviado']
const AZ = [...NOMES].sort((a, b) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' }))
const TIPOS = () => NOMES.map((nome, i) => ({ id: `tipo-${i}`, nome }))
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
const ROTA = '/api/reembolso-tipos'

async function pagina(tipos = TIPOS(), { recusar = null, user = { role: 'admin', status: 'active' } } = {}) {
  const chamadas = []
  const baixados = []
  const ajudas = []
  const servidor = { tipos, recusar }
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
    if (servidor.recusar) throw servidor.recusar
    assert.equal(method, 'GET', 'só leitura')
    assert.equal(url, ROTA)
    return { tipos: structuredClone(servidor.tipos) }
  }
  const documento = { createElement: () => { const a = { click() { baixados.push({ nome: a.download, url: a.href }) } }; return a } }
  const blobs = new Map()
  const URLfalsa = { createObjectURL: (b) => { const u = `blob:${blobs.size}`; blobs.set(u, b); return u }, revokeObjectURL: () => {} }
  const globais = { definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: (a) => ajudas.push(a), document: documento, URL: URLfalsa }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/lib/date') return { isoToday: () => '2026-12-10' }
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
    registrarTopo(app, { user, rota: '/cadastros/pedidos-reembolso' })
    for (const [nome, c] of Object.entries(COMPONENTES_LOTE)) app.component(nome, c)
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { p, chamadas, servidor, html, assentar, baixados, blobs, ajudas }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const linhasDe = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((m) => m[0])
const nomesDe = (h) => linhasDe(h).map((tr) => texto(/data-celula="nome"[^>]*>([\s\S]*?)<\/td>/.exec(tr)?.[1] ?? ''))
const contagem = (h) => texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, '')
const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
  [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([^<]*)/g)].map((a) => (/aba-ativa/.test(a[1]) ? '*' : '') + a[2].trim()))

;(async () => {
  // ─────────────── a aba (lib/navGroups) e a página (rota e permissão)
  {
    const pedidos = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Pedidos')
    assert.deepEqual(pedidos.abas.map((t) => [t.label, t.to, t.resource]), [
      // M-746 (11/12/2026): Reembolso entrou antes (A–Z).
      ['Reembolso', '/cadastros/pedidos-reembolso', 'cadastro_produtos'],
      ['Situação', '/cadastros/pedidos-situacao', 'cadastro_produtos'],
      ['Transições', '/cadastros/pedidos-transicoes', 'cadastro_produtos'],
    ], 'Reembolso, Situação e Transições (A–Z), com a permissão das vizinhas')
    const ver = { role: 'user', status: 'active', permissions: { cadastro_produtos: { view: true } } }
    const nao = { role: 'user', status: 'active', permissions: { cadastro: { view: true }, marcas: { view: true } } }
    const grupoDe = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).find((g) => g.label === 'Pedidos')
    // M-746: o grupo abre na primeira aba que a pessoa vê, que passou a ser Reembolso.
    assert.equal(grupoDe({ role: 'admin' }).to, '/cadastros/pedidos-reembolso', 'o grupo Pedidos abre na primeira aba (Reembolso)')
    assert.equal(grupoDe(ver).to, '/cadastros/pedidos-reembolso')
    assert.equal(grupoDe(nao), undefined, 'sem cadastro_produtos, nem o grupo')
    assert.equal(grupoDe({ role: 'user', status: 'active', permissions: { cadastro_produtos: { edit: true } } }), undefined, 'edit sem view não abre')
    assert.match(scriptSrc, /definePageMeta\(\{\s*path: '\/cadastros\/pedidos-reembolso',\s*middleware: \['permission'\],\s*permission: \{ resource: 'cadastro_produtos', action: 'view' \},\s*\}\)/)
    // O nome no Histórico (a página nova) e a rota que ela lê (só leitura, com a permissão das vizinhas).
    const nomes = ler('../api/app/historico/nomes.py')
    assert.ok(nomes.includes('    "/cadastros/pedidos-reembolso": "Cadastros › Pedidos › Reembolso",'))
    const rotaApi = ler('../api/app/routers/reembolso_tipos.py')
    assert.match(rotaApi, /router = APIRouter\(prefix="\/api\/reembolso-tipos"/)
    assert.match(rotaApi, /@router\.get\(""\)\nasync def listar\(\n    session: Annotated\[AsyncSession, Depends\(get_session\)\],\n    _user: Annotated\[User, Depends\(require_permission\("cadastro_produtos", "view"\)\)\],/)
    assert.doesNotMatch(rotaApi, /@router\.(post|put|patch|delete)/, 'nenhuma rota que grava')
  }

  // ─────────────── só leitura: nada que grava, nada que edita
  {
    assert.doesNotMatch(fonte, /method:\s*'(POST|PUT|PATCH|DELETE)'/, 'nenhuma rota que grava')
    assert.equal((fonte.match(/\bapi</g) || []).length, 1, 'uma chamada só, a leitura')
    assert.ok(scriptSrc.includes("const ROTA = '/api/reembolso-tipos'"))
    assert.doesNotMatch(tplSem, /data-acao="(incluir|novo-cadastro|excluir|editar|salvar)"|Incluir|Trash2|Ações/, 'sem + Incluir, lixeira e coluna Ações')
    assert.doesNotMatch(tplSem, /<tr\b[^>]*@click|cursor-pointer[^"]*"[^>]*data-linha|<input\b[^>]*@blur/, 'clicar na linha não abre nada; nenhuma célula editável')
    assert.doesNotMatch(scriptSrc, /\bexcluir\s*:|\bextras\s*:|rotaDeLote/, 'a peça da seleção sem lixeira nem ações')
    assert.match(scriptSrc, /podeMarcar: true/, 'as caixinhas ligadas para todos (não gravam nada)')
  }

  // ─────────────── a tela
  {
    const { html, chamadas, ajudas } = await pagina()
    const h = await html()
    assert.deepEqual(chamadas, [['GET', ROTA]])
    assert.equal((h.match(/<h1\b/g) || []).length, 1, '"Cadastros" uma vez')
    assert.match(h, /<h1 [^>]*>Cadastros<\/h1>/)
    assert.doesNotMatch(h, /<h2\b|<h3\b|<p\b/, 'sem título nem frase da aba')
    // Três fileiras: a 1ª (Cadastros marcado), os grupos (Pedidos marcado), as abas de Pedidos.
    const f = fileiras(h)
    assert.equal(f.length, 3, 'três fileiras')
    assert.ok(f[0].includes('*Cadastros'))
    // M-755: sem o grupo Contas; o Atendimento aparecia pela aba E-mails (permissão email_padroes).
    // M-857 (13/12/2026): a E-mails saiu; o administrador sem a chave `atendimento` não vê o Atendimento.
    assert.deepEqual(f[1], ['Conciliação', 'Estoque', 'Financeiro', 'Marketing', '*Pedidos', 'Venda'])
    assert.deepEqual(f[2], ['*Reembolso', 'Situação', 'Transições'])
    // A barra: Layout | Excel | Atualizar e, à direita, Selecionar todos | contador (sem lixeira).
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.deepEqual([...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]).filter((a) => !/^nome-/.test(a)), ['layout', 'excel', 'atualizar', 'selecionar-todos'])
    assert.ok(barra.indexOf('data-acao="atualizar"') < barra.indexOf('data-selecao'), 'a seleção à direita, depois dos botões')
    assert.match(barra, /<div class="ml-auto flex items-center gap-2 mr-\[max\(0px,calc\(100%_-_48rem\)\)\]" data-selecao>/, 'à direita, até a borda da tabela')
    assert.doesNotMatch(barra, /excluir-selecionados|data-icone="Trash2"/, 'sem lixeira')
    assert.equal(contagem(h), '5 tipos · 0 selecionados')
    assert.match(h, /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="atualizar"[^>]*><i data-icone="RefreshCw"/, 'Atualizar cheio na cor do tema')
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="excel"[^>]*><i data-icone="Download"/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="layout"/, 'Layout branco sem filtro')
    // A tabela: caixinha + Nome (à esquerda, numa linha, sem maiúsculas); os 5, A–Z.
    assert.deepEqual(titulos(h), ['', 'Nome'])
    assert.match(tabela(h), /<th class="h-\[34px\] whitespace-nowrap px-2 py-\[5px\] text-left" data-coluna="nome">Nome<\/th>/)
    assert.deepEqual(nomesDe(h), AZ, 'A–Z')
    assert.deepEqual(AZ, ['Cliente', 'Extraviado', 'Logística', 'Manutenção', 'Sucata'], 'Logística (com acento) entre Extraviado e Manutenção')
    for (const tr of linhasDe(h)) {
      assert.match(tr, /data-caixa-selecao/, 'caixinha no começo da linha')
      assert.match(tr, /<td class="h-\[34px\] whitespace-nowrap px-2 py-0 text-left" data-celula="nome">/)
    }
    assert.match(h, /<table class="tabela-padrao w-full border-collapse">/, 'o padrão do tema: só o traço entre as linhas')
    assert.doesNotMatch(tplSem, /uppercase|even:|odd:|nth-child|bg-muted\/\d+ *"[^>]*<tr|divide-y/, 'sem maiúsculas e sem listras')
    assert.ok(tpl.includes('<div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl" data-tabela-reembolso-tipos>'), 'moldura de três fileiras')
    assert.match(tpl, /<thead class="sticky top-0 z-10">/, 'cabeçalho parado')
    assert.doesNotMatch(tplSem, /#[0-9a-fA-F]{3,6}\b|rgb\(|bg-(blue|yellow|amber|sky|indigo)-\d|text-white/, 'cores só pelo tema')
    assert.doesNotMatch(texto(h), /bling/i, 'a tela não cita o Bling')
    assert.equal(ajudas.length, 1)
    assert.equal(ajudas[0].titulo, 'Cadastros')
  }

  // ─────────────── Layout: filtro por Nome; a seleção
  {
    const t = await pagina()
    let h = await t.html()
    // O menu do Layout: "Nome", Marcar todas · Limpar e as 5 caixinhas, todas marcadas.
    const menu = h.slice(h.indexOf('data-menu-layout'), h.indexOf('data-acao="excel"'))
    assert.match(menu, />Nome<\/div>/)
    assert.ok(menu.indexOf('data-acao="nome-marcar-todas"') < menu.indexOf('data-acao="nome-limpar"'))
    assert.deepEqual([...menu.matchAll(/data-valor="([^"]+)"/g)].map((m) => m[1]), AZ)
    assert.equal((menu.match(/checked/g) || []).length, 5)
    // Selecionar todos: os 5 da tela.
    t.p.selecao.alternarTodos()
    h = await t.html()
    assert.equal(contagem(h), '5 tipos · 5 selecionados')
    assert.match(h, /data-acao="limpar-selecao"/, 'o × aparece com marcadas')
    // Desmarcar um no filtro: 4 na tela, o botão cheio, e a seleção limpa.
    t.p.alternarNome('Logística', false)
    h = await t.html()
    assert.deepEqual(nomesDe(h), AZ.filter((n) => n !== 'Logística'))
    assert.equal(contagem(h), '4 tipos · 0 selecionados', 'trocar o filtro limpa a seleção')
    assert.match(h, /class="btn btn-sm h-7 py-0 border-primary bg-primary text-primary-foreground[^"]*"[^>]*data-acao="layout"/, 'filtro ligado: botão cheio na cor do tema')
    // Limpar: nenhum; Marcar todas: os 5 de volta.
    t.p.marcarNomes(false)
    h = await t.html()
    assert.deepEqual(nomesDe(h), [''], 'nenhuma linha')
    assert.match(tabela(h), /Nenhuma linha/)
    t.p.marcarNomes(true)
    h = await t.html()
    assert.deepEqual(nomesDe(h), AZ)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="layout"/)
    // Atualizar: busca de novo (só GET) e limpa a seleção.
    t.p.selecao.alternar(t.p.visiveis[0])
    assert.equal(contagem(await t.html()), '5 tipos · 1 selecionado')
    t.servidor.tipos = [...t.servidor.tipos, { id: 'tipo-novo', nome: 'Avaria' }]
    await t.p.atualizar()
    h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', ROTA], ['GET', ROTA]], 'Atualizar = buscar a lista de novo')
    assert.equal(contagem(h), '6 tipos · 0 selecionados')
    assert.equal(nomesDe(h)[0], 'Avaria', 'o que chegou entra marcado no filtro e no lugar da A–Z')
  }

  // ─────────────── Excel: todos (com ou sem filtro), A–Z; o nome do arquivo pela chave da aba
  {
    const t = await pagina()
    t.p.alternarNome('Sucata', false)
    await t.assentar()
    t.p.baixarExcel()
    assert.equal(t.baixados.length, 1)
    assert.equal(t.baixados[0].nome, 'cadastros-pedidos-reembolso-2026-12-10.csv')
    // Os bytes (o .text() do Blob engole o BOM): o BOM do UTF-8, "Nome" e os 5 em A–Z.
    const bytes = Buffer.from(await t.blobs.get(t.baixados[0].url).arrayBuffer())
    assert.deepEqual([...bytes.subarray(0, 3)], [0xef, 0xbb, 0xbf], 'o BOM para o Excel abrir os acentos')
    assert.equal(bytes.subarray(3).toString('utf8'), ['"Nome"', ...AZ.map((n) => `"${n}"`)].join('\n'), '"Nome" e os 5 em A–Z')
    assert.equal(t.blobs.get(t.baixados[0].url).type, 'text/csv;charset=utf-8')
    // Sem tipo, o Excel não baixa nada (o botão fica desligado).
    const vazio = await pagina([])
    vazio.p.baixarExcel()
    assert.equal(vazio.baixados.length, 0)
    const hv = await vazio.html()
    assert.match(hv, /disabled[^>]*data-acao="excel"|data-acao="excel"[^>]*disabled/)
    assert.match(tabela(hv), /Nenhum tipo de reembolso/)
    assert.equal(contagem(hv), '0 tipos · 0 selecionados')
  }

  // ─────────────── erro na leitura: a frase, sem quebrar a tela
  {
    const t = await pagina(TIPOS(), { recusar: recusa(403, { code: 'forbidden', resource: 'cadastro_produtos', action: 'view' }) })
    const h = await t.html()
    assert.match(h, /role="alert"[^>]*>[\s\S]*Você não tem permissão para esta tela\./)
    assert.deepEqual(nomesDe(h), [''])
  }

  console.log('cadastro-pedidos-reembolso-m746: ok')
})().catch((e) => { console.error(e); process.exit(1) })
