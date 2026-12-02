// Run from apps/web: node tests/cadastros-grupo-sfc.cjs
// M-148 (Harry 28/11/2026): "Cadastros" vira grupo, como Integrações — a segunda fileira com 11
// sub-abas em A–Z, cada uma em /cadastros/<sub-aba>. M-172 (29/11/2026): a 12ª, Pedidos transições
// (pages/cadastro-pedidos-transicoes.vue, com a permissão de Produtos), entre Marcas e Produtos
// categoria. M-208 (01/12/2026): a 13ª e a 14ª, Produtos composição e Produtos modelo
// (pages/cadastro-produtos.vue), depois de Produtos categoria e de Produtos cor. Trava:
//  - lib/navGroups: as 14 sub-abas com nome, ordem (localeCompare pt-BR), caminho e permissão (a
//    da tela de onde vieram); Marcas, Redes Sociais, Produtos e Centro de custo fora da primeira
//    fileira; a aba Cadastros leva à primeira sub-aba que a pessoa vê e nenhuma sub-aba abre para
//    quem não via a tela de antes;
//  - os endereços antigos: /marcas, /redes-sociais, /cadastro-centro-custo e /cadastro-produtos
//    (nuxt.config.ts) e /cadastros (pages/cadastros/index.vue, como o clique em Cadastros);
//  - a segunda fileira (components/CadastrosSubAbas.vue) no desenho da primeira (RouteTabs sem
//    `sub`), logo abaixo dela em todas as telas do grupo;
//  - Lojas e-mail / celular / servidor (pages/cadastros/lojas.vue, setup de verdade com API falsa
//    e HTML de SSR): só as linhas do tipo da sub-aba, sem a coluna Tipo; barra "N cadastro(s)" |
//    busca "código / ID" | Atualizar | + Novo cadastro (já no tipo da sub-aba); sem "todos tipos",
//    a caixa "provedor" e a opção "domínio"; letras do padrão; plataformas com a mesma largura;
//  - os nomes do Histórico para os caminhos novos.
// Cadastros › Produtos (as cinco sub-abas de produtos), Centro de custo e Pedidos transições têm os
// testes deles (cadastro-produtos-sfc.cjs, cadastro-centro-custo-sfc.cjs,
// cadastro-pedidos-transicoes-sfc.cjs). Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const nav = requerer('~/lib/navGroups')
const { MARKETPLACES } = requerer('~/composables/useMarketplaces')
const v = { view: true }
const P = (o) => ({ status: 'active', ...o })
const rotulos = (tabs) => tabs.map((t) => t.label)
const tos = (tabs) => tabs.map((t) => t.to)

