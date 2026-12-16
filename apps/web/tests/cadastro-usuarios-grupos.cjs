// Run from apps/web: node tests/cadastro-usuarios-grupos.cjs
// Cadastros › Usuários e Grupos (08/12/2026, pedido do Marco): as permissões
// saem das caixinhas por pessoa (Configurações › Usuários e Permissões, que deixam de existir) e
// passam a ser de GRUPOS; a pessoa abre a soma dos grupos dela. As páginas e as janelas de verdade
// (pages/cadastro-usuarios.vue, pages/cadastro-usuarios-grupos.vue, components/UsuarioEditar.vue,
// components/UsuarioGrupoEditar.vue, components/LayoutColunasMenu.vue) e a peça de seleção de
// verdade, com um DUBLÊ do servidor (as pessoas e os grupos na memória, com a conta do servidor:
// a soma dos grupos, o que ganha e o que perde). Só dados FALSOS, nenhuma rede; os cliques rodam
// num DOM do jsdom. As regras do servidor de verdade: apps/api/tests/test_acesso_grupos.py.
//  (a) lib/acessoGrupos.ts: a cascata, a conta das telas, o resumo "Chamados (ver, editar)";
//  (b) o menu: a aba Usuários na primeira fileira de Cadastros (só administrador), com as duas
//      telas dentro; fora das sub-abas do grupo Cadastros e de Configurações;
//  (c) Usuários (M-952): a barra, as colunas sem E-mail, Bling e Editar, "Todas as tags", a linha
//      abre a janela e a caixinha só marca; a lixeira DESABILITA; "+ Incluir" pede Nome e Senha (4
//      números), mostra o erro embaixo do campo e abre a janela da pessoa nova;
//  (d) a janela da pessoa: a prévia do que ganha e perde, o Salvar grava a pessoa e os grupos, a
//      confirmação de quem perde tela, administrador sem grupo, ?editar=<id>;
//  (d2) a Equipe da pessoa e as contas das equipes pela lista de Cadastros › Venda › Equipe (M-923
//      e M-924); administrador não entra em equipe (M-945);
//  (e) Grupos: a lista, o grupo novo copiando de uma pessoa, a cascata, o "só conferir"
//      de quem muda com o "Salvar assim", o grupo com pessoas não é excluído.
const assert = require('node:assert/strict')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

// ═══════════════════════════════════════════════ os módulos de verdade
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// O Popover do Layout: aberto quando a tela manda (sem portal, dentro da própria página).
const passa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', attrs, slots.default?.()) }
const reka = {
  PopoverRoot: { setup: (_, { slots }) => () => slots.default?.() },
  PopoverTrigger: passa,
  PopoverPortal: { setup: (_, { slots }) => () => slots.default?.() },
  PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', attrs, slots.default?.()) },
}
const armazem = new Map()
const localStorageFalso = { getItem: (k) => armazem.get(k) ?? null, setItem: (k, v) => { armazem.set(k, String(v)) }, removeItem: (k) => { armazem.delete(k) } }
const sessao = { user: null } // quem está logado (useAuthStore)
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome.endsWith('.css')) return {}
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', 'localStorage', 'useAuthStore', transpile(ler(`${m[1]}/${m[2]}.ts`)))(exp, requerer, localStorageFalso, () => sessao)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const G = requerer('~/lib/acessoGrupos')
// 11/12/2026: o que a janela do grupo escreve embaixo da caixinha "A pessoa usa o Layout nesta tabela" da Pedidos.
const LEGENDA_PEDIDOS = 'Marcada: a pessoa usa o Layout e vê os pedidos de todas as situações. Desmarcada: quem é do Controle de Estoque fica só com as colunas de trabalho e com os pedidos Em aberto, Em digitação e Em andamento.'
const CAN = requerer('~/composables/useCan')
// As tabelas que entram nos grupos: lidas do registro de verdade do servidor
// (apps/api/app/services/acesso_colunas.py), como o GET /api/acesso/grupos as devolve.
function tabelasDoServidor() {
  const fonte = require('node:fs').readFileSync(require('node:path').resolve(__dirname, '../../api/app/services/acesso_colunas.py'), 'utf8')
  const tabelas = []
  for (const bloco of fonte.split(/^_[A-Z0-9_]+ = Tabela\(/m).slice(1)) {
    const campo = (nome) => new RegExp(`^    ${nome}="([^"]+)",$`, 'm').exec(bloco)[1]
    const colunas = [...bloco.matchAll(/^        Coluna\("([^"]+)", "([^"]+)"(, campos=\(([^)]*)\))?\),$/gm)].map((m) => ({ chave: m[1], rotulo: m[2], servidor: !!m[3] }))
    assert.equal(colunas.length, (bloco.split(/^TABELAS/m)[0].match(/^        Coluna\(/gm) || []).length, 'todas as colunas lidas')
    tabelas.push({ chave: campo('chave'), tela: campo('tela'), nome: campo('nome'), layout: !/^    layout=False,$/m.test(bloco), colunas })
  }
  return tabelas
}
const TABELAS = tabelasDoServidor()
const CONTAS = TABELAS.find((t) => t.chave === 'contas')

// ═══════════════════════════════════════════════ (a) lib/acessoGrupos.ts
{
  const nada = { view: false, edit: false, delete: false }
  // Excluir liga editar e ver; editar liga ver; desligar ver desliga tudo; desligar editar tira o excluir.
  assert.deepEqual(G.comCascata(nada, 'delete', true), { view: true, edit: true, delete: true })
  assert.deepEqual(G.comCascata(nada, 'edit', true), { view: true, edit: true, delete: false })
  assert.deepEqual(G.comCascata(nada, 'view', true), { view: true, edit: false, delete: false })
  assert.deepEqual(G.comCascata({ view: true, edit: true, delete: true }, 'view', false), nada)
  assert.deepEqual(G.comCascata({ view: true, edit: true, delete: true }, 'edit', false), { view: true, edit: false, delete: false })
  assert.deepEqual(G.comCascata({ view: true, edit: true, delete: true }, 'delete', false), { view: true, edit: true, delete: false })
  assert.deepEqual(G.comCascata(undefined, 'view', true), { view: true, edit: false, delete: false })
  // Só as telas da lista contam (as chaves soltas e as telas do e-mail ficam de fora).
  assert.equal(G.telasLigadas({ a: { view: true }, b: { view: false }, c: { view: true }, solta: true }, ['a', 'b']), 1)
  assert.equal(G.telasLigadas(null, ['a']), 0)
  // "Chamados (ver, editar) · Produtos (ver)", na ordem que o servidor manda.
  const rot = { chamados: 'Chamados', produtos: 'Produtos' }
  assert.equal(G.resumoDasMudancas([
    { tela: 'chamados', acao: 'view' }, { tela: 'chamados', acao: 'edit' }, { tela: 'produtos', acao: 'view' },
  ], rot), 'Chamados (ver, editar) · Produtos (ver)')
  assert.equal(G.resumoDasMudancas([{ tela: 'nova_tela', acao: 'delete' }], rot), 'nova_tela (excluir)', 'tela sem nome: a chave')
  assert.equal(G.resumoDasMudancas([], rot), '')
  assert.equal(G.semMudanca({ ganha: [], perde: [] }), true)
  assert.equal(G.semMudanca({ ganha: [{ tela: 'a', acao: 'view' }], perde: [] }), false)
  assert.equal(G.mesmosGrupos([2, 1], [1, 2]), true)
  assert.equal(G.mesmosGrupos([1], [1, 2]), false)
  // O texto da coluna Grupos.
  assert.equal(G.textoDosGrupos({ role: 'admin', grupos: [] }), 'Administrador')
  assert.equal(G.textoDosGrupos({ role: 'user', grupos: [] }), '', 'sem grupo: a tela põe o traço')
  assert.equal(G.textoDosGrupos({ role: 'user', grupos: [{ id: 2, nome: 'Vendas' }, { id: 3, nome: 'Ética' }, { id: 1, nome: 'Estoque' }] }), 'Estoque, Ética, Vendas', 'A–Z, venha como vier')
  // As tags de envio, com o ponto e em A–Z.
  assert.equal(G.nomesDasTags(['sp', 'cd']), '.cd, .sp')
  assert.equal(G.nomesDasTags(null), '')
  assert.equal(G.textoDosGrupos({ role: 'user', grupos: [{ id: 1, nome: 'Estoque' }, { id: 2, nome: 'Vendas' }] }), 'Estoque, Vendas')
  // ── as colunas das tabelas (09/12/2026)
  assert.deepEqual(TABELAS.map((t) => [t.chave, t.tela]).find(([c]) => c === 'contas'), ['contas', 'lojas_info'])
  // M-676: a coluna Exceções saiu de Contas (as regras ficam na janela da Restrição): 25 colunas.
  assert.equal(CONTAS.colunas.length, 25)
  assert.deepEqual(CONTAS.colunas.filter((c) => c.servidor).map((c) => c.rotulo), ['Responsável', 'Servidor', 'CNPJ', 'Banco', 'E-mail', 'Fone', 'Senha', 'End. Envio', 'End. Devolução', 'Obs', 'Bling ID'])
  // As mesmas chaves e os mesmos nomes do Layout da tela (pages/store-info.vue, COLUNAS), na ordem.
  {
    const pagina = ler('pages/store-info.vue')
    const lista = pagina.slice(pagina.indexOf('const COLUNAS'), pagina.indexOf(']\n', pagina.indexOf('const COLUNAS')))
    const daTela = [...lista.matchAll(/\{ chave: '([^']+)', rotulo: '([^']+)'/g)].map((m) => [m[1], m[2]])
    assert.deepEqual(CONTAS.colunas.map((c) => [c.chave, c.rotulo]), daTela, 'servidor e tela com as mesmas colunas de Contas')
  }
  const vazia = { ocultas: [], sem_layout: false }
  assert.deepEqual(G.escolhaDaTabela(null, 'contas'), vazia)
  assert.deepEqual(G.escolhaDaTabela({ contas: { ocultas: ['email'], sem_layout: true } }, 'contas'), { ocultas: ['email'], sem_layout: true })
  // Desligar e religar: as desligadas ficam na ordem da tabela; o Layout não muda.
  const semSenha = G.comColuna(CONTAS, vazia, 'password', false)
  assert.deepEqual(G.comColuna(CONTAS, semSenha, 'email', false), { ocultas: ['email', 'password'], sem_layout: false })
  assert.deepEqual(G.comColuna(CONTAS, { ocultas: ['email', 'password'], sem_layout: true }, 'email', true), { ocultas: ['password'], sem_layout: true })
  assert.equal(G.contagemDasColunas(CONTAS, vazia), 'todas as 25')
  assert.equal(G.contagemDasColunas(CONTAS, { ocultas: ['email', 'password'], sem_layout: false }), '23 de 25')
  assert.equal(G.resumoDaTabela(CONTAS, { ocultas: ['email', 'password'], sem_layout: true }), '23 de 25 · sem Layout')
  // 11/12/2026: a caixinha do Layout. Na Pedidos ela é também a trava do pessoal do Controle de Estoque
  // (apps/api/app/services/erp_acesso.py, layout_liberado): a legenda diz as duas coisas, em português simples.
  const DICA = 'Com o Layout, a pessoa arruma a ordem, esconde e filtra as colunas liberadas. Sem ele, ela vê as liberadas como estão.'
  for (const t of TABELAS.filter((x) => x.chave !== 'pedidos')) {
    assert.equal(G.legendaDoLayout(t), '', t.chave)
    assert.equal(G.dicaDoLayout(t), DICA, t.chave)
  }
  assert.equal(G.legendaDoLayout({ chave: 'pedidos' }), LEGENDA_PEDIDOS)
  assert.equal(G.dicaDoLayout({ chave: 'pedidos' }), LEGENDA_PEDIDOS, 'a dica da Pedidos é a própria legenda')
  assert.match(LEGENDA_PEDIDOS, /^Marcada: a pessoa usa o Layout e vê os pedidos de todas as situações\./)
  assert.match(LEGENDA_PEDIDOS, /Desmarcada: quem é do Controle de Estoque fica só com as colunas de trabalho e com os pedidos Em aberto, Em digitação e Em andamento\.$/)
  // Para o servidor: só as tabelas das telas que o grupo abre e só o que foge do padrão.
  const escolhas = { contas: { ocultas: ['password', 'nao_existe', 'email'], sem_layout: false } }
  assert.deepEqual(G.colunasParaGravar(escolhas, TABELAS, { lojas_info: { view: true } }), { contas: { ocultas: ['email', 'password'], sem_layout: false } })
  assert.deepEqual(G.colunasParaGravar(escolhas, TABELAS, { lojas_info: { view: false } }), {}, 'tela fechada: nada das colunas dela')
  assert.deepEqual(G.colunasParaGravar({ contas: vazia }, TABELAS, { lojas_info: { view: true } }), {}, 'tudo no padrão: nada')
  assert.equal(G.colunasDesligadas(escolhas, TABELAS, { lojas_info: { view: true } }), 2)
  assert.equal(G.textoDasColunas({ colunas: { contas: { ocultas: ['email', 'password'], sem_layout: true } }, permissoes: { lojas_info: { view: true } } }, TABELAS), 'Contas: sem E-mail, Senha · sem Layout')
  assert.equal(G.textoDasColunas({ colunas: {}, permissoes: { lojas_info: { view: true } } }, TABELAS), '')
  // Na tela da tabela: o que o /me trouxe; administrador vê tudo, sempre com Layout.
  const doMe = { contas: { ocultas: ['password'], sem_layout: true } }
  assert.deepEqual(G.colunasDaPessoa({ role: 'user', colunas: doMe }, 'contas'), { ocultas: ['password'], sem_layout: true })
  assert.deepEqual(G.colunasDaPessoa({ role: 'admin', colunas: doMe }, 'contas'), vazia)
  assert.deepEqual(G.colunasDaPessoa({ role: 'user', colunas: {} }, 'contas'), vazia)
  assert.deepEqual(G.colunasDaPessoa(null, 'contas'), vazia)

  // O Excel, como nas outras sub-abas de Cadastros: vírgula, tudo entre aspas (dobradas dentro) e o
  // BOM (abre com acento no Excel).
  const csv = G.csvDoExcel([['Nome', 'Grupos'], ['a "b"', 'x, y'], [null, 3]])
  assert.equal(csv.charCodeAt(0), 0xFEFF)
  assert.equal(csv.slice(1), '"Nome","Grupos"\n"a ""b""","x, y"\n"","3"')
  // O erro do servidor: a mensagem, o código ou o padrão.
  assert.equal(G.erroDaApi({ data: { detail: { code: 'grupo_repetido', message: 'Já existe um grupo com esse nome.' } } }, 'x'), 'Já existe um grupo com esse nome.')
  assert.equal(G.erroDaApi({ data: { detail: { code: 'grupo_repetido' } } }, 'x'), 'grupo_repetido')
  assert.equal(G.erroDaApi({}, 'Não consegui.'), 'Não consegui.')
  // As chaves guardadas no navegador têm maiúscula (não se confundem com as do catálogo do Threema).
  for (const p of ['pages/cadastro-usuarios.vue', 'pages/cadastro-usuarios-grupos.vue']) {
    for (const [, chave] of ler(p).matchAll(/(?:CHAVE_COLUNAS_OCULTAS = |chave: )'([^']+\.[^']+)'/g)) assert.match(chave, /^cadastroUsuarios(Grupos)?\.colunas(Ocultas|Ordem)$/, `${p}: ${chave}`)
  }
}

// ═══════════════════════════════════════════════ (b) o menu
{
  const rotulos = (abas) => abas.map((t) => t.label)
  const ADMIN = { role: 'admin', status: 'active', permissions: {} }
  const VENDAS = { role: 'user', status: 'active', permissions: { cadastro_produtos: { view: true }, configuracoes: { view: true } } }
  // Pedido do Marco (08/12/2026): "usuários vai lá pra cima" — uma aba da PRIMEIRA fileira de
  // Cadastros (só administrador, a última em A–Z), com as duas telas dentro, como Integrações; fora
  // da segunda fileira (as sub-abas do grupo Cadastros). Rotas fora de /cadastros/.
  assert.deepEqual(nav.TABS_USUARIOS.map((t) => [t.label, t.to, t.adminOnly, t.resource]), [
    ['Usuários', '/usuarios', true, undefined],
    ['Grupos', '/usuarios-grupos', true, undefined],
    // 09/12/2026: Tarefas saiu de Configurações e veio para cá (só na barra do administrador).
    ['Tarefas', '/tarefas', true, undefined],
    // M-967 (16/12/2026): o Histórico, para quem tem a chave `historico` do /me.
    ['Histórico', '/usuarios-historico', undefined, undefined],
  ])
  const daFileira = nav.TABS_CADASTROS.find((t) => t.label === 'Usuários')
  // M-967: a aba não é mais só do administrador (a subaba Histórico pode vir pelo grupo); cada subaba
  // guarda a sua regra.
  assert.ok(!daFileira.adminOnly && daFileira.abas === nav.TABS_USUARIOS)
  assert.deepEqual(nav.tabRoutes(daFileira), ['/usuarios', '/usuarios-grupos', '/tarefas', '/usuarios-historico'])
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CADASTROS, ADMIN)).slice(-2), ['Threema', 'Usuários'], 'no fim da primeira fileira (A–Z)')
  assert.ok(!rotulos(nav.allowedTabs(nav.TABS_CADASTROS, VENDAS)).includes('Usuários'), 'quem não é administrador não vê a aba')
  assert.deepEqual(nav.allowedTabs(nav.TABS_USUARIOS, VENDAS), [])
  assert.ok(!nav.TABS_CADASTROS_GRUPO.some((t) => t.label.startsWith('Usuários') || t.to.includes('usuarios')), 'fora das sub-abas do grupo Cadastros')
  // Tarefas fica em Usuários e as contas a pagar ficam no Financeiro.
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CONFIGURACOES, ADMIN)), ['Configurações'])
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CONFIGURACOES, VENDAS)), ['Configurações'])
  assert.ok(nav.TABS_CONFIGURACOES.every((t) => !t.abas), 'Configurações sem fileira de dentro')
}

