// Run from apps/web: node tests/usuarios-selecao-m574.cjs
// M-574 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Configurações › Usuários
// incluir e excluir "como Estoque › Produtos" — a lixeira dos marcados DESABILITA (não apaga). As
// páginas de verdade (pages/users/index.vue e pages/users/[id].vue), a peça de seleção de verdade
// (composables/useSelecaoLote.ts e components/SelecaoLote*.vue) e um DUBLÊ do servidor (os usuários
// na memória; a rota de lote faz em cada um o que o servidor faz: o próprio logado é recusado, o
// desabilitado continua guardado). Só dados FALSOS, nenhuma rede; os cliques de verdade rodam num
// DOM do jsdom. Os testes do pedido:
//  (a) sem a coluna Ações (nem o link "permissões"); caixinha em cada linha e cartão;
//      "17 usuários · 0 selecionados"; lixeira desligada sem marcados;
//  (b) + Incluir (branco, no lugar do "Novo usuário") abre o mesmo cadastro; cria teste1, teste2,
//      teste3 e teste5; a equipe cria o teste4 (admin de teste): "22 usuários";
//  (c) buscar "teste": "5 usuários"; Selecionar todos marca só os 5; × limpa; marcar teste1 e
//      trocar a busca: limpa; o recarregar limpa;
//  (d) página do teste3: sem "Excluir"; as Permissões gravam como hoje; clicar no nome ou na linha
//      abre a página; na caixinha (e no Threema, no Aprovar), não;
//  (e) logado como teste5 (comum): caixinhas, Selecionar todos e lixeira desligados com
//      "Só administrador" (o pedido direto ao servidor: tests/test_users_desabilitar_varios_m574.py);
//  (f) com teste1 e teste2: a janela lista os 2, diz que vai DESABILITAR (não apagar) e o
//      Desabilitar já vem ligado (os avisos do Threema não seguram o botão); Cancelar não muda nada;
//  (g) Desabilitar: "2 desabilitados"; saem da lista; 22 → 20; ficam guardados, desabilitados; quem
//      responde por itens do Imobilizado é recusado com o motivo e segue marcado;
//  (h) logado como teste4: teste4 e teste3; teste4 recusado com o motivo e segue marcado; teste3
//      desabilitado;
//  (i) com o admin de sempre: desabilitar teste4 e teste5 (nenhum de teste fica ativo).
// E o contrato da peça: sem detalhe por usuário, a tela nunca pede o "só conferir" e nada vai como
// confirmado; a recusa da rota inteira (sem permissão, sem rede) deixa todos marcados e na lista;
// a janela aberta fecha se a busca tira um marcado. Os textos novos não citam o sistema de hoje.
const assert = require('node:assert/strict')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile } = require('./topo-cadastros.cjs')

function pagina(rel, id) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const compiled = compileScript(descriptor, { id })
  const template = compileTemplate({ source: descriptor.template.content, filename: rel, id, compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
  assert.deepEqual(template.errors, [], rel)
  return { fonte, compiled, template }
}
const LISTA = pagina('pages/users/index.vue', 'users-m574')
const PESSOA = pagina('pages/users/[id].vue', 'user-m574')

// ═══════════════════════════════════════════════ os módulos (a peça de verdade)
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
function componente(rel) {
  const { descriptor: d, errors: e } = parse(ler(rel), { filename: rel })
  assert.deepEqual(e, [])
  const s = compileScript(d, { id: rel, inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content))(requerer, mod, mod.exports)
  return mod.exports.default
}
const PECA = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((n) => [n, componente(`components/${n}.vue`)]))
const { textoAvisoPessoa } = requerer('~/lib/enviosThreema')

