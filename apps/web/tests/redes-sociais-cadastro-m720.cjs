// Run from apps/web: node tests/redes-sociais-cadastro-m720.cjs
// M-720 (10/12/2026, Prévia 133): Cadastros › Marketing › Redes sociais — o cadastro das redes, e as
// colunas da "Marcas x redes sociais" (M-719) passam a seguir esse cadastro. As páginas DE VERDADE
// (setup + HTML de SSR) com o topo de Cadastros de verdade e a peça da M-550 de verdade; o servidor é
// um dublê (só dados falsos, nenhuma rede). Trava:
//  - a aba: grupo Marketing em A–Z (Marcas | Marcas x redes sociais | Redes sociais), em
//    /cadastros/redes-sociais-cadastro, com a permissão `redes_sociais`; só a aba da vez marcada (o
//    caminho novo começa com o da Marcas x redes sociais, sem marcar as duas);
//  - a página nova no formato dos cadastros simples (Estoque › Cor): Layout | Excel | Atualizar |
//    + Incluir e, à direita, Selecionar todos | lixeira | "6 redes sociais · 0 selecionadas"; caixinha
//    na frente, coluna Nome, na ordem das colunas; clicar na linha abre a janela de editar; + Incluir
//    e renomear gravam pelo prefixo próprio; a lixeira mostra a contagem de contas e só desliga;
//    sem permissão, desligados;
//  - a grade da Marcas x redes sociais: colunas na ordem do cadastro, com o nome de lá; rede nova vira
//    coluna; a desligada com conta fica, marcada "desligada", sem o "+"; o Incluir só oferece as
//    ligadas; rede nova sem o bloco "Publicação automática" (e a conta vai sem ela); sem `redes`
//    (servidor de antes), as 6 do lib.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')
// M-856 (Prévia 152): a peça do Símbolo de verdade.
const { pecaSimbolo } = require('./simbolo-peca.cjs')

const ROTA = '/api/redes-sociais-cadastro'
const SEIS = [
  ['instagram', 'Instagram'], ['facebook', 'Facebook'], ['twitter', 'X (Twitter)'],
  ['tiktok', 'TikTok'], ['youtube', 'YouTube'], ['shopee', 'Shopee Vídeo'],
]
const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
  [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([^<]*)/g)].map((a) => (/aba-ativa/.test(a[1]) ? '*' : '') + a[2].trim()))
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })

// A peça da M-550 de verdade (o composable e os três componentes).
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
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { render: () => null } }

// ═══════════════════════════════════════════════ 1) a aba
{
  const mkt = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Marketing')
  assert.deepEqual(mkt.abas.map((t) => [t.label, t.to, t.resource, !!t.adminOnly]), [
    // M-789 (11/12/2026): Insumos e Tipos, só de administrador.
    ['Insumos', '/cadastros/marketing-insumos', undefined, true],
    ['Marcas x redes sociais', '/cadastros/redes-sociais', 'redes_sociais', false],
    // M-857 (13/12/2026): "Marcas" virou "Marcas x sites" (só o nome).
    ['Marcas x sites', '/cadastros/marcas', 'marcas', false],
    ['Redes sociais', '/cadastros/redes-sociais-cadastro', 'redes_sociais', false],
    ['Tipos', '/cadastros/marketing-tipos', undefined, true],
  ], 'Marketing em A–Z, a aba nova com a permissão da Marcas x redes sociais')
  assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/redes-sociais-cadastro').label, 'Marketing')
  const vistas = (permissions) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, { status: 'active', role: 'user', permissions })
    .flatMap((g) => nav.allowedTabs(g.abas, { status: 'active', role: 'user', permissions }).map((t) => `${g.label} › ${t.label}`))
  assert.deepEqual(vistas({ redes_sociais: { view: true } }), ['Marketing › Marcas x redes sociais', 'Marketing › Redes sociais'])
  assert.deepEqual(vistas({ marcas: { view: true } }), ['Marketing › Marcas x sites'], 'sem redes_sociais, sem a aba nova')
  assert.deepEqual(vistas({ redes_sociais: { edit: true } }), [], 'edit sem view não abre')
  // A página: o caminho, a permissão (a da Marcas x redes sociais) e a API de prefixo próprio.
  const fonte = ler('pages/redes-sociais-cadastro.vue')
  assert.match(fonte, /definePageMeta\(\{\s*path: '\/cadastros\/redes-sociais-cadastro',\s*middleware: \['permission'\],\s*permission: \{ resource: 'redes_sociais', action: 'view' \},\s*\}\)/)
  assert.ok(fonte.includes("const ROTA = '/api/redes-sociais-cadastro'"))
  assert.doesNotMatch(fonte, /'\/api\/redes-sociais\//, 'nada embaixo de /api/redes-sociais (lá o /{rede_id} pegaria o nome)')
  const router = ler('../api/app/routers/redes_sociais_cadastro.py')
  assert.ok(router.includes('APIRouter(prefix="/api/redes-sociais-cadastro"'))
  for (const acao of ['view', 'edit', 'delete']) assert.ok(router.includes(`require_permission("redes_sociais", "${acao}")`), acao)
  assert.ok(ler('../api/app/main.py').includes('app.include_router(redes_sociais_cadastro_router.router)'))
  const nomes = ler('../api/app/historico/nomes.py')
  assert.ok(nomes.includes('    "/cadastros/redes-sociais-cadastro": "Cadastros › Marketing › Redes sociais",'))
  assert.ok(nomes.includes('    "/api/redes-sociais-cadastro": "Cadastros › Marketing › Redes sociais",'))
  // A tela de hoje (M-719) continua com o nome dela e no mesmo lugar.
  assert.ok(nomes.includes('    "/cadastros/redes-sociais": "Cadastros › Marketing › Marcas x redes sociais",'))
}

