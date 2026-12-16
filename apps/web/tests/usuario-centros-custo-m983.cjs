// node tests/usuario-centros-custo-m983.cjs — M-983 (Prévia 173, Parte C2; 16/12/2026): o campo
// "Centros de custo" na janela do usuário (Cadastros › Usuários), na seção Produtos, entre Contas e
// Estoque. O dono: "coloque dentro do usuario um campo para selecionar qual centro de custo ele pode
// enxergar". As opções são a lista de GET /api/centros-custo em A–Z; NULL = todos marcados; o Salvar
// manda só se mudou (administrador, nunca), todos = null e nenhum não salva. A cerca é do servidor
// (M-982, tests/test_centros_custo_*_m982.py).
const assert = require('node:assert/strict')
const { montar, recusa, esperar, Vue, window } = require('./montar-no-dom.cjs')

globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
for (const k of ['NodeFilter', 'getComputedStyle', 'CustomEvent', 'MutationObserver', 'PointerEvent', 'Document', 'ShadowRoot']) globalThis[k] = window[k]

const pessoa = (o = {}) => ({
  id: 'u1', open_id: 'email:x', name: 'marrocos', role: 'user', status: 'active', tuta: null, upseller: null,
  adspower: null, threema: null, stock_tags: ['sp'], sales_teams: [101], marketing_teams: null, centros_custo: null,
  permissions: {}, grupos: [{ id: 2, nome: 'Vendas' }], has_password: true, disabled_at: null, ...o,
})
// Na ordem do servidor (Celular, Eletro, Mala e os novos A–Z); a tela mostra em A–Z.
const CENTROS = [{ id: 'c-cel', nome: 'Celular' }, { id: 'c-ele', nome: 'Eletro' }, { id: 'c-mal', nome: 'Mala' }, { id: 'c-ins', nome: 'Insumos' }]