// ═══════════════════════════════════════════════ dados falsos e o dublê do servidor
const AVISO = 'Os usuários marcados serão DESABILITADOS, não apagados: deixam de entrar no sistema e o cadastro continua guardado.'
const PROPRIO = 'Você não pode desabilitar o próprio usuário.'
const NAO_ENCONTRADO = 'Usuário não encontrado (já saiu da lista?).'
// A frase do servidor para quem responde por itens ativos do Imobilizado (a trava de hoje).
const IMOBILIZADO = 'Responde por 2 itens ativos do Imobilizado: transfira antes de desabilitar (na página da pessoa, ao trocar o Status).'
const SEM_CONFERIR = 'Esta tela não tem a conferência por item.'
const FALHA = 'Não deu para concluir agora. Tente de novo.'
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })

let criados = 0
const usuario = (id, extra = {}) => ({
  id, email: `${id}@exemplo.test`, name: id, role: 'user', status: 'active', tuta: null, upseller: null, bling_login: null,
  adspower: null, duoke: null, threema: null, last_login_at: null, disabled_at: null, permissions: {}, has_password: false,
  stock_tags: null, video_trava_tags: null, commercial_team: null, sales_teams: null, marketing_teams: null,
  criado: ++criados, ...extra,
})
// 17 de sempre (3 administradores, entre eles o "admin" logado) e 2 já desabilitados (escondidos).
function BASE() {
  criados = 0
  const b = [usuario('admin', { role: 'admin', name: 'Admin de sempre' })]
  for (let i = 1; i <= 16; i++) b.push(usuario(`p${String(i).padStart(2, '0')}`, { name: `Pessoa ${i}`, role: i <= 2 ? 'admin' : 'user' }))
  b.push(usuario('antigo1', { disabled_at: '2026-01-01T00:00:00Z', status: 'suspended' }))
  b.push(usuario('antigo2', { disabled_at: '2026-01-01T00:00:00Z', status: 'suspended' }))
  return b
}