// ═══════════════════════════════════════════════ 2) a página nova
const ARQ = 'pages/redes-sociais-cadastro.vue'
const nova = (() => {
  const { descriptor, errors } = parse(ler(ARQ), { filename: 'redes-sociais-cadastro.vue' })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: 'redes-cad' })
  const template = compileTemplate({ source: descriptor.template.content, filename: 'redes-sociais-cadastro.vue', id: 'redes-cad', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
  assert.deepEqual(template.errors, [])
  return { tpl: descriptor.template.content, codigo: transpile(script.content), desenho: transpile(template.code) }
})()

const rede = (codigo, nome, ordem, extra = {}) => ({ id: `id-${codigo}`, codigo, nome, ordem, ativo: true, contas: 0, conecta: SEIS.some(([c]) => c === codigo), ...extra })
async function paginaNova({ perms = { view: true, edit: true, delete: true }, user = { role: 'admin', status: 'active' }, recusar = null } = {}) {
  const chamadas = []
  const contas = { instagram: 3, youtube: 2, twitter: 1 }
  // M-856: Instagram e Facebook com o desenho da Caixa (carga do servidor, M-855); as outras sem.
  const simbolos = { instagram: '/api/publico/rede/id-instagram/simbolo?v=1', facebook: '/api/publico/rede/id-facebook/simbolo?v=1' }
  const servidor = { redes: SEIS.map(([c, n], i) => rede(c, n, i + 1, { contas: contas[c] || 0, simbolo: simbolos[c] ?? null })), recusar, recusaGravar: null, versao: 1 }
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [structuredClone(body)] : [])])
    if (servidor.recusar) throw servidor.recusar
    if (method === 'GET' && url === ROTA) return structuredClone(servidor.redes.filter((r) => r.ativo))
    if (servidor.recusaGravar) throw servidor.recusaGravar
    if (method === 'POST' && url === ROTA) {
      const r = rede(body.nome.toLowerCase(), body.nome, servidor.redes.length + 1)
      servidor.redes.push(r)
      return structuredClone(r)
    }
    // M-856: o símbolo (PUT multipart troca, DELETE tira) devolve a rede com o endereço novo.
    const sm = /^\/api\/redes-sociais-cadastro\/(id-[a-z_]+)\/simbolo$/.exec(url)
    if (sm && (method === 'PUT' || method === 'DELETE')) {
      const r = servidor.redes.find((x) => x.id === sm[1])
      r.simbolo = method === 'PUT' ? `/api/publico/rede/${r.id}/simbolo?v=${++servidor.versao}` : null
      return structuredClone(r)
    }
    const m = /^\/api\/redes-sociais-cadastro\/(id-[a-z_]+)$/.exec(url)
    if (method === 'PATCH' && m) {
      const r = servidor.redes.find((x) => x.id === m[1])
      r.nome = body.nome
      return structuredClone(r)
    }
    if (method === 'POST' && url === `${ROTA}/excluir-varios`) {
      if (body.so_conferir) {
        const n = (id) => servidor.redes.find((x) => x.id === id).contas
        const frase = (k) => `${k === 0 ? 'Nenhuma conta usa' : k === 1 ? '1 conta usa' : `${k} contas usam`} esta rede; ela será desligada, nada é apagado`
        return { detalhes: Object.fromEntries(body.ids.map((id) => [id, frase(n(id))])), recusados: [] }
      }
      for (const id of body.ids) servidor.redes.find((x) => x.id === id).ativo = false
      return { excluidos: body.ids, recusados: [], notas: [] }
    }
    throw new Error(`api falsa não conhece ${method} ${url}`)
  }
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: () => {},
    useCan: (_r, acao) => Vue.computed(() => !!perms[acao]),
    document: { createElement: () => ({ click() {} }) }, URL: { createObjectURL: () => 'blob:0', revokeObjectURL() {} },
  }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/lib/date') return { isoToday: () => '2026-12-10' }
    if (n === 'reka-ui') return reka
    throw new Error(`import inesperado: ${n}`)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), nova.codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const p = Vue.proxyRefs(cru)
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', nova.desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user, rota: '/cadastros/redes-sociais-cadastro' })
    for (const [nome, c] of Object.entries(COMPONENTES_LOTE)) app.component(nome, c)
    app.component('SimboloTrocarTirar', pecaSimbolo({ api }))
    app.component('Button', { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { 'data-acao': attrs['data-acao'], disabled: attrs.disabled }, slots.default?.()) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { p, chamadas, servidor, html }
}
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const nomesDe = (h) => [...tabela(h).matchAll(/data-celula="nome"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1]))
const contagem = (h) => texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, '')

