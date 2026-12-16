// node tests/senha-quatro-numeros-m948.cjs — M-948 (15/12/2026): a senha de 4 números no Editar do
// usuário, e o que a tela Entrar diz quando a pessoa está bloqueada ou travada.
const assert = require('node:assert/strict')
const { montar, requerer, recusa, ler, Vue } = require('./montar-no-dom.cjs')

const S = requerer('~/lib/senha')

function pessoa(o = {}) {
  return {
    id: 'u1', email: 'fulano@exemplo.com', name: 'fulano', role: 'user', status: 'active', tuta: null, upseller: null, bling_login: null,
    adspower: null, duoke: null, threema: null, stock_tags: null, video_trava_tags: null, commercial_team: null, sales_teams: null,
    marketing_teams: null, permissions: {}, grupos: [], has_password: true, disabled_at: null, ...o,
  }
}

async function editar(alvo, { eu = 'adm', responder = () => null } = {}) {
  const chamadas = []
  const api = async (url, opts = {}) => {
    chamadas.push({ url, metodo: opts.method || 'GET', body: opts.body })
    if (url === `/api/users/${alvo.id}/password`) return responder(opts.body)
    if (url === `/api/users/${alvo.id}`) return structuredClone(alvo)
    if (url === '/api/acesso/grupos') return { grupos: [], telas: [] }
    return []
  }
  const tela = await montar('components/UsuarioEditar.vue', {
    props: { userId: alvo.id },
    globais: { useApi: () => ({ api }), useAuthStore: () => Vue.reactive({ user: { id: eu, role: 'admin' } }), confirm: () => true },
    pecas: { UsuarioLojasAtendimento: { render: () => null } },
  })
  return { tela, chamadas, senhas: () => chamadas.filter((c) => c.url.endsWith('/password')) }
}

async function entrar(erro) {
  const tela = await montar('pages/login.vue', {
    globais: {
      definePageMeta: () => {}, useAuthStore: () => ({ login: async () => { throw erro } }), useRoute: () => ({ query: {} }),
      useRuntimeConfig: () => ({ public: {} }), navigateTo: () => {}, useNow: () => Vue.ref(new Date()),
    },
  })
  await tela.enviar()
  const t = tela.texto()
  tela.desmontar()
  return t
}

