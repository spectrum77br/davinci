// Run from apps/web: node tests/envios-threema-selecao-m558.cjs
// M-558 (Harry 07/12/2026, pedido do dono; regra 18, a peça da M-550): Cadastros › Threema › Grupos
// e Contatos externos incluem/excluem "como no Estoque". A página de verdade (pages/envios-threema.vue)
// com os painéis de verdade (EnviosThreemaGrupos.vue e EnviosThreemaContatos.vue), a peça de seleção
// de verdade (composables/useSelecaoLote.ts e components/SelecaoLote*.vue), o topo de Cadastros de
// verdade e um DUBLÊ do servidor (grupos e contatos na memória; as rotas de lote fazem em CADA um o
// que o DELETE de hoje faz: o em uso é recusado com a frase do 409; o "só conferir" devolve o texto
// da coluna Uso). Só dados FALSOS, nenhuma rede; os cliques de verdade rodam num DOM do jsdom. Os
// testes do pedido que dá para fazer sem a produção:
//  (a) Grupos sem a coluna Ações (a caixinha é a 1ª, sem título); "7 grupos · 0 selecionados"; a
//      barra: Ligar a emergência | + Incluir (branco) | Selecionar todos | lixeira | contador;
//  (b) + Incluir abre o formulário do grupo (o "Novo grupo" saiu) e cria TESTE A e TESTE B: "9
//      grupos"; clicar na linha do A abre o formulário do lápis; a caixinha não abre;
//  (c) marcar A e B: a janela com o Uso do servidor ("não está em nenhum envio"); o Excluir só liga
//      depois do detalhe; saem os dois: "2 excluídos" e "7 grupos";
//  (d) C livre e D em uso: a janela com "usado em 2 envios" no D; sai o C; o D é recusado com a
//      frase do 409 e segue marcado; liberado, sai;
//  (e) Contatos: + Incluir abre a janela (o formulário de cima saiu) com a conferência do ID;
//      cadastra ("2 contatos"); clicar no nome renomeia; Desativar: inativo e sai da seleção;
//      marcar de novo: vira Reativar; lixeira exclui: "1 contato";
//  (f) contato em uso: Desativar avisa "vai parar de receber por elas" e o resultado traz o aviso
//      de hoje; a lixeira mostra as listas, é recusada com a frase do 409 e segue marcado;
//      liberado, sai;
//  (g) 1 ativo e 1 inativo marcados: Desativar age só no ativo; o inativo fica de fora, marcado;
//  (h) 1.001 marcados: a janela avisa e o Excluir não liga (nada vai ao servidor);
//  (i) Selecionar todos em Grupos: "7 selecionados"; o × limpa;
//  (j) TESTE E marcado, ir a Contatos: a seleção limpa; voltar: limpa também; excluir o E;
//  (k) Ligar a emergência igual (texto, cor e dica) e nunca chamado;
//  e sem ser administrador: + Incluir, caixinhas, Selecionar todos, Desativar e lixeira desligados
//  com a dica de hoje ("Só administrador"); a linha e o nome não abrem nada.
// A parte do servidor está em apps/api/tests/test_threema_lote_m558.py; o Histórico e o visual de
// verdade ficam para a produção.
const assert = require('node:assert/strict')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0)
globalThis.cancelAnimationFrame = (h) => clearTimeout(h)
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { ler, transpile, registrarTopo } = require('./topo-cadastros.cjs')

// ═══════════════════════════════════════════════ os módulos (a peça de verdade)
const umPorNome = (fazer) => { const m = new Map(); return new Proxy({}, { get: (_, nome) => { if (!m.has(nome)) m.set(nome, fazer(nome)); return m.get(nome) } }) }
const icones = umPorNome((nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }))
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  const m = /^~\/(lib|composables|utils)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    libs.set(nome, exp)
    new Function('exports', 'require', transpile(ler(`${m[1]}/${m[2]}.ts`)))(exp, requerer)
  }
  return libs.get(nome)
}
const lib = requerer('~/lib/enviosThreema')
// Um componente com o setup de verdade; `globais` = os auto-imports do Nuxt (useApi, useIsAdmin…).
function componente(rel, globais = {}) {
  const { descriptor: d, errors: e } = parse(ler(rel), { filename: rel })
  assert.deepEqual(e, [], rel)
  const s = compileScript(d, { id: rel, inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(s.content))(requerer, mod, mod.exports, ...Object.values(globais))
  return mod.exports.default
}
const PECA = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((n) => [n, componente(`components/${n}.vue`)]))

