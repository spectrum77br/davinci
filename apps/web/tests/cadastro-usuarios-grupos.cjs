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
//      abre a janela e a caixinha só marca; a lixeira APAGA, com o motivo de quem não sai (M-976);
//      "+ Incluir" pede Nome e Senha (letras e números), mostra o erro embaixo do campo e abre a
//      janela da pessoa nova; (c3) os desabilitados de antes aparecem como "Inativo", em cinza;
//      (c4) M-1016: a coluna Centro de custo (o texto de cada caso, a busca, o Filtrar e o Excel);
//  (d) a janela da pessoa (M-965): as seções, o Salvar grava a pessoa e os grupos, a confirmação de
//      quem perde tela, ?editar=<id>. Os campos com setinha de verdade: usuario-janela-m965.cjs;
//  (d2) as equipes das contas pela lista de Cadastros › Venda › Equipe (M-923 e M-965); a Equipe
//      única e o Duoke saíram (M-977); administrador não entra em equipe (M-945);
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
    // 16/12/2026: a coluna com as opções do Filtrar (o Monitorar, opcoes=MONITORAR_OPCOES): lidas da constante.
    const opcoesDe = (nome, coluna) => [...new RegExp(`^${nome}: [^=]+= \\(\\n([\\s\\S]*?)^\\)`, 'm').exec(fonte)[1].matchAll(/\("([^"]+)", "([^"]+)"\)/g)].map((o) => ({ chave: `${coluna}:${o[1]}`, rotulo: o[2] }))
    const colunas = [...bloco.matchAll(/^        Coluna\("([^"]+)", "([^"]+)"(, campos=\(([^)]*)\))?(, opcoes=([A-Z_]+))?\),$/gm)].map((m) => ({ chave: m[1], rotulo: m[2], servidor: !!m[3], ...(m[6] ? { opcoes: opcoesDe(m[6], m[1]) } : {}) }))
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
  // M-676: a coluna Exceções saiu de Contas (as regras ficam na janela da Restrição). M-996 (17/12/2026): sem o Bling ID, 24 colunas.
  assert.equal(CONTAS.colunas.length, 24)
  assert.deepEqual(CONTAS.colunas.filter((c) => c.servidor).map((c) => c.rotulo), ['Responsável', 'Servidor', 'CNPJ', 'Banco', 'E-mail', 'Fone', 'Senha', 'End. Envio', 'End. Devolução', 'Obs'])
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
  assert.equal(G.contagemDasColunas(CONTAS, vazia), 'todas as 24')
  assert.equal(G.contagemDasColunas(CONTAS, { ocultas: ['email', 'password'], sem_layout: false }), '22 de 24')
  assert.equal(G.resumoDaTabela(CONTAS, { ocultas: ['email', 'password'], sem_layout: true }), '22 de 24 colunas · sem Layout')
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
  adspower: null, threema: null, last_login_at: null, disabled_at: null, permissions: {}, has_password: false,
  stock_tags: null, sales_teams: null, marketing_teams: null, ...extra,
})
function BANCO() {
  return {
    logado: 'admin',
    usuarios: [
      pessoa('admin', { role: 'admin', name: 'Admin de sempre' }),
      // Vendas de hoje: três telas e a caixa de e-mail (fora dos grupos), mais uma chave solta.
      pessoa('londres', { name: 'londres', threema: 'TSTL0001', permissions: { chamados: P(true, true), devolucoes: P(true), produtos: P(true), atendimento: P(true), atendimento_email_leitura: P(true), controle_estoque_see_all: true } }),
      pessoa('israel', { name: 'israel', permissions: { chamados: P(true, true), devolucoes: P(true), produtos: P(true) } }),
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
      // 16/12/2026: as opções do Filtrar ("logistica:problemas") também valem, como no servidor (Tabela.todas).
      const fora = (e.ocultas || []).find((c) => !(tabela ? G.chavesDaTabela(tabela) : []).includes(c))
      if (!tabela || fora) throw erro(400, { code: 'coluna_desconhecida', message: 'Coluna que não existe.' })
      if (!permissoes[tabela.tela]?.view) continue
      const ocultas = G.chavesDaTabela(tabela).filter((c) => e.ocultas.includes(c))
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
    if (metodo === 'GET' && (url === '/api/users?per_page=200' || url === '/api/users?per_page=200&include_disabled=true')) {
      // M-976: Cadastros › Usuários pede também os desabilitados de antes (a tela mostra "Inativo").
      const itens = url.endsWith('include_disabled=true') ? banco.usuarios : banco.usuarios.filter((u) => !u.disabled_at)
      return { items: itens.map(publico), total: itens.length, page: 1, per_page: 200 }
    }
    if (metodo === 'POST' && url === '/api/users') {
      // Como o servidor da M-950 e da M-978: o nome e a senha de letras e números; o e-mail não vem.
      const { name: nome, password: senha, ...resto } = options.body
      const dono = banco.usuarios.find((u) => u.name?.toLowerCase() === nome.toLowerCase())
      if (dono) throw erro(409, { code: 'nome_repetido', mensagem: dono.disabled_at ? 'Este nome é de um usuário desabilitado. Use outro.' : 'Já existe um usuário com este nome.' })
      if (senha === 'abc123') throw erro(422, { code: 'senha_obvia', mensagem: 'Senha fácil demais. Escolha outra.' })
      if (resto.threema === 'CURTO') throw erro(422, { code: 'threema_invalido', message: 'O ID do Threema tem 8 letras/números (ex.: ABCD1234): confira.' })
      banco.usuarios.push(pessoa(nome, { ...resto, email: null, name: nome, status: 'pending', has_password: true }))
      return publico(banco.usuarios.at(-1))
    }
    if (url === '/api/produto-cadastros/listas') {
      if (!banco.tags_envio) throw erro(500, null)
      return { tags_envio: [...banco.tags_envio] }
    }
    // M-1016: Cadastros › Centro de custo (a coluna da tabela e a janela da pessoa); sem `banco.centros`, a leitura falha.
    if (metodo === 'GET' && url === '/api/centros-custo') {
      if (!banco.centros) throw erro(500, null)
      return clone(banco.centros)
    }
    // M-976: como services/apagar_usuario — o próprio, administrador e quem tem dados ficam, com o motivo.
    const motivoDe = (u) => (u.id === banco.logado ? 'É o seu usuário: não dá para excluir o próprio.'
      : u.role === 'admin' ? 'É administrador: não sai.' : banco.segura?.[u.id] ?? null)
    if (metodo === 'GET' && url === '/api/users/excluir-varios/previa') {
      return { itens: options.query.ids.split(',').map((id) => ({ id, nome: achar(id).name, pode: !motivoDe(achar(id)), motivo: motivoDe(achar(id)) })) }
    }
    if (metodo === 'POST' && url === '/api/users/excluir-varios') {
      const excluidos = [], recusados = []
      for (const id of options.body.ids) {
        const u = achar(id)
        if (motivoDe(u)) { recusados.push({ id, nome: u.name, motivo: motivoDe(u) }); continue }
        banco.usuarios.splice(banco.usuarios.indexOf(u), 1)
        excluidos.push(id)
      }
      return { excluidos, recusados, notas: [] }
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
        // M-977: a Equipe única e o Duoke saíram; quem mandar, erro do teste.
        assert.ok(!('commercial_team' in options.body) && !('duoke' in options.body), 'M-977: sem Equipe única nem Duoke')
        // M-920: o código novo das contas tem de estar no cadastro (o que a pessoa já tinha passa).
        const novos = (options.body.sales_teams ?? []).filter((c) => !(u.sales_teams ?? []).includes(c))
        if (banco.equipes && novos.some((c) => !banco.equipes.some((e) => e.id === c))) throw erro(422, { code: 'equipe_inexistente', message: 'Equipe não existe no cadastro.' })
        // M-945: administrador não entra em equipe.
        if (u.role === 'admin' && options.body.sales_teams?.length) throw erro(422, { code: 'admin_sem_equipe', mensagem: 'Administrador vê todas as contas: não entra em equipe.' })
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
  for (const n of ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'LayoutColunasMenu', 'UsuarioCaixas', 'UsuarioEditar', 'UsuarioGrupoEditar']) app.component(n, componente(`components/${n}.vue`, globais))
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
    assert.deepEqual(t.calls, [['GET', '/api/users?per_page=200&include_disabled=true'], ['GET', '/api/produto-cadastros/listas'], ['GET', '/api/centros-custo']])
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
    // M-952 (15/12/2026): sem E-mail, sem Bling e sem o botão Editar. M-1016 (17/12/2026): + Centro de custo.
    assert.deepEqual(t.titulos(), ['', 'Nome', 'Grupos', 'Tags de envio', 'Centro de custo', 'UpSeller', 'AdsPower', 'Threema', 'Status', 'Último login'])
    assert.equal(t.$('[data-campo="busca"]').placeholder, 'buscar nome, grupo…')
    assert.doesNotMatch(t.el.innerHTML, /exemplo\.test|E-mail|Bling|Editar/i, 'nem o e-mail de ninguém na página')
    assert.doesNotMatch(JSON.stringify(ajuda.at(-1)), /e-mail|bling|editar|Usuários grupos|estoque, marketing/i)
    assert.match(t.$('table').className, /^tabela-padrao /)
    assert.match(t.$('thead').className, /sticky top-0/)
    const linhas = t.corpo()
    assert.deepEqual(linhas.map((l) => celula(l, 1)), ['Admin de sempre', 'israel', 'londres', 'novata', 'paris'], 'A–Z pelo nome')
    assert.deepEqual(linhas.map((l) => celula(l, 2)), ['Administrador', '—', '—', '—', 'Estoque'])
    assert.deepEqual(linhas.map((l) => celula(l, 3)), ['Todas as tags', '—', '—', '—', '.ci, .sp'])
    // Sem a lista dos centros (o dublê não a tem aqui) e ninguém com centro marcado: todos veem todos.
    assert.deepEqual(linhas.map((l) => celula(l, 4)), Array(5).fill('Todos os centros'))
    assert.equal(celula(linhas[3], 8), 'Pendente Aprovar', 'o Aprovar ao lado do Status de quem está pendente')
    // O Status e o Threema são só texto: sem cor, sem moldura e sem lápis.
    assert.equal(t.$('tr[data-usuario="paris"] [data-celula="status"]').innerHTML.replace(/<!--.*?-->/g, '').trim(), 'Ativo')
    assert.equal(t.$('tr[data-usuario="londres"] [data-celula="threema"]').innerHTML.replace(/<!--.*?-->/g, '').trim(), 'TSTL0001')
    assert.equal(t.contador(), '5 usuários · 0 selecionados')
    // O cabeçalho arrasta (a peça comum) e o Layout tem as 9 colunas, com "Filtrar" só nas 4 de poucos valores.
    assert.equal(t.$$('thead th[data-ordem-th]').length, 9)
    const itens = t.$$('[data-menu-layout] [data-ordem-item]')
    assert.equal(itens.length, 9)
    assert.deepEqual(itens.filter((i) => [...i.querySelectorAll('button')].some((b) => t.texto(b) === 'Filtrar')).map((i) => t.texto(i).replace(/\s*Filtrar$/, '')),
      ['Grupos', 'Tags de envio', 'Centro de custo', 'Status'])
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
    assert.equal(celula(t.corpo()[3], 8), 'Ativo')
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
    // A lixeira APAGA (M-976): o título, a frase, o aviso, a prévia ("pode excluir") e a rota de lote.
    await t.clicar('[data-acao="excluir-selecionados"]')
    const janela = document.querySelector('[data-janela="selecao-lote"]')
    assert.match(t.texto(janela), /^Excluir selecionados/)
    assert.match(t.texto(janela), /Excluir de vez o usuário marcado\?/)
    assert.equal(t.texto(janela.querySelector('[data-aviso="excluir"]')),
      'Os usuários marcados são APAGADOS do DaVinci e não voltam. O que eles fizeram continua no Histórico, com o nome. Quem ainda responde por tarefa, garantia, Imobilizado ou cadastro em nome dele não sai: o motivo aparece aqui.')
    assert.match(t.texto(janela), /israel — pode excluir/)
    assert.deepEqual(t.calls.filter(([, u]) => u === '/api/users/excluir-varios/previa').length, 1)
    assert.equal(t.texto(janela.querySelector('[data-acao="confirmar-selecao"]')), 'Excluir')
    await t.clicar(janela.querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.calls.filter(([, u]) => u === '/api/users/excluir-varios').map(([, , corpo]) => corpo.ids), [['israel']])
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['Admin de sempre', 'londres', 'novata', 'paris'], 'sai da lista')
    assert.equal(banco.usuarios.find((u) => u.id === 'israel'), undefined, 'saiu do banco')

    // "+ Incluir": o Nome e a Senha, sem frase (só a dica da senha, M-978), sem E-mail e sem Bling.
    await t.clicar('[data-acao="incluir"]')
    const novo = () => t.$('[data-usuario-novo]')
    const campo = (c) => novo().querySelector(`[data-campo="${c}"]`)
    const criar = async () => { novo().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true })); await esperar() }
    const erroDe = (c) => t.texto(novo().querySelector(`[data-erro="${c}"]`))
    const postados = () => t.calls.filter(([m, u]) => m === 'POST' && u === '/api/users')
    assert.deepEqual([...novo().querySelectorAll('h2, h3, label, p, button')].map(t.texto).filter(Boolean),
      ['Novo usuário', 'Dados', 'Nome *', 'Tuta', 'UpSeller', 'AdsPower', 'Threema', 'Senha de acesso', 'Senha * Mínimo de 2 letras e 2 números (ex.: ab12).', 'Cancelar', 'Criar'])
    assert.ok([...novo().querySelectorAll('h3')].every((h) => /\buppercase\b/.test(h.className)), 'as seções em caixa alta')
    assert.match(novo().querySelector('[data-secao="dados"] .grid').className, /sm:grid-cols-3/, '3 por linha')
    // M-978: letras e números, com a dica embaixo; o teclado é o comum.
    assert.deepEqual(['inputmode', 'maxlength', 'placeholder', 'autocapitalize', 'autocorrect', 'spellcheck'].map((a) => campo('senha').getAttribute(a)),
      [null, '128', 'letras e números', 'none', 'off', 'false'], 'no celular, sem maiúscula automática nem corretor')
    assert.equal(t.texto(novo().querySelector('[data-dica="senha"]')), 'Mínimo de 2 letras e 2 números (ex.: ab12).')
    // Faltando: o erro embaixo do campo certo (no lugar da dica), e nada vai.
    await criar()
    assert.deepEqual([erroDe('nome'), erroDe('senha')], ['Preencha o nome.', 'A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).'])
    assert.equal(novo().querySelector('[data-dica="senha"]'), null)
    assert.ok(campo('nome').closest('label').contains(novo().querySelector('[data-erro="nome"]')) && campo('senha').closest('label').contains(novo().querySelector('[data-erro="senha"]')))
    // Nada é tirado do que se digita, nem o espaço: a regra recusa, sem perguntar ao servidor.
    for (const fraca of ['1234', 'abcd', 'a123', 'ab1', 'ab 12', ' ab12']) {
      await t.digitar(campo('senha'), fraca)
      assert.equal(campo('senha').value, fraca)
      const antes = postados().length
      await t.digitar(campo('nome'), 'tokyo')
      await criar()
      assert.deepEqual([erroDe('senha'), postados().length], ['A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).', antes], fraca)
    }
    await t.digitar(campo('senha'), 'abc123')
    await t.digitar(campo('nome'), ' Londres ')
    await criar()
    assert.deepEqual([erroDe('nome'), erroDe('senha')], ['Já existe um usuário com este nome.', ''], 'do servidor, no campo do nome')
    // O israel foi excluído (M-976): o nome ficou livre (o servidor só reclama da senha).
    await t.digitar(campo('nome'), 'israel')
    await criar()
    assert.deepEqual([erroDe('nome'), erroDe('senha')], ['', 'Senha fácil demais. Escolha outra.'])
    await t.digitar(campo('nome'), 'tokyo')
    await criar()
    assert.deepEqual([erroDe('nome'), erroDe('senha')], ['', 'Senha fácil demais. Escolha outra.'])
    // O de outro campo, no rodapé.
    await t.digitar(campo('senha'), 'to7305')
    await t.digitar(campo('threema'), 'CURTO')
    await criar()
    assert.match(erroDe('geral'), /^O ID do Threema tem 8 letras/)
    // Certo: só o que foi preenchido (nada de e-mail nem de Bling); a janela da pessoa nova abre.
    await t.digitar(campo('threema'), '')
    await t.digitar(campo('upseller'), 'tokyo-up')
    const antes = postados().length
    await criar()
    assert.deepEqual(postados().slice(antes), [['POST', '/api/users', { name: 'tokyo', password: 'to7305', upseller: 'tokyo-up' }]])
    assert.equal(novo(), null)
    assert.equal(t.texto(t.$('[data-usuario-editar] [data-usuario-titulo]')), 'tokyo')
    assert.equal(t.texto(t.$('[data-caixas="grupos"]')), '—', 'sem grupo: para marcar agora')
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
    assert.equal(excel[0], '"Nome","Grupos","Tags de envio","Centro de custo","UpSeller","AdsPower","Threema","Status","Último login"')
    assert.equal(excel[1], '"Admin de sempre","Administrador","Todas as tags","Todos os centros","—","—","—","Ativo","—"')
    assert.doesNotMatch(excel.join('\n'), /@/, 'sem e-mail no Excel')
    t.desmontar()
  }

  // ═══════════════════════════════════════════════ (c3) M-976: o Inativo e quem não sai
  {
    armazem.clear()
    const banco = BANCO()
    // Um desabilitado de antes (a lista o traz agora) e quem responde por tarefas (o servidor segura).
    Object.assign(banco.usuarios.find((u) => u.id === 'israel'), { disabled_at: '2026-12-08T12:00:00Z', status: 'suspended' })
    banco.segura = { paris: 'Responde por 3 tarefas.' }
    const t = await montar('pages/cadastro-usuarios.vue', banco)
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['Admin de sempre', 'israel', 'londres', 'novata', 'paris'])
    const status = t.$('tr[data-usuario="israel"] [data-celula="status"]')
    assert.equal(t.texto(status), 'Inativo')
    assert.ok(status.hasAttribute('data-inativo'))
    assert.match(status.className, /\btext-muted-foreground\b/, 'em cinza')
    assert.doesNotMatch(t.$('tr[data-usuario="paris"] [data-celula="status"]').className, /text-muted-foreground/)
    assert.equal(t.$('tr[data-usuario="paris"] [data-celula="status"]').hasAttribute('data-inativo'), false)
    // O Filtrar do Status tem o Inativo.
    const filtro = t.$$('[data-menu-layout] [data-ordem-item]').find((i) => /^Status/.test(t.texto(i)))
    await t.clicar([...filtro.querySelectorAll('button')].find((b) => t.texto(b) === 'Filtrar'))
    assert.match(t.texto(t.el), /Inativo/)
    // A janela: dois marcados, a frase no plural e, ao lado de cada nome, "pode excluir" ou o motivo.
    for (const id of ['israel', 'paris']) await t.clicar(`tr[data-usuario="${id}"] input[data-selecionar]`)
    await t.clicar('[data-acao="excluir-selecionados"]')
    const janela = document.querySelector('[data-janela="selecao-lote"]')
    assert.match(t.texto(janela), /Excluir de vez os 2 usuários marcados\?/)
    assert.match(t.texto(janela), /israel — pode excluir/)
    assert.match(t.texto(janela), /paris — Responde por 3 tarefas\./)
    assert.deepEqual(t.calls.filter(([, u]) => u === '/api/users/excluir-varios/previa').length, 1)
    await t.clicar(janela.querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.calls.filter(([, u]) => u === '/api/users/excluir-varios').map(([, , corpo]) => corpo.ids), [['israel', 'paris']])
    assert.deepEqual(banco.usuarios.map((u) => u.id), ['admin', 'londres', 'paris', 'novata'], 'só o inativo saiu')
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['Admin de sempre', 'londres', 'novata', 'paris'])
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
      // As caixinhas da janela da pessoa são as mesmas do cadastro (M-965).
      await t.clicar('tr[data-usuario="londres"] [data-celula="nome"]')
      const caixinhas = t.$$('[data-caixas-menu="tags"] [data-opcao]').map(t.texto)
      t.desmontar()
      return [celulas, titulos, caixinhas]
    }
    const [comSeis, titulos] = await tags(['.cd', '.ci', '.dv', '.pi', '.ra', '.sp'])
    // M-1016: a coluna nova nasce à vista, logo depois das Tags, também com a ordem arrastada de antes.
    assert.deepEqual(titulos, ['', 'Status', 'Nome', 'Grupos', 'Tags de envio', 'Centro de custo', 'UpSeller', 'Threema', 'Último login'])
    assert.deepEqual([comSeis.admin, comSeis.israel, comSeis.londres], ['Todas as tags', 'Todas as tags', '—'])
    // Entrou a .mg no cadastro: com as 6 de antes já não são todas.
    const [comSete, , seteCaixinhas] = await tags(['.cd', '.ci', '.dv', '.mg', '.pi', '.ra', '.sp'])
    assert.deepEqual([comSete.admin, comSete.israel, comSete.paris], ['Todas as tags', '.cd, .ci, .dv, .pi, .ra, .sp', 'Todas as tags'])
    assert.deepEqual(seteCaixinhas, ['.cd', '.ci', '.dv', '.mg', '.pi', '.ra', '.sp'])
    // Sem resposta do cadastro, valem as seis e a lista abre igual.
    const [semResposta] = await tags(null)
    assert.deepEqual([semResposta.admin, semResposta.israel, semResposta.londres], ['Todas as tags', 'Todas as tags', '—'])
    armazem.clear()
  }

  // ═══════════════════════════════════════════════ (c4) M-1016: a coluna Centro de custo
  // 17/12/2026 (Eduardo): logo depois das Tags de envio, só para ver; os nomes de Cadastros › Centro de custo em A–Z.
  {
    armazem.clear()
    const CENTROS = [{ id: 'c-cel', nome: 'Celular' }, { id: 'c-ele', nome: 'Eletro' }, { id: 'c-mal', nome: 'Mala' }]
    const comCentros = (centros) => {
      const banco = BANCO()
      banco.centros = centros
      const dela = { admin: null, israel: null, londres: ['c-mal', 'c-cel', 'c-ele'], paris: ['c-mal', 'c-ele', 'c-saiu'], novata: [] }
      for (const u of banco.usuarios) u.centros_custo = dela[u.id]
      banco.usuarios.push(pessoa('cairo', { name: 'cairo', centros_custo: ['c-cel'] }))
      return banco
    }
    const centroDe = (t) => Object.fromEntries(t.$$('tbody tr').map((tr) => [tr.dataset.usuario, t.texto(tr.querySelector('[data-celula="centro_custo"]'))]))
    const banco = comCentros(CENTROS)
    const t = await montar('pages/cadastro-usuarios.vue', banco)
    assert.ok(t.calls.some(([m, u]) => m === 'GET' && u === '/api/centros-custo'))
    const titulos = t.titulos()
    assert.equal(titulos.indexOf('Centro de custo'), titulos.indexOf('Tags de envio') + 1, 'logo depois das Tags de envio')
    // Administrador e NULL: todos; todos os do cadastro marcados: todos; alguns: os nomes em A–Z (o id que saiu do
    // cadastro não aparece); nenhum: "—".
    assert.deepEqual(centroDe(t), { admin: 'Todos os centros', cairo: 'Celular', israel: 'Todos os centros', londres: 'Todos os centros', novata: '—', paris: 'Eletro, Mala' })
    // Só para ver: sem cor de fundo, sem botão.
    const celulaParis = t.$('tr[data-usuario="paris"] [data-celula="centro_custo"]')
    assert.doesNotMatch(celulaParis.className, /\bbg-/)
    assert.equal(celulaParis.querySelector('button, input, select'), null)
    // A busca acha pelo nome do centro.
    await t.digitar(t.$('[data-campo="busca"]'), 'mala')
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['paris'])
    await t.digitar(t.$('[data-campo="busca"]'), '')
    // O Filtrar: uma opção por centro, mais "Todos os centros" e o em branco; a linha passa se ALGUM centro está marcado.
    const item = () => t.$$('[data-menu-layout] [data-ordem-item]').find((i) => /^Centro de custo/.test(t.texto(i)))
    await t.clicar([...item().querySelectorAll('button')].find((b) => t.texto(b) === 'Filtrar'))
    const quadro = () => t.$('[data-quadro="centro_custo"]')
    assert.deepEqual([...quadro().querySelectorAll('label')].map((l) => t.texto(l)), ['Celular', 'Eletro', 'Mala', 'Todos os centros', '(em branco)'])
    await t.clicar([...quadro().querySelectorAll('button')].find((b) => t.texto(b) === 'Limpar'))
    const opcao = (nome) => [...quadro().querySelectorAll('label')].find((l) => t.texto(l) === nome).querySelector('input')
    await t.clicar(opcao('Mala'))
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['paris'])
    await t.clicar(opcao('Celular'))
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['cairo', 'paris'])
    await t.clicar(opcao('Todos os centros'))
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['Admin de sempre', 'cairo', 'israel', 'londres', 'paris'])
    await t.clicar([...quadro().querySelectorAll('button')].find((b) => t.texto(b) === 'Marcar todas'))
    assert.equal(t.corpo().length, 6)
    // O Layout esconde e mostra a coluna, como as outras.
    await t.clicar(item().querySelector('input[type="checkbox"]'))
    assert.ok(!t.titulos().includes('Centro de custo'))
    assert.equal(armazem.get('cadastroUsuarios.colunasOcultas'), 'centro_custo')
    await t.clicar(item().querySelector('input[type="checkbox"]'))
    assert.ok(t.titulos().includes('Centro de custo'))
    // O Excel leva a coluna, no mesmo lugar e com o mesmo texto.
    await t.clicar('[data-acao="excel"]')
    const excel = (await t.blobs.at(-1).text()).replace(/^﻿/, '').split('\n')
    assert.equal(excel[0], '"Nome","Grupos","Tags de envio","Centro de custo","UpSeller","AdsPower","Threema","Status","Último login"')
    const doExcel = Object.fromEntries(excel.slice(1).map((l) => l.split('","')).map((c) => [c[0].replace(/^"/, ''), c[3]]))
    assert.deepEqual(doExcel, { 'Admin de sempre': 'Todos os centros', cairo: 'Celular', israel: 'Todos os centros', londres: 'Todos os centros', novata: '—', paris: 'Eletro, Mala' })
    // A ajuda da tela diz o que é a coluna e que ela filtra.
    const itensDaAjuda = ajuda.at(-1).conteudo.flatMap((s) => s.itens)
    assert.ok(itensDaAjuda.some((i) => i.termo === 'Centro de custo' && i.texto === 'os produtos que a pessoa enxerga (Cadastros › Centro de custo). Troca na janela da pessoa.'))
    assert.match(itensDaAjuda.find((i) => i.termo === 'Layout').texto, /filtra por Grupos, Tags, Centro de custo e Status/)
    t.desmontar()
    // Centro novo no cadastro: quem tinha os três de antes deixa de ter todos.
    const t2 = await montar('pages/cadastro-usuarios.vue', comCentros([...CENTROS, { id: 'c-nov', nome: 'Acessórios' }]))
    assert.deepEqual(centroDe(t2), { admin: 'Todos os centros', cairo: 'Celular', israel: 'Todos os centros', londres: 'Celular, Eletro, Mala', novata: '—', paris: 'Eletro, Mala' })
    t2.desmontar()
    // Sem a lista do cadastro (a leitura falhou): "Todos os centros" de quem vê todos (administrador e NULL); quem tem
    // lista fica com "—" (não dá para dar nome aos id).
    const t3 = await montar('pages/cadastro-usuarios.vue', comCentros(null))
    assert.deepEqual(centroDe(t3), { admin: 'Todos os centros', cairo: '—', israel: 'Todos os centros', londres: '—', novata: '—', paris: '—' })
    t3.desmontar()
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
    // As seções e os campos, na ordem, sem frase nenhuma, sem E-mail, sem Bling e sem as lojas no atendimento.
    // M-983 (16/12/2026): a seção Produtos (os centros de custo), entre Contas e Estoque.
    assert.deepEqual([...j().querySelectorAll('h3')].map(t.texto), ['Grupos', 'Dados', 'Contas', 'Produtos', 'Estoque', 'Marketing', 'Senha de acesso'])
    assert.deepEqual([...j().querySelectorAll('[data-secao="dados"] label')].map((l) => l.firstChild.textContent.trim()),
      ['Nome *', 'Status', 'Tuta', 'UpSeller', 'AdsPower', 'Threema'])
    assert.deepEqual([...j().querySelectorAll('p')].map((p) => p.dataset.dica), ['senha'], 'só a dica da senha (M-978)')
    assert.doesNotMatch(j().innerHTML, /@exemplo|e-mail|bling|atendimento/i)
    const valor = (chave) => t.texto(j().querySelector(`[data-caixas="${chave}"]`))
    const caixa = (chave, v) => j().querySelector(`[data-caixas-menu="${chave}"] [data-opcao="${v}"] input`)
    assert.deepEqual(['grupos', 'equipes', 'tags', 'marketing'].map(valor), ['—', '—', '—', '—'])
    assert.deepEqual([...j().querySelectorAll('[data-caixas-menu="grupos"] [data-opcao]')].map((l) => t.texto(l)), ['Estoque', 'Vendas'], 'A–Z')
    // Marcar Vendas: mostra só o escolhido; nada vai ao servidor até o Salvar.
    const n = t.calls.length
    await t.clicar(caixa('grupos', 2))
    assert.equal(valor('grupos'), 'Vendas')
    assert.equal(t.calls.length, n)
    // Salvar e desistir na confirmação de quem perde tela: nada vai.
    const salvar = async () => { j().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true })); await esperar() }
    let n0 = confirmacoes.length
    responderConfirm = false
    await salvar()
    assert.equal(confirmacoes.length - n0, 1)
    assert.equal(confirmacoes.at(-1), 'londres deixa de ter: Devoluções (ver).\n\nSalvar assim mesmo?')
    assert.deepEqual(t.calls.at(-1), ['PUT', '/api/users/londres/grupos', { grupo_ids: [2] }, 'so_conferir'])
    assert.ok(!t.calls.some(([m, , , modo]) => (m === 'PATCH' || m === 'PUT') && modo !== 'so_conferir'), 'desistiu: nada gravado')
    assert.ok(j(), 'a janela continua aberta')
    // Confirmar: grava a pessoa e, depois, os grupos; a janela fecha e a lista mostra o grupo.
    responderConfirm = true
    await salvar()
    const gravou = t.calls.filter(([m, , , modo]) => (m === 'PATCH' || m === 'PUT') && modo !== 'so_conferir')
    assert.deepEqual(gravou.map(([m, u]) => [m, u]), [['PATCH', '/api/users/londres'], ['PUT', '/api/users/londres/grupos']])
    assert.deepEqual(gravou[0][2], {
      name: 'londres', tuta: null, upseller: null, adspower: null, threema: 'TSTL0001',
      status: 'active', stock_tags: [], marketing_teams: [],
    }, 'as equipes das contas só vão se alguém mexeu; o e-mail e o Bling nunca (o servidor guarda)')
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

    // De novo na pessoa: somar Estoque só ganha, sem pergunta.
    await t.clicar('tr[data-usuario="londres"] [data-celula="nome"]')
    assert.equal(valor('grupos'), 'Vendas')
    await t.clicar(caixa('grupos', 1))
    assert.equal(valor('grupos'), 'Estoque, Vendas', 'A–Z, não na ordem do clique')
    n0 = confirmacoes.length
    await salvar()
    assert.equal(confirmacoes.length, n0, 'só ganha: sem pergunta')
    assert.deepEqual(t.calls.filter(([m, , , modo]) => m === 'PUT' && modo !== 'so_conferir').at(-1)[2], { grupo_ids: [2, 1] })
    assert.equal(celula(t.corpo().find((l) => celula(l, 1) === 'londres'), 2), 'Estoque, Vendas')

    // Sem mexer nos grupos, o Salvar não toca neles (só a pessoa).
    await t.clicar('tr[data-usuario="paris"] [data-celula="nome"]')
    const antes = t.calls.length
    assert.equal(valor('tags'), '.ci, .sp')
    await t.digitar(j().querySelector('[data-campo="nome"]'), 'paris sa')
    await salvar()
    assert.deepEqual(t.calls.slice(antes).filter(([m]) => m !== 'GET').map(([m, u]) => [m, u]), [['PATCH', '/api/users/paris']])
    assert.equal(banco.usuarios.find((u) => u.id === 'paris').name, 'paris sa')
    assert.deepEqual(banco.usuarios.find((u) => u.id === 'paris').stock_tags, ['sp', 'ci'], 'as tags voltam como estavam')

    // Administrador: abre e vê tudo, com os quatro campos travados.
    await t.clicar('tr[data-usuario="admin"] [data-celula="nome"]')
    assert.deepEqual(['grupos', 'equipes', 'tags', 'marketing'].map(valor), ['Administrador', 'Todas as equipes', 'Todas as tags', 'Todas as equipes'])
    assert.ok([...j().querySelectorAll('[data-caixas]')].every((b) => b.disabled))
    assert.equal(j().querySelector('[data-campo="equipe"], [data-campo="duoke"]'), null, 'M-977')
    t.desmontar()
  }

  // ═══════════════════════════════════════════════ (d2) as equipes das contas: a lista do cadastro (M-923, M-965)
  // M-977 (16/12/2026): a Equipe única da pessoa saiu da janela e do banco; ficam as das contas.
  {
    const abrir = async (id, mudar = () => {}) => {
      armazem.clear()
      const banco = BANCO()
      mudar(banco)
      const t = await montar('pages/cadastro-usuarios.vue', banco, { editar: id })
      const j = () => t.$('[data-usuario-editar]')
      const caixa = (code) => j().querySelector(`[data-caixas-menu="equipes"] [data-opcao="${code}"] input`)
      return {
        t, j, banco, caixa,
        // As caixinhas das equipes das contas: "[x] 101 Equipe 1", e o que o campo mostra fechado.
        caixas: () => [...j().querySelectorAll('[data-caixas-menu="equipes"] [data-opcao]')].map((l) => `${l.querySelector('input').checked ? '[x]' : '[ ]'} ${l.dataset.opcao} ${t.texto(l)}`),
        contas: () => t.texto(j().querySelector('[data-caixas="equipes"]')),
        salvar: async () => { j().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true })); await esperar() },
        patch: () => t.calls.filter(([m]) => m === 'PATCH').at(-1)?.[2],
      }
    }
    const norte = { id: 104, numero: 4, nome: 'Vendas Norte' }
    let p = await abrir('londres')
    assert.equal(p.j().querySelector('[data-campo="equipe"]'), null, 'sem a Equipe única')
    await p.salvar()
    assert.ok(!('commercial_team' in p.patch()) && !('duoke' in p.patch()))
    p.t.desmontar()
    // Excluída com a janela aberta: a frase da tela, não a do servidor, e a janela continua.
    p = await abrir('londres', (b) => b.equipes.push(norte))
    await p.t.clicar(p.caixa(104))
    p.banco.equipes.pop()
    await p.salvar()
    assert.equal(p.t.texto(p.j().querySelector('[role="alert"]')), 'Essa equipe não existe mais em Cadastros › Venda › Equipe.')
    p.t.desmontar()

    // ── M-965: as equipes das contas que a pessoa vê, uma caixinha por equipe do cadastro
    const mundo = (b) => {
      b.equipes.unshift(norte)
      b.usuarios[1].sales_teams = [201, 101] // londres
      b.usuarios[3].sales_teams = [101, 102, 103, 104, 10001] // paris: todas, e um código que não é de equipe
    }
    const DAS_EQUIPES = ['101 Equipe 1', '102 Equipe 2', '103 Equipe 3', '104 Vendas Norte']
    p = await abrir('israel', mundo)
    assert.deepEqual([p.caixas(), p.contas()], [DAS_EQUIPES.map((l) => `[ ] ${l}`), '—'], 'em A–Z; nenhuma marcada é "—"')
    assert.ok(!p.t.calls.some(([, u]) => u.startsWith('/api/pricing/store-info')), 'a lista das contas de cada equipe saiu')
    // Sem mexer, não vai; marcar manda exatamente as marcadas, em ordem.
    await p.salvar()
    assert.ok(!('sales_teams' in p.patch()))
    p.t.desmontar()
    p = await abrir('israel', mundo)
    await p.t.clicar(p.caixa(104))
    await p.t.clicar(p.caixa(103))
    assert.equal(p.contas(), 'Equipe 3, Vendas Norte')
    await p.salvar()
    assert.deepEqual(p.patch().sales_teams, [103, 104])
    p.t.desmontar()
    // Todas = os códigos de todas, e não a lista vazia (que é outra coisa).
    p = await abrir('israel', mundo)
    await p.t.clicar(p.j().querySelector('[data-caixas-menu="equipes"] [data-acao="marcar-todas"]'))
    assert.equal(p.contas(), 'Todas as equipes')
    await p.salvar()
    assert.deepEqual(p.patch().sales_teams, [101, 102, 103, 104])
    p.t.desmontar()
    // O código que não é de equipe não aparece e continua com a pessoa, mesmo com tudo desmarcado.
    p = await abrir('londres', mundo)
    assert.deepEqual([p.caixas(), p.contas()], [[`[x] ${DAS_EQUIPES[0]}`, ...DAS_EQUIPES.slice(1).map((l) => `[ ] ${l}`)], 'Equipe 1'])
    await p.t.clicar(p.caixa(102))
    await p.salvar()
    assert.deepEqual(p.patch().sales_teams, [101, 102, 201])
    p.t.desmontar()
    p = await abrir('paris', mundo)
    assert.equal(p.contas(), 'Todas as equipes')
    await p.t.clicar(p.j().querySelector('[data-caixas-menu="equipes"] [data-acao="limpar"]'))
    assert.equal(p.contas(), '—')
    await p.salvar()
    assert.deepEqual(p.patch().sales_teams, [10001])
    p.t.desmontar()
    // Marcar e desmarcar volta ao que era: não vai.
    p = await abrir('londres', mundo)
    await p.t.clicar(p.caixa(102))
    await p.t.clicar(p.caixa(102))
    await p.salvar()
    assert.ok(!('sales_teams' in p.patch()))
    p.t.desmontar()
    // A lista das equipes demora: a pessoa já abre, com as três de reserva; a nova entra quando chega.
    let soltar
    p = await abrir('israel', (b) => { mundo(b); b.esperaEquipes = new Promise((r) => { soltar = r }) })
    assert.equal(p.t.texto(p.j().querySelector('[data-usuario-titulo]')), 'israel')
    assert.equal(p.caixas().length, 3)
    soltar()
    await esperar()
    assert.equal(p.caixas().length, 4)
    p.t.desmontar()
    // A lista não veio: valem as três, e a 4ª de quem a tem continua com a pessoa.
    p = await abrir('israel', (b) => { mundo(b); b.equipes = null; b.usuarios[2].sales_teams = [104] })
    assert.deepEqual(p.caixas(), DAS_EQUIPES.slice(0, 3).map((l) => `[ ] ${l}`))
    await p.t.clicar(p.caixa(101))
    await p.salvar()
    assert.deepEqual(p.patch().sales_teams, [101, 104])
    p.t.desmontar()

    // ── M-945: administrador com contas marcadas (como estava no cadastro): tudo desligado; o Salvar
    // não manda as das contas.
    p = await abrir('admin', (b) => { mundo(b); Object.assign(b.usuarios[0], { sales_teams: [101, 104] }) })
    assert.equal(p.contas(), 'Todas as equipes')
    await p.salvar()
    assert.ok(!('sales_teams' in p.patch()), 'as de administrador nunca vão')
    assert.equal(p.j(), null, 'o servidor aceitou')
    p.t.desmontar()
  }

  // ═══════════════════════════════════════════════ (e1) a árvore (M-964): as linhas são as das telas de verdade
  const LINHAS = G.todasAsLinhas()
  const daLinha = (id) => LINHAS.find((l) => l.id === id)
  const filhas = (id) => daLinha(id).dentro.map((l) => l.nome)
  {
    // As seções e as abas na ordem do menu pedido pelo dono (M-960); da Retirar, só a Mudanças (18/12/2026).
    assert.deepEqual(G.ARVORE.map((s) => [s.secao, s.abas.map((a) => a.nome)]), [
      ['Operação', ['Estoque', 'Marketing', 'Vendas', 'Pedidos', 'Atendimento', 'Chamados']],
      ['Financeiro', ['Valuation', 'Contas', 'Conciliação', 'Celulares']],
      ['Suprimentos', ['Compras']],
      ['Cadastro', ['Cadastros', 'Faturador']],
      ['Ouvidoria', ['Jurídico', 'Denúncia']],
      ['Retirar', ['Mudanças']],
    ])
    // 18/12/2026 (Eduardo: "em mudanças libere para o usuario harry conseguir ver tbm"): a Mudanças só com o Ver, o
    // aviso cinza e o "—" no Editar e no Excluir.
    assert.deepEqual([daLinha('Mudanças').chave, !!daLinha('Mudanças').soVer, !!daLinha('Mudanças').soAdmin], ['sistema_mudancas', true, false])
    assert.deepEqual(G.ACOES.map((a) => G.caixinhasDe(daLinha('Mudanças'), a).length), [1, 0, 0])
    assert.equal(G.notaDa({}, daLinha('Mudanças')), 'só ver; aprovar é dos aprovadores')
    assert.deepEqual(G.aoMarcar({}, daLinha('Mudanças'), 'view', true), { sistema_mudancas: P(true) })
    assert.equal(new Set(LINHAS.map((l) => l.id)).size, LINHAS.length, 'o caminho de cada linha é único')
    // Em toda fileira: o Gerente na frente (só do administrador) e o resto em A–Z.
    for (const l of LINHAS.filter((x) => x.dentro)) {
      const nomes = l.dentro.map((d) => d.nome)
      const resto = nomes.filter((n) => n !== 'Gerente')
      assert.deepEqual(nomes, [...(nomes.includes('Gerente') ? ['Gerente'] : []), ...resto.sort((x, y) => x.localeCompare(y, 'pt-BR'))], l.id)
    }
    assert.ok(LINHAS.filter((l) => l.nome === 'Gerente').every((l) => l.soAdmin))
    assert.ok(LINHAS.filter((l) => l.soAdmin).every((l) => !l.chave), 'a do administrador não tem chave para marcar')
    // Só do administrador: as do pedido.
    assert.deepEqual(LINHAS.filter((l) => l.soAdmin && l.nome !== 'Gerente').map((l) => l.id).sort(), [
      'Atendimento › E-mail', 'Atendimento › Mensagens', 'Cadastros › Cadastros › Financeiro', 'Cadastros › Threema', 'Cadastros › Usuários',
      'Cadastros › Usuários › Grupos', 'Cadastros › Usuários › Tarefas', 'Cadastros › Usuários › Usuários',
      'Estoque › Conferência', 'Pedidos › Reembolsos', 'Valuation',
    ])
    // M-974/M-975 (Prévia 172, 16/12/2026): Contas › Pagar e Receber com as três caixinhas; Celulares só com o Ver.
    assert.deepEqual(['Contas › Pagar', 'Contas › Receber', 'Celulares'].map((id) => [daLinha(id).chave, !!daLinha(id).soVer, !!daLinha(id).soAdmin]), [
      ['financeiro_pagar', false, false], ['financeiro_receber', false, false], ['celulares', true, false],
    ])

    // Os nomes das subabas, lidos das telas: mudou lá e não aqui, o teste acusa.
    const entre = (rel, de, ate) => { const f = ler(rel); const i = f.indexOf(de); assert.ok(i >= 0, `${rel}: ${de}`); return f.slice(i, f.indexOf(ate, i)) }
    const todos = (texto, re) => [...texto.matchAll(re)].map((m) => m[1])
    const iguais = (id, nomes) => assert.deepEqual([...filhas(id)].sort(), [...new Set(nomes)].sort(), id)
    const ERP = '../api/app/erp_local/static'
    iguais('Estoque', ['Gerente', ...todos(entre(`${ERP}/listings-tab.js`, 'const productViews=', '.sort('), /,'([^']+)'\]/g)])
    iguais('Pedidos', todos(entre(`${ERP}/pedidos2.js`, 'const PV_SUBABAS=', ';'), /,'([^']+)'\]/g))
    // 16/12/2026: os blocos das colunas de Pedidos são os do menu Layout da tela (PV_GRUPOS e pvColumns), na mesma ordem.
    {
      const pv = entre(`${ERP}/pedidos2.js`, 'const PV_GRUPOS=', '].map(([key,')
      const nomes = Object.fromEntries([...pv.slice(0, pv.indexOf('.map(')).matchAll(/\['(\w+)','([^']+)'\]/g)].map((m) => [m[1], m[2]]))
      const doLayout = [...pv.matchAll(/\['(\w+)','([^']+)',\d+,'[^']*','(\w+)'\]/g)].map((m) => [m[1], m[2], nomes[m[3]]])
      const servidor = entre('../api/app/services/acesso_colunas.py', '_PEDIDOS = Tabela(', 'TABELAS:')
      const tab = { chave: 'pedidos', colunas: [...servidor.matchAll(/Coluna\("(\w+)", "([^"]+)"/g)].map((m) => ({ chave: m[1], rotulo: m[2], servidor: false })) }
      // 16/12/2026: + Localização, Monitorar e Nota; depois, + Categoria de venda, Produtos condições e Centro de custo.
      assert.equal(tab.colunas.length, 30)
      const blocos = G.blocosDaTabela(tab)
      assert.deepEqual(blocos.map((b) => b.nome), Object.values(nomes))
      // E a Logística dos grupos tem Localização e Monitorar; o Envio, a Nota (Eduardo: "precisa ter todos").
      assert.deepEqual(blocos[2].colunas.map((c) => c.chave), ['status', 'localizacao', 'previsao_entrega', 'logistica'])
      assert.equal(blocos[3].colunas.at(-1).chave, 'nota')
      // E o Estoque, as três do cadastro do DaVinci (Eduardo: "precisa ter todos corretamente").
      assert.deepEqual(blocos[1].colunas.map((c) => c.chave), ['produtos', 'sku', 'qtd', 'produtos_categoria', 'categoria_venda', 'produtos_condicoes', 'centro_custo'])
      for (const b of blocos) assert.deepEqual(b.colunas.map((c) => c.chave), doLayout.filter((c) => c[2] === b.nome && tab.colunas.some((x) => x.chave === c[0])).map((c) => c[0]), b.nome)
      assert.deepEqual(G.blocosDaTabela({ chave: 'pedidos', colunas: [{ chave: 'nova', rotulo: 'Nova' }] }).map((b) => b.nome), ['Outras'], 'coluna sem bloco não some')
      assert.deepEqual(G.blocosDaTabela({ chave: 'contas', colunas: tab.colunas }).map((b) => [b.nome, b.colunas.length]), [['', 30]])
      const nada = { ocultas: [], sem_layout: true }
      const semEnvio = G.comBloco(tab, nada, blocos[3], false)
      assert.deepEqual([semEnvio.ocultas, semEnvio.sem_layout], [blocos[3].colunas.map((c) => c.chave), true])
      assert.deepEqual(blocos.map((b) => G.marcaDoBloco(b, G.comColuna(tab, semEnvio, 'cep', false))), ['parte', 'sim', 'sim', 'nao', 'sim', 'sim'])
      assert.deepEqual(G.comBloco(tab, semEnvio, blocos[3], true).ocultas, [])
    }
    iguais('Vendas', ['Gerente', 'Faturamento', 'Celular, Eletro, Mala'])
    iguais('Vendas › Celular, Eletro, Mala', [...todos(entre('pages/pricing/[tab].vue', 'const TABS:', '\n]'), /label: '([^']+)'/g)])
    iguais('Atendimento', [...todos(entre('pages/atendimento.vue', 'const ABAS:', '\n]'), /label: '([^']+)'/g), 'Redes sociais', 'Sites', 'Zap'])
    iguais('Chamados', todos(entre('components/ChamadosPainel.vue', 'const ABAS_CHAMADOS', '\n])'), /rotulo: '([^']+)'/g))
    iguais('Conciliação', todos(entre('pages/conciliacao.vue', 'const VISOES', '\n]'), /label: '([^']+)'/g))
    iguais('Denúncia', todos(entre('pages/denuncia/index.vue', 'const ABAS', '\n])'), /label: '([^']+)'/g))
    iguais('Compras', ['Gerente', 'Lote', 'Celular, Eletro, Mala'])
    iguais('Compras › Celular, Eletro, Mala', [...todos(entre('pages/importacao.vue', 'function subtabLabel', '\n}'), /[?:] '([^']+)'/g)])
    const marketing = ler('pages/marketing.vue')
    for (const n of filhas('Marketing')) assert.match(marketing, new RegExp(`>\\s*${n}\\s*</button>`), `Marketing › ${n}`)
    const juridico = ler('pages/ouvidoria/juridico.vue')
    for (const n of filhas('Jurídico')) assert.match(juridico, new RegExp(`>\\s*${n}\\s*</button>`), `Jurídico › ${n}`)

    // 16/12/2026: as abas de dentro que abrem com a mesma caixinha ficam em cinza, ao lado. Mudou na tela, o teste acusa.
    const incluem = (id, nomes) => assert.deepEqual(daLinha(id).inclui.split(', '), nomes, id)
    incluem('Marketing › Roteiros', ['Roteiros', 'Personagens', 'Pedidos'])
    const roteiros = ler('components/MarketingRoteiros.vue')
    for (const chave of ['roteiros', 'personagens', 'pedidos']) assert.ok(roteiros.includes(`secao === '${chave}' && 'aba-ativa'`), chave)
    incluem('Vendas › Celular, Eletro, Mala › Ads', todos(entre('components/PrecosConferencia.vue', 'const SUB_ABAS', '\n]'), /rotulo: '([^']+)'/g))
    incluem('Conciliação › Margem', ['Pendentes (30d)', 'Buscar pedido'])
    for (const n of ['Pendentes (30d)', 'Buscar pedido']) assert.ok(ler('components/MargemPainel.vue').includes(n), n)
    incluem('Cadastros › Integrações › Integrações', ['Integrações', 'Automações'])
    assert.ok(ler('pages/integrations.vue').includes("tab === 'automacoes'"))
    // O Upload NF, a outra aba do Faturador, pede esta caixinha e também Estoque › Movimentação (Prévia 176, 17/12/2026).
    incluem('Faturador › Faturador', todos(entre('pages/nf-cadastros.vue', 'const TABS:', '\n]'), /label: '([^']+)'/g).filter((n) => n !== 'Upload NF'))

    // Cadastros, Contas e Faturador: os nomes e as chaves são os de lib/navGroups (o que a tela usa para mostrar a aba).
    const conferir = (id, abas) => {
      assert.deepEqual([...filhas(id)].sort(), abas.map((t) => t.label).sort(), id)
      for (const t of abas.filter((x) => !x.abas)) {
        const l = daLinha(`${id} › ${t.label}`)
        assert.deepEqual([l.chave, !!l.soAdmin], [t.resource, !!t.adminOnly], l.id)
      }
    }
    conferir('Contas', nav.TABS_CONTAS)
    conferir('Faturador', nav.TABS_NF)
    conferir('Cadastros', nav.TABS_CADASTROS)
    conferir('Cadastros › Contas', nav.TABS_CADASTROS_CONTAS)
    conferir('Cadastros › Integrações', nav.TABS_INTEGRACOES.filter((t) => t.soComChave !== 'historico')) // esse é da lista própria dele
    // M-1116 (19/12/2026): a aba com subabas (Financeiro › Contas) conta pelas subabas, com o caminho ("Contas › Grupo").
    const folhasDo = (grupo) => grupo.abas.flatMap((t) => (t.abas ? t.abas.map((d) => ({ ...d, label: `${t.label} › ${d.label}` })) : [t]))
    for (const grupo of nav.TABS_CADASTROS_GRUPO) for (const t of folhasDo(grupo)) {
      const l = daLinha(`Cadastros › Cadastros › ${grupo.label} › ${t.label}`) ?? daLinha(`Cadastros › Cadastros › ${grupo.label}`)
      if (t.resource) assert.equal(l.chave, t.resource, `${grupo.label} › ${t.label}`)
      else assert.ok(t.adminOnly || t.soComChave === 'atendimento', `${grupo.label} › ${t.label}: sem chave de grupo`)
    }
    // 16/12/2026: o texto cinza diz as abas da última fileira, as que o grupo abre (no Financeiro, que é só do administrador, todas).
    for (const grupo of nav.TABS_CADASTROS_GRUPO.filter((g) => g.label !== 'Marketing')) {
      const l = daLinha(`Cadastros › Cadastros › ${grupo.label}`)
      assert.deepEqual((l.inclui ?? '').split(', '), folhasDo(grupo).filter((t) => l.soAdmin || !t.adminOnly).map((t) => t.label), l.id)
    }

    // Toda chave tem linha ou está nesta lista, de propósito ("chaves de dentro … não aparecem e ficam como estão", e a
    // seção Retirar, que não entra). Chave nova no useCan cai aqui até alguém decidir onde ela aparece.
    const comLinha = new Set(LINHAS.map((l) => l.chave).filter(Boolean))
    assert.deepEqual(CAN.RESOURCES.filter((r) => !FORA.includes(r) && !comLinha.has(r)), [
      'anuncios', 'melhor_envio', 'melhor_envio_comprar', 'tabela_precos_contas', 'tabela_precos_produtos', 'tabela_precos_concorrencia',
      'tabela_precos_todas_contas', 'devolucoes_mover', 'devolucoes_resolver', 'reembolso', 'notas_fiscais', 'garantias_atendimento',
      'garantias_cpf', 'atendimento_email', 'atendimento_email_aba', 'segmentos', 'email_padroes', 'sync_logs', 'ouvidoria', 'usuarios',
      'permissoes', 'configuracoes',
    ])
    for (const chave of comLinha) assert.ok(CAN.RESOURCES.includes(chave), chave)
    for (const t of TABELAS) assert.equal(LINHAS.filter((l) => l.tabela === t.chave).length, 1, `as colunas de ${t.nome} têm uma linha`)
    assert.deepEqual(LINHAS.filter((l) => l.tabela).map((l) => l.id), ['Estoque › Movimentação', 'Estoque › Produtos', 'Pedidos › Pedidos', 'Cadastros › Contas'])

    // A conferência de quem muda fala a língua da árvore; a chave sem linha fica com o nome de sempre.
    const nomes = G.nomesPelaArvore(CAN.RESOURCE_LABELS)
    assert.equal(nomes.produtos, 'Estoque › Anúncios, Produto x Anúncio')
    assert.equal(nomes.denuncia, 'Jurídico › Processos e Denúncia › Anúncios e denúncias, Casos, Robô')
    assert.equal(nomes.cadastro, 'Cadastros › Contas › Celular, E-mail, Servidor')
    assert.equal(nomes.reembolso, CAN.RESOURCE_LABELS.reembolso)
    // M-1015: cada caixinha com o nome da linha dela.
    assert.equal(nomes.pedidos_manutencao, 'Pedidos › Manutenção')
    assert.equal(nomes.erp_pedidos, 'Pedidos › Pedidos')
  }

  // ═══════════════════════════════════════════════ (e2) as contas das caixinhas
  // As caixinhas dos grupos de produção, lidas sem gravar em 16/12/2026 (v = ver, e = editar, x = excluir).
  // M-1015 (17/12/2026): + pedidos_manutencao com o mesmo V/E/X do erp_pedidos, como a migração 0687 deixa.
  const CAIRO = 'alertas:vex atendimento_sites:ve cadastro:vex cadastro_produtos:vex chamados:vex controle_estoque:vex devolucoes:ve email_padroes:vex emissao_servico:vex empresa:vex erp_pedidos:vex financeiro_suprimentos:v imobilizado:vex integracoes:vex logistica:ve lojas_info:vex marcas:vex marketing_criativos:ve nf_faturador:vex nf_faturamento:vex pedidos_manutencao:vex redes_sociais:vex segmentos:vex sincronizacoes:vex sync_logs:vex'
  const PRODUCAO = {
    Estoque: 'controle_estoque:vex',
    Vendas: 'anuncios:ve cadastro_produtos:v chamados:ve controle_estoque:ve devolucoes:ve erp_pedidos:vex estoque_produtos:ve faturamento:v logistica:ve lojas_info:ve marketing_lives:ve pedidos_manutencao:vex produtos:ve reembolso:ve tabela_precos:ve tabela_precos_contas:v tabela_precos_produtos:ve tabela_precos_tarefas:v',
    'Estoque produtos': 'estoque_produtos:v',
    'Chamados e devoluções': 'chamados:ve devolucoes:vex',
    Churchill: 'cadastro_produtos:v chamados:vex controle_estoque:vex devolucoes:ve erp_pedidos:vex financeiro_suprimentos:v logistica:ve lojas_info:vex margem:ve pedidos_manutencao:vex tabela_precos:ve tabela_precos_tarefas:v',
    'Cairo SA': CAIRO,
  }
  const lerCaixinhas = (t) => Object.fromEntries(t.split(' ').map((x) => x.split(':')).map(([k, c]) => [k, P(c.includes('v'), c.includes('e'), c.includes('x'))]))
  // Como estão hoje e como ficam depois da virada do mesmo pacote (M-959): + o Ver da Caixa e das Métricas em todos.
  const GRUPOS_REAIS = Object.entries(PRODUCAO).flatMap(([nome, t]) => [[nome, lerCaixinhas(t)], [`${nome} (virada)`, lerCaixinhas(`${t} atendimento_caixa:v atendimento_metricas:v`)]])
  {
    const m = lerCaixinhas(CAIRO)
    const marcas = (id, matriz = m) => ACOES.map((a) => (G.caixinhasDe(daLinha(id), a).length ? G.marcaDa(matriz, daLinha(id), a) : '—'))
    // A subaba, a aba inteira, a aba com uma parte e a vazia.
    assert.deepEqual(marcas('Estoque › Movimentação'), ['sim', 'sim', 'sim'])
    assert.deepEqual(marcas('Estoque › Anúncios'), ['nao', 'nao', 'nao'])
    assert.deepEqual(marcas('Estoque'), ['parte', 'parte', 'parte'])
    assert.deepEqual(marcas('Faturador'), ['sim', 'sim', 'sim'], 'as duas subabas marcadas')
    assert.deepEqual(marcas('Pedidos'), ['sim', 'sim', 'parte'], 'Devolução e Logística sem o Excluir; Gerente e Reembolsos não contam')
    // M-1015 (17/12/2026): Manutenção e Pedidos são duas caixinhas. Desmarcar uma não desmarca a outra, e a aba Pedidos
    // conta as duas separadas: com só uma delas fica o traço.
    assert.deepEqual(marcas('Pedidos › Manutenção'), ['sim', 'sim', 'sim'])
    assert.deepEqual(marcas('Pedidos › Pedidos'), ['sim', 'sim', 'sim'])
    assert.deepEqual(G.aoMarcar(m, daLinha('Pedidos › Manutenção'), 'view', false), { pedidos_manutencao: P() }, 'a Pedidos fica')
    assert.deepEqual(G.aoMarcar(m, daLinha('Pedidos › Pedidos'), 'view', false), { erp_pedidos: P() }, 'a Manutenção fica')
    assert.deepEqual(G.aoMarcar(m, daLinha('Pedidos › Manutenção'), 'delete', false), { pedidos_manutencao: P(true, true) })
    assert.deepEqual(G.aoMarcar({}, daLinha('Pedidos › Manutenção'), 'delete', true), { pedidos_manutencao: P(true, true, true) })
    const semManutencao = { ...m, pedidos_manutencao: P() }
    assert.deepEqual(marcas('Pedidos › Manutenção', semManutencao), ['nao', 'nao', 'nao'])
    assert.deepEqual(marcas('Pedidos › Pedidos', semManutencao), ['sim', 'sim', 'sim'])
    assert.deepEqual(marcas('Pedidos', semManutencao), ['parte', 'parte', 'parte'], 'só a Pedidos: traço')
    const soManutencao = { ...m, erp_pedidos: P() }
    assert.deepEqual(marcas('Pedidos › Manutenção', soManutencao), ['sim', 'sim', 'sim'])
    assert.deepEqual(marcas('Pedidos › Pedidos', soManutencao), ['nao', 'nao', 'nao'])
    assert.deepEqual(marcas('Pedidos', soManutencao), ['parte', 'parte', 'parte'], 'só a Manutenção: traço')
    // Antes da migração 0687 (sem a chave), o grupo com a Pedidos aparece com a Manutenção vazia.
    const antesDa0687 = Object.fromEntries(Object.entries(m).filter(([k]) => k !== 'pedidos_manutencao'))
    assert.deepEqual(marcas('Pedidos › Manutenção', antesDa0687), ['nao', 'nao', 'nao'])
    assert.deepEqual(marcas('Vendas'), ['nao', 'nao', 'nao'])
    // Só do administrador: "—" nas três, na subaba e na aba inteira; o Histórico só tem o Ver.
    for (const id of ['Valuation', 'Estoque › Gerente', 'Estoque › Conferência', 'Cadastros › Usuários', 'Contas › Gerente']) assert.deepEqual(marcas(id), ['—', '—', '—'], id)
    // M-975: o Celulares só tem o Ver; M-974: Pagar e Receber têm as três, e a aba Contas junta as três subabas (o Gerente não).
    assert.deepEqual(marcas('Celulares'), ['nao', '—', '—'])
    assert.deepEqual(marcas('Contas › Pagar'), ['nao', 'nao', 'nao'])
    assert.deepEqual(marcas('Contas', { financeiro_pagar: P(true, true, true) }), ['parte', 'parte', 'parte'])
    assert.deepEqual(marcas('Contas', { financeiro_pagar: P(true, true, true), financeiro_receber: P(true, true, true), financeiro_consorcio: P(true, true, true) }), ['sim', 'sim', 'sim'])
    assert.deepEqual(G.aoMarcar({}, daLinha('Contas'), 'view', true), { financeiro_pagar: P(true), financeiro_receber: P(true), financeiro_consorcio: P(true) })
    assert.deepEqual(G.aoMarcar({}, daLinha('Contas › Pagar'), 'delete', true), { financeiro_pagar: P(true, true, true) })
    assert.deepEqual(G.aoMarcar({}, daLinha('Celulares'), 'view', true), { celulares: P(true) })
    for (const acao of ['edit', 'delete']) assert.deepEqual(G.aoMarcar({}, daLinha('Celulares'), acao, true), {}, acao)
    // O Editar da aba Contas não mexe no Celulares (outra aba) nem no Gerente (sem chave).
    assert.deepEqual(Object.keys(G.aoMarcar({}, daLinha('Contas'), 'edit', true)).sort(), ['financeiro_consorcio', 'financeiro_pagar', 'financeiro_receber'])
    assert.deepEqual(marcas('Cadastros › Usuários › Histórico'), ['nao', '—', '—'])
    // O Histórico fica fora da conta de Cadastros: a aba aparece inteira (menos o Excluir dos Criativos) e marcá-la não o dá.
    // Prévia 176 (M-994): a caixinha nova de Cadastros › Atendimento (só Ver), que o Cairo SA não tem, deixa o Ver em parte.
    assert.deepEqual(marcas('Cadastros'), ['parte', 'sim', 'parte'])
    assert.deepEqual(marcas('Cadastros › Cadastros › Atendimento'), ['nao', '—', '—'])
    assert.deepEqual(G.aoMarcar({}, daLinha('Cadastros › Cadastros › Atendimento'), 'view', true), { cadastro_atendimento: P(true) })
    for (const acao of ['edit', 'delete']) assert.deepEqual(G.aoMarcar({}, daLinha('Cadastros › Cadastros › Atendimento'), acao, true), {}, acao)
    for (const acao of ACOES) assert.equal(G.aoMarcar({}, daLinha('Cadastros'), acao, true).usuarios_historico, undefined, acao)
    assert.deepEqual(G.aoMarcar({}, daLinha('Cadastros › Usuários › Histórico'), 'view', true), { usuarios_historico: P(true) })
    // A aba marca a mesma coluna em todas as subabas, com a cascata; o que a subaba já tinha a mais fica.
    assert.deepEqual(G.aoMarcar({ chamados: P(true, true) }, daLinha('Chamados'), 'view', true), { chamados: P(true, true), chamados_ia: P(true) })
    // 16/12/2026 (Eduardo): Chamados e IA de Chamado são caixinhas separadas; a IA abre dentro de Chamados e sai com ela.
    assert.deepEqual(G.aoMarcar({}, daLinha('Chamados › Chamados'), 'edit', true), { chamados: P(true, true) })
    assert.deepEqual(G.aoMarcar({ chamados: P(true, true), chamados_ia: P(true, true) }, daLinha('Chamados › IA de Chamado'), 'view', false), { chamados_ia: P() })
    assert.deepEqual(G.aoMarcar({ chamados: P(true, true), chamados_ia: P(true, true) }, daLinha('Chamados › Chamados'), 'view', false), { chamados: P(), chamados_ia: P() })
    assert.deepEqual(G.aoMarcar({}, daLinha('Chamados › IA de Chamado'), 'view', true), { chamados_ia: P(true), chamados: P(true) })
    const estoque = G.aoMarcar(m, daLinha('Estoque'), 'edit', true)
    assert.deepEqual(estoque, { produtos: P(true, true), controle_estoque: P(true, true, true), estoque_produtos: P(true, true) })
    assert.deepEqual(G.aoMarcar(m, daLinha('Estoque'), 'view', false), { produtos: P(), controle_estoque: P(), estoque_produtos: P() })
    // Compras › Certificações só abre dentro da Compras: sem a Compras não aparece marcada, e marcá-la liga o Ver da Compras.
    assert.deepEqual(marcas('Compras › Celular, Eletro, Mala › Certificações'), ['nao', 'nao', 'nao'], 'Cairo SA tem a chave, mas não abre a Compras')
    assert.deepEqual(G.aoMarcar({}, daLinha('Compras › Celular, Eletro, Mala › Certificações'), 'view', true), { financeiro_suprimentos: P(true), importacao: P(true) })
    assert.deepEqual(G.aoMarcar({}, daLinha('Compras'), 'delete', true), { financeiro_suprimentos: P(true, true, true), importacao: P(true, true, true) })
    assert.deepEqual(G.aoMarcar({ financeiro_suprimentos: P(true), importacao: P(true, true) }, daLinha('Compras › Celular, Eletro, Mala › Certificações'), 'view', false), { financeiro_suprimentos: P() })
    // Tirar o Ver da Compras tira as Certificações junto: elas sumiam da janela, mas a pessoa seguia abrindo pelo endereço.
    const comAsDuas = { financeiro_suprimentos: P(true, true), importacao: P(true, true) }
    assert.deepEqual(G.aoMarcar(comAsDuas, daLinha('Compras › Celular, Eletro, Mala › Compras'), 'view', false), { importacao: P(), financeiro_suprimentos: P() })
    assert.deepEqual(G.aoMarcar(comAsDuas, daLinha('Compras › Celular, Eletro, Mala › Compras'), 'edit', false), { importacao: P(true) })
    assert.deepEqual(G.aoMarcar({ importacao: P(true) }, daLinha('Compras › Celular, Eletro, Mala › Compras'), 'view', false), { importacao: P() })
    // O aviso ao lado do nome.
    const nota = (id, matriz = m) => G.notaDa(matriz, daLinha(id))
    assert.equal(nota('Estoque › Gerente'), 'só administrador')
    assert.equal(nota('Marketing › Lives'), 'abre com Criativos')
    assert.equal(nota('Marketing › Lives', { marketing_lives: P(true), marketing_criativos: P(true) }), '')
    assert.equal(nota('Pedidos › Pedidos'), '', 'tem a própria')
    assert.equal(nota('Pedidos › Pedidos', { controle_estoque: P(true) }), 'abre com Estoque › Movimentação')
    assert.equal(nota('Pedidos › Pedidos', {}), '')
    // Prévia 176 (M-994): caixinha própria; sem o "abre com o Atendimento".
    assert.equal(nota('Cadastros › Cadastros › Atendimento'), '')

    // As abas que cada grupo abre depois da virada: a lista do item 5 da M-959.
    const abas = (nome) => G.ARVORE.flatMap((s) => s.abas).filter((l) => G.marcaDa(GRUPOS_REAIS.find(([n]) => n === `${nome} (virada)`)[1], l, 'view') !== 'nao').map((l) => l.nome)
    assert.deepEqual(abas('Cairo SA'), ['Estoque', 'Marketing', 'Pedidos', 'Atendimento', 'Chamados', 'Cadastros', 'Faturador'])
    assert.deepEqual(abas('Chamados e devoluções'), ['Pedidos', 'Atendimento', 'Chamados'])
    assert.deepEqual(abas('Churchill'), ['Estoque', 'Vendas', 'Pedidos', 'Atendimento', 'Chamados', 'Conciliação', 'Cadastros'])
    assert.deepEqual(abas('Estoque'), ['Estoque', 'Atendimento'], 'e a Pedidos, que abre com a Movimentação (o aviso)')
    assert.deepEqual(abas('Estoque produtos'), ['Estoque', 'Atendimento'])
    assert.deepEqual(abas('Vendas'), ['Estoque', 'Marketing', 'Vendas', 'Pedidos', 'Atendimento', 'Chamados', 'Cadastros'])

    // Nenhum clique mexe em chave que não é da linha clicada: todas as linhas, as três colunas, ligando e desligando, em
    // todos os grupos de produção. E a caixinha sempre termina como foi clicada.
    let cliques = 0
    for (const [nome, matriz] of GRUPOS_REAIS) for (const l of LINHAS) for (const acao of ACOES) for (const ligar of [true, false]) {
      const dela = G.caixinhasDe(l, acao)
      const muda = G.aoMarcar(matriz, l, acao, ligar)
      // Fora as da linha: a tela de que ela precisa (ao ligar) e as que precisavam dela (ao tirar o Ver).
      const semEla = (c) => (!ligar && acao === 'view' && matriz[c.chave]?.view ? LINHAS.filter((x) => x.precisa === c.chave).map((x) => x.chave) : [])
      const pode = new Set(dela.flatMap((c) => [c.chave, ...(ligar && c.precisa ? [c.precisa] : []), ...semEla(c)]))
      assert.deepEqual(Object.keys(muda).filter((k) => !pode.has(k)), [], `${nome}: ${l.id}`)
      if (dela.length) assert.equal(G.marcaDa({ ...matriz, ...muda }, l, acao), ligar ? 'sim' : 'nao', `${nome}: ${acao} ${l.id}`)
      else assert.deepEqual(muda, {}, l.id)
      cliques++
    }
    assert.ok(cliques > 5000)
  }

  // ═══════════════════════════════════════════════ (e3) gravar: abrir e salvar sem mexer não muda nada
  // As ferramentas da janela do grupo.
  const janelaDe = (t) => {
    const j = () => t.$('[data-grupo-editar]')
    const tr = (id) => j().querySelector(`[data-linha="${id}"]`)
    const caixa = (acao, id) => j().querySelector(`input[aria-label="${acao}: ${id}"]`)
    return {
      j, tr, caixa,
      // [Ver, Editar, Excluir]: true, false, 'traço' ou '—' (sem caixinha).
      marcas: (id) => [...tr(id).querySelectorAll('[data-acao-da-linha]')].map((td) => { const i = td.querySelector('input'); return i ? (i.indeterminate ? 'traço' : i.checked) : t.texto(td) }),
      clicar: (acao, id) => t.clicar(caixa(acao, id)),
      abrirOuFechar: (id) => t.clicar(tr(id).querySelector('[data-acao="abrir-linha"], [data-subabas-de]')),
      linhas: () => [...j().querySelectorAll('[data-linha]')].map((x) => x.dataset.linha),
      abertas: () => [...j().querySelectorAll('[data-acao="abrir-linha"][aria-expanded="true"], [data-subabas-de][aria-expanded="true"]')].map((b) => b.closest('tr').dataset.linha),
      buscar: (x) => t.digitar(j().querySelector('[data-campo="busca-tela"]'), x),
      nome: (x) => t.digitar(j().querySelector('[data-campo="nome"]'), x),
      salvar: async () => { j().querySelector('form').dispatchEvent(new window.Event('submit', { cancelable: true })); await esperar() },
      cancelar: () => t.clicar([...j().querySelectorAll('button')].find((b) => t.texto(b) === 'Cancelar')),
      abrirGrupo: (nome) => t.clicar(t.$$('tbody tr[data-grupo]').find((x) => t.texto(x.querySelector('[data-celula="nome"]')) === nome)),
    }
  }
  {
    armazem.clear()
    const banco = BANCO()
    // Os grupos de produção, com a trava do Layout do Cairo SA e uma pessoa em cada; as permissões gravadas como o servidor as deixa.
    for (const [nome, permissoes] of GRUPOS_REAIS) {
      const id = `pessoa${banco.proximo}`
      banco.usuarios.push(pessoa(id, { name: id, permissions: { ...calcular({}, [permissoes]), controle_estoque_see_all: true } }))
      banco.grupos.push({ id: banco.proximo++, nome, descricao: `descrição de ${nome}`, permissoes, colunas: nome.startsWith('Cairo SA') ? { pedidos: { ocultas: [], sem_layout: true } } : {}, membros: [id] })
    }
    const t = await montar('pages/cadastro-usuarios-grupos.vue', banco)
    const w = janelaDe(t)
    const antes = clone(banco)
    const foto = (b) => clone({ grupos: b.grupos, usuarios: b.usuarios })
    const gravacoes = () => t.calls.filter(([m]) => m !== 'GET')
    for (const [nome, permissoes] of GRUPOS_REAIS) {
      // 1. Abrir e salvar: nem chama o servidor.
      await w.abrirGrupo(nome)
      assert.equal(t.texto(w.j().querySelector('h2')), nome)
      // Começa aberta só a aba com alguma subaba marcada (Cairo SA tem a chave das Certificações sem a Compras: fechada).
      const comMarca = G.ARVORE.flatMap((s) => s.abas).filter((l) => G.marcaDa(permissoes, l, 'view') !== 'nao').map((l) => l.id)
      assert.deepEqual(w.abertas().filter((id) => !id.includes(' › ')), comMarca, nome)
      await w.salvar()
      assert.equal(w.j(), null, `${nome}: fecha`)
      // 2. Abrir tudo, buscar, abrir as colunas, marcar e desmarcar, e salvar: continua sem gravar.
      await w.abrirGrupo(nome)
      for (const l of LINHAS.filter((x) => x.dentro)) if (w.tr(l.id)?.querySelector('[aria-expanded="false"][data-acao="abrir-linha"], [aria-expanded="false"][data-subabas-de]')) await w.abrirOuFechar(l.id)
      assert.deepEqual(w.linhas(), LINHAS.map((l) => l.id), `${nome}: tudo aberto, todas as linhas`)
      await w.buscar('cont')
      await w.buscar('')
      for (const b of [...w.j().querySelectorAll('[data-colunas-de]')].filter((x) => !x.disabled)) await t.clicar(b)
      for (const id of ['Denúncia › Casos', 'Contas › Consórcio', 'Atendimento › Zap']) {
        await w.clicar('Excluir', id)
        assert.deepEqual(w.marcas(id), [true, true, true])
        await w.clicar('Ver', id)
      }
      await w.salvar()
      assert.equal(w.j(), null, nome)
      assert.deepEqual(gravacoes(), [], `${nome}: nada foi mandado`)
    }
    assert.deepEqual(foto(banco), foto(antes), 'os grupos e as pessoas como estavam')
    // 3. Só o nome: vai só o nome; a descrição gravada (que não aparece mais) e as caixinhas ficam.
    await w.abrirGrupo('Vendas')
    await w.nome('Vendas e pós')
    await w.salvar()
    assert.deepEqual(gravacoes(), [['PATCH', '/api/acesso/grupos/3', { nome: 'Vendas e pós' }]])
    assert.deepEqual({ ...banco.grupos.find((g) => g.id === 3), nome: 'Vendas' }, antes.grupos.find((g) => g.id === 3))
    banco.grupos.find((g) => g.id === 3).nome = 'Vendas'
    await t.clicar('[data-acao="atualizar"]')
    // 4. Uma caixinha só: muda a dela e mais nenhuma, nem as de dentro que não aparecem.
    for (const [nome, permissoes] of GRUPOS_REAIS) {
      const inicio = soma([permissoes])
      await w.abrirGrupo(nome)
      await w.abrirOuFechar('Denúncia')
      await w.clicar('Editar', 'Denúncia › Casos')
      await w.salvar()
      assert.match(t.texto(w.j().querySelector('[data-grupo-conferido]')), /1 pessoa do grupo muda: ?pessoa\d+ — passa a ter: Jurídico › Processos e Denúncia › Anúncios e denúncias, Casos, Robô \(ver, editar\)$/, nome)
      await w.salvar()
      assert.equal(w.j(), null)
      const [, , corpo] = t.calls.findLast(([m, , , modo]) => m === 'PATCH' && modo !== 'so_conferir')
      assert.deepEqual(Object.keys(corpo), ['permissoes', 'colunas'])
      assert.deepEqual(corpo.permissoes, { ...inicio, denuncia: P(true, true) }, `${nome}: o resto vai como veio`)
      assert.deepEqual(corpo.colunas, nome.startsWith('Cairo SA') ? { pedidos: { ocultas: [], sem_layout: true } } : {}, nome)
      const g = banco.grupos.find((x) => x.nome === nome)
      assert.deepEqual(soma([g.permissoes]), { ...inicio, denuncia: P(true, true) }, `${nome}: gravado`)
      assert.equal(g.descricao, `descrição de ${nome}`)
    }
    // 5. M-1015 (17/12/2026, Eduardo: "quando desmarco a flag manutenção, desmarca de pedidos. corrigir."): no grupo
    // Vendas (depois da 0687, com as duas), tirar o Ver da Manutenção deixa a Pedidos marcada, e o contrário também.
    for (const [linha, outra, chave, nomeDaOutra] of [
      ['Pedidos › Manutenção', 'Pedidos › Pedidos', 'pedidos_manutencao', 'erp_pedidos'],
      ['Pedidos › Pedidos', 'Pedidos › Manutenção', 'erp_pedidos', 'pedidos_manutencao'],
    ]) {
      const g = banco.grupos.find((x) => x.nome === 'Vendas')
      const inicio = soma([g.permissoes])
      assert.deepEqual([inicio.erp_pedidos, inicio.pedidos_manutencao], [P(true, true, true), P(true, true, true)])
      await w.abrirGrupo('Vendas')
      assert.deepEqual(w.marcas('Pedidos'), [true, true, 'traço'])
      assert.deepEqual(w.marcas(linha), [true, true, true])
      await w.clicar('Ver', linha)
      assert.deepEqual(w.marcas(linha), [false, false, false])
      assert.deepEqual(w.marcas(outra), [true, true, true], `${outra} continua marcada`)
      assert.deepEqual(w.marcas('Pedidos'), ['traço', 'traço', 'traço'], 'a aba com só uma das duas: traço')
      await w.salvar()
      assert.match(t.texto(w.j().querySelector('[data-grupo-conferido]')), new RegExp(`deixa de ter: ${linha} \\(ver, editar, excluir\\)$`))
      await w.salvar()
      assert.equal(w.j(), null)
      const [, , corpo] = t.calls.findLast(([m, , , modo]) => m === 'PATCH' && modo !== 'so_conferir')
      assert.deepEqual(corpo.permissoes, { ...inicio, [chave]: P() }, `só a ${chave} sai`)
      assert.deepEqual(soma([g.permissoes])[nomeDaOutra], P(true, true, true), `gravado com a ${nomeDaOutra}`)
      // De volta como o passo 4 deixou (com a Denúncia), o grupo e a pessoa, para a próxima volta.
      g.permissoes = { ...lerCaixinhas(PRODUCAO.Vendas), denuncia: P(true, true) }
      for (const u of banco.usuarios.filter((x) => g.membros.includes(x.id))) u.permissions = calcular(u.permissions, [g.permissoes])
      await t.clicar('[data-acao="atualizar"]')
    }
    t.desmontar()
  }

  // ═══════════════════════════════════════════════ (e) Cadastros › Usuários › Grupos
  {
    armazem.clear()
    const banco = BANCO()
    const t = await montar('pages/cadastro-usuarios-grupos.vue', banco)
    const w = janelaDe(t)
    const { j, salvar, marcas } = w
    assert.deepEqual(t.fileiras(), [['Usuários'], ['Usuários', 'Grupos', 'Tarefas'], ['Grupos']])
    assert.deepEqual(t.barra(), ['busca', 'layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.equal(t.$('[data-campo="busca"]').placeholder, 'buscar grupo, usuário...')
    // Só Grupo | Usuários (mais a caixinha da seleção), também no Layout.
    assert.deepEqual(t.titulos(), ['', 'Grupo', 'Usuários'])
    assert.deepEqual(t.$$('[data-menu-layout] [data-ordem-item]').map((i) => t.texto(i).replace(/\s*Filtrar$/, '')), ['Grupo', 'Usuários'])
    assert.match(t.texto(t.$('[data-vazio]')), /Nenhum grupo ainda: use \+ Incluir/)
    assert.equal(t.contador(), '0 grupos · 0 selecionados')
    assert.ok(t.$('[data-acao="excel"]').disabled, 'sem grupos: Excel desligado')

    // + Incluir: a janela do grupo novo, sem Descrição, com as abas do menu fechadas (nada marcado).
    await t.clicar('[data-acao="incluir"]')
    assert.equal(t.texto(j().querySelector('h2')), 'Novo grupo')
    assert.equal(j().querySelector('[data-grupo-usuarios]'), null)
    assert.deepEqual([...j().querySelectorAll('[data-campo]')].map((c) => c.dataset.campo), ['nome', 'copiar', 'busca-tela'])
    assert.equal(j().querySelector('[data-campo="busca-tela"]').placeholder, 'buscar tela...')
    assert.doesNotMatch(t.texto(j()), /Descrição|Ligadas|todas · nenhuma/)
    assert.deepEqual([...j().querySelectorAll('[data-grupo-telas] thead th')].map(t.texto), ['Tela', 'Ver', 'Editar', 'Excluir', 'Subabas e colunas'])
    assert.deepEqual([...j().querySelectorAll('[data-secao]')].map(t.texto), ['Operação', 'Financeiro', 'Suprimentos', 'Cadastro', 'Ouvidoria', 'Retirar'])
    assert.deepEqual(w.linhas(), G.ARVORE.flatMap((s) => s.abas.map((a) => a.nome)), 'só as abas: todas fechadas')
    assert.deepEqual(w.abertas(), [])
    // A Valuation inteira é só do administrador: sem setinha e sem caixinha.
    for (const id of ['Valuation']) {
      assert.deepEqual(marcas(id), ['—', '—', '—'])
      assert.equal(t.texto(w.tr(id).querySelector('td')), `${id}só administrador`)
      assert.equal(w.tr(id).querySelector('[data-acao="abrir-linha"]'), null)
    }
    // 18/12/2026: a Mudanças, na Retirar, só com o Ver e o aviso de que aprovar é dos aprovadores; marca e desmarca.
    assert.deepEqual(marcas('Mudanças'), [false, '—', '—'])
    assert.equal(t.texto(w.tr('Mudanças').querySelector('td')), 'Mudançassó ver; aprovar é dos aprovadores')
    await w.clicar('Ver', 'Mudanças')
    assert.deepEqual(marcas('Mudanças'), [true, '—', '—'])
    await w.clicar('Ver', 'Mudanças')
    assert.deepEqual(marcas('Mudanças'), [false, '—', '—'])
    // M-975 (16/12/2026): o Celulares tem só a caixinha Ver (Editar e Excluir com "—"), sem "só administrador".
    assert.deepEqual(marcas('Celulares'), [false, '—', '—'])
    assert.equal(t.texto(w.tr('Celulares').querySelector('td')), 'Celulares')
    assert.equal(w.tr('Celulares').querySelector('[data-acao="abrir-linha"]'), null)
    await w.clicar('Ver', 'Celulares')
    assert.deepEqual(marcas('Celulares'), [true, '—', '—'])
    await w.clicar('Ver', 'Celulares')
    assert.deepEqual(marcas('Celulares'), [false, '—', '—'])
    // M-974: Contas › Pagar e Receber com as três caixinhas, sem "só administrador"; o Gerente continua do administrador.
    await w.abrirOuFechar('Contas')
    assert.deepEqual(w.linhas().filter((l) => l.startsWith('Contas ›')), ['Contas › Gerente', 'Contas › Consórcio', 'Contas › Pagar', 'Contas › Receber'])
    assert.deepEqual(marcas('Contas › Gerente'), ['—', '—', '—'])
    for (const id of ['Contas › Pagar', 'Contas › Receber']) {
      assert.deepEqual(marcas(id), [false, false, false], id)
      assert.equal(w.tr(id).querySelector('[data-nota]'), null, `${id}: sem "só administrador"`)
      assert.doesNotMatch(t.texto(w.tr(id)), /só administrador/, id)
    }
    // Excluir na Pagar liga as três dela (a cascata); a aba Contas fica com o traço.
    await w.clicar('Excluir', 'Contas › Pagar')
    assert.deepEqual([marcas('Contas › Pagar'), marcas('Contas › Receber'), marcas('Contas')], [[true, true, true], [false, false, false], ['traço', 'traço', 'traço']])
    // O Ver da aba Contas marca o Ver das três subabas (a regra de sempre); desmarcar tira todas.
    await w.clicar('Ver', 'Contas')
    assert.deepEqual([marcas('Contas › Consórcio'), marcas('Contas › Pagar'), marcas('Contas › Receber'), marcas('Contas')], [[true, false, false], [true, true, true], [true, false, false], [true, 'traço', 'traço']])
    await w.clicar('Ver', 'Contas')
    for (const id of ['Contas', 'Contas › Consórcio', 'Contas › Pagar', 'Contas › Receber']) assert.deepEqual(marcas(id), [false, false, false], id)
    await w.abrirOuFechar('Contas')
    assert.deepEqual(w.abertas(), [])
    // A setinha abre as subabas: o Gerente na frente, as só do administrador com "—".
    await w.abrirOuFechar('Estoque')
    assert.deepEqual(w.linhas().filter((l) => l.startsWith('Estoque ›')), ['Estoque › Gerente', 'Estoque › Anúncios', 'Estoque › Conferência', 'Estoque › Movimentação', 'Estoque › Produto x Anúncio', 'Estoque › Produtos'])
    assert.deepEqual(marcas('Estoque › Gerente'), ['—', '—', '—'])
    assert.equal(t.texto(w.tr('Estoque › Conferência').querySelector('[data-nota]')), 'só administrador')
    // A caixinha da aba marca a coluna em todas as subabas; a cascata liga o Ver.
    await w.clicar('Editar', 'Estoque')
    for (const id of ['Estoque', 'Estoque › Anúncios', 'Estoque › Movimentação', 'Estoque › Produto x Anúncio', 'Estoque › Produtos']) assert.deepEqual(marcas(id), [true, true, false], id)
    // Tirar uma deixa o traço na aba; as da mesma chave mudam juntas.
    await w.clicar('Ver', 'Estoque › Anúncios')
    assert.deepEqual(marcas('Estoque › Produto x Anúncio'), [false, false, false], 'a mesma chave')
    assert.deepEqual(marcas('Estoque'), ['traço', 'traço', false])
    // Clicar no traço inclui todas; desmarcar a aba tira todas, as três colunas.
    await w.clicar('Ver', 'Estoque')
    assert.deepEqual([marcas('Estoque'), marcas('Estoque › Anúncios'), marcas('Estoque › Produtos')], [[true, 'traço', false], [true, false, false], [true, true, false]])
    await w.clicar('Excluir', 'Estoque › Produtos')
    assert.deepEqual(marcas('Estoque'), [true, 'traço', 'traço'])
    await w.clicar('Ver', 'Estoque')
    for (const id of ['Estoque', 'Estoque › Anúncios', 'Estoque › Movimentação', 'Estoque › Produtos']) assert.deepEqual(marcas(id), [false, false, false], id)
    // Fechar esconde as subabas; nada se perde.
    await w.abrirOuFechar('Estoque')
    assert.deepEqual(w.abertas(), [])

    // A fileira de dentro de Cadastros: a subaba que junta chaves abre mais uma; o Histórico fica dentro de Usuários, só com o Ver.
    await w.abrirOuFechar('Cadastros')
    // M-1068: a Banco saiu da fileira (virou Cadastros › Cadastros › Financeiro › Conta financeira).
    assert.deepEqual(w.linhas().filter((l) => l.startsWith('Cadastros ›') && l.split(' › ').length === 2).map((l) => l.slice(12)), ['Cadastros', 'Contabilidade', 'Contas', 'Empresas', 'Imobilizado', 'Integrações', 'Legendas', 'Threema', 'Usuários'])
    // 16/12/2026 (Eduardo): as subabas de dentro não são linhas embaixo: ficam no botão ao lado, fechado até clicar.
    assert.deepEqual(w.abertas(), ['Cadastros'])
    const botaoSubabas = (id) => j().querySelector(`[data-subabas-de="${id}"]`)
    assert.deepEqual([...j().querySelectorAll('[data-subabas-de]')].map((b) => [b.dataset.subabasDe.slice(12), t.texto(b)]), [['Cadastros', 'nenhuma subaba'], ['Contas', 'nenhuma subaba'], ['Integrações', 'nenhuma subaba'], ['Usuários', 'Histórico']])
    for (const b of j().querySelectorAll('[data-subabas-de]')) assert.equal(b.closest('td'), b.closest('tr').lastElementChild, 'na última coluna, ao lado')
    await w.abrirOuFechar('Cadastros › Contas')
    const quadroSub = () => j().querySelector('[data-subabas-quadro="Cadastros › Contas"]')
    assert.equal(w.tr('Cadastros › Contas').nextElementSibling, quadroSub())
    assert.deepEqual([...quadroSub().querySelectorAll('[data-linha]')].map((x) => x.dataset.linha.slice(21)), ['Celular', 'Contas', 'E-mail', 'Plataforma', 'Servidor'])
    await w.clicar('Editar', 'Cadastros › Contas › Servidor')
    assert.equal(t.texto(botaoSubabas('Cadastros › Contas')), '3 de 5 subabas', 'Celular, E-mail e Servidor são da mesma chave')
    assert.deepEqual([marcas('Cadastros › Contas'), marcas('Cadastros › Contas › Celular')], [['traço', 'traço', false], [true, true, false]])
    await w.clicar('Ver', 'Cadastros › Contas')
    assert.equal(t.texto(botaoSubabas('Cadastros › Contas')), 'todas as 5 subabas')
    await w.clicar('Ver', 'Cadastros › Contas')
    assert.equal(t.texto(botaoSubabas('Cadastros › Contas')), 'nenhuma subaba')
    await w.abrirOuFechar('Cadastros › Contas')
    assert.equal(quadroSub(), null, 'o botão fecha o quadro')
    await w.abrirOuFechar('Cadastros › Usuários')
    assert.deepEqual([marcas('Cadastros › Usuários'), marcas('Cadastros › Usuários › Histórico')], [['—', '—', '—'], [false, '—', '—']])
    await w.clicar('Ver', 'Cadastros')
    assert.deepEqual(marcas('Cadastros'), [true, false, false], 'a aba inteira, sem o Histórico na conta')
    assert.deepEqual(marcas('Cadastros › Usuários › Histórico'), [false, '—', '—'], 'marcar a aba não dá o Histórico')
    await w.clicar('Ver', 'Cadastros › Usuários › Histórico')
    assert.deepEqual(marcas('Cadastros › Usuários › Histórico'), [true, '—', '—'])
    await w.clicar('Ver', 'Cadastros › Usuários › Histórico')
    await w.clicar('Ver', 'Cadastros')
    await w.abrirOuFechar('Cadastros › Usuários')
    await w.abrirOuFechar('Cadastros')

    // A busca: a aba traz as subabas dela; a subaba traz a aba; sem nada, o aviso. Limpar volta ao que estava aberto.
    await w.buscar('margem')
    assert.deepEqual(w.linhas(), ['Conciliação', 'Conciliação › Margem'])
    await w.buscar('suprimentos')
    assert.equal(t.texto(j().querySelector('[data-grupo-vazio]')), 'Nenhuma tela com esse nome.')
    await w.buscar('CHAMADO')
    assert.deepEqual(w.linhas(), ['Chamados', 'Chamados › Gerente', 'Chamados › Chamados', 'Chamados › IA de Chamado'])
    await w.buscar('servidor')
    assert.deepEqual(w.linhas(), ['Cadastros', 'Cadastros › Contas', 'Cadastros › Contas › Servidor'])
    await w.buscar('')
    assert.deepEqual(w.abertas(), [])
    // Sem nome não salva.
    await salvar()
    assert.equal(t.texto(j().querySelector('[data-grupo-erro]')), 'Dê um nome ao grupo.')
    assert.ok(!t.calls.some(([m]) => m === 'POST'))
    // "Copiar as telas de": quem não é administrador; preenche com o que a pessoa abre hoje e abre as abas marcadas.
    const copiar = j().querySelector('[data-campo="copiar"]')
    assert.deepEqual([...copiar.options].map((o) => o.textContent.trim()), ['— começar em branco —', 'israel', 'londres', 'novata', 'paris'])
    await t.digitar(copiar, 'londres')
    assert.deepEqual(w.abertas(), ['Estoque', 'Pedidos', 'Chamados'])
    assert.deepEqual([marcas('Chamados › Chamados'), marcas('Pedidos › Devolução'), marcas('Estoque › Anúncios')], [[true, true, false], [true, false, false], [true, false, false]])
    await w.clicar('Excluir', 'Pedidos › Devolução')
    assert.deepEqual(marcas('Pedidos › Devolução'), [true, true, true])
    await w.clicar('Ver', 'Pedidos › Devolução')
    assert.deepEqual(marcas('Pedidos › Devolução'), [false, false, false])
    await w.nome('Vendas')
    await salvar()
    const criou = t.calls.find(([m, u]) => m === 'POST' && u === '/api/acesso/grupos')
    assert.deepEqual(Object.keys(criou[2]), ['nome', 'permissoes', 'colunas'], 'sem a descrição')
    assert.equal(criou[2].nome, 'Vendas')
    assert.deepEqual(criou[2].permissoes.chamados, P(true, true))
    assert.deepEqual(criou[2].permissoes.produtos, P(true))
    assert.deepEqual(criou[2].permissoes.devolucoes, P())
    assert.deepEqual(criou[2].permissoes.atendimento, P(true), 'a tela que a árvore não mostra vai como a pessoa tem')
    assert.equal(criou[2].permissoes.atendimento_email_leitura, undefined, 'as caixas de e-mail não entram em grupo')
    assert.deepEqual(criou[2].colunas, {}, 'nenhuma coluna fechada')
    assert.equal(j(), null)
    assert.deepEqual(t.corpo(), [['', 'Vendas', '—']])
    assert.deepEqual(banco.grupos[0].membros, [], 'copiar as telas não põe a pessoa no grupo')
    assert.equal(t.contador(), '1 grupo · 0 selecionados')
    // Nome repetido: o servidor recusa e a janela mostra o motivo.
    await t.clicar('[data-acao="incluir"]')
    await w.nome('vendas')
    await salvar()
    assert.equal(t.texto(j().querySelector('[data-grupo-erro]')), 'Já existe um grupo com esse nome.')
    await w.cancelar()

    // Com pessoas no grupo (londres e israel entram pela janela delas: aqui, direto no dublê).
    for (const id of ['londres', 'israel']) {
      banco.grupos[0].membros.push(id)
      const u = banco.usuarios.find((x) => x.id === id)
      u.permissions = calcular(u.permissions, [banco.grupos[0].permissoes])
    }
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.corpo(), [['', 'Vendas', 'israel, londres']], 'os nomes em A–Z')
    assert.doesNotMatch(t.texto(t.$('table')), /@/, 'sem e-mail')
    assert.equal(t.$('tbody button, [data-acao="editar"]'), null, 'sem o botão Editar')
    // A caixinha só marca; a linha (ou o Enter nela) abre o grupo.
    await t.clicar('tbody [data-caixa-selecao]')
    assert.equal(j(), null)
    await t.clicar('tbody [data-caixa-selecao]')
    t.$('tbody tr').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter' }))
    await esperar()
    assert.ok(j(), 'o Enter na linha')
    await w.cancelar()
    await t.clicar('tbody td[data-celula="pessoas"]')
    assert.equal(t.texto(j().querySelector('[data-grupo-usuarios]')), 'israel, londres')
    assert.equal(j().querySelector('[data-campo="copiar"]'), null)
    assert.deepEqual(w.abertas(), ['Estoque', 'Chamados'], 'abertas só as abas com algo marcado')
    assert.deepEqual([marcas('Estoque'), marcas('Chamados')], [['traço', false, false], ['traço', 'traço', false]], 'a IA de Chamado é caixinha à parte')
    // Mudar as telas CONFERE antes e mostra quem muda; só grava no "Salvar assim".
    await w.clicar('Ver', 'Estoque › Anúncios')
    await w.abrirOuFechar('Vendas')
    await w.abrirOuFechar('Vendas › Celular, Eletro, Mala')
    await w.clicar('Editar', 'Vendas › Celular, Eletro, Mala › Contas')
    assert.deepEqual(marcas('Vendas › Celular, Eletro, Mala › Vendas'), [true, true, false], 'Vendas e Contas têm a mesma chave')
    await salvar()
    assert.deepEqual(t.calls.at(-1).slice(0, 2).concat(t.calls.at(-1).at(-1)), ['PATCH', '/api/acesso/grupos/1', 'so_conferir'])
    assert.equal(Object.keys(t.calls.at(-1)[2]).join(), 'permissoes', 'o "só conferir" leva só as telas')
    const conferido = j().querySelector('[data-grupo-conferido]')
    assert.match(t.texto(conferido), /Com estas telas, 2 pessoas do grupo mudam:/)
    assert.equal(t.texto(conferido.querySelector('[data-muda="londres"]')), 'londres — passa a ter: Vendas › Celular, Eletro, Mala › Contas, Vendas (ver, editar) — deixa de ter: Estoque › Anúncios, Produto x Anúncio (ver)')
    assert.equal(conferido.closest('.overflow-y-auto'), conferido, 'fora da parte que rola: aparece ao clicar em Salvar')
    assert.equal(conferido.parentElement.tagName, 'FORM')
    assert.equal(t.texto(j().querySelector('[data-acao="salvar"]')), 'Salvar assim')
    assert.ok(j().querySelector('[data-acao="salvar"]').classList.contains('btn-primary'))
    assert.deepEqual(banco.grupos[0].permissoes.produtos, P(true), 'conferir não grava')
    // Mexer de novo desfaz a conferência (volta a "Salvar").
    await w.clicar('Excluir', 'Chamados')
    assert.equal(j().querySelector('[data-grupo-conferido]'), null)
    assert.equal(t.texto(j().querySelector('[data-acao="salvar"]')), 'Salvar')
    await salvar()
    assert.match(t.texto(j().querySelector('[data-muda="israel"]')), /passa a ter: Vendas › Celular, Eletro, Mala › Contas, Vendas \(ver, editar\) · Chamados › Chamados \(excluir\) · Chamados › IA de Chamado \(ver, editar, excluir\) — deixa de ter: Estoque › Anúncios, Produto x Anúncio \(ver\)/)
    await salvar() // "Salvar assim"
    assert.equal(j(), null)
    const gravou = t.calls.filter(([m, u, , modo]) => m === 'PATCH' && u === '/api/acesso/grupos/1' && modo !== 'so_conferir')
    assert.equal(gravou.length, 1)
    assert.deepEqual(Object.keys(gravou[0][2]), ['permissoes', 'colunas'], 'as telas mudaram: vão com as colunas, que as seguem')
    assert.deepEqual(banco.usuarios.find((u) => u.id === 'israel').permissions.tabela_precos, P(true, true), 'as pessoas do grupo mudam junto')
    assert.deepEqual(banco.usuarios.find((u) => u.id === 'israel').permissions.produtos, P())
    assert.deepEqual(banco.usuarios.find((u) => u.id === 'londres').permissions.atendimento_email_leitura, P(true), 'a caixa de e-mail fica')

    // ── As colunas das tabelas (09/12/2026): na linha da subaba, o botão abre as caixinhas (como as do menu
    // Layout). Só abre com o Ver ligado; desligar uma coluna e tirar o Layout grava só o que foge do padrão.
    await w.abrirGrupo('Vendas')
    await w.abrirOuFechar('Cadastros')
    const botaoColunas = () => w.tr('Cadastros › Contas').querySelector('[data-colunas-de="contas"]')
    assert.ok(botaoColunas().disabled, 'sem o Ver, as colunas não abrem')
    assert.equal(t.texto(botaoColunas()), 'Colunas')
    assert.equal(w.tr('Chamados › Chamados').querySelector('[data-colunas-de]'), null, 'subaba sem tabela ligada aos grupos: sem o botão')
    await w.abrirOuFechar('Cadastros › Contas')
    await w.clicar('Ver', 'Cadastros › Contas › Contas')
    assert.deepEqual([marcas('Cadastros › Contas'), marcas('Cadastros › Contas › Plataforma'), marcas('Cadastros › Contas › Celular')], [['traço', false, false], [true, false, false], [false, false, false]], 'Celular, E-mail e Servidor são de outra chave')
    assert.equal(t.texto(botaoColunas()), 'todas as 24 colunas')
    assert.equal(j().querySelector('[data-colunas-quadro]'), null, 'fechado até clicar')
    await t.clicar(botaoColunas())
    const quadro = () => j().querySelector('[data-colunas-quadro="contas"] [data-tabela="contas"]')
    const caixas = () => [...quadro().querySelectorAll('input[data-coluna]')]
    assert.equal(w.tr('Cadastros › Contas').nextElementSibling.nextElementSibling, quadro().closest('tr'), 'embaixo da linha, depois do quadro das subabas')
    assert.deepEqual(caixas().map((c) => c.dataset.coluna), CONTAS.colunas.map((c) => c.chave))
    assert.ok(caixas().every((c) => c.checked && c.type === 'checkbox' && /\bsize-4\b.*\baccent-primary\b/.test(c.className)), 'caixinhas como as do Layout, todas marcadas')
    assert.deepEqual([...quadro().querySelectorAll('[data-acao]')].map((b) => [b.dataset.acao, t.texto(b)]), [['colunas-marcar-todas', 'Marcar todas'], ['colunas-limpar', 'Limpar']])
    assert.equal(quadro().querySelectorAll('[data-icone="Lock"]').length, 10, 'o cadeado nas que o servidor corta')
    assert.equal(t.texto(quadro().querySelector('[data-tabela-resumo]')), 'todas as 24 colunas à vista')
    const layout = () => quadro().querySelector('[data-campo="layout"]')
    assert.ok(layout().checked, 'o Layout da pessoa fica, até tirar')
    assert.equal(layout().closest('label').title, 'Com o Layout, a pessoa arruma a ordem, esconde e filtra as colunas liberadas. Sem ele, ela vê as liberadas como estão.')
    assert.equal(quadro().querySelector('[data-layout-legenda]'), null, 'Contas: só a dica de sempre, sem legenda')
    await t.clicar(quadro().querySelector('[data-coluna="password"]'))
    await t.clicar(quadro().querySelector('[data-coluna="email"]'))
    await t.clicar(layout())
    assert.equal(t.texto(quadro().querySelector('[data-tabela-resumo]')), '22 de 24 colunas à vista')
    assert.equal(t.texto(botaoColunas()), '22 de 24 colunas · sem Layout')
    // "Limpar" e "Marcar todas", como no Layout.
    await t.clicar(quadro().querySelector('[data-acao="colunas-limpar"]'))
    assert.ok(caixas().every((c) => !c.checked))
    assert.equal(t.texto(botaoColunas()), '0 de 24 colunas · sem Layout')
    await t.clicar(quadro().querySelector('[data-acao="colunas-marcar-todas"]'))
    assert.ok(caixas().every((c) => c.checked))
    await t.clicar(quadro().querySelector('[data-coluna="password"]'))
    await t.clicar(quadro().querySelector('[data-coluna="email"]'))
    // Salvar: as telas mudaram (Contas entrou), então confere quem muda e grava tudo junto.
    await salvar()
    assert.match(t.texto(j().querySelector('[data-muda="londres"]')), /passa a ter: Cadastros › Contas › Contas, Plataforma \(ver\)/)
    await salvar()
    assert.equal(j(), null)
    assert.deepEqual(t.calls.findLast(([m, , , modo]) => m === 'PATCH' && modo !== 'so_conferir')[2].colunas, { contas: { ocultas: ['email', 'password'], sem_layout: true } })
    assert.deepEqual(banco.grupos[0].colunas, { contas: { ocultas: ['email', 'password'], sem_layout: true } })
    // Só as colunas (religar o E-mail): sem conferência e sem mandar as telas.
    await w.abrirGrupo('Vendas')
    assert.deepEqual(w.abertas(), ['Vendas', 'Chamados', 'Cadastros'], 'os quadros das subabas começam fechados: o botão diz quantas')
    assert.equal(t.texto(j().querySelector('[data-subabas-de="Cadastros › Contas"]')), '2 de 5 subabas')
    assert.equal(t.texto(botaoColunas()), '22 de 24 colunas · sem Layout')
    await t.clicar(botaoColunas())
    assert.deepEqual(caixas().filter((c) => !c.checked).map((c) => c.dataset.coluna), ['email', 'password'], 'abre como foi gravado')
    assert.ok(!layout().checked)
    await t.clicar(quadro().querySelector('[data-coluna="email"]'))
    await salvar()
    assert.equal(j(), null)
    assert.deepEqual(t.calls.findLast(([m]) => m === 'PATCH'), ['PATCH', '/api/acesso/grupos/1', { colunas: { contas: { ocultas: ['password'], sem_layout: true } } }])
    // Desligar o Ver da tela leva as colunas dela embora (o servidor também as tira).
    await w.abrirGrupo('Vendas')
    await t.clicar(botaoColunas())
    await w.abrirOuFechar('Cadastros › Contas')
    await w.clicar('Ver', 'Cadastros › Contas › Plataforma')
    assert.ok(botaoColunas().disabled)
    assert.equal(j().querySelector('[data-colunas-quadro]'), null)
    await salvar()
    await salvar() // "Salvar assim": as pessoas perdem Contas
    assert.equal(j(), null)
    assert.deepEqual(banco.grupos[0].colunas, {})

    // As tabelas do registro do servidor, cada uma na linha da subaba dela.
    assert.deepEqual(TABELAS.map((x) => [x.chave, x.tela, x.nome, x.layout, x.colunas.length]), [
      // M-676: sem a coluna Exceções. M-996 (17/12/2026): sem o Bling ID.
      ['contas', 'lojas_info', 'Contas', true, 24],
      // 14/12/2026 (M-872): +Financeiro, a última (o dia do pagamento gerado pela Conferência).
      ['estoque_movimentacao', 'controle_estoque', 'Estoque › Movimentação', true, 15],
      ['estoque_produtos', 'estoque_produtos', 'Estoque › Produtos', false, 6],
      // 09/12/2026: o Pedidos só para consultar (a tela erp_pedidos), com o Layout.
      // 10/12/2026: +Status na plataforma, Envio e Chamado (as colunas de trabalho do pessoal de estoque).
      // 14/12/2026: +Reembolso (a soma dos reembolsos do pedido, para as equipes de venda).
      // 16/12/2026: +Localização e Monitorar (Logística) e Nota (Envio); depois, +Categoria de venda, Produtos condições
      // e Centro de custo (Estoque).
      ['pedidos', 'erp_pedidos', 'Pedidos', true, 30],
    ])
    await t.clicar('[data-acao="incluir"]')
    // O texto comprido da permissão (o que cada caixinha faz) saiu da linha e ficou na dica do mouse. O dela diz o que
    // o servidor faz: na Produtos do Estoque vale inteira (erp_acesso.ve_produtos e produtos_edita); na Pedidos, Editar
    // e Excluir não liberam nada a mais (alterar produto é da equipe de venda, erp_acesso.altera_produtos_do_pedido).
    await w.abrirOuFechar('Estoque')
    await w.abrirOuFechar('Pedidos')
    const dica = (id) => w.tr(id).querySelector('td').title
    assert.match(dica('Estoque › Produtos'), /^Estoque — aba Produtos \(Ver: .*página do produto só para olhar, com o Custo · Editar: altera Descrição, Cor, Produto modelo, Garantia, EAN, medidas e peso · Excluir: nada a mais · só nas tags de estoque da pessoa\)$/)
    // M-1015 (17/12/2026): o botão Manutenção da página do produto e a subaba seguem a linha Manutenção.
    assert.match(dica('Pedidos › Pedidos'), /^Pedidos \(Ver: a tela Pedidos, só nas tags de estoque e nas lojas da equipe da pessoa · alterar, incluir e tirar produto do pedido: só o administrador e as três equipes de venda, pela equipe e não por esta caixinha · a subaba Manutenção segue a linha Manutenção · o reembolso segue a linha Reembolso · a subaba Logística segue a linha Logística\)$/)
    assert.match(dica('Pedidos › Manutenção'), /^Pedidos › Manutenção \(Ver: a subaba, com o custo e o valor, só nas tags de estoque e nas lojas da equipe da pessoa; quem tem só ela entra na tela Pedidos e vê só esta subaba · Editar ou Excluir: com a aba Estoque › Produtos, o botão Manutenção da página do produto, que tira a peça do estoque \(só das tags de estoque e dos centros de custo da pessoa\) e a põe aqui · gravar Técnico, Serviço e Finalizar: só o administrador\)$/)
    assert.equal(t.texto(w.tr('Pedidos › Pedidos').querySelector('td')), 'Pedidos')
    // Só com a Movimentação, a Pedidos já abre (as colunas de trabalho do armazém): a linha avisa; com a própria, o aviso sai.
    await w.clicar('Ver', 'Estoque › Movimentação')
    assert.equal(t.texto(w.tr('Pedidos › Pedidos').querySelector('td')), 'Pedidosabre com Estoque › Movimentação')
    await w.clicar('Ver', 'Pedidos › Pedidos')
    assert.equal(t.texto(w.tr('Pedidos › Pedidos').querySelector('td')), 'Pedidos')
    await w.clicar('Ver', 'Estoque › Produtos')
    for (const tabela of ['estoque_movimentacao', 'estoque_produtos', 'pedidos']) await t.clicar(j().querySelector(`[data-colunas-de="${tabela}"]`))
    const mov = j().querySelector('[data-colunas-quadro="estoque_movimentacao"] [data-tabela="estoque_movimentacao"]')
    assert.match(t.texto(mov), /^Estoque › MovimentaçãoMarcar todas·Limpartodas as 15 colunas à vista/)
    assert.deepEqual([...mov.querySelectorAll('input[data-coluna]')].map((c) => c.dataset.coluna).slice(0, 4), ['produto_modelo', 'cor', 'condicao', 'code'])
    assert.ok(mov.querySelector('[data-campo="layout"]').checked)
    assert.equal(mov.querySelector('[data-layout-legenda]'), null, 'a caixinha da Movimentação não é a da Pedidos: sem a legenda')
    assert.equal(mov.querySelectorAll('[data-icone="Lock"]').length, 0, 'só somem da tela: sem cadeado')
    const cons = j().querySelector('[data-colunas-quadro="estoque_produtos"] [data-tabela="estoque_produtos"]')
    assert.deepEqual([...cons.querySelectorAll('input[data-coluna]')].map((c) => c.dataset.coluna), ['produto_modelo', 'cor', 'condicao', 'code', 'estoque', 'fotos'])
    assert.equal(cons.querySelector('[data-campo="layout"]'), null, 'colunas paradas: sem a caixinha do Layout')
    // O Pedidos: as 30 colunas do registro, com a caixinha do Layout; Cliente, Total e CEP o servidor também corta (cadeado).
    // 17/12/2026: e a Previsão de entrega (fechada, nem o filtro nem a contagem dela seguem: services/pedidos_consulta.py).
    const ped = j().querySelector('[data-colunas-quadro="pedidos"] [data-tabela="pedidos"]')
    assert.match(t.texto(ped), /^PedidosMarcar todas·Limpartodas as 30 colunas à vista/)
    assert.deepEqual([...ped.querySelectorAll('input[data-coluna]')].map((c) => c.dataset.coluna).slice(0, 5), ['data', 'cliente', 'cep', 'plataforma', 'conta'])
    assert.ok(ped.querySelector('[data-campo="layout"]').checked)
    assert.equal(ped.querySelectorAll('[data-icone="Lock"]').length, 4)
    // 11/12/2026 (Eduardo: "tem que valer ali no cadastro onde eu tentei"): embaixo da caixinha da Pedidos, escrito, o
    // que ela decide — marcada e desmarcada; a mesma frase na dica do mouse.
    const legenda = () => ped.querySelector('[data-layout-legenda]')
    assert.equal(t.texto(legenda()), LEGENDA_PEDIDOS)
    assert.equal(ped.querySelector('[data-campo="layout"]').closest('label').title, LEGENDA_PEDIDOS)
    assert.equal(legenda().previousElementSibling, ped.querySelector('[data-campo="layout"]').closest('label'), 'logo abaixo da caixinha')
    await t.clicar(mov.querySelector('[data-coluna="saldo"]'))
    await t.clicar(cons.querySelector('[data-coluna="fotos"]'))
    await t.clicar(ped.querySelector('[data-coluna="cliente"]'))
    // 16/12/2026 (Eduardo: "no Monitorar tem filtros hoje, você esqueceu de colocar para mim poder marcar"): as opções
    // do Filtrar do Monitorar logo embaixo dele, todas marcadas; desmarcar uma não muda a conta das colunas.
    const opcoes = ped.querySelector('[data-opcoes-de="logistica"]')
    assert.equal(opcoes.previousElementSibling, ped.querySelector('[data-coluna="logistica"]').closest('label'), 'logo embaixo do Monitorar')
    assert.deepEqual([...opcoes.querySelectorAll('label')].map((l) => t.texto(l)), ['Problemas sem chamado', 'Problemas', 'Sem regra', 'Divergência', 'Correios parados', 'Monitorar'])
    assert.ok([...opcoes.querySelectorAll('input[data-opcao]')].every((c) => c.checked && !c.disabled))
    await t.clicar(opcoes.querySelector('[data-opcao="logistica:sem_regra"]'))
    assert.ok(!opcoes.querySelector('[data-opcao="logistica:sem_regra"]').checked)
    // Com o Monitorar desligado, as opções ficam apagadas (não valem sem a coluna); religado, voltam como estavam.
    await t.clicar(ped.querySelector('[data-coluna="logistica"]'))
    assert.ok([...opcoes.querySelectorAll('input[data-opcao]')].every((c) => c.disabled))
    await t.clicar(ped.querySelector('[data-coluna="logistica"]'))
    assert.deepEqual([...opcoes.querySelectorAll('input[data-opcao]')].filter((c) => !c.checked).map((c) => c.dataset.opcao), ['logistica:sem_regra'])
    await t.clicar(ped.querySelector('[data-campo="layout"]'))
    assert.ok(!ped.querySelector('[data-campo="layout"]').checked)
    assert.equal(t.texto(legenda()), LEGENDA_PEDIDOS, 'desmarcada, a legenda continua ali')
    assert.equal(t.texto(j().querySelector('[data-colunas-de="estoque_movimentacao"]')), '14 de 15 colunas')
    assert.equal(t.texto(j().querySelector('[data-colunas-de="estoque_produtos"]')), '5 de 6 colunas')
    assert.equal(t.texto(j().querySelector('[data-colunas-de="pedidos"]')), '29 de 30 colunas · sem Layout')
    await w.nome('Estoque')
    await salvar()
    assert.deepEqual(banco.grupos.find((g) => g.nome === 'Estoque').colunas, {
      estoque_movimentacao: { ocultas: ['saldo'], sem_layout: false }, estoque_produtos: { ocultas: ['fotos'], sem_layout: false },
      pedidos: { ocultas: ['cliente', 'logistica:sem_regra'], sem_layout: true },
    })
    // M-823: as duas caixinhas que saíram do cadastro de grupos continuam sem linha; o rótulo diz que saíram.
    for (const chave of SAIRAM_DOS_GRUPOS) {
      assert.match(CAN.RESOURCE_LABELS[chave], /\(saiu em 13\/12\/2026: o Gerente é só do administrador; não abre mais nada\)$/)
      assert.ok(!CAN.RESOURCES.includes(chave) && !LINHAS.some((l) => l.chave === chave), chave)
    }
    banco.grupos = banco.grupos.filter((g) => g.nome !== 'Estoque')
    await t.clicar('[data-acao="atualizar"]')

    // Excluir: grupo com pessoas é recusado com o motivo; vazio, sai.
    banco.grupos.push({ id: banco.proximo++, nome: 'Antigo', descricao: 'some da tela', permissoes: {}, membros: [] })
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.corpo(), [['', 'Antigo', '—'], ['', 'Vendas', 'israel, londres']])
    // A busca acha pelo grupo e pelo usuário; pela descrição, que saiu da tela, não.
    await t.digitar(t.$('[data-campo="busca"]'), 'isra')
    assert.deepEqual(t.corpo().map((l) => celula(l, 1)), ['Vendas'])
    await t.digitar(t.$('[data-campo="busca"]'), 'some da tela')
    assert.deepEqual(t.corpo(), [['Nenhuma linha']])
    await t.digitar(t.$('[data-campo="busca"]'), '')
    await w.abrirGrupo('Antigo')
    assert.equal(t.texto(j().querySelector('[data-grupo-usuarios]')), 'Nenhum usuário')
    await w.cancelar()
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
    // O "Filtrar" do Layout só nos Usuários.
    const comFiltro = t.$$('[data-menu-layout] [data-ordem-item]').filter((i) => [...i.querySelectorAll('button')].some((b) => t.texto(b) === 'Filtrar'))
    assert.deepEqual(comFiltro.map((i) => t.texto(i).replace(/\s*Filtrar$/, '')), ['Usuários'])
    // O Excel: só as duas colunas.
    await t.clicar('[data-acao="excel"]')
    assert.match(t.baixados[0], /^cadastros-usuarios-grupos-\d{4}-\d{2}-\d{2}\.csv$/)
    assert.equal((await t.blobs[0].text()).replace('﻿', ''), '"Grupo","Usuários"\n"Vendas","israel, londres"')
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