function dubleApi(estado) {
  const { banco } = estado
  const calls = []
  const falhar = { proxima: null } // 'sem-permissao' | 'rede': a próxima chamada de lote falha inteira
  const threema = { trava: null } // a consulta do Threema espera esta promessa (o botão não espera)
  const logado = () => banco.find((u) => u.id === estado.logado)
  const publico = (u) => { const { criado, ...resto } = u; return structuredClone(resto) }
  const api = async (url, options = {}) => {
    const metodo = options.method ?? 'GET'
    calls.push([metodo, url, options.body])
    if (url === '/api/users/desabilitar-varios') {
      if (logado().role !== 'admin') throw erro(403, { code: 'admin_only' })
      const f = falhar.proxima
      falhar.proxima = null
      if (f === 'sem-permissao') throw erro(403, { code: 'admin_only' })
      if (f === 'rede') throw new TypeError('fetch failed')
      // Como o servidor (sem `conferir_um`): o "só conferir" é recusado sem mexer em nada.
      if (options.body.so_conferir) throw erro(400, SEM_CONFERIR)
      const ids = options.body.ids
      if (ids.length > 1000) return { desabilitados: [], recusados: ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
      const desabilitados = [], recusados = [], notas = []
      for (const id of ids) {
        const u = banco.find((x) => x.id === id)
        if (id === estado.logado) { recusados.push({ id, nome: u.name, motivo: PROPRIO }); continue }
        if (!u) { recusados.push({ id, nome: id, motivo: NAO_ENCONTRADO }); continue }
        if (u.disabled_at) { desabilitados.push(id); notas.push({ id, nome: u.name, motivo: 'já estava desabilitado' }); continue }
        if (u.imobilizado) { recusados.push({ id, nome: u.name, motivo: IMOBILIZADO }); continue }
        u.disabled_at = '2026-12-07T03:00:00Z'
        u.status = 'suspended'
        desabilitados.push(id)
      }
      return { desabilitados, recusados, notas }
    }
    const envios = /^\/api\/threema\/pessoas\/([^/]+)\/envios$/.exec(url)
    if (envios) {
      const u = banco.find((x) => x.id === envios[1])
      if (u.threema === 'QUEBRADO') throw erro(500, 'erro')
      if (!u.threema) return { usuario: { id: u.id, nome: u.name, tem_threema: false }, envios: [], total: 0, unicos: 0, pela_configuracao_antiga: 0 }
      if (threema.trava) await threema.trava
      return ENVIOS(u)
    }
    if (metodo === 'GET' && url.startsWith('/api/users?')) {
      const q = (new URLSearchParams(url.split('?')[1]).get('q') || '').toLowerCase()
      const itens = banco
        .filter((u) => !u.disabled_at)
        .filter((u) => !q || [u.email, u.name || '', u.tuta || ''].some((t) => t.toLowerCase().includes(q)))
        .sort((a, b) => b.criado - a.criado)
      return { items: itens.map(publico), total: itens.length, page: 1, per_page: 100 }
    }
    if (metodo === 'POST' && url === '/api/users') {
      if (logado().role !== 'admin') throw erro(403, { code: 'admin_only' })
      const id = options.body.email.split('@')[0]
      banco.push(usuario(id, { email: options.body.email, name: options.body.name ?? null, status: 'pending' }))
      return publico(banco.at(-1))
    }
    const umUsuario = /^\/api\/users\/([^/?]+)(\/permissions)?$/.exec(url)
    if (umUsuario) {
      const u = banco.find((x) => x.id === umUsuario[1])
      if (metodo === 'PATCH' && umUsuario[2]) u.permissions = JSON.parse(JSON.stringify(options.body.permissions))
      else if (metodo === 'PATCH') Object.assign(u, options.body)
      return publico(u)
    }
    if (url === '/api/marketing/creatives/equipes') return []
    throw new Error(`rota inesperada no dublê: ${metodo} ${url}`)
  }
  return { api, calls, falhar, threema }
}
const ENVIOS = (u) => ({
  usuario: { id: u.id, nome: u.name, tem_threema: true },
  envios: [{ chave: 'margem', nome: 'Margem', painel: 'Ouvidoria', onde_roda: 'servidor', via: 'cadastro', unico: true, grupo: null }],
  total: 1, unicos: 1, pela_configuracao_antiga: 0,
})

// ═══════════════════════════════════════════════ as páginas no jsdom
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const Button = { inheritAttrs: false, setup: (_p, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs }, slots.default?.()) }
const Input = {
  inheritAttrs: false,
  props: ['modelValue'],
  emits: ['update:modelValue'],
  setup: (p, { attrs, emit }) => () => Vue.h('input', { ...attrs, value: p.modelValue ?? '', onInput: (e) => emit('update:modelValue', e.target.value) }),
}
const caixa = (tag) => ({ setup: (_p, { slots, attrs }) => () => Vue.h(tag, attrs, slots.default?.()) })

