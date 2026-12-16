// node tests/envios-threema-sfc.cjs — Cadastros › Envios Threema (tarefa 16, C6).
// A página lista cada envio do Threema (GET /api/threema/envios) por painel,
// com quem recebe (só nomes), frequência, do que depende, se está ligado, o
// último envio e as faixas (âmbar "usa a configuração antiga", vermelha
// "ninguém recebe"...). A gaveta abre pelo endereço (?envio=) e mostra o
// detalhe; envio do servidor não migrado é só leitura. Sem rede e sem dado
// real:
//  - lib/enviosThreema: os textos de quem recebe e do último envio;
//  - as SFCs compilam;
//  - a página (setup de verdade, API falsa): a consulta de fábrica, os
//    filtros viram parâmetros, as faixas, o informativo em cinza, Editar só
//    no editável, o ?pessoa= e o ?envio= no endereço;
//  - a gaveta: o detalhe e os últimos envios, só leitura do não migrado
//    (com onde mudar), as regras do item 1 com a marcada, e o link do
//    Histórico só para quem o vê.
// M-416 (03/12/2026): a página usa o topo de Cadastros (CadastrosTopo e RouteTabs de verdade): sem o
// título Threema, a frase e as contagens; a barra numa linha e a emergência como botão.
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

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true } })
  assert.deepEqual(tpl.errors, [], `${rel}: template compila`)
  compileScript(descriptor, { id: path.basename(rel) })
  return { descriptor, fonte, filename }
}

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
let montadosAtual = []
const vueDoTeste = { ...Vue, onMounted: (fn) => montadosAtual.push(fn), onBeforeUnmount: () => {} }
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return vueDoTeste
  // M-558: os painéis de Grupos e Contatos usam a peça de seleção (composables/useSelecaoLote).
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    const fonte = fs.readFileSync(path.resolve(__dirname, '..', m[1], `${m[2]}.ts`), 'utf8')
    new Function('exports', 'require', transpile(fonte))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const lib = requerer('~/lib/enviosThreema')
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = () => new Promise((r) => setTimeout(r, 0))

// O topo de Cadastros de verdade (M-416), com a fileira de abas de verdade.
let usuarioAtual = null
const GLOBAIS = {
  useAuthStore: () => ({ user: usuarioAtual }),
  useRoute: () => ({ path: '/envios-threema' }),
  useState: (_, ini) => Vue.ref(ini()),
}
function componente(rel) {
  const { descriptor } = sfc(rel)
  const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(GLOBAIS), transpile(script.content))(requerer, mod, mod.exports, ...Object.values(GLOBAIS))
  return mod.exports.default
}
const TOPO = {
  CadastrosTopo: componente('../components/CadastrosTopo.vue'),
  RouteTabs: componente('../components/RouteTabs.vue'),
  NuxtLink: { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) },
}

