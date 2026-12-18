// Run from apps/web: node tests/menu-configuracoes-integracoes.cjs
// Novos procedimentos 9 e 10 (17/11/2026):
// - Integrações (Integrações · Sincronizações · Alertas) e o Histórico saem do
//   menu (eram de Sistema) e viram a aba Integrações de Cadastros, com o
//   Histórico dentro: Cadastros › Integrações › Histórico.
// - Usuários (com Permissões e Tarefas) e Faturas saem do menu e viram abas de
//   Configurações: Configurações › Usuários e Configurações › Faturas.
//   08/12/2026: Usuários e Permissões saíram de Configurações e viraram Cadastros › Usuários e
//   Cadastros › Usuários grupos (só administrador); Tarefas ficou aba direta de Configurações.
//   09/12/2026 (Marco: "as tarefas que ficaram ali em configs também têm que se encaixar nessa
//   aba de usuários"): Tarefas virou a 3ª aba de Cadastros › Usuários; em Configurações, Faturas.
// As rotas não mudam (o padrão de lib/navGroups): o link antigo abre a página
// já no lugar novo, com as abas e o menu marcando o grupo. As permissões
// também não: as páginas têm o mesmo middleware de antes, e o teste monta o
// menu de verdade para cada perfil.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse } = require('vue/compiler-sfc')

const transpile = (src, module = ts.ModuleKind.CommonJS) =>
  ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module, esModuleInterop: true } }).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function loadLib(rel) {
  const exp = {}
  new Function('exports', 'require', transpile(ler(rel)))(exp, require)
  return exp
}
const nav = loadLib('../lib/navGroups.ts')
const v = { view: true }
const P = (o) => ({ status: 'active', ...o })
const ADMIN = P({ role: 'admin', historico: true, historico_threema: true })
const ADMIN_SEM_HISTORICO = P({ role: 'admin' })
// Como o jinshi em produção: vê Configurações e as três telas de Integrações.
const GESTOR = P({ role: 'user', permissions: { configuracoes: v, integracoes: v, sincronizacoes: v, alertas: v } })
const SO_ALERTAS = P({ role: 'user', permissions: { alertas: v } })
const COMUM = P({ role: 'user', permissions: { devolucoes: v } })
const OPERADOR = P({ role: 'user', stock_tags: ['sp'], permissions: { controle_estoque: v } })
const tos = (tabs) => tabs.map((t) => t.to)
const rotulos = (tabs) => tabs.map((t) => t.label)