// A página: o script e o template à parte (o `ref="grupos"` liga pelo estado do setup).
const PAGINA = 'pages/envios-threema.vue'
const { descriptor: dPagina } = parse(ler(PAGINA), { filename: PAGINA })
const sPagina = compileScript(dPagina, { id: 'threema-m558' })
const tPagina = compileTemplate({ source: dPagina.template.content, filename: PAGINA, id: 'threema-m558', compilerOptions: { bindingMetadata: sPagina.bindings, comments: false } })
assert.deepEqual(tPagina.errors, [])

// ═══════════════════════════════════════════════ dados falsos e o dublê do servidor
const ENVIO_X = { chave: 'envio.x', nome: 'Envio X' }
const ENVIO_Y = { chave: 'envio.y', nome: 'Envio Y' }
// Os grupos que "o banco de teste" já põe em uso ao criar (como pôr num envio no banco de teste).
const USO_AO_CRIAR = {
  'TESTE D': [ENVIO_X, { ...ENVIO_X, regra: 'r1' }, ENVIO_Y],
  'TESTE EM USO': [ENVIO_X, { grupo: 'g-1', nome: 'grupo Estoque e NF' }],
}
const LISTA = {
  gerado_em: 'x', emergencia: { usar_legado: false, alterado_por: null, alterado_em: null, env_desligado: false },
  paineis: [], contagem: {}, total: 0, envios: [], pessoa: null,
}
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, status, data: { detail } })
// O texto da coluna Uso de hoje (o mesmo que o servidor manda no "só conferir").
const usoGrupo = (g) => {
  const n = new Set(g.usado_em.map((u) => u.chave)).size
  return n ? `usado em ${n} ${n === 1 ? 'envio' : 'envios'}` : 'não está em nenhum envio'
}
const usoContato = (c) => (c.usado_em.length ? c.usado_em.map((u) => u.nome).join(', ') : '—')
const MSG_409_GRUPO = (g) => `O grupo '${g.nome}' está em uso: ${[...new Set(g.usado_em.map((u) => u.nome))].join(', ')}. Tire-o desses envios antes.`
const MSG_409_CONTATO = (c) => `O contato ${c.nome} está em uso: ${[...new Set(c.usado_em.map((u) => u.nome))].join(', ')}. Desative-o ou tire-o de lá antes.`