;(async () => {
  // ─────────────── a tela
  {
    const t = await paginaNova()
    const h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', ROTA]])
    const f = fileiras(h)
    assert.equal(f.length, 3, 'três fileiras')
    // M-726 (base): o grupo Financeiro (Fornecedor e Cliente) entrou na fileira de Cadastros.
    // M-755: sem o grupo Contas (subiu para a aba Contas). M-857 (13/12/2026): a aba E-mails saiu, e o
    // Atendimento só aparece com a chave do atendimento (Contas | Zap) — aqui, sem ela, não aparece.
    assert.deepEqual(f[1], ['Conciliação', 'Estoque', 'Financeiro', '*Marketing', 'Pedidos', 'Venda'])
    // M-789: o administrador vê também Insumos e Tipos. M-857: "Marcas" virou "Marcas x sites" (A–Z).
    assert.deepEqual(f[2], ['Insumos', 'Marcas x redes sociais', 'Marcas x sites', '*Redes sociais', 'Tipos'], 'só a aba da vez marcada')
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.deepEqual([...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]).filter((a) => !/^nome-/.test(a)),
      ['layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'], 'Layout | Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira')
    assert.match(barra, /<button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir"><i data-icone="Plus"[^>]*><\/i> Incluir <\/button>/, '+ Incluir branco')
    assert.match(barra, /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="atualizar"/, 'Atualizar cheio')
    assert.equal(contagem(h), '6 redes sociais · 0 selecionadas')
    // M-856 (Prévia 152): a coluna Símbolo antes do Nome e as linhas em A–Z pelo Nome (o servidor manda na
    // ordem das colunas da Marcas x redes sociais; só a tela ordena).
    assert.deepEqual([...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1])), ['', 'Símbolo', 'Nome'])
    assert.deepEqual(nomesDe(h), ['Facebook', 'Instagram', 'Shopee Vídeo', 'TikTok', 'X (Twitter)', 'YouTube'], 'em A–Z pelo Nome (M-856)')
    assert.match(h, /<table class="tabela-padrao w-full border-collapse">/)
    assert.ok(nova.tpl.includes('lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl'), 'moldura de três fileiras')
    for (const tr of [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((m) => m[0])) {
      assert.match(tr, /data-caixa-selecao/, 'caixinha na frente')
      assert.match(tr, /class="cursor-pointer"/, 'quem edita clica na linha')
    }
    assert.doesNotMatch(nova.tpl.replace(/<!--[\s\S]*?-->/g, ''), /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white/, 'cores só pelo tema')
  }

  // ─────────────── M-856: o Símbolo (a peça de verdade), antes do Nome
  {
    const t = await paginaNova()
    let h = await t.html()
    const celulas = (x) => Object.fromEntries([...tabela(x).matchAll(/<tr\b[^>]*data-linha="([a-z_]+)"[^>]*>([\s\S]*?)<\/tr>/g)]
      .map((m) => [m[1], (/data-celula="simbolo"[^>]*>([\s\S]*?)<\/td>/.exec(m[2]) || [])[1]]))
    let c = celulas(h)
    // (1)/(2) Instagram e Facebook com o desenho (carga do S): imagem 22×22 + Trocar + Tirar.
    for (const r of ['instagram', 'facebook']) {
      assert.match(c[r], new RegExp(`<img src="/api/publico/rede/id-${r}/simbolo\\?v=1"[^>]*style="width:22px;height:22px;"`), r)
      assert.equal(texto(c[r]), 'Trocar Tirar', `${r}: Trocar e Tirar, sem ponto`)
    }
    // Sem símbolo: "—" + Trocar.
    for (const r of ['twitter', 'tiktok', 'youtube', 'shopee']) assert.equal(texto(c[r]), '— Trocar', r)
    // O cabeçalho 11px negrito vem da .tabela-padrao; Símbolo e Nome à esquerda.
    assert.match(tabela(h), /<th class="h-\[34px\] whitespace-nowrap px-2 py-\[5px\] text-left" data-coluna="simbolo">Símbolo<\/th>/)
    assert.match(tabela(h), /<td class="h-\[34px\] whitespace-nowrap px-2 py-0 text-left" data-celula="simbolo">/)
    // (3) Trocar na TikTok: PUT na rota do S e relê (imagem nova na hora); Tirar volta ao "—".
    const tk = t.p.visiveis.find((r) => r.codigo === 'tiktok')
    const n = t.chamadas.length
    // (o PUT em si é da peça: tests/simbolo-trocar-tirar-m856.cjs; aqui, o que a tela faz com o `trocou`)
    t.servidor.redes.find((r) => r.id === tk.id).simbolo = '/api/publico/rede/id-tiktok/simbolo?v=9'
    await t.p.aoMudarSimbolo()
    assert.deepEqual(t.chamadas.slice(n), [['GET', ROTA]], 'depois do Trocar, relê a lista')
    c = celulas(await t.html())
    assert.match(c.tiktok, /src="\/api\/publico\/rede\/id-tiktok\/simbolo\?v=9"/)
    assert.equal(texto(c.tiktok), 'Trocar Tirar')
    // A recusa: aviso vermelho no alto (a imagem antiga fica).
    t.p.aoRecusarSimbolo('A imagem passa de 200 KB. Envie uma menor.')
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>[\s\S]*A imagem passa de 200 KB\. Envie uma menor\./)
    // (4) O Trocar e o Tirar não abrem a janela (a peça para o clique; a célula não tem @click próprio).
    assert.doesNotMatch(h, /data-janela="cadastro"/)
    assert.match(nova.tpl, /<td class="h-\[34px\] whitespace-nowrap px-2 py-0 text-left" data-celula="simbolo">\s*<SimboloTrocarTirar/)
    assert.match(nova.tpl, /:rota="rotaSimbolo\(r\)"/)
    assert.ok(nova.codigo.includes('`${ROTA}/${r.id}/simbolo`'), 'a rota do símbolo da M-855')
    // A rede incluída entra no lugar dela (A–Z) com "—" + Trocar.
    t.p.abrirCadastro()
    t.p.cadNome = 'Teste'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.deepEqual(nomesDe(h), ['Facebook', 'Instagram', 'Shopee Vídeo', 'Teste', 'TikTok', 'X (Twitter)', 'YouTube'], '(3) Teste entre Shopee Vídeo e TikTok')
    assert.equal(texto(celulas(h).teste), '— Trocar')
  }
  {
    // (8) Quem só vê: a imagem, sem Trocar e Tirar.
    const t = await paginaNova({ perms: { view: true } })
    const h = await t.html()
    assert.doesNotMatch(tabela(h), /data-acao="trocar"|data-acao="tirar"|type="file"/)
    assert.match(tabela(h), /<img src="\/api\/publico\/rede\/id-instagram\/simbolo\?v=1"/)
  }
  {
    // Excel: só o Nome, em A–Z.
    const t = await paginaNova()
    let csv = null
    const BlobReal = global.Blob
    global.Blob = class { constructor(partes) { csv = partes.join('') } }
    try { t.p.baixarExcel() } finally { global.Blob = BlobReal }
    assert.equal(csv, '\uFEFF"Nome"\n"Facebook"\n"Instagram"\n"Shopee Vídeo"\n"TikTok"\n"X (Twitter)"\n"YouTube"')
    // O GET de sempre: a tela não manda ordenar (a ordem do servidor segue a das colunas).
    assert.deepEqual(t.chamadas, [['GET', ROTA]])
  }

  // ─────────────── + Incluir, renomear (clicar na linha) e a frase do servidor na recusa
  {
    const t = await paginaNova()
    t.p.abrirCadastro()
    let h = await t.html()
    assert.match(h, /data-janela="cadastro"/)
    assert.match(h, /Nova rede social/)
    assert.match(h, /maxlength="60"/)
    assert.match(texto(h), /Rede nova só guarda as contas: não conecta nem publica/)
    t.p.cadNome = 'Kwai'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.deepEqual(t.chamadas.slice(1), [['POST', ROTA, { nome: 'Kwai' }], ['GET', ROTA]])
    assert.doesNotMatch(h, /data-janela="cadastro"/, 'a janela fecha')
    assert.deepEqual(nomesDe(h), ['Facebook', 'Instagram', 'Kwai', 'Shopee Vídeo', 'TikTok', 'X (Twitter)', 'YouTube'], 'a nova entra no lugar dela, em A–Z (M-856)')
    assert.equal(contagem(h), '7 redes sociais · 0 selecionadas')
    // Renomear: clicar na linha do X (Twitter) abre a janela com o nome; grava só o nome.
    t.p.abrirLinha(t.p.visiveis.find((r) => r.codigo === 'twitter'))
    h = await t.html()
    assert.match(h, /Editar rede social/)
    assert.match(texto(h), /Muda só o nome \(o título da coluna\)/)
    t.p.cadNome = 'X'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['PATCH', `${ROTA}/id-twitter`, { nome: 'X' }])
    assert.equal(nomesDe(await t.html())[5], 'X')
    // Recusa (nome repetido): a frase do servidor na janela, que fica aberta.
    t.servidor.recusaGravar = recusa(409, { code: 'rede_ja_existe', mensagem: 'Já existe a rede social “TikTok”.' })
    t.p.abrirCadastro()
    t.p.cadNome = 'tiktok'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.match(h, /data-janela="cadastro"/)
    assert.match(h, /data-aviso="erro"[^>]*>[\s\S]*Já existe a rede social “TikTok”\./)
    // Vazio: nem chama o servidor.
    const antes = t.chamadas.length
    t.p.cadNome = '   '
    await t.p.salvarCadastro()
    assert.equal(t.chamadas.length, antes)
    assert.equal(t.p.cadErro, 'Digite o nome da rede social.')
    // Enter duas vezes seguidas (o Salvar já desligado, o Enter não): um POST só.
    t.servidor.recusaGravar = null
    t.p.abrirCadastro()
    t.p.cadNome = 'Lemon8'
    const posts = () => t.chamadas.filter(([m]) => m === 'POST').length
    const postsAntes = posts()
    await Promise.all([t.p.salvarCadastro(), t.p.salvarCadastro()])
    assert.equal(posts(), postsAntes + 1, 'Enter em dobro grava uma vez')
  }

  // ─────────────── a lixeira: a contagem de contas antes, e só desliga
  {
    const t = await paginaNova()
    const yt = t.p.visiveis.find((r) => r.codigo === 'youtube')
    const tk = t.p.visiveis.find((r) => r.codigo === 'tiktok')
    t.p.selecao.alternar(yt)
    t.p.selecao.alternar(tk)
    assert.equal(contagem(await t.html()), '6 redes sociais · 2 selecionadas')
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await assentar()
    const [metodo, url, corpo] = t.chamadas.at(-1)
    assert.deepEqual([metodo, url, corpo.so_conferir, [...corpo.ids].sort()], ['POST', `${ROTA}/excluir-varios`, true, ['id-tiktok', 'id-youtube']], 'a janela pergunta antes (só conferir)')
    assert.equal(t.p.selecao.frase, 'Excluir as 2 redes sociais marcadas?')
    assert.equal(t.p.selecao.detalheTexto(yt), '2 contas usam esta rede; ela será desligada, nada é apagado')
    assert.equal(t.p.selecao.detalheTexto(tk), 'Nenhuma conta usa esta rede; ela será desligada, nada é apagado')
    assert.ok(t.p.selecao.podeConfirmar, 'o Excluir liga depois da contagem')
    assert.match(nova.tpl, /data-aviso="so-desliga"[\s\S]*?Excluir só desliga/, 'o aviso de que só desliga, na janela')
    await t.p.selecao.confirmar()
    await assentar()
    const gravou = t.chamadas.filter(([m, u, b]) => m === 'POST' && u === `${ROTA}/excluir-varios` && !b.so_conferir)
    assert.equal(gravou.length, 1)
    assert.deepEqual([...gravou[0][2].ids].sort(), ['id-tiktok', 'id-youtube'])
    assert.ok(!t.chamadas.some(([m]) => m === 'DELETE'), 'nada de DELETE: a rota do lote só desliga')
    const h = await t.html()
    assert.match(t.p.selecao.textoResultado, /^2 desligadas/, '"2 desligadas"')
    assert.deepEqual(nomesDe(h), ['Facebook', 'Instagram', 'Shopee Vídeo', 'X (Twitter)'], 'as desligadas saem da lista')
  }

  // ─────────────── sem permissão de editar/excluir; erro na leitura
  {
    const t = await paginaNova({ perms: { view: true } })
    const h = await t.html()
    assert.match(h, /disabled[^>]*title="Sem permissão"[^>]*data-acao="incluir"|data-acao="incluir"[^>]*disabled/, '+ Incluir desligado')
    assert.doesNotMatch(tabela(h), /cursor-pointer/, 'a linha não abre')
    t.p.abrirCadastro()
    t.p.abrirLinha(t.p.visiveis[0])
    assert.doesNotMatch(await t.html(), /data-janela="cadastro"/, 'nem pelo código')
    assert.match(h, /data-acao="excluir-selecionados"[^>]*disabled|disabled[^>]*data-acao="excluir-selecionados"/, 'lixeira desligada')
    const e = await paginaNova({ recusar: recusa(403, { code: 'forbidden' }) })
    assert.match(await e.html(), /role="alert"[^>]*>[\s\S]*Você não tem permissão para esta tela\./)
  }

  // ═══════════════════════════════════════════════ 3) a grade da Marcas x redes sociais segue o cadastro
  await gradeSegueOCadastro()

  console.log('redes-sociais-cadastro-m720: ok')
})().catch((e) => { console.error(e); process.exit(1) })