// ═══════════════════════════════════════════════ lib/navGroups
{
  assert.equal(nav.TABS_SISTEMA, undefined, 'o grupo Sistema acabou')
  assert.deepEqual(rotulos(nav.TABS_INTEGRACOES), ['Integrações', 'Sincronizações', 'Alertas'])
  assert.deepEqual(nav.TABS_INTEGRACOES.map((t) => t.resource ?? t.soComChave),
    ['integracoes', 'sincronizacoes', 'alertas'], 'mesmas permissões de antes')
  // M-147 (28/11/2026): a primeira fileira de Cadastros em A–Z pelo nome da aba (localeCompare
  // pt-BR: "E-mails" antes de "Empresas"; "Integrações" entre "Imobilizado" e "Legendas").
  // M-148: Marcas, Redes Sociais, Produtos e Centro de custo saíram da primeira fileira (foram
  // para o grupo Cadastros; tests/cadastros-grupo-sfc.cjs trava a segunda fileira).
  // M-350 (03/12/2026): "Envios Threema" virou "Threema" e foi para o fim.
  // M-443 (04/12/2026): "Banco", só de administrador, em 1º.
  // M-496 (05/12/2026): a aba Segmentos saiu.
  // 08/12/2026: "Usuários" (as pessoas e os grupos de permissão), só de administrador, por último.
  // M-1068 (17/12/2026): "Banco" saiu da fileira: virou Cadastros › Cadastros › Financeiro › Conta
  // financeira (tests/cadastros-grupo-sfc.cjs); /bancos leva para lá.
  assert.deepEqual(rotulos(nav.TABS_CADASTROS), [
    'Cadastros', 'Contabilidade', 'Contas', 'Empresas', 'Imobilizado',
    'Integrações', 'Legendas', 'Threema', 'Usuários',
  ], 'Cadastros em ordem alfabética (M-755: E-mails virou Cadastros › Atendimento › E-mails)')
  const aba = (label) => nav.TABS_CADASTROS.find((t) => t.label === label)
  const [envios, integracoes, cadastrosAba] = ['Threema', 'Integrações', 'Cadastros'].map(aba)
  assert.equal(integracoes.abas, nav.TABS_INTEGRACOES)
  assert.equal(integracoes.to, '/integrations')
  // M-148: a aba Cadastros virou grupo, como Integrações.
  assert.equal(cadastrosAba.abas, nav.TABS_CADASTROS_GRUPO)
  // Envios Threema (tarefa 16) e Banco (M-443): só para admin.
  // M-968: a Threema virou grupo (Threema | Envios).
  assert.deepEqual([envios.to, envios.abas], ['/envios-threema', nav.TABS_THREEMA])
  assert.equal(aba('Banco'), undefined, 'M-1068: a aba Banco saiu da fileira')
  // Quem vê só parte das abas: as dele, em A–Z entre si.
  const parcial = P({ role: 'user', permissions: { segmentos: v, empresa: v, cadastro: v, email_padroes: v } })
  // M-496: a permissão `segmentos` continua, mas não abre aba nenhuma.
  // M-755: E-mails virou Cadastros › Atendimento › E-mails; Celular/E-mail/Servidor (cadastro) subiram para a aba Contas.
  // M-857 (13/12/2026): a E-mails saiu (está na janela do e-mail da Marcas x sites): só `email_padroes`
  // não abre mais a aba Cadastros.
  // Prévia 176 (M-995, 17/12/2026, dono: "Caixinha ou responsável"): o Imobilizado é de quem tem a caixinha ou
  // responde por algum bem (`imobilizado_responsavel` do /me).
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CADASTROS, parcial)), ['Contas', 'Empresas'])
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CADASTROS, { ...parcial, imobilizado_responsavel: true })), ['Contas', 'Empresas', 'Imobilizado'])
  // M-148: a aba Cadastros leva à primeira sub-aba que a pessoa vê (admin: Centro de custo).
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_CADASTROS, ADMIN)).slice(0, 2), ['/cadastros/centro-custo', '/emissao-servico'])
  assert.equal(nav.destinoDoGrupo(nav.TABS_CADASTROS, ADMIN), '/cadastros/centro-custo', 'admin: começa em Cadastros')
  assert.ok(!tos(nav.allowedTabs(nav.TABS_CADASTROS, parcial)).includes('/email-padroes'), 'M-857: sem a aba E-mails')
  assert.equal(nav.allowedTabs(nav.TABS_CADASTROS, parcial)[0].to, '/cadastros/lojas-celular', 'M-755: só com `cadastro`, Contas leva a Celular')
  // As outras fileiras seguem na ordem escrita (não são deste pedido).
  assert.deepEqual(rotulos(nav.TABS_NF), ['Faturador', 'Faturamento NF'])
  assert.ok(tos(nav.allowedTabs(nav.TABS_CADASTROS, ADMIN)).includes('/envios-threema'))
  for (const u of [ADMIN_SEM_HISTORICO]) assert.ok(tos(nav.allowedTabs(nav.TABS_CADASTROS, u)).includes('/envios-threema'))
  for (const u of [GESTOR, SO_ALERTAS, COMUM, OPERADOR]) {
    assert.ok(!tos(nav.allowedTabs(nav.TABS_CADASTROS, u)).includes('/envios-threema'), 'só admin vê Threema')
    assert.ok(!rotulos(nav.allowedTabs(nav.TABS_CADASTROS, u)).includes('Threema'), 'só admin vê Threema')
    assert.ok(!rotulos(nav.allowedTabs(nav.TABS_CADASTROS, u)).includes('Banco'), 'só admin vê Banco')
    assert.ok(!rotulos(nav.allowedTabs(nav.TABS_CADASTROS, u)).includes('Usuários'), 'só admin vê Usuários')
  }
  // M-350: a fileira que o admin vê, com Threema no fim (e, desde a M-443, Banco em 1º; desde
  // 08/12/2026, Usuários depois de Threema).
  for (const u of [ADMIN, ADMIN_SEM_HISTORICO]) {
    assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_CADASTROS, u)), [
      'Cadastros', 'Contabilidade', 'Contas', 'Empresas', 'Imobilizado',
      'Integrações', 'Legendas', 'Threema', 'Usuários',
    ], 'admin: Threema e Usuários no fim (M-755: sem E-mails)')
  }
  assert.deepEqual(rotulos(nav.TABS_CONFIGURACOES), ['Configurações'])
  const [cfg] = nav.TABS_CONFIGURACOES
  assert.equal(cfg.resource, 'configuracoes')
  // 09/12/2026: Tarefas é a 3ª aba de Cadastros › Usuários. Só de admin NA BARRA (a tela é de
  // todos: quem não é admin tem o item próprio no menu).
  assert.deepEqual(rotulos(nav.TABS_USUARIOS), ['Usuários', 'Grupos', 'Tarefas', 'Histórico'])
  const tar = nav.TABS_USUARIOS[2]
  assert.ok(tar.adminOnly && tar.to === '/tarefas' && !tar.abas, 'Tarefas: aba de dentro de Usuários')
  assert.ok(nav.TABS_CONFIGURACOES.every((t) => !t.abas), 'a fileira Usuários › Permissões › Tarefas saiu de Configurações')
  const abaUsuarios = nav.TABS_CADASTROS.find((t) => t.label === 'Usuários')
  assert.deepEqual(nav.tabRoutes(abaUsuarios), ['/usuarios', '/usuarios-grupos', '/tarefas', '/usuarios-historico'])
  assert.deepEqual(nav.tabPontos(abaUsuarios), ['tarefas'], 'a bolinha das tarefas sobe para a aba Usuários')
  assert.deepEqual(nav.tabRoutes(tar), ['/tarefas'])
  assert.deepEqual(nav.tabPontos(tar), ['tarefas'])

  // Abas de Configurações por perfil.
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_CONFIGURACOES, ADMIN)), ['/configuracoes'])
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_CONFIGURACOES, GESTOR)), ['/configuracoes'])
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_USUARIOS, ADMIN)), ['/usuarios', '/usuarios-grupos', '/tarefas', '/usuarios-historico'])
  // M-967: o Histórico vem da chave do /me, para administrador ou não.
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_USUARIOS, ADMIN_SEM_HISTORICO)), ['/usuarios', '/usuarios-grupos', '/tarefas'])
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_USUARIOS, { ...GESTOR, historico: true })), ['/usuarios-historico'])
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_USUARIOS, GESTOR)), [], 'quem não é admin não vê Tarefas na barra (tem o item do menu)')
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_CONFIGURACOES, COMUM)), [])
  // M-968: o Histórico saiu de Integrações, com ou sem a chave do /me.
  for (const u of [ADMIN, ADMIN_SEM_HISTORICO, GESTOR, { ...GESTOR, historico: true }]) assert.deepEqual(tos(nav.allowedTabs(nav.TABS_INTEGRACOES, u)), ['/integrations', '/sincronizacoes', '/alertas'])
  // M-968: Threema | Envios; os envios só para quem está na lista "Quem pode ver", não pelo grupo.
  assert.deepEqual(rotulos(nav.TABS_THREEMA), ['Threema', 'Envios'])
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_THREEMA, ADMIN)), ['/envios-threema', '/threema-envios'])
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_THREEMA, { ...ADMIN_SEM_HISTORICO, historico: true })), ['/envios-threema'])
  assert.deepEqual(tos(nav.allowedTabs(nav.TABS_THREEMA, { ...GESTOR, historico: true })), [])
  const threemaDe = (u) => nav.allowedTabs(nav.TABS_CADASTROS, u).find((t) => t.label === 'Threema')
  assert.equal(threemaDe(ADMIN).to, '/envios-threema')
  assert.equal(threemaDe({ ...GESTOR, historico: true }), undefined)
  // A aba Integrações de Cadastros: só para quem vê alguma de dentro, levando à primeira.
  const integDe = (u) => nav.allowedTabs(nav.TABS_CADASTROS, u).find((t) => t.label === 'Integrações')
  assert.equal(integDe(ADMIN).to, '/integrations')
  assert.equal(integDe(SO_ALERTAS).to, '/alertas', 'quem só vê Alertas cai nos Alertas')
  assert.equal(integDe(COMUM), undefined, 'sem nenhuma das telas, sem a aba')
  assert.equal(integDe(P({ role: 'user', historico: true })), undefined, 'só o Histórico não abre mais Integrações')
}

