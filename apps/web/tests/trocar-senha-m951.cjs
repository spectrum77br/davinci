// node tests/trocar-senha-m951.cjs — M-951 (15/12/2026): o nome no canto direito abre Sair |
// Trocar senha, e a janela Trocar senha. Monta o AppConta e o AppTrocarSenha de verdade.
const assert = require('node:assert/strict')
const { montar, recusa, ler, esperar, window, Vue } = require('./montar-no-dom.cjs')

async function topo(user, { responder = () => null, sairFalha = false } = {}) {
  const pedidos = []
  const avisos = []
  const idas = []
  const auth = Vue.reactive({ user, async logout() { pedidos.push({ url: 'logout' }); if (sairFalha) throw new Error('fora do ar'); auth.user = null } })
  const tela = await montar('components/AppConta.vue', {
    globais: {
      useAuthStore: () => auth,
      useApi: () => ({ api: async (url, o = {}) => { pedidos.push({ url, metodo: o.method, body: o.body }); return responder(o.body) } }),
      useToasts: () => ({ success: (t) => avisos.push(t), error: (t) => avisos.push(t) }),
      navigateTo: (p) => idas.push(p),
    },
    pecas: { AppTrocarSenha: 'components/AppTrocarSenha.vue' },
  })
  return { tela, pedidos, avisos, idas }
}
const abrirJanela = async (tela) => {
  await tela.clicar('[data-conta-botao]')
  await tela.clicar('[data-conta-trocar-senha]')
}
const erros = () => Object.fromEntries([...window.document.querySelectorAll('[data-erro]')].map((e) => [e.dataset.erro, e.textContent]))

