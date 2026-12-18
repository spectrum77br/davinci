// node tests/usuario-janela-m965.cjs — M-965 (16/12/2026, Prévia 167): a janela da pessoa em
// Cadastros › Usuários, sem frases. Os campos com setinha de verdade (a lista abre e fecha), o que
// cada um mostra, o administrador travado e o que vai no Salvar. A conta com o servidor (grupos,
// equipes) fica em cadastro-usuarios-grupos.cjs; a senha, em senha-quatro-numeros-m948.cjs.
// M-977 (16/12/2026): a Equipe única e o Duoke saíram do bloco Dados e do Salvar.
// M-983 (16/12/2026): a seção Produtos com os Centros de custo (o teste dela é usuario-centros-custo-m983.cjs).
const assert = require('node:assert/strict')
const { montar, recusa, esperar, Vue, window } = require('./montar-no-dom.cjs')

// O que a lista do reka-ui usa e o jsdom não tem.
globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
for (const k of ['NodeFilter', 'getComputedStyle', 'CustomEvent', 'MutationObserver', 'PointerEvent', 'Document', 'ShadowRoot']) globalThis[k] = window[k]

/** Tudo que está escrito, pedaço por pedaço, na ordem da tela. */
const textos = (no) => [...no.childNodes].flatMap((n) => (n.nodeType === 3 ? [n.textContent.replace(/\s+/g, ' ').trim()] : textos(n))).filter(Boolean)
const pessoa = (o = {}) => ({
  id: 'u1', open_id: 'email:x', email: 'fulano@exemplo.com', name: 'londres', role: 'user', status: 'active', tuta: null, upseller: 'lon-up', bling_login: 'lon-b',
  adspower: null, threema: null, stock_tags: ['sp', 'cd'], sales_teams: [101, 103], marketing_teams: null,
  permissions: {}, grupos: [{ id: 2, nome: 'Vendas' }, { id: 1, nome: 'Estoque' }], has_password: true, disabled_at: null, ...o,
})
const GRUPOS = [{ id: 2, nome: 'Vendas' }, { id: 3, nome: 'Ética' }, { id: 1, nome: 'Estoque' }]
const CENTROS = [{ id: 'c-cel', nome: 'Celular' }, { id: 'c-ele', nome: 'Eletro' }, { id: 'c-mal', nome: 'Mala' }, { id: 'c-ins', nome: 'Insumos' }]