// ═══════════════════════════════════════════════ menu lateral (AppSidebar de verdade)
function montarMenu(user, { rota = '/', tarefas = 0, contas = 0, abasCadastros = nav.TABS_CADASTROS } = {}) {
  const { descriptor } = parse(ler('../components/AppSidebar.vue'))
  let src = descriptor.scriptSetup.content
  const icones = src.match(/import\s*\{([^}]*)\}\s*from\s*'lucide-vue-next'/)[1].split(',').map((s) => s.trim()).filter(Boolean)
  assert.match(src, /import \{ allowedTabs, destinoDoGrupo, tabRoutes, TABS_CADASTROS, TABS_CONFIGURACOES, TABS_CONTAS, TABS_NF \} from '~\/lib\/navGroups'/)
  src = src.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '').replace(/import\.meta\.client/g, 'false')
  // O watch do usuário zera as contagens ao montar; elas chegam depois (o poll).
  const estado = { 'davinci.pendentes.tarefas': Vue.ref(0), 'davinci.pendentes.contas': Vue.ref(0) }
  const params = {
    computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {}, onScopeDispose: () => {},
    ...nav, TABS_CADASTROS: abasCadastros, useState: (k, ini) => estado[k] ?? Vue.ref(ini()),
    defineProps: () => ({}), withDefaults: (p, d) => ({ ...d, ...p, collapsed: false }), defineEmits: () => () => {},
    useAuthStore: () => ({ user, isAdmin: user.role === 'admin' }), useRoute: () => ({ path: rota }),
    useRuntimeConfig: () => ({ public: { enableMarketing: false } }), useApi: () => ({ api: async () => ({ count: 0 }) }),
  }
  for (const n of icones) params[n] = {}
  const nomes = Object.keys(params)
  const m = new Function(...nomes, transpile(src, ts.ModuleKind.ESNext) + '\nreturn { visibleSections, isActive, pontoDe }')(
    ...nomes.map((n) => params[n]))
  estado['davinci.pendentes.tarefas'].value = tarefas
  estado['davinci.pendentes.contas'].value = contas
  return m
}
const secao = (m, label) => m.visibleSections.value.find((s) => s.label === label)
const itens = (m, label) => (secao(m, label)?.items ?? []).map((i) => i.label)
const rotas = (m) => m.visibleSections.value.flatMap((s) => s.items.map((i) => i.to))
{
  for (const u of [ADMIN, ADMIN_SEM_HISTORICO, GESTOR, SO_ALERTAS, COMUM]) {
    // Prévia 176 (M-995): com o Imobilizado (o responsável por um bem), como todos tinham antes: Cadastros com mais de
    // uma aba. Sem ele, quem só vê Integrações fica com uma aba só e o item leva o nome dela (abaixo).
    const m = montarMenu(u.role === 'admin' ? u : { ...u, imobilizado_responsavel: true })
    for (const r of ['/integrations', '/sincronizacoes', '/alertas', '/usuarios-historico', '/threema-envios', '/users', '/faturas', '/permissoes', '/usuarios', '/usuarios-grupos', '/cadastros/usuarios', '/cadastros/usuarios-grupos']) {
      assert.ok(!rotas(m).includes(r), `${r} não é mais item do menu`)
    }
    for (const s of ['Sistema', 'Admin', 'Pós-venda']) assert.equal(secao(m, s), undefined, `M-960: ${s} saiu`)
  }
  // Cadastros agrupa Integrações e Usuários, incluindo Tarefas.
  const adm = montarMenu(ADMIN)
  // Prévia 176 (M-993, 17/12/2026): o Controle de Estoque não abre mais o Faturador; só a caixinha nf_faturador.
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_NF, OPERADOR)), [])
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_NF, COMUM)), [])
  assert.deepEqual(rotulos(nav.allowedTabs(nav.TABS_NF, P({ role: 'user', permissions: { nf_faturamento: v } }))), ['Faturamento NF'])
  assert.equal(secao(adm, 'Cadastro').items.find((i) => i.to === '/nf-cadastros')?.label, 'Faturador')
  // M-960 (16/12/2026): Configurações foi de Admin para Retirar, só do administrador.
  const cfgItem = secao(adm, 'Retirar').items.find((i) => i.label === 'Configurações')
  assert.equal(cfgItem.to, '/configuracoes')
  assert.deepEqual(cfgItem.match, ['/configuracoes'])
  const cad = secao(adm, 'Cadastro').items.find((i) => i.label === 'Cadastros')
  // M-147: o item abre a primeira aba em A–Z que a pessoa vê (era Empresas; agora Cadastros).
  // M-148: a aba Cadastros é grupo — o item abre a primeira sub-aba dela (admin: Centro de custo).
  assert.equal(cad.to, '/cadastros/centro-custo')
  // M-442: com uma aba só de administrador antes de Cadastros em A–Z, o item continua abrindo
  // Centro de custo; quem não a vê segue na primeira aba que vê.
  const abasCadastros = nav.abasEmOrdemAZ([...nav.TABS_CADASTROS, { to: '/aba-de-mentira', label: 'Aba de mentira', adminOnly: true }])
  assert.equal(abasCadastros[0].to, '/aba-de-mentira')
  const itemCadastros = (u) => secao(montarMenu(u, { abasCadastros }), 'Cadastro').items[0]
  assert.equal(itemCadastros(ADMIN).to, '/cadastros/centro-custo')
  assert.ok(itemCadastros(ADMIN).match.includes('/aba-de-mentira'), 'a aba nova acende o item')
  assert.equal(itemCadastros(P({ role: 'user', permissions: { cadastro_produtos: v, lojas_info: v } })).to, '/cadastros/centro-custo')
  assert.equal(itemCadastros(P({ role: 'user', permissions: { lojas_info: v, empresa: v } })).to, '/store-info')
  for (const r of ['/integrations', '/sincronizacoes', '/alertas', '/usuarios-historico', '/threema-envios']) assert.ok(cad.match.includes(r), `Cadastros marcado em ${r}`)
  for (const t of nav.TABS_CADASTROS_GRUPO) assert.ok(cad.match.includes(t.to), `Cadastros marcado em ${t.to}`)

  // Marcação do item certo em cada página.
  const ativo = (u, rota) => {
    const m = montarMenu(u, { rota })
    return m.visibleSections.value.flatMap((s) => s.items).filter((i) => m.isActive(i)).map((i) => i.label)
  }
  for (const r of ['/usuarios-historico', '/threema-envios']) assert.deepEqual(ativo(ADMIN, r), ['Cadastros'])
  // M-148: o item Cadastros fica marcado em todas as sub-abas do grupo Cadastros.
  for (const t of nav.TABS_CADASTROS_GRUPO) assert.deepEqual(ativo(ADMIN, t.to), ['Cadastros'], t.to)
  assert.deepEqual(ativo(ADMIN, '/envios-threema'), ['Cadastros'], 'Threema marca o item Cadastros do menu')
  // M-1068: a aba Banco virou Cadastros › Cadastros › Financeiro › Conta financeira.
  assert.deepEqual(ativo(ADMIN, '/cadastros/financeiro-conta-financeira'), ['Cadastros'], 'Conta financeira também')
  assert.deepEqual(ativo(ADMIN, '/sincronizacoes'), ['Cadastros'])
  // M-727: um item só, "Contas", no lugar de Contas a pagar e Contas a receber; marcado nas abas.
  // M-800: o item abre o Gerente. M-805: o item Consórcio saiu (é a aba Consórcio da Contas, que
  // marca o item Contas); para o administrador, Financeiro fica Valuation e Contas.
  for (const caminho of ['/financeiro/contas/gerente', '/financeiro/contas/consorcio', '/financeiro/contas/pagar', '/financeiro/contas/receber']) {
    assert.deepEqual(ativo(ADMIN, caminho), ['Contas'], caminho)
  }
  assert.deepEqual(itens(adm, 'Financeiro'), ['Valuation', 'Contas', 'Conciliação'])
  const contasAdm = secao(adm, 'Financeiro').items.find((i) => i.label === 'Contas')
  assert.equal(contasAdm.to, '/financeiro/contas/gerente', 'M-800: abre no Gerente')
  assert.deepEqual(contasAdm.match, ['/financeiro/contas'])
  assert.ok(!rotas(adm).includes('/financeiro/consorcio'), 'M-805: sem o item Consórcio')
  assert.ok(!itens(adm, 'Financeiro').some((i) => /^Contas a /.test(i)), 'Contas a pagar e Contas a receber saíram')
  assert.equal(adm.pontoDe(contasAdm), null)
  assert.equal(montarMenu(ADMIN, { contas: 3 }).pontoDe(contasAdm), '3 contas vencendo', 'a bolinha do administrador')
  assert.equal(secao(montarMenu(GESTOR), 'Financeiro'), undefined, 'sem o Consórcio: nada do Financeiro')
  // M-805: quem não é administrador e tem o Consórcio "ver" vê o item Contas (sem bolinha), que abre
  // a aba Consórcio; quem só tem "editar"/"excluir" sem "ver" não (a régua de sempre: view).
  const consorcio = P({ role: 'user', permissions: { financeiro_consorcio: { view: true, edit: true, delete: true } } })
  const mc = montarMenu(consorcio, { contas: 3 })
  assert.deepEqual(itens(mc, 'Financeiro'), ['Contas'])
  const contasConsorcio = secao(mc, 'Financeiro').items[0]
  assert.equal(contasConsorcio.to, '/financeiro/contas/consorcio')
  assert.equal(mc.pontoDe(contasConsorcio), null, 'sem bolinha (as contas vencendo são do administrador)')
  assert.deepEqual(ativo(consorcio, '/financeiro/contas/consorcio'), ['Contas'])
  assert.equal(secao(montarMenu(P({ role: 'user', permissions: { financeiro_consorcio: { edit: true } } })), 'Financeiro'), undefined)
  // M-974: com a caixinha da Pagar (grupo), o item Contas abre a Pagar e tem a bolinha das contas
  // vencendo; só a Receber: abre a Receber, sem bolinha. Sem o "ver" (true de verdade), nada.
  const pagar = P({ role: 'user', permissions: { financeiro_pagar: { view: true } } })
  const mp = montarMenu(pagar, { contas: 3 })
  assert.deepEqual(itens(mp, 'Financeiro'), ['Contas'])
  assert.equal(secao(mp, 'Financeiro').items[0].to, '/financeiro/contas/pagar')
  assert.equal(mp.pontoDe(secao(mp, 'Financeiro').items[0]), '3 contas vencendo', 'a bolinha de quem vê a Pagar')
  assert.deepEqual(ativo(pagar, '/financeiro/contas/pagar'), ['Contas'])
  const receber = montarMenu(P({ role: 'user', permissions: { financeiro_receber: { view: true } } }), { contas: 3 })
  assert.equal(secao(receber, 'Financeiro').items[0].to, '/financeiro/contas/receber')
  assert.equal(receber.pontoDe(secao(receber, 'Financeiro').items[0]), null, 'a Receber não tem bolinha')
  for (const view of ['true', false]) {
    assert.equal(secao(montarMenu(P({ role: 'user', permissions: { financeiro_pagar: { view } } })), 'Financeiro'), undefined, `view ${view}`)
  }
  assert.deepEqual(ativo(ADMIN, '/usuarios'), ['Cadastros'], 'Usuários marca o item Cadastros')
  assert.deepEqual(ativo(ADMIN, '/usuarios-grupos'), ['Cadastros'])
  assert.deepEqual(ativo(ADMIN, '/tarefas'), ['Cadastros'], 'Tarefas (09/12/2026) marca o item Cadastros do administrador')
  // M-967: com o Histórico pelo grupo, a pessoa ganha a aba Usuários só com ele; as Tarefas seguem no item delas.
  assert.deepEqual(ativo({ ...GESTOR, historico: true }, '/usuarios-historico'), ['Cadastros'])
  assert.deepEqual(ativo({ ...GESTOR, historico: true }, '/tarefas'), ['Tarefas'])
  assert.deepEqual(ativo(GESTOR, '/tarefas'), ['Tarefas'], 'quem não é admin: só o item Tarefas, nem Configurações nem Cadastros')
  // Prévia 176 (M-995): sem o Imobilizado, Integrações é a única aba de Cadastros do GESTOR e dá o nome ao item (a
  // regra do groupItem: uma aba só, o nome da página); respondendo por um bem, volta a ser Cadastros.
  assert.deepEqual(ativo(GESTOR, '/alertas'), ['Integrações'])
  assert.equal(secao(montarMenu(GESTOR), 'Cadastro').items.find((i) => i.label === 'Integrações').to, '/integrations')
  assert.deepEqual(ativo({ ...GESTOR, imobilizado_responsavel: true }, '/alertas'), ['Cadastros'])

  // Quem não é admin: Tarefas no fim, sem título (M-960: Configurações é só do administrador).
  const com = montarMenu(COMUM)
  for (const m of [montarMenu(GESTOR), com]) {
    assert.deepEqual(m.visibleSections.value.at(-1).items.map((i) => i.label), ['Tarefas'])
    assert.ok(!rotas(m).includes('/configuracoes'))
  }
  // Prévia 176 (M-995): sem a caixinha e sem bem, nem o Imobilizado; a seção Cadastro, vazia, some. Respondendo por
  // um bem, o item é o Imobilizado.
  assert.equal(secao(com, 'Cadastro'), undefined, 'sem nenhuma aba de Cadastros, sem a seção')
  assert.deepEqual(itens(montarMenu({ ...COMUM, imobilizado_responsavel: true }), 'Cadastro'), ['Imobilizado'], 'o responsável: só o Imobilizado')
  // 11/12/2026: o item Controle de Estoque saiu do menu de todos e o Faturador (Upload NF) saiu do menu do operador de
  // estoque (tests/pagina-inicial-tarefas.cjs): sobra o Pedidos.
  assert.deepEqual(montarMenu(OPERADOR).visibleSections.value.flatMap((s) => s.items.map((i) => i.to)), ['/erp-pedidos'])

  // M-117: "Dashboard" e "Primeiros passos" saíram do menu; ele começa em Operação, sem bloco sem título
  // no alto (M-960: só o das Tarefas, no fim, não tem título).
  for (const u of [ADMIN, GESTOR, COMUM]) {
    const m = montarMenu(u)
    for (const r of ['/', '/onboarding']) assert.ok(!rotas(m).includes(r), `${r} não é mais item do menu`)
    const labels = m.visibleSections.value.flatMap((s) => s.items.map((i) => i.label))
    assert.ok(!labels.includes('Dashboard') && !labels.includes('Primeiros passos'))
    assert.ok(m.visibleSections.value.every((s) => s.label || s.items[0].to === '/tarefas'), 'nenhum outro bloco sem título')
    assert.equal(m.visibleSections.value[0].label, 'Operação')
  }
  assert.doesNotMatch(ler('../components/AppSidebar.vue'), /\b(LayoutDashboard|Rocket)\b/, 'os ícones sem uso saíram do import')

  // Cada aviso acompanha o item correspondente.
  const comPend = montarMenu(ADMIN, { tarefas: 2, contas: 1 })
  for (const i of secao(comPend, 'Retirar').items) assert.equal(comPend.pontoDe(i), null, i.label)
  assert.equal(comPend.pontoDe(secao(comPend, 'Cadastro').items[0]), '2 tarefas pendentes')
  const so1 = montarMenu(ADMIN, { contas: 1 })
  assert.equal(so1.pontoDe(secao(so1, 'Financeiro').items.find(i => i.label === 'Contas')), '1 conta vencendo', 'M-727: a bolinha passa para o Contas')
  const so3 = montarMenu(ADMIN, { contas: 3 })
  assert.equal(so3.pontoDe(secao(so3, 'Financeiro').items.find(i => i.label === 'Contas')), '3 contas vencendo')
  const gesPend = montarMenu(GESTOR, { tarefas: 1, contas: 3 })
  assert.equal(gesPend.pontoDe(gesPend.visibleSections.value.at(-1).items[0]), '1 tarefa pendente')
}

