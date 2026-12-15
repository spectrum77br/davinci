// node tests/atendimento-mail-m732.cjs — M-732 (Harry 10/12/2026, Prévia 139): a aba E-mail
// enxuta. Sem rede, sem caixa de verdade. Confere, com o componente de verdade (setup + Vue SSR,
// API falsa):
//  - saem título "E-mail", Cadastrar caixa, as subabas, Configurar, "Conectada"/"Última leitura",
//    a linha Nova mensagem/Rascunhos/Meus envios e a lista CONTAS embaixo das pastas;
//  - UMA linha de filtro, nesta ordem: caixa | busca | Plataforma | Conta | Nova mensagem |
//    Atualizar | Lixeira desta caixa | Desativar respostas | (à direita) a seleção em lote;
//  - Plataforma e Conta com várias escolhas: a lista e os números das pastas só dessas contas
//    (`?loja=a&loja=b`, routers/mail_caixa.py);
//  - o título de cada e-mail: símbolo da plataforma + nome da conta (sem conta: o remetente);
//  - a caixinha de cada e-mail e o Excluir em lote para a Lixeira desta caixa (100 por chamada);
//  - a aba só para administrador (a página) e o atualizar do título fora da aba E-mail.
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
const api = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = () => new Promise((r) => setTimeout(r, 0))

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  return { descriptor, fonte, filename }
}
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const modulos = new Map()
const nuxt = require('./requerer-nuxt.cjs')((nome) => requerer(nome))
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  const m = /^~\/components\/(.+\.vue)$/.exec(nome)
  if (!m) return nome.startsWith('~/') ? nuxt(nome) : require(nome)
  if (!modulos.has(m[1])) {
    const { descriptor } = sfc(`../components/${m[1]}`)
    const mod = { exports: {} }
    if (descriptor.script) new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
    modulos.set(m[1], mod.exports)
  }
  return modulos.get(m[1])
}

// Um componente filho de verdade (script setup + template), para o SSR.
const componentes = new Map()
function componente(arquivo) {
  if (componentes.has(arquivo)) return componentes.get(arquivo)
  const rel = `../components/${arquivo}`
  const { descriptor, filename } = sfc(rel)
  const script = compileScript(descriptor, { id: arquivo, inlineTemplate: false })
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: arquivo, compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(tpl.errors, [], `${arquivo}: template compila`)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const c = { ...mod.exports.default, render: tmod.exports.render }
  componentes.set(arquivo, c)
  return c
}
const FILHOS = ['AtendimentoMailSelo', 'AtendimentoMailPastasDaCaixa', 'AtendimentoIconePlataforma', 'SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado']
function registrar(app) {
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  for (const nome of FILHOS) app.component(nome, componente(`${nome}.vue`))
  app.component('AtendimentoMailFilas', { props: ['isAdmin', 'lojas'], setup: () => () => Vue.h('div', { 'data-filas-stub': '' }) })
  app.component('AtendimentoMailUsuarios', { setup: () => () => Vue.h('div', { 'data-admin-stub': '' }) })
  app.component('AtendimentoMailLixeira', { props: ['mailboxId', 'disabled'], setup: () => () => Vue.h('div', { 'data-mail-trash': '' }) })
  app.component('AtendimentoMailComposer', { props: ['mailboxId', 'mailboxLabel', 'ownAddresses', 'disabled', 'restricted', 'semBarra'], setup: () => () => Vue.h('div', { 'data-composer-stub': '' }) })
  app.component('AtendimentoMailConfigurar', { props: ['mailbox'], setup: () => () => Vue.h('div', { 'data-configurar-stub': '' }) })
  // O corpo em HTML do e-mail aberto (componente dele, desde 98a73730): fora deste teste.
  app.component('AtendimentoMailBody', { props: ['html', 'text', 'attachments'], setup: () => () => Vue.h('div', { 'data-body-stub': '' }) })
}
async function ssr(comp, props) {
  const a = Vue.createSSRApp({ render: () => Vue.h(comp, props) })
  registrar(a)
  return semComentarios(await renderToString(a))
}

