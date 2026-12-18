// Run from apps/web: node tests/menu-ordem-m960.cjs
// M-960 (16/12/2026, Prévia 167, aprovada pelo dono): o menu lateral na ordem dele (não A–Z) e a seção Retirar, no
// fim e só para o administrador. Monta o AppSidebar.vue de verdade (jsdom), com cliques. Nenhuma permissão e nenhuma
// página muda: cada tela continua com a regra dela.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const n of ['window', 'document', 'navigator', 'Document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'ShadowRoot', 'localStorage']) {
  Object.defineProperty(globalThis, n, { value: n === 'window' ? window : window[n], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const web = (p) => path.resolve(__dirname, '..', p)
const ler = (p) => fs.readFileSync(web(p), 'utf8')
const cjs = (src) => ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } })
  .outputText.replaceAll('import.meta.client', 'true')
const icones = new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
const nav = {}
new Function('exports', 'require', cjs(ler('lib/navGroups.ts')))(nav, () => ({}))

const sfc = parse(ler('components/AppSidebar.vue')).descriptor
const codigo = cjs(compileScript(sfc, { id: 'menu', inlineTemplate: true }).content)
async function montar(user, { rota = '/', host = 'app.hadken.com', props = {}, contagens = {} } = {}) {
  const caminho = Vue.reactive({ path: rota })
  const estado = {}
  const auto = {
    useAuthStore: () => ({ user, isAdmin: user.role === 'admin' }), useRoute: () => caminho,
    useRuntimeConfig: () => ({ public: { enableMarketing: true } }), useRequestURL: () => new URL(`https://${host}/`),
    useApi: () => ({ api: async (url) => ({ count: contagens[url] ?? 0 }) }), useState: (k, ini) => (estado[k] ??= Vue.ref(ini())),
    setInterval: () => 0, clearInterval: () => {},
  }
  const mod = { exports: {} }
  const requerer = (n) => (n === 'vue' ? Vue : n === 'lucide-vue-next' ? icones : n === '~/lib/navGroups' ? nav : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(auto), codigo)(requerer, mod, mod.exports, ...Object.values(auto))
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(mod.exports.default, { collapsed: false, ...props }) })
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
  app.component('LogoMark', { render: () => null })
  app.config.warnHandler = (m) => { throw new Error(m) }
  app.mount(el)
  const esperar = async () => { for (let i = 0; i < 6; i++) { await new Promise((r) => setImmediate(r)); await Vue.nextTick() } }
  await esperar()
  const blocos = () => [...el.querySelectorAll('nav > div')].map((d) => ({
    titulo: d.querySelector('button span span')?.textContent ?? null,
    nota: d.querySelector('button span span:nth-child(2)')?.textContent ?? null,
    aberto: d.querySelector('ul').style.display !== 'none',
    botao: d.querySelector('button'),
    itens: [...d.querySelectorAll('a')].map((a) => a.textContent.trim()),
    links: [...d.querySelectorAll('a')],
  }))
  return {
    el, blocos, esperar, caminho,
    mapa: () => blocos().map((b) => [b.titulo, b.itens]),
    ativos: () => [...el.querySelectorAll('a[aria-current="page"]')].map((a) => a.textContent.trim() || a.title),
    fechar: () => { app.unmount(); el.remove() },
  }
}