// ═══════════════════════════════════════════════ RouteTabs (abas de dentro, marcação e bolinha)
{
  const { descriptor } = parse(ler('../components/RouteTabs.vue'))
  const src = descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
  const montar = (tabs, user, rota, pend = {}) => {
    const params = {
      computed: Vue.computed, ...nav, defineProps: () => ({ tabs }),
      useAuthStore: () => ({ user }), useRoute: () => ({ path: rota }),
      useState: (k) => Vue.ref(pend[k.split('.').at(-1)] ?? 0),
    }
    const nomes = Object.keys(params)
    return new Function(...nomes, transpile(src, ts.ModuleKind.ESNext) + '\nreturn { visible, isActive, temPonto }')(
      ...nomes.map((n) => params[n]))
  }
  // Em /envios-threema só a aba delas acende (não a aba Cadastros, que acende em /cadastros/*). M-1068: a
  // Conta financeira (era a aba Banco, /bancos) está em /cadastros/*: acende a aba Cadastros.
  for (const [rota, label] of [['/envios-threema', 'Threema'], ['/threema-envios', 'Threema'], ['/usuarios-historico', 'Usuários'], ['/cadastros/financeiro-conta-financeira', 'Cadastros']]) {
    const m = montar(nav.TABS_CADASTROS, ADMIN, rota)
    assert.deepEqual(m.visible.value.filter((t) => m.isActive(t)).map((t) => t.label), [label])
  }
  const c = montar(nav.TABS_CADASTROS, ADMIN, '/alertas')
  const integ = c.visible.value.find((t) => t.label === 'Integrações')
  assert.ok(c.isActive(integ), 'em /alertas a aba Integrações de Cadastros fica marcada')
  assert.ok(!c.isActive(c.visible.value.find((t) => t.label === 'Cadastros')))
  // M-148: a aba Cadastros (grupo) fica marcada em todas as sub-abas, e só ela.
  for (const sub of nav.TABS_CADASTROS_GRUPO) {
    const m = montar(nav.TABS_CADASTROS, ADMIN, sub.to)
    assert.deepEqual(m.visible.value.filter((t) => m.isActive(t)).map((t) => t.label), ['Cadastros'], sub.to)
  }
  // 09/12/2026: em /tarefas a aba Usuários de Cadastros fica marcada, com a bolinha das tarefas, e
  // na fileira de dentro, a aba Tarefas.
  const s = montar(nav.TABS_CADASTROS, ADMIN, '/tarefas', { tarefas: 3 })
  const abaUsu = s.visible.value.find((t) => t.label === 'Usuários')
  assert.deepEqual(s.visible.value.filter((t) => s.isActive(t)).map((t) => t.label), ['Usuários'])
  assert.ok(s.temPonto(abaUsu), 'a bolinha das tarefas na aba Usuários')
  const dentro = montar(nav.TABS_USUARIOS, ADMIN, '/tarefas', { tarefas: 3 })
  const [usu, gru, tar] = dentro.visible.value
  assert.ok(dentro.isActive(tar) && !dentro.isActive(usu) && !dentro.isActive(gru), 'Tarefas é a 3ª aba de Usuários')
  assert.ok(dentro.temPonto(tar) && !dentro.temPonto(usu) && !dentro.temPonto(gru))
  const semTarefa = montar(nav.TABS_CONFIGURACOES, ADMIN, '/configuracoes', { tarefas: 3 })
  assert.ok(semTarefa.visible.value.every((t) => !semTarefa.temPonto(t)), 'Configurações não tem mais a bolinha das tarefas')
  assert.equal(montar(nav.TABS_CONFIGURACOES, GESTOR, '/configuracoes').visible.value.length, 1, 'uma aba só: a barra não aparece')
  // M-692: com `mesmoComUma` (só as fileiras de Cadastros) aparece com uma; sem ela, como sempre.
  assert.match(descriptor.template.content, /<nav\s+v-if="visible\.length > \(props\.mesmoComUma \? 0 : 1\)"/)
}