// ═══════════════════════════════════════════════ lib/navGroups
const SUBABAS = [
  ['Categoria de venda', '/cadastros/categoria-venda', 'cadastro_produtos'],
  ['Centro de custo', '/cadastros/centro-custo', 'cadastro_produtos'],
  ['Contas celular', '/cadastros/lojas-celular', 'cadastro'],
  ['Contas e-mail', '/cadastros/lojas-email', 'cadastro'],
  ['Contas servidor', '/cadastros/lojas-servidor', 'cadastro'],
  ['Marcas', '/cadastros/marcas', 'marcas'],
  ['Pedidos transições', '/cadastros/pedidos-transicoes', 'cadastro_produtos'],
  ['Produtos categoria', '/cadastros/produtos-categoria', 'cadastro_produtos'],
  ['Produtos composição', '/cadastros/produtos-composicao', 'cadastro_produtos'],
  ['Produtos condições', '/cadastros/produtos-condicoes', 'cadastro_produtos'],
  ['Produtos cor', '/cadastros/produtos-cor', 'cadastro_produtos'],
  ['Produtos modelo', '/cadastros/produtos-modelo', 'cadastro_produtos'],
  ['Redes sociais', '/cadastros/redes-sociais', 'redes_sociais'],
  ['Tag de envio', '/cadastros/tag-envio', 'cadastro_produtos'],
]
{
  // Nomes e ordem exatos do pedido, que é a A–Z (localeCompare pt-BR); cada sub-aba com caminho
  // próprio (nunca /cadastros puro) e a permissão da tela de onde veio.
  assert.deepEqual(nav.TABS_CADASTROS_GRUPO.map((t) => [t.label, t.to, t.resource]), SUBABAS)
  const nomes = SUBABAS.map(([n]) => n)
  assert.deepEqual([...nomes].sort((a, b) => a.localeCompare(b, 'pt-BR')), nomes, 'A–Z')
  assert.ok(nav.TABS_CADASTROS_GRUPO.every((t) => !t.adminOnly && !t.abas && t.to !== '/cadastros'))
  // Aba nova em qualquer posição da lista entra no lugar da A–Z (a lista é ordenada na hora).
  assert.match(ler('../lib/navGroups.ts'), /export const TABS_CADASTROS_GRUPO: RouteTab\[\] = abasEmOrdemAZ\(\[/)

  // A primeira fileira: sem Marcas, Redes Sociais, Produtos e Centro de custo; a aba Cadastros é
  // o grupo (como Integrações).
  for (const fora of ['Marcas', 'Redes Sociais', 'Redes sociais', 'Produtos', 'Centro de custo']) {
    assert.ok(!rotulos(nav.TABS_CADASTROS).includes(fora), `${fora} saiu da primeira fileira`)
  }
  const cadastros = nav.TABS_CADASTROS.find((t) => t.label === 'Cadastros')
  assert.equal(cadastros.abas, nav.TABS_CADASTROS_GRUPO)
  assert.equal(cadastros.resource, undefined, 'a permissão é a de cada sub-aba')
  assert.deepEqual(nav.tabRoutes(cadastros), SUBABAS.map(([, to]) => to), 'marcada em todas as sub-abas')

  // O clique em Cadastros: a primeira sub-aba que a pessoa vê.
  const aba = (u) => nav.allowedTabs(nav.TABS_CADASTROS, u).find((t) => t.label === 'Cadastros')
  const ADMIN = P({ role: 'admin' })
  assert.equal(aba(ADMIN).to, '/cadastros/categoria-venda', 'administrador: Categoria de venda')
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, ADMIN)), nomes, 'administrador vê as 14')
  const casos = [
    // [permissões, sub-abas que vê]
    [{ cadastro: v }, ['Contas celular', 'Contas e-mail', 'Contas servidor']],
    [{ cadastro_produtos: v }, ['Categoria de venda', 'Centro de custo', 'Pedidos transições', 'Produtos categoria', 'Produtos composição', 'Produtos condições', 'Produtos cor', 'Produtos modelo', 'Tag de envio']],
    [{ marcas: v }, ['Marcas']],
    [{ redes_sociais: v }, ['Redes sociais']],
    [{ marcas: v, redes_sociais: v }, ['Marcas', 'Redes sociais']],
    // quem não via nenhuma das telas de antes não ganha sub-aba (nem com outras de Cadastros)
    [{ lojas_info: v, empresa: v, segmentos: v, email_padroes: v, integracoes: v }, []],
    // "edit" sem "view" não abre (mesma regra do useCan)
    [{ cadastro: { edit: true } }, []],
  ]
  for (const [permissions, esperado] of casos) {
    const u = P({ role: 'user', permissions })
    assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u)), esperado, JSON.stringify(permissions))
    if (esperado.length) assert.equal(aba(u).to, SUBABAS.find(([n]) => n === esperado[0])[1], 'leva à primeira que vê')
    else assert.equal(aba(u), undefined, 'sem nenhuma, sem a aba Cadastros')
  }
}