// A página das contas montada como em cadastros-topo-m414-m415-sfc.cjs (o setup + SSR de verdade).
async function gradeSegueOCadastro() {
  const ADMIN = { id: 'a', role: 'admin', status: 'active', permissions: {} }
  const marca = { id: 'm1', nome: 'Charlots', slug: 'charlots', ativo: true, classe: null, funcao: null, tipo: null, obs: null, sac_fone: null, sac_email: 'sac@charlots.test', has_sac_senha: false, whatsapp_verificacao_status: 'nao_solicitado', whatsapp_verificacao_obs: null, has_logo: false, updated_at: '2026-12-10' }
  const conta = (id, plataforma, extra = {}) => ({
    id, marca_id: 'm1', marca_nome: 'Charlots', plataforma, conta: `charlots_${plataforma}`, usuario: null, url: null, email: null, fone: null,
    has_senha: false, email_efetivo: 'sac@charlots.test', fone_efetivo: null, has_senha_efetiva: false, senha_origem: null,
    verificacao_status: 'nao_solicitado', verificacao_obs: null, obs: null, ativo: true, postagem_auto: false, postagem_max_dia: null,
    postagem_intervalo_min: null, postagem_hora_inicio: null, adspower_user_id: null, has_token: false, token_status: null,
    integration_id: null, created_at: 't', updated_at: 't', ...extra,
  })
  const COLUNAS = [
    { codigo: 'instagram', nome: 'Instagram', ativo: false, conecta: true },
    { codigo: 'facebook', nome: 'Facebook', ativo: true, conecta: true },
    { codigo: 'twitter', nome: 'X', ativo: true, conecta: true },
    { codigo: 'tiktok', nome: 'TikTok', ativo: true, conecta: true },
    { codigo: 'youtube', nome: 'YouTube', ativo: true, conecta: true },
    { codigo: 'shopee', nome: 'Shopee Vídeo', ativo: true, conecta: true },
    { codigo: 'kwai', nome: 'Kwai', ativo: true, conecta: false },
  ]
  const ig = conta('r-ig', 'instagram', { postagem_auto: true, has_token: true })
  const kw = conta('r-kw', 'kwai')
  const gradeCom = (colunas) => ({
    plataformas: (colunas || SEIS.map(([c]) => ({ codigo: c }))).map((c) => c.codigo),
    rows: [{ marca, cells: Object.fromEntries((colunas || SEIS.map(([c]) => ({ codigo: c }))).map((c) => [c.codigo, [ig, kw].filter((x) => x.plataforma === c.codigo)])) }],
    ...(colunas ? { redes: colunas } : {}),
  })

  const rel = 'pages/redes-sociais.vue'
  const { descriptor } = parse(ler(rel), { filename: rel })
  const script = compileScript(descriptor, { id: 'redes' })
  const template = compileTemplate({ source: descriptor.template.content, filename: rel, id: 'redes', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
  assert.deepEqual(template.errors, [])
  const libs = {}
  const lib = (nome) => {
    if (!libs[nome]) new Function('exports', 'require', transpile(ler(`${nome.replace('~/', '')}.ts`)))(libs[nome] = {}, (n) => (n.startsWith('~/') ? lib(n) : require(n)))
    return libs[nome]
  }
  const passa = (tag) => ({ inheritAttrs: false, setup: (_, { slots }) => () => Vue.h(tag, slots.default?.()) })

  async function tela(grade) {
    const chamadas = []
    const auth = { user: ADMIN }
    const globais = {
      ...Object.fromEntries(['ref', 'reactive', 'computed', 'watch', 'nextTick'].map((n) => [n, Vue[n]])),
      onMounted: () => {}, onUnmounted: () => {}, onBeforeUnmount: () => {}, definePageMeta: () => {},
      useAuthStore: () => auth, useToasts: () => ({ success() {}, error() {}, info() {} }), useRoute: () => ({ path: '/cadastros/redes-sociais', query: {} }), useRouter: () => ({ replace() {} }),
      useApi: () => ({ api: async (url, opts = {}) => {
        chamadas.push([opts.method ?? 'GET', url, ...(opts.body ? [structuredClone(opts.body)] : [])])
        if (url === '/api/redes-sociais/grid') return structuredClone(grade)
        if (url === '/api/redes-sociais/lojas-shopee') return []
        return {}
      } }),
      document: { addEventListener() {}, removeEventListener() {}, getElementById: () => null }, window: { addEventListener() {}, removeEventListener() {} },
      navigator: {}, confirm: () => true, setTimeout: () => 0, clearTimeout: () => {},
    }
    const requerer = (n) => {
      if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}], onMounted: () => {}, onUnmounted: () => {}, onBeforeUnmount: () => {} }
      if (n === 'lucide-vue-next') return icones
      return n.startsWith('~/') ? lib(n) : require(n)
    }
    for (const nome of ['useCan', 'useIsAdmin']) {
      const exp = {}
      new Function('exports', 'require', 'useAuthStore', 'computed', transpile(ler(`composables/${nome}.ts`)))(exp, requerer, globais.useAuthStore, Vue.computed)
      globais[nome] = exp[nome]
    }
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(script.content))(requerer, mod, mod.exports, ...Object.values(globais))
    const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
    await assentar()
    async function html() {
      await assentar()
      const t = { exports: {} }
      new Function('require', 'module', 'exports', transpile(template.code))(requerer, t, t.exports)
      const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.exports.render })
      app.config.warnHandler = () => {}
      registrarTopo(app, { user: ADMIN, rota: '/cadastros/redes-sociais' })
      for (const [n, tag] of [['Button', 'button'], ['Input', 'input'], ['Label', 'label']]) app.component(n, passa(tag))
      return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
    }
    return { html, chamadas, p: Vue.proxyRefs(cru) }
  }
  const cabecalhos = (h) => [...h.matchAll(/<th\b[^>]*data-col-rede="([^"]+)"[^>]*>([\s\S]*?)<\/th>/g)].map((m) => [m[1], texto(m[2])])
  const celulas = (h) => Object.fromEntries([...h.matchAll(/<td\b[^>]*data-celula-rede="([^"]+)"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => [m[1], m[2]]))
  const opcoes = (h) => {
    const i = h.indexOf('Plataforma *')
    const sel = h.slice(h.indexOf('<select', i), h.indexOf('</select>', i))
    return [...sel.matchAll(/<option[^>]*value="([^"]+)"[^>]*>([^<]*)<\/option>/g)].map((m) => [m[1], m[2].trim()])
  }

  // Com o cadastro: a ordem e os nomes de lá; a nova vira coluna; a desligada com conta fica marcada.
  {
    const t = await tela(gradeCom(COLUNAS))
    let h = await t.html()
    assert.deepEqual(cabecalhos(h), [
      ['instagram', 'Instagram desligada'], ['facebook', 'Facebook'], ['twitter', 'X'], ['tiktok', 'TikTok'],
      ['youtube', 'YouTube'], ['shopee', 'Shopee Vídeo'], ['kwai', 'Kwai'],
    ])
    assert.equal(t.p.colspan, 5 + 7 + 1, 'a linha "sem marca" cobre as 7 colunas (M-856: + Atendimento)')
    const c = celulas(h)
    assert.match(c.instagram, /@charlots_instagram/, 'a conta segue na coluna desligada')
    assert.doesNotMatch(c.instagram, /data-acao="nova-conta-celula"/, 'sem "+" na desligada')
    assert.match(c.kwai, /@charlots_kwai/)
    assert.match(c.kwai, /data-acao="nova-conta-celula"[^>]*|title="nova conta em Kwai"/)
    assert.match(c.facebook, /title="nova conta em Facebook"/)
    // + Incluir: começa na 1ª ligada; o menu só com as ligadas, na ordem e com o nome do cadastro.
    t.p.openCreate()
    h = await t.html()
    assert.equal(t.p.form.plataforma, 'facebook')
    assert.deepEqual(opcoes(h), [['facebook', 'Facebook'], ['twitter', 'X'], ['tiktok', 'TikTok'], ['youtube', 'YouTube'], ['shopee', 'Shopee Vídeo'], ['kwai', 'Kwai']])
    t.p.closeModal()
    // A conta da rede desligada: editável, a rede dela marcada no menu; a publicação continua.
    t.p.openEdit(t.p.grid.rows[0].cells.instagram[0])
    h = await t.html()
    assert.deepEqual(opcoes(h)[0], ['instagram', 'Instagram (desligada)'])
    assert.match(h, /postar automaticamente nesta conta/, 'a publicação da conta de sempre continua')
    assert.match(texto(h), /Charlots · Instagram/)
    t.p.closeModal()
    // A conta da rede nova: sem o bloco "Publicação automática" (conectar, interruptor, AdsPower).
    t.p.openEdit(t.p.grid.rows[0].cells.kwai[0])
    h = await t.html()
    assert.doesNotMatch(h, /postar automaticamente nesta conta|Generate new token|data-acao="conectar"/)
    assert.match(h, /data-aviso="rede-nova"[^>]*>\s*rede nova: só guarda a conta/)
    assert.match(texto(h), /Charlots · Kwai/)
    // Salvar manda a conta sem publicação automática e sem AdsPower, mesmo se o formulário tiver.
    t.p.form.postagem_auto = true
    t.p.form.adspower_user_id = 'k1'
    await t.p.saveRede()
    const patch = t.chamadas.find(([m, u]) => m === 'PATCH' && u === '/api/redes-sociais/r-kw')
    assert.ok(patch, 'gravou a conta da rede nova')
    assert.equal(patch[2].plataforma, 'kwai')
    assert.equal(patch[2].postagem_auto, false)
    assert.equal(patch[2].adspower_user_id, null)
  }

  // A janela "Conectar" com o nome do cadastro (a rede renomeada lá muda aqui também).
  {
    const t = await tela(gradeCom(COLUNAS.map((c) => (c.codigo === 'instagram' ? { ...c, nome: 'Insta Loja', ativo: true } : c))))
    t.p.openEdit(t.p.grid.rows[0].cells.instagram[0])
    t.p.abrirConexao()
    assert.equal(t.p.conexaoPlataformaLabel, 'Insta Loja')
    assert.match(texto(await t.html()), /· Insta Loja/)
  }

  // Servidor de antes (sem `redes`): as 6 do lib, como antes.
  {
    const t = await tela(gradeCom(null))
    const h = await t.html()
    assert.deepEqual(cabecalhos(h), SEIS)
    assert.ok(!/data-rede-desligada/.test(h))
  }
}
