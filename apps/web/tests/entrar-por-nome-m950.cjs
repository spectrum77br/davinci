// node tests/entrar-por-nome-m950.cjs — M-950 (15/12/2026): a tela Entrar pede o nome, e o Editar
// do usuário abre e salva a pessoa que não tem e-mail.
const assert = require('node:assert/strict')
const ts = require('typescript')
const { montar, recusa, ler, Vue } = require('./montar-no-dom.cjs')

// A loja `auth` de verdade, sem o Pinia: o que ela manda para o servidor.
function loja($fetch) {
  const mod = { exports: {} }
  const codigo = ts.transpileModule(ler('stores/auth.ts').replaceAll('import.meta.server', 'false'), { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
  const requer = (n) => (n === 'pinia'
    ? { defineStore: (_id, o) => () => Object.assign(Vue.reactive(o.state()), o.actions) }
    : { limparSessaoValuation: () => {} })
  new Function('require', 'module', 'exports', '$fetch', 'useRuntimeConfig', mod && codigo)(requer, mod, mod.exports, $fetch, () => ({}))
  return mod.exports.useAuthStore()
}

async function entrar(responder, next) {
  const pedidos = []
  const idas = []
  const auth = loja(async (url, o = {}) => {
    pedidos.push({ url, body: o.body })
    return responder(url, o.body)
  })
  const tela = await montar('pages/login.vue', {
    globais: {
      definePageMeta: () => {}, useAuthStore: () => auth, useRoute: () => ({ query: next ? { next } : {} }),
      useRuntimeConfig: () => ({ public: {} }), navigateTo: (p) => idas.push(p), useNow: () => Vue.ref(new Date()),
    },
  })
  return { tela, pedidos, idas, auth }
}

async function principal() {
  // A tela, como na foto 3 (mais o link do administrador, que fica).
  {
    const eu = { id: 'u1', name: 'harry potter', email: null, status: 'active', role: 'user' }
    const { tela, pedidos, idas, auth } = await entrar((url) => (url.endsWith('/login') ? { user: eu, requires_approval: false } : eu), '/vendas')
    assert.equal(
      tela.texto(),
      'DaVinciEntrarAcesse com seu nome e senha.NomeSenha Entrar Esqueceu a senha? Procure um administrador para redefinir. Acesso por código (administradores)',
    )
    const nome = tela.um('#nome')
    assert.deepEqual(
      ['type', 'autocomplete', 'placeholder', 'autocapitalize'].map((a) => nome.getAttribute(a)),
      ['text', 'username', 'seu nome no DaVinci', 'none'],
    )
    assert.ok(nome.hasAttribute('required'))
    assert.equal(tela.tem('input[type=email]'), false, 'nenhum campo de e-mail para entrar com senha')
    assert.deepEqual(['type', 'autocomplete'].map((a) => tela.um('#password').getAttribute(a)), ['password', 'current-password'])
    // Vai como foi digitado, só sem o espaço das pontas: maiúscula e acento são do servidor.
    await tela.digitar('#nome', '  Harry Potter ')
    assert.equal(await tela.digitar('#password', 'senha-de-hoje'), 'senha-de-hoje', 'a senha de hoje cabe inteira')
    await tela.enviar()
    assert.deepEqual(pedidos.map((p) => p.url), ['/api/auth/login', 'undefined/api/auth/me'].map((u) => u.replace('undefined', '')))
    assert.deepEqual(pedidos[0].body, { nome: 'Harry Potter', senha: 'senha-de-hoje' })
    assert.deepEqual(idas, ['/vendas'])
    assert.equal(auth.user.email, null)
    tela.desmontar()
  }
  // Errado, e sem senha nenhuma na frase.
  {
    const { tela, idas } = await entrar(() => { throw recusa({ code: 'invalid_credentials' }, 401) })
    await tela.digitar('#nome', 'fulano')
    await tela.digitar('#password', '4827')
    await tela.enviar()
    assert.match(tela.texto(), /Nome ou senha incorretos\./)
    assert.doesNotMatch(tela.texto(), /e-mail/i)
    assert.equal(tela.um('#nome').value, 'fulano', 'o nome digitado fica')
    assert.deepEqual(idas, [])
    tela.desmontar()
  }
  // O acesso por código continua: pede o e-mail e manda os dois pedidos de sempre.
  {
    const eu = { id: 'u1', name: 'bill gates', email: 'dono@exemplo.com', status: 'active', role: 'admin' }
    const { tela, pedidos, idas } = await entrar((url) => {
      if (url.endsWith('/request')) return { prefix: 'ABCD', expires_at: '2030-01-01T00:00:00Z' }
      return url.endsWith('/verify') ? { user: eu, requires_approval: false } : eu
    })
    await tela.digitar('#nome', 'bill gates')
    await tela.clicar(tela.botao('Acesso por código (administradores)'))
    assert.match(tela.texto(), /Entrar por código/)
    assert.equal(tela.um('#otp-email').value, '', 'o nome não vai parar no campo do e-mail')
    await tela.digitar('#otp-email', 'Dono@exemplo.com')
    await tela.enviar()
    await tela.digitar('#code', 'abcd1234')
    await tela.enviar()
    assert.deepEqual(pedidos.slice(0, 2).map((p) => [p.url, p.body]), [
      ['/api/auth/request', { email: 'dono@exemplo.com', turnstile_token: undefined }],
      ['/api/auth/verify', { email: 'dono@exemplo.com', code: 'ABCD1234' }],
    ])
    assert.deepEqual(idas, ['/'])
    tela.desmontar()
  }

  // Cadastros › Usuários › Editar: quem não tem e-mail abre, e salvar não manda o campo vazio.
  for (const email of [null, 'fulano@exemplo.com']) {
    const u = {
      id: 'u1', email, name: 'maria', role: 'user', status: 'active', tuta: null, upseller: null, bling_login: null, adspower: null, duoke: null, threema: null,
      stock_tags: null, video_trava_tags: null, commercial_team: null, sales_teams: null, marketing_teams: null, permissions: {}, grupos: [], has_password: false, disabled_at: null,
    }
    const pedidos = []
    const api = async (url, o = {}) => {
      if ((o.method || 'GET') !== 'GET') pedidos.push({ url, metodo: o.method, body: o.body })
      if (url === '/api/acesso/grupos') return { grupos: [], telas: [] }
      return url.startsWith('/api/users/u1') ? structuredClone(u) : []
    }
    const tela = await montar('components/UsuarioEditar.vue', {
      props: { userId: 'u1' },
      globais: { useApi: () => ({ api }), useAuthStore: () => Vue.reactive({ user: { id: 'adm', role: 'admin' } }), confirm: () => true },
      pecas: { UsuarioLojasAtendimento: { render: () => null } },
    })
    const t = tela.texto()
    assert.match(t, /A pessoa entra com o nome e esta senha\./)
    assert.match(t, email ? /fulano@exemplo\.com · .*sem senha, entra só por código\./ : /sem senha, não entra\./)
    assert.doesNotMatch(t, /null|undefined/)
    await tela.enviar()
    const salvo = pedidos.find((p) => p.metodo === 'PATCH')
    assert.equal(salvo.body.name, 'maria')
    assert.equal(salvo.body.email, email ?? undefined)
    assert.equal('email' in salvo.body, !!email)
    tela.desmontar()
  }
  console.log('entrar pelo nome ok')
}
principal().then(() => process.exit(0), (e) => { console.error(e); process.exit(1) })