function dubleApi({ admin = true, gruposExtras = 0 } = {}) {
  let seq = 0
  const id = (p) => `${p}-${++seq}`
  const banco = {
    grupos: [...Array.from({ length: 7 }, (_, i) => ({ id: `g-real-${i + 1}`, nome: `Grupo real ${i + 1}`, descricao: null, usado_em: [ENVIO_X] })),
      ...Array.from({ length: gruposExtras }, (_, i) => ({ id: `g-extra-${i + 1}`, nome: `Extra ${String(i + 1).padStart(4, '0')}`, descricao: null, usado_em: [] }))],
    contatos: [{ id: 'c-roma', nome: 'Roma', threema_id: 'VB…', ativo: true, origem: 'migracao', observacao: null, usado_em: [ENVIO_X], e_de_usuario: null }],
  }
  const calls = []
  // `segurar`: o próximo "só conferir" espera até `soltar()` (o Excluir não liga antes).
  const ctl = { segurar: false, soltar: null }
  const lote = (lista, ids, conferir, recusa, uso) => {
    if (ids.length > 1000) return { excluidos: [], recusados: ids.map((i) => ({ id: i, nome: i, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
    if (conferir) {
      const detalhes = {}
      const recusados = []
      for (const i of ids) {
        const x = lista.find((y) => y.id === i)
        if (x) detalhes[i] = uso(x)
        else recusados.push({ id: i, nome: i, motivo: 'Esse grupo não existe mais.' })
      }
      return { detalhes, recusados }
    }
    const excluidos = []
    const recusados = []
    for (const i of ids) {
      const k = lista.findIndex((y) => y.id === i)
      if (k < 0) recusados.push({ id: i, nome: i, motivo: 'Esse grupo não existe mais.' })
      else if (lista[k].usado_em.length) recusados.push({ id: i, nome: lista[k].nome, motivo: recusa(lista[k]) })
      else { lista.splice(k, 1); excluidos.push(i) }
    }
    return { excluidos, recusados, notas: [] }
  }
  const api = async (url, options = {}) => {
    const metodo = options.method ?? 'GET'
    const body = options.body === undefined ? undefined : structuredClone(Vue.toRaw(options.body))
    calls.push([metodo, url, body])
    if (url === '/api/threema/emergencia') throw new Error('a emergência não pode ser chamada pelo teste')
    if (metodo === 'DELETE') throw new Error(`a tela não usa mais o DELETE de um: ${url}`)
    if (url.endsWith('/excluir-varios')) {
      if (!admin) throw erro(403, { code: 'admin_only' })
      if (body.so_conferir && ctl.segurar) {
        ctl.segurar = false
        await new Promise((r) => { ctl.soltar = r })
      }
      return url.includes('/grupos/')
        ? lote(banco.grupos, body.ids, body.so_conferir, MSG_409_GRUPO, usoGrupo)
        : lote(banco.contatos, body.ids, body.so_conferir, MSG_409_CONTATO, usoContato)
    }
    if (url === '/api/threema/envios') return structuredClone(LISTA)
    if (url === '/api/threema/pessoas') {
      return structuredClone({
        usuarios: [],
        grupos: [...banco.grupos].sort((a, b) => a.nome.localeCompare(b.nome)).map((g) => ({ ...g, membros: [] })),
        contatos: [...banco.contatos].sort((a, b) => (a.ativo === b.ativo ? a.nome.localeCompare(b.nome) : a.ativo ? -1 : 1)),
      })
    }
    if (metodo === 'POST' && url === '/api/threema/grupos') {
      const g = { id: id('g'), nome: body.nome, descricao: body.descricao, usado_em: USO_AO_CRIAR[body.nome] ?? [] }
      banco.grupos.push(g)
      return { id: g.id, nome: g.nome, descricao: g.descricao }
    }
    let m = /^\/api\/threema\/grupos\/([^/]+)$/.exec(url)
    if (metodo === 'PATCH' && m) {
      const g = banco.grupos.find((x) => x.id === m[1])
      Object.assign(g, { nome: body.nome ?? g.nome })
      return { id: g.id, nome: g.nome, descricao: g.descricao }
    }
    if (metodo === 'POST' && url === '/api/threema/contatos') {
      if (!/^[A-Z0-9]{8}$/.test(String(body.threema_id).trim().toUpperCase())) throw erro(422, { code: 'contato_invalido', message: 'O ID do Threema tem 8 letras/números (ex.: ABCD1234): confira e tente de novo.' })
      const c = { id: id('c'), nome: body.nome, threema_id: 'TS…', ativo: true, origem: 'tela', observacao: body.observacao, usado_em: USO_AO_CRIAR[body.nome] ?? [], e_de_usuario: null }
      banco.contatos.push(c)
      return c
    }
    m = /^\/api\/threema\/contatos\/([^/]+)$/.exec(url)
    if (metodo === 'PATCH' && m) {
      const c = banco.contatos.find((x) => x.id === m[1])
      if (!c) throw erro(404, { code: 'contato_inexistente', message: 'Esse contato não existe mais.' })
      if ('nome' in body) c.nome = body.nome
      if ('ativo' in body) c.ativo = body.ativo
      return structuredClone(c)
    }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  return { api, banco, calls, ctl }
}

// ═══════════════════════════════════════════════ a página no jsdom
const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}

async function montar({ admin = true, gruposExtras = 0, aba = 'grupos' } = {}) {
  const { api, banco, calls, ctl } = dubleApi({ admin, gruposExtras })
  const user = { role: admin ? 'admin' : 'user', status: 'active', permissions: {} }
  const route = Vue.reactive({ query: { aba }, path: '/envios-threema' })
  const router = { replace: ({ query }) => { route.query = { ...query } } }
  const prompts = []
  const proximoNome = { valor: null }
  const globais = {
    useApi: () => ({ api }),
    useIsAdmin: () => Vue.computed(() => user.role === 'admin'),
    confirm: () => { throw new Error('a tela não usa mais o confirm() aqui') },
    prompt: (t, v) => { prompts.push([t, v]); return proximoNome.valor },
  }
  const paginaGlobais = { ...globais, definePageMeta: () => {}, useRoute: () => route, useRouter: () => router }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(paginaGlobais), transpile(sPagina.content))(requerer, mod, mod.exports, ...Object.values(paginaGlobais))
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tPagina.code))(requerer, t, t.exports)
  const comp = { ...mod.exports.default, render: t.exports.render }

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp(comp)
  app.config.warnHandler = () => {}
  app.config.errorHandler = (e) => { throw e }
  registrarTopo(app, { user, rota: '/envios-threema' })
  for (const [n, c] of Object.entries(PECA)) app.component(n, c)
  app.component('EnviosThreemaGrupos', componente('components/EnviosThreemaGrupos.vue', globais))
  app.component('EnviosThreemaContatos', componente('components/EnviosThreemaContatos.vue', globais))
  app.component('EnviosThreemaSeletor', { props: ['modelValue', 'pessoas', 'tipos'], setup: () => () => Vue.h('div', { 'data-seletor': '' }) })
  app.component('EnviosThreemaGaveta', { props: ['chave', 'regra'], setup: () => () => null })
  app.mount(el)
  await esperar()

  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const texto = (no) => no.textContent.replace(/\s+/g, ' ').trim()
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (input, valor) => {
    input.value = valor
    input.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  const barra = () => $('[data-cadastros-barra]')
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const linhasTr = () => $$('tbody tr').filter((tr) => tr.querySelector('input[data-selecionar]'))
  const nomeDaLinha = (tr) => tr.querySelector('input[data-selecionar]').getAttribute('aria-label').replace(/^Selecionar /, '')
  const linhas = () => linhasTr().map(nomeDaLinha)
  const linhaDe = (nome) => linhasTr().find((tr) => nomeDaLinha(tr) === nome)
  const caixa = (nome) => linhaDe(nome)?.querySelector('input[data-selecionar]')
  const marcadas = () => linhasTr().filter((tr) => tr.querySelector('input[data-selecionar]').checked).map(nomeDaLinha)
  const marcar = async (...nomes) => { for (const n of nomes) await clicar(caixa(n)) }
  const resultado = () => $('[data-aviso="resultado-selecao"]')
  const lotes = () => calls.filter(([metodo, u]) => metodo === 'POST' && u.endsWith('/excluir-varios'))
  const escritas = () => calls.filter(([metodo]) => metodo !== 'GET')
  const subAba = async (rotulo) => clicar($$('nav[aria-label="Seções do Threema"] button').find((b) => texto(b) === rotulo))
  // O que está na barra, na ordem (data-acao e o contador).
  const ordemDaBarra = () => [...barra().querySelectorAll('[data-acao], [data-contador]')].map((n) => n.dataset.acao || 'contador').filter((a) => a !== 'limpar-selecao')
  // A janela: o título, a frase, a lista (nome — detalhe), os avisos e o botão.
  const naJanela = () => {
    const j = janela()
    if (!j) return null
    return {
      titulo: texto(j.querySelector('[data-texto="titulo"]')),
      frase: texto(j.querySelector('[data-texto="frase"]')),
      lista: [...j.querySelectorAll('[data-lista-selecao] li')].map(texto),
      avisos: [...j.querySelectorAll('[data-avisos-janela] li')].map(texto),
      botao: j.querySelector('[data-acao="confirmar-selecao"]'),
    }
  }
  // Cria um grupo pelo "+ Incluir" (o formulário do grupo).
  const criarGrupo = async (nome) => {
    await clicar('[data-acao="incluir"]')
    const form = $('[data-form-grupo]')
    assert.ok(form, 'o + Incluir abre o formulário do grupo')
    await digitar(form.querySelector('input'), nome)
    await clicar([...form.querySelectorAll('button')].find((b) => texto(b) === 'Criar grupo'))
    assert.equal($('[data-form-grupo]'), null)
  }
  // Cadastra um contato pelo "+ Incluir" (a janela do cadastro).
  const criarContato = async (nome, rid) => {
    await clicar('[data-acao="incluir"]')
    const j = $('[data-janela="incluir-contato"]')
    assert.ok(j, 'o + Incluir abre a janela do cadastro')
    await digitar(j.querySelector('[data-campo="nome"]'), nome)
    await digitar(j.querySelector('[data-campo="threema_id"]'), rid)
    await clicar('[data-acao="cadastrar-contato"]')
  }
  return {
    el, $, $$, texto, clicar, digitar, barra, janela, contador, linhas, linhaDe, caixa, marcadas, marcar, resultado,
    lotes, escritas, subAba, ordemDaBarra, naJanela, criarGrupo, criarContato, banco, calls, ctl, route, prompts, proximoNome,
    fechar: () => { app.unmount(); el.remove(); for (const j of document.querySelectorAll('[data-janela]')) j.remove() },
  }
}

;(async () => {
  // ─────────────── o código: sem a coluna Ações nem a exclusão de um por um
  {
    const grupos = ler('components/EnviosThreemaGrupos.vue')
    const contatos = ler('components/EnviosThreemaContatos.vue')
    const pagina = ler(PAGINA)
    assert.doesNotMatch(grupos, /function apagar|Pencil|Trash2|method: 'DELETE'/, 'Grupos: saíram o lápis e a lixeira da linha')
    assert.doesNotMatch(contatos, /function apagar|function alternar|Trash2|method: 'DELETE'|confirm\(/, 'Contatos: saíram renomear/desativar/lixeira da linha')
    assert.doesNotMatch(dPagina.template.content.replace(/<!--[\s\S]*?-->/g, ''), /Novo grupo|data-acao="novo-grupo"/, 'saiu o "Novo grupo"')
    assert.match(pagina, /const isAdmin = useIsAdmin\(\)/)
    assert.doesNotMatch(lib.avisosDesativarContato.toString() + grupos + contatos, /bling/i)
  }

  // ─────────────── (a), (b), (c), (d), (i), (j), (k): Grupos, administrador
  {
    const t = await montar()
    // (a) a barra: Ligar a emergência | + Incluir | Selecionar todos | lixeira | contador.
    assert.deepEqual(t.ordemDaBarra(), ['emergencia', 'incluir', 'selecionar-todos', 'excluir-selecionados', 'contador'])
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', '+ Incluir branco')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), 'com o +')
    assert.equal(t.texto(incluir), 'Incluir')
    assert.equal(incluir.disabled, false)
    // (k) a emergência: igual (o texto, a cor comum e a dica de hoje); nunca chamada.
    const emergencia = t.$('[data-acao="emergencia"]')
    assert.equal(t.texto(emergencia), 'Ligar a emergência')
    assert.equal(emergencia.className, 'btn btn-sm h-7 py-0')
    assert.match(emergencia.title, /^Emergência: voltar todos para a configuração antiga\. Desligada\./)
    // sem coluna Ações: a 1ª é a caixinha (sem título); nenhuma ação na linha
    const ths = t.$$('thead th')
    assert.equal(ths[0].dataset.coluna, 'selecao')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção')
    assert.deepEqual(ths.map(t.texto), ['', 'Grupo', 'Quem está', 'Uso'])
    assert.equal(t.$$('tbody [data-icone="Pencil"], tbody [data-icone="Trash2"]').length, 0)
    assert.equal(t.$$('tbody tr button').length, 0, 'nenhum botão nas linhas')
    assert.equal(t.linhas().length, 7)
    assert.equal(t.contador(), '7 grupos · 0 selecionados')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true, 'lixeira desligada sem marcados')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').getAttribute('aria-label'), 'Excluir selecionados')

    // (i) Selecionar todos: "7 selecionados"; o × limpa (nada vai ao servidor).
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '7 grupos · 7 selecionados')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '7 grupos · 0 selecionados')
    assert.deepEqual(t.escritas(), [])

    // (b) + Incluir cria TESTE A e TESTE B ("9 grupos"); clicar na linha do A abre o formulário.
    await t.criarGrupo('TESTE A')
    await t.criarGrupo('TESTE B')
    assert.equal(t.contador(), '9 grupos · 0 selecionados')
    await t.clicar(t.caixa('TESTE A'))
    assert.equal(t.$('[data-form-grupo]'), null, 'a caixinha só marca: não abre o formulário')
    assert.deepEqual(t.marcadas(), ['TESTE A'])
    await t.clicar(t.linhaDe('TESTE A').cells[1])
    const form = t.$('[data-form-grupo]')
    assert.ok(form, 'clicar na linha abre o formulário do lápis')
    assert.equal(form.querySelector('input').value, 'TESTE A')
    assert.ok([...form.querySelectorAll('button')].some((b) => t.texto(b) === 'Salvar'))
    await t.clicar([...form.querySelectorAll('button')].find((b) => t.texto(b) === 'cancelar'))

    // (c) marcar A e B: a janela com o Uso de hoje; o Excluir só liga depois do detalhe.
    await t.marcar('TESTE B')
    assert.equal(t.contador(), '9 grupos · 2 selecionados')
    t.ctl.segurar = true
    await t.clicar('[data-acao="excluir-selecionados"]')
    let j = t.naJanela()
    assert.equal(j.titulo, 'Excluir selecionados')
    assert.equal(j.frase, 'Excluir os 2 grupos marcados?')
    assert.equal(j.botao.disabled, true, 'sem o detalhe, o Excluir não liga')
    assert.ok(t.janela().querySelector('[data-aviso="detalhe-carregando"]'))
    t.ctl.soltar()
    await esperar()
    j = t.naJanela()
    assert.deepEqual(j.lista, ['TESTE A — não está em nenhum envio', 'TESTE B — não está em nenhum envio'])
    assert.equal(j.botao.disabled, false)
    const ids = { A: t.banco.grupos.find((g) => g.nome === 'TESTE A').id, B: t.banco.grupos.find((g) => g.nome === 'TESTE B').id }
    assert.deepEqual(t.lotes().at(-1), ['POST', '/api/threema/grupos/excluir-varios', { ids: [ids.A, ids.B], so_conferir: true }])
    await t.clicar(j.botao)
    assert.deepEqual(t.lotes().at(-1)[2], {
      ids: [ids.A, ids.B], confirmados: [ids.A, ids.B],
      vistos: { [ids.A]: 'não está em nenhum envio', [ids.B]: 'não está em nenhum envio' },
    })
    assert.equal(t.janela(), null)
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídos.')
    assert.equal(t.contador(), '7 grupos · 0 selecionados')
    assert.ok(!t.linhas().includes('TESTE A') && !t.linhas().includes('TESTE B'))

    // (d) C livre e D em uso: D recusado com a frase do 409 e segue marcado; liberado, sai.
    await t.criarGrupo('TESTE C')
    await t.criarGrupo('TESTE D')
    const d = t.banco.grupos.find((g) => g.nome === 'TESTE D')
    assert.equal(t.texto(t.linhaDe('TESTE D').cells[3]), 'usado em 2 envios')
    await t.marcar('TESTE C', 'TESTE D')
    await t.clicar('[data-acao="excluir-selecionados"]')
    j = t.naJanela()
    assert.deepEqual(j.lista, ['TESTE C — não está em nenhum envio', 'TESTE D — usado em 2 envios'])
    await t.clicar(j.botao)
    const r = t.resultado()
    assert.equal(t.texto(r.querySelector('[data-texto="resultado"]')), '1 excluído; 1 recusado:')
    assert.deepEqual([...r.querySelectorAll('[data-lista-recusados] li')].map(t.texto), [`TESTE D: ${MSG_409_GRUPO(d)}`])
    assert.deepEqual(t.marcadas(), ['TESTE D'], 'o recusado segue marcado')
    assert.equal(t.contador(), '8 grupos · 1 selecionado')
    d.usado_em = [] // liberar (no banco de teste)
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.naJanela().lista, ['TESTE D — não está em nenhum envio'])
    await t.clicar(t.naJanela().botao)
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluído.')
    assert.equal(t.contador(), '7 grupos · 0 selecionados')

    // (j) TESTE E marcado; ir a Contatos limpa; voltar também; excluir o E.
    await t.criarGrupo('TESTE E')
    await t.marcar('TESTE E')
    assert.equal(t.contador(), '8 grupos · 1 selecionado')
    await t.subAba('Contatos externos')
    assert.equal(t.route.query.aba, 'contatos')
    assert.equal(t.contador(), '1 contato · 0 selecionados')
    await t.subAba('Grupos')
    assert.equal(t.contador(), '8 grupos · 0 selecionados')
    assert.deepEqual(t.marcadas(), [])
    await t.marcar('TESTE E')
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela().botao)
    assert.equal(t.contador(), '7 grupos · 0 selecionados')
    // os 7 "reais" nunca foram ao servidor para sair; nenhum DELETE, nenhuma emergência
    assert.ok(t.lotes().every(([, , b]) => b.ids.every((i) => !i.startsWith('g-real-'))))
    assert.equal(t.banco.grupos.length, 7)
    t.fechar()
  }

  // ─────────────── (e), (f), (g): Contatos externos, administrador
  {
    const t = await montar({ aba: 'contatos' })
    assert.deepEqual(t.ordemDaBarra(), ['emergencia', 'incluir', 'selecionar-todos', 'extra-desativar', 'excluir-selecionados', 'contador'])
    assert.equal(t.contador(), '1 contato · 0 selecionados')
    assert.equal(t.$('[data-form-contato]'), null, 'o formulário de cima saiu')
    assert.deepEqual(t.$$('thead th').map(t.texto), ['', 'Contato', 'ID', 'Uso', 'Situação'])
    assert.equal(t.$$('tbody tr button').filter((b) => !b.hasAttribute('data-renomear')).length, 0, 'na linha, só o nome (renomear)')
    assert.equal(t.$('[data-acao="extra-desativar"]').disabled, true)

    // (e) + Incluir: a janela com a conferência do ID; cadastra ("2 contatos").
    await t.clicar('[data-acao="incluir"]')
    const inc = t.$('[data-janela="incluir-contato"]')
    assert.equal(document.activeElement, inc.querySelector('[data-campo="nome"]'), 'o cursor já no Nome')
    assert.deepEqual([...inc.querySelectorAll('label')].map((l) => t.texto(l)), ['Nome', 'ID do Threema', 'Observação'])
    await t.digitar(inc.querySelector('[data-campo="nome"]'), 'TESTE C1')
    await t.digitar(inc.querySelector('[data-campo="threema_id"]'), 'abc')
    assert.ok(t.$('[data-id-invalido]'), 'ID fora do formato: avisa')
    assert.equal(t.$('[data-acao="cadastrar-contato"]').disabled, true, 'e o Cadastrar não liga')
    await t.clicar('[data-acao="cancelar-incluir"]')
    assert.equal(t.$('[data-janela="incluir-contato"]'), null)
    await t.criarContato('TESTE C1', 'tstk0011')
    assert.equal(t.$('[data-janela="incluir-contato"]'), null, 'cadastrou: a janela fecha')
    assert.deepEqual(t.calls.find(([m, u]) => m === 'POST' && u === '/api/threema/contatos')[2], { nome: 'TESTE C1', threema_id: 'tstk0011', observacao: null })
    assert.equal(t.contador(), '2 contatos · 0 selecionados')
    // clicar no nome renomeia (o prompt de hoje)
    t.proximoNome.valor = 'TESTE C1 novo'
    await t.clicar(t.linhaDe('TESTE C1').querySelector('[data-renomear]'))
    assert.deepEqual(t.prompts.at(-1), ['Novo nome do contato:', 'TESTE C1'])
    const c1 = t.banco.contatos.find((c) => c.nome === 'TESTE C1 novo')
    assert.deepEqual(t.calls.filter(([m]) => m === 'PATCH').at(-1), ['PATCH', `/api/threema/contatos/${c1.id}`, { nome: 'TESTE C1 novo' }])
    assert.deepEqual(t.marcadas(), [], 'renomear não marca')
    // marcar e Desativar: inativo e sai da seleção
    await t.marcar('TESTE C1 novo')
    await t.clicar('[data-acao="extra-desativar"]')
    let j = t.naJanela()
    assert.equal(j.titulo, 'Desativar selecionados')
    assert.equal(j.frase, 'Desativar o contato marcado?')
    assert.deepEqual(j.avisos, [], 'sem uso: sem aviso')
    assert.equal(j.botao.disabled, false, 'sem detalhe do servidor: liga na hora')
    await t.clicar(j.botao)
    assert.deepEqual(t.calls.filter(([m]) => m === 'PATCH').at(-1), ['PATCH', `/api/threema/contatos/${c1.id}`, { ativo: false }])
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 desativado.')
    assert.equal(t.texto(t.linhaDe('TESTE C1 novo').cells[4]), 'inativo')
    assert.deepEqual(t.marcadas(), [], 'saiu da seleção')
    // marcar de novo: só inativo, vira Reativar
    await t.marcar('TESTE C1 novo')
    assert.equal(t.$('[data-acao="extra-desativar"]'), null)
    assert.equal(t.texto(t.$('[data-acao="extra-reativar"]')), 'Reativar')
    await t.clicar('[data-acao="extra-reativar"]')
    await t.clicar(t.naJanela().botao)
    assert.deepEqual(t.calls.filter(([m]) => m === 'PATCH').at(-1)[2], { ativo: true })
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 reativado.')
    assert.equal(t.texto(t.linhaDe('TESTE C1 novo').cells[4]), 'ativo')
    // marcar e lixeira: o Uso de hoje ("—") e exclui
    await t.marcar('TESTE C1 novo')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.naJanela().lista, ['TESTE C1 novo — —'])
    await t.clicar(t.naJanela().botao)
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluído.')
    assert.equal(t.contador(), '1 contato · 0 selecionados')

    // (f) contato em uso: Desativar avisa; o resultado traz o aviso de hoje; a lixeira é recusada.
    await t.criarContato('TESTE EM USO', 'TSTK0012')
    const usado = t.banco.contatos.find((c) => c.nome === 'TESTE EM USO')
    await t.marcar('TESTE EM USO')
    await t.clicar('[data-acao="extra-desativar"]')
    j = t.naJanela()
    assert.deepEqual(j.avisos, ['TESTE EM USO está em 2 lista(s): vai parar de receber por elas.'])
    await t.clicar(j.botao)
    let r = t.resultado()
    assert.equal(t.texto(r.querySelector('[data-texto="resultado"]')), '1 desativado.')
    assert.deepEqual([...r.querySelectorAll('[data-lista-notas] li')].map(t.texto), ['TESTE EM USO: está em 2 lista(s): desativado, para de receber por elas.'])
    await t.marcar('TESTE EM USO')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.naJanela().lista, ['TESTE EM USO — Envio X, grupo Estoque e NF'])
    await t.clicar(t.naJanela().botao)
    r = t.resultado()
    assert.equal(t.texto(r.querySelector('[data-texto="resultado"]')), '0 excluídos; 1 recusado:')
    assert.deepEqual([...r.querySelectorAll('[data-lista-recusados] li')].map(t.texto), [`TESTE EM USO: ${MSG_409_CONTATO(usado)}`])
    assert.deepEqual(t.marcadas(), ['TESTE EM USO'], 'segue marcado')
    usado.usado_em = [] // liberar (no banco de teste)
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela().botao)
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluído.')
    assert.deepEqual(t.linhas(), ['Roma'])

    // (g) 1 ativo e 1 inativo marcados: Desativar age só no ativo; o inativo fica de fora, marcado.
    await t.criarContato('TESTE G1', 'TSTK0021')
    await t.criarContato('TESTE G2', 'TSTK0022')
    await t.marcar('TESTE G2')
    await t.clicar('[data-acao="extra-desativar"]')
    await t.clicar(t.naJanela().botao)
    const [g1, g2] = ['TESTE G1', 'TESTE G2'].map((n) => t.banco.contatos.find((c) => c.nome === n))
    assert.equal(g2.ativo, false)
    await t.marcar('TESTE G1', 'TESTE G2')
    assert.ok(t.$('[data-acao="extra-desativar"]'), 'misturados: Desativar')
    await t.clicar('[data-acao="extra-desativar"]')
    j = t.naJanela()
    assert.equal(j.frase, 'Desativar o contato ativo marcado? O inativo fica de fora (continua marcado).')
    const patches = t.calls.filter(([m]) => m === 'PATCH').length
    await t.clicar(j.botao)
    assert.deepEqual(t.calls.filter(([m]) => m === 'PATCH').slice(patches), [['PATCH', `/api/threema/contatos/${g1.id}`, { ativo: false }]], 'só o ativo')
    r = t.resultado()
    assert.equal(t.texto(r.querySelector('[data-texto="resultado"]')), '1 desativado; 1 recusado:')
    assert.deepEqual([...r.querySelectorAll('[data-lista-recusados] li')].map(t.texto), ['TESTE G2: já estava inativo, ficou de fora.'])
    assert.deepEqual(t.marcadas(), ['TESTE G2'], 'o inativo segue marcado')
    // excluir os dois
    await t.marcar('TESTE G1')
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela().botao)
    assert.equal(t.texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídos.')
    assert.deepEqual(t.linhas(), ['Roma'])
    // o Roma nunca foi marcado nem mexido
    assert.ok(t.calls.every(([, u, b]) => !u.includes('c-roma') && !(b?.ids ?? []).includes('c-roma')))
    assert.equal(t.banco.contatos[0].ativo, true)
    t.fechar()
  }

  // ─────────────── (h) 1.001 marcados: a janela avisa e o Excluir não liga
  {
    const t = await montar({ gruposExtras: 994 })
    assert.equal(t.contador(), '1.001 grupos · 0 selecionados')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 grupos · 1.001 selecionados')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.texto(t.janela().querySelector('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(t.naJanela().botao.disabled, true)
    assert.deepEqual(t.lotes(), [], 'nada vai ao servidor (nem o "só conferir")')
    await t.clicar('[data-acao="cancelar-selecao"]')
    t.fechar()
  }

  // ─────────────── sem ser administrador: tudo desligado com a dica de hoje
  for (const aba of ['grupos', 'contatos']) {
    const t = await montar({ admin: false, aba })
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.disabled, true)
    assert.equal(incluir.title, 'Só administrador')
    const todos = t.$('[data-acao="selecionar-todos"]')
    assert.equal(todos.disabled, true)
    assert.equal(todos.closest('label').title, 'Só administrador')
    assert.ok(t.$$('input[data-selecionar]').every((c) => c.disabled), 'caixinhas desligadas')
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    assert.equal(lixeira.disabled, true)
    assert.equal(lixeira.title, 'Só administrador')
    if (aba === 'contatos') {
      assert.equal(t.$('[data-acao="extra-desativar"]').title, 'Só administrador')
      assert.equal(t.$$('[data-renomear]').length, 0, 'o nome não abre o renomear')
    } else {
      await t.clicar(t.$$('tbody tr[data-grupo]')[0].cells[1])
      assert.equal(t.$('[data-form-grupo]'), null, 'a linha não abre o formulário')
    }
    assert.deepEqual(t.escritas(), [])
    t.fechar()
  }

  console.log('envios-threema-selecao-m558: ok')
})().catch((e) => { console.error(e); process.exit(1) })
