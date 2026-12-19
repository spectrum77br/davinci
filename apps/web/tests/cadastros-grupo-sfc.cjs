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
//    (Categoria de venda; desde a M-654, 08/12/2026, Centro de custo) para quem a vê, mesmo com
//    outra aba antes em A–Z;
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
// cadastro-pedidos-transicoes-sfc.cjs).
//  - M-692 (10/12/2026): as 15 sub-abas viraram 6 grupos (Conciliação, Contas, Estoque, Marketing,
//    Pedidos, Venda), com as abas de cada um numa terceira fileira (CadastrosSubAbas: grupos e abas
//    do grupo aberto, as duas mesmo com uma aba só); Pedidos › Situação (página nova, só de ver,
//    cadastro-pedidos-situacao-m692.cjs); a moldura das oito telas conta três fileiras (340px); os
//    nomes do Histórico em grupo › aba onde o nome mostrado mudou.
//  - M-731 (10/12/2026): o 7º grupo, Atendimento, NO FIM (depois de Venda, fora da A–Z, como o
//    pedido manda), com Contas (quem vê o Atendimento: a chave `atendimento` do /me) e Zap (e só
//    administrador). As telas têm o teste delas (cadastro-atendimento-m731.cjs).
// Só dados FALSOS; nenhuma rede.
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
// M-654 (08/12/2026): Produtos categoria/composição/condições/cor/modelo viraram Estoque … e
// Categoria de venda virou Venda categoria (só o nome; os caminhos ficam).
// M-692 (10/12/2026): as 15 sub-abas viraram 6 GRUPOS (a 2ª fileira), cada um com as abas dele (a
// 3ª), tudo em A–Z pelo nome mostrado; o nome da aba é o de dentro do grupo ("Contas celular" →
// Contas › Celular). Pedidos ganhou a aba Situação (só de ver). Caminhos e permissões ficam.
// [grupo, [[aba, caminho, permissão, nome no Histórico]]]
const GRUPOS = [
  ['Conciliação', [['Centro de custo', '/cadastros/centro-custo', 'cadastro_produtos', 'Cadastros › Conciliação › Centro de custo']]],
  // M-755 (11/12/2026): o grupo Contas (Celular, E-mail, Servidor) subiu para a aba Contas da primeira
  // fileira (tests/cadastros-contas-plataforma-m755-m756.cjs).
  ['Estoque', [
    ['Categoria', '/cadastros/produtos-categoria', 'cadastro_produtos', 'Cadastros › Estoque › Categoria'],
    ['Composição', '/cadastros/produtos-composicao', 'cadastro_produtos', 'Cadastros › Estoque › Composição'],
    ['Condições', '/cadastros/produtos-condicoes', 'cadastro_produtos', 'Cadastros › Estoque › Condições'],
    ['Cor', '/cadastros/produtos-cor', 'cadastro_produtos', 'Cadastros › Estoque › Cor'],
    ['Modelo', '/cadastros/produtos-modelo', 'cadastro_produtos', 'Cadastros › Estoque › Modelo'],
    // M-533 (06/12/2026): só de administrador (adminOnly, sem resource).
    ['Origem fiscal', '/cadastros/origem-fiscal', undefined, 'Cadastros › Estoque › Origem fiscal'],
    ['Tag de envio', '/cadastros/tag-envio', 'cadastro_produtos', 'Cadastros › Estoque › Tag de envio'],
  ]],
  // M-726 (10/12/2026): o grupo Financeiro, com Fornecedor e Cliente — só de administrador
  // (adminOnly, sem resource; decisão do Eduardo, 10/12/2026).
  // M-972 (16/12/2026): + Cliente modelo e Fornecedor modelo, também só de administrador.
  // M-1094 (18/12/2026): + Categoria (o cadastro das categorias financeiras), a primeira na A–Z, também
  // só de administrador.
  // M-1103 (18/12/2026): Fornecedor e Cliente viraram Parceiro; os modelos, Parceiro modelo.
  ['Financeiro', [
    // M-1068 (17/12/2026): a aba Banco da primeira fileira virou Conta financeira, também só de administrador.
    // M-1119 (19/12/2026): a Conta financeira ganhou as subabas (a quarta fileira) Banco | Categoria | Conta
    // financeira, todas só de administrador; a Conta financeira no endereço de antes (o clique abre nela).
    ['Conta financeira', '/cadastros/financeiro-conta-financeira', undefined, 'Cadastros › Financeiro › Conta financeira', [
      ['Banco', '/cadastros/financeiro-conta-banco', undefined, 'Cadastros › Financeiro › Conta financeira › Banco'],
      ['Categoria', '/cadastros/financeiro-conta-categoria', undefined, 'Cadastros › Financeiro › Conta financeira › Categoria'],
      ['Conta financeira', '/cadastros/financeiro-conta-financeira', undefined, 'Cadastros › Financeiro › Conta financeira'],
    ]],
    // M-1116 (19/12/2026): a Categoria virou a aba Contas, com as subabas (a quarta fileira) Categoria | Grupo |
    // Tipo, todas só de administrador; a Categoria no endereço de antes. O 5º item: as subabas.
    ['Contas', '/cadastros/financeiro-categoria', undefined, 'Cadastros › Financeiro › Contas', [
      ['Categoria', '/cadastros/financeiro-categoria', undefined, 'Cadastros › Financeiro › Contas › Categoria'],
      ['Grupo', '/cadastros/financeiro-categoria-grupo', undefined, 'Cadastros › Financeiro › Contas › Grupo'],
      ['Tipo', '/cadastros/financeiro-categoria-tipo', undefined, 'Cadastros › Financeiro › Contas › Tipo'],
    ]],
    // M-1117 (19/12/2026): o Parceiro modelo virou a subaba Categoria do Parceiro (Categoria | Parceiro, na quarta
    // fileira); o clique em Parceiro abre na subaba Parceiro. Os endereços não mudam.
    ['Parceiro', '/cadastros/financeiro-parceiro', undefined, 'Cadastros › Financeiro › Parceiro', [
      ['Categoria', '/cadastros/financeiro-parceiro-modelo', undefined, 'Cadastros › Financeiro › Parceiro › Categoria'],
      ['Parceiro', '/cadastros/financeiro-parceiro', undefined, 'Cadastros › Financeiro › Parceiro'],
    ]],
    // M-1106 (18/12/2026): + Regra de lançamento (as 7 junções que lançam contas), também só de administrador.
    ['Regra de lançamento', '/cadastros/financeiro-regra-lancamento', undefined, 'Cadastros › Financeiro › Regra de lançamento'],
  ]],
  ['Marketing', [
    // M-789 (11/12/2026): Insumos e Tipos, só de administrador (adminOnly, sem resource).
    ['Insumos', '/cadastros/marketing-insumos', undefined, 'Cadastros › Marketing › Insumos'],
    // M-719 (10/12/2026): "Redes sociais" virou "Marcas x redes sociais" (só o nome).
    ['Marcas x redes sociais', '/cadastros/redes-sociais', 'redes_sociais', 'Cadastros › Marketing › Marcas x redes sociais'],
    // M-857 (13/12/2026): "Marcas" virou "Marcas x sites" (só o nome; endereço e permissão ficam).
    ['Marcas x sites', '/cadastros/marcas', 'marcas', 'Cadastros › Marketing › Marcas x sites'],
    // M-720 (10/12/2026): o cadastro das redes (as colunas da Marcas x redes sociais), mesma permissão.
    ['Redes sociais', '/cadastros/redes-sociais-cadastro', 'redes_sociais', 'Cadastros › Marketing › Redes sociais'],
    ['Tipos', '/cadastros/marketing-tipos', undefined, 'Cadastros › Marketing › Tipos'],
  ]],
  ['Pedidos', [
    // M-746 (11/12/2026): os tipos de reembolso, só de ver. M-832 (13/12/2026): a aba Reembolso saiu e
    // entrou Serviços, a primeira em A–Z (o grupo abre nela).
    ['Serviços', '/cadastros/pedidos-servicos', 'cadastro_produtos', 'Cadastros › Pedidos › Serviços'],
    ['Situação', '/cadastros/pedidos-situacao', 'cadastro_produtos', 'Cadastros › Pedidos › Situação'],
    ['Transições', '/cadastros/pedidos-transicoes', 'cadastro_produtos', 'Cadastros › Pedidos › Transições'],
  ]],
  ['Venda', [
    ['Categoria', '/cadastros/categoria-venda', 'cadastro_produtos', 'Cadastros › Venda › Categoria'],
    // M-919 (15/12/2026): as equipes de venda, só de administrador (adminOnly, sem resource).
    ['Equipe', '/cadastros/venda-equipe', undefined, 'Cadastros › Venda › Equipe'],
  ]],
  // M-731: no fim, fora da A–Z; a trava é a chave `atendimento` do /me (soComChave). Prévia 176 (M-994, 17/12/2026): a
  // Contas pede também a caixinha própria `cadastro_atendimento`.
  ['Atendimento', [
    ['Contas', '/cadastros/atendimento-contas', 'cadastro_atendimento', 'Cadastros › Atendimento › Contas'],
    ['Zap', '/cadastros/atendimento-zap', undefined, 'Cadastros › Atendimento › Zap'],
    // M-755: a tela /email-padroes (era a aba E-mails da primeira fileira) foi a 3ª; M-857 (13/12/2026):
    // saiu (o que ela fazia está na janela do e-mail da Marcas x sites; /email-padroes leva para lá).
  ]],
]
// As 19 telas (as 15 de antes, Situação, M-720 Marketing › Redes sociais e as 2 do Atendimento), na ordem das
// fileiras: [Grupo › Aba, caminho, permissão].
// M-1116: a aba com subabas (Financeiro › Contas) conta pelas subabas ("Financeiro › Contas › Grupo").
const folhas = (abas) => abas.flatMap((a) => (a[4] ? a[4] : [a]))
const SUBABAS = GRUPOS.flatMap(([g, abas]) => abas.flatMap(([n, to, r, , dentro]) => (dentro ? dentro.map(([d, dto, dr]) => [`${g} › ${n} › ${d}`, dto, dr]) : [[`${g} › ${n}`, to, r]])))
const nomeCompleto = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).flatMap((g) => nav.allowedTabs(g.abas, u).flatMap((t) => (t.abas ? nav.allowedTabs(t.abas, u).map((d) => `${g.label} › ${t.label} › ${d.label}`) : [`${g.label} › ${t.label}`])))
{
  // Os 7 grupos e as abas de cada um: nomes e ordem exatos do pedido, que é a A–Z (localeCompare
  // pt-BR) com o Atendimento no fim (M-731); cada aba com caminho próprio (nunca /cadastros puro) e
  // a permissão da tela de onde veio.
  assert.deepEqual(nav.TABS_CADASTROS_GRUPO.map((g) => [g.label, g.abas.map((t) => [t.label, t.to, t.resource])]),
    GRUPOS.map(([g, abas]) => [g, abas.map(([n, to, r]) => [n, to, r])]))
  const az = (l) => [...l].sort((a, b) => a.localeCompare(b, 'pt-BR'))
  const antes = GRUPOS.slice(0, -1).map(([g]) => g)
  assert.deepEqual(az(antes), antes, 'grupos em A–Z')
  assert.equal(GRUPOS.at(-1)[0], 'Atendimento', 'M-731: Atendimento no fim, depois de Venda')
  // M-755: no Atendimento, a ordem do pedido (Contas | Zap | E-mails), não a A–Z.
  for (const [g, abas] of GRUPOS) if (g !== 'Atendimento') assert.deepEqual(az(abas.map(([n]) => n)), abas.map(([n]) => n), `${g}: abas em A–Z`)
  assert.equal(SUBABAS.length, 29, 'M-1119: mais 2 (Conta financeira › Banco e Categoria). M-1117: o mesmo número (o Parceiro modelo virou Parceiro › Categoria). M-755: menos Celular, E-mail e Servidor, mais E-mails; M-857: menos E-mails; M-919: mais Venda › Equipe; M-972: mais Cliente modelo e Fornecedor modelo; M-1068: mais Financeiro › Conta financeira; M-1094: mais Financeiro › Categoria; M-1103: as 4 de Fornecedor/Cliente viraram 2 (Parceiro e Parceiro modelo); M-1106: mais Financeiro › Regra de lançamento; M-1116: a Categoria virou 3 (Contas › Categoria, Grupo e Tipo). Antes:')
  assert.equal(SUBABAS.length - 2 - 2 + 2 - 1 - 1 - 2 + 3 - 1 + 1 - 1, 25, 'as 15 de antes, Situação, Redes sociais (M-720), Contas e Zap (M-731), Fornecedor e Cliente (M-726), Pedidos › Reembolso (M-746) e Marketing › Insumos e Tipos (M-789) e Venda › Equipe (M-919)')
  for (const g of nav.TABS_CADASTROS_GRUPO) {
    assert.ok(g.abas?.length && !g.resource && !g.adminOnly, `${g.label}: grupo sem permissão própria (vale a de cada aba)`)
    // M-1116: só a Financeiro › Contas tem abas dentro (a quarta fileira), cada uma com caminho próprio.
    for (const t of g.abas.flatMap((a) => a.abas ?? [a])) assert.ok(!t.abas && t.to.startsWith('/cadastros/') && t.to !== '/cadastros', `${g.label}: abas com caminho próprio`)
  }
  assert.deepEqual(nav.TABS_CADASTROS_GRUPO.flatMap((g) => g.abas.filter((t) => t.abas).map((t) => `${g.label} › ${t.label}`)), ['Financeiro › Conta financeira', 'Financeiro › Contas', 'Financeiro › Parceiro'])
  for (const nome of ['Conta financeira', 'Contas', 'Parceiro']) {
    const comSub = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Financeiro').abas.find((t) => t.label === nome)
    assert.deepEqual(comSub.abas.map((t) => [t.label, t.to, t.resource]), GRUPOS.find(([g]) => g === 'Financeiro')[1].find(([n]) => n === nome)[4].map(([n, to, r]) => [n, to, r]))
    assert.ok(!comSub.resource && !comSub.adminOnly, `${nome}: sem permissão própria (vale a de cada subaba)`)
  }
  // Só de administrador: Origem fiscal (M-533), Cliente e Fornecedor (M-726, 10/12/2026), Cliente
  // modelo e Fornecedor modelo (M-972, 16/12/2026), Insumos e Tipos (M-789, 11/12/2026), Equipe (M-919,
  // 15/12/2026) e o Zap (M-731).
  assert.deepEqual(nav.TABS_CADASTROS_GRUPO.flatMap((g) => g.abas).flatMap((t) => t.abas ?? [t]).filter((t) => t.adminOnly).map((t) => t.label), ['Origem fiscal', 'Banco', 'Categoria', 'Conta financeira', 'Categoria', 'Grupo', 'Tipo', 'Categoria', 'Parceiro', 'Regra de lançamento', 'Insumos', 'Tipos', 'Equipe', 'Zap'])
  // M-731: as duas do Atendimento só com a chave `atendimento` do /me (vale até para administrador).
  assert.deepEqual(nav.TABS_CADASTROS_GRUPO.flatMap((g) => g.abas).filter((t) => t.soComChave).map((t) => [t.label, t.soComChave]), [['Contas', 'atendimento'], ['Zap', 'atendimento']])
  // Grupo ou aba nova em qualquer posição da lista entra no lugar da A–Z (as listas são ordenadas na hora).
  const fonte = ler('../lib/navGroups.ts')
  // M-731: os 6 em A–Z e, depois, o Atendimento (no fim).
  assert.match(fonte, /export const TABS_CADASTROS_GRUPO: RouteTab\[\] = \[\.\.\.abasEmOrdemAZ\(\[/)
  assert.equal((fonte.slice(fonte.indexOf('export const TABS_CADASTROS_GRUPO'), fonte.indexOf('export function grupoDaRota')).match(/abas: abasEmOrdemAZ\(\[/g) || []).length, 9, 'as abas de cada grupo também em A–Z (M-755: sem Contas; o Atendimento na ordem do pedido; M-1116: e as subabas da Financeiro › Contas; M-1117: e as da Financeiro › Parceiro; M-1119: e as da Financeiro › Conta financeira)')

  // A primeira fileira: sem Marcas, Redes Sociais, Produtos e Centro de custo; a aba Cadastros é
  // o grupo (como Integrações) e não muda.
  for (const fora of ['Marcas', 'Redes Sociais', 'Redes sociais', 'Produtos', 'Centro de custo']) {
    assert.ok(!rotulos(nav.TABS_CADASTROS).includes(fora), `${fora} saiu da primeira fileira`)
  }
  const cadastros = nav.TABS_CADASTROS.find((t) => t.label === 'Cadastros')
  assert.equal(cadastros.abas, nav.TABS_CADASTROS_GRUPO)
  assert.equal(cadastros.to, '/cadastros')
  assert.equal(cadastros.resource, undefined, 'a permissão é a de cada sub-aba')
  assert.deepEqual(nav.tabRoutes(cadastros), SUBABAS.map(([, to]) => to), 'marcada em todas as abas de todos os grupos')
  // Cada grupo fica marcado nas abas dele (e só nelas).
  for (const g of nav.TABS_CADASTROS_GRUPO) assert.deepEqual(nav.tabRoutes(g), g.abas.flatMap((t) => (t.abas ?? [t]).map((d) => d.to)), g.label)

  // O clique em Cadastros: a primeira sub-aba que a pessoa vê.
  const aba = (u) => nav.allowedTabs(nav.TABS_CADASTROS, u).find((t) => t.label === 'Cadastros')
  const ADMIN = P({ role: 'admin' })
  assert.equal(aba(ADMIN).to, '/cadastros/centro-custo', 'administrador: Centro de custo (M-654)')
  // M-731: sem a chave `atendimento`, nem o administrador vê o grupo Atendimento; com ela, as 24.
  // M-857: a E-mails (que seguia a permissão email_padroes, sem a chave) saiu.
  const doAtendimento = ([n]) => n.startsWith('Atendimento › ')
  assert.deepEqual(nomeCompleto(ADMIN), SUBABAS.filter((s) => !doAtendimento(s)).map(([n]) => n), 'administrador vê as 22 (M-533: com Origem fiscal; M-720: com Redes sociais; M-726: Financeiro; M-857: sem E-mails; M-919: com Equipe; M-972: com Cliente modelo e Fornecedor modelo)')
  const ADMIN_AT = P({ role: 'admin', atendimento: true })
  assert.deepEqual(nomeCompleto(ADMIN_AT), SUBABAS.map(([n]) => n), 'administrador com o Atendimento: as 24')
  assert.equal(aba(ADMIN_AT).to, '/cadastros/centro-custo', 'a entrada não muda')
  assert.equal(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, ADMIN_AT).at(-1).to, '/cadastros/atendimento-contas', 'o clique em Atendimento: Contas')
  // Quem vê o Atendimento e não é administrador: só Contas (o Zap é só de administrador); se é a
  // única tela de Cadastros que vê, o clique em Cadastros leva a ela. Prévia 176 (M-994): só com a caixinha
  // `cadastro_atendimento` (Ver); sem ela, nada do Atendimento.
  const cx = { cadastro_atendimento: v }
  const so = P({ role: 'user', atendimento: true, permissions: cx })
  assert.deepEqual(nomeCompleto(so), ['Atendimento › Contas'])
  assert.equal(aba(so).to, '/cadastros/atendimento-contas')
  assert.deepEqual(nomeCompleto(P({ role: 'user', atendimento: true, permissions: {} })), [], 'sem a caixinha: nada')
  assert.equal(aba(P({ role: 'user', atendimento: true, permissions: {} })), undefined, 'sem a caixinha: sem a aba Cadastros')
  assert.deepEqual(nomeCompleto(P({ role: 'user', atendimento: true, permissions: { ...cx, marcas: v } })), ['Marketing › Marcas x sites', 'Atendimento › Contas'])
  assert.deepEqual(nomeCompleto(P({ role: 'user', atendimento: true, permissions: { marcas: v } })), ['Marketing › Marcas x sites'], 'sem a caixinha: sem a Contas')
  assert.deepEqual(nomeCompleto(P({ role: 'user', atendimento: false, permissions: { marcas: v } })), ['Marketing › Marcas x sites'], 'atendimento: false não vê')
  // O clique em cada grupo: a primeira aba dele que a pessoa vê (M-1103: ou a de entrada, o Parceiro).
  assert.deepEqual(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, ADMIN).map((g) => [g.label, g.to]), [
    ['Conciliação', '/cadastros/centro-custo'], ['Estoque', '/cadastros/produtos-categoria'],
    ['Financeiro', '/cadastros/financeiro-parceiro'], ['Marketing', '/cadastros/marketing-insumos'], ['Pedidos', '/cadastros/pedidos-servicos'], ['Venda', '/cadastros/categoria-venda'],
  ], 'M-857: sem a chave `atendimento`, o administrador não vê mais o grupo Atendimento (a E-mails saiu)')
  const casos = [
    // [permissões, abas que vê (Grupo › Aba)]
    // M-755: Celular, E-mail e Servidor subiram para a aba Contas: só com `cadastro`, nada aqui.
    [{ cadastro: v }, []],
    // M-857: a E-mails saiu; só `email_padroes` não abre aba (vale na janela do e-mail da Marcas x sites).
    [{ email_padroes: v }, []],
    [{ cadastro_produtos: v }, ['Conciliação › Centro de custo', 'Estoque › Categoria', 'Estoque › Composição', 'Estoque › Condições', 'Estoque › Cor', 'Estoque › Modelo', 'Estoque › Tag de envio', 'Pedidos › Serviços', 'Pedidos › Situação', 'Pedidos › Transições', 'Venda › Categoria']],
    [{ marcas: v }, ['Marketing › Marcas x sites']],
    [{ redes_sociais: v }, ['Marketing › Marcas x redes sociais', 'Marketing › Redes sociais']],
    [{ marcas: v, redes_sociais: v }, ['Marketing › Marcas x redes sociais', 'Marketing › Marcas x sites', 'Marketing › Redes sociais']],
    // quem não via nenhuma das telas de antes não ganha sub-aba (nem com outras de Cadastros)
    [{ lojas_info: v, empresa: v, segmentos: v, integracoes: v }, []],
    // "edit" sem "view" não abre (mesma regra do useCan)
    [{ cadastro: { edit: true } }, []],
  ]
  for (const [permissions, esperado] of casos) {
    const u = P({ role: 'user', permissions })
    assert.deepEqual(nomeCompleto(u), esperado, JSON.stringify(permissions))
    if (esperado.length) assert.equal(aba(u).to, SUBABAS.find(([n]) => n === esperado[0])[1], 'leva à primeira que vê')
    else assert.equal(aba(u), undefined, 'sem nenhuma, sem a aba Cadastros')
  }
  // Quem não é administrador não vê Origem fiscal; o grupo Estoque leva à primeira que a pessoa vê.
  const produtos = P({ role: 'user', permissions: { cadastro_produtos: v } })
  assert.equal(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, produtos).find((g) => g.label === 'Estoque').to, '/cadastros/produtos-categoria')
  // M-726: o grupo Financeiro é só de administrador (nem com todas as permissões dos Cadastros).
  const todas = Object.fromEntries(['cadastro', 'cadastro_produtos', 'marcas', 'redes_sociais', 'valuation'].map((r) => [r, { view: true, edit: true, delete: true }]))
  assert.ok(!rotulos(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, P({ role: 'user', permissions: todas }))).includes('Financeiro'))
  // M-789: Insumos e Tipos também (nem com todas); o Marketing de quem não é administrador abria em Marcas.
  // M-857 (13/12/2026): com o nome "Marcas x sites", a A–Z põe a Marcas x redes sociais antes: o grupo
  // abre nela (para quem vê as duas).
  const mktTodas = nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, P({ role: 'user', permissions: todas })).find((g) => g.label === 'Marketing')
  assert.equal(mktTodas.to, '/cadastros/redes-sociais')
  assert.ok(!nomeCompleto(P({ role: 'user', permissions: todas })).some((n) => /Insumos|Tipos/.test(n)))
  // Grupo em que a pessoa não vê nenhuma aba some da fileira.
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, P({ role: 'user', permissions: { marcas: v, cadastro: v } }))), ['Marketing'], 'M-755: sem Contas')

  // grupoDaRota: o grupo aberto (o da tela); fora de uma aba do grupo, nenhum.
  for (const [g, abas] of GRUPOS) for (const [, to] of folhas(abas)) {
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, to).label, g, to)
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, `${to}/algo`).label, g, `${to}/algo`)
  }
  for (const fora of ['/cadastros', '/cadastros/pedidos', '/store-info', '/cadastros/lojas', '/integrations', '/cadastros/lojas-celular', '/cadastros/plataforma']) {
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, fora), undefined, fora)
  }
}

