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
//  - M-442 (04/12/2026): o clique em Cadastros no menu lateral e o /cadastros abrem a aba de entrada
//    (Categoria de venda) para quem a vê, mesmo com outra aba antes em A–Z;
//  - a segunda fileira (components/CadastrosSubAbas.vue) no desenho da primeira (RouteTabs sem
//    `sub`), logo abaixo dela em todas as telas do grupo;
//  - Lojas e-mail / celular / servidor (pages/cadastros/lojas.vue, setup de verdade com API falsa
//    e HTML de SSR): só as linhas do tipo da sub-aba, sem a coluna Tipo; barra "N cadastro(s)" |
//    busca "código / ID" | Atualizar | + Novo cadastro (já no tipo da sub-aba); sem "todos tipos",
//    a caixa "provedor" e a opção "domínio"; letras do padrão; plataformas com a mesma largura;
//  - os nomes do Histórico para os caminhos novos.
//  - M-413 (03/12/2026): as 12 telas do pedido (as 7 de Produtos, as 3 Contas, Centro de custo e
//    Pedidos transições) com o CadastrosTopo (título "Cadastros" + 1ª fileira) e a 2ª fileira dentro
//    dele; desde a M-414, Marcas e Redes sociais também. Nas Contas, a barra da esquerda: busca "código / ID"
//    de 384px com lupa | Atualizar | + Novo cadastro | "N cadastros"; o HTML com o CadastrosTopo de
//    verdade: "Cadastros" uma vez, sem o nome da sub-aba como título.
//  - M-555 (06/12/2026): nas Contas, sem a coluna Ações; a caixinha de seleção na frente; barra
//    busca | Atualizar | + Incluir (branco, a janela do + Novo cadastro de antes) e, à direita, a peça
//    da M-550 ("2 contas · 0 selecionadas"). A tela inteira com a peça: cadastros-lojas-lote-m555.cjs.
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
  // M-533 (06/12/2026): só de administrador (adminOnly, sem resource).
  ['Origem fiscal', '/cadastros/origem-fiscal', undefined],
  ['Pedidos transições', '/cadastros/pedidos-transicoes', 'cadastro_produtos'],
  ['Produtos categoria', '/cadastros/produtos-categoria', 'cadastro_produtos'],
  ['Produtos composição', '/cadastros/produtos-composicao', 'cadastro_produtos'],
  ['Produtos condições', '/cadastros/produtos-condicoes', 'cadastro_produtos'],
  ['Produtos cor', '/cadastros/produtos-cor', 'cadastro_produtos'],
  ['Produtos modelo', '/cadastros/produtos-modelo', 'cadastro_produtos'],
  ['Redes sociais', '/cadastros/redes-sociais', 'redes_sociais'],
  ['Tag de envio', '/cadastros/tag-envio', 'cadastro_produtos'],
  // 08/12/2026: as pessoas e os grupos de permissão vieram de Configurações (só administrador).
  ['Usuários', '/cadastros/usuarios', undefined],
  ['Usuários grupos', '/cadastros/usuarios-grupos', undefined],
]
{
  // Nomes e ordem exatos do pedido, que é a A–Z (localeCompare pt-BR); cada sub-aba com caminho
  // próprio (nunca /cadastros puro) e a permissão da tela de onde veio.
  assert.deepEqual(nav.TABS_CADASTROS_GRUPO.map((t) => [t.label, t.to, t.resource]), SUBABAS)
  const nomes = SUBABAS.map(([n]) => n)
  assert.deepEqual([...nomes].sort((a, b) => a.localeCompare(b, 'pt-BR')), nomes, 'A–Z')
  assert.ok(nav.TABS_CADASTROS_GRUPO.every((t) => !t.abas && t.to !== '/cadastros'))
  // M-533: só de administrador, Origem fiscal; desde 08/12/2026, também Usuários e Usuários grupos.
  assert.deepEqual(rotulos(nav.TABS_CADASTROS_GRUPO.filter((t) => t.adminOnly)), ['Origem fiscal', 'Usuários', 'Usuários grupos'])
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
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, ADMIN)), nomes, 'administrador vê as 17 (M-533: com Origem fiscal; 08/12/2026: com Usuários e Usuários grupos)')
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

