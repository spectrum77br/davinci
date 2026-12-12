// M-756 — a lista de plataformas só vale depois da hidratação (achado da M-764, 12/12/2026).
//
// O servidor desenha com a reserva (as 11 na ordem de antes). Se a lista lida do cadastro
// (reordenada ou renomeada) for aplicada ANTES de o Vue hidratar o HTML do servidor, ele corrige o
// texto mas não `class`/`title`, e a aba marcada ou a dica ficam erradas. Aqui o Vue hidrata de
// verdade num DOM falso (jsdom):
//   1) sem a espera: o defeito aparece (prova de que o teste enxerga o problema);
//   2) com o plugin plugins/plataformas-hidratacao.client.ts: a lista lida fica guardada, a
//      hidratação bate com o servidor e, no fim dela, a tela redesenha certa;
//   3) os outros caminhos: sem SSR, o plugin sem hidratação, erro no app, servidor, uma leitura só;
//   4) M-783: o PlataformaSimbolo (título dos grupos em Cadastros › Contas) de verdade, com o
//      AtendimentoIconePlataforma de verdade: o servidor desenha o desenho; a imagem enviada só
//      entra depois da hidratação, sem divergência.
// Rodar: cd apps/web && node tests/plataformas-hidratacao-m756.cjs
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')

// O DOM falso antes do Vue (o runtime-dom guarda o `document` ao carregar).
const dom = new JSDOM('<!doctype html><html><body></body></html>')
global.window = dom.window
global.document = dom.window.document
global.Node = dom.window.Node
global.Element = dom.window.Element
global.SVGElement = dom.window.SVGElement
global.HTMLElement = dom.window.HTMLElement

const { ler, transpile } = require('./topo-cadastros.cjs')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript } = require('vue/compiler-sfc')

const CODIGO = transpile(ler('composables/usePlataformas.ts'))
const PLUGIN = transpile(ler('plugins/plataformas-hidratacao.client.ts'))