// ------------------------------------------------ a Central dele, de verdade
// O setup roda fora de um app (os `watch` ficam vivos); o HTML sai de um app
// SSR com o MESMO estado. Só os globais que o teste DELE também dá (nada de
// nextTick/localStorage na Central).
function montarCentral(props, respostas) {
  const { descriptor, filename } = sfc('../components/AtendimentoMail.vue')
  const script = compileScript(descriptor, { id: 'mail', inlineTemplate: false })
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: 'mail', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(tpl.errors, [])
  const chamadas = []
  const perguntas = []
  // A ordem de chamada E de resposta (a lista demora um pouco, como a rota que indexa).
  const eventos = []
  const responder = async (url, opts = {}) => {
    chamadas.push({ url, metodo: opts.method || 'GET', body: opts.body })
    eventos.push(`chamou ${url}`)
    for (const [chave, valor] of Object.entries(respostas)) {
      if (url === chave || url.startsWith(`${chave}?`)) {
        if (url.includes('/lista?')) { await esperar(); await esperar() }
        const v = await (typeof valor === 'function' ? valor(url, opts) : valor)
        eventos.push(`respondeu ${url}`)
        if (v instanceof Error) throw v
        return structuredClone(v)
      }
    }
    throw new Error(`rota inesperada: ${url}`)
  }
  const montados = []
  const relogios = []
  const g = {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch,
    onMounted: (fn) => montados.push(fn), onBeforeUnmount: () => {},
    useApi: () => ({ url: (v) => v, api: responder }),
    crypto: { randomUUID: () => '00000000-0000-4000-8000-000000000000' },
    window: { addEventListener: () => {}, removeEventListener: () => {}, confirm: (t) => { perguntas.push(t); return true } },
    document: { hidden: false, addEventListener: () => {}, removeEventListener: () => {} }, setInterval: () => 1, clearInterval: () => {},
    setTimeout: (fn, ms) => { relogios.push({ fn, ms }); return relogios.length }, clearTimeout: () => {},
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const reativo = Vue.reactive({ ...props })
  const bruto = comp.setup(reativo, { emit: () => {}, expose: () => {}, attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  return {
    estado, chamadas, perguntas, relogios, eventos,
    html: () => ssr(filho, reativo),
    async montar() { for (const fn of montados) await fn(); await assentar() },
  }
}
// O watch da caixa roda no próximo tick; as chamadas, nas promessas seguintes.
async function assentar() { for (let i = 0; i < 6; i++) { await Vue.nextTick(); await esperar() } }

// ------------------------------------------------ dados de exemplo
const caixa = { id: 'box1', label: 'Principal — Tuta', address: '061083.jf@tuta.com', aliases: ['061083.jf@tuta.com', '21max@tuta.com'], state: 'online', send_enabled: true, can_send: true, last_sync_at: null }
const JLAS2 = 'f:11111111-1111-4111-8111-111111111111'
const BARBOSA = 'f:33333333-3333-4333-8333-333333333333'
const KFA = 'f:44444444-4444-4444-8444-444444444444'
const URANYX = 'm:22222222-2222-4222-8222-222222222222'
const lojas = [
  { chave: JLAS2, tipo: 'loja', rotulo: 'JLAS2 · ML', plataforma: 'ml', loja: 'JLAS2', quantidade: 2, total: 2 },
  { chave: BARBOSA, tipo: 'loja', rotulo: 'BARBOSA · ML', plataforma: 'ml', loja: 'BARBOSA', quantidade: 1, total: 1 },
  { chave: KFA, tipo: 'loja', rotulo: 'KFA · Shopee', plataforma: 'shopee', loja: 'KFA', quantidade: 4, total: 4 },
  { chave: URANYX, tipo: 'site', rotulo: 'Site Uranyx', plataforma: 'site', loja: 'Uranyx', quantidade: 1, total: 1 },
  { chave: 'sem_loja', tipo: 'sem_loja', rotulo: 'sem loja', plataforma: null, loja: null, quantidade: 1, total: 1 },
  { chave: 'seguranca', tipo: 'seguranca', rotulo: 'segurança', plataforma: null, loja: null, quantidade: 1, total: 1 },
]
// As pastas: com `loja`, a quantidade é só a dessas contas (a soma das escolhidas).
const pastasResp = (url) => {
  const escolhidas = new URL(url, 'https://davinci.invalid').searchParams.getAll('loja')
  const soma = escolhidas.length ? lojas.filter((l) => escolhidas.includes(l.chave)).reduce((s, l) => s + l.quantidade, 0) : 10
  return {
    pastas: [
      { id: null, nome: 'Todas', caminho: null, tipo: 'todas', quantidade: soma, total: 10 },
      { id: 's1', nome: 'Entrada', caminho: null, tipo: 'sistema', quantidade: soma, total: 10 },
    ],
    lojas, faltam: 0,
  }
}
const selo = (chave) => {
  const l = lojas.find((x) => x.chave === chave)
  return { tipo: l.tipo, rotulo: l.rotulo, plataforma: l.plataforma, loja: l.loja, chave, provavel: true }
}
const item = (id, chave, k = {}) => ({
  id, recebido_em: '2026-12-10T11:00:00Z', direcao: 'inbound', tem_anexos: false, ponte: null, de: 'cliente@exemplo.com', de_nome: 'Ana Cliente',
  assunto: `Assunto ${id}`, assunto_oculto: false, pasta: { id: 's1', nome: 'Entrada', tipo: 'sistema' }, selo: selo(chave), ...k,
})
const pagina = { itens: [
  item('e1', JLAS2, { assunto: 'Pergunta <b>importante</b>' }),
  item('e2', 'seguranca', { de: 'no-reply@mercadolivre.com', de_nome: 'Mercado Livre', assunto: 'e-mail de acesso/código', assunto_oculto: true }),
  item('e3', KFA, { pasta: { id: 's2', nome: 'Enviados', tipo: 'sistema' } }),
  item('e4', 'sem_loja', { de_nome: null, de: 'fornecedor@exemplo.com' }),
], proximo: null, faltam: 0 }

async function principal() {
  // ------------------------------------------------ o contrato (servidor, página, editor)
  {
    const rotas = api('routers/mail_caixa.py')
    assert.equal((rotas.match(/loja: list\[str\] \| None = Query\(default=None\)/g) || []).length, 2, 'pastas e lista aceitam várias contas')
    assert.match(rotas, /def _lojas\(valores: list\[str\] \| None\)/)
    assert.match(rotas, /_MAX_LOJAS = 300/)
    const pagina = fs.readFileSync(path.resolve(__dirname, '../pages/atendimento.vue'), 'utf8')
    assert.match(pagina, /const veAbaEmail = computed\(\(\) => ehAdmin\.value\)\n/, 'a aba E-mail só para administrador')
    // M-893: o atualizar do título saiu; o da Caixa fica na barra dela (dentro do v-if="naCaixa"), fora da aba E-mail.
    const barra = pagina.slice(pagina.indexOf('<div v-if="naCaixa" class="flex flex-wrap items-center gap-2">'))
    const daCaixa = barra.slice(0, barra.indexOf('<!-- Caixa: lojas | fila | conversa + pedido -->'))
    assert.match(daCaixa, /data-acao="caixa-atualizar"/, 'o Atualizar só na Caixa')
    assert.equal((pagina.match(/data-acao="caixa-atualizar"/g) || []).length, 1)
    const composer = fs.readFileSync(path.resolve(__dirname, '../components/AtendimentoMailComposer.vue'), 'utf8')
    assert.ok(!composer.includes('data-mail-composer-toolbar'), 'a linha Nova mensagem | Rascunhos | Meus envios sai da aba (apagada de vez na M-733)')
    assert.match(composer, /defineExpose\(\{ open, composeAllowed \}\)/)
    const mail = sfc('../components/AtendimentoMail.vue').descriptor.template.content
    const tpl = semComentarios(mail)
    for (const saiu of ['Cadastrar caixa', 'data-mail-sections', '<AtendimentoMailFilas', '<AtendimentoMailUsuarios', '<AtendimentoMailConfigurar', 'Última leitura', 'states[mailbox.state]', 'data-mail-store-filter', 'AtendimentoMailSelo :selo="item.store"']) {
      assert.ok(!tpl.includes(saiu), `saiu: ${saiu}`)
    }
    assert.equal((tpl.match(/:lojas="\[\]"/g) || []).length, 2, 'a coluna e o seletor de pastas sem a lista CONTAS')
  }

  // ------------------------------------------------ a linha do filtro
  const m = montarCentral({ isAdmin: true, isRoleAdmin: true, canOperate: true, canView: true, stores: [] }, {
    '/api/mail/mailboxes': { items: [caixa] },
    '/api/mail/mailboxes/box1/lista': pagina,
    '/api/mail/mailboxes/box1/pastas': (url) => pastasResp(url),
    '/api/atendimento/email/lixeira-lote': (url, opts) => ({
      excluidos: opts.body.itens.map((i) => i.id).filter((id) => id !== 'e2'),
      falhas: opts.body.itens.some((i) => i.id === 'e2') ? [{ id: 'e2', code: 'email_envio_pendente' }] : [],
    }),
  })
  await m.montar()
  const aberturas = []
  m.estado.composer = { composeAllowed: true, open: async (...a) => { aberturas.push(a) } }
  const urls = () => m.chamadas.map((c) => c.url)
  const ultima = (trecho) => urls().filter((u) => u.includes(trecho)).at(-1)
  let html = await m.html()
  const linha = html.slice(html.indexOf('data-mail-filtro>'), html.indexOf('data-mail-pastas-coluna'))
  const ordem = ['data-mail-caixa', 'data-mail-search', 'data-mail-filtro-plataforma', 'data-mail-filtro-conta', 'data-mail-nova', 'data-mail-atualizar', 'data-mail-trash', 'data-mail-respostas', 'data-selecao']
  const posicoes = ordem.map((a) => linha.indexOf(a))
  assert.ok(posicoes.every((p) => p >= 0), `tudo na linha: ${ordem.filter((_, i) => posicoes[i] < 0)}`)
  assert.deepEqual([...posicoes].sort((a, b) => a - b), posicoes, 'na ordem pedida')
  assert.match(linha, /<option value="box1">Principal — Tuta<\/option>/)
  assert.match(linha, /placeholder="Buscar por nome, assunto ou remetente…"/)
  assert.match(linha, /data-mail-nova>Nova mensagem<\/button>/)
  assert.match(linha, /class="[^"]*bg-amber-400[^"]*"[^>]*data-mail-nova/, 'Nova mensagem em amarelo')
  assert.match(linha, /data-mail-respostas>Desativar respostas<\/button>/)
  assert.match(linha, /data-acao="selecionar-todos"/)
  assert.match(linha, /data-acao="excluir-selecionados"/)
  for (const saiu of [/<h2[^>]*>[\s\S]*?E-mail<\/h2>/, /Cadastrar caixa/, /data-mail-sections/, /Conectada/, /Última leitura/, /Configurar/, /Rascunhos do DaVinci/, /Meus envios/, /data-mail-lojas-bloco/, /data-loja=/, /data-mail-selo/]) {
    assert.doesNotMatch(html, saiu, String(saiu))
  }
  // A Nova mensagem abre o mesmo editor de antes.
  m.estado.novaMensagem()
  assert.deepEqual(aberturas, [['new', null]])

  // ------------------------------------------------ o título de cada e-mail
  const linhaDe = (id) => html.slice(html.indexOf(`data-mail-item="${id}"`), html.indexOf('</button>', html.indexOf(`data-mail-item="${id}"`)))
  assert.match(linhaDe('e1'), /data-mail-item-titulo>[^]*?aria-label="ML"[^]*?<span class="truncate">JLAS2<\/span><\/span>/, '[ML] JLAS2')
  assert.match(linhaDe('e1'), /Pergunta &lt;b&gt;importante&lt;\/b&gt;[^]*data-mail-item-folder[^]*Entrada/, 'embaixo: o assunto e a pasta')
  assert.doesNotMatch(linhaDe('e1'), /Ana Cliente|JLAS2 · ML/)
  assert.match(linhaDe('e3'), /aria-label="Shopee"[^]*?<span class="truncate">KFA<\/span>/, '[Shopee] KFA')
  assert.match(linhaDe('e2'), /data-mail-item-titulo>[^]*?Mercado Livre<\/span>/, 'sem conta: o remetente')
  assert.match(linhaDe('e4'), /data-mail-item-titulo>[^]*?fornecedor@exemplo\.com<\/span>/)
  assert.equal((html.match(/data-selecionar/g) || []).length, 4, 'uma caixinha por e-mail')

  // ------------------------------------------------ Plataforma (uma ou várias)
  m.estado.abrirMenu('plataforma')
  html = await m.html()
  const menuP = html.slice(html.indexOf('data-mail-plataforma-menu'), html.indexOf('data-mail-filtro-conta'))
  assert.match(menuP, /data-mail-plataforma="ml"[^]*?>ML<[^]*?>3<\/span>/, 'ML: 2 + 1')
  assert.match(menuP, /data-mail-plataforma="shopee"[^]*?>4<\/span>/)
  assert.doesNotMatch(menuP, /segurança|sem loja/, 'sem loja e segurança não são plataforma')
  m.estado.alternarPlataforma('ml'); await assentar()
  assert.equal(ultima('/lista?'), `/api/mail/mailboxes/box1/lista?limite=50&loja=${encodeURIComponent(JLAS2)}&loja=${encodeURIComponent(BARBOSA)}`, 'as contas do ML (em ordem)')
  assert.equal(ultima('/pastas'), `/api/mail/mailboxes/box1/pastas?loja=${encodeURIComponent(JLAS2)}&loja=${encodeURIComponent(BARBOSA)}`, 'os números das pastas também')
  assert.equal(m.estado.folders[0].quantidade, 3, 'Todas: só o que essas contas receberam')
  m.estado.alternarPlataforma('shopee'); await assentar()
  assert.equal(new URL(ultima('/lista?'), 'https://x.invalid').searchParams.getAll('loja').length, 3, 'ML + Shopee')
  assert.equal(m.estado.folders[0].quantidade, 7)

  // ------------------------------------------------ Conta (Buscar conta…, Marcar todas · Limpar)
  m.estado.abrirMenu('conta')
  html = await m.html()
  let menuC = html.slice(html.indexOf('data-mail-conta-menu'))
  menuC = menuC.slice(0, menuC.indexOf('</ul>'))
  assert.match(menuC, /placeholder="Buscar conta…"/)
  assert.match(menuC, /data-mail-conta-todas>Marcar todas<\/button>[^]*?·[^]*?data-mail-conta-limpar>Limpar<\/button>/)
  assert.match(menuC, /data-mail-conta="[^"]+"[^]*?aria-label="ML"[^]*?>JLAS2<\/span>[^]*?>2<\/span>/, 'símbolo + nome + quantidade')
  assert.doesNotMatch(menuC, /Uranyx/, 'com plataformas escolhidas, só as contas delas')
  m.estado.buscaConta = 'jla'
  assert.deepEqual(m.estado.contasNoMenu.map((c) => c.chave), [JLAS2])
  m.estado.alternarConta(JLAS2); await assentar()
  assert.equal(ultima('/lista?'), `/api/mail/mailboxes/box1/lista?limite=50&loja=${encodeURIComponent(JLAS2)}`, 'a conta marcada manda')
  assert.equal(m.estado.folders[0].quantidade, 2)
  m.estado.buscaConta = ''
  m.estado.limparPlataformas(); await assentar()
  assert.deepEqual([...m.estado.plataformasEscolhidas], [])
  assert.deepEqual([...m.estado.contasEscolhidas], [JLAS2], 'limpar as plataformas não tira a conta marcada')
  // Escolher uma plataforma tira as contas marcadas que não são dela.
  m.estado.alternarPlataforma('shopee'); await assentar()
  assert.deepEqual([...m.estado.contasEscolhidas], [])
  assert.equal(new URL(ultima('/lista?'), 'https://x.invalid').searchParams.getAll('loja').join(), KFA)
  m.estado.limparPlataformas(); m.estado.alternarConta(JLAS2); await assentar()
  m.estado.marcarTodasContas(); await assentar()
  assert.deepEqual([...m.estado.contasEscolhidas].sort(), [BARBOSA, JLAS2, KFA, URANYX].sort())
  const antes = m.chamadas.length
  m.estado.marcarTodasContas(); await assentar()
  assert.equal(m.chamadas.length, antes, 'nada mudou: não relê')
  m.estado.limparContas(); await assentar()
  assert.equal(ultima('/lista?'), '/api/mail/mailboxes/box1/lista?limite=50')
  assert.equal(ultima('/pastas'), '/api/mail/mailboxes/box1/pastas')
  m.estado.fecharMenu()

  // ------------------------------------------------ a seleção e o Excluir em lote
  html = await m.html()
  m.estado.selecao.alternarTodos()
  assert.equal(m.estado.selecao.selecionados.length, 4, 'Selecionar todos marca os carregados')
  await m.estado.selecao.abrir(m.estado.selecao.excluir)
  assert.match(m.estado.selecao.frase, /^4 e-mails vão para a Lixeira desta caixa\. Dá para desfazer/, 'pergunta com a quantidade')
  await m.estado.selecao.confirmar(); await assentar()
  const lotes = m.chamadas.filter((c) => c.url === '/api/atendimento/email/lixeira-lote')
  assert.equal(lotes.length, 1)
  assert.equal(lotes[0].metodo, 'POST')
  assert.deepEqual(lotes[0].body, { tipo: 'emails', itens: [{ id: 'e1' }, { id: 'e2' }, { id: 'e3' }, { id: 'e4' }] })
  assert.deepEqual(m.estado.selecao.resultado.feitos.sort(), ['e1', 'e3', 'e4'])
  assert.equal(m.estado.selecao.resultado.recusados[0].id, 'e2')
  assert.match(m.estado.selecao.resultado.recusados[0].motivo, /resposta pendente/)
  assert.ok(m.chamadas.slice(m.chamadas.indexOf(lotes[0])).some((c) => c.url.includes('/lista?')), 'relê a lista depois')
  // Mais de 100: em partes de 100.
  m.estado.messages = Array.from({ length: 150 }, (_, i) => ({ id: `x${i}`, subject: `S${i}`, from_address: '', from_name: '', received_at: '2026-12-10T11:00:00Z', direction: 'inbound', folder: 'Entrada', has_attachments: false, store: null, folder_id: 's1', subject_hidden: false, conversation_id: null }))
  m.estado.selecao.limpar()
  m.estado.selecao.alternarTodos()
  await m.estado.selecao.abrir(m.estado.selecao.excluir)
  assert.match(m.estado.selecao.frase, /^150 e-mails vão para a Lixeira desta caixa/)
  await m.estado.selecao.confirmar(); await assentar()
  const partes = m.chamadas.filter((c) => c.url === '/api/atendimento/email/lixeira-lote').slice(1)
  assert.deepEqual(partes.map((c) => c.body.itens.length), [100, 50])

  // Quem não gerencia a caixa: a caixinha fica desligada (e a lixeira não liga).
  const leitor = montarCentral({ isAdmin: false, canView: true, stores: [] }, {
    '/api/mail/mailboxes': { items: [{ ...caixa, so_leitura: true }] },
    '/api/mail/mailboxes/box1/lista': pagina,
    '/api/mail/mailboxes/box1/pastas': (url) => pastasResp(url),
  })
  await leitor.montar()
  assert.equal(leitor.estado.selecao.podeMarcar, false)
  const htmlLeitor = await leitor.html()
  assert.doesNotMatch(htmlLeitor, /data-mail-respostas|data-mail-trash/)

  console.log('ok — atendimento-mail-m732: linha do filtro na ordem, Plataforma/Conta com várias escolhas e números das pastas, título [plataforma] conta, seleção e Excluir em lote (100 por vez), aba só de admin')
}

principal().catch((erro) => { console.error(erro); process.exit(1) })