// O setup de verdade fora de um app e o HTML de um app SSR com o MESMO estado.
function montar(rel, { responder, props = {}, query = {}, user = { role: 'admin' }, confirmar = () => true }) {
  const { descriptor, filename } = sfc(rel)
  const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: false })
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  const chamadas = []
  const montados = []
  montadosAtual = montados
  const route = Vue.reactive({ query: { ...query } })
  const emitidos = []
  const expostos = {}
  const g = {
    definePageMeta: () => {},
    useRoute: () => route,
    useRouter: () => ({ replace: ({ query: q }) => { route.query = { ...q } } }),
    useAuthStore: () => ({ user }),
    useIsAdmin: () => Vue.computed(() => user?.role === 'admin'),
    confirm: (t) => confirmar(t),
    useApi: () => ({
      api: async (url, opts = {}) => {
        chamadas.push({ url, method: opts.method || 'GET', query: { ...(opts.query || {}) }, body: opts.body })
        return structuredClone(await responder(url, opts))
      },
    }),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const propsReativas = Vue.reactive({ ...props })
  const bruto = comp.setup(propsReativas, { emit: (n, ...a) => emitidos.push([n, ...a]), expose: (e) => Object.assign(expostos, e), attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  async function html() {
    const a = Vue.createSSRApp({ render: () => Vue.h(filho, { ...propsReativas }) })
    a.config.warnHandler = () => {}
    usuarioAtual = user
    for (const [n, c] of Object.entries(TOPO)) a.component(n, c)
    return semComentarios(await renderToString(a))
  }
  return { html, estado, chamadas, route, props: propsReativas, emitidos, expostos, async montar() { for (const fn of montados) await fn(); await esperar() } }
}

// ---------------------------------------------------------------- dados falsos
const BASE = {
  painel: 'Logística', aba: null, descricao: 'Descrição curta.', frequencia_tipo: 'evento',
  frequencia_texto: 'conferido às :13 e :43', onde_roda: 'servidor', remetente: 'logistica', canal: 'geral',
  gerenciado: true, migrado: false, fatia: 'F1', interruptor: 'proprio', ao_desligar: 'descarta',
  ao_desligar_texto: 'os avisos deste período se perdem', escopo_tipo: null, editavel: false,
  desligavel: true, por_que_nao_edita: 'Ainda usa a configuração antiga. Para mudar quem recebe: .env do servidor (NF_SEM_ESTOQUE_THREEMA_RECIPIENTS).',
  onde_configurar: '.env do servidor (NF_SEM_ESTOQUE_THREEMA_RECIPIENTS)', tem_reaviso: false, reaviso_horas: null,
  ativo: true, ativo_texto: 'ligado (segue o interruptor de hoje)', ativo_cadastro: null, ativo_alterado_por: null,
  ativo_alterado_em: null, observacao: null, semeado_em: null, depende_de: [], ultimo: null,
}
const VIGIA = {
  ...BASE, chave: 'logistica.vigia_automacao', nome: 'Automação parada',
  quem_recebe: { via: 'legado', motivo: 'nao_migrado', fonte: 'NF_SEM_ESTOQUE_THREEMA_RECIPIENTS do servidor', nomes: [{ nome: 'londres', tipo: 'usuario' }, { nome: 'harry potter', tipo: 'usuario' }, { nome: 'heisenberg', tipo: 'usuario' }, { nome: 'cairo sa', tipo: 'usuario' }, { nome: 'Roma', tipo: 'contato' }], avisos: [], total: 5 },
  ultimo: { lote_id: 'l1', criado_em: new Date(Date.now() - 2 * 3600e3).toISOString(), titulo: 'Logística — automação parada:', total: 2, entregues: 1, falhas: 1, erro: 'http_402', origem: 'automatico', onde_roda: 'servidor', via: null },
  situacao: 'falhando', situacoes: ['falhando', 'legado'],
  faixas: [
    { tipo: 'vermelho', situacao: 'falhando', texto: 'O último envio não chegou a todos (1/2): sem crédito no Threema (402).' },
    { tipo: 'ambar', situacao: 'legado', texto: 'Usa a configuração antiga: NF_SEM_ESTOQUE_THREEMA_RECIPIENTS do servidor. Para mudar quem recebe: .env do servidor (NF_SEM_ESTOQUE_THREEMA_RECIPIENTS).' },
  ],
}
const PRAZO = {
  ...BASE, chave: 'devolucoes.prazo_resposta_loja', painel: 'Devoluções', nome: 'Prazo de resposta da loja',
  quem_recebe: { via: 'legado', motivo: 'nao_migrado', fonte: "nenhuma linha do Informar (devolucoes_auto)", nomes: [], avisos: [], total: 0 },
  situacao: 'ninguem', situacoes: ['ninguem', 'legado'],
  faixas: [{ tipo: 'vermelho', situacao: 'ninguem', texto: 'Ninguém recebe: este aviso não está saindo.' }],
}
const INFORMATIVO = {
  ...BASE, chave: 'pedidos.correcao_dia_envio', painel: 'Pedidos', nome: 'Correção do dia de envio', gerenciado: false,
  quem_recebe: { via: 'nenhum', motivo: null, fonte: 'nada sai pelo DaVinci', nomes: [], avisos: [], total: 0 },
  ativo: false, ativo_texto: '—', situacao: 'informativo', situacoes: ['informativo'],
  faixas: [{ tipo: 'cinza', situacao: 'informativo', texto: 'Informativo: nada sai daqui pelo DaVinci hoje.' }],
}
const MAC = {
  ...BASE, chave: 'devolucoes.codigos_ml_tuta', painel: 'Devoluções', nome: 'Códigos de devolução do ML', onde_roda: 'mac',
  remetente: null, canal: null, editavel: true, por_que_nao_edita: null, fatia: 'mac', desligavel: false,
  quem_recebe: { via: 'mac_env', motivo: null, fonte: '.env do Mac (DEVOL_CODIGOS_THREEMA_TO)', nomes: [], avisos: [], total: 0 },
  situacao: 'mac_env', situacoes: ['mac_env'],
  faixas: [{ tipo: 'azul', situacao: 'mac_env', texto: 'O Mac ainda usa o .env (DEVOL_CODIGOS_THREEMA_TO).' }],
}
const LISTA = {
  gerado_em: '2026-11-19T12:00:00Z',
  emergencia: { usar_legado: false, alterado_por: null, alterado_em: null, env_desligado: false },
  paineis: ['Logística', 'Devoluções', 'Pedidos'],
  contagem: { ok: 0, legado: 2, ninguem: 1, invalido: 0, desligado: 0, bloqueado: 0, informativo: 1, externo: 0, falhando: 1, mac_env: 1 },
  total: 60, envios: [VIGIA, PRAZO, MAC, INFORMATIVO], pessoa: null,
}

// ---------------------------------------------------------------- lib
{
  assert.equal(lib.quemRecebeTexto(VIGIA), 'londres, harry potter, heisenberg, cairo sa e mais 1')
  assert.equal(lib.quemRecebeTexto(PRAZO), 'ninguém')
  assert.equal(lib.quemRecebeTexto(INFORMATIVO), '—')
  const agora = new Date('2026-11-19T12:00:00Z')
  assert.equal(lib.haQuanto('2026-11-19T11:55:00Z', agora), 'há 5 min')
  assert.equal(lib.haQuanto('2026-11-19T10:00:00Z', agora), 'há 2 h')
  assert.equal(lib.haQuanto('2026-11-16T12:00:00Z', agora), 'há 3 dias')
  const u = { ...VIGIA.ultimo, criado_em: '2026-11-19T10:00:00Z' }
  assert.equal(lib.ultimoEnvioTexto(u, agora), 'há 2 h, 1/2 — falhou: sem crédito no Threema (402)')
  assert.equal(lib.ultimoEnvioTexto({ ...u, falhas: 0, entregues: 2 }, agora), 'há 2 h, 2/2')
  assert.equal(lib.ultimoEnvioTexto({ ...u, total: 0, entregues: 0, erro: 'sem_destinatario_valido' }, agora), 'há 2 h, não saiu: ninguém válido para receber')
  assert.equal(lib.ultimoEnvioTexto(null), 'nenhum registrado')
  // o Mac só registra aqui depois de ler o Cadastro (C13)
  assert.equal(lib.ultimoEnvioTexto(null, agora, MAC), 'o Mac ainda não registra aqui')
  assert.equal(lib.ultimoEnvioTexto(null, agora, VIGIA), 'nenhum registrado')
  // um dicionário só de erros (o Histórico usa o mesmo), com o erro de rede em frase
  assert.equal(lib.fraseErro('http_500'), 'Threema fora do ar (500)')
  assert.equal(lib.fraseErro('http_418'), 'o Threema respondeu erro 418')
  assert.equal(lib.fraseErro('ConnectTimeout: timed out'), 'falha de conexão com o Threema')
  assert.equal(lib.fraseErro('qualquer coisa'), 'qualquer coisa')
  // remetente × a conversa por onde sai de verdade
  assert.equal(lib.remetenteTexto({ remetente: 'chamados', canal: 'geral', onde_roda: 'servidor' }), 'Chamados · sai pela conversa Geral')
  assert.equal(lib.remetenteTexto({ remetente: 'logistica', canal: 'logistica', onde_roda: 'servidor' }), 'Logística')
  assert.equal(lib.remetenteTexto({ remetente: 'juridico', canal: 'desativado', onde_roda: 'servidor' }), 'Jurídico · canal desativado no servidor (não sai)')
  assert.equal(lib.remetenteTexto({ remetente: null, canal: null, onde_roda: 'mac' }), 'o do Mac')
  // item 1: quem recebe só pela lista de uma regra não some da coluna
  assert.equal(lib.porRegraTexto({ quem_recebe: { por_regra: { regras: 9, extras: ['harry potter'] } } }), 'lista própria em 9 regras (+ harry potter)')
  assert.equal(lib.porRegraTexto({ quem_recebe: { por_regra: { regras: 1, extras: [] } } }), 'lista própria em 1 regra')
  assert.equal(lib.porRegraTexto(VIGIA), '')
  assert.equal(lib.textoSeDesligar(VIGIA), 'Se desligar: os avisos deste período se perdem.')
  // robô desligado de propósito: "ninguém" sem alarme
  const ROBO_OFF = { depende_de: [{ tipo: 'robo_modo', alvo: 'vigia_credenciais', texto: 'x', ok: false, estado: 'desligado' }] }
  assert.equal(lib.roboDesligado(ROBO_OFF), true)
  assert.equal(lib.roboDesligado({ depende_de: [{ ...ROBO_OFF.depende_de[0], estado: 'silencioso' }] }), false)
  assert.equal(lib.roboDesligado(VIGIA), false)
  assert.equal(lib.textoSeDesligar(MAC), '', 'o Mac ainda não desliga daqui')
  assert.match(lib.classeFaixa('vermelho'), /bg-red-50/)
  assert.match(lib.classeFaixa('ambar'), /bg-amber-50/)
  assert.deepEqual(Object.keys(lib.SITUACAO).sort(), ['bloqueado', 'desligado', 'externo', 'falhando', 'informativo', 'invalido', 'legado', 'mac_env', 'ninguem', 'ok'])
}

;(async () => {
  // ---------------------------------------------------------------- a página
  const { fonte, descriptor: pagina } = sfc('../pages/envios-threema.vue')
  assert.match(fonte, /definePageMeta\(\{ middleware: \['admin'\] \}\)/, 'só admin')
  // M-416: o topo de Cadastros no lugar da fileira e do PageHeader próprios.
  assert.match(pagina.template.content, /^\s*<div>\s*<!--[\s\S]*?-->\s*<div class="space-y-4">\s*<!--[\s\S]*?-->\s*<CadastrosTopo>/, 'o topo é o primeiro da tela')
  assert.doesNotMatch(pagina.template.content, /<PageHeader\b|<h1\b/)
  // M-968: entre a 1ª fileira e as seções, Threema | Envios (a lista de todos os envios).
  assert.match(pagina.template.content, /<RouteTabs :tabs="TABS_THREEMA" sub \/>[\s\S]*?<nav class="abas-padrao" aria-label="Seções do Threema">/)
  {
    const m = montar('../pages/envios-threema.vue', { responder: () => LISTA })
    await m.montar()
    assert.equal(m.chamadas.length, 1)
    assert.deepEqual(m.chamadas[0], { url: '/api/threema/envios', method: 'GET', query: {}, body: undefined })
    let html = await m.html()
    // M-416: "Cadastros" uma vez, sem o título Threema, a frase e as contagens
    assert.deepEqual([...html.matchAll(/<h1\b[^>]*>([^<]*)<\/h1>/g)].map((x) => x[1]), ['Cadastros'])
    assert.doesNotMatch(html, /Cada aviso que sai pelo Threema|lendo daqui ·|60 envios|page-header/)
    // título | 1ª fileira (Threema acesa) | Envios, Grupos, Contatos externos | barra
    const ordem = ['>Cadastros</h1>', 'aria-label="Seções desta área"', 'aria-label="Seções do Threema"', 'data-cadastros-barra'].map((t) => html.indexOf(t))
    assert.ok(ordem.every((x, k) => x > 0 && (k === 0 || x > ordem[k - 1])), String(ordem))
    assert.match(html, /href="\/envios-threema" class="aba-padrao shrink-0 aba-ativa" aria-current="page">Threema/)
    assert.deepEqual([...html.matchAll(/<button type="button" class="aba-padrao[^>]*>([^<]*)<\/button>/g)].map((x) => x[1]), ['Envios', 'Grupos', 'Contatos externos'], 'abas sem símbolo e sem contagem')
    // a barra: busca | três menus | Ligar a emergência | Atualizar; menus de 28px/12px, botões de 28px
    const barra = html.slice(html.indexOf('data-cadastros-barra'), html.indexOf('<h2'))
    const itens = ['placeholder="envio, pessoa, remetente..."', 'Painel: todos', 'Onde roda: todos', 'Situação: todas', '>Ligar a emergência<', 'data-acao="atualizar"'].map((t) => barra.indexOf(t))
    assert.ok(itens.every((x, k) => x > 0 && (k === 0 || x > itens[k - 1])), String(itens))
    assert.match(barra, /<div class="relative flex-1 min-w-\[200px\] max-w-sm" data-campo-busca[^>]*><i data-icone="Search"/, 'busca de 384px com a lupa')
    assert.equal((barra.match(/<select class="h-7 rounded border border-input bg-background px-2 py-0 text-xs"/g) || []).length, 3)
    assert.match(barra, /class="btn btn-sm btn-primary h-7 py-0" data-acao="atualizar"><i data-icone="RefreshCw"[^>]*><\/i> Atualizar\s*<\/button>/, 'Atualizar cheio na cor do tema')
    assert.doesNotMatch(html, /recarregar|data-filtro-pessoa|limpar filtros/)
    // a emergência desligada: o botão comum, com o texto da caixa na dica; a caixa saiu
    assert.match(barra, /<button type="button" class="btn btn-sm h-7 py-0" title="Emergência: voltar todos para a configuração antiga\. Desligada\. Os envios migrados leem a lista daqui\." data-acao="emergencia">Ligar a emergência<\/button>/)
    assert.doesNotMatch(html.replace(/title="[^"]*"/g, ''), /Emergência: voltar todos|Os envios migrados leem/, 'o texto só na dica')
    // por painel, na ordem; o nome do bloco 13px/600 cinza, 6px até a moldura
    const paineis = [...html.matchAll(/<h2 class="mb-1\.5 text-\[13px\] font-semibold text-muted-foreground">([^<]+)<\/h2>/g)].map((x) => x[1])
    assert.deepEqual(paineis, ['Logística', 'Devoluções', 'Pedidos'])
    // faixas e quem recebe
    assert.match(html, /data-faixa="legado"[^>]*>Usa a configuração antiga: NF_SEM_ESTOQUE/)
    assert.match(html, /data-faixa="falhando"/)
    assert.match(html, /data-faixa="ninguem"[^>]*>Ninguém recebe: este aviso não está saindo\./)
    assert.match(html, /data-faixa="mac_env"/)
    assert.match(html, /londres, harry potter, heisenberg, cairo sa e mais 1/)
    assert.match(html, /text-red-700 font-medium[^>]*>ninguém</, 'ninguém em vermelho')
    assert.match(html, />a lista do próprio Mac</, 'o Mac sem lista daqui usa a dele (não é "ninguém")')
    assert.match(html, /última mensagem: Logística — automação parada:/)
    assert.match(html, /1\/2 — falhou: sem crédito no Threema \(402\)/)
    assert.match(html, /o Mac ainda não registra aqui/)
    // a coluna Ações tem título e fica presa à direita; o nome também abre
    // M-241 (02/12/2026): sem a .table-card; .tabela-padrao com uma moldura só, por fora.
    assert.match(html, /<th class="coluna-acoes px-3 py-2\.5"[^>]*>Ações<\/th>/)
    assert.doesNotMatch(html, /table-card/)
    assert.match(html, /<div class="rounded border-\[0\.75px\] overflow-x-auto"[^>]*><table class="tabela-padrao w-full text-sm"/)
    assert.equal([...html.matchAll(/<td class="coluna-acoes /g)].length, 4)
    assert.equal([...html.matchAll(/data-abrir-nome/g)].length, 4)
    // informativo em cinza; Editar só no editável
    assert.match(html, /data-envio="pedidos\.correcao_dia_envio" class="align-top text-muted-foreground bg-muted\/20"/)
    const botoes = [...html.matchAll(/data-envio="([^"]+)"[\s\S]*?>(Editar|Detalhes)<\/button>/g)].map((x) => [x[1], x[2]])
    assert.deepEqual(botoes, [
      ['logistica.vigia_automacao', 'Detalhes'],
      ['devolucoes.prazo_resposta_loja', 'Detalhes'],
      ['devolucoes.codigos_ml_tuta', 'Editar'],
      ['pedidos.correcao_dia_envio', 'Detalhes'],
    ])
    assert.match(html, /<option value="ninguem"[^>]*>Ninguém recebe \(1\)\s*<\/option>/, 'a contagem por situação')

    // os filtros viram parâmetros
    m.estado.painel = 'Devoluções'
    m.estado.situacao = 'ninguem'
    m.estado.ondeRoda = 'servidor'
    await esperar(); await esperar()
    assert.deepEqual(m.chamadas.at(-1).query, { painel: 'Devoluções', situacao: 'ninguem', onde_roda: 'servidor' })
    html = await m.html()
    assert.match(html, /limpar filtros/)
    m.estado.limparFiltros()
    await esperar(); await esperar()
    assert.deepEqual(m.chamadas.at(-1).query, {})

    // abrir a gaveta põe o envio no endereço; fechar tira (e a regra junto)
    m.estado.abrir(VIGIA)
    assert.equal(m.route.query.envio, 'logistica.vigia_automacao')
    m.route.query = { ...m.route.query, regra: 'r1' }
    assert.equal(m.estado.regraMarcada, 'r1')
    m.estado.fechar()
    assert.deepEqual(m.route.query, {})
  }
  {
    // ?pessoa= no endereço vira filtro, com o nome dela
    const m = montar('../pages/envios-threema.vue', {
      query: { pessoa: 'u-1' },
      responder: () => ({ ...LISTA, envios: [VIGIA], pessoa: { id: 'u-1', nome: 'harry potter', tem_threema: true } }),
    })
    await m.montar()
    assert.deepEqual(m.chamadas[0].query, { pessoa: 'u-1' })
    const htmlPessoa = await m.html()
    assert.match(htmlPessoa, /Só os envios de harry potter/)
    assert.match(htmlPessoa, /fora os do Mac, que ainda usam a lista de lá/)
    m.estado.tirarDoEndereco('pessoa')
    await esperar(); await esperar()
    assert.deepEqual(m.chamadas.at(-1).query, {}, 'tirar a pessoa recarrega tudo')
  }
  {
    // carregando: diz que está carregando (não fica uma área em branco)
    let soltar
    const m = montar('../pages/envios-threema.vue', { responder: () => new Promise((r) => { soltar = () => r(LISTA) }) })
    const montando = m.montar()
    await esperar()
    assert.match(await m.html(), /data-carregando[^>]*>\s*Carregando envios…/)
    soltar()
    await montando
    await esperar()
    assert.ok(!/data-carregando/.test(await m.html()))
  }
  {
    // emergência ligada: antes só a caixa avisava; agora o botão fica cheio e a dica diz quem ligou
    const botao = async (emergencia) => {
      const m = montar('../pages/envios-threema.vue', { responder: () => ({ ...LISTA, emergencia }) })
      await m.montar()
      return /<button type="button" class="([^"]*)" title="([^"]*)" data-acao="emergencia">([^<]*)</.exec(await m.html()).slice(1)
    }
    assert.deepEqual(await botao({ usar_legado: true, alterado_por: 'Fulano', alterado_em: null, env_desligado: false }), [
      'btn btn-sm h-7 py-0 btn-primary',
      'Emergência: voltar todos para a configuração antiga. LIGADA por Fulano: todos os envios usam a configuração antiga.',
      'Desligar a emergência',
    ])
    const servidor = await botao({ usar_legado: false, alterado_por: null, alterado_em: null, env_desligado: true })
    assert.equal(servidor[0], 'btn btn-sm h-7 py-0 btn-primary')
    assert.match(servidor[1], /Ligada pelo servidor \(só o técnico desliga\): todos usam a configuração antiga\. THREEMA_CADASTRO_ATIVO=false no servidor\./)
    assert.equal(servidor[2], 'Ligar a emergência', 'o texto do botão é o de antes')
  }
  {
    // a chave é de verdade: pergunta antes de ligar e de desligar; Cancelar não muda nada
    for (const usar_legado of [false, true]) {
      const perguntas = []
      let resposta = false
      const m = montar('../pages/envios-threema.vue', {
        responder: () => ({ ...LISTA, emergencia: { ...LISTA.emergencia, usar_legado } }),
        confirmar: (t) => { perguntas.push(t); return resposta },
      })
      await m.montar()
      await m.estado.alternarEmergencia()
      assert.match(perguntas[0], usar_legado ? /^Desligar a emergência\? / : /^Ligar a emergência\? /)
      assert.ok(m.chamadas.every((c) => c.method === 'GET'), 'Cancelar não manda nada')
      resposta = true
      await m.estado.alternarEmergencia()
      assert.deepEqual(m.chamadas.filter((c) => c.method !== 'GET').map((c) => [c.url, c.body]), [['/api/threema/emergencia', { usar_legado: !usar_legado }]])
    }
  }
  {
    // quem não pode: a tela é só de admin (o middleware) e, sem a lista, não há botão da emergência
    const m = montar('../pages/envios-threema.vue', { responder: () => { throw new Error('403') }, user: { role: 'user', status: 'active' } })
    await m.montar()
    const html = await m.html()
    assert.doesNotMatch(html, /data-acao="emergencia"/)
    assert.match(html, /Não deu para carregar os envios do Threema/)
  }
  {
    // Grupos e Contatos externos: o mesmo topo; a emergência também, antes do + Incluir (M-558: no
    // lugar do Novo grupo, e também em Contatos; a peça de seleção vem do painel, que aqui não
    // monta); a busca e os menus são só de Envios
    for (const [aba, rotulos] of [['grupos', ['Ligar a emergência', 'Incluir']], ['contatos', ['Ligar a emergência', 'Incluir']]]) {
      const m = montar('../pages/envios-threema.vue', { responder: () => LISTA, query: { aba } })
      await m.montar()
      const html = await m.html()
      assert.equal((html.match(/<h1\b/g) || []).length, 1)
      const barra = html.slice(html.indexOf('data-cadastros-barra'))
      assert.deepEqual([...barra.matchAll(/<button\b[^>]*data-acao="[^"]*"[^>]*>([\s\S]*?)<\/button>/g)].map((x) => x[1].replace(/<[^>]*>/g, '').trim()), rotulos, aba)
      assert.doesNotMatch(barra, /<select|<input/, aba)
    }
    // o + Incluir da barra abre o formulário do painel (M-558: o "Novo grupo" saiu)
    const g = montar('../components/EnviosThreemaGrupos.vue', { responder: () => ({ usuarios: [], grupos: [], contatos: [] }) })
    await g.montar()
    assert.doesNotMatch(await g.html(), /data-form-grupo|novo-grupo/)
    g.expostos.novo()
    assert.match(await g.html(), /data-form-grupo/)
    const m = montar('../pages/envios-threema.vue', { responder: () => LISTA, query: { aba: 'grupos' } })
    assert.match(pagina.template.content, /<EnviosThreemaGrupos v-if="aba === 'grupos'" ref="grupos" @mudou="carregar" \/>/)
    assert.match(pagina.template.content, /data-acao="incluir"\s+@click="incluir"/)
    assert.match(fonte, /if \(aba\.value === 'grupos'\) grupos\.value\?\.novo\(\)/)
    assert.doesNotMatch(pagina.template.content.replace(/<!--[\s\S]*?-->/g, ''), /Novo grupo|novo-grupo/)
    assert.ok('grupos' in m.estado)
  }

  // ---------------------------------------------------------------- a gaveta
  const DETALHE_VIGIA = { ...VIGIA, destinatarios: [], antes: { fonte: 'x', ativo: true, nomes: [], avisos: [] }, regras: [], emergencia: LISTA.emergencia }
  const LOTES = {
    items: [{
      lote_id: 'l1', criado_em: VIGIA.ultimo.criado_em, origem: 'automatico', onde_roda: 'servidor', via: null, ator: null,
      titulo: 'Logística — automação parada:', escopo: null, contexto: 'logistica', total: 2, entregues: 1, falhas: 1, erro_geral: null,
      destinatarios: [
        { nome: 'londres', id: 'TS…', ok: true, http_status: 200, erro: null },
        { nome: 'harry potter', id: 'TS…', ok: false, http_status: 402, erro: 'http_402' },
      ],
    }],
    mais: false,
  }
  {
    const m = montar('../components/EnviosThreemaGaveta.vue', {
      props: { chave: 'logistica.vigia_automacao', regra: null },
      user: { role: 'admin', historico: true, historico_threema: true },
      responder: (url) => (url.endsWith('/registros') ? LOTES : DETALHE_VIGIA),
    })
    await esperar(); await esperar()
    assert.deepEqual(m.chamadas.map((c) => c.url), [
      '/api/threema/envios/logistica.vigia_automacao',
      '/api/threema/envios/logistica.vigia_automacao/registros',
    ])
    assert.deepEqual(m.chamadas[1].query, { limit: 50 })
    const html = await m.html()
    assert.match(html, /role="dialog"/)
    // a faixa âmbar já diz onde mudar: a caixa "só leitura" não repete
    assert.match(html, /data-faixa="legado"[^>]*>Usa a configuração antiga: NF_SEM_ESTOQUE[^<]*Para mudar quem recebe: \.env do servidor/)
    assert.ok(!/data-so-leitura/.test(html), 'sem a mesma frase duas vezes')
    assert.match(html, /De onde vem: NF_SEM_ESTOQUE_THREEMA_RECIPIENTS do servidor/)
    assert.match(html, /data-remetente[^>]*>[^<]*remetente: Logística · sai pela conversa Geral/)
    assert.ok(!/chave logistica\.vigia_automacao</.test(html), 'a chave fica só no title')
    assert.match(html, /title="chave logistica\.vigia_automacao"/)
    assert.match(html, /pill-warning[^>]*>1\/2 receberam/)
    assert.match(html, /harry potter<span class="text-red-700 dark:text-red-400"> \(sem crédito no Threema \(402\)\)/)
    assert.match(html, /Ver todos os envios/)
    assert.deepEqual(m.estado.linkEnvios, { path: '/threema-envios', query: { chave: 'logistica.vigia_automacao', dias: '180' } }, 'a lista abre neste envio')
    assert.match(html, /data-se-desligar[^>]*>\s*Se desligar: os avisos deste período se perdem\./)
    assert.ok(!/TSTL0001/.test(html))
    m.props.chave = null
    await esperar()
    assert.equal(await m.html(), '', 'sem envio, sem gaveta')
  }
  {
    // sem a faixa âmbar (ex.: emergência), a caixa "só leitura" diz onde mudar
    const SEM_FAIXA = { ...DETALHE_VIGIA, faixas: [] }
    const m = montar('../components/EnviosThreemaGaveta.vue', {
      props: { chave: 'logistica.vigia_automacao', regra: null },
      responder: (url) => (url.endsWith('/registros') ? LOTES : SEM_FAIXA),
    })
    await esperar(); await esperar()
    assert.match(await m.html(), /data-so-leitura[^>]*>Ainda usa a configuração antiga\. Para mudar quem recebe: \.env do servidor/)
  }
  {
    // Item 1: as regras, a marcada pelo endereço; sem Histórico para quem não o vê.
    const ITEM1 = {
      ...DETALHE_VIGIA, chave: 'logistica.mensagem_regra', nome: 'Mensagem da regra de status', interruptor: 'fixo', desligavel: false,
      ativo_texto: 'sempre (o interruptor é a Mensagem de cada regra)', escopo_tipo: 'regra_status',
      regras: [
        { id: 'r1', plataforma: 'Mercado Livre', status_plataforma: 'Extraviado', tem_mensagem: true, mensagem: 'Confira o pedido', usa_padrao: false, antes: { nomes: [{ nome: 'harry potter', tipo: 'usuario' }], avisos: [] }, cadastro: [] },
        { id: 'r2', plataforma: null, status_plataforma: 'Atrasado', tem_mensagem: true, mensagem: 'Aviso geral', usa_padrao: true, antes: { nomes: [], avisos: [] }, cadastro: [] },
      ],
    }
    const m = montar('../components/EnviosThreemaGaveta.vue', {
      props: { chave: 'logistica.mensagem_regra', regra: 'r1' },
      user: { role: 'admin' },
      responder: (url) => (url.endsWith('/registros') ? { items: [], mais: false } : ITEM1),
    })
    await esperar(); await esperar()
    const html = await m.html()
    assert.match(html, /data-regra="r1" class="[^"]*ring-2 ring-primary/, 'a regra do endereço fica marcada')
    assert.match(html, /data-regra="r2" class="rounded border px-3 py-2"/)
    assert.match(html, /Quem recebe: [\s\S]*?harry potter/)
    assert.match(html, /usa o padrão do envio/)
    assert.match(html, /sempre \(o interruptor é a Mensagem de cada regra\)/)
    assert.ok(!/Se desligar: /.test(html), 'item 1 não tem desligar')
    assert.ok(!/Ver tudo no Histórico/.test(html))
    assert.match(html, /Nenhum envio registrado/)
  }

  console.log('envios-threema-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