async function principal() {
  const harry = { id: 'u1', name: 'harry potter', email: 'segredo@exemplo.com', role: 'user', status: 'active' }

  // ------------------------------------------------ o botão e o menu
  {
    const { tela, pedidos, idas } = await topo(harry)
    const botao = tela.um('[data-conta-botao]')
    assert.equal(tela.texto(), 'Hharry potteruser', 'a inicial, o nome e o papel num botão só')
    assert.equal(botao.querySelectorAll('[data-icone=ChevronDown]').length, 1, 'a setinha')
    assert.doesNotMatch(botao.className, /hidden/, 'no celular o botão aparece…')
    assert.doesNotMatch(tela.um('[data-conta-inicial]').className, /hidden/, '… pela inicial')
    assert.match(tela.um('[data-conta-nome]').parentElement.className, /^hidden lg:block/)
    assert.equal(tela.tem('[role=menu]'), false)

    await tela.clicar(botao)
    assert.deepEqual([...window.document.querySelectorAll('[role=menuitem]')].map((b) => b.textContent.trim()), ['Sair', 'Trocar senha'])
    assert.equal(botao.getAttribute('aria-expanded'), 'true')
    assert.equal(window.document.activeElement, tela.um('[data-conta-sair]'))
    await tela.tecla(window.document.activeElement, 'ArrowDown')
    assert.equal(window.document.activeElement, tela.um('[data-conta-trocar-senha]'))
    await tela.tecla(window.document.activeElement, 'ArrowDown')
    assert.equal(window.document.activeElement, tela.um('[data-conta-sair]'))
    await tela.tecla(window.document.activeElement, 'ArrowUp')
    assert.equal(window.document.activeElement, tela.um('[data-conta-trocar-senha]'))
    await tela.tecla(window.document.activeElement, 'Escape')
    assert.equal(tela.tem('[role=menu]'), false)
    assert.equal(window.document.activeElement, botao)
    await tela.clicar(botao)
    window.document.body.dispatchEvent(new window.Event('pointerdown', { bubbles: true }))
    await esperar()
    assert.equal(tela.tem('[role=menu]'), false, 'clicar fora fecha')
    await tela.clicar(botao)
    await tela.clicar(botao)
    assert.equal(tela.tem('[role=menu]'), false, 'clicar de novo fecha')
    assert.deepEqual(pedidos, [])

    await tela.clicar(botao)
    await tela.clicar('[data-conta-sair]')
    assert.deepEqual([pedidos, idas], [[{ url: 'logout' }], ['/login']])
    assert.equal(tela.tem('[data-conta-botao]'), false, 'saiu: sem botão')
    tela.desmontar()
  }
  // O servidor fora do ar no Sair: avisa e continua dentro, sem ir para a tela Entrar.
  {
    const { tela, avisos, idas } = await topo(harry, { sairFalha: true })
    await tela.clicar('[data-conta-botao]')
    await tela.clicar('[data-conta-sair]')
    assert.deepEqual([avisos, idas], [['Não consegui sair. Tente de novo.'], []])
    assert.equal(tela.tem('[data-conta-botao]'), true)
    tela.desmontar()
  }
  // Só o nome, nunca o e-mail: nem sem nome, nem sem e-mail.
  for (const [user, esperado] of [[{ ...harry, name: null }, '——user'], [{ ...harry, name: '  ' }, '——user'], [{ ...harry, name: 'álvaro', email: null, role: 'admin' }, 'Áálvaroadmin']]) {
    const { tela } = await topo(user)
    assert.equal(tela.texto(), esperado)
    assert.doesNotMatch(window.document.body.innerHTML, /segredo/)
    tela.desmontar()
  }

  // ------------------------------------------------ a janela
  {
    const { tela, pedidos, avisos } = await topo(harry)
    await abrirJanela(tela)
    assert.equal(tela.tem('[role=menu]'), false)
    // Só a senha nova, à vista (Eduardo, 16/12): sem a atual e sem repetir. Embaixo, a dica (M-978).
    assert.equal(tela.um('[data-trocar-senha]').textContent.replace(/\s+/g, ' ').trim(), 'Trocar senhaNova senha (letras e números) * Mínimo de 2 letras e 2 números (ex.: ab12).Cancelar Salvar', 'só a dica')
    assert.equal(tela.um('[data-campo=nova]').getAttribute('maxlength'), '128')
    assert.equal(tela.um('[data-campo=nova]').hasAttribute('inputmode'), false, 'teclado com letras')
    assert.equal(tela.um('[data-trocar-senha] [data-icone=Save]') !== null, true, 'o disquete')
    assert.deepEqual([...window.document.querySelectorAll('[data-trocar-senha] [data-campo]')].map((c) => [c.dataset.campo, c.type]), [['nova', 'text']])
    assert.equal(window.document.activeElement, tela.um('[data-campo=nova]'))
    const salvar = tela.um('[data-acao=salvar]')
    assert.equal(salvar.disabled, true)
    // Nada é tirado do que se digita (M-978): a regra fala embaixo do campo.
    for (const fraca of ['4828', 'abcd', 'a123', 'ab1', 'ab 12']) {
      assert.equal(await tela.digitar('[data-campo=nova]', fraca), fraca)
      assert.equal(salvar.disabled, false)
      await tela.enviar('[data-trocar-senha] form')
      assert.deepEqual([erros(), pedidos], [{ nova: 'A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).' }, []], 'fora da regra: nem pergunta ao servidor')
      assert.equal(tela.tem('[data-dica=nova]'), false, 'o erro no lugar da dica')
    }
    await tela.digitar('[data-campo=nova]', 'ab12')
    assert.deepEqual(erros(), {})
    assert.equal(tela.tem('[data-dica=nova]'), true)
    await tela.enviar('[data-trocar-senha] form')
    assert.deepEqual(pedidos, [{ url: '/api/auth/senha', metodo: 'POST', body: { senha_nova: 'ab12' } }])
    assert.deepEqual(avisos, ['Senha trocada.'])
    assert.equal(tela.tem('[data-trocar-senha]'), false)
    assert.equal(window.document.activeElement, tela.um('[data-conta-botao]'))
    tela.desmontar()
  }
  // Enquanto salva, o campo volta a ser de senha: é quando o navegador oferece guardar.
  {
    let soltar
    const { tela } = await topo(harry, { responder: () => new Promise((r) => { soltar = r }) })
    await abrirJanela(tela)
    await tela.digitar('[data-campo=nova]', 'pe4827')
    await tela.enviar('[data-trocar-senha] form')
    assert.deepEqual([tela.um('[data-campo=nova]').type, tela.um('[data-acao=salvar]').disabled], ['password', true])
    soltar(null)
    await esperar()
    assert.equal(tela.tem('[data-trocar-senha]'), false)
    tela.desmontar()
  }
  // O erro do servidor embaixo do campo; a janela fica aberta e o digitado também.
  for (const [detail, status, esperado] of [
    [{ code: 'sem_senha', mensagem: 'Você ainda não tem senha. Peça uma a um administrador.' }, 422, { nova: 'Você ainda não tem senha. Peça uma a um administrador.' }],
    [{ code: 'senha_fraca', mensagem: 'A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).' }, 422, { nova: 'A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).' }],
    [{ code: 'senha_obvia', mensagem: 'A senha não pode ser o seu nome.' }, 422, { nova: 'A senha não pode ser o seu nome.' }],
    [{ code: 'senha_obvia', mensagem: 'Senha fácil demais. Escolha outra.' }, 422, { nova: 'Senha fácil demais. Escolha outra.' }],
    [undefined, 502, { geral: 'Não consegui trocar a senha. Tente de novo.' }],
    [[{ type: 'missing', msg: 'Field required' }], 422, { geral: 'Não consegui trocar a senha. Tente de novo.' }],
  ]) {
    const { tela, avisos } = await topo(harry, { responder: () => { throw recusa(detail, status) } })
    await abrirJanela(tela)
    await tela.digitar('[data-campo=nova]', 'pe4827')
    await tela.enviar('[data-trocar-senha] form')
    assert.deepEqual([erros(), avisos], [esperado, []])
    assert.deepEqual([tela.um('[data-campo=nova]').value, tela.um('[data-campo=nova]').type], ['pe4827', 'text'])
    assert.equal(tela.um('[data-acao=salvar]').disabled, false, 'dá para tentar de novo')
    await tela.digitar('[data-campo=nova]', 'sol7392')
    assert.deepEqual(erros(), {}, 'mexer no campo limpa o erro')
    tela.desmontar()
  }
  // X, Cancelar, Esc e clicar fora fecham; abrir de novo vem vazio.
  {
    const { tela, pedidos } = await topo(harry)
    const jeitos = [
      () => tela.clicar('[data-trocar-senha] [aria-label=Fechar]'),
      () => tela.clicar('[data-acao=cancelar]'),
      () => tela.tecla(tela.um('[data-campo=nova]'), 'Escape'),
      () => tela.clicar('[data-trocar-senha]'),
    ]
    for (const fechar of jeitos) {
      await abrirJanela(tela)
      assert.equal(tela.um('[data-campo=nova]').value, '')
      await tela.digitar('[data-campo=nova]', 'pe4827')
      await fechar()
      assert.equal(tela.tem('[data-trocar-senha]'), false)
    }
    assert.deepEqual(pedidos, [])
    tela.desmontar()
  }

  // ------------------------------------------------ a telinha da senha nova (16/12/2026)
  const telinha = async (user, { responder = () => null } = {}) => {
    const pedidos = [], avisos = [], idas = []
    let fechou = 0
    const auth = Vue.reactive({ user, get isAdmin() { return this.user?.role === 'admin' }, async logout() { pedidos.push({ url: 'logout' }); auth.user = null } })
    const tela = await montar('components/AppTrocarSenha.vue', {
      props: { obrigatoria: true, onFechar: () => { fechou++ } },
      globais: {
        useAuthStore: () => auth,
        useApi: () => ({ api: async (url, o = {}) => { pedidos.push({ url, metodo: o.method, body: o.body }); return responder(o.body) } }),
        useToasts: () => ({ success: (t) => avisos.push(t), error: (t) => avisos.push(t) }),
        navigateTo: (x) => idas.push(x),
      },
    })
    return { tela, auth, pedidos, avisos, idas, fechou: () => fechou }
  }
  {
    let erro = { code: 'senha_obvia', mensagem: 'Senha fácil demais. Escolha outra.' }
    const t = await telinha({ ...harry, pedir_senha_nova: true }, { responder: () => { if (erro) throw recusa(erro); return null } })
    // Só a senha nova, uma vez, à vista (Eduardo, 16/12).
    assert.deepEqual([...window.document.querySelectorAll('[data-trocar-senha] [data-campo]')].map((c) => [c.dataset.campo, c.type]), [['nova', 'text']])
    assert.equal(window.document.activeElement, t.tela.um('[data-campo=nova]'))
    assert.equal(t.tela.um('h2').textContent, 'Escolha sua senha nova')
    assert.equal(t.tela.um('[data-aviso]').textContent.trim(), 'Agora a senha do DaVinci tem letras e números. Seu usuário continua o mesmo: harry potter.')
    assert.doesNotMatch(window.document.body.innerHTML, /segredo/, 'nunca o e-mail')
    assert.deepEqual([...window.document.querySelectorAll('button')].map((b) => b.textContent.trim()), ['Sair', 'Salvar'], 'sem X, sem Cancelar e sem Agora não')
    // Não some sem trocar: nem Esc, nem clicar fora.
    await t.tela.tecla(t.tela.um('[data-campo=nova]'), 'Escape')
    await t.tela.clicar('[data-trocar-senha]')
    assert.equal(t.fechou(), 0)
    await t.tela.digitar('[data-campo=nova]', '48')
    await t.tela.enviar()
    assert.equal(t.pedidos.length, 0, 'faltam letras: nem pede')
    assert.deepEqual(Object.keys(erros()), ['nova'])
    await t.tela.digitar('[data-campo=nova]', 'pe4827')
    await t.tela.enviar()
    assert.deepEqual([erros(), t.fechou(), t.auth.user.pedir_senha_nova], [{ nova: 'Senha fácil demais. Escolha outra.' }, 0, true])
    erro = null
    await t.tela.enviar()
    assert.deepEqual(t.pedidos.at(-1), { url: '/api/auth/senha', metodo: 'POST', body: { senha_nova: 'pe4827' } })
    assert.deepEqual([t.fechou(), t.auth.user.pedir_senha_nova, t.avisos], [1, false, ['Senha trocada.']])
    assert.ok(window.localStorage.getItem('davinci:senha-trocada'), 'avisa as outras abas')
    t.tela.desmontar()
  }
  {
    const t = await telinha({ ...harry, pedir_senha_nova: true })
    await t.tela.clicar('[data-acao=sair]')
    assert.deepEqual([t.pedidos, t.idas, t.fechou()], [[{ url: 'logout' }], ['/login'], 0])
    t.tela.desmontar()
  }
  // Trocou em outra aba (ou em outro aparelho): a telinha some desta sem digitar de novo.
  for (const avisar of [
    () => window.dispatchEvent(new window.StorageEvent('storage', { key: 'davinci:senha-trocada', newValue: '1' })),
    () => window.dispatchEvent(new window.Event('focus')),
    () => window.document.dispatchEvent(new window.Event('visibilitychange')),
  ]) {
    let eu = { id: 'u1', pedir_senha_nova: true }
    const t = await telinha({ ...harry, pedir_senha_nova: true }, { responder: () => { if (eu instanceof Error) throw eu; return eu } })
    for (const resposta of [eu, null, { id: 'outra', pedir_senha_nova: false }, new Error('fora do ar')]) {
      eu = resposta
      avisar()
      await esperar()
      assert.equal(t.auth.user.pedir_senha_nova, true, 'só some com a resposta certa')
    }
    eu = { id: 'u1', pedir_senha_nova: false }
    avisar()
    await esperar()
    assert.equal(t.auth.user.pedir_senha_nova, false)
    assert.deepEqual([t.pedidos.length, new Set(t.pedidos.map((p) => p.url))], [5, new Set(['/api/auth/me'])])
    t.tela.desmontar()
    avisar()
    await esperar()
    assert.equal(t.pedidos.length, 5, 'fechada, não pergunta mais')
  }
  // M-978: o administrador também troca, sem "Agora não" (até 16/12 ele podia deixar para depois).
  {
    const t = await telinha({ ...harry, role: 'admin', pedir_senha_nova: true })
    assert.deepEqual([...window.document.querySelectorAll('button')].map((b) => b.textContent.trim()), ['Sair', 'Salvar'])
    assert.equal(t.tela.tem('[data-acao=agora-nao]'), false)
    await t.tela.tecla(t.tela.um('[data-campo=nova]'), 'Escape')
    await t.tela.clicar('[data-trocar-senha]')
    assert.deepEqual([t.fechou(), t.auth.user.pedir_senha_nova, t.pedidos], [0, true, []])
    t.tela.desmontar()
  }
  // Quem a abre é o layout, e o resto da página fica parado atrás dela.
  const casca = ler('layouts/default.vue')
  assert.match(casca, /pedirSenha = computed\(\(\) => auth\.user\?\.status === 'active' && auth\.user\.pedir_senha_nova === true && !senhaAdiada\.value\)/)
  assert.match(casca, /<AppTrocarSenha v-if="pedirSenha" obrigatoria @fechar="senhaAdiada = true" \/>/)
  assert.equal(casca.match(/:inert="[^"]*pedirSenha \|\| undefined"/g).length, 2)

  // ------------------------------------------------ a barra de cima
  const barra = ler('components/AppTopbar.vue')
  assert.match(barra, /<AppConta \/>/)
  assert.doesNotMatch(barra, /LogOut|logout|\.email|Sair da conta/, 'o Sair solto e o e-mail saíram')
  console.log('trocar senha ok')
}
principal().then(() => process.exit(0), (e) => { console.error(e); process.exit(1) })