// ═══════════════════════════════════════════════ o dublê do servidor
const ACOES = ['view', 'edit', 'delete']
const FORA = ['atendimento_email_leitura', 'atendimento_email_operacao']
// As telas de grupo do servidor: as do menu e mais uma que a matriz da tela não mostra.
// M-823 (Eduardo 12/12/2026): e as duas caixinhas que saíram do cadastro de grupos (o Gerente é só do administrador):
// o servidor continua aceitando as chaves (services/acesso_grupos.TELAS = os Resource de schemas/permissions.py), e o
// que está gravado fica; a janela do grupo não as mostra (composables/useCan.ts, RESOURCE_GROUPS).
const SAIRAM_DOS_GRUPOS = ['estoque_gerente', 'tabela_precos_tarefas']
const TELAS = [...CAN.RESOURCES.filter((r) => !FORA.includes(r)), 'atendimento', ...SAIRAM_DOS_GRUPOS].filter((v, i, a) => a.indexOf(v) === i)
const P = (v = false, e = false, d = false) => ({ view: v, edit: e, delete: d })
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const clone = (x) => JSON.parse(JSON.stringify(x))
const soma = (matrizes) => Object.fromEntries(TELAS.map((t) => [t, P(...ACOES.map((a) => matrizes.some((m) => m?.[t]?.[a] === true)))]))
const calcular = (atual, matrizes) => ({ ...clone(atual || {}), ...soma(matrizes) })
function diferenca(antes, depois) {
  const r = { ganha: [], perde: [] }
  for (const t of TELAS) for (const a of ACOES) {
    const [x, y] = [antes?.[t]?.[a] === true, depois?.[t]?.[a] === true]
    if (!x && y) r.ganha.push({ tela: t, acao: a })
    if (x && !y) r.perde.push({ tela: t, acao: a })
  }
  return r
}
const pessoa = (id, extra = {}) => ({
  id, email: `${id}@exemplo.test`, name: id, role: 'user', status: 'active', tuta: null, upseller: null, bling_login: null,
  adspower: null, duoke: null, threema: null, last_login_at: null, disabled_at: null, permissions: {}, has_password: false,
  stock_tags: null, commercial_team: null, sales_teams: null, marketing_teams: null, ...extra,
})
function BANCO() {
  return {
    logado: 'admin',
    usuarios: [
      pessoa('admin', { role: 'admin', name: 'Admin de sempre' }),
      // Vendas de hoje: três telas e a caixa de e-mail (fora dos grupos), mais uma chave solta.
      pessoa('londres', { name: 'londres', commercial_team: 1, threema: 'TSTL0001', permissions: { chamados: P(true, true), devolucoes: P(true), produtos: P(true), atendimento: P(true), atendimento_email_leitura: P(true), controle_estoque_see_all: true } }),
      pessoa('israel', { name: 'israel', commercial_team: 2, permissions: { chamados: P(true, true), devolucoes: P(true), produtos: P(true) } }),
      // Estoque de hoje: só o Controle de Estoque, com as tags.
      pessoa('paris', { name: 'paris', stock_tags: ['sp', 'ci'], permissions: { controle_estoque: P(true, true) } }),
      pessoa('novata', { name: 'novata', status: 'pending' }),
    ],
    equipes: [101, 102, 103].map((id, i) => ({ id, numero: i + 1, nome: `Equipe ${i + 1}` })), // M-923: Cadastros › Venda › Equipe
    tags_envio: ['.cd', '.ci', '.dv', '.pi', '.ra', '.sp'],
    grupos: [], // { id, nome, descricao, permissoes, colunas, membros: [id da pessoa] }
    proximo: 1,
  }
}
function dubleApi(banco) {
  const calls = []
  const achar = (id) => banco.usuarios.find((u) => u.id === id)
  const gruposDe = (id) => banco.grupos.filter((g) => g.membros.includes(id))
  const publico = (u) => ({ ...clone(u), grupos: gruposDe(u.id).map((g) => ({ id: g.id, nome: g.nome })).sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR')) })
  const saida = (g) => ({
    id: g.id, nome: g.nome, descricao: g.descricao, permissoes: soma([g.permissoes]), colunas: colunasDe(g.colunas, g.permissoes),
    telas: TELAS.filter((t) => g.permissoes[t]?.view).length,
    pessoas: g.membros.map((id) => ({ id, nome: achar(id).name, ativo: !achar(id).disabled_at })),
  })
  // Como o servidor (acesso_colunas.limpar): só as tabelas das telas que o grupo abre; coluna que não existe é recusada.
  const colunasDe = (colunas, permissoes) => {
    const fica = {}
    for (const [chave, e] of Object.entries(colunas || {})) {
      const tabela = TABELAS.find((t) => t.chave === chave)
      const fora = (e.ocultas || []).find((c) => !tabela?.colunas.some((x) => x.chave === c))
      if (!tabela || fora) throw erro(400, { code: 'coluna_desconhecida', message: 'Coluna que não existe.' })
      if (!permissoes[tabela.tela]?.view) continue
      const ocultas = tabela.colunas.map((c) => c.chave).filter((c) => e.ocultas.includes(c))
      if (ocultas.length || e.sem_layout) fica[chave] = { ocultas, sem_layout: !!e.sem_layout }
    }
    return fica
  }
  const limpar = (m) => Object.fromEntries(Object.entries(m || {}).filter(([t, p]) => TELAS.includes(t) && p?.view).map(([t, p]) => [t, P(true, !!p.edit, !!p.delete)]))
  const api = async (url, options = {}) => {
    const metodo = options.method ?? 'GET'
    const conferir = options.query?.so_conferir === true
    calls.push([metodo, url, ...(options.body ? [clone(options.body)] : []), ...(conferir ? ['so_conferir'] : [])])
    if (achar(banco.logado).role !== 'admin') throw erro(403, { code: 'admin_only' })
    // ── pessoas
    if (metodo === 'GET' && url === '/api/users?per_page=200') {
      const itens = banco.usuarios.filter((u) => !u.disabled_at)
      return { items: itens.map(publico), total: itens.length, page: 1, per_page: 200 }
    }
    if (metodo === 'POST' && url === '/api/users') {
      // Como o servidor da M-948 e da M-950: o nome e a senha de 4 números; o e-mail não vem.
      const { name: nome, password: senha, ...resto } = options.body
      const dono = banco.usuarios.find((u) => u.name?.toLowerCase() === nome.toLowerCase())
      if (dono) throw erro(409, { code: 'nome_repetido', mensagem: dono.disabled_at ? 'Este nome é de um usuário desabilitado. Use outro.' : 'Já existe um usuário com este nome.' })
      if (senha === '1234') throw erro(422, { code: 'senha_obvia', mensagem: 'Senha fácil demais. Escolha outra.' })
      if (resto.threema === 'CURTO') throw erro(422, { code: 'threema_invalido', message: 'O ID do Threema tem 8 letras/números (ex.: ABCD1234): confira.' })
      banco.usuarios.push(pessoa(nome, { ...resto, email: null, name: nome, status: 'pending', has_password: true }))
      return publico(banco.usuarios.at(-1))
    }
    if (url === '/api/produto-cadastros/listas') {
      if (!banco.tags_envio) throw erro(500, null)
      return { tags_envio: [...banco.tags_envio] }
    }
    if (url === '/api/users/desabilitar-varios') {
      const desabilitados = [], recusados = []
      for (const id of options.body.ids) {
        const u = achar(id)
        if (id === banco.logado) { recusados.push({ id, nome: u.name, motivo: 'Você não pode desabilitar o próprio usuário.' }); continue }
        u.disabled_at = '2026-12-08T12:00:00Z'
        u.status = 'suspended'
        desabilitados.push(id)
      }
      return { desabilitados, recusados, notas: [] }
    }
    const envios = /^\/api\/threema\/pessoas\/([^/]+)\/envios$/.exec(url)
    if (envios) {
      const u = achar(envios[1])
      if (!u.threema) return { usuario: { id: u.id, nome: u.name, tem_threema: false }, envios: [], total: 0, unicos: 0, pela_configuracao_antiga: 0 }
      return { usuario: { id: u.id, nome: u.name, tem_threema: true }, envios: [{ chave: 'margem', nome: 'Margem', painel: 'Ouvidoria', onde_roda: 'servidor', via: 'cadastro', unico: true, grupo: null }], total: 1, unicos: 1, pela_configuracao_antiga: 0 }
    }
    const doGrupo = /^\/api\/users\/([^/?]+)\/grupos$/.exec(url)
    if (doGrupo && metodo === 'PUT') {
      const u = achar(doGrupo[1])
      if (u.role === 'admin') throw erro(409, { code: 'admin_sem_grupo', message: 'Administrador abre tudo: não entra em grupo.' })
      const novos = options.body.grupo_ids.map((id) => banco.grupos.find((g) => g.id === id))
      if (novos.some((g) => !g)) throw erro(404, { code: 'grupo_nao_encontrado', message: 'Grupo não encontrado.' })
      const depois = calcular(u.permissions, novos.map((g) => g.permissoes))
      const mudou = diferenca(u.permissions, depois)
      if (conferir) return mudou
      for (const g of banco.grupos) g.membros = g.membros.filter((id) => id !== u.id)
      for (const g of novos) g.membros.push(u.id)
      u.permissions = depois
      return { ...mudou, usuario: publico(u) }
    }
    const um = /^\/api\/users\/([^/?]+)$/.exec(url)
    if (um) {
      const u = achar(um[1])
      if (!u) throw erro(404, { code: 'user_not_found' })
      if (metodo === 'PATCH') {
        // M-920: o número vem como número e tem de estar no cadastro.
        const n = options.body.commercial_team
        if (n != null && typeof n !== 'number') throw erro(422, { code: 'numero_invalido' })
        if (n != null && banco.equipes && !banco.equipes.some((e) => e.numero === n)) throw erro(422, { code: 'equipe_inexistente', message: 'Equipe não existe no cadastro.' })
        // M-945: administrador não entra em equipe.
        if (u.role === 'admin' && (n != null || options.body.sales_teams?.length)) throw erro(422, { code: 'admin_sem_equipe', mensagem: 'Administrador vê todas as contas: não entra em equipe.' })
        Object.assign(u, clone(options.body))
      }
      return publico(u)
    }
    // ── grupos
    if (url === '/api/acesso/grupos' && metodo === 'GET') {
      return { grupos: [...banco.grupos].sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR')).map(saida), telas: [...TELAS], fora_dos_grupos: [...FORA], tabelas: clone(TABELAS) }
    }
    if (url === '/api/acesso/grupos' && metodo === 'POST') {
      const nome = String(options.body.nome || '').trim()
      if (!nome) throw erro(400, { code: 'nome_vazio', message: 'Dê um nome ao grupo.' })
      if (banco.grupos.some((g) => g.nome.toLowerCase() === nome.toLowerCase())) throw erro(409, { code: 'grupo_repetido', message: 'Já existe um grupo com esse nome.' })
      const permissoes = limpar(options.body.permissoes)
      banco.grupos.push({ id: banco.proximo++, nome, descricao: String(options.body.descricao || '').trim(), permissoes, colunas: colunasDe(options.body.colunas, permissoes), membros: [] })
      return saida(banco.grupos.at(-1))
    }
    if (url === '/api/acesso/grupos/excluir-varios') {
      const ids = options.body.ids.map(Number)
      const com = (g) => g.membros.length
      const motivo = (g) => `Tem ${com(g)} ${com(g) === 1 ? 'pessoa' : 'pessoas'}: tire do grupo antes (Cadastros › Usuários, clique na pessoa).`
      if (options.body.so_conferir) {
        return { detalhes: Object.fromEntries(ids.map((id) => { const g = banco.grupos.find((x) => x.id === id); return [String(id), com(g) ? `${com(g)} ${com(g) === 1 ? 'pessoa' : 'pessoas'}` : 'Sem pessoas'] })), recusados: [] }
      }
      const excluidos = [], recusados = []
      for (const id of ids) {
        const g = banco.grupos.find((x) => x.id === id)
        if (com(g)) { recusados.push({ id: String(id), nome: g.nome, motivo: motivo(g) }); continue }
        banco.grupos = banco.grupos.filter((x) => x.id !== id)
        excluidos.push(String(id))
      }
      return { excluidos, recusados, notas: [] }
    }
    const umGrupo = /^\/api\/acesso\/grupos\/(\d+)$/.exec(url)
    if (umGrupo && metodo === 'PATCH') {
      const g = banco.grupos.find((x) => x.id === Number(umGrupo[1]))
      const nova = options.body.permissoes ? limpar(options.body.permissoes) : g.permissoes
      const mudancas = []
      for (const id of g.membros) {
        const u = achar(id)
        const depois = calcular(u.permissions, gruposDe(id).map((x) => (x === g ? nova : x.permissoes)))
        const d = diferenca(u.permissions, depois)
        if (d.ganha.length || d.perde.length) mudancas.push({ id, nome: u.name, ...d })
        if (!conferir) u.permissions = depois
      }
      if (conferir) return { mudancas }
      if (options.body.nome != null) g.nome = String(options.body.nome).trim()
      if (options.body.descricao != null) g.descricao = String(options.body.descricao).trim()
      g.permissoes = nova
      if (options.body.permissoes || options.body.colunas) g.colunas = colunasDe(options.body.colunas ?? g.colunas, nova)
      return { ...saida(g), mudancas }
    }
    if (metodo === 'GET' && url === '/api/equipes') {
      await banco.esperaEquipes
      if (!banco.equipes) throw erro(500, 'fora do ar')
      return clone(banco.equipes)
    }
    if (url.startsWith('/api/pricing/store-info')) {
      if (banco.contas === null) throw erro(500, 'fora do ar')
      return clone((banco.contas ?? []).filter((c) => !!c.arquivada === (url === '/api/pricing/store-info?archived=true')))
    }
    if (url === '/api/marketing/creatives/equipes') return []
    if (url === '/api/imobilizado/responsaveis') return []
    throw new Error(`rota inesperada no dublê: ${metodo} ${url}`)
  }
  return { api, calls }
}

// ═══════════════════════════════════════════════ as páginas no jsdom
const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const confirmacoes = []
const ajuda = []
let responderConfirm = true
function componente(rel, globais) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: rel, inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(s.content))(requerer, mod, mod.exports, ...Object.values(globais))
  return mod.exports.default
}
async function montar(rel, banco, { editar = null } = {}) {
  const { api, calls } = dubleApi(banco)
  const eu = banco.usuarios.find((u) => u.id === banco.logado)
  sessao.user = { id: eu.id, role: eu.role, status: 'active', permissions: eu.permissions }
  const rota = Vue.reactive({ path: rel.includes('grupos') ? '/usuarios-grupos' : '/usuarios', query: editar ? { editar } : {} })
  const trocas = []
  const baixados = []
  const blobs = []
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: (a) => { ajuda.push(a) }, useAuthStore: () => sessao,
    useIsAdmin: () => Vue.computed(() => sessao.user.role === 'admin'),
    useRoute: () => rota,
    useRouter: () => ({ replace: (to) => { trocas.push(to); rota.query = Object.fromEntries(Object.entries(to.query || {}).filter(([, v]) => v !== undefined)) } }),
    localStorage: localStorageFalso,
    confirm: (t) => { confirmacoes.push(t); return responderConfirm },
    URL: { createObjectURL: (b) => { blobs.push(b); return `blob:${blobs.length}` }, revokeObjectURL: () => {} },
    document: new Proxy(document, { get: (alvo, k) => (k === 'createElement' ? (tag) => (tag === 'a' ? { click() { baixados.push(this.download) } } : alvo.createElement(tag)) : typeof alvo[k] === 'function' ? alvo[k].bind(alvo) : alvo[k]) }),
  }
  const el = document.createElement('div')
  document.body.appendChild(el)
  const pagina = componente(rel, globais)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(pagina) }) })
  app.config.warnHandler = () => {}
  registrarTopo(app, { user: sessao.user, rota: rota.path })
  for (const n of ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'LayoutColunasMenu', 'UsuarioEditar', 'UsuarioGrupoEditar']) app.component(n, componente(`components/${n}.vue`, globais))
  app.component('UsuarioLojasAtendimento', { setup: () => () => Vue.h('section', { 'data-lojas-atendimento': '' }) })
  const info = console.info
  console.info = () => {} // o aviso de "experimental" do <Suspense>
  try {
    app.mount(el)
    await esperar()
  } finally {
    console.info = info
  }
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (campo, valor) => {
    assert.ok(campo, 'achou o campo')
    campo.value = valor
    campo.dispatchEvent(new window.Event(campo.tagName === 'SELECT' ? 'change' : 'input'))
    await esperar()
  }
  return {
    el, $, $$, texto, clicar, digitar, calls, trocas, baixados, blobs, rota, banco,
    titulos: () => $$('table.tabela-padrao:not([data-grupo-telas]) thead th').map(texto),
    corpo: () => $$('table.tabela-padrao:not([data-grupo-telas]) tbody tr').map((tr) => [...tr.children].map(texto)),
    contador: () => texto($('[data-contador]')).replace(/\s*×$/, ''),
    // As fileiras do topo: [a acesa na primeira], [as abas da de dentro], [a acesa na de dentro].
    fileiras: () => {
      assert.equal($('[data-subabas-cadastros]'), null, 'sem a fileira das sub-abas do grupo Cadastros')
      const [primeira, dentro, ...resto] = $$('[data-cadastros-topo] nav')
      assert.deepEqual(resto, [], 'duas fileiras')
      return [[...primeira.querySelectorAll('.aba-ativa')].map(texto), [...dentro.querySelectorAll('a')].map(texto), [...dentro.querySelectorAll('.aba-ativa')].map(texto)]
    },
    // Os botões da barra, na ordem (sem os de dentro do menu do Layout, que aqui fica sempre aberto, nem os da tabela).
    barra: () => $$('[data-acao], [data-campo="busca"]').filter((e) => !e.closest('[data-menu-layout], table')).map((e) => e.dataset.acao || e.dataset.campo),
    desmontar: () => { app.unmount(); el.remove() },
  }
}
const celula = (linha, i) => linha[i]