async function abrir(alvo, { marketing = ['Vídeo', 'bill gates'], salvar = () => alvo, props = {}, confirmar = true, eu = { id: 'adm', role: 'admin' }, quemVe = null } = {}) {
  const gravados = []
  const perguntas = []
  const fechou = []
  const api = async (url, o = {}) => {
    const metodo = o.method || 'GET'
    if (metodo !== 'GET' && !o.query?.so_conferir) gravados.push([`${metodo} ${url}`, o.body])
    if (url === '/api/acesso/grupos') return { grupos: GRUPOS, telas: [] }
    if (url === '/api/equipes') return [101, 102, 103].map((id, i) => ({ id, numero: i + 1, nome: `Equipe ${i + 1}` }))
    if (url === '/api/marketing/creatives/equipes') { if (!marketing) throw recusa({}, 500); return [...marketing] }
    if (url === '/api/imobilizado/responsaveis') return []
    if (url === '/api/centros-custo') return structuredClone(CENTROS)
    if (url.endsWith('/grupos')) return o.query?.so_conferir ? { ganha: [], perde: [{ tela: 'chamados', acao: 'view' }] } : { usuario: alvo }
    if (url === `/api/users/${alvo.id}`) return structuredClone(metodo === 'PATCH' ? salvar(o.body) : alvo)
    // 18/12/2026: a caixinha Mudanças do administrador (só o aprovador chega aqui).
    if (url === `/api/sistema-mudancas/quem-ve/${alvo.id}` && quemVe) {
      if (metodo === 'PUT') quemVe = { ...quemVe, ver: o.body.ver }
      return structuredClone(quemVe)
    }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  const tela = await montar('components/UsuarioEditar.vue', {
    props: { userId: alvo.id, onFechar: () => fechou.push(1), ...props },
    globais: { useApi: () => ({ api }), useAuthStore: () => Vue.reactive({ user: eu }), confirm: (t) => { perguntas.push(t); return confirmar } },
    pecas: { UsuarioCaixas: 'components/UsuarioCaixas.vue' },
  })
  const campo = (c) => tela.um(`[data-caixas=${c}]`)
  const apertar = async (alvo) => {
    alvo.dispatchEvent(new window.PointerEvent('pointerdown', { bubbles: true, cancelable: true }))
    await tela.clicar(alvo)
    await esperar()
  }
  return {
    tela, gravados, perguntas, fechou, campo, apertar,
    valor: (c) => campo(c).textContent.trim(),
    aberta: (c) => tela.tem(`[data-caixas-menu=${c}]`),
    abrirLista: async (c) => { await tela.clicar(campo(c)); await esperar(); tela.um(`[data-caixas-menu=${c}]`) },
    opcoes: () => [...document.querySelectorAll('[data-caixas-menu] [data-opcao]')].map((l) => `${l.querySelector('input').checked ? 'x' : '-'} ${l.textContent.trim()}`),
    marcar: (v) => tela.clicar(tela.um(`[data-caixas-menu] [data-opcao="${v}"] input`)),
    fecharLista: async () => { await apertar(tela.um('[data-usuario-titulo]')) },
    salvar: () => tela.enviar('[data-usuario-editar] form'),
  }
}

async function principal() {
  // ── fechada, a janela só mostra o nome, os campos e os escolhidos
  {
    const j = await abrir(pessoa())
    assert.equal(j.tela.um('[data-usuario-titulo]').textContent, 'londres')
    assert.deepEqual(['grupos', 'equipes', 'tags', 'marketing'].map(j.valor), ['Estoque, Vendas', 'Equipe 1, Equipe 3', '.cd, .sp', '—'])
    assert.deepEqual(textos(j.tela.um('[data-usuario-editar]')), [
      'londres', 'Grupos', 'Estoque, Vendas',
      'Dados', 'Nome *', 'Status', 'Ativo', 'Pendente', 'Suspenso', 'Tuta', 'UpSeller', 'AdsPower', 'Threema',
      'Contas', 'Equipes', 'Equipe 1, Equipe 3', 'Produtos', 'Centros de custo', 'Todos os centros', 'Estoque', 'Tags de envio', '.cd, .sp', 'Marketing', 'Equipes de marketing', '—',
      'Senha de acesso', 'Trocar senha', 'Mínimo de 2 letras e 2 números (ex.: ab12).', 'Cancelar', 'Salvar',
    ], 'nenhuma frase, só a dica da senha (M-978)')
    assert.equal(j.campo('grupos').getAttribute('aria-label'), 'Grupos: Estoque, Vendas')
    assert.deepEqual([j.tela.tem('[data-campo=equipe]'), j.tela.tem('[data-campo=duoke]')], [false, false], 'M-977')
    assert.deepEqual([...j.tela.um('[data-secao=dados]').querySelectorAll('[data-campo]')].map((c) => c.dataset.campo), ['nome', 'status', 'tuta', 'upseller', 'adspower', 'threema'])
    j.tela.desmontar()
  }

  // ── a lista abre no clique, com Marcar todas · Limpar, e o campo acompanha
  {
    const j = await abrir(pessoa())
    assert.equal(j.aberta('tags'), false)
    await j.abrirLista('tags')
    assert.deepEqual(j.opcoes(), ['x .cd', '- .ci', '- .dv', '- .pi', '- .ra', 'x .sp'])
    await j.tela.clicar('[data-acao=marcar-todas]')
    assert.equal(j.valor('tags'), 'Todas as tags')
    await j.marcar('pi')
    assert.equal(j.valor('tags'), '.cd, .ci, .dv, .ra, .sp')
    await j.tela.clicar('[data-acao=limpar]')
    assert.equal(j.valor('tags'), '—')
    await j.marcar('ra')
    // Clicar no fundo com a lista aberta fecha só a lista; de novo, a janela.
    await j.apertar(j.tela.um('[data-usuario-editar]'))
    assert.deepEqual([j.aberta('tags'), j.fechou.length], [false, 0])
    // Soltar no fundo um clique que começou num campo (selecionar o texto) não fecha.
    j.tela.um('[data-campo=nome]').dispatchEvent(new window.PointerEvent('pointerdown', { bubbles: true }))
    await j.tela.clicar('[data-usuario-editar]')
    assert.equal(j.fechou.length, 0)
    await j.abrirLista('grupos')
    assert.deepEqual(j.opcoes(), ['x Estoque', '- Ética', 'x Vendas'], 'A–Z, com acento')
    await j.fecharLista()
    await j.salvar()
    // Sem e-mail, sem Bling e sem trava de vídeo: o servidor guarda o que não vem. As equipes não mudaram.
    assert.deepEqual(j.gravados, [['PATCH /api/users/u1', {
      name: 'londres', tuta: null, upseller: 'lon-up', adspower: null, threema: null, status: 'active', stock_tags: ['ra'], marketing_teams: [],
    }]])
    assert.equal(j.fechou.length, 1)
    j.tela.desmontar()
  }
  {
    const j = await abrir(pessoa())
    await j.apertar(j.tela.um('[data-usuario-editar]'))
    assert.equal(j.fechou.length, 1, 'sem lista aberta, o fundo fecha a janela')
    j.tela.desmontar()
  }

  // ── as tags são as do cadastro; a que saiu de lá e a pessoa ainda tem dá para tirar
  {
    const j = await abrir(pessoa({ stock_tags: ['xx', 'cd'] }), { props: { tagsDeEnvio: ['sp', 'cd', 'mg'] } })
    assert.equal(j.valor('tags'), '.cd, .xx')
    await j.abrirLista('tags')
    assert.deepEqual(j.opcoes(), ['x .cd', '- .mg', '- .sp', 'x .xx'])
    j.tela.desmontar()
  }

  // ── Marketing: "+ adicionar" no fim, nome livre até 64
  {
    const j = await abrir(pessoa({ marketing_teams: ['Bill Gates'] }))
    assert.equal(j.valor('marketing'), 'Bill Gates')
    await j.abrirLista('marketing')
    assert.deepEqual(j.opcoes(), ['x Bill Gates', '- Vídeo'], 'do jeito que a pessoa tem escrito, sem repetir')
    assert.equal(await j.tela.digitar('[data-campo=adicionar]', 'a'.repeat(70)), 'a'.repeat(64))
    await j.tela.digitar('[data-campo=adicionar]', '  Áudio ')
    await j.tela.tecla(j.tela.um('[data-campo=adicionar]'), 'Enter')
    assert.deepEqual([j.valor('marketing'), j.tela.um('[data-campo=adicionar]').value], ['Áudio, Bill Gates', ''])
    // Já existe com outra maiúscula: marca a que existe.
    await j.tela.digitar('[data-campo=adicionar]', 'VÍDEO')
    await j.tela.clicar('[data-acao=adicionar]')
    assert.deepEqual([j.opcoes(), j.valor('marketing')], [['x Áudio', 'x Bill Gates', 'x Vídeo'], 'Todas as equipes'])
    // Escreveu e foi direto para fora: entra. Com Esc, desiste.
    await j.tela.digitar('[data-campo=adicionar]', 'Foto')
    await j.fecharLista()
    assert.equal(j.aberta('marketing'), false)
    await j.abrirLista('marketing')
    assert.ok(j.opcoes().includes('x Foto'))
    await j.tela.digitar('[data-campo=adicionar]', 'Engano')
    await j.tela.tecla(j.tela.um('[data-campo=adicionar]'), 'Escape')
    await esperar()
    assert.equal(j.aberta('marketing'), false)
    await j.salvar()
    assert.deepEqual(j.gravados[0][1].marketing_teams, ['Bill Gates', 'Áudio', 'Vídeo', 'Foto'])
    j.tela.desmontar()
    // Uma equipe só não é "todas"; e sem a lista do servidor não dá para dizer "todas".
    for (const [tem, lista] of [[['Bill Gates'], ['Bill Gates']], [['A', 'B'], null]]) {
      const k = await abrir(pessoa({ marketing_teams: tem }), { marketing: lista })
      assert.equal(k.valor('marketing'), tem.join(', '))
      k.tela.desmontar()
    }
  }

  // ── administrador: tudo travado; nada do que está travado muda ao salvar
  {
    const j = await abrir(pessoa({ role: 'admin', grupos: [], stock_tags: ['cd'], sales_teams: [101] }))
    assert.deepEqual(['grupos', 'equipes', 'tags', 'marketing'].map(j.valor), ['Administrador', 'Todas as equipes', 'Todas as tags', 'Todas as equipes'])
    for (const c of ['grupos', 'equipes', 'tags', 'marketing']) {
      assert.equal(j.campo(c).disabled, true)
      j.campo(c).click()
      await esperar()
      assert.equal(j.aberta(c), false, c)
    }
    assert.equal(j.tela.tem('[data-secao=senha]'), false, 'a senha de outro administrador')
    await j.salvar()
    const [[rota, corpo]] = j.gravados
    assert.equal(rota, 'PATCH /api/users/u1')
    assert.deepEqual([corpo.stock_tags, 'sales_teams' in corpo], [['cd'], false])
    j.tela.desmontar()
  }

  // ── Nome: obrigatório, com o erro embaixo dele; a recusa do servidor também
  {
    const j = await abrir(pessoa(), { salvar: () => { throw recusa({ code: 'nome_repetido', mensagem: 'Este nome é de um usuário desabilitado. Use outro.' }, 409) } })
    const erroNome = () => j.tela.um('[data-erro=nome]').textContent
    await j.tela.digitar('[data-campo=nome]', '  ')
    await j.salvar()
    assert.deepEqual([erroNome(), j.gravados], ['Preencha o nome.', []])
    assert.equal(document.activeElement, j.tela.um('[data-campo=nome]'), 'a janela vai até o campo')
    await j.tela.digitar('[data-campo=nome]', 'paris')
    await j.salvar()
    assert.equal(erroNome(), 'Este nome é de um usuário desabilitado. Use outro.')
    assert.deepEqual([j.tela.tem('[data-usuario-erro]'), j.fechou.length], [false, 0])
    j.tela.desmontar()
  }

  // ── sem o quadro do "Passa a ter / Deixa de ter"; a pergunta do Salvar fica, com o nome
  {
    const j = await abrir(pessoa(), { confirmar: false })
    await j.abrirLista('grupos')
    await j.marcar(2)
    assert.equal(j.valor('grupos'), 'Estoque')
    assert.doesNotMatch(j.tela.texto(), /Passa a ter|Deixa de ter/)
    await j.fecharLista()
    await j.salvar()
    assert.equal(j.perguntas.length, 1)
    assert.match(j.perguntas[0], /^londres deixa de ter: .+ \(ver\)\.\n\nSalvar assim mesmo\?$/)
    assert.deepEqual([j.gravados, j.fechou.length], [[], 0], 'desistiu: nada gravado')
    j.tela.desmontar()
  }

  // ── a janela do Imobilizado mostra só o nome
  {
    const itens = [{ id: 1, numero: 'IMB-1', descricao: 'Notebook', valor: '10.00' }]
    const j = await abrir(pessoa({ name: null }), { salvar: () => { throw recusa({ code: 'responsavel_imobilizado', itens }, 409) } })
    assert.equal(j.tela.um('[data-usuario-titulo]').textContent, '—', 'sem nome no cadastro')
    await j.tela.digitar('[data-campo=nome]', 'londres')
    await j.salvar()
    assert.match(j.tela.texto(), /é responsável por 1 item ativo/)
    assert.doesNotMatch(document.body.innerHTML, /@/, 'o e-mail não aparece em lugar nenhum')
    j.tela.desmontar()
  }
  // ── 18/12/2026 (Eduardo: "em mudanças libere para o usuario harry conseguir ver tbm"): a caixinha Mudanças do
  // administrador. Só o aprovador a vê e muda; o Salvar a grava (PUT quem-ve) só quando mudou.
  {
    const APROVADOR = { id: 'heis', role: 'admin', mudancas: true, mudancas_ver: true }
    const harry = pessoa({ id: 'h1', name: 'harry potter', role: 'admin', grupos: [], sales_teams: null, stock_tags: null, permissions: { margem: { view: true, edit: true, delete: true } } })
    const j = await abrir(harry, { eu: APROVADOR, quemVe: { ver: false, aprova: false, administrador: true } })
    const secao = j.tela.um('[data-secao=mudancas]')
    assert.deepEqual(textos(secao), ['Mudanças', 'Ver', 'Só ver a lista e o detalhe; aprovar, recusar e cancelar a aprovação continuam só dos aprovadores.'])
    const caixa = j.tela.um('[data-campo=mudancas-ver]')
    assert.deepEqual([caixa.checked, caixa.disabled], [false, false], 'nasce desmarcada, mesmo com o JSON antigo todo marcado')
    await j.tela.clicar(caixa)
    await j.salvar()
    assert.deepEqual(j.gravados.map(([r, b]) => (r.startsWith('PUT /api/sistema-mudancas') ? [r, b] : r)), [
      'PATCH /api/users/h1', ['PUT /api/sistema-mudancas/quem-ve/h1', { ver: true }],
    ])
    assert.equal(j.fechou.length, 1)
    j.tela.desmontar()

    // Sem mexer na caixinha, o Salvar não a manda.
    const k = await abrir(harry, { eu: APROVADOR, quemVe: { ver: true, aprova: false, administrador: true } })
    assert.equal(k.tela.um('[data-campo=mudancas-ver]').checked, true)
    await k.salvar()
    assert.deepEqual(k.gravados.map(([r]) => r), ['PATCH /api/users/h1'])
    k.tela.desmontar()

    // Quem aprova já vê: a caixinha fica marcada e travada.
    const a = await abrir(harry, { eu: APROVADOR, quemVe: { ver: false, aprova: true, administrador: true } })
    assert.equal(a.tela.um('[data-campo=mudancas-ver]').disabled, true)
    assert.equal(a.tela.um('[data-dica=mudancas]').textContent.trim(), 'Aprova as mudanças: já vê a tela.')
    a.tela.desmontar()

    // O administrador que não aprova não vê a seção nem pergunta ao servidor (a rota nem existe para ele).
    const n = await abrir(harry, { eu: { id: 'adm', role: 'admin', mudancas_ver: true } })
    assert.equal(n.tela.tem('[data-secao=mudancas]'), false)
    n.tela.desmontar()
    // Quem não é administrador ganha a Mudanças pelo grupo: sem a seção.
    const c = await abrir(pessoa(), { eu: APROVADOR })
    assert.equal(c.tela.tem('[data-secao=mudancas]'), false)
    c.tela.desmontar()
  }
  console.log('usuario-janela-m965: ok')
}
principal().then(() => process.exit(0), (e) => { console.error(e); process.exit(1) })
