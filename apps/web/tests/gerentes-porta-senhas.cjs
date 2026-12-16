// Run from apps/web: node tests/gerentes-porta-senhas.cjs
// Eduardo, 14/12/2026: porta de leitura dos gerentes do OpenBot. Cadastros › Usuários › Tarefas ganhou o botão
// "Gerentes do OpenBot" (só do administrador), com a janela que cadastra a senha de cada gerente. O que estas
// travas protegem:
//  - components/GerentesPortaSenhas.vue montado de verdade (jsdom), com um servidor dublê em memória: lê
//    GET /api/gerentes-openbot ao abrir; mostra ativa e revogada; cadastra (POST) só com nome, áreas e digital;
//    muda as áreas (PATCH); revoga com confirm (DELETE); mostra os erros da API em português; fecha no Esc;
//  - a senha nunca passa pela tela: a digital errada não sai daqui, e a senha colada por engano (que também tem 64
//    letras) some do campo na hora;
//  - pages/tarefas.vue montada de verdade: o botão e a janela só para o administrador.
// Só dados FALSOS; nada de rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/tarefas',
  pretendToBeVisual: true,
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
// Toda pergunta fica anotada; a resposta é a do caso (confirm inesperado aparece na conta).
let perguntas = []
let responder = true
globalThis.confirm = (frase) => { perguntas.push(frase); return responder }
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const icones = new Proxy({}, { get: (_, nome) => ({ render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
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
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

// O mundo de cada montagem (a pessoa e o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useAuthStore: () => ({ isAdmin: G.user.role === 'admin', user: G.user }),
  useToasts: () => ({ error() {}, success() {}, warning() {}, info() {} }),
  useState: (_k, ini) => Vue.ref(ini()),
}
function componente(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return mod.exports.default
}
const Janela = componente('../components/GerentesPortaSenhas.vue')
const Pagina = componente('../pages/tarefas.vue')

const nada = { render: () => null }
const PECAS = {
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots }) => () => Vue.h('button', { type: p.type || 'button', disabled: p.disabled }, slots.default?.()) },
  Label: { setup: (_p, { slots }) => () => Vue.h('label', slots.default?.()) },
  Input: {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue'],
    setup: (p, { emit }) => () => Vue.h('input', { type: p.type || 'text', value: p.modelValue, onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
}

// ---------------------------------------------------------------- o servidor dublê
const AREAS = [
  { chave: 'vendas', rotulo: 'Vendas' },
  { chave: 'estoque', rotulo: 'Estoque' },
  { chave: 'contas', rotulo: 'Contas' },
  { chave: 'sistema', rotulo: 'Sistema' },
]
const haMin = (n) => new Date(Date.now() - n * 60000).toISOString()
const D = (letra) => letra.repeat(64)
const ADMIN = { id: 'u-adm', role: 'admin' }
const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })

function mundo({ user = ADMIN, itens } = {}) {
  const w = {
    user,
    chamadas: [], // [método, url, corpo]
    falhar: null, // { 'POST': erro }: a próxima chamada do método cai com ele
    itens: itens ?? [
      { id: 'g-1', nome: 'Gerente de Vendas', areas: ['vendas', 'estoque'], api_toda: false, criado_por: 'Eduardo', created_at: '2026-12-14T15:00:00Z', last_used_at: haMin(12), revoked_at: null },
      { id: 'g-0', nome: 'Gerente antigo', areas: ['contas'], api_toda: false, criado_por: null, created_at: '2026-12-13T15:00:00Z', last_used_at: null, revoked_at: '2026-12-14T16:00:00Z' },
    ],
  }
  w.gravacoes = () => w.chamadas.filter(([m]) => m !== 'GET')
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body && JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    if (url === '/api/tarefas') return []
    if (url.startsWith('/api/users?')) return { items: [] }
    if (w.falhar?.[metodo]) {
      const e = w.falhar[metodo]
      delete w.falhar[metodo]
      throw e
    }
    if (url === '/api/gerentes-openbot' && metodo === 'GET') return JSON.parse(JSON.stringify({ areas: AREAS, itens: w.itens }))
    if (url === '/api/gerentes-openbot' && metodo === 'POST') {
      const item = { id: 'g-novo', nome: opts.body.nome, areas: opts.body.areas, api_toda: opts.body.api_toda, criado_por: 'Eduardo', created_at: haMin(0), last_used_at: null, revoked_at: null }
      w.itens.unshift(item)
      return { ...item }
    }
    const g = w.itens.find((x) => url === `/api/gerentes-openbot/${x.id}`)
    if (g && metodo === 'PATCH') return { ...Object.assign(g, opts.body) }
    if (g && metodo === 'DELETE') return void (g.revoked_at = haMin(0))
    throw new Error(`rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

// ---------------------------------------------------------------- a montagem
function ferramentas(el) {
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  return {
    $, $$, clicar,
    digitar: async (s, valor) => { $(s).value = valor; $(s).dispatchEvent(new window.Event('input')); await esperar() },
    tecla: async (key) => { window.dispatchEvent(new window.KeyboardEvent('keydown', { key })); await esperar() },
    linha: (nome) => $$('tr[data-gerente]').find((tr) => tr.dataset.gerente === nome),
    // A caixinha de uma área, dentro de um pedaço da tela.
    caixa: (dentro, rotulo) => [...dentro.querySelectorAll('label')].find((l) => texto(l) === rotulo).querySelector('input'),
  }
}
async function montarJanela(w) {
  G = w
  perguntas = []
  responder = true
  const el = document.body.appendChild(document.createElement('div'))
  const fechou = []
  const app = Vue.createApp({ render: () => Vue.h(Janela, { onFechar: () => fechou.push(1) }) })
  app.config.warnHandler = (msg) => { throw new Error(`aviso do Vue: ${msg}`) }
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  app.mount(el)
  await esperar()
  return { ...ferramentas(el), fechou, fim: () => { app.unmount(); el.remove() } }
}
async function montarPagina(user) {
  G = mundo({ user })
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  for (const n of ['CadastrosTopo', 'RouteTabs', 'SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado']) app.component(n, nada)
  app.component('GerentesPortaSenhas', Janela)
  app.mount(el)
  await esperar()
  return { ...ferramentas(el), el, w: G, fim: () => { app.unmount(); el.remove() } }
}

;(async () => {
  // ── a lista: ativa e revogada, áreas pelo rótulo, último uso; o diálogo e o Esc
  {
    const w = mundo()
    const t = await montarJanela(w)
    assert.deepEqual(w.chamadas, [['GET', '/api/gerentes-openbot', undefined]], 'lê a lista ao abrir')
    const dialogo = t.$('[role="dialog"]')
    assert.equal(dialogo.getAttribute('aria-modal'), 'true')
    assert.equal(texto(document.getElementById(dialogo.getAttribute('aria-labelledby'))), 'Gerentes do OpenBot')
    assert.equal(document.activeElement, dialogo, 'o foco entra na janela')
    assert.match(texto(dialogo), /se ele só lê as áreas marcadas ou se usa a API toda/)
    // O comando da tela é o do LEIAME (passo 2), com a pasta: sem ela o porta.py não roda.
    assert.equal(texto(t.$('[data-comando]')), 'DAVINCI_GERENTE_DIR="<pasta do gerente>" python3 ~/OpenBot/Shared/davinci/porta/porta.py senha')
    assert.ok(ler('../../gerente-porta/LEIAME.md').includes(texto(t.$('[data-comando]')).replace('pasta do gerente', 'pasta do agente')), 'igual ao LEIAME')
    assert.match(texto(dialogo), /A senha nasce no Mac mini\. Rode lá este comando, com a pasta do gerente no lugar de <pasta do gerente>:/)
    assert.match(texto(dialogo), /Aqui entra só a digital: a senha nunca passa por esta tela/)
    assert.deepEqual(t.$$('thead th').map(texto), ['Gerente', 'Acesso', 'Criada em/por', 'Último uso', 'Situação', ''])
    assert.deepEqual(t.$$('tr[data-gerente]').map((tr) => tr.dataset.gerente), ['Gerente de Vendas', 'Gerente antigo'], 'na ordem do servidor')
    const ativa = t.linha('Gerente de Vendas')
    assert.equal(texto(ativa.querySelector('[data-rotulos]')), 'Vendas, Estoque', 'os rótulos, não as chaves')
    assert.match(texto(ativa.children[2]), /^14\/12\/26, \d\d:\d\d Eduardo$/)
    assert.equal(texto(ativa.querySelector('[data-coluna="ultimo-uso"]')), 'há 12 min')
    assert.match(ativa.querySelector('[data-coluna="ultimo-uso"]').title, /^\d\d\/\d\d\/\d\d, \d\d:\d\d$/, 'a data no title')
    assert.equal(texto(ativa.querySelector('[data-coluna="situacao"]')), 'Ativa')
    assert.doesNotMatch(ativa.className, /opacity-50/)
    assert.equal(ativa.querySelector('[data-acao="salvar-areas"]'), null, 'sem mudança, sem Salvar')
    const antiga = t.linha('Gerente antigo')
    assert.match(antiga.className, /opacity-50/, 'a revogada fica apagadinha')
    assert.equal(texto(antiga.querySelector('[data-coluna="situacao"]')), 'Revogada')
    assert.equal(texto(antiga.querySelector('[data-coluna="ultimo-uso"]')), 'nunca')
    assert.equal(antiga.querySelector('button'), null, 'a revogada não tem ação')
    assert.deepEqual([...t.$('[data-campo="areas"]').querySelectorAll('label')].map(texto), AREAS.map((a) => a.rotulo), 'as áreas são as do servidor')
    // Fecha no Esc, no X e no fundo; a outra tecla não fecha.
    await t.tecla('a')
    assert.equal(t.fechou.length, 0)
    await t.tecla('Escape')
    await t.clicar('[data-acao="fechar"]')
    await t.clicar('[data-janela="gerentes-openbot"]')
    assert.equal(t.fechou.length, 3)
    await t.clicar('[role="dialog"]')
    assert.equal(t.fechou.length, 3, 'clicar dentro não fecha')
    t.fim()
    await t.tecla('Escape')
    assert.equal(t.fechou.length, 3, 'fechada, não ouve mais o teclado')
  }
  {
    const t = await montarJanela(mundo({ itens: [] }))
    assert.equal(texto(t.$('[data-vazio]')), 'nenhum gerente cadastrado ainda')
    t.fim()
  }
  console.log('PASS lista: ativa e revogada, rótulos, último uso, diálogo e Esc')

  // ── cadastrar: o que falta é dito aqui (sem POST); depois, o POST com o corpo certo
  {
    const w = mundo()
    const t = await montarJanela(w)
    const nova = () => t.$('[data-novo-gerente]')
    const erroNovo = () => texto(t.$('[data-erro-novo]'))
    const digital = () => t.$('[data-campo="digital"]')
    await t.clicar('[data-acao="cadastrar"]')
    assert.equal(erroNovo(), 'Escreva o nome do gerente.')
    await t.digitar('[data-campo="nome"]', '  Gerente de Estoque ')
    await t.clicar('[data-acao="cadastrar"]')
    assert.equal(erroNovo(), 'Marque ao menos uma área.')
    await t.clicar(t.caixa(nova(), 'Sistema'))
    await t.clicar(t.caixa(nova(), 'Estoque'))
    await t.clicar('[data-acao="cadastrar"]')
    assert.match(erroNovo(), /^A digital tem 64 letras e números \(0 a 9 e "a" a "f"\)\. Ela aparece no Mac mini quando você roda o comando acima com a pasta do gerente\.$/)
    await t.digitar('[data-campo="digital"]', 'ab12')
    await t.clicar('[data-acao="cadastrar"]')
    assert.match(erroNovo(), /; aqui há 4\. Ela aparece no Mac mini/)
    await t.digitar('[data-campo="digital"]', `${D('a')}b`)
    await t.clicar('[data-acao="cadastrar"]')
    assert.match(erroNovo(), /; aqui há 65\./)
    // A senha do porta.py (token_urlsafe) também tem 64 letras: colada por engano, some na hora.
    const senha = 'kQ3xZ-tW_9LmP0sVbN7yRfGhJ2cDeA8uTiOoXzKqWvYlBnMrSpCdEfGhIjKlMnOp'
    assert.equal(senha.length, 64)
    for (const colada of [senha, `DAVINCI_GERENTE_TOKEN=${senha}`]) {
      await t.digitar('[data-campo="digital"]', colada)
      assert.equal(digital().value, '', 'o campo se apaga')
      assert.match(erroNovo(), /^Isso não é a digital, e o campo foi apagado\./)
      assert.ok(!document.documentElement.outerHTML.includes(senha), 'a senha não fica em lugar nenhum da tela')
    }
    await t.clicar('[data-acao="cadastrar"]')
    assert.deepEqual(w.gravacoes(), [], 'nada disso saiu da tela')
    // A linha inteira que o porta.py mostra vale: entra só a digital, em minúsculas.
    await t.digitar('[data-campo="digital"]', `digital (sha256): ${D('AB').slice(0, 64)} `)
    assert.equal(digital().value, D('ab').slice(0, 64))
    assert.equal(t.$('[data-erro-novo]'), null)
    await t.clicar('[data-acao="cadastrar"]')
    assert.deepEqual(w.gravacoes(), [['POST', '/api/gerentes-openbot', { nome: 'Gerente de Estoque', areas: ['estoque', 'sistema'], digital: D('ab').slice(0, 64), api_toda: false }]])
    assert.deepEqual(w.chamadas.at(-1).slice(0, 2), ['GET', '/api/gerentes-openbot'], 'relê a lista')
    assert.equal(texto(t.linha('Gerente de Estoque').querySelector('[data-rotulos]')), 'Estoque, Sistema')
    assert.equal(t.$('[data-campo="nome"]').value, '', 'o formulário limpa')
    assert.equal(digital().value, '')
    assert.deepEqual([...nova().querySelectorAll('input:checked')].map((i) => i.dataset.acesso), ['areas'], 'volta ao só ler')
    t.fim()
  }
  console.log('PASS cadastrar: digital inválida e senha colada não saem da tela; POST só com nome, áreas e digital')

  // ── a API toda (o Gerentão, 15/12/2026): sem escolher área, pergunta antes, e não se edita depois
  {
    const w = mundo()
    const t = await montarJanela(w)
    await t.digitar('[data-campo="nome"]', 'Gerentão')
    await t.digitar('[data-campo="digital"]', D('e'))
    await t.clicar('[data-acesso="toda"]')
    assert.equal(t.$('[data-campo="areas"]'), null, 'as áreas somem: ele vê todas')
    assert.match(texto(t.$('[data-campo="acesso"]')), /Antes de cada mudança o DaVinci avisa o gerente.*Senhas, acessos e pagamentos continuam só com você\./)
    responder = false
    await t.clicar('[data-acao="cadastrar"]')
    assert.match(perguntas.at(-1), /^Liberar a API toda para "Gerentão"\? Ele vai poder ler e mudar o DaVinci/)
    assert.deepEqual(w.gravacoes(), [], 'o "não" não grava')
    responder = true
    await t.clicar('[data-acao="cadastrar"]')
    assert.deepEqual(w.gravacoes(), [['POST', '/api/gerentes-openbot', { nome: 'Gerentão', areas: AREAS.map((a) => a.chave), digital: D('e'), api_toda: true }]])
    const linha = t.linha('Gerentão')
    assert.equal(texto(linha.querySelector('[data-rotulos]')), 'API toda')
    assert.equal(linha.querySelector('[data-acao="mudar-areas"]'), null)
    assert.ok(linha.querySelector('[data-acao="revogar"]'), 'mas dá para cortar')
    t.fim()
  }
  console.log('PASS API toda: pergunta antes, manda todas as áreas e só se revoga')

  // ── erros da API no cadastro: em português, e o que foi escrito fica
  {
    const w = mundo()
    const t = await montarJanela(w)
    await t.digitar('[data-campo="nome"]', 'Gerente de Vendas')
    await t.clicar(t.caixa(t.$('[data-novo-gerente]'), 'Vendas'))
    await t.digitar('[data-campo="digital"]', D('c'))
    const CASOS = [
      [recusa(409, { code: 'nome_de_usuario' }), /^Esse nome já é de um usuário, mesmo que desabilitado \(Cadastros › Usuários\)\. Escreva outro\.$/],
      [recusa(409, { code: 'nome_repetido' }), /^Já existe um gerente ativo com esse nome\. Escreva outro ou, para trocar a senha dele, revogue a antiga antes\.$/],
      [recusa(409, { code: 'digital_repetida' }), /^Essa digital já foi cadastrada \(as revogadas também contam\)\. Cada gerente tem a própria senha: crie outra com o comando acima e a pasta dele\.$/],
      [recusa(403, { code: 'admin_only' }), /^Só o administrador cuida dos gerentes do OpenBot\.$/],
      [recusa(422, [{ loc: ['body', 'nome'], msg: 'String should have at most 80 characters', input: 'x' }]), /^Confira o nome: de 1 a 80 letras\.$/],
      [recusa(422, [{ loc: ['body', 'areas', 0], msg: 'Value error' }, { loc: ['body', 'digital'], msg: 'x' }]), /^Confira as áreas: marque ao menos uma da lista\. Confira a digital: são 64 letras e números\.$/],
      [recusa(422, { code: 'outro' }), /^O DaVinci recusou os dados: confira o nome, as áreas e a digital\.$/],
      [new Error('fetch failed'), /^Não deu para cadastrar o gerente\. Tente de novo\.$/],
    ]
    for (const [erro, frase] of CASOS) {
      w.falhar = { POST: erro }
      await t.clicar('[data-acao="cadastrar"]')
      assert.match(texto(t.$('[data-erro-novo]')), frase)
      assert.equal(t.$('[data-campo="nome"]').value, 'Gerente de Vendas', 'o formulário não perde o que foi escrito')
      assert.equal(t.$('[data-campo="digital"]').value, D('c'))
    }
    assert.equal(w.gravacoes().length, CASOS.length)
    t.fim()
  }
  console.log('PASS erros do cadastro: 409, 403, 422 e rede, em português')

  // ── mudar as áreas: Salvar só quando mudou; PATCH com as áreas na ordem do servidor
  {
    const w = mundo()
    const t = await montarJanela(w)
    const linha = () => t.linha('Gerente de Vendas')
    const salvar = () => linha().querySelector('[data-acao="salvar-areas"]')
    await t.clicar(linha().querySelector('[data-acao="mudar-areas"]'))
    assert.deepEqual([...linha().querySelectorAll('input:checked')].map((i) => i.value), ['vendas', 'estoque'])
    assert.equal(salvar(), null, 'nada mudou ainda')
    await t.clicar(t.caixa(linha(), 'Contas'))
    assert.equal(texto(salvar()), 'Salvar áreas')
    await t.clicar(t.caixa(linha(), 'Contas'))
    assert.equal(salvar(), null, 'voltou ao que era: sem Salvar')
    await t.clicar(t.caixa(linha(), 'Vendas'))
    await t.clicar(t.caixa(linha(), 'Estoque'))
    assert.equal(salvar().disabled, true, 'sem nenhuma área não salva')
    // "cancelar" descarta.
    assert.equal(texto(linha().querySelector('[data-acao="mudar-areas"]')), 'cancelar')
    await t.clicar(linha().querySelector('[data-acao="mudar-areas"]'))
    assert.equal(texto(linha().querySelector('[data-rotulos]')), 'Vendas, Estoque')
    // Agora de verdade: tira a Estoque e põe a Sistema e a Contas.
    await t.clicar(linha().querySelector('[data-acao="mudar-areas"]'))
    for (const r of ['Estoque', 'Sistema', 'Contas']) await t.clicar(t.caixa(linha(), r))
    await t.clicar(salvar())
    assert.deepEqual(w.gravacoes(), [['PATCH', '/api/gerentes-openbot/g-1', { areas: ['vendas', 'contas', 'sistema'] }]])
    assert.equal(texto(linha().querySelector('[data-rotulos]')), 'Vendas, Contas, Sistema', 'a edição fechou, com as áreas novas')
    // Falhou: a edição continua aberta, com o motivo.
    await t.clicar(linha().querySelector('[data-acao="mudar-areas"]'))
    await t.clicar(t.caixa(linha(), 'Contas'))
    w.falhar = { PATCH: new Error('rede') }
    await t.clicar(salvar())
    assert.equal(texto(t.$('[data-erro]')), 'Gerente de Vendas: não deu para salvar as áreas. Tente de novo.')
    assert.ok(salvar(), 'a mudança não se perde')
    // Revogada em outra aba (409): a lista é relida, a edição fecha e o motivo fica.
    w.itens[0].revoked_at = haMin(1)
    w.falhar = { PATCH: recusa(409, { code: 'revogada' }) }
    await t.clicar(salvar())
    assert.equal(texto(t.$('[data-erro]')), 'Gerente de Vendas: Esse gerente já foi revogado: as áreas dele não mudam mais.')
    assert.equal(texto(linha().querySelector('[data-coluna="situacao"]')), 'Revogada')
    assert.equal(linha().querySelector('input, button'), null)
    t.fim()
  }
  console.log('PASS mudar áreas: PATCH só com mudança, cancelar, falha e revogada em outra aba')

  // ── revogar: pergunta antes; o "não" não grava
  {
    const w = mundo()
    const t = await montarJanela(w)
    const botao = () => t.linha('Gerente de Vendas').querySelector('[data-acao="revogar"]')
    responder = false
    await t.clicar(botao())
    assert.equal(perguntas.length, 1)
    assert.match(perguntas[0], /^Revogar a senha do gerente "Gerente de Vendas"\? Ele perde o acesso ao DaVinci na hora/)
    assert.deepEqual(w.gravacoes(), [], 'o "não" não grava')
    responder = true
    await t.clicar(botao())
    assert.deepEqual(w.gravacoes(), [['DELETE', '/api/gerentes-openbot/g-1', undefined]])
    assert.equal(texto(t.linha('Gerente de Vendas').querySelector('[data-coluna="situacao"]')), 'Revogada')
    assert.equal(botao(), null)
    assert.equal(perguntas.length, 2, 'só o revogar pergunta')
    t.fim()
  }
  // A lista recusada: a frase, sem formulário.
  {
    const w = mundo()
    w.falhar = { GET: recusa(403, { code: 'admin_only' }) }
    const t = await montarJanela(w)
    assert.equal(texto(t.$('[data-erro]')), 'Só o administrador cuida dos gerentes do OpenBot.')
    assert.equal(t.$('[data-novo-gerente]'), null)
    assert.equal(t.$('[data-vazio]'), null, 'sem a lista, não diz que está vazia')
    t.fim()
  }
  console.log('PASS revogar com confirm (DELETE) e a lista recusada')

  // ── Cadastros › Usuários › Tarefas: o botão só para o administrador, depois do Conector
  {
    const t = await montarPagina(ADMIN)
    const botoes = t.$$('button').map(texto)
    assert.equal(botoes.indexOf('Gerentes do OpenBot'), botoes.indexOf('Conector do Claude') + 1, 'logo depois do Conector')
    assert.equal(t.$('[data-janela="gerentes-openbot"]'), null, 'fechada ao entrar')
    assert.ok(!t.w.chamadas.some(([, u]) => u.includes('gerentes-openbot')), 'e nada lido antes de abrir')
    await t.clicar('[data-acao="gerentes-openbot"]')
    assert.ok(t.$('[data-janela="gerentes-openbot"]'), 'abriu')
    assert.equal(t.$$('tr[data-gerente]').length, 2)
    await t.tecla('Escape')
    assert.equal(t.$('[data-janela="gerentes-openbot"]'), null, 'o Esc fecha')
    t.fim()
  }
  {
    const t = await montarPagina({ id: 'p-ana', role: 'user' })
    assert.ok(t.$$('button').map(texto).includes('recarregar'), 'a tela abriu')
    assert.ok(!texto(t.el).includes('Gerentes do OpenBot'), 'sem o botão')
    assert.equal(t.$('[data-acao="gerentes-openbot"]'), null)
    t.fim()
  }
  console.log('PASS tarefas.vue: o botão e a janela só para o administrador')
  console.log('ok: gerentes-porta-senhas')
})().catch((e) => { console.error(e); process.exit(1) })
