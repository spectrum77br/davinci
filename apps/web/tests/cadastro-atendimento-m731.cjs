// Run from apps/web: node tests/cadastro-atendimento-m731.cjs
// M-731 (Harry 10/12/2026, Prévia 138, 3 de 3): Cadastros › Cadastros ganha o grupo "Atendimento" NO
// FIM, depois de Venda, com SÓ 2 abas — Contas | Zap —; a aba "Contas e modo" sai do Atendimento e o
// Modo sai da tela (sem mudar banco nem comportamento). Trava:
//  - lib/navGroups: o grupo no fim (fora da A–Z, como o pedido manda), as duas abas com caminho
//    próprio; quem vê é quem vê o Atendimento (a chave `atendimento` do /me); o Zap só administrador;
//  - lib/atendimentoCadastros: o erro resumido (com os textos de hoje da produção), as horas ("< 1 h",
//    "3 h", "241 h"), o erro EM ABERTO pelo `status` da API e não pelas datas (conferido na tela
//    logada em 10/12/2026: 100 contas "ok" apareciam com erro e as Temu paradas há 28 dias como "já
//    resolvido"), o mouse sobre o erro ("Em aberto: N h" / "Já passou: leu de novo depois" e
//    "Observações:"), Ativado/Desativado e a Conexão do Zap;
//  - Contas (pages/cadastro-atendimento-contas.vue, setup + SSR com a API falsa e o topo de verdade):
//    as colunas e a ordem, centralizadas e com a mesma largura, as 131 (todas as que a API manda),
//    a barra, a lixeira e o + Incluir desligados com a explicação, sem Modo; o Agente só admin muda,
//    ao editar (clicar na linha); nada grava ao abrir;
//  - Zap (pages/cadastro-atendimento-zap.vue): as colunas, a linha fechada "Apps da Meta (N)" com a
//    tela de antes inteira dentro, o Testar conexão pequeno, a lixeira desligada, só admin;
//  - o Atendimento: sem a aba "Contas e modo" (nem o componente), `?tab=lojas` e os links que abriam a
//    aba levam a Cadastros › Atendimento › Contas; o aviso "ver em …" aponta para lá;
//  - os nomes no Histórico.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const semComentarios = (s) => s.replace(/<!--[\s\S]*?-->/g, '')
const cache = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (!nome.startsWith('~/')) return require(nome)
  if (nome.endsWith('.css')) return {}
  if (!cache.has(nome)) {
    const rel = nome.slice(2)
    const mod = { exports: {} }
    if (rel.endsWith('.vue')) {
      const { descriptor } = parse(ler(rel), { filename: rel })
      new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
    } else {
      new Function('require', 'module', 'exports', transpile(ler(`${rel}.ts`)))(requerer, mod, mod.exports)
    }
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
const L = requerer('~/lib/atendimentoCadastros')
const P = requerer('~/components/AtendimentoPlataforma.vue')

const HORA = 3_600_000
const AGORA = Date.parse('2026-12-10T15:00:00Z')
const haHoras = (h) => new Date(AGORA - h * HORA).toISOString()

;(async () => {
  // ═════════════════════════════════════════ lib/navGroups: o grupo Atendimento
  {
    const grupos = nav.TABS_CADASTROS_GRUPO.map((g) => g.label)
    assert.deepEqual(grupos, ['Conciliação', 'Estoque', 'Financeiro', 'Marketing', 'Pedidos', 'Venda', 'Atendimento'], 'no fim, depois de Venda (o texto do pedido; M-726: Financeiro na A–Z; M-755: o grupo Contas subiu para a aba Contas)')
    const atend = nav.TABS_CADASTROS_GRUPO.at(-1)
    assert.deepEqual(atend.abas.map((t) => [t.label, t.to, t.soComChave, !!t.adminOnly, t.resource]), [
      // Prévia 176 (M-994, 17/12/2026, dono: "Caixinha própria"): a Contas pede também `cadastro_atendimento`.
      ['Contas', '/cadastros/atendimento-contas', 'atendimento', false, 'cadastro_atendimento'],
      ['Zap', '/cadastros/atendimento-zap', 'atendimento', true, undefined],
      // M-755 (11/12/2026): a tela /email-padroes (era a aba E-mails da primeira fileira) foi a 3ª.
      // M-857 (13/12/2026): saiu; o que ela fazia está na janela do e-mail da Marcas x sites.
    ], 'Contas | Zap (M-857: sem E-mails)')
    const fonte = ler('lib/navGroups.ts')
    assert.match(fonte, /export const TABS_CADASTROS_GRUPO: RouteTab\[\] = \[\.\.\.abasEmOrdemAZ\(\[/, 'os 6 de antes seguem em A–Z')
    assert.match(fonte, /soComChave\?: (?:'\w+' \| )*'atendimento'/, 'a chave do Atendimento (M-968: as outras podem mudar)')
    // Quem vê: a chave `atendimento` do /me (a régua de "Contas e modo"); o Zap só administrador.
    const ve = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).find((g) => g.label === 'Atendimento')
    const abas = (u) => nav.allowedTabs(ve(u)?.abas || [], u).map((t) => t.label)
    const ADMIN = { role: 'admin', status: 'active', atendimento: true }
    // Prévia 176 (M-994): quem não é admin vê a Contas só com a caixinha Cadastros › Atendimento › Contas (Ver).
    const CAIXINHA = { cadastro_atendimento: { view: true } }
    const COMUM = { role: 'user', status: 'active', atendimento: true, permissions: CAIXINHA }
    const SEM_CAIXINHA = { ...COMUM, permissions: {} }
    assert.deepEqual(abas(ADMIN), ['Contas', 'Zap'], 'M-857: sem E-mails')
    assert.equal(ve(ADMIN).to, '/cadastros/atendimento-contas')
    assert.deepEqual(abas(COMUM), ['Contas'], 'quem não é admin: só Contas')
    // M-857: `email_padroes` não abre mais aba no Atendimento (a E-mails saiu).
    assert.deepEqual(abas({ ...COMUM, permissions: { ...CAIXINHA, email_padroes: { view: true } } }), ['Contas'])
    // Com o Atendimento e sem a caixinha: sem o grupo (nem com Editar sem Ver).
    assert.equal(ve(SEM_CAIXINHA), undefined, 'Prévia 176: sem a caixinha, sem o grupo')
    assert.equal(ve({ ...COMUM, permissions: { cadastro_atendimento: { view: false, edit: true } } }), undefined)
    assert.equal(ve({ ...COMUM, atendimento: false, permissions: { email_padroes: { view: true } } }), undefined, 'M-857: só com email_padroes, sem o grupo')
    assert.equal(ve({ ...COMUM, atendimento: false }), undefined, 'sem o Atendimento (o operador de estoque), sem o grupo')
    // A chave vale até para admin (o /me manda `atendimento`); sem ela, o admin via só E-mails (M-755);
    // M-857: sem a E-mails, o admin sem a chave não vê o grupo.
    assert.equal(ve({ role: 'admin', status: 'active' }), undefined)
    // Quem só vê o Atendimento e tem a caixinha passa a ver Cadastros (só com este grupo); o clique leva às Contas.
    const cad = nav.allowedTabs(nav.TABS_CADASTROS, COMUM).find((t) => t.label === 'Cadastros')
    assert.equal(cad.to, '/cadastros/atendimento-contas')
    // Prévia 176: sem a caixinha, não vê Cadastros por causa do Atendimento.
    assert.equal(nav.allowedTabs(nav.TABS_CADASTROS, SEM_CAIXINHA).find((t) => t.label === 'Cadastros'), undefined)
    // Quem já via outras abas continua entrando na de entrada (Centro de custo).
    assert.equal(nav.destinoDoGrupo(nav.TABS_CADASTROS_GRUPO, ADMIN), '/cadastros/centro-custo')
    // O grupo fica marcado nas duas abas dele.
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/atendimento-zap').label, 'Atendimento')
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/atendimento-contas').label, 'Atendimento')
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/email-padroes'), undefined, 'M-857: /email-padroes leva à Marcas x sites')
    // O nome no Histórico.
    const nomes = ler('../api/app/historico/nomes.py')
    assert.ok(nomes.includes('    "/cadastros/atendimento-contas": "Cadastros › Atendimento › Contas",'))
    assert.ok(nomes.includes('    "/cadastros/atendimento-zap": "Cadastros › Atendimento › Zap",'))
  }

  // ═════════════════════════════════════════ lib/atendimentoCadastros: as réguas
  {
    // Os textos de hoje na produção (10/12/2026, só leitura) → o resumo.
    const casos = [
      ['o robô avisou erro: envio ao DaVinci parado: DaVinci fora (HTTP 502) (4 pendentes)', 'DaVinci fora do ar'],
      ['imap TimeoutError: The read operation timed out', 'Demorou a responder'],
      ['timeout', 'Demorou a responder'],
      ['1 de 2 conversas com erro: ReadTimeout', 'Demorou a responder'],
      ['varredura de pedidos: ConnectTimeout', 'Demorou a responder'],
      ['timeout ao chamar o site', 'Demorou a responder'],
      ['ConnectError', 'Sem conexão'],
      ['1 de 24 conversas com erro: ConnectError', 'Sem conexão'],
      ['shopee ConnectError', 'Sem conexão'],
      ['ProxyError', 'Erro de proxy'],
      ['shopee invalid_acceess_token', 'Token vencido'],
      ['missing refresh_token', 'Token vencido'],
      ['HTTP 503 service_unavailable', 'Plataforma fora do ar'],
      ['HTTP 500 Internal Server Error', 'Plataforma fora do ar'],
      ['1 de 32 conversas com erro: HTTP 500 internal_server_error', 'Plataforma fora do ar'],
      ['tiktok code=500', 'Plataforma fora do ar'],
      ['1 de 1 conversas com erro: HTTP 400 bad_request', 'Pedido recusado'],
      ['varredura de pedidos: HTTP 429', 'Pedido recusado'],
      ['1 de 14 conversas com erro: HTTP 424 failed_dependency', 'Pedido recusado'],
      ['tiktok 401/105005: app sem o escopo seller.customer_service', 'Pedido recusado'],
      ['DBAPIError', 'Erro no banco'],
      ['A Meta restringiu a conta do WhatsApp (disabled_update)', 'Conta restringida'],
      ['RemoteProtocolError', 'Sem conexão'],
      ['o robô do Mac mini não dá sinal há 28 dias (perfil k1docw56 no AdsPower)', 'Robô sem sinal'],
      ['HTTP 307: o site redirecionou (o token não segue redirecionamento)', 'Outro erro'],
      ['chat de afiliado: shopee_chat_conversas 8300017: None', 'Outro erro'],
    ]
    for (const [texto, resumo] of casos) assert.equal(L.resumoDoErro(texto), resumo, texto)
    assert.equal(L.resumoDoErro(null), '')
    assert.equal(L.resumoDoErro('  '), '')
    // As horas: só as horas, para baixo.
    assert.equal(L.horasDesde(null, AGORA), '')
    assert.equal(L.horasDesde(haHoras(0.5), AGORA), '< 1 h')
    assert.equal(L.horasDesde(haHoras(3.9), AGORA), '3 h')
    assert.equal(L.horasDesde(haHoras(241), AGORA), '241 h')
    assert.equal(L.horasDesde(haHoras(1500), AGORA), '1.500 h')
    // O erro EM ABERTO vale pelo `status` da API (os 8 de routers/atendimento.py, _GRAVIDADE_STATUS),
    // nunca pelas datas. Os casos de hoje na produção (10/12/2026, só leitura):
    const statusDaApi = [...ler('../api/app/routers/atendimento.py').match(/_GRAVIDADE_STATUS = \(([\s\S]*?)\n\)/)[1].matchAll(/^\s+(?:"([a-z_]+)"|STATUS_CANAL_([A-Z_]+)),/gm)].map((m) => m[1] ?? m[2].toLowerCase())
    assert.deepEqual(statusDaApi, ['parado', 'sessao_caiu', 'sem_escopo', 'sem_endpoint', 'erro', 'desligado', 'novo', 'ok'], 'os status que a API manda')
    for (const st of statusDaApi) assert.equal(L.erroEmAberto({ status: st, ultimo_erro: 'x' }), !['ok', 'novo'].includes(st), st)
    // 100 das 131: status "ok" com um erro antigo guardado → "—" (estava "Demorou a responder").
    const kfa = { status: 'ok', ultimo_erro: 'imap TimeoutError: The read operation timed out', ultimo_erro_em: haHoras(9.5), ultimo_ok_em: haHoras(0.3) }
    assert.equal(L.resumoDaCaixa(kfa), '')
    assert.equal(L.dicaDoErro(kfa, L.erroEmAberto(kfa), AGORA), 'Já passou: leu de novo depois · último erro: 9 h\nObservações: imap TimeoutError: The read operation timed out')
    // A Temu Atv: parada há 28 dias, mas o robô leu minutos DEPOIS do último erro antes de parar
    // (a régua das datas dizia "já resolvido") → em aberto desde a última leitura boa.
    const atv = { status: 'parado', ultimo_erro: 'o robô do Mac mini não dá sinal há 28 dias (perfil k1docw56 no AdsPower)', ultimo_erro_em: haHoras(678.5), ultimo_ok_em: haHoras(677.9) }
    assert.equal(L.resumoDaCaixa(atv), 'Robô sem sinal')
    assert.equal(L.dicaDoErro(atv, L.erroEmAberto(atv), AGORA), 'Em aberto: 677 h\nObservações: o robô do Mac mini não dá sinal há 28 dias (perfil k1docw56 no AdsPower)')
    assert.equal(L.resumoDaCaixa({ status: 'parado', ultimo_erro: 'algo novo' }), 'Leitura parada', 'parado sem régua: Leitura parada')
    // O TikTok sem o escopo de atendimento: nunca leu; o status diz o porquê melhor que o 401.
    const inova = { status: 'sem_escopo', ultimo_erro: 'tiktok 401/105005: app sem o escopo seller.customer_service', ultimo_erro_em: haHoras(0.1), ultimo_ok_em: null }
    assert.equal(L.resumoDaCaixa(inova), 'Sem permissão')
    assert.equal(L.dicaDoErro(inova, L.erroEmAberto(inova), AGORA), 'Em aberto: nunca leu\nObservações: tiktok 401/105005: app sem o escopo seller.customer_service')
    assert.equal(L.resumoDaCaixa({ status: 'sessao_caiu', ultimo_erro: 'x' }), 'Saiu da conta')
    assert.equal(L.resumoDaCaixa({ status: 'sem_endpoint', ultimo_erro: 'HTTP 404' }), 'Site sem a rota')
    assert.equal(L.resumoDaCaixa({ status: 'desligado', ultimo_erro: null }), 'Leitura desligada')
    assert.equal(L.resumoDaCaixa({ status: 'erro', ultimo_erro: 'ConnectError' }), 'Sem conexão')
    assert.equal(L.resumoDaCaixa({ status: 'erro', ultimo_erro: 'chat de afiliado: shopee_chat_conversas 8300017: None' }), 'Outro erro')
    // O Zap novo (nunca chegou mensagem, sem erro): "—" e nada no mouse.
    const novo = { status: 'novo', ultimo_erro: null, ultimo_erro_em: null, ultimo_ok_em: null }
    assert.equal(L.resumoDaCaixa(novo), '')
    assert.equal(L.dicaDoErro(novo, L.erroEmAberto(novo), AGORA), '')
    // Sem status (não deveria vir): na dúvida mostra o erro, não esconde.
    assert.equal(L.erroEmAberto({ ultimo_erro: 'ConnectError' }), true)
    assert.equal(L.erroEmAberto({ ultimo_erro: null }), false)
    assert.equal(L.dicaDoErro({ ultimo_erro: 'ConnectError', ultimo_erro_em: null, ultimo_ok_em: null }, false, AGORA), 'Já passou: leu de novo depois\nObservações: ConnectError')
    assert.equal(L.dicaDoErro({ ultimo_erro: null }, false, AGORA), '')
    assert.equal(L.dicaDoErro({ ultimo_erro: null, ultimo_ok_em: haHoras(5) }, true, AGORA), 'Em aberto: 5 h', 'desligado sem mensagem: só o tempo')
    // Ativado / Desativado; a Conexão do Zap (os códigos de zap_saude.conexao).
    assert.equal(L.ativadoTexto(true), 'Ativado')
    assert.equal(L.ativadoTexto(false), 'Desativado')
    assert.equal(L.ativadoTexto(null), 'Desativado')
    const codigos = [...ler('../api/app/services/atendimento/zap_saude.py').matchAll(/return "([a-z_]+)", /g)].map((m) => m[1])
    assert.deepEqual([...new Set(codigos)].sort(), ['assinatura_falhando', 'conectado', 'erro', 'fora_da_api', 'nao_registrado', 'restrito', 'sem_eventos', 'token_sem_permissao', 'token_vencido', 'webhook_nao_conferido', 'webhook_outro'])
    for (const c of ['conectado', 'sem_eventos', 'webhook_nao_conferido']) assert.equal(L.conexaoTexto(c), 'Ativado', c)
    for (const c of ['fora_da_api', 'nao_registrado', 'token_vencido', 'token_sem_permissao', 'assinatura_falhando', 'restrito', 'erro', 'webhook_outro']) assert.equal(L.conexaoTexto(c), 'Desativado', c)
  }

  // ═════════════════════════════════════════ Contas: a página (setup + SSR)
  {
    const ARQ = 'pages/cadastro-atendimento-contas.vue'
    const fonte = ler(ARQ)
    const { descriptor, errors } = parse(fonte, { filename: 'cadastro-atendimento-contas.vue' })
    assert.deepEqual(errors, [])
    const setupSrc = descriptor.scriptSetup.content
    const tpl = descriptor.template.content
    const tplSem = semComentarios(tpl)
    // Prévia 176 (M-994): a permissão de quem via "Contas e modo" E a caixinha própria (o administrador passa nela).
    assert.match(setupSrc, /definePageMeta\(\{\s*path: '\/cadastros\/atendimento-contas',\s*middleware: \['atendimento', 'permission'\],\s*permission: \{ resource: 'cadastro_atendimento', action: 'view' \},\s*\}\)/, 'a permissão de quem via "Contas e modo" e a caixinha')
    // Os dois middlewares de verdade, na ordem da página: sem o Atendimento ou sem a caixinha, 403.
    {
      const meta = { permission: { resource: 'cadastro_atendimento', action: 'view' } }
      const rodar = (arq, u) => new Function('defineNuxtRouteMiddleware', 'useAuthStore', 'navigateTo', 'exports', transpile(ler(arq)).replace('exports.default =', 'return'))(
        (f) => f, () => ({ user: u }), (p) => p, {})({ meta })
      const entra = (u) => rodar('middleware/atendimento.ts', u) ?? rodar('middleware/permission.ts', u)
      const caixa = { cadastro_atendimento: { view: true } }
      assert.equal(entra({ role: 'user', atendimento: true, permissions: caixa }), undefined, 'com o Atendimento e a caixinha: entra')
      assert.equal(entra({ role: 'user', atendimento: true, permissions: {} }), '/403', 'sem a caixinha: 403')
      assert.equal(entra({ role: 'user', atendimento: false, permissions: caixa }), '/403', 'sem o Atendimento: 403')
      assert.equal(entra({ role: 'admin', atendimento: true, permissions: {} }), undefined, 'o administrador passa na caixinha')
    }
    // O MODO saiu da tela (nem coluna, nem escolha); nada de mudar o modo.
    const codigo = setupSrc.replace(/^\s*\/\/.*$/gm, '') + tplSem
    assert.doesNotMatch(codigo, /\bmodo:|MODOS|mudarModo|opcoesModo|>Modo<|'Modo'/, 'sem o Modo')
    assert.doesNotMatch(codigo, /method: 'DELETE'|method: 'POST'/, 'nada de apagar nem incluir')
    // A lixeira e o + Incluir: desligados, com a explicação.
    assert.match(setupSrc, /excluir: \{\n\s+pode: false,\n\s+dica: DICA_LIXEIRA,/)
    assert.match(setupSrc, /const DICA_LIXEIRA = 'Desligada por enquanto: ainda não existe como tirar uma caixa do cadastro\./)
    assert.match(tplSem, /<span class="inline-flex" :title="DICA_INCLUIR" data-incluir-desligado>\s*<button type="button" class="btn btn-sm h-7 py-0" disabled data-acao="incluir">/)

    const script = compileScript(descriptor, { id: 'atend-contas' })
    const template = compileTemplate({ source: tpl, filename: 'cadastro-atendimento-contas.vue', id: 'atend-contas', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
    assert.deepEqual(template.errors, [])
    const js = transpile(script.content)
    const desenho = transpile(template.code)
    const pecaLote = {}
    new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
    const COMPONENTES = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa'].map((nome) => {
      const { descriptor: d } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
      const mod = { exports: {} }
      const req = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote })[n] ?? require(n)
      new Function('require', 'module', 'exports', transpile(compileScript(d, { id: nome, inlineTemplate: true }).content))(req, mod, mod.exports)
      return [nome, mod.exports.default]
    }))
    const Layout = { props: ['colunas', 'ocultas'], setup: () => () => Vue.h('button', { 'data-acao': 'layout' }, 'Layout') }
    // 131 caixas, como hoje: a maioria lendo ("ok") — várias com um erro antigo guardado —, umas com o
    // erro em aberto (status "erro"), uma Temu parada com a leitura boa MAIS NOVA que o erro (o caso
    // que a régua das datas errava), um TikTok sem permissão que nunca leu, um Zap novo e uma com o agente.
    const PLATS = ['shopee', 'ml', 'tiktok', 'amazon', 'magalu', 'whatsapp', 'site']
    const CANAIS = ['chat', 'pergunta', 'pos_venda', 'email', 'sac', 'zap', 'carrinho', 'comentario']
    const canais = Array.from({ length: 131 }, (_, i) => ({
      id: `c-${String(i).padStart(3, '0')}`, integration_id: `i-${i}`, plataforma: PLATS[i % PLATS.length], canal: CANAIS[i % CANAIS.length],
      conta: `Conta ${String(i).padStart(3, '0')}`, integracao: `Integração ${i}`, modo: i % 9 === 0 ? 'auto' : 'observar',
      status: i % 10 === 3 ? 'erro' : i === 7 ? 'novo' : 'ok',
      ultimo_ok_em: i === 7 ? null : haHoras(i % 10 === 3 ? 300 : i % 5 === 0 ? 0.2 : 3.2),
      ultimo_erro: i % 10 === 3 ? 'ConnectError' : i % 4 === 0 ? 'imap TimeoutError: The read operation timed out' : null,
      ultimo_erro_em: i % 10 === 3 ? haHoras(241.5) : i % 4 === 0 ? haHoras(9.5) : null, auto_categorias: [], sla_horas: 24, limite_caracteres: 1000,
      agente: i === 1, auto_orientacao: [], auto_agente: [], agente_disponivel: i < 3, auto_continuacao_desde: null, auto_continuacao_disponivel: false,
    }))
    // A Temu parada como a Atv de hoje (a leitura boa 677,9 h atrás, o erro 678,5 h atrás) e o TikTok sem permissão.
    Object.assign(canais[11], { plataforma: 'temu', canal: 'chat', status: 'parado', ultimo_ok_em: haHoras(677.9), ultimo_erro_em: haHoras(678.5), ultimo_erro: 'o robô do Mac mini não dá sinal há 28 dias (perfil k1docw56 no AdsPower)' })
    Object.assign(canais[17], { plataforma: 'tiktok', canal: 'chat', status: 'sem_escopo', ultimo_ok_em: null, ultimo_erro_em: haHoras(0.1), ultimo_erro: 'tiktok 401/105005: app sem o escopo seller.customer_service' })
    async function pagina({ user = { role: 'admin', status: 'active', atendimento: true, atendimento_mexe: true }, admin = true } = {}) {
      const chamadas = []
      const api = async (url, { method = 'GET', body } = {}) => {
        chamadas.push([method, url, ...(body ? [body] : [])])
        if (method === 'GET' && url === '/api/atendimento/canais') return structuredClone(canais)
        if (method === 'PATCH') return { ...canais.find((c) => url.endsWith(c.id)), ...body }
        throw new Error(`chamada inesperada ${method} ${url}`)
      }
      const toasts = { success() {}, error() {}, warning() {}, info() {} }
      const globais = {
        definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: () => {}, useToasts: () => toasts,
        useAuthStore: () => ({ user }), useIsAdmin: () => Vue.computed(() => admin), onMounted: () => {}, watch: Vue.watch,
        confirm: () => true, localStorage: { getItem: () => null, setItem() {} },
      }
      const req = (n) => {
        if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
        if (n === 'lucide-vue-next') return icones
        if (n === '~/composables/useSelecaoLote') return pecaLote
        if (n === '~/composables/useOrdemColunas') return { useOrdemColunas: (cols) => ({ lista: Vue.computed(() => [...cols]), cabecalho: () => ({}) }) }
        if (n === '~/components/AtendimentoPlataforma.vue') return { ...P, useRelogio: () => Vue.ref(AGORA) }
        if (n === '~/lib/date') return { isoToday: () => '2026-12-10' }
        return requerer(n)
      }
      const mod = { exports: {} }
      new Function('require', 'module', 'exports', ...Object.keys(globais), js)(req, mod, mod.exports, ...Object.values(globais))
      const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
      const p = Vue.proxyRefs(cru)
      async function html() {
        for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r))
        const t = {}
        new Function('require', 'exports', desenho)(req, t)
        const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
        app.config.warnHandler = () => {}
        registrarTopo(app, { user, rota: '/cadastros/atendimento-contas' })
        for (const [nome, c] of Object.entries(COMPONENTES)) app.component(nome, c)
        app.component('LayoutColunasMenu', Layout)
        return semComentarios(await renderToString(app))
      }
      return { p, chamadas, html }
    }
    const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim()
    const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
    const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
    const linhas = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((m) => m[0])
    const celula = (tr, c) => texto(new RegExp(`data-celula="${c}"[^>]*>([\\s\\S]*?)</td>`).exec(tr)?.[1] ?? '')
    const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
      [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([^<]*)/g)].map((a) => (/aba-ativa/.test(a[1]) ? '*' : '') + a[2].trim()))

    const t = await pagina()
    const h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/atendimento/canais']], 'só a leitura de sempre ao abrir')
    const f = fileiras(h)
    assert.equal(f.length, 3, 'três fileiras')
    assert.deepEqual(f[1], ['Conciliação', 'Estoque', 'Financeiro', 'Marketing', 'Pedidos', 'Venda', '*Atendimento'], 'Atendimento no fim, marcado (administrador: com o Financeiro da M-726; M-755: sem Contas)')
    assert.deepEqual(f[2], ['*Contas', 'Zap'], 'M-857: Contas | Zap')
    assert.deepEqual(titulos(h), ['', 'Plataforma', 'Conta', 'Caixa', 'Última leitura', 'Erro', 'Agente'])
    assert.match(tabela(h), /<table class="tabela-padrao w-full min-w-\[760px\] table-fixed border-collapse">/, 'a mesma largura (table-fixed)')
    for (const th of [...tabela(h).matchAll(/<th\b[^>]*class="([^"]*)"[^>]*>[^<]+<\/th>/g)]) assert.match(th[1], /text-center/, 'cabeçalho centralizado')
    const ls = linhas(h)
    assert.equal(ls.length, 131, 'mostra as 131')
    for (const tr of ls) {
      assert.match(tr, /data-caixa-selecao/, 'caixinha na frente')
      for (const td of tr.matchAll(/<td class="([^"]*)"[^>]*data-celula/g)) assert.match(td[1], /text-center/)
    }
    // Plataforma › Conta › Caixa (pelo nome); as células.
    const primeira = ls[0]
    assert.equal(celula(primeira, 'plataforma'), 'Amazon')
    const porId = (id) => ls.find((tr) => tr.includes(`data-linha="${id}"`))
    assert.equal(celula(porId('c-001'), 'agente'), 'Ativado')
    assert.equal(celula(porId('c-002'), 'agente'), 'Desativado')
    assert.equal(celula(porId('c-003'), 'caixa'), canaisLabel('c-003'))
    const dica = (tr) => (/data-celula="erro"[^>]*title="([^"]*)"|title="([^"]*)"[^>]*data-celula="erro"/.exec(tr) ?? []).slice(1).find((x) => x !== undefined)?.replace(/&#10;/g, '\n') ?? ''
    assert.equal(celula(porId('c-003'), 'erro'), 'Sem conexão')
    assert.equal(dica(porId('c-003')), 'Em aberto: 300 h\nObservações: ConnectError', 'o mouse: sem ler desde a última leitura boa, e as observações')
    // Lendo normalmente com um erro antigo guardado: "—" na coluna; o mouse diz que já passou.
    assert.equal(celula(porId('c-004'), 'erro'), '—', 'status ok: —')
    assert.equal(dica(porId('c-004')), 'Já passou: leu de novo depois · último erro: 9 h\nObservações: imap TimeoutError: The read operation timed out')
    assert.equal(celula(porId('c-001'), 'erro'), '—')
    assert.equal(dica(porId('c-001')), '', 'sem erro guardado: nada no mouse')
    // A Temu parada (a régua das datas dizia "já resolvido") e o TikTok sem permissão.
    assert.equal(celula(porId('c-011'), 'erro'), 'Robô sem sinal')
    assert.equal(celula(porId('c-011'), 'ultima_leitura'), '677 h')
    assert.match(dica(porId('c-011')), /^Em aberto: 677 h\nObservações: o robô do Mac mini não dá sinal há 28 dias/)
    assert.equal(celula(porId('c-017'), 'erro'), 'Sem permissão')
    assert.match(dica(porId('c-017')), /^Em aberto: nunca leu\n/)
    assert.equal(celula(porId('c-007'), 'erro'), '—', 'o novo (nunca leu, sem erro): —')
    // Só as que não estão lendo aparecem com erro (hoje na produção: 9 de 131; aqui 15).
    const emAberto = canais.filter((c) => !['ok', 'novo'].includes(c.status)).map((c) => c.id).sort()
    assert.equal(emAberto.length, 15)
    assert.deepEqual(ls.filter((tr) => celula(tr, 'erro') !== '—').map((tr) => /data-linha="([^"]+)"/.exec(tr)[1]).sort(), emAberto, 'erro na coluna = só as que não estão lendo')
    assert.doesNotMatch(tabela(h), /já resolvido/, 'a frase antiga saiu')
    assert.equal(celula(porId('c-007'), 'ultima_leitura'), '—', 'nunca leu')
    assert.equal(celula(porId('c-001'), 'ultima_leitura'), '3 h')
    assert.equal(celula(porId('c-005'), 'ultima_leitura'), '< 1 h')
    assert.doesNotMatch(tabela(h), /emerald|bg-green|bg-red|text-red/, 'Agente sem cor')
    // A barra: busca, Plataforma, Caixa, Layout, Excel, Atualizar, + Incluir; à direita a seleção.
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.match(barra, /placeholder="Buscar conta…"/)
    assert.match(barra, /aria-label="Plataforma"/)
    assert.match(barra, /aria-label="Caixa"/)
    assert.deepEqual([...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]).filter((a) => !/^nome-/.test(a)), ['layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.match(barra, /131 contas · 0 selecionadas/)
    assert.match(barra, /data-acao="excluir-selecionados"[^>]*disabled|disabled[^>]*data-acao="excluir-selecionados"/, 'lixeira desligada')
    assert.match(barra, /title="Desligada por enquanto: ainda não existe como tirar uma caixa do cadastro/)
    // Filtrar: Plataforma e Caixa cortam; a busca também.
    t.p.plataforma = 'shopee'
    let h2 = await t.html()
    assert.ok(linhas(h2).every((tr) => celula(tr, 'plataforma') === 'Shopee'))
    t.p.plataforma = ''
    t.p.caixa = 'zap'
    h2 = await t.html()
    assert.ok(linhas(h2).length > 0 && linhas(h2).every((tr) => celula(tr, 'caixa') === 'Zap'))
    t.p.caixa = ''
    t.p.busca = 'conta 017'
    h2 = await t.html()
    assert.deepEqual(linhas(h2).map((tr) => celula(tr, 'conta')), ['Conta 017'])
    t.p.busca = ''
    // Editar a conta (clicar na linha): o Agente, só admin muda; grava pelo PATCH de sempre.
    const c1 = t.p.visiveis.find((c) => c.id === 'c-001')
    t.p.abrir(c1)
    h2 = await t.html()
    assert.match(h2, /data-janela-conta/)
    assert.match(h2, /data-campo-agente[\s\S]*?<input type="checkbox"[^>]*checked[^>]*aria-label="Agente \(Claude\)"/)
    await t.p.mudarAgente(c1, { target: { checked: false } })
    assert.deepEqual(t.chamadas.at(-1), ['PATCH', '/api/atendimento/canais/c-001', { agente: false }])
    assert.doesNotMatch(h2, /data-janela-conta[\s\S]*>(Observar|Humano|Copiloto|Automático)</, 'o modo não aparece na janela')
    // A janela mostra o mesmo erro da linha: o em aberto, ou "Nenhum em aberto" e o último que já passou.
    const erroDaJanela = () => texto(/data-erro-da-conta[^>]*>([\s\S]*?)<\/dd>/.exec(h2)?.[1] ?? '')
    t.p.fechar()
    t.p.abrir(t.p.visiveis.find((c) => c.id === 'c-011'))
    h2 = await t.html()
    assert.match(erroDaJanela(), /^Robô sem sinal Em aberto: 677 h Observações: o robô do Mac mini/)
    t.p.fechar()
    t.p.abrir(t.p.visiveis.find((c) => c.id === 'c-004'))
    h2 = await t.html()
    assert.equal(erroDaJanela(), 'Nenhum em aberto Já passou: leu de novo depois · último erro: 9 h Observações: imap TimeoutError: The read operation timed out')
    t.p.fechar()
    t.p.abrir(t.p.visiveis.find((c) => c.id === 'c-002'))
    h2 = await t.html()
    assert.equal(erroDaJanela(), '—')
    t.p.fechar()
    // Quem não é admin: a caixinha do agente desligada.
    const u = await pagina({ user: { role: 'user', status: 'active', atendimento: true, atendimento_mexe: true }, admin: false })
    u.p.abrir(u.p.visiveis.find((c) => c.id === 'c-001'))
    const h3 = await u.html()
    assert.match(h3, /<input type="checkbox"[^>]*disabled[^>]*aria-label="Agente \(Claude\)"/)
    assert.doesNotMatch(h3, /data-campo-continuacao|data-campo-categorias/, 'os ajustes de admin só para admin')
    function canaisLabel(id) { return P.canalLabel(canais.find((c) => c.id === id).canal) }
  }

  // ═════════════════════════════════════════ Zap: a página
  {
    const fonte = ler('pages/cadastro-atendimento-zap.vue')
    const { descriptor, errors } = parse(fonte, { filename: 'cadastro-atendimento-zap.vue' })
    assert.deepEqual(errors, [])
    const setupSrc = descriptor.scriptSetup.content
    const tplSem = semComentarios(descriptor.template.content)
    const script = compileScript(descriptor, { id: 'atend-zap' })
    assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename: 'z.vue', id: 'atend-zap', compilerOptions: { bindingMetadata: script.bindings } }).errors, [])
    assert.match(setupSrc, /definePageMeta\(\{\s*path: '\/cadastros\/atendimento-zap',\s*middleware: \['atendimento', 'admin'\],\s*\}\)/, 'só administrador, como hoje')
    const rotulos = [...setupSrc.matchAll(/\{ chave: '([a-z_]+)', rotulo: '([^']+)' \}/g)].map((m) => m[2])
    // M-858 (Prévia 152): + Símbolo, logo depois da caixinha (o resto em tests/zap-36-numeros-m858.cjs).
    assert.deepEqual(rotulos, ['Símbolo', 'Plataforma', 'Conta', 'Número', 'Conexão', 'Última leitura', 'Erro', 'Respostas no mês', 'Envio', 'Foto no WhatsApp', 'Testar conexão'])
    // Plataforma e Conta do canal do número; Conexão/Envio Ativado/Desativado; a última leitura em horas.
    assert.match(setupSrc, /const canalDe = \(n: NumeroZap\) => \(n\.canal_id \? canais\.value\.find\(\(c\) => c\.id === n\.canal_id\) : undefined\)/)
    assert.match(setupSrc, /case 'conexao': return conexaoTexto\(n\.conexao\?\.codigo\)/)
    assert.match(setupSrc, /case 'envio': return ativadoTexto\(n\.envio_ligado\)/)
    assert.match(setupSrc, /case 'ultima_leitura': return horasDesde\(n\.ultimo_recebido_em, agora\.value\)/)
    // O Erro do número: só em aberto com a Conexão desativada (a saúde de hoje, não a data da última
    // mensagem — a mesma régua de Contas); com a Conexão ativada, "—" e "Já passou" no mouse.
    assert.match(setupSrc, /case 'erro': return erroDoNumeroEmAberto\(n\) \? resumoDoErro\(n\.ultimo_erro\) : ''/)
    assert.match(setupSrc, /const erroDoNumeroEmAberto = \(n: NumeroZap\) =>\n\s+!CONEXAO_ATIVADA\.includes\(String\(n\.conexao\?\.codigo \?\? ''\)\) && !!String\(n\.ultimo_erro \?\? ''\)\.trim\(\)/)
    assert.match(setupSrc, /dicaDoErro\(\{ ultimo_erro: n\.ultimo_erro, ultimo_erro_em: n\.ultimo_erro_em, ultimo_ok_em: n\.ultimo_recebido_em \}, erroDoNumeroEmAberto\(n\), agora\.value\)/)
    // A linha FECHADA "Apps da Meta (N)" em cima da tabela, com a tela de antes inteira dentro.
    assert.match(tplSem, /<details ref="appsEl" class="[^"]*" data-apps-da-meta :open="appsAbertos"/)
    assert.match(tplSem, /<summary[^>]*>Apps da Meta \(\{\{ tela\?\.apps\.length \?\? 0 \}\}\)<\/summary>/)
    assert.match(tplSem, /<AtendimentoZapNumeros ref="zap" :pode-mexer="isAdmin" @carregou="\(t: TelaZap\) => \(tela = t\)" \/>/)
    assert.ok(tplSem.indexOf('data-apps-da-meta') < tplSem.indexOf('<table'), 'em cima da tabela')
    assert.doesNotMatch(setupSrc, /const appsAbertos = ref\(true\)/, 'nasce fechada')
    // Testar conexão: um botão pequeno, só o símbolo.
    assert.match(tplSem, /class="inline-flex size-6 items-center justify-center[^"]*"[\s\S]*?data-acao="testar"[\s\S]*?<PlugZap v-else class="size-3\.5" \/>/)
    // A lixeira desligada com a explicação; o + Incluir abre Apps da Meta.
    assert.match(setupSrc, /excluir: \{\n\s+pode: false,\n\s+dica: DICA_LIXEIRA,/)
    assert.match(setupSrc, /singular: 'número',\n\s+plural: 'números',\n\s+genero: 'o',/)
    assert.match(tplSem, /placeholder="Buscar número…"/)
    assert.doesNotMatch(tplSem, /bg-emerald|bg-green|bg-red-500/, 'Ativado/Desativado sem cor de fundo')
    // A tela de antes avisa a página a cada leitura e empresta o Testar e o Atualizar.
    const zapNum = ler('components/AtendimentoZapNumeros.vue')
    assert.match(zapNum, /tela\.value = await api<TelaZap>\(ROTAS\.tela\(\)\)\n\s+emit\('carregou', tela\.value\)/)
    assert.match(zapNum, /defineExpose\(\{ carregar, testar, mexe, ocupado, carregando \}\)/)
  }

  // ═════════════════════════════════════════ o Atendimento sem "Contas e modo"
  {
    const pagina = ler('pages/atendimento.vue')
    const abas = [...(pagina.match(/const ABAS[\s\S]*?\n\]/) || [''])[0].matchAll(/value: '([a-z]+)', label: '([^']+)'/g)].map((m) => m[2])
    // M-737 (Prévia 140): a aba Garantia. M-798 (11/12/2026): o Gerente primeiro, as demais em A–Z.
    // M-1060 (Prévia 186): a aba Mensagens entre Garantia e Métricas.
    assert.deepEqual(abas, ['Gerente', 'Caixa', 'E-mail', 'Garantia', 'Mensagens', 'Métricas'], 'a aba "Contas e modo" saiu')
    assert.doesNotMatch(pagina, /LazyAtendimentoCanais|aba === 'lojas'/, 'nem o componente, nem a aba')
    assert.match(pagina, /const CONTAS_DO_ATENDIMENTO = '\/cadastros\/atendimento-contas'/)
    assert.match(pagina, /if \(abaQuery === 'lojas'\) void navigateTo\(\{ path: CONTAS_DO_ATENDIMENTO \}, \{ replace: true \}\)/, '?tab=lojas leva para Cadastros')
    assert.match(pagina, /function abrirAba\(a: string\) \{\n\s+if \(a === 'lojas'\) return void navigateTo\(CONTAS_DO_ATENDIMENTO\)/, 'os links que abriam a aba também')
    // Prévia 176 (M-994): os dois links ("ver em Cadastros › Atendimento › Contas") só para quem tem a caixinha.
    assert.match(pagina, /const podeVerContas = useCan\('cadastro_atendimento', 'view'\)/)
    assert.match(pagina, /<AtendimentoLeituraParada\s+v-if="naCaixa"\s+:itens="semLer"\s+:agora="agora"\s+:link="podeVerContas"\s+@abrir-lojas="abrirAba\('lojas'\)"/)
    assert.match(pagina, /:caixa="emHumano \? 'humano' : ''"\s+:link-contas="podeVerContas"/)
    const faixa = ler('components/AtendimentoLeituraParada.vue')
    assert.match(faixa, /data-leitura-parada-link\n\s+@click="emit\('abrir-lojas'\)"\n\s+>ver em Cadastros › Atendimento › Contas<\/button>/)
    // O componente da aba de antes fica no código (como o Manual e as Automáticas da M-729).
    assert.ok(fs.existsSync(path.resolve(__dirname, '../components/AtendimentoCanais.vue')))
  }

  console.log('ok — cadastro-atendimento-m731')
})().catch((e) => { console.error(e); process.exit(1) })