const v = { view: true }
// M-975 (16/12/2026): o item Celulares lê `celulares_ver` (quem abre também vê a lista).
const ADMIN = { id: 'a', name: 'admin', role: 'admin', status: 'active', permissions: {}, erp: true, atendimento: true, celulares: true, celulares_ver: true, app_uranyx: true, mudancas: true }
// O administrador que não está em nenhuma lista (App Uranyx, aprovadores, celulares) nem no ERP.
const ADMIN_FORA = { id: 'f', name: 'fora', role: 'admin', status: 'active', permissions: {}, atendimento: true }
const OPERADOR = { id: 'o', name: 'operador', role: 'user', status: 'active', stock_tags: ['pi'], permissions: { controle_estoque: v }, erp_movimentacao: true, erp_pedidos: true, erp_pedidos_estoque: true }
const VENDAS = {
  id: 'v', name: 'vendas', role: 'user', status: 'active', stock_tags: ['ci', 'pi'], atendimento: true, erp_movimentacao: true, erp_produtos: true, erp_pedidos: true, erp_pedidos_estoque: true,
  permissions: Object.fromEntries(['produtos', 'anuncios', 'chamados', 'controle_estoque', 'devolucoes', 'erp_pedidos', 'logistica', 'reembolso', 'tabela_precos', 'lojas_info', 'cadastro_produtos'].map((c) => [c, v])),
}
// Todas as permissões e até as chaves do /me, sem ser administrador: nem assim vê Retirar.
const TUDO = { ...VENDAS, id: 't', app_uranyx: true, mudancas: true, celulares: true, email: 'spectrum77@tuta.com', permissions: { ...VENDAS.permissions, configuracoes: v, ouvidoria: v, denuncia: v, importacao: v, conciliacao: v, financeiro_consorcio: v, nf_faturador: v } }

const RETIRAR = ['App Uranyx', 'Auditoria de pedidos', 'Configurações', 'Controle de Estoque', 'Devoluções', 'Logística', 'Mudanças', 'Robôs']
const ROTAS_RETIRAR = ['/app-uranyx/catalogo', '/margem-audit', '/configuracoes', '/controle-estoque', '/devolucoes', '/logistica', '/mudancas', '/ouvidoria/robos']
const DONO = [
  ['Operação', ['Estoque', 'Marketing', 'Vendas', 'Pedidos', 'Atendimento', 'Chamados']],
  ['Financeiro', ['Valuation', 'Contas', 'Conciliação', 'Celulares']],
  ['Suprimentos', ['Compras']],
  ['Cadastro', ['Cadastros', 'Faturador']],
  ['Ouvidoria', ['Jurídico', 'Denúncia']],
]