// ═══════════════════════════════════════════════ M-442: a aba de entrada do grupo Cadastros
{
  // Marcada num lugar só: Centro de custo (M-654; era Categoria de venda, hoje Venda categoria).
  // M-692: as abas de dentro de cada grupo também (a de entrada é Conciliação › Centro de custo).
  // M-1103 (18/12/2026): e Financeiro › Parceiro, a de entrada do grupo Financeiro (só administrador, que
  // vê o Centro de custo antes: o clique em Cadastros não muda).
  // M-1117: a aba Parceiro (que tem as subabas) e, dentro dela, a subaba Parceiro.
  // M-1119: dentro da aba Conta financeira, a subaba Conta financeira (o grupo continua abrindo no Parceiro).
  const entradas = [...nav.TABS_CADASTROS, ...nav.TABS_CADASTROS_GRUPO.flatMap((g) => [g, ...g.abas.flatMap((t) => [t, ...(t.abas ?? [])])]), ...nav.TABS_INTEGRACOES].filter((t) => t.entrada)
  assert.deepEqual(tos(entradas), ['/cadastros/centro-custo', '/cadastros/financeiro-conta-financeira', '/cadastros/financeiro-parceiro', '/cadastros/financeiro-parceiro'])
  assert.deepEqual(rotulos(entradas), ['Centro de custo', 'Conta financeira', 'Parceiro', 'Parceiro'])
  const parceiroAdmin = nav.allowedTabs(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, P({ role: 'admin' })).find((g) => g.label === 'Financeiro').abas, P({ role: 'admin' })).find((t) => t.label === 'Parceiro')
  assert.equal(parceiroAdmin.to, '/cadastros/financeiro-parceiro', 'M-1117: o clique em Parceiro abre na subaba Parceiro (não na Categoria, a primeira na A–Z)')
  for (const g of nav.TABS_CADASTROS_GRUPO) assert.ok(g.abas.filter((t) => t.entrada).length <= 1, `${g.label}: no máximo uma de entrada`)
  // O link do grupo na fileira leva à de entrada (o Financeiro, ao Parceiro); sem ela, à primeira.
  const doAdmin = nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, P({ role: 'admin' }))
  assert.equal(doAdmin.find((g) => g.label === 'Financeiro').to, '/cadastros/financeiro-parceiro')
  assert.equal(doAdmin.find((g) => g.label === 'Estoque').to, '/cadastros/produtos-categoria')
  assert.equal(nav.destinoDoGrupo(nav.TABS_CADASTROS_GRUPO, P({ role: 'admin' })), '/cadastros/centro-custo')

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
  // M-1103 (18/12/2026): o link do grupo na fileira também leva à de entrada (era à primeira); a ordem e a
  // lista não mudam.
  assert.deepEqual(tos(nav.allowedTabs(abas, ADMIN)), ['/aba-de-mentira', '/cadastros/b-entrada', '/contas', '/empresas'], 'a ordem e a lista não mudam')
  assert.deepEqual(tos(nav.allowedTabs(abas, com('marcas', 'empresa'))), ['/cadastros/a-antes', '/empresas'], 'quem não vê a de entrada: a primeira que vê')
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
    // M-857 (13/12/2026): a E-mails saiu; o endereço leva à Marcas x sites (a janela do e-mail).
    ['/email-padroes', '/cadastros/marcas'],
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
    // M-692: Pedidos › Situação, com a permissão das vizinhas.
    ['cadastro-pedidos-situacao.vue', '/cadastros/pedidos-situacao', 'cadastro_produtos'],
    // M-746: Pedidos › Reembolso, com a permissão das vizinhas. M-832: virou Pedidos › Serviços (a
    // Reembolso só redireciona).
    ['cadastro-pedidos-servicos.vue', '/cadastros/pedidos-servicos', 'cadastro_produtos'],
    // M-720: Marketing › Redes sociais, com a permissão da Marcas x redes sociais.
    ['redes-sociais-cadastro.vue', '/cadastros/redes-sociais-cadastro', 'redes_sociais'],
  ]) {
    const s = ler(`../pages/${arquivo}`)
    assert.match(s, new RegExp(`definePageMeta\\(\\{[\\s\\S]{0,250}path: '${caminho.replace(/\//g, '\\/')}',\\s*middleware: \\['permission'\\],\\s*permission: \\{ resource: '${recurso}', action: 'view' \\},\\s*\\}\\)`), arquivo)
    assert.match(s, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/, `${arquivo}: as duas fileiras no topo de Cadastros`)
  }
  // M-533: Origem fiscal, no caminho novo, só de administrador (middleware admin) e com as duas fileiras.
  {
    const s = ler('../pages/cadastro-origem-fiscal.vue')
    assert.match(s, /definePageMeta\(\{\s*path: '\/cadastros\/origem-fiscal',\s*middleware: \['admin'\],\s*\}\)/, 'cadastro-origem-fiscal.vue')
    assert.match(s, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/, 'cadastro-origem-fiscal.vue: as duas fileiras no topo de Cadastros')
  }
  // M-789: Marketing › Insumos e Tipos, só de administrador (middleware admin), com as duas fileiras.
  // M-919: e a Venda › Equipe. M-1068: e a Financeiro › Conta financeira (era a aba Banco). M-1094: e a
  // Financeiro › Categoria.
  for (const [arquivo, caminho] of [['cadastro-marketing-insumos.vue', '/cadastros/marketing-insumos'], ['cadastro-marketing-tipos.vue', '/cadastros/marketing-tipos'], ['cadastro-venda-equipe.vue', '/cadastros/venda-equipe'], ['cadastro-conta-financeira.vue', '/cadastros/financeiro-conta-financeira'], ['cadastro-financeiro-categoria.vue', '/cadastros/financeiro-categoria'], ['cadastro-financeiro-regra-lancamento.vue', '/cadastros/financeiro-regra-lancamento']]) {
    const s = ler(`../pages/${arquivo}`)
    assert.match(s, new RegExp(`definePageMeta\\(\\{\\s*path: '${caminho.replace(/\//g, '\\/')}',\\s*middleware: \\['admin'\\],\\s*\\}\\)`), arquivo)
    assert.match(s, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/, `${arquivo}: as duas fileiras no topo de Cadastros`)
  }
  // M-413 e M-414: as páginas das 15 sub-abas — o topo de Cadastros, sem RouteTabs nem PageHeader.
  // M-692: e a de Pedidos › Situação; nas oito, a moldura conta as três fileiras (100vh − 340px).
  // M-731: e as duas do Atendimento (Contas e Zap). M-720: e a Marketing › Redes sociais.
  // M-755: cadastros/lojas.vue saiu daqui (subiu para a aba Contas; a fileira dela é a CadastrosContasAbas).
  // M-1119: e as três da Conta financeira (Banco, Categoria e Conta financeira).
  const QUATRO_FILEIRAS = ['cadastro-financeiro-categoria.vue', 'cadastro-financeiro-grupo-tipo.vue', 'cadastro-financeiro.vue', 'cadastro-financeiro-modelo.vue', 'cadastro-conta-financeira.vue', 'cadastro-conta-financeira-cadastros.vue']
  for (const arquivo of ['cadastro-produtos.vue', 'cadastro-centro-custo.vue', 'cadastro-pedidos-transicoes.vue', 'marcas.vue', 'redes-sociais.vue', 'cadastro-origem-fiscal.vue', 'cadastro-pedidos-situacao.vue', 'cadastro-pedidos-servicos.vue', 'cadastro-atendimento-contas.vue', 'cadastro-atendimento-zap.vue', 'cadastro-financeiro.vue', 'cadastro-financeiro-modelo.vue', 'redes-sociais-cadastro.vue', 'cadastro-marketing-insumos.vue', 'cadastro-marketing-tipos.vue', 'cadastro-venda-equipe.vue', 'cadastro-conta-financeira.vue', 'cadastro-conta-financeira-cadastros.vue', 'cadastro-financeiro-categoria.vue', 'cadastro-financeiro-grupo-tipo.vue', 'cadastro-financeiro-regra-lancamento.vue']) {
    const t = parse(ler(`../pages/${arquivo}`)).descriptor.template.content
    assert.equal((t.match(/<CadastrosTopo>/g) || []).length, 1, `${arquivo}: um topo`)
    assert.match(t, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/, `${arquivo}: a 2ª fileira no topo`)
    assert.doesNotMatch(t, /<RouteTabs\b|<PageHeader\b/, `${arquivo}: sem RouteTabs nem PageHeader`)
    assert.match(t, /^\s*<div class="space-y-4 lg:-mb-\[3px\]">/, `${arquivo}: 16px entre os blocos (13 da barra à moldura) e a página sem rolar 3px`)
    assert.match(t, /<template #barra>/, `${arquivo}: a barra no topo`)
    // M-1116: com a quarta fileira (Financeiro › Contas), 50px a mais (390).
    if (QUATRO_FILEIRAS.includes(arquivo)) assert.ok(t.includes('lg:max-h-[max(240px,calc(100vh-390px))]'), `${arquivo}: moldura de quatro fileiras`)
    else assert.ok(t.includes('lg:max-h-[max(240px,calc(100vh-340px))]'), `${arquivo}: moldura de três fileiras`)
    assert.doesNotMatch(t, /calc\(100vh-290px\)/, `${arquivo}: saiu a altura de duas fileiras`)
  }

  // O vue-router de verdade com o caminho de cada página (definePageMeta.path; /cadastros é o
  // index): cada uma das 15 sub-abas (M-533: com Origem fiscal; M-692: 16, com Pedidos › Situação) abre exatamente
  // uma página, com o :aba certo, e caminho inventado não abre nenhuma.
  const { createRouter, createMemoryHistory } = require('vue-router')
  const caminhoDe = (arquivo) => /definePageMeta\(\{[\s\S]*?\bpath: '([^']+)'/.exec(ler(`../pages/${arquivo}`))?.[1]
  const paginas = ['cadastros/lojas.vue', 'cadastro-produtos.vue', 'marcas.vue', 'redes-sociais.vue', 'cadastro-centro-custo.vue', 'cadastro-pedidos-transicoes.vue', 'cadastro-origem-fiscal.vue', 'cadastro-pedidos-situacao.vue', 'cadastro-pedidos-servicos.vue', 'cadastro-atendimento-contas.vue', 'cadastro-atendimento-zap.vue', 'cadastro-financeiro.vue', 'cadastro-financeiro-modelo.vue', 'redes-sociais-cadastro.vue', 'cadastro-marketing-insumos.vue', 'cadastro-marketing-tipos.vue', 'cadastro-venda-equipe.vue', 'cadastro-conta-financeira.vue', 'cadastro-conta-financeira-cadastros.vue', 'cadastro-financeiro-categoria.vue', 'cadastro-financeiro-grupo-tipo.vue', 'cadastro-financeiro-regra-lancamento.vue']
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
    'cadastro-pedidos-situacao.vue': ['/cadastros/pedidos-situacao'],
    // M-832: a Reembolso saiu (só redireciona, fora da lista); Serviços no lugar.
    'cadastro-pedidos-servicos.vue': ['/cadastros/pedidos-servicos'],
    'cadastro-atendimento-contas.vue': ['/cadastros/atendimento-contas'],
    'cadastro-atendimento-zap.vue': ['/cadastros/atendimento-zap'],
    // M-726/M-1103: o Parceiro (era Fornecedor e Cliente, a mesma página pelo :aba).
    'cadastro-financeiro.vue': ['/cadastros/financeiro-parceiro'],
    // M-972/M-1103: o Parceiro modelo (era Cliente modelo e Fornecedor modelo).
    'cadastro-financeiro-modelo.vue': ['/cadastros/financeiro-parceiro-modelo'],
    // M-1068: Financeiro › Conta financeira (era a aba Banco, pages/bancos.vue).
    'cadastro-conta-financeira.vue': ['/cadastros/financeiro-conta-financeira'],
    // M-1119: Financeiro › Conta financeira › Banco e Categoria (a mesma página pelo :aba).
    'cadastro-conta-financeira-cadastros.vue': ['/cadastros/financeiro-conta-banco', '/cadastros/financeiro-conta-categoria'],
    // M-1094: Financeiro › Categoria (M-1116: Financeiro › Contas › Categoria).
    'cadastro-financeiro-categoria.vue': ['/cadastros/financeiro-categoria'],
    // M-1116: Financeiro › Contas › Grupo e Tipo (a mesma página pelo :aba).
    'cadastro-financeiro-grupo-tipo.vue': ['/cadastros/financeiro-categoria-grupo', '/cadastros/financeiro-categoria-tipo'],
    // M-1106: Financeiro › Regra de lançamento.
    'cadastro-financeiro-regra-lancamento.vue': ['/cadastros/financeiro-regra-lancamento'],
    'redes-sociais-cadastro.vue': ['/cadastros/redes-sociais-cadastro'],
    // M-789: Marketing › Insumos e Tipos.
    'cadastro-marketing-insumos.vue': ['/cadastros/marketing-insumos'],
    'cadastro-marketing-tipos.vue': ['/cadastros/marketing-tipos'],
    // M-919: Venda › Equipe.
    'cadastro-venda-equipe.vue': ['/cadastros/venda-equipe'],
  }
  // M-755: Celular, E-mail e Servidor (cadastros/lojas.vue) saíram do grupo e E-mails (/email-padroes,
  // página sem caminho próprio) entrou; M-857: a E-mails saiu; M-919: a Equipe entrou; M-972: Cliente
  // modelo e Fornecedor modelo entraram; M-1068: a Conta financeira entrou; M-1094: a Categoria entrou; M-1106: a Regra de
  // lançamento entrou. Cada uma numa página.
  assert.deepEqual(Object.entries(esperado).filter(([a]) => a !== 'cadastros/lojas.vue').flatMap(([, tos]) => tos).sort(),
    SUBABAS.map(([, to]) => to).sort(), 'cada uma numa página')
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
    for (const nada of ['/cadastros/lojas', '/cadastros/lojas-dominio', '/cadastros/produtos', '/cadastros/x', '/marcas', '/email-padroes', '/cadastro-produtos', '/cadastro-pedidos-transicoes', '/cadastros/pedidos', '/cadastros/situacao', '/cadastro-pedidos-situacao']) {
      assert.deepEqual(abre(nada), [], `${nada}: nenhuma página (os antigos vão pelo redirect)`)
    }
  } finally {
    console.warn = avisar
  }
  // As outras telas de Cadastros (Empresas, Lojas, Integrações…) seguem só com a primeira fileira.
  // M-755: E-mails virou Cadastros › Atendimento › E-mails (as fileiras do grupo); as Contas (tabela,
  // Celular, E-mail, Servidor e Plataforma) têm a fileira delas (CadastrosContasAbas).
  for (const p of ['store-info.vue', 'cadastros/lojas.vue', 'cadastro-plataforma.vue', 'companies/index.vue', 'integrations.vue', 'envios-threema.vue']) {
    assert.doesNotMatch(ler(`../pages/${p}`), /CadastrosSubAbas/, p)
  }
  // M-857 (13/12/2026): a página email-padroes.vue saiu (o endereço vai pelo redirect).
  assert.ok(!fs.existsSync(path.join(__dirname, '../pages/email-padroes.vue')), 'M-857: sem a página E-mails')

  // A segunda fileira: o RouteTabs no desenho da primeira (sem `sub`, que é o das abas de
  // Integrações). M-692: são duas no mesmo desenho — a dos 6 grupos e, embaixo, a das abas do grupo
  // aberto (grupoDaRota) —, as duas mesmo com uma aba só (`mesmo-com-uma`).
  const sub = ler('../components/CadastrosSubAbas.vue')
  assert.match(sub, /import \{ grupoDaRota, TABS_CADASTROS_GRUPO \} from '~\/lib\/navGroups'/)
  assert.match(sub, /const grupo = computed\(\(\) => grupoDaRota\(TABS_CADASTROS_GRUPO, route\.path\)\)/)
  const subTpl = parse(sub).descriptor.template.content
  const tags = subTpl.match(/<RouteTabs\b[^>]*>/g) || []
  // M-1116: e a quarta (as subabas da aba aberta, só quando ela tem abas dentro: Financeiro › Contas).
  assert.equal(tags.length, 3, 'duas fileiras e, quando a aba tem abas dentro, a quarta')
  assert.match(tags[2].replace(/\s+/g, ' '), /^<RouteTabs v-if="aba\?\.abas" :tabs="aba\.abas" mesmo-com-uma :aria-label="`Subabas de \$\{aba\.label\}`" data-subabas-aba-cadastros \/>$/)
  assert.match(sub, /const aba = computed\(\(\) => \(grupo\.value\?\.abas \? grupoDaRota\(grupo\.value\.abas, route\.path\) : undefined\)\)/)
  assert.match(tags[0], /^<RouteTabs :tabs="TABS_CADASTROS_GRUPO" mesmo-com-uma aria-label="Sub-abas de Cadastros" data-subabas-cadastros \/>$/)
  assert.match(tags[1].replace(/\s+/g, ' '), /^<RouteTabs v-if="grupo\?\.abas" :tabs="grupo\.abas" mesmo-com-uma :aria-label="`Abas de \$\{grupo\.label\}`" data-abas-grupo-cadastros \/>$/)
  for (const t of tags) assert.doesNotMatch(t, /\ssub[\s/>]|\slegado[\s/>]/, 'sem o `sub` nem o `legado` do RouteTabs: o desenho da primeira fileira')
  assert.doesNotMatch(sub, /#[0-9a-fA-F]{3,6}\b|rgb\(|bg-(blue|yellow|amber|sky|indigo)-\d|text-white/, 'cor só pelo tema')
  // M-417: em Sincronizações, Alertas e Histórico o sub vem do components/IntegracoesTopo.vue.
  for (const p of ['pages/integrations.vue', 'components/IntegracoesTopo.vue']) {
    assert.match(ler(`../${p}`), /<RouteTabs :tabs="TABS_INTEGRACOES" sub \/>/, `${p}: o sub de Integrações não mudou`)
  }

  // Histórico: o nome de cada aba (prefixo mais longo vence o "/cadastros" de antes). M-692: grupo ›
  // aba onde o nome mostrado mudou; o de antes fica em TELAS_RENOMEADAS.
  const nomes = ler('../../api/app/historico/nomes.py')
  for (const [, abas] of GRUPOS) for (const [, to, , historico] of folhas(abas)) {
    assert.ok(nomes.includes(`    "${to}": "${historico}",`), `nomes.py: ${to}`)
  }
  // M-1116: o nome de antes da Categoria do Financeiro sai com o de hoje. M-1117: e o do Parceiro modelo.
  assert.ok(nomes.includes('    "Cadastros › Financeiro › Categoria": "Cadastros › Financeiro › Contas › Categoria",'))
  assert.ok(nomes.includes('    "Cadastros › Financeiro › Parceiro modelo": "Cadastros › Financeiro › Parceiro › Categoria",'))
  for (const [antes, hoje] of [
    ['Contas celular', 'Contas › Celular'], ['Contas e-mail', 'Contas › E-mail'], ['Contas servidor', 'Contas › Servidor'],
    ['Estoque categoria', 'Estoque › Categoria'], ['Estoque composição', 'Estoque › Composição'], ['Estoque condições', 'Estoque › Condições'],
    ['Estoque cor', 'Estoque › Cor'], ['Estoque modelo', 'Estoque › Modelo'], ['Pedidos transições', 'Pedidos › Transições'],
    ['Venda categoria', 'Venda › Categoria'],
  ]) assert.ok(nomes.includes(`    "Cadastros › ${antes}": "Cadastros › ${hoje}",`), `nomes.py: ${antes} → ${hoje}`)
  for (const antigo of ['/cadastros', '/marcas', '/redes-sociais', '/cadastro-produtos', '/cadastro-centro-custo']) {
    assert.ok(nomes.includes(`    "${antigo}": "Cadastros`), `nomes.py: ${antigo} fica para os registros antigos`)
  }
}