// O cadastro reordenado e renomeado (Shopee em 1º; ML virou "Mercado Livre").
const DO_CADASTRO = [
  ['shopee', 'Shopee'], ['ml', 'Mercado Livre'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'],
  ['temu', 'Temu'], ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'],
  ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' }))

/** Um usePlataformas novo (estado do módulo zerado); `janela` = no navegador, com ou sem SSR. */
function modulo({ janela = true, ssr = true, buscar } = {}) {
  const m = {}
  let doc
  if (janela) {
    const d = new JSDOM(`<!doctype html><html><body>${ssr ? '<script type="application/json" id="__NUXT_DATA__" data-ssr="true">[]</script>' : ''}</body></html>`)
    doc = d.window.document
  }
  const fetches = { n: 0 }
  const g = { $fetch: (url) => { fetches.n++; assert.equal(url, '/api/plataformas'); return Promise.resolve(buscar ?? DO_CADASTRO) } }
  new Function('exports', 'require', 'window', 'document', 'globalThis', CODIGO)(
    m, (n) => (n === 'vue' ? Vue : require(n)), janela ? {} : undefined, doc, g,
  )
  return { m, fetches }
}

/** Roda o plugin com um nuxtApp de mentira; devolve os ganchos registrados. */
function plugin(m, isHydrating) {
  const ganchos = {}
  let fn
  new Function('exports', 'require', 'defineNuxtPlugin', PLUGIN)(
    {}, (n) => (n === '~/composables/usePlataformas' ? m : require(n)), (f) => { fn = f.setup; return f },
  )
  fn({ isHydrating, hooks: { hookOnce: (nome, g) => { ganchos[nome] = g } } })
  return ganchos
}

// Abas de plataforma como nas telas: a marcada (Shopee) tem classe própria; a dica é o nome.
const Abas = (m) => Vue.defineComponent({
  setup() {
    const p = m.usePlataformas()
    return () => Vue.h('nav', p.lista().map((x) =>
      Vue.h('a', { class: x.codigo === 'shopee' ? 'marcada' : 'aba', title: x.nome }, x.nome)))
  },
})
const ler_ = (el) => [...el.querySelectorAll('a')].slice(0, 2).map((a) => `${a.textContent}|${a.className}|${a.title}`)

/** Um .vue de verdade, compilado; `pecas` = o que ele importa. */
function sfc(rel, pecas = {}) {
  const { descriptor } = parse(ler(rel), { filename: rel })
  const mod = { exports: {} }
  const req = (n) => (n === 'vue' ? Vue : pecas[n] ?? require(n))
  new Function('require', 'module', 'exports', transpile(compileScript(descriptor, { id: rel, inlineTemplate: true }).content))(req, mod, mod.exports)
  return mod.exports.default
}
// O desenho também lê o cadastro (o nome para o leitor de tela, M-761): um por usePlataformas.
const Icone = (m) => sfc('components/AtendimentoIconePlataforma.vue', { '~/composables/usePlataformas': m })
// O título do grupo em Cadastros › Contas (M-782/M-783): símbolo + nome.
const Titulo = (m) => {
  const Simbolo = sfc('components/PlataformaSimbolo.vue', { '~/composables/usePlataformas': m })
  return Vue.defineComponent({
    setup() {
      const p = m.usePlataformas()
      return () => Vue.h('h3', [Vue.h(Simbolo, { plataforma: 'ml', tamanho: 16, decorativo: true }), Vue.h('span', p.nome('ml'))])
    },
  })
}

async function hidratar(m, Comp = Abas) {
  const servidor = modulo({ janela: false }).m // o servidor: sempre a reserva
  const ssr = Vue.createSSRApp(Comp(servidor))
  ssr.component('AtendimentoIconePlataforma', Icone(servidor))
  const html = await renderToString(ssr)
  const el = document.createElement('div')
  el.innerHTML = html
  document.body.appendChild(el)
  const avisos = []
  const app = Vue.createSSRApp(Comp(m))
  app.component('AtendimentoIconePlataforma', Icone(m))
  app.config.warnHandler = (msg) => avisos.push(msg)
  const errou = console.error
  console.error = (...a) => avisos.push(a.join(' '))
  try { app.mount(el) } finally { console.error = errou }
  return { el, avisos, html }
}

;(async () => {
  // ─── 1) Sem a espera (o plugin disse "não hidrata"): o defeito da M-764 aparece.
  {
    const { m } = modulo()
    m.hidratacaoTerminou()
    await m.carregarPlataformas(true)
    assert.equal(m.usePlataformas().lista()[0].codigo, 'shopee', 'a lista lida valeu antes da hidratação')
    const { el, avisos } = await hidratar(m)
    assert.ok(avisos.some((a) => /mismatch/i.test(a)), 'o Vue acusa a divergência')
    // O texto foi corrigido, mas a classe e a dica ficaram as do servidor: a 1ª aba diz "Shopee",
    // mas não está marcada e a dica diz "ML".
    assert.deepEqual(ler_(el), ['Shopee|aba|ML', 'Mercado Livre|marcada|Shopee'], 'o defeito: classe e dica erradas')
    el.remove()
  }

  // ─── 2) Com o plugin: a lista lida espera a hidratação e depois vale.
  {
    const { m, fetches } = modulo()
    const vistos = []
    m.aoMudarPlataformas((l) => vistos.push(l.map((x) => x.codigo).join()))
    // A leitura chega ANTES até do plugin (fase "antes", página do servidor): fica guardada.
    await m.carregarPlataformas()
    assert.equal(fetches.n, 1)
    assert.equal(m.usePlataformas().lista()[0].codigo, 'ml', 'ainda a reserva')
    assert.equal(m.usePlataformas().carregado.value, false)
    const ganchos = plugin(m, true)
    assert.deepEqual(Object.keys(ganchos).sort(), ['app:error', 'app:suspense:resolve'])
    // Durante a hidratação, outra tela pede a lista: não lê de novo (a guardada conta como lida).
    await m.carregarPlataformas()
    assert.equal(fetches.n, 1, 'uma leitura só')
    const { el, avisos } = await hidratar(m)
    assert.deepEqual(avisos.filter((a) => /mismatch/i.test(a)), [], 'a hidratação bate com o servidor')
    assert.deepEqual(ler_(el), ['ML|aba|ML', 'Shopee|marcada|Shopee'], 'igual ao servidor')
    // Fim da hidratação (Nuxt: app:suspense:resolve): a lista do cadastro vale e a tela redesenha.
    ganchos['app:suspense:resolve']()
    await Vue.nextTick()
    assert.equal(m.usePlataformas().carregado.value, true)
    assert.equal(m.usePlataformas().nome('ml'), 'Mercado Livre')
    assert.deepEqual(ler_(el), ['Shopee|marcada|Shopee', 'Mercado Livre|aba|Mercado Livre'], 'aba marcada e dica certas')
    assert.equal(vistos.at(-1).split(',')[0], 'shopee', 'useMarketplaces (ouvinte) recebeu a lista nova')
    // Depois da hidratação, aplicar vale na hora (o cadastro muda e as telas acompanham).
    assert.equal(m.aplicarPlataformas(DO_CADASTRO.slice().reverse().map((p, i) => ({ ...p, ordem: i + 1 }))), true)
    assert.equal(m.usePlataformas().lista()[0].codigo, 'site')
    await Vue.nextTick()
    assert.equal(el.querySelector('a').textContent, 'Site')
    el.remove()
  }

  // ─── 3) Os outros caminhos.
  // Sem SSR (página montada só no navegador): vale na hora, mesmo antes do plugin.
  {
    const { m } = modulo({ ssr: false })
    assert.equal(m.aplicarPlataformas(DO_CADASTRO), true)
    assert.equal(m.usePlataformas().lista()[0].codigo, 'shopee')
  }
  // Por segurança, se o plugin vir um app que não hidrata (o Nuxt sempre começa hidratando no
  // navegador): solta o que estava guardado.
  {
    const { m } = modulo()
    m.aplicarPlataformas(DO_CADASTRO)
    assert.equal(m.usePlataformas().lista()[0].codigo, 'ml', 'guardada (página do servidor, plugin ainda não rodou)')
    assert.deepEqual(plugin(m, false), {}, 'sem ganchos')
    assert.equal(m.usePlataformas().lista()[0].codigo, 'shopee', 'valeu')
  }
  // Erro no app durante a hidratação (Nuxt: app:error): solta também, para não ficar na reserva.
  {
    const { m } = modulo()
    const ganchos = plugin(m, true)
    m.aplicarPlataformas(DO_CADASTRO)
    assert.equal(m.usePlataformas().lista()[0].codigo, 'ml')
    ganchos['app:error']()
    assert.equal(m.usePlataformas().lista()[0].codigo, 'shopee')
    ganchos['app:suspense:resolve']() // chamar os dois não estraga
    assert.equal(m.usePlataformas().lista()[0].codigo, 'shopee')
  }
  // Inválido continua recusado (e não apaga a guardada).
  {
    const { m } = modulo()
    const ganchos = plugin(m, true)
    m.aplicarPlataformas(DO_CADASTRO)
    assert.equal(m.aplicarPlataformas([]), false)
    assert.equal(m.aplicarPlataformas('x'), false)
    ganchos['app:suspense:resolve']()
    assert.equal(m.usePlataformas().lista()[0].codigo, 'shopee')
  }
  // No servidor (sem window): nunca segura (e carregar não lê nada).
  {
    const { m, fetches } = modulo({ janela: false })
    await m.carregarPlataformas(true)
    assert.equal(fetches.n, 0)
    assert.equal(m.aplicarPlataformas(DO_CADASTRO), true)
    assert.equal(m.usePlataformas().lista()[0].codigo, 'shopee')
  }

  // ─── 4) M-783: o símbolo enviado (imagem) no título dos grupos de Contas.
  const COM_SIMBOLO = DO_CADASTRO.map((p) => (p.codigo === 'ml' ? { ...p, simbolo: '/api/plataformas/ml/simbolo?v=1' } : p))
  {
    // Sem a espera: o Vue acusa a divergência (o servidor desenhou o desenho; o navegador quer a imagem).
    const { m } = modulo({ buscar: COM_SIMBOLO })
    m.hidratacaoTerminou()
    await m.carregarPlataformas(true)
    const { el, avisos, html } = await hidratar(m, Titulo)
    assert.match(html, /<svg/, 'o servidor desenha o desenho')
    assert.doesNotMatch(html, /<img/)
    assert.ok(avisos.some((a) => /mismatch/i.test(a)), 'sem a espera: divergência')
    el.remove()
  }
  {
    // Com o plugin: a hidratação bate (desenho); no fim dela, entra a imagem e o nome do cadastro.
    const { m } = modulo({ buscar: COM_SIMBOLO })
    const ganchos = plugin(m, true)
    await m.carregarPlataformas()
    const { el, avisos } = await hidratar(m, Titulo)
    assert.deepEqual(avisos.filter((a) => /mismatch/i.test(a)), [], 'a hidratação bate com o servidor')
    assert.ok(el.querySelector('svg'), 'ainda o desenho')
    assert.equal(el.querySelector('img'), null)
    assert.equal(el.querySelector('span').textContent, 'ML')
    ganchos['app:suspense:resolve']()
    await Vue.nextTick()
    const img = el.querySelector('img[data-simbolo="imagem"]')
    assert.ok(img, 'a imagem enviada entrou')
    assert.equal(img.getAttribute('src'), '/api/plataformas/ml/simbolo?v=1')
    assert.equal(img.getAttribute('aria-hidden'), 'true')
    assert.equal(el.querySelector('svg'), null, 'o desenho saiu')
    assert.equal(el.querySelector('span').textContent, 'Mercado Livre')
    el.remove()
  }

  // ─── 5) As telas que copiavam a lista na abertura (com a espera, a cópia seria sempre a reserva)
  // passam a acompanhá-la: o filtro de Empresas e a largura/colspan de Cadastros › Lojas.
  {
    const emp = ler('pages/companies/index.vue')
    assert.match(emp, /const marketplaceOptions = computed\(\(\) => \[\.\.\.MARKETPLACES\]/)
    const lojas = ler('pages/cadastros/lojas.vue')
    assert.match(lojas, /const larguraTabela = computed\(\(\) =>[\s\S]{0,140}MARKETPLACES\.length/)
    assert.match(lojas, /const colunas = computed\(\(\) => 4 \+ MARKETPLACES\.length\)/)
    // E o que o computed faz: a 12ª plataforma entra na conta assim que a lista chega.
    const { m } = modulo({ janela: false })
    const mk = {}
    new Function('exports', 'require', transpile(ler('composables/useMarketplaces.ts')))(mk, (n) => (n === 'vue' ? Vue : n === '~/composables/usePlataformas' ? m : require(n)))
    const colunas = Vue.computed(() => 4 + mk.MARKETPLACES.length)
    assert.equal(colunas.value, 15)
    m.aplicarPlataformas([...DO_CADASTRO, { codigo: 'mercadopago', nome: 'Mercado Pago', ordem: 12, simbolo: '' }])
    assert.equal(colunas.value, 16, 'acompanha a lista')
  }

  // O plugin é só do navegador (.client) e importa do composable.
  const src = ler('plugins/plataformas-hidratacao.client.ts')
  assert.match(src, /from '~\/composables\/usePlataformas'/)
  assert.match(src, /hookOnce\('app:suspense:resolve'/)
  assert.match(src, /enforce: 'pre'/, 'registra o gancho antes dos outros plugins')

  console.log('ok — plataformas-hidratacao-m756')
})().catch((e) => { console.error(e); process.exit(1) })