;(async () => {
  // ═══════════════════════════════════════════════ (c) Cadastros › Usuários
  {
    armazem.clear()
    const banco = BANCO()
    banco.grupos.push({ id: banco.proximo++, nome: 'Estoque', descricao: 'Controle de Estoque', permissoes: { controle_estoque: P(true, true) }, membros: ['paris'] })
    const t = await montar('pages/cadastro-usuarios.vue', banco)
    assert.deepEqual(t.calls, [['GET', '/api/users?per_page=200'], ['GET', '/api/produto-cadastros/listas']])
    // O topo de Cadastros (um título só): Usuários acesa na primeira fileira e, na de dentro, as
    // duas telas com a desta página acesa; sem a fileira das sub-abas do grupo Cadastros. A barra
    // na ordem do padrão.
    assert.equal(t.$$('h1').length, 1)
    assert.equal(t.texto(t.$('h1')), 'Cadastros')
    assert.deepEqual(t.fileiras(), [['Usuários'], ['Usuários', 'Grupos', 'Tarefas'], ['Usuários']])
    assert.deepEqual(t.barra(), ['busca', 'layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.match(t.$('[data-acao="atualizar"]').className, /\bbtn-primary\b/)
    assert.doesNotMatch(t.$('[data-acao="incluir"]').className, /btn-primary/, '+ Incluir branco')
    // As colunas, com a caixinha na frente. 09/12/2026 (Marco): sem Papel, Duoke, Tuta e Equipe.
    // M-952 (15/12/2026): sem E-mail, sem Bling e sem o botão Editar.
    assert.deepEqual(t.titulos(), ['', 'Nome', 'Grupos', 'Tags de envio', 'UpSeller', 'AdsPower', 'Threema', 'Status', 'Último login'])
    assert.equal(t.$('[data-campo="busca"]').placeholder, 'buscar nome, grupo…')
    assert.doesNotMatch(t.el.innerHTML, /exemplo\.test|E-mail|Bling|Editar/i, 'nem o e-mail de ninguém na página')
    assert.doesNotMatch(JSON.stringify(ajuda.at(-1)), /e-mail|bling|editar|Usuários grupos|estoque, marketing/i)
    assert.match(t.$('table').className, /^tabela-padrao /)
    assert.match(t.$('thead').className, /sticky top-0/)
    const linhas = t.corpo()
    assert.deepEqual(linhas.map((l) => celula(l, 1)), ['Admin de sempre', 'israel', 'londres', 'novata', 'paris'], 'A–Z pelo nome')
    assert.deepEqual(linhas.map((l) => celula(l, 2)), ['Administrador', '—', '—', '—', 'Estoque'])
    assert.deepEqual(linhas.map((l) => celula(l, 3)), ['Todas as tags', '—', '—', '—', '.ci, .sp'])
    assert.equal(celula(linhas[3], 7), 'Pendente Aprovar', 'o Aprovar ao lado do Status de quem está pendente')
    // O Status e o Threema são só texto: sem cor, sem moldura e sem lápis.
    assert.equal(t.$('tr[data-usuario="paris"] [data-celula="status"]').innerHTML.replace(/<!--.*?-->/g, '').trim(), 'Ativo')
    assert.equal(t.$('tr[data-usuario="londres"] [data-celula="threema"]').innerHTML.replace(/<!--.*?-->/g, '').trim(), 'TSTL0001')
    assert.equal(t.contador(), '5 usuários · 0 selecionados')
    // O cabeçalho arrasta (a peça comum) e o Layout tem as 8 colunas, com "Filtrar" só nas 3 de poucos valores.
    assert.equal(t.$$('thead th[data-ordem-th]').length, 8)
    const itens = t.$$('[data-menu-layout] [data-ordem-item]')
    assert.equal(itens.length, 8)
    assert.deepEqual(itens.filter((i) => [...i.querySelectorAll('button')].some((b) => t.texto(b) === 'Filtrar')).map((i) => t.texto(i).replace(/\s*Filtrar$/, '')),
      ['Grupos', 'Tags de envio', 'Status'])
    // Esconder uma coluna guarda as ESCONDIDAS neste navegador.
    await t.clicar(itens.find((i) => t.texto(i) === 'UpSeller').querySelector('input[type="checkbox"]'))
    assert.ok(!t.titulos().includes('UpSeller'))
    assert.equal(armazem.get('cadastroUsuarios.colunasOcultas'), 'upseller')
    await t.clicar(t.$$('[data-menu-layout] [data-ordem-item]').find((i) => t.texto(i) === 'UpSeller').querySelector('input[type="checkbox"]'))
    assert.ok(t.titulos().includes('UpSeller'))
    // A busca procura em todas as colunas (o grupo também).
    await t.digitar(t.$('[data-campo="busca"]'), 'estoque')
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['paris'])
    assert.equal(t.contador(), '1 usuário · 0 selecionados')
    // …mas não o e-mail, que saiu da tela.
    await t.digitar(t.$('[data-campo="busca"]'), 'exemplo.test')
    assert.equal(t.contador(), '0 usuários · 0 selecionados')
    await t.digitar(t.$('[data-campo="busca"]'), '')

    // Aprovar quem está pendente.
    await t.clicar('tr[data-usuario="novata"] [data-acao="aprovar"]')
    assert.deepEqual(t.calls.filter(([m]) => m === 'PATCH').at(-1), ['PATCH', '/api/users/novata', { status: 'active' }])
    assert.equal(celula(t.corpo()[3], 7), 'Ativo')
    assert.equal(t.$('[data-usuario-editar]'), null, 'o Aprovar não abre a janela')

    // Clicar em qualquer lugar da linha abre a janela da pessoa (ou Enter na linha); a caixinha só marca.
    for (const c of ['nome', 'grupos', 'tags', 'upseller', 'adspower', 'threema', 'status', 'ultimo_login']) {
      await t.clicar(`tr[data-usuario="londres"] [data-celula="${c}"]`)
      assert.equal(t.texto(t.$('[data-usuario-titulo]')), 'londres', c)
      await t.clicar(t.$$('[data-usuario-editar] button').find((b) => t.texto(b) === 'Cancelar'))
      assert.equal(t.$('[data-usuario-editar]'), null)
    }
    t.$('tr[data-usuario="paris"]').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter' }))
    await esperar()
    assert.equal(t.texto(t.$('[data-usuario-titulo]')), 'paris')
    await t.clicar(t.$$('[data-usuario-editar] button').find((b) => t.texto(b) === 'Cancelar'))
    await t.clicar('tr[data-usuario="israel"] input[data-selecionar]')
    assert.equal(t.$('[data-usuario-editar]'), null)
    assert.equal(t.contador(), '5 usuários · 1 selecionado')
    // A lixeira DESABILITA (não apaga): o aviso na janela e a rota de lote.
    await t.clicar('[data-acao="excluir-selecionados"]')
    const janela = document.querySelector('[data-janela="selecao-lote"]')
    assert.match(t.texto(janela), /Os usuários marcados serão DESABILITADOS, não apagados/)
    assert.equal(t.texto(janela.querySelector('[data-acao="confirmar-selecao"]')), 'Desabilitar')
    await t.clicar(janela.querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.calls.filter(([, u]) => u === '/api/users/desabilitar-varios').map(([, , corpo]) => corpo.ids), [['israel']])
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['Admin de sempre', 'londres', 'novata', 'paris'], 'sai da lista')
    assert.ok(banco.usuarios.find((u) => u.id === 'israel').disabled_at, 'continua guardado, desabilitado')

    // "+ Incluir": o Nome e a Senha, sem frase, sem E-mail e sem Bling.
    await t.clicar('[data-acao="incluir"]')
    const novo = () => t.$('[data-usuario-novo]')
    const campo = (c) => novo().querySelector(`[data-campo="${c}"]`)
    const criar = async () => { novo().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true })); await esperar() }
    const erroDe = (c) => t.texto(novo().querySelector(`[data-erro="${c}"]`))
    const postados = () => t.calls.filter(([m, u]) => m === 'POST' && u === '/api/users')
    assert.deepEqual([...novo().querySelectorAll('h2, h3, label, p, button')].map(t.texto).filter(Boolean),
      ['Novo usuário', 'Dados', 'Nome *', 'Tuta', 'UpSeller', 'AdsPower', 'Duoke', 'Threema', 'Senha de acesso', 'Senha *', 'Cancelar', 'Criar'])
    assert.ok([...novo().querySelectorAll('h3')].every((h) => /\buppercase\b/.test(h.className)), 'as seções em caixa alta')
    assert.match(novo().querySelector('[data-secao="dados"] .grid').className, /sm:grid-cols-3/, '3 por linha')
    assert.deepEqual(['inputmode', 'maxlength'].map((a) => campo('senha').getAttribute(a)), ['numeric', '4'])
    // Faltando: o erro embaixo do campo certo, e nada vai.
    await criar()
    assert.deepEqual([erroDe('nome'), erroDe('senha')], ['Preencha o nome.', 'A senha tem 4 números.'])
    assert.ok(campo('nome').closest('label').contains(novo().querySelector('[data-erro="nome"]')) && campo('senha').closest('label').contains(novo().querySelector('[data-erro="senha"]')))
    // A senha só aceita números, no máximo 4.
    await t.digitar(campo('senha'), '1a2-34567')
    assert.equal(campo('senha').value, '1234')
    await t.digitar(campo('nome'), ' Londres ')
    await criar()
    assert.deepEqual([erroDe('nome'), erroDe('senha')], ['Já existe um usuário com este nome.', ''], 'do servidor, no campo do nome')
    // O israel saiu da lista, desabilitado: a frase diz por que o nome não serve.
    await t.digitar(campo('nome'), 'israel')
    await criar()
    assert.equal(erroDe('nome'), 'Este nome é de um usuário desabilitado. Use outro.')
    await t.digitar(campo('nome'), 'tokyo')
    await criar()
    assert.deepEqual([erroDe('nome'), erroDe('senha')], ['', 'Senha fácil demais. Escolha outra.'])
    // O de outro campo, no rodapé.
    await t.digitar(campo('senha'), '7305')
    await t.digitar(campo('threema'), 'CURTO')
    await criar()
    assert.match(erroDe('geral'), /^O ID do Threema tem 8 letras/)
    // Certo: só o que foi preenchido (nada de e-mail nem de Bling); a janela da pessoa nova abre.
    await t.digitar(campo('threema'), '')
    await t.digitar(campo('upseller'), 'tokyo-up')
    const antes = postados().length
    await criar()
    assert.deepEqual(postados().slice(antes), [['POST', '/api/users', { name: 'tokyo', password: '7305', upseller: 'tokyo-up' }]])
    assert.equal(novo(), null)
    assert.equal(t.texto(t.$('[data-usuario-editar] [data-usuario-titulo]')), 'tokyo')
    assert.match(t.texto(t.$('[data-grupos-sem]')), /Ainda sem grupo: hoje não abre nenhuma tela\. Marque os grupos dela\./)
    await t.clicar(t.$$('[data-usuario-editar] button').find((b) => t.texto(b) === 'Cancelar'))
    assert.equal(t.$('[data-usuario-editar]'), null)
    // Abrir de novo começa em branco (nem a senha nem o erro de antes).
    await t.clicar('[data-acao="incluir"]')
    assert.deepEqual([campo('nome').value, campo('senha').value, novo().querySelector('[role="alert"]')], ['', '', null])
    await t.clicar([...novo().querySelectorAll('button')].find((b) => t.texto(b) === 'Cancelar'))
    assert.equal(novo(), null)

    // Excel: todas as linhas, com o nome do dia.
    await t.clicar('[data-acao="excel"]')
    assert.equal(t.baixados.length, 1)
    assert.match(t.baixados[0], /^cadastros-usuarios-\d{4}-\d{2}-\d{2}\.csv$/)
    const excel = (await t.blobs[0].text()).replace(/^\uFEFF/, '').split('\n')
    assert.equal(excel[0], '"Nome","Grupos","Tags de envio","UpSeller","AdsPower","Threema","Status","Último login"')
    assert.equal(excel[1], '"Admin de sempre","Administrador","Todas as tags","—","—","—","Ativo","—"')
    assert.doesNotMatch(excel.join('\n'), /@/, 'sem e-mail no Excel')
    t.desmontar()
  }

  // ═══════════════════════════════════════════════ (c2) M-952: "Todas as tags" segue o cadastro Tag de envio
  {
    armazem.clear()
    // Quem já tinha escondido ou arrastado a coluna que saiu não fica com nada estranho.
    armazem.set('cadastroUsuarios.colunasOcultas', 'email,bling,adspower')
    armazem.set('cadastroUsuarios.colunasOrdem', JSON.stringify(['email', 'status', 'nome', 'bling', 'grupos', 'tags', 'upseller', 'adspower', 'threema', 'ultimo_login']))
    const SEIS = ['sp', 'ra', 'pi', 'dv', 'ci', 'cd']
    const tags = async (cadastro) => {
      const banco = BANCO()
      banco.tags_envio = cadastro
      banco.usuarios.find((u) => u.id === 'israel').stock_tags = [...SEIS]
      banco.usuarios.find((u) => u.id === 'paris').stock_tags = ['mg', ...SEIS]
      const t = await montar('pages/cadastro-usuarios.vue', banco)
      const celulas = Object.fromEntries(t.$$('tbody tr').map((tr) => [tr.dataset.usuario, t.texto(tr.querySelector('[data-celula="tags"]'))]))
      const titulos = t.titulos()
      t.desmontar()
      return [celulas, titulos]
    }
    const [comSeis, titulos] = await tags(['.cd', '.ci', '.dv', '.pi', '.ra', '.sp'])
    assert.deepEqual(titulos, ['', 'Status', 'Nome', 'Grupos', 'Tags de envio', 'UpSeller', 'Threema', 'Último login'])
    assert.deepEqual([comSeis.admin, comSeis.israel, comSeis.londres], ['Todas as tags', 'Todas as tags', '—'])
    // Entrou a .mg no cadastro: com as 6 de antes já não são todas.
    const [comSete] = await tags(['.cd', '.ci', '.dv', '.mg', '.pi', '.ra', '.sp'])
    assert.deepEqual([comSete.admin, comSete.israel, comSete.paris], ['Todas as tags', '.cd, .ci, .dv, .pi, .ra, .sp', 'Todas as tags'])
    // Sem resposta do cadastro, valem as seis e a lista abre igual.
    const [semResposta] = await tags(null)
    assert.deepEqual([semResposta.admin, semResposta.israel, semResposta.londres], ['Todas as tags', 'Todas as tags', '—'])
    armazem.clear()
  }

  // ═══════════════════════════════════════════════ (d) a janela da pessoa (Editar)
  {
    armazem.clear()
    const banco = BANCO()
    banco.grupos.push(
      { id: banco.proximo++, nome: 'Estoque', descricao: 'Controle de Estoque', permissoes: { controle_estoque: P(true, true) }, membros: [] },
      // O grupo Vendas com uma ação A MAIS (excluir chamados) e uma tela A MENOS (devoluções) que a londres de hoje.
      { id: banco.proximo++, nome: 'Vendas', descricao: '', permissoes: { chamados: P(true, true, true), produtos: P(true), atendimento: P(true) }, membros: [] },
    )
    // O endereço de antes (/users/<id>) chega com ?editar=<id>: a janela já abre.
    const t = await montar('pages/cadastro-usuarios.vue', banco, { editar: 'londres' })
    const j = () => t.$('[data-usuario-editar]')
    assert.ok(j(), 'a janela abre pelo ?editar=')
    assert.equal(t.texto(j().querySelector('[data-usuario-titulo]')), 'londres')
    assert.ok(t.calls.some(([m, u]) => m === 'GET' && u === '/api/users/londres') && t.calls.some(([m, u]) => m === 'GET' && u === '/api/acesso/grupos'))
    // As seções, na ordem; sem a matriz de caixinhas de antes.
    assert.deepEqual([...j().querySelectorAll('h3')].map(t.texto).slice(0, 5), ['Grupos', 'Dados', 'Lojas', 'Estoque', 'Marketing'])
    assert.ok(j().querySelector('[data-lojas-atendimento]'), 'as contas no atendimento seguem na pessoa')
    assert.doesNotMatch(t.texto(j()), /Permissões|Ver Editar Excluir/)
    // Sem grupo: continua com as telas de hoje (as 4 de grupo; a caixa de e-mail não conta).
    assert.match(t.texto(j().querySelector('[data-grupos-sem]')), /Ainda sem grupo: continua abrindo as 4 telas que já tinha\. Ao marcar um grupo, passa a valer só o que os grupos liberam\./)
    assert.deepEqual([...j().querySelectorAll('[data-grupo]')].map((l) => t.texto(l)), ['Estoque1 telaControle de Estoque', 'Vendas3 telas'])
    assert.equal(j().querySelector('[data-grupos-previa]'), null, 'nada marcado: sem prévia')
    // Marcar Vendas: a prévia diz o que ganha e o que perde (nada gravado).
    await t.clicar(j().querySelector('[data-grupo="2"] input'))
    assert.equal(t.texto(j().querySelector('[data-grupos-ganha]')), 'Passa a ter: Chamados (excluir)')
    assert.equal(t.texto(j().querySelector('[data-grupos-perde]')), 'Deixa de ter: Devoluções (ver)')
    assert.deepEqual(t.calls.at(-1), ['PUT', '/api/users/londres/grupos', { grupo_ids: [2] }, 'so_conferir'])
    assert.deepEqual(banco.grupos[1].membros, [], 'a prévia não grava')
    // Salvar e desistir na confirmação de quem perde tela: nada vai.
    const salvar = async () => { j().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true })); await esperar() }
    let n0 = confirmacoes.length
    responderConfirm = false
    await salvar()
    assert.equal(confirmacoes.length - n0, 1)
    assert.equal(confirmacoes.at(-1), 'londres deixa de ter: Devoluções (ver).\n\nSalvar assim mesmo?')
    assert.ok(!t.calls.some(([m, , , modo]) => (m === 'PATCH' || m === 'PUT') && modo !== 'so_conferir'), 'desistiu: nada gravado')
    assert.ok(j(), 'a janela continua aberta')
    // Confirmar: grava a pessoa e, depois, os grupos; a janela fecha e a lista mostra o grupo.
    responderConfirm = true
    await salvar()
    const gravou = t.calls.filter(([m, , , modo]) => (m === 'PATCH' || m === 'PUT') && modo !== 'so_conferir')
    assert.deepEqual(gravou.map(([m, u]) => [m, u]), [['PATCH', '/api/users/londres'], ['PUT', '/api/users/londres/grupos']])
    assert.deepEqual(gravou[0][2], {
      name: 'londres', tuta: null, upseller: null, bling_login: null, adspower: null, duoke: null, threema: 'TSTL0001',
      email: 'londres@exemplo.test', status: 'active', stock_tags: [], commercial_team: 1, marketing_teams: [],
    }, 'as contas das equipes só vão se alguém mexeu nelas; a matriz não vai mais')
    assert.deepEqual(gravou[1][2], { grupo_ids: [2] })
    assert.equal(j(), null)
    assert.deepEqual(t.trocas.at(-1), { query: { editar: undefined } }, 'o ?editar= sai do endereço')
    assert.equal(celula(t.corpo().find((l) => celula(l, 1) === 'londres'), 2), 'Vendas')
    const londres = banco.usuarios.find((u) => u.id === 'londres')
    assert.deepEqual(londres.permissions.chamados, P(true, true, true))
    assert.deepEqual(londres.permissions.devolucoes, P())
    // A caixa de e-mail e a chave solta ficam como estavam.
    assert.deepEqual(londres.permissions.atendimento_email_leitura, P(true))
    assert.equal(londres.permissions.controle_estoque_see_all, true)

    // De novo na pessoa: já em grupo (sem o aviso de "ainda sem grupo"); somar Estoque só ganha: sem pergunta.
    await t.clicar('tr[data-usuario="londres"] [data-celula="nome"]')
    assert.equal(j().querySelector('[data-grupos-sem]'), null)
    assert.equal(j().querySelector('[data-grupo="2"] input').checked, true)
    await t.clicar(j().querySelector('[data-grupo="1"] input'))
    assert.equal(t.texto(j().querySelector('[data-grupos-ganha]')), 'Passa a ter: Controle de Estoque (ver, editar)')
    assert.equal(j().querySelector('[data-grupos-perde]'), null)
    n0 = confirmacoes.length
    await salvar()
    assert.equal(confirmacoes.length, n0, 'só ganha: sem pergunta')
    assert.deepEqual(t.calls.filter(([m, , , modo]) => m === 'PUT' && modo !== 'so_conferir').at(-1)[2], { grupo_ids: [2, 1] })
    assert.equal(celula(t.corpo().find((l) => celula(l, 1) === 'londres'), 2), 'Estoque, Vendas')

    // Sem mexer nos grupos, o Salvar não toca neles (só a pessoa).
    await t.clicar('tr[data-usuario="paris"] [data-celula="nome"]')
    const antes = t.calls.length
    await t.digitar(j().querySelector('[data-secao="dados"] input[type="text"]'), 'paris sa')
    await salvar()
    assert.deepEqual(t.calls.slice(antes).filter(([m]) => m !== 'GET').map(([m, u]) => [m, u]), [['PATCH', '/api/users/paris']])
    assert.equal(banco.usuarios.find((u) => u.id === 'paris').name, 'paris sa')
    assert.deepEqual(banco.usuarios.find((u) => u.id === 'paris').stock_tags, ['sp', 'ci'], 'as tags voltam como estavam')

    // Administrador: abre tudo, não entra em grupo (sem as caixinhas dos grupos).
    await t.clicar('tr[data-usuario="admin"] [data-celula="nome"]')
    assert.equal(t.texto(j().querySelector('[data-grupos-admin]')), 'Administrador abre tudo: não entra em grupo.')
    assert.equal(j().querySelectorAll('[data-grupo]').length, 0)
    t.desmontar()
  }

  // ═══════════════════════════════════════════════ (d2) a Equipe da pessoa: a lista do cadastro (M-923, 15/12/2026)
  {
    const abrir = async (id, mudar = () => {}) => {
      armazem.clear()
      const banco = BANCO()
      mudar(banco)
      const t = await montar('pages/cadastro-usuarios.vue', banco, { editar: id })
      const j = () => t.$('[data-usuario-editar]')
      const campo = () => j().querySelector('[data-campo="equipe"]')
      const caixa = (code) => j().querySelector(`[data-vinculo="${code}"] input`)
      return {
        t, j, banco, campo, caixa,
        // As caixinhas das contas das equipes: "[x] 101 Equipe 1 — conta (ML)".
        caixas: () => [...j().querySelectorAll('[data-vinculo]')].map((l) => `${l.querySelector('input').checked ? '[x]' : '[ ]'} ${l.dataset.vinculo} ${t.texto(l)}`),
        travadas: () => j().querySelector('[data-contas-equipes]').disabled,
        opcoes: () => [...campo().options].map(t.texto),
        escolhida: () => t.texto(campo().selectedOptions[0]),
        escolher: (nome) => t.digitar(campo(), [...campo().options].find((o) => t.texto(o) === nome).value),
        salvar: async () => { j().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true })); await esperar() },
        patch: () => t.calls.filter(([m]) => m === 'PATCH').at(-1)?.[2],
      }
    }
    const norte = { id: 104, numero: 4, nome: 'Vendas Norte' }
    const tresMaisNorte = ['Sem equipe', 'Equipe 1', 'Equipe 2', 'Equipe 3', 'Vendas Norte']
    // Uma 4ª equipe aparece pelo Nome e vai pelo número.
    let p = await abrir('londres', (b) => b.equipes.unshift(norte))
    assert.deepEqual(p.opcoes(), tresMaisNorte, 'em A–Z, venha como vier')
    assert.equal(p.escolhida(), 'Equipe 1')
    await p.escolher('Vendas Norte')
    await p.salvar()
    assert.equal(p.patch().commercial_team, 4)
    assert.ok(!('sales_teams' in p.patch()), 'a Equipe não mexe nas contas das equipes')
    assert.equal(p.j(), null)
    p.t.desmontar()
    // Renomeada: o nome novo, o mesmo número; e a Equipe 10 depois da Equipe 2.
    p = await abrir('londres', (b) => { b.equipes[0].nome = 'Sul'; b.equipes.push({ id: 110, numero: 10, nome: 'Equipe 10' }) })
    assert.deepEqual(p.opcoes(), ['Sem equipe', 'Equipe 2', 'Equipe 3', 'Equipe 10', 'Sul'])
    assert.equal(p.escolhida(), 'Sul')
    await p.escolher('Sem equipe')
    await p.salvar()
    assert.equal(p.patch().commercial_team, null)
    p.t.desmontar()
    // A lista não veio: a pessoa abre com as três de reserva; quem é da 4ª não fica com o campo em branco.
    p = await abrir('londres', (b) => { b.equipes = null })
    assert.deepEqual(p.opcoes(), ['Sem equipe', 'Equipe 1', 'Equipe 2', 'Equipe 3'])
    assert.equal(p.j().querySelector('[role="alert"]'), null, 'sem mensagem')
    p.t.desmontar()
    p = await abrir('londres', (b) => { b.equipes = null; b.usuarios[1].commercial_team = 4 })
    assert.deepEqual(p.opcoes(), ['Sem equipe', 'Equipe 1', 'Equipe 2', 'Equipe 3', 'Equipe 4'])
    assert.equal(p.escolhida(), 'Equipe 4')
    await p.salvar()
    assert.equal(p.patch().commercial_team, 4, 'salvar outra coisa não tira a pessoa da equipe')
    p.t.desmontar()
    // Excluída com a janela aberta: a frase da tela, não a do servidor, e a janela continua.
    p = await abrir('londres', (b) => b.equipes.push(norte))
    await p.escolher('Vendas Norte')
    p.banco.equipes.pop()
    await p.salvar()
    assert.equal(p.t.texto(p.j().querySelector('[role="alert"]')), 'Essa equipe não existe mais em Cadastros › Venda › Equipe.')
    p.t.desmontar()

    // ── M-924: as contas das equipes que a pessoa vê, uma caixinha por equipe do cadastro
    const conta = (account_name, platform, sales_team, arquivada) => ({ account_name, platform, sales_team, arquivada })
    const CONTAS = [
      conta('loja 10', 'ML', 101), conta('loja 2', 'ML', 101), conta('Amora', 'Amazon', 101, true), conta('loja 2', 'ML', 101, true),
      conta('beta', 'Shopee', 102), conta('gama', 'TikTok', 104), conta('sem dono', 'ML', null), conta('de fora', 'ML', 201), conta('outra', 'ML', 300),
    ]
    const mundo = (b) => {
      b.equipes.unshift(norte)
      b.contas = CONTAS
      b.usuarios[1].sales_teams = [201, 101] // londres
      b.usuarios[3].sales_teams = [10001, 300, 102] // paris: os códigos soltos dela não aparecem para ninguém mais
    }
    const DAS_EQUIPES = ['101 Equipe 1 — Amora (Amazon) · loja 2 (ML) · loja 10 (ML)', '102 Equipe 2 — beta (Shopee)', '103 Equipe 3 — —', '104 Vendas Norte — gama (TikTok)']
    p = await abrir('israel', mundo)
    assert.deepEqual(p.caixas(), DAS_EQUIPES.map((l) => `[ ] ${l}`), 'as equipes em A–Z; nenhum código de outra pessoa nem de conta solta')
    assert.equal(p.travadas(), false)
    assert.match(p.t.texto(p.j().querySelector('[data-contas-equipes]')), /Sem nenhuma marcada, vê as contas de todas as equipes/)
    assert.equal(p.t.calls.filter(([, u]) => u === '/api/users?per_page=200').length, 1, 'a janela não lê as outras pessoas (a chamada é a da lista)')
    // Sem mexer, não vai; marcar a equipe nova manda o código dela.
    await p.salvar()
    assert.ok(!('sales_teams' in p.patch()))
    p.t.desmontar()
    p = await abrir('israel', mundo)
    await p.t.clicar(p.caixa(104))
    await p.t.clicar(p.caixa(103))
    assert.equal(p.escolhida(), 'Equipe 2', 'marcar caixinha não muda a Equipe da pessoa')
    await p.salvar()
    assert.deepEqual([p.patch().sales_teams, p.patch().commercial_team], [[104, 103], 2])
    p.t.desmontar()
    // O código que não é equipe: no fim, só na janela de quem o tem; desmarcado, sai.
    p = await abrir('londres', mundo)
    assert.deepEqual(p.caixas(), [`[x] ${DAS_EQUIPES[0]}`, ...DAS_EQUIPES.slice(1).map((l) => `[ ] ${l}`), '[x] 201 de fora (ML)'])
    await p.t.clicar(p.caixa(201))
    assert.ok(p.caixas().includes('[ ] 201 de fora (ML)'), 'desmarcado, continua à vista até salvar')
    await p.salvar()
    assert.deepEqual(p.patch().sales_teams, [101])
    p.t.desmontar()
    p = await abrir('paris', mundo)
    assert.deepEqual(p.caixas().slice(4), ['[x] 300 outra (ML)', '[x] 10001 Vínculo de acesso 10001'], 'em ordem de número')
    // Marcar e desmarcar volta ao que era: não vai.
    await p.t.clicar(p.caixa(101))
    await p.t.clicar(p.caixa(101))
    await p.salvar()
    assert.ok(!('sales_teams' in p.patch()))
    p.t.desmontar()
    // A lista das equipes demora: a pessoa já abre; as caixinhas só destravam com ela.
    let soltar
    p = await abrir('israel', (b) => { mundo(b); b.esperaEquipes = new Promise((r) => { soltar = r }) })
    assert.equal(p.t.texto(p.j().querySelector('[data-usuario-titulo]')), 'israel')
    assert.equal(p.travadas(), true)
    soltar()
    await esperar()
    assert.equal(p.travadas(), false)
    assert.equal(p.caixas().length, 4)
    p.t.desmontar()
    // A lista não veio: destravam com as três de reserva (a 4ª de quem a tem fica como código solto).
    p = await abrir('israel', (b) => { mundo(b); b.equipes = null; b.usuarios[2].sales_teams = [104] })
    assert.equal(p.travadas(), false)
    assert.deepEqual(p.caixas(), [...DAS_EQUIPES.slice(0, 3).map((l) => `[ ] ${l}`), '[x] 104 gama (TikTok)'])
    p.t.desmontar()
    // As contas não vieram: a mensagem de antes, tudo travado, e o Salvar não manda.
    p = await abrir('londres', (b) => { mundo(b); b.contas = null })
    assert.equal(p.travadas(), true)
    assert.match(p.t.texto(p.j().querySelector('[data-contas-equipes] [role="alert"]')), /^Não foi possível carregar as contas das equipes\./)
    await p.salvar()
    assert.ok(!('sales_teams' in p.patch()))
    p.t.desmontar()

    // ── M-945: administrador com equipe e contas marcadas (como estava no cadastro): tudo desligado,
    // "Sem equipe", nada marcado e a dica; o Salvar limpa a Equipe e não manda as contas.
    const adminDeEquipe = (b) => { mundo(b); Object.assign(b.usuarios[0], { commercial_team: 1, sales_teams: [101, 104] }) }
    p = await abrir('admin', adminDeEquipe)
    assert.deepEqual([p.campo().disabled, p.escolhida(), p.campo().title], [true, 'Sem equipe', 'Administrador vê todas as contas'])
    assert.equal(p.travadas(), true)
    assert.deepEqual(p.caixas(), DAS_EQUIPES.map((l) => `[ ] ${l}`), 'nada marcado')
    assert.equal(p.t.texto(p.j().querySelector('[data-ajuda-equipes]')), 'Administrador vê todas as contas')
    assert.doesNotMatch(p.t.texto(p.j().querySelector('[data-secao="lojas"]')), /Sem nenhuma marcada|com ou sem marcação/)
    await p.salvar()
    assert.equal(p.patch().commercial_team, null)
    assert.ok(!('sales_teams' in p.patch()), 'as contas das equipes de administrador nunca vão')
    assert.equal(p.j(), null, 'o servidor aceitou')
    p.t.desmontar()
    // Quem não é administrador segue com os dois ligados.
    p = await abrir('londres', mundo)
    assert.deepEqual([p.campo().disabled, p.campo().title, p.travadas()], [false, '', false])
    assert.equal(p.t.texto(p.j().querySelector('[data-ajuda-equipes]')), 'Sem nenhuma marcada, vê as contas de todas as equipes (nas telas que os grupos liberam).')
    p.t.desmontar()
  }

  // ═══════════════════════════════════════════════ (e0) a caixinha "Estoque — aba Gerente" (Eduardo 12/12/2026)
  // "Em estoque é pro pessoal ver só movimentação ... É pra aparecer só movimentação em estoque pra eles." O Gerente do
  // Estoque de quem não é administrador passava a ser da caixinha do grupo (a permissão estoque_gerente), logo depois da
  // aba Produtos do Estoque. M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — a caixinha "Estoque — aba
  // Gerente" e a "Vendas — Tarefas" (tabela_precos_tarefas) SAÍRAM do cadastro de grupos (não abrem mais nada: "caixinha
  // que a tela mostra e o código ignora é defeito"). O servidor ainda aceita as chaves e o grupo que já as tem gravadas
  // as leva de volta ao salvar (nada se perde); o rótulo fica, dizendo que saiu (o "deixa de ter" de quem as tem).
  // (Fica antes do bloco (e) de propósito: o (e) já para, no main, na contagem de colunas da tabela Pedidos.)
  {
    armazem.clear()
    const banco = BANCO()
    // Um grupo de antes da M-823, com as duas caixinhas gravadas (e o Controle de Estoque).
    banco.grupos.push({ id: banco.proximo++, nome: 'Estoque com Gerente', descricao: '', permissoes: { controle_estoque: P(true), estoque_gerente: P(true), tabela_precos_tarefas: P(true) }, colunas: {}, membros: [] })
    const t = await montar('pages/cadastro-usuarios-grupos.vue', banco)
    await t.clicar('[data-acao="incluir"]')
    const j = () => t.$('[data-grupo-editar]')
    const ROTULOS = {
      estoque_gerente: 'Estoque — aba Gerente (saiu em 13/12/2026: o Gerente é só do administrador; não abre mais nada)',
      tabela_precos_tarefas: 'Vendas — Tarefas (saiu em 13/12/2026: o Gerente é só do administrador; não abre mais nada)',
    }
    for (const tela of SAIRAM_DOS_GRUPOS) {
      assert.equal(CAN.RESOURCE_LABELS[tela], ROTULOS[tela], `${tela}: o rótulo diz que saiu`)
      assert.ok(!CAN.RESOURCE_GROUPS.some((g) => g.resources.includes(tela)), `${tela}: fora do cadastro de grupos`)
      assert.ok(!CAN.RESOURCES.includes(tela), `${tela}: fora da lista de telas da janela`)
      assert.equal(j().querySelector(`tr[data-tela="${tela}"]`), null, `${tela}: sem a linha na janela do grupo novo`)
    }
    // As vizinhas continuam: a aba Produtos do Estoque e as da Vendas.
    const ordem = [...j().querySelectorAll('tr[data-tela]')].map((tr) => tr.dataset.tela)
    for (const fica of ['estoque_produtos', 'tabela_precos', 'tabela_precos_contas']) assert.ok(ordem.includes(fica), fica)
    assert.ok(CAN.RESOURCE_GROUPS.find((g) => g.label === 'Operação').resources.includes('estoque_produtos'))
    // A busca da janela pela palavra Gerente não acha caixinha nenhuma (até aqui, achava a do Estoque).
    await t.digitar(j().querySelector('[data-campo="busca-tela"]'), 'gerente')
    assert.deepEqual([...j().querySelectorAll('tr[data-tela]')].map((tr) => tr.dataset.tela), [])
    await t.digitar(j().querySelector('[data-campo="busca-tela"]'), '')
    // O grupo novo não manda as duas (nascem desligadas e não aparecem).
    await t.clicar(j().querySelector('tr[data-tela="controle_estoque"] input[aria-label="Ver: Controle de Estoque"]'))
    await t.digitar(j().querySelector('[data-campo="nome"]'), 'Estoque novo')
    j().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true }))
    await esperar()
    const criou = t.calls.find(([m, u]) => m === 'POST' && u === '/api/acesso/grupos')
    assert.deepEqual(criou[2].permissoes.controle_estoque, P(true))
    for (const tela of SAIRAM_DOS_GRUPOS) assert.equal(criou[2].permissoes[tela]?.view ?? false, false, `${tela}: o grupo novo não liga`)
    assert.equal(j(), null)
    // O grupo de antes: a janela não mostra as duas; mexer em outra tela e salvar leva as gravadas de volta como vieram.
    const linhaDoAntigo = [...t.$$('tbody tr')].find((tr) => t.texto(tr).includes('Estoque com Gerente'))
    assert.ok(linhaDoAntigo, 'o grupo de antes na lista')
    await t.clicar(linhaDoAntigo.querySelector('[data-acao="editar"]'))
    for (const tela of SAIRAM_DOS_GRUPOS) assert.equal(j().querySelector(`tr[data-tela="${tela}"]`), null, `${tela}: sem a linha no grupo de antes`)
    await t.clicar(j().querySelector('tr[data-tela="controle_estoque"] input[aria-label="Editar: Controle de Estoque"]'))
    j().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true }))
    await esperar()
    const gravou = t.calls.filter(([m, u, , modo]) => m === 'PATCH' && /^\/api\/acesso\/grupos\/\d+$/.test(u) && modo !== 'so_conferir').at(-1)
    assert.ok(gravou, 'o PATCH do grupo de antes')
    assert.deepEqual(gravou[2].permissoes.controle_estoque, P(true, true))
    const antigo = banco.grupos.find((g) => g.nome === 'Estoque com Gerente')
    for (const tela of SAIRAM_DOS_GRUPOS) {
      assert.deepEqual(gravou[2].permissoes[tela], P(true), `${tela}: vai de volta como veio`)
      assert.deepEqual(antigo.permissoes[tela], P(true), `${tela}: o gravado fica`)
    }
    assert.equal(j(), null)
    t.desmontar()
  }

  // ═══════════════════════════════════════════════ (e) Cadastros › Usuários grupos
  {
    armazem.clear()
    const banco = BANCO()
    const t = await montar('pages/cadastro-usuarios-grupos.vue', banco)
    assert.deepEqual(t.fileiras(), [['Usuários'], ['Usuários', 'Grupos', 'Tarefas'], ['Grupos']])
    assert.deepEqual(t.barra(), ['busca', 'layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.deepEqual(t.titulos(), ['', 'Grupo', 'Descrição', 'Telas', 'Colunas fechadas', 'Pessoas', ''])
    assert.match(t.texto(t.$('[data-vazio]')), /Nenhum grupo ainda: use \+ Incluir/)
    assert.equal(t.contador(), '0 grupos · 0 selecionados')
    assert.ok(t.$('[data-acao="excel"]').disabled, 'sem grupos: Excel desligado')

    // + Incluir: a janela do grupo novo, com as seções do menu e só as telas que o servidor aceita em grupo.
    await t.clicar('[data-acao="incluir"]')
    const j = () => t.$('[data-grupo-editar]')
    assert.equal(t.texto(j().querySelector('h2')), 'Novo grupo')
    assert.equal(t.texto(j().querySelector('[data-grupo-resumo]')), '0 telas ligadas')
    // Grupo novo: nasce em "Todas" (não há ligada para mostrar).
    const modos = () => [...j().querySelectorAll('[data-grupo-filtro] [data-modo]')].map((b) => [t.texto(b), b.getAttribute('aria-pressed')])
    assert.deepEqual(modos().map(([texto]) => texto.replace(/\d+/, 'N')), ['Ligadas (N)', 'Todas (N)'])
    assert.deepEqual(modos().map(([, ligado]) => ligado), ['false', 'true'])
    assert.deepEqual([...j().querySelectorAll('[data-grupo-telas] thead th')].map((th) => t.texto(th).replace(/ todas · nenhuma$/, '')), ['Tela', 'Ver', 'Editar', 'Excluir', 'Colunas das tabelas'])
    const telasNaTela = [...j().querySelectorAll('tr[data-tela]')].map((tr) => tr.dataset.tela)
    assert.ok(telasNaTela.length > 40 && telasNaTela.every((x) => TELAS.includes(x)))
    for (const fora of FORA) assert.ok(!telasNaTela.includes(fora), `${fora}: quem liga é o E-mail › Administração`)
    assert.ok(!telasNaTela.includes('atendimento'), 'tela que o menu das permissões nunca mostrou: fica como está')
    assert.match(t.texto(j()), /As caixas de e-mail de cada pessoa seguem em Atendimento › E-mail › Administração\./)
    // Sem nome não salva.
    const salvar = async () => { j().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true })); await esperar() }
    await salvar()
    assert.equal(t.texto(j().querySelector('[data-grupo-erro]')), 'Dê um nome ao grupo.')
    assert.ok(!t.calls.some(([m]) => m === 'POST'))
    // "Copiar as telas de": as pessoas que não são administradoras; preenche com o que a pessoa abre hoje.
    const copiar = j().querySelector('[data-campo="copiar"]')
    assert.deepEqual([...copiar.options].map((o) => o.textContent.trim()), ['— começar em branco —', 'israel', 'londres', 'novata', 'paris'])
    await t.digitar(copiar, 'londres')
    assert.equal(t.texto(j().querySelector('[data-grupo-resumo]')), '3 telas ligadas', 'as 3 que a tela mostra (a 4ª vai junto, guardada)')
    const marcas = (tela) => [...j().querySelectorAll(`tr[data-tela="${tela}"] input`)].map((i) => i.checked)
    assert.deepEqual(marcas('chamados'), [true, true, false])
    assert.deepEqual(marcas('devolucoes'), [true, false, false])
    // A cascata: marcar Excluir liga Editar e Ver; desmarcar Ver desliga a linha.
    await t.clicar(j().querySelector('tr[data-tela="devolucoes"] input[aria-label="Excluir: Devoluções"]'))
    assert.deepEqual(marcas('devolucoes'), [true, true, true])
    await t.clicar(j().querySelector('tr[data-tela="devolucoes"] input[aria-label="Ver: Devoluções"]'))
    assert.deepEqual(marcas('devolucoes'), [false, false, false])
    assert.equal(t.texto(j().querySelector('[data-grupo-resumo]')), '2 telas ligadas')
    await t.digitar(j().querySelector('[data-campo="nome"]'), 'Vendas')
    await t.digitar(j().querySelector('[data-campo="descricao"]'), 'Equipes 1, 2 e 3')
    await salvar()
    const criou = t.calls.find(([m, u]) => m === 'POST' && u === '/api/acesso/grupos')
    assert.equal(criou[2].nome, 'Vendas')
    assert.equal(criou[2].descricao, 'Equipes 1, 2 e 3')
    assert.deepEqual(criou[2].permissoes.chamados, P(true, true))
    assert.deepEqual(criou[2].permissoes.produtos, P(true))
    assert.deepEqual(criou[2].permissoes.devolucoes, P())
    assert.deepEqual(criou[2].permissoes.atendimento, P(true), 'a tela que a matriz não mostra vai como a pessoa tem')
    assert.equal(criou[2].permissoes.atendimento_email_leitura, undefined, 'as caixas de e-mail não entram em grupo')
    assert.equal(j(), null)
    assert.deepEqual(criou[2].colunas, {}, 'nenhuma coluna fechada')
    assert.deepEqual(t.corpo(), [['', 'Vendas', 'Equipes 1, 2 e 3', '3 telas', '—', '—', 'Editar']])
    assert.deepEqual(banco.grupos[0].membros, [], 'copiar as telas não põe a pessoa no grupo')
    assert.equal(t.contador(), '1 grupo · 0 selecionados')
    // Nome repetido: o servidor recusa e a janela mostra o motivo.
    await t.clicar('[data-acao="incluir"]')
    await t.digitar(j().querySelector('[data-campo="nome"]'), 'vendas')
    await salvar()
    assert.equal(t.texto(j().querySelector('[data-grupo-erro]')), 'Já existe um grupo com esse nome.')
    await t.clicar(t.$$('[data-grupo-editar] button').find((b) => t.texto(b) === 'Cancelar'))

    // Com pessoas no grupo (londres e israel entram pela janela delas: aqui, direto no dublê).
    for (const id of ['londres', 'israel']) {
      banco.grupos[0].membros.push(id)
      const u = banco.usuarios.find((x) => x.id === id)
      u.permissions = calcular(u.permissions, [banco.grupos[0].permissoes])
    }
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.corpo(), [['', 'Vendas', 'Equipes 1, 2 e 3', '3 telas', '—', 'londres, israel', 'Editar']])
    // Editar: sem o "Copiar"; mudar as telas CONFERE antes e mostra quem muda; só grava no "Salvar assim".
    await t.clicar('tbody [data-acao="editar"]')
    assert.equal(t.texto(j().querySelector('[data-grupo-resumo]')), '2 telas ligadas · 2 pessoas')
    // Grupo com telas: abre em "Ligadas", só com as que ele tem; "Todas" mostra o resto; a busca filtra pelo nome.
    assert.deepEqual(modos(), [['Ligadas (2)', 'true'], [`Todas (${telasNaTela.length})`, 'false']])
    assert.deepEqual([...j().querySelectorAll('tr[data-tela]')].map((tr) => tr.dataset.tela).sort(), ['chamados', 'produtos'])
    await t.digitar(j().querySelector('[data-campo="busca-tela"]'), 'cham')
    assert.deepEqual([...j().querySelectorAll('tr[data-tela]')].map((tr) => tr.dataset.tela), ['chamados'])
    await t.digitar(j().querySelector('[data-campo="busca-tela"]'), 'tela que não existe')
    assert.match(t.texto(j().querySelector('[data-grupo-vazio]')), /Nenhuma tela/)
    await t.digitar(j().querySelector('[data-campo="busca-tela"]'), '')
    await t.clicar(j().querySelector('[data-modo="todas"]'))
    assert.equal(j().querySelectorAll('tr[data-tela]').length, telasNaTela.length)
    assert.match(t.texto(j().querySelector('[data-grupo-pessoas]')), /No grupo: londres, israel\. Quem entra e quem sai: Cadastros › Usuários, clique na pessoa\./)
    assert.equal(j().querySelector('[data-campo="copiar"]'), null)
    await t.clicar(j().querySelector('tr[data-tela="produtos"] input[aria-label="Ver: Produtos"]'))
    await t.clicar(j().querySelector('tr[data-tela="tabela_precos"] input[aria-label="Editar: Vendas"]'))
    await salvar()
    assert.deepEqual(t.calls.at(-1).slice(0, 2).concat(t.calls.at(-1).at(-1)), ['PATCH', '/api/acesso/grupos/1', 'so_conferir'])
    assert.equal(Object.keys(t.calls.at(-1)[2]).join(), 'permissoes', 'o "só conferir" leva só as telas')
    const conferido = j().querySelector('[data-grupo-conferido]')
    assert.match(t.texto(conferido), /Com estas telas, 2 pessoas do grupo mudam:/)
    assert.equal(t.texto(conferido.querySelector('[data-muda="londres"]')), 'londres — passa a ter: Vendas (ver, editar) — deixa de ter: Produtos (ver)')
    assert.equal(t.texto(j().querySelector('[data-acao="salvar"]')), 'Salvar assim')
    assert.deepEqual(banco.grupos[0].permissoes.produtos, P(true), 'conferir não grava')
    // Mexer de novo desfaz a conferência (volta a "Salvar").
    await t.clicar(j().querySelector('tr[data-tela="chamados"] input[aria-label="Excluir: Chamados"]'))
    assert.equal(j().querySelector('[data-grupo-conferido]'), null)
    assert.equal(t.texto(j().querySelector('[data-acao="salvar"]')), 'Salvar')
    await salvar()
    assert.match(t.texto(j().querySelector('[data-muda="israel"]')), /passa a ter: Vendas \(ver, editar\) · Chamados \(excluir\) — deixa de ter: Produtos \(ver\)/)
    await salvar() // "Salvar assim"
    assert.equal(j(), null)
    const gravou = t.calls.filter(([m, u, , modo]) => m === 'PATCH' && u === '/api/acesso/grupos/1' && modo !== 'so_conferir')
    assert.equal(gravou.length, 1)
    assert.deepEqual(Object.keys(gravou[0][2]), ['nome', 'descricao', 'permissoes', 'colunas'], 'as telas mudaram: vão com as colunas, que as seguem')
    assert.deepEqual(banco.usuarios.find((u) => u.id === 'israel').permissions.tabela_precos, P(true, true), 'as pessoas do grupo mudam junto')
    assert.deepEqual(banco.usuarios.find((u) => u.id === 'israel').permissions.produtos, P())
    assert.deepEqual(banco.usuarios.find((u) => u.id === 'londres').permissions.atendimento_email_leitura, P(true), 'a caixa de e-mail fica')
    // Só o nome ou a descrição: sem conferência e sem mandar as telas.
    await t.clicar('tbody [data-acao="editar"]')
    await t.digitar(j().querySelector('[data-campo="descricao"]'), 'As três equipes de vendas')
    await salvar()
    assert.deepEqual(t.calls.at(-2), ['PATCH', '/api/acesso/grupos/1', { nome: 'Vendas', descricao: 'As três equipes de vendas' }])
    assert.equal(celula(t.corpo()[0], 2), 'As três equipes de vendas')

    // ── As colunas das tabelas (09/12/2026): na linha da tela, o botão abre as caixinhas (como as do
    // menu Layout). Só abre com o Ver ligado; desligar uma coluna e tirar o Layout grava só o que
    // foge do padrão, sem conferência (as telas não mudaram).
    await t.clicar('tbody [data-acao="editar"]')
    await t.clicar(j().querySelector('[data-modo="todas"]'))
    const linhaContas = () => j().querySelector('tr[data-tela="lojas_info"]')
    const botaoColunas = () => linhaContas().querySelector('[data-colunas-de="lojas_info"]')
    assert.ok(botaoColunas().disabled, 'sem o Ver, as colunas não abrem')
    assert.equal(t.texto(botaoColunas()), 'Colunas')
    assert.equal(j().querySelector('tr[data-tela="chamados"] [data-colunas-de]'), null, 'tela sem tabela ligada aos grupos: sem o botão')
    await t.clicar(linhaContas().querySelector('input[aria-label="Ver: Contas (info)"]'))
    assert.equal(t.texto(botaoColunas()), 'todas as 25')
    assert.equal(j().querySelector('[data-colunas-quadro]'), null, 'fechado até clicar')
    await t.clicar(botaoColunas())
    const quadro = () => j().querySelector('[data-colunas-quadro="lojas_info"] [data-tabela="contas"]')
    const caixas = () => [...quadro().querySelectorAll('input[data-coluna]')]
    assert.deepEqual(caixas().map((c) => c.dataset.coluna), CONTAS.colunas.map((c) => c.chave))
    assert.ok(caixas().every((c) => c.checked && c.type === 'checkbox' && /\bsize-4\b.*\baccent-primary\b/.test(c.className)), 'caixinhas como as do Layout, todas marcadas')
    assert.deepEqual([...quadro().querySelectorAll('[data-acao]')].map((b) => [b.dataset.acao, t.texto(b)]), [['colunas-marcar-todas', 'Marcar todas'], ['colunas-limpar', 'Limpar']])
    assert.equal(quadro().querySelectorAll('[data-icone="Lock"]').length, 11, 'o cadeado nas que o servidor corta')
    assert.equal(t.texto(quadro().querySelector('[data-tabela-resumo]')), 'todas as 25 colunas à vista')
    const layout = () => quadro().querySelector('[data-campo="layout"]')
    assert.ok(layout().checked, 'o Layout da pessoa fica, até tirar')
    assert.equal(layout().closest('label').title, 'Com o Layout, a pessoa arruma a ordem, esconde e filtra as colunas liberadas. Sem ele, ela vê as liberadas como estão.')
    assert.equal(quadro().querySelector('[data-layout-legenda]'), null, 'Contas: só a dica de sempre, sem legenda')
    await t.clicar(quadro().querySelector('[data-coluna="password"]'))
    await t.clicar(quadro().querySelector('[data-coluna="email"]'))
    await t.clicar(layout())
    assert.equal(t.texto(quadro().querySelector('[data-tabela-resumo]')), '23 de 25 colunas à vista')
    assert.equal(t.texto(botaoColunas()), '23 de 25 · sem Layout')
    assert.equal(t.texto(j().querySelector('[data-grupo-resumo]')), '3 telas ligadas · 2 colunas desligadas · 2 pessoas')
    // "Limpar" e "Marcar todas", como no Layout.
    await t.clicar(quadro().querySelector('[data-acao="colunas-limpar"]'))
    assert.ok(caixas().every((c) => !c.checked))
    assert.equal(t.texto(botaoColunas()), '0 de 25 · sem Layout')
    await t.clicar(quadro().querySelector('[data-acao="colunas-marcar-todas"]'))
    assert.ok(caixas().every((c) => c.checked))
    await t.clicar(quadro().querySelector('[data-coluna="password"]'))
    await t.clicar(quadro().querySelector('[data-coluna="email"]'))
    // Salvar: as telas mudaram (Contas entrou), então confere quem muda e grava tudo junto.
    await salvar()
    assert.match(t.texto(j().querySelector('[data-muda="londres"]')), /passa a ter: Contas \(info\) \(ver\)/)
    await salvar()
    assert.equal(j(), null)
    assert.deepEqual(t.calls.findLast(([m, , , modo]) => m === 'PATCH' && modo !== 'so_conferir')[2].colunas, { contas: { ocultas: ['email', 'password'], sem_layout: true } })
    assert.deepEqual(banco.grupos[0].colunas, { contas: { ocultas: ['email', 'password'], sem_layout: true } })
    assert.equal(celula(t.corpo()[0], 4), 'Contas: sem E-mail, Senha · sem Layout', 'a lista diz o que o grupo fecha')
    // Só as colunas (religar o E-mail): sem conferência e sem mandar as telas.
    await t.clicar('tbody [data-acao="editar"]')
    assert.deepEqual([...j().querySelectorAll('tr[data-tela]')].map((tr) => tr.dataset.tela).sort(), ['chamados', 'lojas_info', 'tabela_precos'], 'abre em Ligadas')
    assert.equal(t.texto(botaoColunas()), '23 de 25 · sem Layout')
    await t.clicar(botaoColunas())
    assert.deepEqual(caixas().filter((c) => !c.checked).map((c) => c.dataset.coluna), ['email', 'password'], 'abre como foi gravado')
    assert.ok(!layout().checked)
    await t.clicar(quadro().querySelector('[data-coluna="email"]'))
    await salvar()
    assert.equal(j(), null)
    assert.deepEqual(t.calls.findLast(([m]) => m === 'PATCH'), ['PATCH', '/api/acesso/grupos/1', { nome: 'Vendas', descricao: 'As três equipes de vendas', colunas: { contas: { ocultas: ['password'], sem_layout: true } } }])
    assert.equal(celula(t.corpo()[0], 4), 'Contas: sem Senha · sem Layout')
    // Desligar o Ver da tela leva as colunas dela embora (o servidor também as tira).
    await t.clicar('tbody [data-acao="editar"]')
    await t.clicar(linhaContas().querySelector('input[aria-label="Ver: Contas (info)"]'))
    assert.ok(botaoColunas().disabled)
    assert.equal(j().querySelector('[data-colunas-quadro]'), null)
    await salvar()
    await salvar() // "Salvar assim": as pessoas perdem Contas
    assert.equal(j(), null)
    assert.deepEqual(banco.grupos[0].colunas, {})
    assert.equal(celula(t.corpo()[0], 4), '—')

    // O Estoque (09/12/2026): a Movimentação na tela que a abre (Controle de Estoque), com o Layout;
    // a aba Produtos de consulta na dela, de colunas paradas (sem Layout para tirar).
    assert.deepEqual(TABELAS.map((x) => [x.chave, x.tela, x.nome, x.layout, x.colunas.length]), [
      // M-676: sem a coluna Exceções.
      ['contas', 'lojas_info', 'Contas', true, 25],
      // 14/12/2026 (M-872): +Financeiro, a última (o dia do pagamento gerado pela Conferência).
      ['estoque_movimentacao', 'controle_estoque', 'Estoque › Movimentação', true, 15],
      ['estoque_produtos', 'estoque_produtos', 'Estoque › Produtos', false, 6],
      // 09/12/2026: o Pedidos só para consultar (a tela erp_pedidos), com o Layout.
      // 10/12/2026: +Status na plataforma, Envio e Chamado (as colunas de trabalho do pessoal de estoque).
      // 14/12/2026: +Reembolso (a soma dos reembolsos do pedido, para as equipes de venda).
      ['pedidos', 'erp_pedidos', 'Pedidos', true, 24],
    ])
    await t.clicar('[data-acao="incluir"]')
    // 11/12/2026 (dono, para o pessoal de vendas): na tela "Estoque — aba Produtos" a caixinha vale inteira, e o
    // texto da linha diz o que cada uma faz (o servidor: services/erp_acesso.ve_produtos e produtos_edita). Antes
    // dizia "só ver ... sem Custo", e o Editar marcado não mudava nada.
    const rotuloProdutos = CAN.RESOURCE_LABELS.estoque_produtos
    assert.match(rotuloProdutos, /^Estoque — aba Produtos \(Ver: .*página do produto só para olhar, com o Custo · Editar: altera Descrição, Cor, Produto modelo, Garantia, EAN, medidas e peso · Excluir: nada a mais · só nas tags de estoque da pessoa\)$/)
    assert.doesNotMatch(rotuloProdutos, /só ver|sem Custo/)
    assert.equal(t.texto(j().querySelector('tr[data-tela="estoque_produtos"] td')), rotuloProdutos, 'a linha do cadastro mostra esse texto')
    for (const acao of ['Ver', 'Editar', 'Excluir']) assert.ok(j().querySelector(`tr[data-tela="estoque_produtos"] input[aria-label="${acao}: ${rotuloProdutos}"]`), acao)
    // 11/12/2026: a linha Pedidos também diz o que cada caixinha faz. Editar e Excluir não liberam nada (ninguém
    // lê no servidor); alterar, incluir e tirar produto do pedido é da equipe de venda (erp_acesso.altera_produtos_do_pedido),
    // e o reembolso é da linha Reembolso. Antes dizia só "só ver", e quem marcava Editar achava que liberava a alteração.
    // M-794: a subaba Logística da Pedidos é da linha Logística (Ver lê as regras de status, Editar grava).
    const rotuloPedidos = CAN.RESOURCE_LABELS.erp_pedidos
    assert.match(rotuloPedidos, /^Pedidos \(Ver: a tela Pedidos, só nas tags de estoque e nas lojas da equipe da pessoa · Editar e Excluir: nada a mais · alterar, incluir e tirar produto do pedido: só o administrador e as três equipes de venda, pela equipe e não por esta caixinha · o reembolso segue a linha Reembolso · a subaba Logística segue a linha Logística\)$/)
    assert.equal(t.texto(j().querySelector('tr[data-tela="erp_pedidos"] td')), rotuloPedidos, 'a linha do cadastro mostra esse texto')
    for (const acao of ['Ver', 'Editar', 'Excluir']) assert.ok(j().querySelector(`tr[data-tela="erp_pedidos"] input[aria-label="${acao}: ${rotuloPedidos}"]`), acao)
    for (const [tela, nome] of [['controle_estoque', 'Controle de Estoque'], ['estoque_produtos', CAN.RESOURCE_LABELS.estoque_produtos], ['erp_pedidos', CAN.RESOURCE_LABELS.erp_pedidos]]) {
      await t.clicar(j().querySelector(`tr[data-tela="${tela}"] input[aria-label="Ver: ${nome}"]`))
      await t.clicar(j().querySelector(`[data-colunas-de="${tela}"]`))
    }
    const mov = j().querySelector('[data-colunas-quadro="controle_estoque"] [data-tabela="estoque_movimentacao"]')
    assert.match(t.texto(mov), /^Estoque › MovimentaçãoMarcar todas·Limpartodas as 15 colunas à vista/)
    assert.deepEqual([...mov.querySelectorAll('input[data-coluna]')].map((c) => c.dataset.coluna).slice(0, 4), ['produto_modelo', 'cor', 'condicao', 'code'])
    assert.ok(mov.querySelector('[data-campo="layout"]').checked)
    assert.equal(mov.querySelector('[data-layout-legenda]'), null, 'a caixinha da Movimentação não é a da Pedidos: sem a legenda')
    assert.equal(mov.querySelectorAll('[data-icone="Lock"]').length, 0, 'só somem da tela: sem cadeado')
    const cons = j().querySelector('[data-colunas-quadro="estoque_produtos"] [data-tabela="estoque_produtos"]')
    assert.deepEqual([...cons.querySelectorAll('input[data-coluna]')].map((c) => c.dataset.coluna), ['produto_modelo', 'cor', 'condicao', 'code', 'estoque', 'fotos'])
    assert.equal(cons.querySelector('[data-campo="layout"]'), null, 'colunas paradas: sem a caixinha do Layout')
    // O Pedidos: as 24 colunas do registro, com a caixinha do Layout; Cliente, Total e CEP o servidor também corta (cadeado).
    const ped = j().querySelector('[data-colunas-quadro="erp_pedidos"] [data-tabela="pedidos"]')
    assert.match(t.texto(ped), /^PedidosMarcar todas·Limpartodas as 24 colunas à vista/)
    assert.deepEqual([...ped.querySelectorAll('input[data-coluna]')].map((c) => c.dataset.coluna).slice(0, 5), ['data', 'cliente', 'cep', 'plataforma', 'conta'])
    assert.ok(ped.querySelector('[data-campo="layout"]').checked)
    assert.equal(ped.querySelectorAll('[data-icone="Lock"]').length, 3)
    // 11/12/2026 (Eduardo: "tem que valer ali no cadastro onde eu tentei"): embaixo da caixinha da Pedidos, escrito, o
    // que ela decide — marcada e desmarcada; a mesma frase na dica do mouse.
    const legenda = () => ped.querySelector('[data-layout-legenda]')
    assert.equal(t.texto(legenda()), LEGENDA_PEDIDOS)
    assert.equal(ped.querySelector('[data-campo="layout"]').closest('label').title, LEGENDA_PEDIDOS)
    assert.equal(legenda().previousElementSibling, ped.querySelector('[data-campo="layout"]').closest('label'), 'logo abaixo da caixinha')
    await t.clicar(mov.querySelector('[data-coluna="saldo"]'))
    await t.clicar(cons.querySelector('[data-coluna="fotos"]'))
    await t.clicar(ped.querySelector('[data-coluna="cliente"]'))
    await t.clicar(ped.querySelector('[data-campo="layout"]'))
    assert.ok(!ped.querySelector('[data-campo="layout"]').checked)
    assert.equal(t.texto(legenda()), LEGENDA_PEDIDOS, 'desmarcada, a legenda continua ali')
    assert.equal(t.texto(j().querySelector('[data-colunas-de="controle_estoque"]')), '14 de 15')
    assert.equal(t.texto(j().querySelector('[data-colunas-de="estoque_produtos"]')), '5 de 6')
    assert.equal(t.texto(j().querySelector('[data-colunas-de="erp_pedidos"]')), '23 de 24 · sem Layout')
    await t.digitar(j().querySelector('[data-campo="nome"]'), 'Estoque')
    await salvar()
    assert.deepEqual(banco.grupos.find((g) => g.nome === 'Estoque').colunas, {
      estoque_movimentacao: { ocultas: ['saldo'], sem_layout: false }, estoque_produtos: { ocultas: ['fotos'], sem_layout: false },
      pedidos: { ocultas: ['cliente'], sem_layout: true },
    })
    assert.match(celula(t.corpo()[0], 4), /^Estoque › Movimentação: sem Saldo; Estoque › Produtos: sem Fotos; Pedidos: sem Cliente/)
    banco.grupos = banco.grupos.filter((g) => g.nome !== 'Estoque')
    await t.clicar('[data-acao="atualizar"]')

    // Excluir: grupo com pessoas é recusado com o motivo; vazio, sai.
    banco.grupos.push({ id: banco.proximo++, nome: 'Antigo', descricao: '', permissoes: {}, membros: [] })
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['Antigo', 'Vendas'])
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '2 grupos · 2 selecionados')
    await t.clicar('[data-acao="excluir-selecionados"]')
    const janela = document.querySelector('[data-janela="selecao-lote"]')
    assert.match(t.texto(janela), /Excluir os 2 grupos marcados\?/)
    assert.match(t.texto(janela), /Antigo — Sem pessoas/)
    assert.match(t.texto(janela), /Vendas — 2 pessoas/)
    await t.clicar(janela.querySelector('[data-acao="confirmar-selecao"]'))
    assert.match(t.texto(t.$('[data-lista-recusados]')), /Vendas: Tem 2 pessoas: tire do grupo antes \(Cadastros › Usuários, clique na pessoa\)\./)
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['Vendas'], 'o vazio saiu; o que tem pessoas ficou')
    // O "Filtrar" do Layout só nas Pessoas.
    const comFiltro = t.$$('[data-menu-layout] [data-ordem-item]').filter((i) => [...i.querySelectorAll('button')].some((b) => t.texto(b) === 'Filtrar'))
    assert.deepEqual(comFiltro.map((i) => t.texto(i).replace(/\s*Filtrar$/, '')), ['Pessoas'])
    await t.clicar('[data-acao="excel"]')
    assert.match(t.baixados[0], /^cadastros-usuarios-grupos-\d{4}-\d{2}-\d{2}\.csv$/)
    t.desmontar()
  }

  // ═══════════════════════════════════════════════ quem não é administrador
  {
    // A página e a aba são só de administrador (middleware admin; o servidor também recusa).
    for (const p of ['pages/cadastro-usuarios.vue', 'pages/cadastro-usuarios-grupos.vue']) {
      assert.match(ler(p), /definePageMeta\(\{\s*path: '\/usuarios(-grupos)?',\s*middleware: \['admin'\],\s*\}\)/, p)
    }
    const banco = BANCO()
    banco.logado = 'londres'
    const t = await montar('pages/cadastro-usuarios-grupos.vue', banco)
    assert.match(t.texto(t.$('[role="alert"]')), /admin_only|Não consegui carregar os grupos\./, 'se chegasse à página, o servidor recusa')
    assert.deepEqual(t.corpo().map((l) => l.length), [1], 'nenhum grupo na tela')
    t.desmontar()
  }

  console.log('cadastro-usuarios-grupos: ok')
})().catch((e) => { console.error(e); process.exit(1) })
