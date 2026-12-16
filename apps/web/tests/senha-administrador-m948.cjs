// node tests/senha-administrador-m948.cjs — M-948: a senha NOVA do administrador, dos dois jeitos.
// Quem decide é o servidor; as duas telas só leem o `senha_longa` do /api/auth/me.
const assert = require('node:assert/strict')
const { montar, requerer, recusa, Vue } = require('./montar-no-dom.cjs')

const S = requerer('~/lib/senha')
const CURTA = 'A senha de administrador tem 8 letras ou mais.'
const QUATRO = 'A senha tem 4 números.'

async function trocarSenha(user, responder = () => null) {
  const pedidos = []
  const tela = await montar('components/AppTrocarSenha.vue', {
    globais: {
      useAuthStore: () => Vue.reactive({ user }),
      useApi: () => ({ api: async (url, o = {}) => { pedidos.push(o.body); return responder() } }),
      useToasts: () => ({ success: () => {} }),
    },
  })
  return { tela, pedidos, erro: (c) => (tela.tem(`[data-erro=${c}]`) ? tela.um(`[data-erro=${c}]`).textContent : '') }
}

async function editar(alvo, eu) {
  const senhas = []
  const pessoa = {
    email: null, name: 'fulano', status: 'active', tuta: null, upseller: null, bling_login: null, adspower: null, duoke: null,
    threema: null, stock_tags: null, commercial_team: null, sales_teams: null, marketing_teams: null,
    permissions: {}, grupos: [], has_password: true, disabled_at: null, ...alvo,
  }
  const api = async (url, opts = {}) => {
    if (url === `/api/users/${alvo.id}/password`) return senhas.push(opts.body), null
    if (url === `/api/users/${alvo.id}`) return structuredClone(pessoa)
    if (url === '/api/acesso/grupos') return { grupos: [], telas: [] }
    return []
  }
  const tela = await montar('components/UsuarioEditar.vue', {
    props: { userId: alvo.id },
    globais: { useApi: () => ({ api }), useAuthStore: () => Vue.reactive({ user: eu }), confirm: () => true },
    pecas: { UsuarioCaixas: 'components/UsuarioCaixas.vue' },
  })
  return { tela, senhas }
}

async function principal() {
  assert.deepEqual([S.faltaNaSenha('482', false), S.faltaNaSenha('4827', false)], [QUATRO, ''])
  assert.deepEqual([S.faltaNaSenha('4827', true), S.faltaNaSenha('1234567', true), S.faltaNaSenha('12345678', true)], [CURTA, CURTA, ''])

  // Trocar senha. Sem o campo (o /me de antes) e com false: 4 números, como está hoje.
  for (const user of [{ id: 'a', role: 'admin' }, { id: 'a', role: 'admin', senha_longa: false }]) {
    const { tela, pedidos } = await trocarSenha(user)
    for (const c of ['nova', 'repetir']) {
      assert.equal(tela.um(`[data-campo=${c}]`).getAttribute('maxlength'), '4')
      assert.equal(tela.um(`[data-campo=${c}]`).getAttribute('inputmode'), 'numeric')
    }
    await tela.digitar('[data-campo=atual]', 'senha-de-hoje')
    assert.equal(await tela.digitar('[data-campo=nova]', 'cavalo-amarelo'), '', 'letra não entra')
    await tela.digitar('[data-campo=nova]', '4827')
    await tela.digitar('[data-campo=repetir]', '4827')
    await tela.enviar('form')
    assert.deepEqual(pedidos, [{ senha_atual: 'senha-de-hoje', senha_nova: '4827' }])
    tela.desmontar()
  }
  // Com a longa: letras entram, o teclado é o comum e o mínimo é 8.
  {
    const { tela, pedidos, erro } = await trocarSenha({ id: 'a', role: 'admin', senha_longa: true })
    for (const c of ['nova', 'repetir']) {
      assert.equal(tela.um(`[data-campo=${c}]`).getAttribute('maxlength'), '128')
      assert.equal(tela.um(`[data-campo=${c}]`).hasAttribute('inputmode'), false)
      assert.equal(tela.um(`[data-campo=${c}]`).type, 'password')
    }
    await tela.digitar('[data-campo=atual]', 'senha-de-hoje')
    await tela.digitar('[data-campo=nova]', '4827')
    await tela.digitar('[data-campo=repetir]', '4827')
    await tela.enviar('form')
    assert.deepEqual([erro('nova'), pedidos], [CURTA, []])
    assert.equal(await tela.digitar('[data-campo=nova]', 'cavalo-amarelo'), 'cavalo-amarelo')
    await tela.digitar('[data-campo=repetir]', 'cavalo-')
    assert.equal(erro('repetir'), '', 'ainda digitando: não reclama')
    await tela.digitar('[data-campo=repetir]', 'cavalo-amarela')
    assert.equal(erro('repetir'), 'As duas senhas não batem')
    await tela.digitar('[data-campo=repetir]', 'cavalo-amarelo')
    await tela.enviar('form')
    assert.deepEqual(pedidos, [{ senha_atual: 'senha-de-hoje', senha_nova: 'cavalo-amarelo' }])
    tela.desmontar()
  }
  // A recusa do servidor também vai embaixo da Nova senha.
  {
    const { tela, erro } = await trocarSenha({ id: 'a', senha_longa: false }, () => { throw recusa({ code: 'senha_curta', mensagem: CURTA }) })
    for (const [c, v] of [['atual', 'x'], ['nova', '4827'], ['repetir', '4827']]) await tela.digitar(`[data-campo=${c}]`, v)
    await tela.enviar('form')
    assert.equal(erro('nova'), CURTA)
    tela.desmontar()
  }

  // Cadastros › Usuários › Editar: a longa é só do próprio administrador; a de outra pessoa, 4 números.
  const eu = { id: 'a', role: 'admin', senha_longa: true }
  for (const [alvo, quem, longa] of [[{ id: 'a', role: 'admin' }, eu, true], [{ id: 'b', role: 'user' }, eu, false], [{ id: 'a', role: 'admin' }, { ...eu, senha_longa: false }, false]]) {
    const { tela, senhas } = await editar(alvo, quem)
    const campo = tela.um('[data-campo=senha]')
    assert.equal(campo.getAttribute('maxlength'), longa ? '128' : '4')
    assert.equal(campo.placeholder, longa ? '8 letras ou mais' : '4 números')
    await tela.digitar('[data-campo=senha]', longa ? '4827' : '48')
    assert.equal(tela.um('[data-acao=senha]').disabled, true)
    await tela.tecla(campo, 'Enter')
    assert.ok(tela.texto().includes(longa ? CURTA : QUATRO))
    assert.deepEqual(senhas, [])
    await tela.digitar('[data-campo=senha]', longa ? 'cavalo-amarelo' : '4827')
    await tela.clicar('[data-acao=senha]')
    assert.deepEqual(senhas, [{ password: longa ? 'cavalo-amarelo' : '4827' }])
    tela.desmontar()
  }
  console.log('senha do administrador ok')
}
principal().then(() => process.exit(0), (e) => { console.error(e); process.exit(1) })