async function abrir(alvo, { centros = CENTROS, salvar = (b) => ({ ...alvo, ...b }) } = {}) {
  const gravados = []
  const fechou = []
  const api = async (url, o = {}) => {
    const metodo = o.method || 'GET'
    if (metodo !== 'GET' && !o.query?.so_conferir) gravados.push([`${metodo} ${url}`, o.body])
    if (url === '/api/acesso/grupos') return { grupos: [{ id: 2, nome: 'Vendas' }], telas: [] }
    if (url === '/api/equipes') return [{ id: 101, numero: 1, nome: 'Equipe 1' }]
    if (url === '/api/marketing/creatives/equipes') return []
    if (url === '/api/centros-custo') { if (!centros) throw recusa({}, 500); return structuredClone(centros) }
    if (url === `/api/users/${alvo.id}`) return structuredClone(metodo === 'PATCH' ? salvar(o.body) : alvo)
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  const tela = await montar('components/UsuarioEditar.vue', {
    props: { userId: alvo.id, onFechar: () => fechou.push(1) },
    globais: { useApi: () => ({ api }), useAuthStore: () => Vue.reactive({ user: { id: 'adm', role: 'admin' } }), confirm: () => true },
    pecas: { UsuarioCaixas: 'components/UsuarioCaixas.vue' },
  })
  const campo = () => tela.um('[data-caixas=centros]')
  return {
    tela, gravados, fechou, campo,
    valor: () => campo().textContent.trim(),
    abrirLista: async () => { await tela.clicar(campo()); await esperar(); tela.um('[data-caixas-menu=centros]') },
    opcoes: () => [...document.querySelectorAll('[data-caixas-menu=centros] [data-opcao]')].map((l) => `${l.querySelector('input').checked ? 'x' : '-'} ${l.textContent.trim()}`),
    marcar: (v) => tela.clicar(tela.um(`[data-caixas-menu=centros] [data-opcao="${v}"] input`)),
    salvar: () => tela.enviar('[data-usuario-editar] form'),
    erro: () => tela.tem('[data-usuario-erro]') && tela.um('[data-usuario-erro]').textContent.trim(),
  }
}

async function principal() {
  // ── a seção Produtos, entre Contas e Estoque, com o campo "Centros de custo"
  {
    const j = await abrir(pessoa())
    const secoes = [...j.tela.um('[data-usuario-editar]').querySelectorAll('section')].map((s) => s.dataset.secao)
    assert.deepEqual(secoes, ['grupos', 'dados', 'contas', 'produtos', 'estoque', 'marketing', 'senha'])
    assert.equal(j.tela.um('[data-secao=produtos] h3').textContent.trim(), 'Produtos')
    assert.match(j.tela.um('[data-secao=produtos]').textContent, /^\s*Produtos\s*Centros de custo\s*Todos os centros\s*$/)
    // NULL = todos marcados; A–Z (Celular, Eletro, Insumos, Mala).
    assert.equal(j.valor(), 'Todos os centros')
    assert.equal(j.campo().getAttribute('aria-label'), 'Centros de custo: Todos os centros')
    await j.abrirLista()
    assert.deepEqual(j.opcoes(), ['x Celular', 'x Eletro', 'x Insumos', 'x Mala'])
    assert.ok(j.tela.tem('[data-caixas-menu=centros] [data-acao=marcar-todas]') && j.tela.tem('[data-caixas-menu=centros] [data-acao=limpar]'))
    j.tela.desmontar()
  }

  // ── sem mexer, o Salvar não manda os centros
  {
    const j = await abrir(pessoa())
    await j.salvar()
    assert.equal(j.gravados.length, 1)
    assert.equal('centros_custo' in j.gravados[0][1], false)
    assert.equal(j.fechou.length, 1)
    j.tela.desmontar()
  }

  // ── a marrocos só com Mala: o campo mostra "Mala"; marcar Eletro manda os dois
  {
    const j = await abrir(pessoa({ centros_custo: ['c-mal'] }))
    assert.equal(j.valor(), 'Mala')
    await j.abrirLista()
    assert.deepEqual(j.opcoes(), ['- Celular', '- Eletro', '- Insumos', 'x Mala'])
    await j.marcar('c-ele')
    assert.equal(j.valor(), 'Eletro, Mala')
    await j.salvar()
    assert.deepEqual(j.gravados.map(([r, b]) => [r, b.centros_custo]), [['PATCH /api/users/u1', ['c-ele', 'c-mal']]])
    j.tela.desmontar()
  }

  // ── tirar todos menos um, de quem tinha todos (NULL): manda a lista
  {
    const j = await abrir(pessoa())
    await j.abrirLista()
    for (const id of ['c-cel', 'c-ele', 'c-ins']) await j.marcar(id)
    assert.equal(j.valor(), 'Mala')
    await j.salvar()
    assert.deepEqual(j.gravados[0][1].centros_custo, ['c-mal'])
    j.tela.desmontar()
  }

  // ── todos marcados = null (também os centros criados depois)
  {
    const j = await abrir(pessoa({ centros_custo: ['c-mal'] }))
    await j.abrirLista()
    await j.tela.clicar('[data-caixas-menu=centros] [data-acao=marcar-todas]')
    assert.equal(j.valor(), 'Todos os centros')
    await j.salvar()
    assert.equal(j.gravados[0][1].centros_custo, null)
    j.tela.desmontar()
  }

  // ── nenhum marcado: não salva e diz no rodapé
  {
    const j = await abrir(pessoa({ centros_custo: ['c-mal', 'c-cel'] }))
    assert.equal(j.valor(), 'Celular, Mala')
    await j.abrirLista()
    await j.tela.clicar('[data-caixas-menu=centros] [data-acao=limpar]')
    assert.equal(j.valor(), '—')
    await j.salvar()
    assert.deepEqual([j.gravados, j.fechou.length, j.erro()], [[], 0, 'Marque ao menos um centro de custo.'])
    // Marcou um: salva.
    await j.marcar('c-ins')
    await j.salvar()
    assert.deepEqual(j.gravados.map(([, b]) => b.centros_custo), [['c-ins']])
    j.tela.desmontar()
  }

  // ── a recusa do servidor aparece no rodapé, com a frase dele
  {
    const frase = 'Esse centro de custo não existe mais em Cadastros › Centro de custo.'
    const j = await abrir(pessoa({ centros_custo: ['c-mal'] }), { salvar: () => { throw recusa({ code: 'centro_inexistente', mensagem: frase }, 400) } })
    await j.abrirLista()
    await j.marcar('c-cel')
    await j.salvar()
    assert.deepEqual([j.erro(), j.fechou.length], [frase, 0])
    j.tela.desmontar()
  }

  // ── um centro que saiu do cadastro não aparece e, sem mexer, nada vai
  {
    const j = await abrir(pessoa({ centros_custo: ['c-velho', 'c-mal'] }))
    assert.equal(j.valor(), 'Mala')
    await j.salvar()
    assert.equal('centros_custo' in j.gravados[0][1], false)
    j.tela.desmontar()
  }

  // ── administrador: travado em "Todos os centros"; o Salvar nunca manda
  {
    const j = await abrir(pessoa({ role: 'admin', grupos: [], centros_custo: null }))
    assert.deepEqual([j.valor(), j.campo().disabled], ['Todos os centros', true])
    j.campo().click()
    await esperar()
    assert.equal(j.tela.tem('[data-caixas-menu=centros]'), false)
    await j.salvar()
    assert.equal('centros_custo' in j.gravados[0][1], false)
    j.tela.desmontar()
  }

  // ── a lista não veio: travado e o Salvar não mexe nos centros
  {
    const j = await abrir(pessoa({ centros_custo: ['c-mal'] }), { centros: null })
    assert.deepEqual([j.valor(), j.campo().disabled], ['Não carregou', true])
    await j.salvar()
    assert.deepEqual([j.gravados.length, 'centros_custo' in j.gravados[0][1]], [1, false])
    j.tela.desmontar()
  }

  // ── um centro novo no cadastro aparece sozinho, em A–Z
  {
    const j = await abrir(pessoa({ centros_custo: ['c-mal'] }), { centros: [...CENTROS, { id: 'c-aco', nome: 'Acessórios' }] })
    await j.abrirLista()
    assert.deepEqual(j.opcoes(), ['- Acessórios', '- Celular', '- Eletro', '- Insumos', 'x Mala'])
    j.tela.desmontar()
  }

  console.log('usuario-centros-custo-m983: ok')
}

principal().catch((e) => { console.error(e); process.exit(1) })