// ═══════════════════════════════════════════════ páginas: barras de abas e a MESMA trava de antes
{
  const pagina = (rel) => ler(`../pages/${rel}`)
  // M-417 (03/12/2026): a 1ª fileira vem do topo de Cadastros; embaixo, Integrações.
  for (const p of ['pages/integrations.vue', 'components/IntegracoesTopo.vue']) {
    assert.match(pagina(`../${p}`), /<CadastrosTopo[^>]*>\s*<RouteTabs :tabs="TABS_INTEGRACOES" sub \/>/, `${p}: Cadastros e, embaixo, Integrações`)
  }
  for (const p of ['sincronizacoes.vue', 'alertas.vue']) assert.match(pagina(p), /<IntegracoesTopo\s+titulo="/, p)
  {
    const p = 'configuracoes.vue'
    assert.match(pagina(p), /<RouteTabs :tabs="TABS_CONFIGURACOES" \/>/, p)
    assert.doesNotMatch(pagina(p), /TABS_USUARIOS/, `${p}: sem a fileira de Usuários`)
  }
  // 09/12/2026: Tarefas no topo de Cadastros, na fileira de Usuários, só para o administrador (os
  // outros seguem sem barra, com o título da página).
  assert.match(pagina('tarefas.vue'), /<CadastrosTopo v-if="isAdmin"><RouteTabs :tabs="TABS_USUARIOS" sub \/><\/CadastrosTopo>/)
  assert.match(pagina('tarefas.vue'), /<h1 v-if="!isAdmin" [^>]*>Tarefas<\/h1>/)
  assert.doesNotMatch(pagina('tarefas.vue'), /TABS_CONFIGURACOES/)
  // 08/12/2026: as duas telas no topo de Cadastros, só de admin: a aba Usuários da primeira fileira
  // e, embaixo, a fileira de dentro dela (Usuários · Grupos), como Integrações. Os
  // endereços de antes levam a elas.
  for (const p of ['cadastro-usuarios.vue', 'cadastro-usuarios-grupos.vue']) {
    assert.match(pagina(p), /<CadastrosTopo>\s*<RouteTabs :tabs="TABS_USUARIOS" sub \/>/, p)
    assert.doesNotMatch(pagina(p), /CadastrosSubAbas/, p)
    assert.match(pagina(p), /definePageMeta\(\{\s*path: '\/usuarios(-grupos)?',\s*middleware: \['admin'\],\s*\}\)/, p)
  }
  for (const p of ['users/index.vue', 'permissoes.vue']) assert.equal(fs.existsSync(path.resolve(__dirname, '../pages', p)), false, `${p} saiu`)
  const regras = ler('../nuxt.config.ts')
  assert.match(regras, /'\/users': \{ redirect: '\/usuarios' \},/)
  assert.match(regras, /'\/permissoes': \{ redirect: '\/usuarios-grupos' \},/)
  assert.match(regras, /'\/cadastros\/usuarios': \{ redirect: '\/usuarios' \},/)
  assert.match(regras, /'\/cadastros\/usuarios-grupos': \{ redirect: '\/usuarios-grupos' \},/)
  assert.match(pagina('users/[id].vue'), /navigateTo\(\s*\{ path: '\/usuarios', query: \{ editar: String\(to\.params\.id\) \} \},\s*\{ replace: true \},\s*\)/)
  // Permissões das páginas: as mesmas de antes.
  // M-727: /faturas e os dois endereços antigos levam à aba certa de Financeiro › Contas.
  assert.match(pagina('faturas.vue'), /\/financeiro\/contas\/pagar/)
  assert.match(pagina('financeiro/contas-a-pagar.vue'), /\/financeiro\/contas\/pagar/)
  assert.match(pagina('financeiro/contas-a-receber.vue'), /\/financeiro\/contas\/receber/)
  // M-974: Pagar e Receber também pelos grupos: sem o 'admin' antes de levar (a Contas confere a
  // caixinha no middleware dela, como no endereço antigo do Consórcio); só o redirecionamento.
  for (const p of ['faturas.vue', 'financeiro/contas-a-pagar.vue', 'financeiro/contas-a-receber.vue', 'financeiro/consorcio.vue']) {
    assert.doesNotMatch(pagina(p), /'admin'/, `${p}: sem o middleware 'admin'`)
    assert.match(pagina(p), /middleware:\s*\[\s*to => navigateTo\(\{ path: '\/financeiro\/contas\/(pagar|receber|consorcio)', query: to\.query, hash: to\.hash \}, \{ replace: true \}\),\s*\]/, p)
    assert.doesNotMatch(pagina(p), /TABS_CONFIGURACOES/)
  }
  // M-805: a Contas confere quem entra no middleware dela (administrador: tudo; com o Consórcio "ver":
  // só a aba Consórcio; os outros: 403): tests/contas-consorcio-m805.cjs roda o middleware de verdade.
  assert.doesNotMatch(pagina('financeiro/contas.vue'), /TABS_CONFIGURACOES/)
  assert.match(pagina('envios-threema.vue'), /definePageMeta\(\{ middleware: \['admin'\] \}\)/)
  // M-1068: a aba Banco virou Cadastros › Cadastros › Financeiro › Conta financeira, só administrador.
  assert.match(pagina('cadastro-conta-financeira.vue'), /definePageMeta\(\{\s*path: '\/cadastros\/financeiro-conta-financeira',\s*middleware: \['admin'\],\s*\}\)/)
  assert.match(pagina('envios-threema.vue'), /<CadastrosTopo>/, 'M-416: a 1ª fileira vem do topo de Cadastros')
  assert.match(pagina('configuracoes.vue'), /permission: \{ resource: 'configuracoes', action: 'view' \}/)
  assert.match(pagina('integrations.vue'), /permission: \{ resource: 'integracoes', action: 'view' \}/)
  assert.match(pagina('sincronizacoes.vue'), /permission: \{ resource: 'sincronizacoes', action: 'view' \}/)
  assert.match(pagina('alertas.vue'), /permission: \{ resource: 'alertas', action: 'view' \}/)
  assert.match(pagina('usuarios-historico.vue'), /if \(auth\.user\?\.historico !== true\) \{\s*\/\/ Mesma mensagem do Nuxt para rota inexistente\./)
  assert.doesNotMatch(pagina('tarefas.vue'), /definePageMeta/, 'Tarefas continua aberta a todos (cada um vê as suas)')
  assert.match(pagina('ouvidoria/robos.vue'), />Cadastros › Integrações<\/NuxtLink>/)
}

// ═══════════════════════════════════════════════ tela de Permissões e nomes do Histórico
{
  const can = new Function('exports', 'require', 'useAuthStore', transpile(ler('../composables/useCan.ts')))
  const exp = {}
  can(exp, require, () => ({ user: null }))
  assert.equal(exp.RESOURCE_GROUPS.find((g) => g.label === 'Sistema'), undefined)
  const cadastros = exp.RESOURCE_GROUPS.find((g) => g.label === 'Cadastros').resources
  // M-29: `cadastro_produtos` (a aba Produtos, depois de Integrações). Prévia 176 (M-994, 17/12/2026):
  // `cadastro_atendimento` (Cadastros › Atendimento › Contas) logo depois, fechando o grupo.
  assert.deepEqual(cadastros.slice(-6), ['integracoes', 'sincronizacoes', 'alertas', 'sync_logs', 'cadastro_produtos', 'cadastro_atendimento'])
  assert.deepEqual(exp.RESOURCE_GROUPS.find((g) => g.label === 'Admin').resources, ['usuarios', 'usuarios_historico', 'permissoes', 'configuracoes'])

  const nomes = fs.readFileSync(path.resolve(__dirname, '../../api/app/historico/nomes.py'), 'utf8')
  for (const [rota, nome] of [
    ['/historico', 'Cadastros › Usuários › Histórico'], ['/users', 'Cadastros › Usuários'], ['/permissoes', 'Cadastros › Usuários › Grupos'],
    ['/usuarios', 'Cadastros › Usuários'], ['/usuarios-grupos', 'Cadastros › Usuários › Grupos'],
    ['/cadastros/usuarios', 'Cadastros › Usuários'], ['/cadastros/usuarios-grupos', 'Cadastros › Usuários › Grupos'],
    ['/api/acesso/grupos', 'Cadastros › Usuários › Grupos'],
    ['/faturas', 'Financeiro › Contas › Pagar'], ['/configuracoes', 'Configurações'], ['/api/historico', 'Cadastros › Usuários › Histórico'],
    ['/api/users', 'Cadastros › Usuários'], ['/api/financeiro/contas/pagar', 'Financeiro › Contas › Pagar'], ['/api/settings', 'Configurações'],
    ['/envios-threema', 'Cadastros › Threema'], ['/api/threema', 'Cadastros › Threema'],
  ]) assert.ok(nomes.includes(`    "${rota}": "${nome}",`), `nomes.py: ${rota} → ${nome}`)
  // Os nomes de antes só nos TELAS_RENOMEADAS (a chave), nunca como o nome de hoje (o valor).
  assert.doesNotMatch(nomes, /: "(Sistema › Histórico|Admin › (Usuários|Permissões|Faturas|Configurações))"/)
}

console.log('menu-configuracoes-integracoes: ok')