// ═══════════════════════════════════════════════ M-442: a aba de entrada do grupo Cadastros
{
  // Marcada num lugar só: Categoria de venda.
  const entradas = [...nav.TABS_CADASTROS, ...nav.TABS_CADASTROS_GRUPO, ...nav.TABS_INTEGRACOES].filter((t) => t.entrada)
  assert.deepEqual(tos(entradas), ['/cadastros/categoria-venda'])

  const ADMIN = P({ role: 'admin' })
  const com = (...recursos) => P({ role: 'user', permissions: Object.fromEntries(recursos.map((r) => [r, v])) })
  // Com a aba Banco (M-443, só de administrador, antes de Cadastros) ninguém muda de destino: é o da
  // primeira aba que a pessoa vê sem contar com ela.
  for (const u of [ADMIN, null, com(), com('cadastro'), com('cadastro_produtos'), com('marcas', 'empresa'), com('lojas_info'),
    com('cadastro', 'cadastro_produtos', 'lojas_info'), com('alertas'), com('emissao_servico', 'cadastro_produtos')]) {
    for (const abas of [nav.TABS_CADASTROS, nav.TABS_CADASTROS_GRUPO, nav.TABS_CONFIGURACOES, nav.TABS_NF]) {
      assert.equal(nav.destinoDoGrupo(abas, u), nav.allowedTabs(abas, u).find((t) => t.to !== '/bancos')?.to, JSON.stringify(u))
    }
  }

  // Lista de mentira com uma aba só de administrador antes de Cadastros em A–Z.
  const abas = nav.abasEmOrdemAZ([
    { to: '/contas', label: 'Contas', resource: 'lojas_info' },
    { to: '/empresas', label: 'Empresas', resource: 'empresa' },
    { to: '/cadastros', label: 'Cadastros', abas: nav.abasEmOrdemAZ([
      { to: '/cadastros/b-entrada', label: 'B entrada', resource: 'cadastro_produtos', entrada: true },
      { to: '/cadastros/a-antes', label: 'A antes', resource: 'marcas' },
    ]) },
    { to: '/aba-de-mentira', label: 'Aba de mentira', adminOnly: true },
  ])
  assert.deepEqual(tos(nav.allowedTabs(abas, ADMIN)), ['/aba-de-mentira', '/cadastros/a-antes', '/contas', '/empresas'], 'a ordem e a lista não mudam')
  assert.equal(nav.destinoDoGrupo(abas, ADMIN), '/cadastros/b-entrada', 'administrador: a aba de entrada, não a primeira')
  assert.equal(nav.destinoDoGrupo(abas, com('cadastro_produtos', 'marcas', 'lojas_info')), '/cadastros/b-entrada', 'quem a vê vai para ela')
  assert.equal(nav.destinoDoGrupo(abas, com('lojas_info', 'empresa')), '/contas', 'quem não a vê: a primeira que vê')
  assert.equal(nav.destinoDoGrupo(abas, com('marcas', 'empresa')), '/cadastros/a-antes', 'quem só vê outra sub-aba: a primeira que vê')
  assert.equal(nav.destinoDoGrupo(abas, com()), undefined, 'quem não vê nenhuma')
  assert.equal(nav.destinoDoGrupo(abas, P({ role: 'user', permissions: { cadastro_produtos: { edit: true } } })), undefined, '"edit" sem "view" não vê')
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
  // e as duas fileiras (a do grupo logo abaixo da primeira). M-413/M-414: a 1ª fileira vem do
  // CadastrosTopo (com o título "Cadastros") e a 2ª vai dentro dele.
  for (const [arquivo, caminho, recurso] of [
    ['marcas.vue', '/cadastros/marcas', 'marcas'],
    ['redes-sociais.vue', '/cadastros/redes-sociais', 'redes_sociais'],
    ['cadastro-centro-custo.vue', '/cadastros/centro-custo', 'cadastro_produtos'],
    // M-172: a tela nova, no mesmo formato.
    ['cadastro-pedidos-transicoes.vue', '/cadastros/pedidos-transicoes', 'cadastro_produtos'],
  ]) {
    const s = ler(`../pages/${arquivo}`)
    assert.match(s, new RegExp(`definePageMeta\\(\\{[\\s\\S]{0,250}path: '${caminho.replace(/\//g, '\\/')}',\\s*middleware: \\['permission'\\],\\s*permission: \\{ resource: '${recurso}', action: 'view' \\},\\s*\\}\\)`), arquivo)
    assert.match(s, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/, `${arquivo}: as duas fileiras no topo de Cadastros`)
  }
  // M-533: Origem fiscal, no caminho novo, só de administrador (middleware admin) e com as duas fileiras.
  // 08/12/2026: Usuários e Usuários grupos, do mesmo jeito.
  for (const [arquivo, caminho] of [['cadastro-origem-fiscal.vue', 'origem-fiscal'], ['cadastro-usuarios.vue', 'usuarios'], ['cadastro-usuarios-grupos.vue', 'usuarios-grupos']]) {
    const s = ler(`../pages/${arquivo}`)
    assert.match(s, new RegExp(`definePageMeta\\(\\{\\s*path: '\\/cadastros\\/${caminho}',\\s*middleware: \\['admin'\\],\\s*\\}\\)`), arquivo)
    assert.match(s, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/, `${arquivo}: as duas fileiras no topo de Cadastros`)
  }
  // M-413 e M-414: as páginas das 17 sub-abas — o topo de Cadastros, sem RouteTabs nem PageHeader.
  for (const arquivo of ['cadastro-produtos.vue', 'cadastros/lojas.vue', 'cadastro-centro-custo.vue', 'cadastro-pedidos-transicoes.vue', 'marcas.vue', 'redes-sociais.vue', 'cadastro-origem-fiscal.vue', 'cadastro-usuarios.vue', 'cadastro-usuarios-grupos.vue']) {
    const t = parse(ler(`../pages/${arquivo}`)).descriptor.template.content
    assert.equal((t.match(/<CadastrosTopo>/g) || []).length, 1, `${arquivo}: um topo`)
    assert.match(t, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/, `${arquivo}: a 2ª fileira no topo`)
    assert.doesNotMatch(t, /<RouteTabs\b|<PageHeader\b/, `${arquivo}: sem RouteTabs nem PageHeader`)
    assert.match(t, /^\s*<div class="space-y-4 lg:-mb-\[3px\]">/, `${arquivo}: 16px entre os blocos (13 da barra à moldura) e a página sem rolar 3px`)
    assert.match(t, /<template #barra>/, `${arquivo}: a barra no topo`)
  }

  // O vue-router de verdade com o caminho de cada página (definePageMeta.path; /cadastros é o
  // index): cada uma das 17 sub-abas (M-533: com Origem fiscal; 08/12/2026: Usuários e Usuários grupos) abre exatamente uma página, com o :aba certo, e caminho
  // inventado não abre nenhuma.
  const { createRouter, createMemoryHistory } = require('vue-router')
  const caminhoDe = (arquivo) => /definePageMeta\(\{[\s\S]*?\bpath: '([^']+)'/.exec(ler(`../pages/${arquivo}`))?.[1]
  const paginas = ['cadastros/lojas.vue', 'cadastro-produtos.vue', 'marcas.vue', 'redes-sociais.vue', 'cadastro-centro-custo.vue', 'cadastro-pedidos-transicoes.vue', 'cadastro-origem-fiscal.vue', 'cadastro-usuarios.vue', 'cadastro-usuarios-grupos.vue']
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
    'cadastro-origem-fiscal.vue': ['/cadastros/origem-fiscal'],
    'cadastro-usuarios.vue': ['/cadastros/usuarios'],
    'cadastro-usuarios-grupos.vue': ['/cadastros/usuarios-grupos'],
  }
  assert.deepEqual(Object.values(esperado).flat().sort(), SUBABAS.map(([, to]) => to).sort(), 'as 17, cada uma numa página')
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
  for (const p of ['store-info.vue', 'companies/index.vue', 'email-padroes.vue', 'integrations.vue', 'envios-threema.vue', 'bancos.vue']) {
    assert.doesNotMatch(ler(`../pages/${p}`), /CadastrosSubAbas/, p)
  }

  // A segunda fileira: o RouteTabs no desenho da primeira (sem `sub`, que é o das abas de
  // Integrações), com as 17 sub-abas (M-533; 08/12/2026: Usuários e Usuários grupos).
  const sub = ler('../components/CadastrosSubAbas.vue')
  assert.match(sub, /import \{ TABS_CADASTROS_GRUPO \} from '~\/lib\/navGroups'/)
  assert.match(sub, /<RouteTabs :tabs="TABS_CADASTROS_GRUPO" aria-label="Sub-abas de Cadastros" data-subabas-cadastros \/>/)
  const subTpl = parse(sub).descriptor.template.content
  assert.equal((subTpl.match(/<RouteTabs\b[^>]*>/g) || []).length, 1)
  assert.doesNotMatch(subTpl.match(/<RouteTabs\b[^>]*>/)[0], /\ssub[\s/>]/, 'sem o `sub` do RouteTabs')
  // M-417: em Sincronizações, Alertas e Histórico o sub vem do components/IntegracoesTopo.vue.
  for (const p of ['pages/integrations.vue', 'components/IntegracoesTopo.vue']) {
    assert.match(ler(`../${p}`), /<RouteTabs :tabs="TABS_INTEGRACOES" sub \/>/, `${p}: o sub de Integrações não mudou`)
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
  assert.match(src, /import \{ destinoDoGrupo, TABS_CADASTROS_GRUPO \} from '~\/lib\/navGroups'/)
  // O middleware de verdade, com navigateTo e o usuário falsos.
  const meta = src.slice(src.indexOf('definePageMeta('))
  let capturado = null
  new Function('definePageMeta', 'destinoDoGrupo', 'TABS_CADASTROS_GRUPO', 'useAuthStore', 'navigateTo', transpile(meta))(
    (m) => { capturado = m }, nav.destinoDoGrupo, nav.TABS_CADASTROS_GRUPO, () => ({ user: usuario }),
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
  // M-413: o topo de Cadastros com a 2ª fileira; sem o título com o nome da sub-aba.
  assert.match(lojasTpl, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/)
  assert.doesNotMatch(lojasTpl, /<RouteTabs\b|<PageHeader\b/)
  assert.doesNotMatch(s, /const titulo\b|TABS_CADASTROS/, 'sem o título com o nome da sub-aba')
  // A barra (M-413; M-555): busca | Atualizar | + Incluir e, à direita, a peça da M-550 (Selecionar
  // todos | lixeira | "N contas · N selecionadas"), da esquerda.
  const barra = lojasTpl.slice(lojasTpl.indexOf('<template #barra>'), lojasTpl.indexOf('</SelecaoLoteBarra>'))
  assert.ok(barra.length > 0)
  const ordem = ['placeholder="código / ID"', '> Atualizar', '> Incluir', '<SelecaoLoteBarra :selecao="selecao">'].map((t) => barra.indexOf(t))
  assert.ok(ordem.every((i, k) => i > 0 && (k === 0 || i > ordem[k - 1])), 'busca, Atualizar, + Incluir, a peça')
  assert.doesNotMatch(barra, /data-contador|\{\{ contador \}\}|data-acao="novo-cadastro"/, 'saíram o contador de antes e o + Novo cadastro')
  // Busca de 384 × 28px com a lupa; em tela menor, a largura que couber (encolhe até 200px).
  assert.match(barra, /<div class="relative flex-1 min-w-\[200px\] max-w-sm" data-campo-busca>\s*<Search class="pointer-events-none absolute left-2 top-1\/2 h-3\.5 w-3\.5 -translate-y-1\/2 text-muted-foreground" \/>\s*<input\s+v-model="search"\s+type="text"\s+placeholder="código \/ ID"\s+class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"/, 'busca 384 × 28px com lupa')
  assert.match(barra, /<button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">\s*<RefreshCw/, 'Atualizar cheio na cor do tema (e limpa a seleção)')
  assert.match(barra, /<button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="abrirNovo">\s*<Plus class="size-4 mr-1" \/> Incluir/, '+ Incluir branco, só de quem edita')
  assert.doesNotMatch(barra, /<Button\b|<Input\b|<select|btn-ghost/, 'só botões e busca do padrão')
  // Tabela (M-241, 02/12/2026): no padrão do tema (.tabela-padrao) — cabeçalho e linha com o mouse
  // na cor do tema, células 12px/400 pretas na letra do sistema (Código também, sem mono), sem
  // linha vertical; linhas h-8; uma moldura só, por fora (0,75px, raio 4px).
  const ths = [...lojasTpl.matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)]
  assert.deepEqual(ths.map((m) => m[1].trim()), ['', 'Provedor', 'Código', 'ID', '{{ MARKETPLACE_SHORT[mk] }}'], 'sem a coluna Tipo; M-555: sem Ações, a caixinha na frente (cabeçalho vazio)')
  for (const m of ths) assert.match(m[0], /class="px-2 py-2( text-left)?"/, 'cabeçalho só com o recuo (letra e cor da classe comum)')
  assert.match(ths[1][0], /text-left/, 'M-555: o Provedor continua à esquerda (era a 1ª coluna)')
  assert.match(lojasTpl, /<thead class="sticky top-0 z-10">/)
  // M-413: rola por dentro (cabeçalho parado) só a partir de 1024px, até 100vh − 290px e nunca
  // menos de 240px; abaixo disso, a página rola (só a rolagem de lado fica na moldura).
  assert.match(lojasTpl, /<div class="rounded border-\[0\.75px\] overflow-x-auto lg:overflow-auto lg:max-h-\[max\(240px,calc\(100vh-290px\)\)\]">/)
  assert.match(lojasTpl, /<tr v-for="row in filteredRows"[^>]*class="h-8"/)
  const corpoLojas = lojasTpl.slice(lojasTpl.indexOf('<tbody>'), lojasTpl.indexOf('</tbody>'))
  const tds = corpoLojas.match(/<td\b[^>]*>/g)
  for (const td of tds) {
    assert.doesNotMatch(td, /border|font-mono|text-right|hover:/, `sem borda, mono nem alinhamento próprios: ${td}`)
  }
  // M-555: a caixinha no centro; o Provedor, que deixou de ser a 1ª coluna, à esquerda como antes.
  assert.deepEqual(tds.filter((td) => /text-(left|center)/.test(td) && !/colspan/.test(td)), ['<td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>', '<td class="px-2 py-1 text-left">'])
  assert.doesNotMatch(corpoLojas, /font-mono/, 'Código na letra do sistema')
  assert.match(lojasTpl, /<td :colspan="colunas"[^>]*>Nenhum cadastro\.<\/td>/)
  // As plataformas com a mesma largura: table-fixed + colgroup com a mesma coluna para todas.
  assert.match(lojasTpl, /<table class="tabela-padrao w-full table-fixed text-sm border-collapse" :style="\{ minWidth: `\$\{larguraTabela\}px` \}">/)
  assert.match(lojasTpl, /<col v-for="mk in MARKETPLACES" :key="mk" :style="\{ width: `\$\{LARGURAS\.plataforma\}px` \}" data-coluna="plataforma" \/>/)
  assert.doesNotMatch(lojasTpl, />Ações<|data-acao="excluir"|<Pencil|<Trash2|deleteCadastro/, 'M-555: sem a coluna Ações (lápis e lixeira por linha)')
}

// O setup de verdade fora de um app e o HTML de um app SSR com o MESMO estado.
const PageHeader = (() => {
  const { descriptor } = parse(ler('../components/PageHeader.vue'))
  const script = compileScript(descriptor, { id: 'ph', inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return mod.exports.default
})()
// M-413: o CadastrosTopo DE VERDADE (não uma caixa vazia): o título, as fileiras e a barra.
const CadastrosTopo = (() => {
  const { descriptor, errors } = parse(ler('../components/CadastrosTopo.vue'), { filename: 'CadastrosTopo.vue' })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: 'ct', inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return mod.exports.default
})()
// M-555: a peça da M-550 de verdade (a barra, a caixinha e o resultado).
const PECAS_LOTE = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((n) => {
  const { descriptor, errors } = parse(ler(`../components/${n}.vue`), { filename: `${n}.vue` })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: n, inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return [n, mod.exports.default]
}))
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
    a.component('CadastrosTopo', CadastrosTopo)
    for (const [n, c] of Object.entries(PECAS_LOTE)) a.component(n, c)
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
  // Cada sub-aba: só as linhas do tipo dela (domínio em nenhuma). M-413: o título é "Cadastros"
  // (uma vez, 22px/600, linha 27,5px, −0,55px), sem o nome da sub-aba; a barra da esquerda antes
  // da tabela, com o contador por último.
  for (const [aba, titulo, codigos] of [
    ['lojas-email', 'Contas e-mail', ['sac@marca.com.br', 'vendas@marca.com.br']],
    ['lojas-celular', 'Contas celular', ['11987654321', '11912345678', '11900000000']],
    ['lojas-servidor', 'Contas servidor', ['101']],
  ]) {
    const { estado, calls, html } = await lojas({ aba })
    assert.deepEqual(calls.map((c) => c.url), ['/api/cadastros/grid', '/api/stores', '/api/companies'], 'os mesmos pedidos de antes')
    assert.equal(estado.titulo, undefined, 'sem o título com o nome da sub-aba')
    assert.deepEqual(estado.filteredRows.map((r) => r.cadastro.codigo), codigos)
    assert.equal(estado.selecao.contador, `${codigos.length} ${codigos.length === 1 ? 'conta' : 'contas'} · 0 selecionadas`)
    const h = await html()
    assert.equal((h.match(/<h1\b/g) || []).length, 1, 'um título só')
    assert.match(h, /<h1 class="cadastros-topo-titulo text-xl sm:text-\[22px\] font-semibold tracking-tight leading-tight"[^>]*>Cadastros<\/h1>/, 'título "Cadastros" 22px/600')
    assert.ok(!h.includes(`>${titulo}</h1>`) && !h.includes('page-header'), 'o nome da sub-aba não se repete')
    assert.ok(h.indexOf('>Cadastros</h1>') < h.indexOf('data-stub="RouteTabs"') && h.indexOf('data-stub="RouteTabs"') < h.indexOf('data-stub="CadastrosSubAbas"'), 'título, 1ª e 2ª fileiras')
    const barraH = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    const ordemH = ['data-campo="busca"', 'data-acao="atualizar"', 'data-acao="incluir"', 'data-acao="selecionar-todos"', 'data-acao="excluir-selecionados"', 'data-contador'].map((t) => barraH.indexOf(t))
    assert.ok(ordemH.every((i, k) => i > 0 && (k === 0 || i > ordemH[k - 1])), 'busca | Atualizar | + Incluir | Selecionar todos | lixeira | contador')
    assert.ok(!h.includes('marca.com.br<') || aba === 'lojas-email', 'domínio fora')
    assert.doesNotMatch(h, />Tipo</, 'sem a coluna Tipo')
    assert.match(h, /data-contador>(\d+) contas? · 0 selecionadas/)
    for (const c of codigos) assert.ok(h.includes(`>${c}</button>`), c)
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
    assert.equal(estado.colunas, 4 + MARKETPLACES.length, 'M-555: a caixinha no lugar de Ações')
    assert.match(h, new RegExp(`min-width:${32 + 96 + 200 + 120 + MARKETPLACES.length * 110}px`))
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
    assert.equal(estado.selecao.contador, '1 conta · 0 selecionadas')
    estado.search = '1190'
    assert.deepEqual(estado.filteredRows.map((r) => r.cadastro.id), ['f3'], 'acha pelo código')
    estado.search = 'sac@'
    assert.deepEqual(estado.filteredRows, [], 'só no tipo da sub-aba')
    assert.equal(estado.selecao.contador, '0 contas · 0 selecionadas')
    assert.match(await html(), />Nenhum cadastro\.<\/td>/)
  }
  // + Incluir (M-555; era o + Novo cadastro) já no tipo da sub-aba; o POST de sempre com esse tipo.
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
  // Quem só vê: sem + Incluir (como o + Novo cadastro de antes); sem Ações; caixinhas e lixeira
  // desligadas (M-555).
  {
    const { estado, html } = await lojas({ aba: 'lojas-email', role: 'user', permissions: { cadastro: { view: true } } })
    const h = await html()
    assert.doesNotMatch(h, /data-acao="novo-cadastro"|data-acao="incluir"|>Ações</)
    assert.equal(estado.colunas, 4 + MARKETPLACES.length)
    assert.match(h, /data-acao="atualizar"/, 'Atualizar para quem vê')
    assert.equal(estado.selecao.podeMarcar, false)
    assert.match(h, /<input type="checkbox" class="size-4 align-middle accent-primary cursor-not-allowed" disabled/)
    assert.doesNotMatch(h, /data-acao="editar"/, 'o Código não abre a edição para quem só vê')
  }
  // Atualizar = o recarregar de antes (os mesmos três pedidos); M-555: e limpa a seleção.
  {
    const { estado, calls } = await lojas()
    estado.selecao.alternar(estado.filteredRows[0])
    assert.equal(estado.selecao.contador, '2 contas · 1 selecionada')
    await estado.atualizar()
    assert.deepEqual(calls.slice(3).map((c) => c.url), ['/api/cadastros/grid', '/api/stores', '/api/companies'])
    assert.equal(estado.selecao.contador, '2 contas · 0 selecionadas')
  }
  console.log('cadastros-grupo-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