async function principal() {
  // O que o campo aceita: só números, no máximo 4.
  assert.equal(S.soQuatroNumeros('a4b8 2-7 99'), '4827')
  assert.equal(S.soQuatroNumeros('0417'), '0417', 'o zero da frente fica')
  assert.equal(S.soQuatroNumeros('٤٨٢٧'), '', 'algarismo de outro alfabeto não')
  assert.equal(S.soQuatroNumeros(null), '')
  assert.equal(S.fraseMuitasTentativas(900), 'Muitas tentativas. Tente de novo em 15 minutos.')
  assert.equal(S.fraseMuitasTentativas(841), 'Muitas tentativas. Tente de novo em 15 minutos.')
  assert.equal(S.fraseMuitasTentativas(60), 'Muitas tentativas. Tente de novo em 1 minuto.')
  assert.equal(S.fraseMuitasTentativas(undefined), 'Muitas tentativas. Aguarde antes de tentar novamente.')

  // Cadastros › Usuários › Editar: o campo Senha.
  {
    const { tela, senhas } = await editar(pessoa())
    const campo = tela.um('[data-campo=senha]')
    assert.equal(campo.getAttribute('inputmode'), 'numeric')
    assert.equal(campo.getAttribute('maxlength'), '4')
    assert.equal(campo.getAttribute('placeholder'), 'nova senha (4 números)')
    assert.doesNotMatch(tela.texto() + campo.placeholder, /caracteres/)
    assert.equal(await tela.digitar('[data-campo=senha]', 'abc'), '', 'letra não entra')
    assert.equal(tela.um('[data-acao=senha]').disabled, true)
    assert.equal(await tela.digitar('[data-campo=senha]', '48'), '48')
    await tela.clicar('[data-acao=senha]')
    assert.match(tela.texto(), /A senha tem 4 números\./)
    assert.equal(senhas().length, 0, 'incompleta: nem pergunta ao servidor')
    assert.equal(await tela.digitar('[data-campo=senha]', '4827'), '4827')
    await tela.clicar('[data-acao=senha]')
    assert.deepEqual(senhas().map((c) => [c.metodo, c.body]), [['POST', { password: '4827' }]])
    assert.match(tela.texto(), /Senha definida\./)
    assert.equal(tela.um('[data-campo=senha]').value, '', 'a senha não fica na tela')
    tela.desmontar()
  }
  // Senha fácil: quem recusa é o servidor, e a tela mostra a frase dele.
  {
    const { tela, senhas } = await editar(pessoa({ has_password: false }), { responder: () => { throw recusa({ code: 'senha_obvia', mensagem: 'Senha fácil demais. Escolha outra.' }) } })
    assert.equal(tela.um('[data-campo=senha]').placeholder, 'definir senha (4 números)')
    await tela.digitar('[data-campo=senha]', '1234')
    await tela.clicar('[data-acao=senha]')
    assert.equal(senhas().length, 1)
    assert.match(tela.texto(), /Senha fácil demais\. Escolha outra\./)
    tela.desmontar()
  }
  // O Salvar da janela também grava a senha digitada (antes fechava e a jogava fora).
  {
    const { tela, chamadas, senhas } = await editar(pessoa())
    await tela.digitar('[data-campo=senha]', '48')
    await tela.enviar('form')
    assert.match(tela.texto(), /Nada foi salvo\. Senha de acesso: A senha tem 4 números\./)
    assert.deepEqual([senhas().length, chamadas.filter((c) => c.metodo === 'PATCH').length], [0, 0], 'incompleta: nada é gravado')
    await tela.digitar('[data-campo=senha]', '4827')
    await tela.enviar('form')
    assert.deepEqual(chamadas.filter((c) => c.metodo !== 'GET').map((c) => c.metodo + ' ' + c.url), ['POST /api/users/u1/password', 'PATCH /api/users/u1'])
    assert.deepEqual(senhas()[0].body, { password: '4827' })
    tela.desmontar()
  }
  {
    const { tela, chamadas } = await editar(pessoa(), { responder: () => { throw recusa({ code: 'senha_obvia', mensagem: 'Senha fácil demais. Escolha outra.' }) } })
    await tela.digitar('[data-campo=senha]', '1234')
    await tela.enviar('form')
    assert.match(tela.texto(), /Nada foi salvo\. Senha de acesso: Senha fácil demais\. Escolha outra\./)
    assert.equal(chamadas.filter((c) => c.metodo === 'PATCH').length, 0)
    // O e-mail apagado: uma frase, e não o erro técnico do servidor.
    await tela.digitar('[data-campo=senha]', '')
    await tela.digitar('input[type=email]', '')
    await tela.enviar('form')
    assert.match(tela.texto(), /O e-mail não pode ficar vazio/)
    assert.equal(chamadas.filter((c) => c.metodo === 'PATCH').length, 0)
    tela.desmontar()
  }
  // Outro administrador: sem campo, como antes. O próprio: com campo.
  {
    const outro = await editar(pessoa({ role: 'admin' }))
    assert.equal(outro.tela.tem('[data-campo=senha]'), false)
    assert.match(outro.tela.texto(), /Não dá para trocar a senha de outro administrador\./)
    outro.tela.desmontar()
    const eu = await editar(pessoa({ role: 'admin' }), { eu: 'u1' })
    assert.equal(eu.tela.tem('[data-campo=senha]'), true)
    eu.tela.desmontar()
  }

  // O Gerentão (a IA) não é pessoa: a senha dele fica em outra tela.
  {
    const { tela } = await editar(pessoa({ role: 'admin', name: 'Gerentão', open_id: 'gerente:x', has_password: false }))
    const t = tela.um('[data-secao=senha]').textContent
    assert.match(t, /a senha dele fica em Cadastros › Usuários › Tarefas › Gerentes do OpenBot\./)
    assert.doesNotMatch(t, /entra só por código|outro administrador/)
    assert.equal(tela.tem('[data-campo=senha]'), false)
    tela.desmontar()
  }

  // A tela Entrar: bloqueada, travada, e o resto como antes.
  assert.match(await entrar(recusa({ code: 'rate_limited', retry_after: 900 }, 429)), /Muitas tentativas\. Tente de novo em 15 minutos\./)
  assert.match(await entrar(recusa({ code: 'rate_limited', retry_after: 290 }, 429)), /Tente de novo em 5 minutos\./)
  assert.match(await entrar(recusa({ code: 'acesso_travado', mensagem: 'x' }, 403)), /Acesso travado\. Procure um administrador\./)
  assert.match(await entrar(recusa({ code: 'suspended' }, 403)), /Conta suspensa\. Procure o administrador\./)

  // A senha de hoje (8 letras ou mais) continua entrando: o campo da tela Entrar não corta nada.
  const login = ler('pages/login.vue')
  const campo = login.slice(login.indexOf('id="password"'), login.indexOf('/>', login.indexOf('id="password"')))
  assert.doesNotMatch(campo, /maxlength|inputmode|campoDaSenha/)
  console.log('senha de 4 números ok')
}
principal().then(() => process.exit(0), (e) => { console.error(e); process.exit(1) })