// ═══════════════════════════════════════════════ /cadastros (pages/cadastros/index.vue)
{
  const { descriptor } = parse(ler('../pages/cadastros/index.vue'))
  const src = descriptor.scriptSetup.content
  assert.match(src, /import \{ destinoDoGrupo, TABS_CADASTROS_CONTAS, TABS_CADASTROS_GRUPO \} from '~\/lib\/navGroups'/)
  // O middleware de verdade, com navigateTo e o usuário falsos.
  const meta = src.slice(src.indexOf('definePageMeta('))
  let capturado = null
  new Function('definePageMeta', 'destinoDoGrupo', 'TABS_CADASTROS_CONTAS', 'TABS_CADASTROS_GRUPO', 'useAuthStore', 'navigateTo', transpile(meta))(
    (m) => { capturado = m }, nav.destinoDoGrupo, nav.TABS_CADASTROS_CONTAS, nav.TABS_CADASTROS_GRUPO, () => ({ user: usuario }),
    (alvo, opts) => ({ alvo, opts }),
  )
  var usuario = null
  const [mw] = capturado.middleware
  const ir = (u, to = { query: {}, hash: '' }) => { usuario = u; return mw(to) }
  assert.deepEqual(ir(P({ role: 'admin' }), { query: { x: '1' }, hash: '#a' }), {
    alvo: { path: '/cadastros/centro-custo', query: { x: '1' }, hash: '#a' }, opts: { replace: true },
  }, 'admin: Centro de custo (M-654), com a query')
  // M-755: Celular, E-mail e Servidor subiram para a aba Contas; o favorito /cadastros de quem só tem
  // `cadastro` continua abrindo Celular (a primeira da aba Contas que a pessoa vê).
  assert.equal(ir(P({ role: 'user', permissions: { cadastro: v } })).alvo.path, '/cadastros/lojas-celular', 'quem via a tela Cadastros: Celular')
  // M-857: a E-mails saiu; só com `email_padroes`, nenhuma aba de Cadastros.
  assert.equal(ir(P({ role: 'user', permissions: { email_padroes: v } })).alvo, '/403', 'M-857: sem a E-mails')
  assert.equal(ir(P({ role: 'user', permissions: { redes_sociais: v } })).alvo.path, '/cadastros/redes-sociais')
  assert.equal(ir(P({ role: 'user', permissions: { lojas_info: v } })).alvo.path, '/store-info', 'M-755: só com Contas, a tabela Contas')
  assert.equal(ir(P({ role: 'user', permissions: { empresa: v } })).alvo, '/403', 'sem nenhuma: 403, como o middleware permission')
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
  // M-413: o topo de Cadastros com a 2ª fileira; sem o título com o nome da sub-aba. M-755: a fileira é
  // a da aba Contas (Contas | Celular | E-mail | Plataforma | Servidor), não a do grupo Cadastros.
  assert.match(lojasTpl, /<CadastrosTopo>\s*(<!--[\s\S]*?-->\s*)?<CadastrosContasAbas \/>/)
  assert.doesNotMatch(lojasTpl, /CadastrosSubAbas/)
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
  // M-413: rola por dentro (cabeçalho parado) só a partir de 1024px, até 100vh − 340px (M-692; eram 290) e nunca
  // menos de 240px; abaixo disso, a página rola (só a rolagem de lado fica na moldura).
  // M-755: duas fileiras (a 1ª e a de Contas): 100vh − 290px.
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
  marketplaces: [...MARKETPLACES], // M-756: MARKETPLACES é reativo (segue o cadastro); a grade é texto puro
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
    for (const n of ['RouteTabs', 'CadastrosSubAbas', 'CadastrosContasAbas', 'Button', 'Input', 'Label']) {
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
    ['lojas-email', 'E-mail', ['sac@marca.com.br', 'vendas@marca.com.br']],
    ['lojas-celular', 'Celular', ['11987654321', '11912345678', '11900000000']],
    ['lojas-servidor', 'Servidor', ['101']],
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
    assert.ok(h.indexOf('>Cadastros</h1>') < h.indexOf('data-stub="RouteTabs"') && h.indexOf('data-stub="RouteTabs"') < h.indexOf('data-stub="CadastrosContasAbas"'), 'título, 1ª e a fileira de Contas (M-755)')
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