// ═══════════════════════════════════════════════ endereços antigos e caminhos novos
{
  const cfg = ler('../nuxt.config.ts')
  for (const [antigo, novo] of [
    ['/marcas', '/cadastros/marcas'],
    ['/redes-sociais', '/cadastros/redes-sociais'],
    ['/cadastro-centro-custo', '/cadastros/centro-custo'],
    ['/cadastro-produtos', '/cadastros/produtos-categoria'],
  ]) assert.ok(cfg.includes(`    '${antigo}': { redirect: '${novo}' },`), `${antigo} → ${novo}`)
  assert.doesNotMatch(cfg, /'\/cadastros': \{ redirect/, '/cadastros depende de quem entra: é página')

  // As telas que já existiam ficam no mesmo arquivo, no caminho novo, com a permissão de antes
  // e as duas fileiras (a do grupo logo abaixo da primeira).
  for (const [arquivo, caminho, recurso] of [
    ['marcas.vue', '/cadastros/marcas', 'marcas'],
    ['redes-sociais.vue', '/cadastros/redes-sociais', 'redes_sociais'],
    ['cadastro-centro-custo.vue', '/cadastros/centro-custo', 'cadastro_produtos'],
    // M-172: a tela nova, no mesmo formato.
    ['cadastro-pedidos-transicoes.vue', '/cadastros/pedidos-transicoes', 'cadastro_produtos'],
  ]) {
    const s = ler(`../pages/${arquivo}`)
    assert.match(s, new RegExp(`definePageMeta\\(\\{[\\s\\S]{0,250}path: '${caminho.replace(/\//g, '\\/')}',\\s*middleware: \\['permission'\\],\\s*permission: \\{ resource: '${recurso}', action: 'view' \\},\\s*\\}\\)`), arquivo)
    assert.match(s, /<RouteTabs :tabs="TABS_CADASTROS" \/>\s*<CadastrosSubAbas \/>/, `${arquivo}: as duas fileiras`)
  }
  assert.match(ler('../pages/cadastro-produtos.vue'), /<RouteTabs :tabs="TABS_CADASTROS" \/>\s*<CadastrosSubAbas \/>/)

  // O vue-router de verdade com o caminho de cada página (definePageMeta.path; /cadastros é o
  // index): cada uma das 14 sub-abas abre exatamente uma página, com o :aba certo, e caminho
  // inventado não abre nenhuma.
  const { createRouter, createMemoryHistory } = require('vue-router')
  const caminhoDe = (arquivo) => /definePageMeta\(\{[\s\S]*?\bpath: '([^']+)'/.exec(ler(`../pages/${arquivo}`))?.[1]
  const paginas = ['cadastros/lojas.vue', 'cadastro-produtos.vue', 'marcas.vue', 'redes-sociais.vue', 'cadastro-centro-custo.vue', 'cadastro-pedidos-transicoes.vue']
  const rotas = [
    { path: '/cadastros', name: 'cadastros/index.vue', component: {} },
    ...paginas.map((arquivo) => ({ path: caminhoDe(arquivo), name: arquivo, component: {} })),
  ]
  assert.equal(caminhoDe('cadastros/index.vue'), undefined, '/cadastros: o caminho do arquivo')
  const router = createRouter({ history: createMemoryHistory(), routes: rotas })
  const abre = (to) => router.resolve(to).matched.map((m) => m.name)
  const esperado = {
    'cadastros/lojas.vue': ['/cadastros/lojas-celular', '/cadastros/lojas-email', '/cadastros/lojas-servidor'],
    'cadastro-produtos.vue': ['/cadastros/categoria-venda', '/cadastros/produtos-categoria', '/cadastros/produtos-composicao', '/cadastros/produtos-condicoes', '/cadastros/produtos-cor', '/cadastros/produtos-modelo', '/cadastros/tag-envio'],
    'marcas.vue': ['/cadastros/marcas'],
    'redes-sociais.vue': ['/cadastros/redes-sociais'],
    'cadastro-centro-custo.vue': ['/cadastros/centro-custo'],
    'cadastro-pedidos-transicoes.vue': ['/cadastros/pedidos-transicoes'],
  }
  assert.deepEqual(Object.values(esperado).flat().sort(), SUBABAS.map(([, to]) => to).sort(), 'as 14, cada uma numa página')
  for (const [arquivo, tos] of Object.entries(esperado)) {
    for (const to of tos) {
      assert.deepEqual(abre(to), [arquivo], to)
      // as páginas de várias sub-abas sabem qual pelo :aba
      if (tos.length > 1) assert.equal(router.resolve(to).params.aba, to.split('/').pop())
    }
  }
  assert.deepEqual(abre('/cadastros'), ['cadastros/index.vue'])
  const avisar = console.warn
  console.warn = () => {} // o vue-router avisa "No match found" — é o que se espera aqui
  try {
    for (const nada of ['/cadastros/lojas', '/cadastros/lojas-dominio', '/cadastros/produtos', '/cadastros/x', '/marcas', '/cadastro-produtos', '/cadastro-pedidos-transicoes', '/cadastros/pedidos']) {
      assert.deepEqual(abre(nada), [], `${nada}: nenhuma página (os antigos vão pelo redirect)`)
    }
  } finally {
    console.warn = avisar
  }
  // As outras telas de Cadastros (Empresas, Lojas, Integrações…) seguem só com a primeira fileira.
  for (const p of ['store-info.vue', 'companies/index.vue', 'email-padroes.vue', 'integrations.vue', 'envios-threema.vue']) {
    assert.doesNotMatch(ler(`../pages/${p}`), /CadastrosSubAbas/, p)
  }

  // A segunda fileira: o RouteTabs no desenho da primeira (sem `sub`, que é o das abas de
  // Integrações), com as 14 sub-abas.
  const sub = ler('../components/CadastrosSubAbas.vue')
  assert.match(sub, /import \{ TABS_CADASTROS_GRUPO \} from '~\/lib\/navGroups'/)
  assert.match(sub, /<RouteTabs :tabs="TABS_CADASTROS_GRUPO" aria-label="Sub-abas de Cadastros" data-subabas-cadastros \/>/)
  const subTpl = parse(sub).descriptor.template.content
  assert.equal((subTpl.match(/<RouteTabs\b[^>]*>/g) || []).length, 1)
  assert.doesNotMatch(subTpl.match(/<RouteTabs\b[^>]*>/)[0], /\ssub[\s/>]/, 'sem o `sub` do RouteTabs')
  for (const p of ['integrations.vue', 'sincronizacoes.vue', 'alertas.vue', 'historico.vue']) {
    assert.match(ler(`../pages/${p}`), /<RouteTabs :tabs="TABS_INTEGRACOES" sub \/>/, `${p}: o sub de Integrações não mudou`)
  }

  // Histórico: o nome de cada sub-aba (prefixo mais longo vence o "/cadastros" de antes).
  const nomes = ler('../../api/app/historico/nomes.py')
  for (const [nome, to] of SUBABAS) {
    assert.ok(nomes.includes(`    "${to}": "Cadastros › ${nome}",`), `nomes.py: ${to}`)
  }
  for (const antigo of ['/cadastros', '/marcas', '/redes-sociais', '/cadastro-produtos', '/cadastro-centro-custo']) {
    assert.ok(nomes.includes(`    "${antigo}": "Cadastros › `), `nomes.py: ${antigo} fica para os registros antigos`)
  }
}

// ═══════════════════════════════════════════════ /cadastros (pages/cadastros/index.vue)
{
  const { descriptor } = parse(ler('../pages/cadastros/index.vue'))
  const src = descriptor.scriptSetup.content
  assert.match(src, /import \{ allowedTabs, TABS_CADASTROS_GRUPO \} from '~\/lib\/navGroups'/)
  // O middleware de verdade, com navigateTo e o usuário falsos.
  const meta = src.slice(src.indexOf('definePageMeta('))
  let capturado = null
  new Function('definePageMeta', 'allowedTabs', 'TABS_CADASTROS_GRUPO', 'useAuthStore', 'navigateTo', transpile(meta))(
    (m) => { capturado = m }, nav.allowedTabs, nav.TABS_CADASTROS_GRUPO, () => ({ user: usuario }),
    (alvo, opts) => ({ alvo, opts }),
  )
  var usuario = null
  const [mw] = capturado.middleware
  const ir = (u, to = { query: {}, hash: '' }) => { usuario = u; return mw(to) }
  assert.deepEqual(ir(P({ role: 'admin' }), { query: { x: '1' }, hash: '#a' }), {
    alvo: { path: '/cadastros/categoria-venda', query: { x: '1' }, hash: '#a' }, opts: { replace: true },
  }, 'admin: Categoria de venda, com a query')
  assert.equal(ir(P({ role: 'user', permissions: { cadastro: v } })).alvo.path, '/cadastros/lojas-celular', 'quem via a tela Cadastros: Lojas celular')
  assert.equal(ir(P({ role: 'user', permissions: { redes_sociais: v } })).alvo.path, '/cadastros/redes-sociais')
  assert.equal(ir(P({ role: 'user', permissions: { lojas_info: v } })).alvo, '/403', 'sem nenhuma sub-aba: 403, como o middleware permission')
  assert.doesNotMatch(src, /permission:/, 'a trava é a de cada sub-aba')
}

// ═══════════════════════════════════════════════ Lojas e-mail / celular / servidor
const LOJAS = '../pages/cadastros/lojas.vue'
const lojasFonte = ler(LOJAS)
const { descriptor: lojasSfc, errors: lojasErros } = parse(lojasFonte, { filename: LOJAS })
assert.deepEqual(lojasErros, [])
const lojasTpl = lojasSfc.template.content
{
  const s = lojasSfc.scriptSetup.content
  assert.match(s, /definePageMeta\(\{\s*path: '\/cadastros\/:aba\(lojas-email\|lojas-celular\|lojas-servidor\)',\s*middleware: \['permission'\],\s*permission: \{ resource: 'cadastro', action: 'view' \},\s*\}\)/, 'a permissão da tela Cadastros de antes')
  assert.match(s, /const TIPOS = \['fone', 'email', 'servidor'\]/, 'sem "domínio" no Tipo')
  assert.doesNotMatch(lojasTpl, /todos tipos|placeholder="provedor"|filterTipo|filterProvedor|dominio/, 'saíram "todos tipos", a caixa "provedor" e "domínio"')
  assert.doesNotMatch(lojasTpl, /recarregar/, '"recarregar" virou "Atualizar"')
  assert.match(lojasTpl, /<RouteTabs :tabs="TABS_CADASTROS" \/>\s*<CadastrosSubAbas \/>\s*<PageHeader :title="titulo">/)
  // A barra: N cadastro(s) | busca | Atualizar | + Novo cadastro, no padrão da Tabela de Preços.
  const barra = lojasTpl.slice(lojasTpl.indexOf('data-barra-lojas'), lojasTpl.indexOf('</template>', lojasTpl.indexOf('data-barra-lojas')))
  const ordem = ['data-contador', 'placeholder="código / ID"', '> Atualizar', '> Novo cadastro'].map((t) => barra.indexOf(t))
  assert.ok(ordem.every((i, k) => i > 0 && (k === 0 || i > ordem[k - 1])), 'N cadastro(s), busca, Atualizar, + Novo cadastro')
  assert.match(barra, /<span class="text-xs text-muted-foreground whitespace-nowrap" data-contador>\{\{ contador \}\}<\/span>/, 'contador 12px cinza')
  assert.match(barra, /class="h-7 w-56 rounded border border-input bg-background px-2 py-0 text-sm"/, 'busca 28px, letra 14px')
  assert.match(barra, /<button class="btn btn-sm btn-ghost h-7 py-0" :disabled="loading" data-acao="atualizar" @click="refresh">/)
  assert.match(barra, /<button v-if="canEdit" class="btn btn-sm btn-primary h-7 py-0" data-acao="novo-cadastro" @click="abrirNovo">\s*<Plus /)
  assert.doesNotMatch(barra, /<Button\b|<Input\b|<select/, 'só botões e busca do padrão')
  // Tabela (M-241, 02/12/2026): no padrão do tema (.tabela-padrao) — cabeçalho e linha com o mouse
  // na cor do tema, células 12px/400 pretas na letra do sistema (Código também, sem mono), sem
  // linha vertical; linhas h-8; uma moldura só, por fora (0,75px, raio 4px).
  const ths = [...lojasTpl.matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)]
  assert.deepEqual(ths.map((m) => m[1].trim()), ['Provedor', 'Código', 'ID', '{{ MARKETPLACE_SHORT[mk] }}', 'Ações'], 'sem a coluna Tipo')
  for (const m of ths) assert.match(m[0], /class="px-2 py-2"/, 'cabeçalho só com o recuo (letra e cor da classe comum)')
  assert.match(lojasTpl, /<thead class="sticky top-0 z-10">/)
  assert.match(lojasTpl, /<div class="rounded border-\[0\.75px\] overflow-auto max-h-\[calc\(100vh-220px\)\]">/)
  assert.match(lojasTpl, /<tr v-for="row in filteredRows"[^>]*class="h-8"/)
  const corpoLojas = lojasTpl.slice(lojasTpl.indexOf('<tbody>'), lojasTpl.indexOf('</tbody>'))
  for (const td of corpoLojas.match(/<td\b[^>]*>/g)) {
    assert.doesNotMatch(td, /border|font-mono|text-left|text-right|hover:/, `sem borda, mono nem alinhamento próprios: ${td}`)
  }
  assert.doesNotMatch(corpoLojas, /font-mono/, 'Código na letra do sistema')
  assert.match(lojasTpl, /<td :colspan="colunas"[^>]*>Nenhum cadastro\.<\/td>/)
  // As plataformas com a mesma largura: table-fixed + colgroup com a mesma coluna para todas.
  assert.match(lojasTpl, /<table class="tabela-padrao w-full table-fixed text-sm border-collapse" :style="\{ minWidth: `\$\{larguraTabela\}px` \}">/)
  assert.match(lojasTpl, /<col v-for="mk in MARKETPLACES" :key="mk" :style="\{ width: `\$\{LARGURAS\.plataforma\}px` \}" data-coluna="plataforma" \/>/)
}

