// node tests/senha-letras-e-numeros-m978.cjs — M-978 (16/12/2026): a senha de letras e números
// (pelo menos 2 de cada) no Editar do usuário e na Trocar senha, sem a senha longa do administrador;
// e o que a tela Entrar diz quando a pessoa está bloqueada ou travada (M-948). Até a M-978 eram 4
// números (senha-quatro-numeros-m948 e senha-administrador-m948, que viraram este).
const assert = require('node:assert/strict')
const { montar, requerer, recusa, ler, Vue } = require('./montar-no-dom.cjs')

const S = requerer('~/lib/senha')

function pessoa(o = {}) {
  return {
    id: 'u1', email: 'fulano@exemplo.com', name: 'fulano', role: 'user', status: 'active', tuta: null, upseller: null, bling_login: null,
    adspower: null, threema: null, stock_tags: null, sales_teams: null,
    marketing_teams: null, permissions: {}, grupos: [], has_password: true, disabled_at: null, ...o,
  }
}

async function editar(alvo, { eu = 'adm', senhaLonga, responder = () => null } = {}) {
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
    globais: { useApi: () => ({ api }), useAuthStore: () => Vue.reactive({ user: { id: eu, role: 'admin', senha_longa: senhaLonga } }), confirm: () => true },
    pecas: { UsuarioCaixas: 'components/UsuarioCaixas.vue' },
  })
  return { tela, chamadas, senhas: () => chamadas.filter((c) => c.url.endsWith('/password')) }
}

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
  // A regra, igual à do servidor (services/senha_trava): as do texto do Harry e mais.
  assert.equal(S.FRASE_DA_SENHA, 'A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).')
  assert.equal(S.DICA_DA_SENHA, 'Mínimo de 2 letras e 2 números (ex.: ab12).')
  // Sem teclado numérico; no celular, sem maiúscula automática nem corretor (revisão da junção).
  assert.deepEqual(S.CAMPO_DA_SENHA_NOVA, { maxlength: 128, autocapitalize: 'none', autocorrect: 'off', spellcheck: false })
  const celular = (campo) => [campo.getAttribute('autocapitalize'), campo.getAttribute('autocorrect'), campo.getAttribute('spellcheck')]
  const CELULAR = ['none', 'off', 'false']
  assert.equal('soQuatroNumeros' in S || 'campoDeSenhaNova' in S, false)
  for (const fraca of ['1234', 'abcd', 'a123', 'ab1', 'ab 12', '', 'abc1', 'ab-12', 'ação12', 'ab١٢', 'ａｂ１２', ' ab12', 'ab12 ', 'cavalo-amarelo', 'a'.repeat(127) + '12']) {
    assert.equal(S.faltaNaSenha(fraca), S.FRASE_DA_SENHA, JSON.stringify(fraca))
  }
  for (const boa of ['ab12', 'AB12', 'a1b2', '12ab', 'Casa2026', 'a'.repeat(126) + '12']) assert.equal(S.faltaNaSenha(boa), '', boa)
  assert.equal(S.fraseMuitasTentativas(900), 'Muitas tentativas. Tente de novo em 15 minutos.')
  assert.equal(S.fraseMuitasTentativas(841), 'Muitas tentativas. Tente de novo em 15 minutos.')
  assert.equal(S.fraseMuitasTentativas(60), 'Muitas tentativas. Tente de novo em 1 minuto.')
  assert.equal(S.fraseMuitasTentativas(undefined), 'Muitas tentativas. Aguarde antes de tentar novamente.')

  // Cadastros › Usuários › Editar: o campo Senha.
  {
    const { tela, senhas } = await editar(pessoa())
    const campo = tela.um('[data-campo=senha]')
    assert.equal(campo.hasAttribute('inputmode'), false, 'teclado com letras')
    assert.equal(campo.getAttribute('maxlength'), '128')
    assert.deepEqual(celular(campo), CELULAR, 'no celular, a 1ª letra não vira maiúscula')
    assert.equal(campo.getAttribute('placeholder'), 'letras e números')
    // M-965: o campo e o botão; M-978: a dica embaixo. O botão só libera com a regra.
    assert.equal(tela.um('[data-secao=senha]').textContent.replace(/\s+/g, ' ').trim(), 'Senha de acessoTrocar senhaMínimo de 2 letras e 2 números (ex.: ab12).')
    for (const fraca of ['1234', 'abcd', 'a123', 'ab1', 'ab 12']) {
      assert.equal(await tela.digitar('[data-campo=senha]', fraca), fraca, 'nada é tirado')
      assert.equal(tela.um('[data-acao=senha]').disabled, true, fraca)
    }
    await tela.tecla(tela.um('[data-campo=senha]'), 'Enter')
    assert.ok(tela.texto().includes('A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).'))
    assert.equal(tela.tem('[data-dica=senha]'), false, 'a frase no lugar da dica')
    assert.equal(senhas().length, 0, 'fora da regra: nem pergunta ao servidor')
    assert.equal(await tela.digitar('[data-campo=senha]', 'ab12'), 'ab12')
    assert.equal(tela.um('[data-acao=senha]').disabled, false)
    await tela.clicar('[data-acao=senha]')
    assert.deepEqual(senhas().map((c) => [c.metodo, c.body]), [['POST', { password: 'ab12' }]])
    assert.match(tela.texto(), /Senha definida\./)
    assert.equal(tela.um('[data-campo=senha]').value, '', 'a senha não fica na tela')
    tela.desmontar()
  }
  // Senha fácil: quem recusa é o servidor, e a tela mostra a frase dele.
  {
    const { tela, senhas } = await editar(pessoa({ has_password: false }), { responder: () => { throw recusa({ code: 'senha_obvia', mensagem: 'Senha fácil demais. Escolha outra.' }) } })
    assert.equal(tela.um('[data-acao=senha]').textContent.trim(), 'Definir senha')
    await tela.digitar('[data-campo=senha]', 'abc123')
    await tela.clicar('[data-acao=senha]')
    assert.equal(senhas().length, 1)
    assert.match(tela.texto(), /Senha fácil demais\. Escolha outra\./)
    tela.desmontar()
  }
  // O Salvar da janela também grava a senha digitada (antes fechava e a jogava fora).
  {
    const { tela, chamadas, senhas } = await editar(pessoa())
    await tela.digitar('[data-campo=senha]', '4827')
    await tela.enviar('form')
    assert.ok(tela.texto().includes('Nada foi salvo. Senha de acesso: A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).'))
    assert.deepEqual([senhas().length, chamadas.filter((c) => c.metodo === 'PATCH').length], [0, 0], 'incompleta: nada é gravado')
    await tela.digitar('[data-campo=senha]', 'pe4827')
    await tela.enviar('form')
    assert.deepEqual(chamadas.filter((c) => c.metodo !== 'GET').map((c) => c.metodo + ' ' + c.url), ['POST /api/users/u1/password', 'PATCH /api/users/u1'])
    assert.deepEqual(senhas()[0].body, { password: 'pe4827' })
    tela.desmontar()
  }
  {
    const { tela, chamadas } = await editar(pessoa(), { responder: () => { throw recusa({ code: 'senha_obvia', mensagem: 'Senha fácil demais. Escolha outra.' }) } })
    await tela.digitar('[data-campo=senha]', 'abc123')
    await tela.enviar('form')
    assert.match(tela.texto(), /Nada foi salvo\. Senha de acesso: Senha fácil demais\. Escolha outra\./)
    assert.equal(chamadas.filter((c) => c.metodo === 'PATCH').length, 0)
    tela.desmontar()
  }
  // Outro administrador: sem a seção (M-965). O próprio: com campo.
  {
    const outro = await editar(pessoa({ role: 'admin' }))
    assert.equal(outro.tela.tem('[data-secao=senha]'), false)
    assert.doesNotMatch(outro.tela.texto(), /senha/i)
    outro.tela.desmontar()
    // O próprio administrador: a mesma regra de todos (a longa saiu na M-978), mesmo com o
    // `senha_longa` de um /me de antes.
    const eu = await editar(pessoa({ role: 'admin' }), { eu: 'u1', senhaLonga: true })
    assert.equal(eu.tela.um('[data-campo=senha]').getAttribute('maxlength'), '128')
    assert.equal(eu.tela.um('[data-campo=senha]').placeholder, 'letras e números')
    await eu.tela.digitar('[data-campo=senha]', 'cavalo-amarelo')
    assert.equal(eu.tela.um('[data-acao=senha]').disabled, true)
    await eu.tela.digitar('[data-campo=senha]', 'cavalo2amarelo3')
    await eu.tela.clicar('[data-acao=senha]')
    assert.deepEqual(eu.senhas().map((c) => c.body), [{ password: 'cavalo2amarelo3' }])
    eu.tela.desmontar()
  }

  // Trocar senha (o nome no canto): a mesma regra para todos, administrador com ou sem o
  // `senha_longa` de antes; a frase do servidor vai embaixo do campo.
  for (const user of [{ id: 'a', role: 'user' }, { id: 'a', role: 'admin' }, { id: 'a', role: 'admin', senha_longa: true }]) {
    const { tela, pedidos, erro } = await trocarSenha(user)
    const campo = '[data-campo=nova]'
    assert.equal(tela.um(campo).getAttribute('maxlength'), '128')
    assert.deepEqual(celular(tela.um(campo)), CELULAR, 'a janela obrigatória também')
    assert.equal(tela.um(campo).hasAttribute('inputmode'), false)
    assert.match(tela.um('label').textContent, /^Nova senha \(letras e números\) \*/)
    assert.equal(tela.um('[data-dica=nova]').textContent, S.DICA_DA_SENHA)
    for (const fraca of ['1234', 'cavalo-amarelo', 'ab 12']) {
      await tela.digitar(campo, fraca)
      await tela.enviar('form')
      assert.deepEqual([erro('nova'), pedidos], [S.FRASE_DA_SENHA, []], fraca)
    }
    await tela.digitar(campo, 'ab12')
    await tela.enviar('form')
    assert.deepEqual(pedidos, [{ senha_nova: 'ab12' }])
    tela.desmontar()
  }
  {
    const { tela, erro } = await trocarSenha({ id: 'a' }, () => { throw recusa({ code: 'senha_obvia', mensagem: 'A senha não pode ser o seu nome.' }) })
    await tela.digitar('[data-campo=nova]', 'loja77')
    await tela.enviar('form')
    assert.equal(erro('nova'), 'A senha não pode ser o seu nome.')
    tela.desmontar()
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

  // A senha de hoje (4 números ou a de antes) continua entrando: o campo da tela Entrar não corta nada.
  const login = ler('pages/login.vue')
  const campo = login.slice(login.indexOf('id="password"'), login.indexOf('/>', login.indexOf('id="password"')))
  assert.doesNotMatch(campo, /maxlength|inputmode|campoDaSenha/)
  console.log('senha de letras e números ok')
}
principal().then(() => process.exit(0), (e) => { console.error(e); process.exit(1) })