// O banco é um só para as montagens do mesmo teste (cada login é uma montagem).
async function montar({ estado, rel = 'lista', id = null }) {
  const { api, calls, falhar, threema } = dubleApi(estado)
  const eu = estado.banco.find((u) => u.id === estado.logado)
  const auth = Vue.reactive({ user: { id: eu.id, role: eu.role, status: 'active', permissions: eu.permissions } })
  const rotas = []
  const router = { push: (to) => { rotas.push(to) } }
  const globals = {
    definePageMeta: () => {},
    useApi: () => ({ api }),
    useRouter: () => router,
    useRoute: () => ({ params: { id } }),
    useAuthStore: () => auth,
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'),
    confirm: () => true,
  }
  const { compiled, template } = rel === 'lista' ? LISTA : PESSOA
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requerer, mod, mod.exports, ...Object.values(globals))
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(template.code))(requerer, t, t.exports)
  const comp = { ...mod.exports.default, render: t.exports.render }

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  registrarTopo(app, { user: auth.user, rota: '/users' })
  // O link do Nuxt: navega pelo roteador (sem a navegação do jsdom).
  delete app._context.components.NuxtLink
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to, onClick: (e) => { e.preventDefault(); router.push(p.to) } }, slots.default?.()) })
  app.component('Button', Button)
  app.component('Input', Input)
  for (const n of ['Label', 'Card', 'CardHeader', 'CardTitle', 'CardDescription', 'CardContent']) app.component(n, caixa(n === 'CardTitle' ? 'h3' : n === 'Label' ? 'label' : 'div'))
  app.component('UsuarioLojasAtendimento', caixa('section'))
  for (const [n, c] of Object.entries(PECA)) app.component(n, c)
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
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const texto = (no) => no.textContent.replace(/\s+/g, ' ').trim()
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const linhas = () => $$('tbody tr[data-usuario]').map((tr) => tr.dataset.usuario)
  const linha = (uid) => $(`tbody tr[data-usuario="${uid}"]`)
  const caixaDe = (uid) => $(`tbody tr[data-usuario="${uid}"] input[data-selecionar]`)
  const caixaCartao = (uid) => $(`[data-cartao="${uid}"] input[data-selecionar]`)
  const marcados = () => linhas().filter((uid) => caixaDe(uid).checked)
  const lotes = () => calls.filter(([m, u]) => m === 'POST' && u === '/api/users/desabilitar-varios')
  const buscar = async (q) => {
    const campo = $('input[data-campo="busca"]')
    campo.value = q
    campo.dispatchEvent(new window.Event('input'))
    campo.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter' }))
    await esperar()
  }
  return {
    el, $, $$, clicar, texto, janela, contador, linhas, linha, caixaDe, caixaCartao, marcados, lotes, buscar, calls, falhar, threema, rotas,
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ─────────────── o código: sem a coluna Ações, sem o "excluir" da página da pessoa
  const L = LISTA.fonte
  assert.doesNotMatch(L, />\s*Ações\s*</, 'sem a coluna Ações')
  assert.doesNotMatch(L, />permissões<\/NuxtLink>/, 'sem o link "permissões"')
  assert.doesNotMatch(L, />\s*Novo usuário\s*<\/Button>/, 'sem o botão "Novo usuário"')
  assert.match(L, /<h2 class="text-lg font-semibold">Novo usuário<\/h2>/, 'o cadastro é o mesmo')
  const novo = L.slice(L.indexOf('// ============================================== as marcadas (M-574)'), L.indexOf('const draft = ref({'))
  assert.ok(novo.length > 500)
  assert.doesNotMatch(novo, /bling/i, 'os textos novos não citam o sistema de hoje')
  assert.doesNotMatch(PESSOA.fonte, /removeUser|Trash2|method: 'DELETE'/, 'saiu o "excluir" da página da pessoa')

  const estado = { banco: BASE(), logado: 'admin' }
  const ID = (nome) => estado.banco.find((u) => u.name === nome)?.id

  // ─────────────── (a): a coluna, a barra, o contador
  {
    const t = await montar({ estado })
    // A barra: recarregar | + Incluir | busca | Selecionar todos | lixeira | contador.
    const ordem = [...t.$('h1').parentElement.querySelectorAll('[data-campo], [data-acao], [data-contador]')]
      .map((n) => n.dataset.campo || n.dataset.acao || 'contador')
    assert.deepEqual(ordem, ['recarregar', 'incluir', 'busca', 'selecionar-todos', 'excluir-selecionados', 'contador'], 'sem botões extras')
    assert.equal(t.$('[data-acao="incluir"]').className, 'btn btn-sm h-7 py-0', '+ Incluir branco')
    assert.equal(t.texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(t.$('[data-acao="incluir"] [data-icone="Plus"]'), 'com o +')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').getAttribute('aria-label'), 'Desabilitar selecionados')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true, 'lixeira desligada sem marcados')

    const ths = t.$$('thead th').map(t.texto)
    assert.equal(t.$('thead th').getAttribute('data-coluna'), 'selecao')
    assert.deepEqual(ths, ['', 'Nome', 'E-mail', 'Tuta', 'Upseller', 'Bling', 'AdsPower', 'Duoke', 'Threema', 'Role', 'Status', 'Último login'], 'as colunas de hoje, sem Ações')
    assert.equal(t.linhas().length, 17)
    for (const uid of t.linhas()) {
      assert.equal(t.linha(uid).querySelectorAll('td').length, 12)
      assert.equal(t.linha(uid).querySelector('td').getAttribute('data-coluna'), 'selecao', 'a caixinha é a 1ª')
      assert.ok(t.caixaCartao(uid), 'e no canto do cartão do celular')
    }
    assert.equal(t.caixaDe('p05').getAttribute('aria-label'), 'Selecionar Pessoa 5')
    assert.doesNotMatch(t.el.textContent, /permissões/, 'nenhum "permissões" na lista')
    assert.equal(t.contador(), '17 usuários · 0 selecionados')
    assert.ok(!t.linhas().some((uid) => uid.startsWith('antigo')), 'desabilitado não aparece, como hoje')
    t.fechar()
  }

  // ─────────────── (b), (c), (d): os de teste, a busca, abrir a página
  {
    const t = await montar({ estado })
    // (b) + Incluir abre o mesmo cadastro; cria teste1, teste2, teste3 e teste5.
    for (const n of [1, 2, 3, 5]) {
      await t.clicar('[data-acao="incluir"]')
      const modal = t.$('h2').closest('.fixed')
      assert.equal(t.texto(t.$('h2')), 'Novo usuário')
      const campos = [...modal.querySelectorAll('input')]
      assert.equal(campos.length, 9, 'e-mail, nome, senha e os 6 de hoje')
      campos[0].value = `teste${n}@exemplo.test`
      campos[0].dispatchEvent(new window.Event('input'))
      campos[1].value = `teste${n}`
      campos[1].dispatchEvent(new window.Event('input'))
      await esperar()
      await t.clicar([...modal.querySelectorAll('button')].find((b) => t.texto(b) === 'Criar'))
      assert.equal(t.$('h2'), null, 'o cadastro fechou')
    }
    const criados = t.calls.filter(([m, u]) => m === 'POST' && u === '/api/users').map((c) => c[2])
    assert.deepEqual(criados.map((b) => b.name), ['teste1', 'teste2', 'teste3', 'teste5'])
    assert.equal(t.contador(), '21 usuários · 0 selecionados')
    // A equipe cria o teste4 (admin de teste); o recarregar relê.
    estado.banco.push(usuario('teste4', { role: 'admin' }))
    await t.clicar('[data-acao="recarregar"]')
    assert.equal(t.contador(), '22 usuários · 0 selecionados')
    // Os novos nascem pendentes: o "Aprovar" (era da coluna Ações) fica ao lado do status e não
    // abre a página.
    const aprovar = t.linha('teste1').querySelector('[data-acao="aprovar"]')
    assert.ok(aprovar, 'Aprovar no pendente')
    assert.equal(aprovar.closest('td').querySelector('span').textContent.trim(), 'pending')
    assert.equal(t.linha('p05').querySelector('[data-acao="aprovar"]'), null)
    for (const n of [1, 2, 3, 5]) await t.clicar(t.linha(`teste${n}`).querySelector('[data-acao="aprovar"]'))
    assert.deepEqual(t.calls.filter(([m]) => m === 'PATCH').map((c) => c[2]), Array(4).fill({ status: 'active' }))
    assert.deepEqual(t.rotas, [], 'o Aprovar não abre a página')

    // (c) Buscar "teste": 5; Selecionar todos marca só os 5; × limpa.
    await t.buscar('teste')
    assert.equal(t.contador(), '5 usuários · 0 selecionados')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '5 usuários · 5 selecionados')
    assert.deepEqual(t.marcados().sort(), ['teste1', 'teste2', 'teste3', 'teste4', 'teste5'])
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '5 usuários · 0 selecionados', '× limpa')
    // Marcar teste1 e trocar a busca: limpa.
    await t.clicar(t.caixaDe('teste1'))
    assert.equal(t.contador(), '5 usuários · 1 selecionado')
    await t.buscar('teste1')
    assert.equal(t.contador(), '1 usuário · 0 selecionados', 'trocar a busca limpou')
    // O recarregar limpa (e relê).
    await t.clicar(t.caixaDe('teste1'))
    const leituras = t.calls.filter(([m, u]) => m === 'GET' && u.startsWith('/api/users?')).length
    await t.clicar('[data-acao="recarregar"]')
    assert.equal(t.calls.filter(([m, u]) => m === 'GET' && u.startsWith('/api/users?')).length, leituras + 1)
    assert.equal(t.contador(), '1 usuário · 0 selecionados', 'o recarregar limpou')
    await t.buscar('')
    assert.equal(t.contador(), '22 usuários · 0 selecionados')

    // (d) Clicar no nome ou na linha abre a página; na caixinha (e no Threema), não.
    await t.clicar(t.linha('teste3').querySelector('a'))
    assert.deepEqual(t.rotas, ['/users/teste3'], 'o nome abre (uma vez)')
    await t.clicar(t.linha('teste3').querySelectorAll('td')[2]) // o e-mail
    assert.deepEqual(t.rotas, ['/users/teste3', '/users/teste3'], 'a linha abre')
    await t.clicar(t.caixaDe('teste3'))
    assert.equal(t.caixaDe('teste3').checked, true)
    assert.equal(t.rotas.length, 2, 'a caixinha só marca')
    await t.clicar(t.caixaCartao('teste3'))
    assert.equal(t.caixaDe('teste3').checked, false, 'o cartão é a mesma seleção')
    assert.equal(t.rotas.length, 2)
    await t.clicar(t.$('[data-cartao="teste3"] .text-xs'))
    assert.deepEqual(t.rotas.at(-1), '/users/teste3', 'o cartão abre')
    const n = t.rotas.length
    await t.clicar(t.linha('teste3').querySelectorAll('td')[8].querySelector('button')) // o lápis do Threema
    assert.ok(t.linha('teste3').querySelector('td input:not([data-selecionar])'), 'o Threema abriu para editar')
    assert.equal(t.rotas.length, n, 'o Threema não abre a página')
    t.fechar()

    // (d) A página do teste3: sem "Excluir"; as Permissões gravam como hoje.
    const p = await montar({ estado, rel: 'pessoa', id: 'teste3' })
    assert.equal(p.texto(p.$('h1')), 'teste3')
    const botoes = p.$$('button').map(p.texto)
    assert.ok(!botoes.some((b) => /excluir/i.test(b)), 'sem "Excluir" na página')
    assert.ok(p.$$('h3').some((h) => p.texto(h) === 'Permissões'), 'o cartão Permissões fica')
    const primeira = p.$$('tbody input[type="checkbox"]')[0]
    primeira.click()
    await esperar()
    await p.clicar(p.$$('button').find((b) => p.texto(b) === 'Salvar permissões'))
    const salvou = p.calls.filter(([m, u]) => m === 'PATCH' && u === '/api/users/teste3/permissions')
    assert.equal(salvou.length, 1, 'grava pela rota de hoje')
    assert.ok(Object.values(salvou[0][2].permissions).some((x) => x.view), 'com a permissão marcada')
    assert.ok(Object.values(estado.banco.find((u) => u.id === 'teste3').permissions).some((x) => x.view))
    p.fechar()
  }

  // ─────────────── (e) logado como teste5 (comum): tudo desligado com a dica
  {
    const t = await montar({ estado: { ...estado, logado: 'teste5' } })
    assert.equal(t.contador(), '22 usuários · 0 selecionados')
    for (const s of ['[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]']) assert.equal(t.$(s).disabled, true, s)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Só administrador')
    assert.equal(t.caixaDe('teste1').disabled, true, 'caixinhas desligadas')
    assert.equal(t.caixaDe('teste1').closest('[data-caixa-selecao]').title, 'Só administrador')
    await t.clicar(t.caixaDe('teste1'))
    assert.equal(t.contador(), '22 usuários · 0 selecionados', 'não marca')
    assert.equal(t.lotes().length, 0)
    t.fechar()
  }

  // ─────────────── (f), (g): a janela e o Desabilitar
  {
    const t = await montar({ estado })
    estado.banco.find((u) => u.id === 'teste2').threema = 'TSTE0002' // recebe 1 envio (é a única)
    estado.banco.find((u) => u.id === 'teste1').threema = 'QUEBRADO' // a consulta falha: sem aviso
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true, '(f) sem marcados, desligada')
    await t.clicar(t.caixaDe('teste1'))
    await t.clicar(t.caixaDe('teste2'))
    assert.equal(t.contador(), '22 usuários · 2 selecionados')
    let soltar
    t.threema.trava = new Promise((r) => { soltar = r })
    await t.clicar('[data-acao="excluir-selecionados"]')
    let j = t.janela()
    assert.ok(j, 'abriu a janela')
    assert.equal(t.texto(j.querySelector('[data-texto="titulo"]')), 'Desabilitar selecionados')
    assert.equal(t.texto(j.querySelector('[data-texto="frase"]')), 'Desabilitar os 2 usuários marcados?')
    assert.deepEqual([...j.querySelectorAll('[data-lista-selecao] li')].map(t.texto), ['teste2', 'teste1'], 'os 2, na ordem da tela')
    assert.equal(t.texto(j.querySelector('[data-aviso="desabilitar"]')), AVISO)
    assert.equal(t.texto(j.querySelector('[data-acao="confirmar-selecao"]')), 'Desabilitar')
    assert.equal(j.querySelector('[data-acao="confirmar-selecao"]').disabled, false, 'sem detalhe por usuário: liga assim que abre')
    assert.ok(j.querySelector('[data-aviso="threema-conferindo"]'), 'os avisos do Threema chegando…')
    assert.equal(j.querySelector('[data-aviso="detalhe-carregando"]'), null, '…sem segurar o botão')
    soltar()
    await esperar()
    j = t.janela()
    assert.equal(j.querySelector('[data-aviso="threema-conferindo"]'), null)
    const avisos = [...j.querySelectorAll('[data-aviso="threema"]')].map((p) => p.textContent)
    const esperado = textoAvisoPessoa(ENVIOS(estado.banco.find((u) => u.id === 'teste2')), 'desabilitar este usuário')
    assert.deepEqual(avisos, [esperado.replace(/\nQuer mesmo [^\n]*$/, '')], 'o aviso de hoje do teste2 (o do teste1 falhou: sem aviso)')
    assert.match(avisos[0], /^teste2 recebe 1 envio do Threema\./)
    assert.doesNotMatch(avisos[0], /Quer mesmo/, 'a pergunta é a da janela')
    assert.match(j.querySelector('[data-acao="confirmar-selecao"]').className, /btn-destructive/)
    await t.clicar(j.querySelector('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.lotes().length, 0, 'Cancelar não muda nada')
    assert.equal(t.contador(), '22 usuários · 2 selecionados')
    assert.ok(!estado.banco.find((u) => u.id === 'teste1').disabled_at)

    // (g) Desabilitar: "2 desabilitados"; saem da lista; 22 → 20; ficam guardados, desabilitados.
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.lotes().map((c) => c[2]), [{ ids: ['teste2', 'teste1'], confirmados: [], vistos: {} }], 'só os marcados, numa chamada, nenhum confirmado')
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '2 desabilitados.')
    assert.ok(!t.linhas().includes('teste1') && !t.linhas().includes('teste2'), 'saíram da lista')
    assert.equal(t.contador(), '20 usuários · 0 selecionados')
    for (const id of ['teste1', 'teste2']) {
      const u = estado.banco.find((x) => x.id === id)
      assert.ok(u && u.disabled_at && u.status === 'suspended', `${id} guardado, desabilitado`)
    }
    assert.equal(t.calls.filter(([m]) => m === 'DELETE').length, 0, 'nada é apagado')

    // Quem responde por itens do Imobilizado (em uso) é recusado com o motivo e segue marcado.
    const p03 = estado.banco.find((u) => u.id === 'p03')
    p03.imobilizado = 2
    await t.clicar(t.caixaDe('p03'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '0 desabilitados; 1 recusado:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(t.texto), [`Pessoa 3: ${IMOBILIZADO}`])
    assert.deepEqual(t.marcados(), ['p03'], 'segue marcado')
    assert.ok(t.linhas().includes('p03') && !p03.disabled_at, 'segue ativo e na lista')
    assert.equal(t.contador(), '20 usuários · 1 selecionado')
    await t.clicar('[data-acao="limpar-selecao"]')
    p03.imobilizado = 0
    t.fechar()
  }

  // ─────────────── (h) logado como teste4: ele mesmo é recusado, o teste3 sai
  {
    const t = await montar({ estado: { ...estado, logado: 'teste4' } })
    await t.clicar(t.caixaDe('teste4'))
    await t.clicar(t.caixaDe('teste3'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...t.janela().querySelectorAll('[data-lista-selecao] li')].map(t.texto), ['teste4', 'teste3'])
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '1 desabilitado; 1 recusado:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(t.texto), [`teste4: ${PROPRIO}`])
    assert.deepEqual(t.marcados(), ['teste4'], 'o recusado segue marcado')
    assert.ok(!t.linhas().includes('teste3'), 'teste3 desabilitado')
    assert.equal(t.contador(), '19 usuários · 1 selecionado')
    assert.ok(!estado.banco.find((u) => u.id === 'teste4').disabled_at, 'ninguém se tranca fora')
    t.fechar()
  }

  // ─────────────── a rota recusa inteira (sem permissão, sem rede): todos recusados, marcados e na lista
  {
    const t = await montar({ estado })
    await t.clicar(t.caixaDe('teste4'))
    await t.clicar(t.caixaDe('teste5'))
    for (const [falha, motivo] of [['sem-permissao', 'Só administrador.'], ['rede', FALHA]]) {
      t.falhar.proxima = falha
      await t.clicar('[data-acao="excluir-selecionados"]')
      await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
      assert.equal(t.janela(), null)
      assert.equal(t.texto(t.$('[data-texto="resultado"]')), '0 desabilitados; 2 recusados:', falha)
      assert.deepEqual(t.$$('[data-lista-recusados] li').map(t.texto), [`teste4: ${motivo}`, `teste5: ${motivo}`], falha)
      assert.deepEqual(t.marcados(), ['teste4', 'teste5'], `${falha}: seguem marcados`)
      assert.ok(!estado.banco.find((u) => u.id === 'teste4').disabled_at, `${falha}: ninguém saiu`)
    }
    // A janela aberta fecha se a busca tira um marcado: nada vai ao servidor.
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.janela())
    const antes = t.lotes().length
    await t.buscar('teste4')
    assert.equal(t.janela(), null, 'a janela fechou')
    assert.equal(t.lotes().length, antes, 'nada foi ao servidor')
    assert.equal(t.contador(), '1 usuário · 0 selecionados')
    await t.buscar('')

    // (i) Com o admin de sempre: desabilitar teste4 e teste5.
    await t.clicar(t.caixaDe('teste4'))
    await t.clicar(t.caixaDe('teste5'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '2 desabilitados.')
    assert.equal(t.contador(), '17 usuários · 0 selecionados', 'voltou aos 17 de sempre')
    assert.deepEqual(estado.banco.filter((u) => /^teste/.test(u.id) && !u.disabled_at), [], 'nenhum de teste ativo')
    assert.equal(estado.banco.filter((u) => /^teste/.test(u.id)).length, 5, 'todos guardados (desabilitados)')
    assert.ok(estado.banco.filter((u) => !/^teste/.test(u.id) && !u.id.startsWith('antigo')).every((u) => !u.disabled_at), 'nenhum de sempre mexido')
    assert.ok(t.lotes().every((c) => !c[2].so_conferir && !c[2].confirmados.length), 'nunca o "só conferir", nada confirmado')
    t.fechar()
  }

  console.log('usuarios-selecao-m574: (a)–(i) com as páginas de verdade, a peça da M-550 e o dublê do servidor; ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