// O setup de verdade fora de um app e o HTML de um app SSR com o MESMO estado.
const PageHeader = (() => {
  const { descriptor } = parse(ler('../components/PageHeader.vue'))
  const script = compileScript(descriptor, { id: 'ph', inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return mod.exports.default
})()
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const tirarTags = (html) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()

const loja = (id, apelido, marketplace) => ({ id, company_id: `co-${id}`, marketplace, apelido_override: null, status: 'active' })
const celula = (id, apelido) => ({ store_id: id, alias: null, company_apelido: apelido, store_status: 'active' })
const linha = (id, tipo, codigo, extra = {}) => ({
  cadastro: { id, tipo, provedor: null, responsavel_id: null, codigo, label: null, status: 'ativo', obs: null, raw_links: {}, ...extra },
  cells: {},
})
const GRID = {
  marketplaces: MARKETPLACES,
  rows: [
    linha('d1', 'dominio', 'marca.com.br'),
    { ...linha('e1', 'email', 'sac@marca.com.br', { label: 'E-001' }), cells: { ml: [celula('s1', 'KIA'), celula('s2', 'ATLAS')] } },
    linha('e2', 'email', 'vendas@marca.com.br', { label: 'E-002' }),
    linha('f1', 'fone', '11987654321', { provedor: 'tim', label: 'C-01' }),
    linha('f2', 'fone', '11912345678', { provedor: 'vivo', label: 'C-02' }),
    linha('f3', 'fone', '11900000000', { provedor: 'tim', label: 'C-03' }),
    linha('v1', 'servidor', '101', { label: 'Atv 101' }),
  ],
}

async function lojas({ aba = 'lojas-email', role = 'admin', permissions = {}, respostas = {} } = {}) {
  const script = compileScript(lojasSfc, { id: 'lojas' })
  const tpl = compileTemplate({ source: lojasTpl, filename: LOJAS, id: 'lojas', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(tpl.errors, [])
  const calls = []
  const user = { role, permissions }
  const g = {
    definePageMeta: () => {},
    useRoute: () => ({ params: { aba } }),
    useCan: (recurso, acao) => Vue.computed(() => user.role === 'admin' || user.permissions?.[recurso]?.[acao] === true),
    useApi: () => ({
      api: async (url, opts = {}) => {
        calls.push({ url, method: opts.method || 'GET', body: opts.body })
        const r = respostas[`${opts.method || 'GET'} ${url}`]
        if (r !== undefined) return typeof r === 'function' ? r(opts) : r
        if (url === '/api/cadastros/grid') return structuredClone(GRID)
        if (url === '/api/stores') return [loja('s1', 'KIA', 'ml'), loja('s2', 'ATLAS', 'ml')]
        if (url === '/api/companies') return [{ id: 'co-s1', apelido: 'KIA', razao_social: 'Kia' }, { id: 'co-s2', apelido: 'ATLAS', razao_social: 'Atlas' }]
        return {}
      },
    }),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const app = (raiz) => {
    const a = Vue.createSSRApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(raiz) }) })
    a.config.warnHandler = () => {}
    a.component('PageHeader', PageHeader)
    for (const n of ['RouteTabs', 'CadastrosSubAbas', 'Button', 'Input', 'Label']) {
      a.component(n, { inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('span', { 'data-stub': n }, slots.default?.()) })
    }
    return a
  }
  // O setup tem `await refresh()` no topo: roda uma vez dentro de um app (Suspense) e guarda o
  // estado; cada html() desenha de novo com esse mesmo estado.
  let bruto = null
  await renderToString(app({ ...comp, render: tmod.exports.render, async setup(props, ctx) { bruto = await comp.setup(props, ctx); return bruto } }))
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  const html = async () => semComentarios(await renderToString(app(filho)))
  return { estado, calls, html }
}

;(async () => {
  // Cada sub-aba: só as linhas do tipo dela (domínio em nenhuma), título = nome da sub-aba.
  for (const [aba, titulo, codigos] of [
    ['lojas-email', 'Contas e-mail', ['sac@marca.com.br', 'vendas@marca.com.br']],
    ['lojas-celular', 'Contas celular', ['11987654321', '11912345678', '11900000000']],
    ['lojas-servidor', 'Contas servidor', ['101']],
  ]) {
    const { estado, calls, html } = await lojas({ aba })
    assert.deepEqual(calls.map((c) => c.url), ['/api/cadastros/grid', '/api/stores', '/api/companies'], 'os mesmos pedidos de antes')
    assert.equal(estado.titulo, titulo)
    assert.deepEqual(estado.filteredRows.map((r) => r.cadastro.codigo), codigos)
    assert.equal(estado.contador, `${codigos.length} ${codigos.length === 1 ? 'cadastro' : 'cadastros'}`)
    const h = await html()
    assert.match(h, new RegExp(`<h1 class="page-header-title text-xl sm:text-\\[22px\\] font-semibold[^"]*">${titulo}</h1>`), 'título 22px/600')
    assert.ok(!h.includes('marca.com.br<') || aba === 'lojas-email', 'domínio fora')
    assert.doesNotMatch(h, />Tipo</, 'sem a coluna Tipo')
    assert.match(h, /data-contador>(\d+) cadastros?<\/span>/)
    for (const c of codigos) assert.ok(h.includes(`>${c}</span>`), c)
    assert.ok(!h.includes('>marca.com.br</span>'), 'o cadastro de domínio não aparece')
  }
  // Celular: o Provedor fica (tim, vivo) e as 11 plataformas têm a mesma largura.
  {
    const { estado, html } = await lojas({ aba: 'lojas-celular' })
    const h = await html()
    assert.ok(h.includes('>tim</span>') && h.includes('>vivo</span>'))
    const cols = [...h.matchAll(/<col style="width:(\d+)px;?"( data-coluna="plataforma")?>/g)]
    const plataformas = cols.filter((m) => m[2]).map((m) => m[1])
    assert.equal(plataformas.length, MARKETPLACES.length)
    assert.ok(plataformas.every((w) => w === '110'), 'mesma largura')
    assert.equal(estado.colunas, 3 + MARKETPLACES.length + 1)
    assert.match(h, new RegExp(`min-width:${96 + 200 + 120 + MARKETPLACES.length * 110 + 72}px`))
  }
  // Uma loja por linha na célula da plataforma (ML: KIA e ATLAS no sac@).
  {
    const { html } = await lojas({ aba: 'lojas-email' })
    const h = await html()
    assert.ok(h.includes('KIA') && h.includes('ATLAS'))
    assert.match(h, /class="flex items-center justify-center gap-1 group\/cell"/)
  }
  // Busca por código ou ID; contador no singular; "Nenhum cadastro." quando nada sobra.
  {
    const { estado, html } = await lojas({ aba: 'lojas-celular' })
    estado.search = 'c-02'
    assert.deepEqual(estado.filteredRows.map((r) => r.cadastro.id), ['f2'], 'acha pelo ID')
    assert.equal(estado.contador, '1 cadastro')
    estado.search = '1190'
    assert.deepEqual(estado.filteredRows.map((r) => r.cadastro.id), ['f3'], 'acha pelo código')
    estado.search = 'sac@'
    assert.deepEqual(estado.filteredRows, [], 'só no tipo da sub-aba')
    assert.equal(estado.contador, '0 cadastros')
    assert.match(await html(), />Nenhum cadastro\.<\/td>/)
  }
  // + Novo cadastro já no tipo da sub-aba; o POST de sempre com esse tipo.
  {
    for (const [aba, tipo] of [['lojas-email', 'email'], ['lojas-celular', 'fone'], ['lojas-servidor', 'servidor']]) {
      const { estado, calls } = await lojas({ aba })
      estado.abrirNovo()
      assert.equal(estado.showNew, true)
      assert.equal(estado.draft.tipo, tipo, `${aba}: o Tipo começa em ${tipo}`)
      estado.draft.codigo = 'novo-1'
      await estado.createCadastro()
      const post = calls.find((c) => c.method === 'POST')
      assert.deepEqual(post, { url: '/api/cadastros', method: 'POST', body: { tipo, codigo: 'novo-1' } })
      assert.equal(estado.showNew, false)
      assert.equal(estado.draft.tipo, tipo, 'depois de criar, o próximo também começa no tipo da sub-aba')
    }
    const { estado, html } = await lojas({ aba: 'lojas-servidor' })
    estado.abrirNovo()
    const h = await html()
    const opcoes = [...h.slice(h.indexOf('Novo cadastro</h2>')).matchAll(/<option value="([^"]+)"/g)].map((m) => m[1]).slice(0, 3)
    assert.deepEqual(opcoes, ['fone', 'email', 'servidor'], 'Tipo sem "domínio"')
  }
  // Quem só vê: sem + Novo cadastro, sem a coluna Ações.
  {
    const { estado, html } = await lojas({ aba: 'lojas-email', role: 'user', permissions: { cadastro: { view: true } } })
    const h = await html()
    assert.doesNotMatch(h, /data-acao="novo-cadastro"|>Ações</)
    assert.equal(estado.colunas, 3 + MARKETPLACES.length)
    assert.match(h, /data-acao="atualizar"/, 'Atualizar para quem vê')
  }
  // Atualizar = o recarregar de antes (os mesmos três pedidos).
  {
    const { estado, calls } = await lojas()
    await estado.refresh()
    assert.deepEqual(calls.slice(3).map((c) => c.url), ['/api/cadastros/grid', '/api/stores', '/api/companies'])
  }
  console.log('cadastros-grupo-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