;(async () => {
  // 1) O administrador: as 5 seções do dono, nesta ordem, e Retirar por último, com os 8 itens em A–Z.
  {
    const m = await montar(ADMIN)
    assert.deepEqual(m.mapa(), [...DONO, ['Retirar', RETIRAR]])
    assert.deepEqual([...RETIRAR].sort((a, b) => a.localeCompare(b, 'pt-BR')), RETIRAR, 'A–Z')
    assert.deepEqual(m.blocos().at(-1).links.map((a) => a.getAttribute('href')), ROTAS_RETIRAR)
    for (const b of m.blocos()) {
      assert.equal(b.nota, b.titulo === 'Retirar' ? 'Só administrador vê' : null, b.titulo)
      for (const a of b.links) assert.ok(a.querySelector('i[data-icone]') && !/undefined/.test(a.querySelector('i').dataset.icone), `${a.textContent}: com ícone`)
    }
    const hrefs = m.blocos().flatMap((b) => b.links.map((a) => a.getAttribute('href')))
    assert.equal(new Set(hrefs).size, hrefs.length, 'nenhum item repetido')
    assert.ok(!hrefs.includes('/tarefas'), 'Tarefas é só de quem não é administrador')
    m.fechar()
  }

  // 2) O administrador fora das listas: nas 5 primeiras vale a regra de cada item; Retirar vem inteira.
  {
    const m = await montar(ADMIN_FORA)
    assert.deepEqual(m.mapa(), [
      ['Operação', ['Marketing', 'Vendas', 'Pedidos', 'Atendimento', 'Chamados']],
      ['Financeiro', ['Valuation', 'Contas', 'Conciliação']],
      ...DONO.slice(2), ['Retirar', RETIRAR],
    ])
    m.fechar()
    // Quem abre cada página continua sendo a regra dela, não o menu.
    assert.match(ler('middleware/app-uranyx.ts'), /u\.app_uranyx !== true\) return navigateTo\('\/403'\)/)
    assert.match(ler('middleware/owner.ts'), /u\.email !== OWNER_EMAIL\) return navigateTo\('\/403'\)/)
    assert.match(ler('pages/margem-audit.vue'), /middleware: \['owner'\]/)
    assert.match(ler('pages/mudancas.vue'), /auth\.user\?\.mudancas !== true/)
    for (const [pagina, chave] of [['configuracoes', 'configuracoes'], ['controle-estoque', 'controle_estoque'], ['devolucoes', 'devolucoes'], ['ouvidoria/robos', 'ouvidoria']]) {
      assert.match(ler(`pages/${pagina}.vue`), new RegExp(`permission: \\{ resource: '${chave}', action: 'view' \\}`), pagina)
    }
    for (const pagina of ['produtos', 'logistica']) assert.match(ler(`pages/${pagina}.vue`), /permissionAny: \[/, pagina)
  }

  // 3) Quem não é administrador nunca vê Retirar nem item dela, e tem Tarefas no fim, sem título.
  for (const host of ['app.hadken.com', 'gestaoestoque.com']) {
    for (const u of [VENDAS, TUDO]) {
      const m = await montar(u, { host })
      const b = m.blocos()
      assert.ok(!m.el.textContent.includes('Retirar') && !m.el.textContent.includes('Só administrador vê'), u.id)
      const hrefs = b.flatMap((x) => x.links.map((a) => a.getAttribute('href')))
      for (const r of ROTAS_RETIRAR) assert.ok(!hrefs.includes(r), `${u.id}: ${r}`)
      assert.deepEqual([b.at(-1).titulo, b.at(-1).itens, b.at(-1).aberto], [null, ['Tarefas'], true])
      assert.equal(b.filter((x) => x.titulo === null).length, 1)
      m.fechar()
    }
  }
  {
    const m = await montar(TUDO)
    assert.deepEqual(m.mapa(), [
      ['Operação', ['Estoque', 'Marketing', 'Vendas', 'Pedidos', 'Atendimento', 'Chamados']],
      ['Financeiro', ['Contas', 'Conciliação']], ...DONO.slice(2), [null, ['Tarefas']],
    ])
    m.fechar()
  }

  // Quem só tem os Anúncios (Produto x Anúncio) abre a Estoque: o item Produtos ficou só para o administrador.
  {
    const SO_ANUNCIOS = { id: 'n', name: 'anuncios', role: 'user', status: 'active', stock_tags: [], erp_movimentacao: false, erp_produtos: false, erp_anuncios: true, permissions: { produtos: v } }
    const m = await montar(SO_ANUNCIOS)
    assert.equal(m.mapa()[0][1][0], 'Estoque')
    assert.ok(m.blocos().some((b) => b.links.some((a) => a.getAttribute('href') === '/erp-produtos')))
    m.fechar()
    const portal = await montar(SO_ANUNCIOS, { host: 'gestaoestoque.com' })
    assert.ok(!portal.el.textContent.includes('Estoque'), 'fora do portal de estoque, como antes')
    portal.fechar()
    for (const arquivo of ['middleware/erp.ts', 'components/ErpTelas.vue']) assert.match(ler(arquivo), /erp_anuncios === true/, arquivo)
  }

  // 18/12/2026 (Eduardo: "em mudanças libere para o usuario harry conseguir ver tbm"): quem não é administrador e tem a
  // caixinha Mudanças pelo grupo (`mudancas_ver` no /me) ganha o item no fim, junto das Tarefas (a Retirar segue só do
  // administrador). O administrador que só vê continua com o item na Retirar, uma vez só.
  {
    const m = await montar({ ...VENDAS, id: 'mv', mudancas_ver: true })
    assert.ok(!m.el.textContent.includes('Retirar'))
    assert.deepEqual([m.blocos().at(-1).titulo, m.blocos().at(-1).itens], [null, ['Mudanças', 'Tarefas']])
    assert.deepEqual(m.blocos().at(-1).links.map((a) => a.getAttribute('href')), ['/mudancas', '/tarefas'])
    m.fechar()
    const so = await montar({ ...ADMIN_FORA, mudancas_ver: true })
    const hrefs = so.blocos().flatMap((b) => b.links.map((a) => a.getAttribute('href')))
    assert.equal(hrefs.filter((h) => h === '/mudancas').length, 1, 'uma vez só')
    assert.deepEqual(so.blocos().at(-1).titulo, 'Retirar')
    so.fechar()
  }

  // 4) O operador de estoque continua com o menu dele: Pedidos e Estoque, sem título.
  for (const host of ['app.hadken.com', 'gestaoestoque.com']) {
    const m = await montar(OPERADOR, { host })
    assert.deepEqual(m.mapa(), [[null, ['Pedidos', 'Estoque']]])
    m.fechar()
  }

  // 5) Abrir e fechar pelo título, também em Retirar: guarda no navegador, e a página atual reabre a seção dela.
  {
    localStorage.clear()
    const m = await montar(ADMIN)
    const retirar = () => m.blocos().at(-1)
    assert.equal(retirar().botao.getAttribute('aria-expanded'), 'true')
    retirar().botao.click()
    await m.esperar()
    assert.equal(retirar().aberto, false)
    assert.equal(retirar().botao.getAttribute('aria-expanded'), 'false')
    assert.equal(retirar().nota, 'Só administrador vê', 'a linha é do título: fica com a seção fechada')
    assert.deepEqual(JSON.parse(localStorage.getItem('davinci.sidebar.closed')), ['Retirar'])
    assert.ok(m.blocos().slice(0, -1).every((b) => b.aberto), 'as outras não mudam')
    m.caminho.path = '/logistica'
    await m.esperar()
    assert.equal(retirar().aberto, true, 'ir para a Logística reabre Retirar')
    assert.deepEqual(m.ativos(), ['Logística'])
    for (const [rota, item] of [['/notas-fiscais', 'Logística'], ['/app-uranyx/fila', 'App Uranyx'], ['/erp-produtos', 'Estoque'], ['/ouvidoria/robos', 'Robôs'], ['/ouvidoria/juridico', 'Jurídico'], ['/celulares', 'Celulares']]) {
      m.caminho.path = rota
      await m.esperar()
      assert.deepEqual(m.ativos(), [item], rota)
    }
    m.fechar()
    localStorage.clear()
  }

  // 6) Recolhido: só os ícones, na mesma ordem, com o nome na dica e sem títulos. No celular, o menu inteiro.
  {
    const m = await montar(ADMIN, { props: { collapsed: true } })
    assert.equal(m.el.querySelectorAll('nav button').length, 0)
    assert.ok(!m.el.textContent.includes('Só administrador vê'))
    assert.deepEqual([...m.el.querySelectorAll('nav a')].map((a) => a.title), [...DONO.flatMap((s) => s[1]), ...RETIRAR])
    m.fechar()
    const c = await montar(ADMIN, { props: { collapsed: true, mobile: true, mobileOpen: true } })
    assert.deepEqual(c.mapa(), [...DONO, ['Retirar', RETIRAR]])
    c.fechar()
  }

  // 7) As bolinhas continuam nos itens de antes: Contas e Cadastros (administrador), Tarefas (os outros).
  {
    const contagens = { '/api/tarefas/meu-pendente-count': 2, '/api/financeiro/contas/vencendo-count': 1 }
    const comPonto = (m) => [...m.el.querySelectorAll('nav a')].filter((a) => a.querySelector('.bg-red-500')).map((a) => a.textContent.trim())
    const adm = await montar(ADMIN, { contagens })
    assert.deepEqual(comPonto(adm), ['Contas', 'Cadastros'])
    adm.fechar()
    const ven = await montar(VENDAS, { contagens })
    assert.deepEqual(comPonto(ven), ['Tarefas'])
    ven.fechar()
  }

  console.log('menu-ordem-m960: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
