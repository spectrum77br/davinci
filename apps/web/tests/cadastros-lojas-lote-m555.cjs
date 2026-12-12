// Run from apps/web: node tests/cadastros-lojas-lote-m555.cjs
// M-555 (Harry 06/12/2026, pedido do dono; regra 18): Cadastros › Contas e-mail, celular e servidor
// incluem e excluem como Estoque › Produtos, com a peça comum da M-550. A página DE VERDADE
// (pages/cadastros/lojas.vue, o setup e o template compilados) montada num DOM do jsdom, com o topo de
// Cadastros e a barra, a caixinha e o resultado da peça de verdade; o servidor é de mentira (só dados
// FALSOS, nenhuma rede), conferindo como as rotas de hoje (grade, POST, GET/PATCH/PUT do cadastro) e a
// POST /api/cadastros/excluir-varios (a permissão de excluir; a conta existe e é do tipo da sub-aba; a
// janela mostrou os vínculos dela, os mesmos de agora; então sai com os vínculos). Os TESTES do pedido:
//  (a) sem Ações; "48 / 36 / 115 contas · 0 selecionadas"; Selecionar todos "48 contas · 48
//      selecionadas" e o × limpa;
//  (b) "+ Incluir" (a janela do + Novo cadastro, no tipo da sub-aba) cria TESTE-A e TESTE-B: +2;
//  (c) a conta TESTE-LOJA (ML) de Cadastros › Contas com o E-mail (Fone, Servidor) = TESTE-A: a
//      TESTE-A mostra ML TESTE-LOJA;
//  (d) busca "TESTE": "2 contas · 0 selecionadas"; Selecionar todos marca só as duas; mudar a busca
//      limpa; (e) marcar a TESTE-A e ir a outra sub-aba limpa;
//  (f) um clique no Código (servidor: também no ID) abre a edição (fechar sem gravar); o duplo clique
//      em outra célula edita na célula; a caixinha não abre nada;
//  (g) as duas marcadas: a janela com os avisos e os vínculos; o Excluir só liga depois deles;
//      Cancelar não apaga; Excluir apaga só as duas, "2 excluídas", e os vínculos saem;
//  (h) nenhuma outra conta mudou; nenhum DELETE de um por vez;
//  (i) quem edita mas não exclui: + Incluir sim, lixeira e caixinhas desligadas; quem só vê: sem
//      + Incluir e sem abrir a edição;
//  (j) recusada segue marcada, com o motivo; 1.001 marcadas: a janela avisa e não liga o Excluir;
//  (k) (b) a (h) nas três sub-abas (vínculo pelo E-mail, pelo Fone e pelo Servidor).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'localStorage']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- os módulos e componentes
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) throw new Error(`import inesperado: ${nome}`)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const { MARKETPLACES, MARKETPLACE_SHORT } = requerer('~/composables/useMarketplaces')
function componente(rel) {
  const arq = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(arq, 'utf8'), { filename: arq })
  assert.deepEqual(errors, [])
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content))(requerer, mod, mod.exports)
  return mod.exports.default
}
const PECAS = {
  CadastrosTopo: componente('../components/CadastrosTopo.vue'),
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue'),
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue'),
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue'),
  // Os do shadcn das janelas de cadastro, no mínimo: botão, campo (v-model) e rótulo.
  Button: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs }, slots.default?.()) },
  Input: {
    inheritAttrs: false,
    props: ['modelValue'],
    emits: ['update:modelValue'],
    setup: (p, { emit, attrs }) => () => Vue.h('input', { ...attrs, value: p.modelValue ?? '', onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
  Label: { setup: (_, { slots }) => () => Vue.h('label', null, slots.default?.()) },
}
const vazio = (nome) => ({ name: nome, setup: () => () => Vue.h('span', { 'data-stub': nome }) })

// A página: o setup (com os globais do Nuxt passados à mão) e o template, compilados.
const arqPagina = path.join(__dirname, '../pages/cadastros/lojas.vue')
const fontePagina = fs.readFileSync(arqPagina, 'utf8')
const pagina = (() => {
  const { descriptor, errors } = parse(fontePagina, { filename: arqPagina })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id: 'lojas-m555' })
  const tp = compileTemplate({
    source: descriptor.template.content,
    filename: arqPagina,
    id: 'lojas-m555',
    compilerOptions: { isTS: true, bindingMetadata: sc.bindings },
  })
  assert.deepEqual(tp.errors, [])
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  return { codigo: transpile(sc.content), render: tmod.exports.render }
})()

// ---------------------------------------------------------------- o servidor de mentira
const SUBABA = { email: 'lojas-email', fone: 'lojas-celular', servidor: 'lojas-servidor' }
const NOME_TIPO = { email: 'e-mail', fone: 'celular', servidor: 'servidor' }
// O campo de Cadastros › Contas (store_info) que liga a conta de cada tipo.
const CAMPO = { email: 'email', fone: 'phone', servidor: 'server' }
const MOTIVO_LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const SUMIU = 'Conta não encontrada (pode já ter sido excluída).'
const SEM_JANELA = 'Confira os vínculos na janela antes de excluir.'
const MUDARAM = 'Os vínculos mudaram depois que a janela abriu. Abra de novo para conferir.'
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { statusCode: status, data: { detail } })

// As contas falsas de hoje: 48 de e-mail, 36 de celular e 115 de servidor (os números do pedido).
function contasFalsas({ email = 48, fone = 36, servidor = 115 } = {}) {
  const l = []
  for (let i = 0; i < email; i++) l.push({ id: `e${i}`, tipo: 'email', codigo: `conta${String(i).padStart(3, '0')}@falso.test`, provedor: 'falso', label: null })
  for (let i = 0; i < fone; i++) l.push({ id: `f${i}`, tipo: 'fone', codigo: `1188800${String(i).padStart(4, '0')}`, provedor: 'falso', label: null })
  for (let i = 0; i < servidor; i++) l.push({ id: `s${i}`, tipo: 'servidor', codigo: String(1000 + i), provedor: 'falso', label: `kfalso${i}` })
  return l
}

function servidor({ quantos, permissoes = { view: true, edit: true, delete: true } } = {}) {
  const estado = {
    cadastros: contasFalsas(quantos),
    companies: [{ id: 'co-falsa', apelido: 'FALSA', razao_social: 'Falsa' }],
    stores: [{ id: 'st-falsa', company_id: 'co-falsa', marketplace: 'shopee', apelido_override: null, status: 'active' }],
    links: [{ cadastro_id: 'e1', store_id: 'st-falsa', alias: null }],
    storeInfo: [],
    calls: [],
    conferindo: null, // promessa que segura o "só conferir" (o Excluir só liga depois)
    antesDoExcluir: null, // muda algo entre a janela e o Excluir
    seq: 0,
  }
  const cadastroOut = (c) => ({ id: c.id, tipo: c.tipo, provedor: c.provedor ?? null, responsavel_id: null, codigo: c.codigo, label: c.label ?? null, status: 'active', obs: c.obs ?? null, raw_links: {} })
  // As células como a grade de verdade: o vínculo (cadastros_stores) e Cadastros › Contas pelo campo do tipo.
  function celulas(c) {
    const cells = Object.fromEntries(MARKETPLACES.map((mk) => [mk, []]))
    for (const l of estado.links.filter((x) => x.cadastro_id === c.id)) {
      const s = estado.stores.find((x) => x.id === l.store_id)
      const co = estado.companies.find((x) => x.id === s.company_id)
      cells[s.marketplace].push({ store_id: s.id, alias: l.alias, company_apelido: co.apelido, store_status: s.status })
    }
    for (const si of estado.storeInfo) {
      const v = si[CAMPO[c.tipo]]
      if (v && v.trim().toLowerCase() === c.codigo.trim().toLowerCase() && !cells[si.platform].some((x) => x.company_apelido === si.account_name)) {
        cells[si.platform].push({ store_id: null, alias: null, company_apelido: si.account_name, store_status: 'active', from_store_info: true })
      }
    }
    return cells
  }
  const vinculos = (c) => {
    const cells = celulas(c)
    const partes = MARKETPLACES.flatMap((mk) => cells[mk].map((x) => x.company_apelido || x.alias || '').sort().map((n) => `${MARKETPLACE_SHORT[mk]} ${n}`))
    return partes.length ? partes.join(', ') : 'sem vínculo'
  }
  function excluirVarios(body) {
    if (!permissoes.delete) throw recusa(403, { code: 'forbidden', resource: 'cadastro', action: 'delete' })
    if (!['email', 'fone', 'servidor'].includes(body.tipo)) throw recusa(400, { code: 'tipo_invalid', mensagem: 'Escolha Contas e-mail, celular ou servidor.' })
    const ids = [...new Set(body.ids.map(String))]
    if (ids.length > 1000) {
      const recusados = ids.map((id) => ({ id, nome: id, motivo: MOTIVO_LIMITE }))
      return body.so_conferir ? { detalhes: {}, recusados } : { excluidos: [], recusados, notas: [] }
    }
    const detalhes = {}
    const recusados = []
    const excluidos = []
    for (const id of ids) {
      const c = estado.cadastros.find((x) => x.id === id)
      if (!c) { recusados.push({ id, nome: id, motivo: SUMIU }); continue }
      if (c.tipo !== body.tipo) { recusados.push({ id, nome: c.codigo, motivo: `É conta de ${NOME_TIPO[c.tipo]}, não de ${NOME_TIPO[body.tipo]}.` }); continue }
      if (body.so_conferir) { detalhes[id] = vinculos(c); continue }
      if (!(body.confirmados || []).includes(id)) { recusados.push({ id, nome: c.codigo, motivo: SEM_JANELA }); continue }
      if ((body.vistos || {})[id] !== vinculos(c)) { recusados.push({ id, nome: c.codigo, motivo: MUDARAM }); continue }
      estado.cadastros = estado.cadastros.filter((x) => x.id !== id)
      estado.links = estado.links.filter((x) => x.cadastro_id !== id)
      excluidos.push(id)
    }
    return body.so_conferir ? { detalhes, recusados } : { excluidos, recusados, notas: [] }
  }
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    estado.calls.push({ url, metodo, body: opts.body ? JSON.parse(JSON.stringify(opts.body)) : undefined })
    if (metodo === 'GET' && url === '/api/cadastros/grid') {
      const rows = [...estado.cadastros]
        .sort((a, b) => a.tipo.localeCompare(b.tipo) || (a.codigo < b.codigo ? -1 : a.codigo > b.codigo ? 1 : 0))
        .map((c) => ({ cadastro: cadastroOut(c), cells: celulas(c) }))
      return { marketplaces: MARKETPLACES, rows }
    }
    if (metodo === 'GET' && url === '/api/stores') return structuredClone(estado.stores)
    if (metodo === 'GET' && url === '/api/companies') return structuredClone(estado.companies)
    if (metodo === 'POST' && url === '/api/cadastros/excluir-varios') {
      if (opts.body.so_conferir && estado.conferindo) await estado.conferindo
      if (!opts.body.so_conferir && estado.antesDoExcluir) estado.antesDoExcluir()
      return excluirVarios(opts.body)
    }
    if (metodo === 'POST' && url === '/api/cadastros') {
      if (!permissoes.edit) throw recusa(403, { code: 'forbidden' })
      const c = { id: `novo${++estado.seq}`, tipo: opts.body.tipo, codigo: opts.body.codigo, provedor: opts.body.provedor ?? null, label: opts.body.label ?? null }
      estado.cadastros.push(c)
      return cadastroOut(c)
    }
    const m = /^\/api\/cadastros\/([^/]+)$/.exec(url)
    if (metodo === 'GET' && m) {
      const c = estado.cadastros.find((x) => x.id === m[1])
      return { ...cadastroOut(c), stores: estado.links.filter((l) => l.cadastro_id === c.id).map((l) => ({ store_id: l.store_id, alias: l.alias })) }
    }
    if (metodo === 'PATCH' && m) {
      const c = estado.cadastros.find((x) => x.id === m[1])
      Object.assign(c, opts.body)
      return cadastroOut(c)
    }
    throw recusa(404, 'not_found')
  }
  return { estado, api, vinculos }
}

const esperar = async () => {
  for (let i = 0; i < 12; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()
const adiado = () => { let r; const p = new Promise((x) => { r = x }); return { p, r } }

async function montar({ tipo = 'email', role = 'admin', permissoes, quantos } = {}) {
  const perms = permissoes ?? { view: true, edit: true, delete: true }
  const srv = servidor({ quantos, permissoes: role === 'admin' ? { view: true, edit: true, delete: true } : perms })
  const rota = Vue.reactive({ params: { aba: SUBABA[tipo] } })
  const g = {
    definePageMeta: () => {},
    useRoute: () => rota,
    useApi: () => ({ api: srv.api }),
    useCan: (recurso, acao) => Vue.computed(() => role === 'admin' || (recurso === 'cadastro' && perms[acao] === true)),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, pagina.codigo)(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const comp = { ...mod.exports.default, render: pagina.render }
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  for (const n of ['RouteTabs', 'CadastrosSubAbas']) app.component(n, vazio(n))
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo, init) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    if (init) no.dispatchEvent(new MouseEvent('click', { bubbles: true, ...init }))
    else no.click()
    await esperar()
  }
  const duplo = async (no) => {
    no.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }))
    await esperar()
  }
  const linha = (codigo) => $(`tbody tr[data-cadastro="${codigo}"]`)
  const caixa = (codigo) => linha(codigo)?.querySelector('input[data-selecionar]')
  const linhas = () => [...el.querySelectorAll('tbody tr[data-cadastro]')].map((tr) => tr.dataset.cadastro)
  const marcadas = () => [...el.querySelectorAll('tbody tr[data-cadastro]')].filter((tr) => tr.querySelector('input[data-selecionar]')?.checked).map((tr) => tr.dataset.cadastro)
  const contador = () => texto($('[data-contador]')?.firstChild)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const listaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') ?? [])].map(texto)
  const resultado = () => $('[data-aviso="resultado-selecao"]')
  const recusadas = () => [...(resultado()?.querySelectorAll('[data-lista-recusados] li') ?? [])].map(texto)
  const posts = (so = null) => srv.estado.calls.filter((c) => c.url === '/api/cadastros/excluir-varios' && (so === null || !!c.body.so_conferir === so))
  const gravacoes = () => srv.estado.calls.filter((c) => c.metodo !== 'GET' && c.url !== '/api/cadastros/excluir-varios')
  const digitar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new Event('input', { bubbles: true }))
    await esperar()
  }
  // A janela de cadastro aberta ("Novo cadastro" / "Editar cadastro"): o campo pelo rótulo e o botão pelo texto.
  const modal = (titulo) => [...el.querySelectorAll('h2')].find((h) => texto(h) === titulo)?.closest('.fixed') ?? null
  const campo = (m, rotulo) => [...m.querySelectorAll('label')].find((l) => texto(l) === rotulo)?.parentElement.querySelector('input, select')
  const botao = (m, t) => [...m.querySelectorAll('button')].find((b) => texto(b) === t)
  // Cria uma conta pelo "+ Incluir" (a janela do + Novo cadastro de antes).
  const incluir = async (codigo) => {
    await clicar('[data-acao="incluir"]')
    const m = modal('Novo cadastro')
    assert.ok(m, 'o + Incluir abre a janela do + Novo cadastro')
    await digitar(campo(m, 'Código *'), codigo)
    await clicar(botao(m, 'Criar'))
    assert.equal(modal('Novo cadastro'), null, 'criou e fechou')
  }
  return {
    el, $, clicar, duplo, linha, caixa, linhas, marcadas, contador, janela, naJanela, listaJanela, resultado, recusadas, posts, gravacoes, digitar, modal, campo, botao, incluir, srv, rota,
    buscar: (t) => digitar($('[data-campo="busca"]'), t),
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}

;(async () => {
  // ---------------------------------------------------------------- o código: a peça, não outra
  assert.match(fontePagina, /from '~\/composables\/useSelecaoLote'/, 'usa a peça da M-550')
  assert.match(fontePagina, /url: '\/api\/cadastros\/excluir-varios',/, 'a rota de lote das três sub-abas')
  assert.match(fontePagina, /corpo: \(\) => \(\{ tipo: tipoDaAba\.value \}\)/, 'manda o tipo da sub-aba')
  assert.match(fontePagina, /limparAo: \[search, subAba\]/, 'busca e sub-aba limpam')
  assert.match(fontePagina, /const podeExcluir = computed\(\(\) => canEdit\.value && canDelete\.value\)/, 'excluir = o de hoje (a lixeira de quem edita + o DELETE com excluir)')
  assert.match(fontePagina, /pode: podeExcluir,/)
  assert.doesNotMatch(fontePagina.slice(fontePagina.indexOf('excluir: {'), fontePagina.indexOf('aoTerminar')), /dica:/, 'sem dica nova (hoje ninguém que vê fica sem)')
  assert.doesNotMatch(fontePagina, /Só administrador|isAdmin/, 'sem "Só administrador" fixo')
  assert.doesNotMatch(fontePagina, /bling/i, 'sem citar o sistema de hoje')
  assert.doesNotMatch(fontePagina, /Trash2|Pencil|data-acao="excluir"|confirm\(`apagar|method: 'DELETE'/, 'sem lápis e lixeira por linha, nem o DELETE um por um')

  for (const tipo of ['email', 'fone', 'servidor']) {
    const N = { email: 48, fone: 36, servidor: 115 }[tipo]
    const A = tipo === 'email' ? 'TESTE-A' : tipo === 'fone' ? '11900000001' : 'TESTE-A'
    const B = tipo === 'email' ? 'TESTE-B' : tipo === 'fone' ? '11900000002' : 'TESTE-B'
    const t = await montar({ tipo })
    const iniciais = t.linhas()
    const gradeInicial = JSON.stringify(t.srv.estado.cadastros)

    // ------------------------------------------------------------ (a) sem Ações; o contador
    assert.deepEqual([...t.el.querySelectorAll('thead th')].map(texto), ['', 'Provedor', 'Código', 'ID', ...MARKETPLACES.map((mk) => MARKETPLACE_SHORT[mk])], `${tipo}: sem Ações, a caixinha na frente`)
    assert.equal(t.$('tbody [data-acao="excluir"]'), null)
    assert.equal(iniciais.length, N)
    assert.equal(t.contador(), `${N} contas · 0 selecionadas`)
    for (const c of iniciais.slice(0, 3)) {
      const cx = t.caixa(c)
      assert.ok(cx && !cx.disabled && !cx.checked, `caixinha na ${c}`)
      assert.equal(cx.getAttribute('aria-label'), `Selecionar ${c}`)
    }
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled, 'sem marcadas: lixeira desligada')
    // A barra: busca | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | contador.
    const barra = t.$('[data-cadastros-barra]')
    const nos = [...barra.querySelectorAll('[data-campo="busca"], [data-acao], [data-contador]')]
    const pos = (s) => nos.findIndex((n) => n.matches(s))
    const ordem = ['[data-campo="busca"]', '[data-acao="atualizar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]'].map(pos)
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), `${tipo}: ordem da barra ${ordem}`)
    assert.equal(t.$('[data-acao="incluir"]').className, 'btn btn-sm h-7 py-0', '+ Incluir branco')
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.equal(t.$('[data-acao="novo-cadastro"]'), null, 'o + Novo cadastro sai')
    // Selecionar todos só para ver; o × limpa logo depois.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), `${N} contas · ${N} selecionadas`)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), `${N} contas · 0 selecionadas`)
    assert.deepEqual(t.marcadas(), [])
    assert.deepEqual(t.posts(), [], 'marcar não vai ao servidor')

    // ------------------------------------------------------------ (b) + Incluir: TESTE-A e TESTE-B
    await t.incluir(A)
    await t.incluir(B)
    const criados = t.srv.estado.calls.filter((c) => c.metodo === 'POST' && c.url === '/api/cadastros')
    assert.deepEqual(criados.map((c) => c.body), [{ tipo, codigo: A }, { tipo, codigo: B }], 'no tipo da sub-aba, como o + Novo cadastro')
    assert.equal(t.contador(), `${N + 2} contas · 0 selecionadas`)

    // ------------------------------------------------------------ (c) TESTE-LOJA (ML) com o campo = TESTE-A
    t.srv.estado.storeInfo.push({ platform: 'ml', account_name: 'TESTE-LOJA', [CAMPO[tipo]]: A })
    await t.clicar('[data-acao="atualizar"]')
    const colML = 4 + MARKETPLACES.indexOf('ml')
    assert.equal(texto(t.linha(A).querySelectorAll('td')[colML]), 'TESTE-LOJA', `${tipo}: TESTE-A mostra ML TESTE-LOJA`)
    assert.equal(texto(t.linha(B).querySelectorAll('td')[colML]), '')

    // ------------------------------------------------------------ (d) busca "TESTE" (no celular, o código)
    const filtro = tipo === 'fone' ? '1190000000' : 'TESTE'
    await t.buscar(filtro)
    assert.deepEqual(t.linhas(), [A, B])
    assert.equal(t.contador(), '2 contas · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), [A, B], 'Selecionar todos marca só as duas')
    assert.equal(t.contador(), '2 contas · 2 selecionadas')
    await t.buscar(`${filtro}-`)
    await t.buscar(filtro)
    assert.equal(t.contador(), '2 contas · 0 selecionadas', 'mudar a busca limpa')

    // ------------------------------------------------------------ (e) outra sub-aba limpa
    await t.clicar(t.caixa(A))
    assert.equal(t.contador(), '2 contas · 1 selecionada')
    const outra = tipo === 'email' ? 'lojas-celular' : 'lojas-email'
    t.rota.params.aba = outra
    await esperar()
    t.rota.params.aba = SUBABA[tipo]
    await esperar()
    assert.deepEqual(t.marcadas(), [], 'trocar de sub-aba limpa')
    assert.equal(t.contador(), '2 contas · 0 selecionadas')
    // O Atualizar também limpa.
    await t.clicar(t.caixa(A))
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.marcadas(), [], 'o Atualizar limpa')

    // ------------------------------------------------------------ (f) clique no Código; duplo clique nas outras
    await t.clicar(t.caixa(A))
    assert.equal(t.modal('Editar cadastro'), null, 'a caixinha só marca')
    await t.clicar('[data-acao="limpar-selecao"]')
    await t.clicar(t.linha(A).querySelector('[data-acao="editar"]'))
    let m = t.modal('Editar cadastro')
    assert.ok(m, 'um clique no Código abre a edição do lápis')
    assert.equal(t.campo(m, 'Código *').value, A)
    // O 2º clique de um duplo clique cai no fundo da janela: ela não fecha.
    await t.clicar(m, { detail: 2 })
    assert.ok(t.modal('Editar cadastro'), 'o duplo clique no Código não fecha a janela')
    await t.clicar(t.botao(m, 'cancelar'))
    assert.equal(t.modal('Editar cadastro'), null)
    assert.deepEqual(t.gravacoes().filter((c) => c.metodo !== 'POST'), [], 'fechar sem gravar')
    // No servidor, o ID também abre a edição; nas outras sub-abas, o duplo clique edita o ID na célula.
    const idCel = t.linha(A).querySelectorAll('td')[3]
    if (tipo === 'servidor') {
      await t.clicar(idCel.querySelector('[data-acao="editar-id"]'))
      assert.ok(t.modal('Editar cadastro'), 'servidor: o ID abre a edição')
      await t.clicar(t.botao(t.modal('Editar cadastro'), 'cancelar'))
    } else {
      assert.equal(idCel.querySelector('[data-acao="editar-id"]'), null)
      await t.duplo(idCel.querySelector('span'))
      assert.ok(idCel.querySelector('input'), 'o duplo clique no ID edita na célula')
      idCel.querySelector('input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await esperar()
      assert.equal(idCel.querySelector('input'), null)
    }
    const provCel = t.linha(A).querySelectorAll('td')[1]
    await t.duplo(provCel.querySelector('span'))
    assert.ok(provCel.querySelector('input'), 'o duplo clique no Provedor edita na célula')
    provCel.querySelector('input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await esperar()
    assert.equal(provCel.querySelector('input'), null)
    assert.deepEqual(t.gravacoes().filter((c) => c.metodo !== 'POST'), [], 'nada gravado na edição')

    // ------------------------------------------------------------ (g) excluir as duas
    await t.clicar(t.caixa(A))
    await t.clicar(t.caixa(B))
    assert.equal(t.contador(), '2 contas · 2 selecionadas')
    const segura = adiado()
    t.srv.estado.conferindo = segura.p
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.janela(), 'a janela abre')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir as 2 contas marcadas?')
    assert.equal(texto(t.naJanela('[data-aviso="irreversivel"]')), 'Esta ação é irreversível e desfaz os vínculos com as plataformas (os de cada conta estão na lista).')
    assert.ok(t.naJanela('[data-aviso="detalhe-carregando"]'), 'Conferindo…')
    assert.equal(t.naJanela('[data-acao="confirmar-selecao"]').disabled, true, 'o Excluir só liga depois dos vínculos')
    segura.r()
    t.srv.estado.conferindo = null
    await esperar()
    assert.deepEqual(t.listaJanela(), [`${A} — ML TESTE-LOJA`, `${B} — sem vínculo`], 'os vínculos de cada conta, vindos do servidor')
    assert.equal(t.naJanela('[data-acao="confirmar-selecao"]').disabled, false)
    assert.deepEqual(t.posts(true).at(-1).body, { tipo, ids: t.posts(true).at(-1).body.ids, so_conferir: true })
    // Cancelar não apaga.
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.deepEqual(t.posts(false), [], 'Cancelar não apaga')
    assert.deepEqual(t.marcadas(), [A, B])
    // Excluir: só as duas, "2 excluídas".
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    const enviado = t.posts(false).at(-1).body
    assert.equal(enviado.tipo, tipo)
    assert.deepEqual(enviado.ids, ['novo1', 'novo2'], 'só as duas marcadas e listadas')
    assert.deepEqual(enviado.confirmados, ['novo1', 'novo2'], 'as duas com os vínculos mostrados')
    assert.deepEqual(enviado.vistos, { novo1: 'ML TESTE-LOJA', novo2: 'sem vínculo' })
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.linha(A), null)
    assert.equal(t.linha(B), null)
    assert.equal(t.contador(), '0 contas · 0 selecionadas')

    // ------------------------------------------------------------ (h) nada mais mudou
    t.srv.estado.storeInfo = [] // apagar a TESTE-LOJA
    await t.buscar('')
    assert.deepEqual(t.linhas(), iniciais, 'as contas de antes, todas')
    assert.equal(JSON.stringify(t.srv.estado.cadastros), gradeInicial, 'nenhuma outra conta mudou')
    assert.equal(t.srv.estado.calls.filter((c) => c.metodo === 'DELETE').length, 0, 'nenhum DELETE um por um')
    assert.equal(t.contador(), `${N} contas · 0 selecionadas`)
    t.fechar()
  }

  // ---------------------------------------------------------------- (j) recusada segue marcada, com o motivo
  {
    const t = await montar({ tipo: 'email', quantos: { email: 3, fone: 1, servidor: 1 } })
    const [x, y, z] = t.linhas()
    await t.clicar(t.caixa(x))
    await t.clicar(t.caixa(y))
    await t.clicar(t.caixa(z))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), [`${x} — sem vínculo`, `${y} — Shopee FALSA`, `${z} — sem vínculo`])
    // Depois que a janela abriu, a y ganhou um vínculo no ML.
    t.srv.estado.antesDoExcluir = () => {
      t.srv.estado.stores.push({ id: 'st-2', company_id: 'co-falsa', marketplace: 'ml', apelido_override: null, status: 'active' })
      t.srv.estado.links.push({ cadastro_id: 'e1', store_id: 'st-2', alias: null })
      t.srv.estado.antesDoExcluir = null
    }
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídas; 1 recusada:')
    assert.deepEqual(t.recusadas(), [`${y}: ${MUDARAM}`])
    assert.deepEqual(t.linhas(), [y], 'as outras saíram')
    assert.deepEqual(t.marcadas(), [y], 'a recusada segue marcada')
    assert.equal(t.contador(), '1 conta · 1 selecionada')
    // Abrindo de novo, com os vínculos de agora, ela sai.
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), [`${y} — ML FALSA, Shopee FALSA`])
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    assert.deepEqual(t.linhas(), [])
    t.fechar()
  }
  {
    // A conta que sumiu (outra pessoa excluiu) antes da janela: o motivo aparece na lista e ela não
    // vai como confirmada; a outra sai.
    const t = await montar({ tipo: 'fone', quantos: { email: 1, fone: 2, servidor: 1 } })
    const [x, y] = t.linhas()
    await t.clicar(t.caixa(x))
    await t.clicar(t.caixa(y))
    t.srv.estado.cadastros = t.srv.estado.cadastros.filter((c) => c.codigo !== x)
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), [`${x} — ${SUMIU}`, `${y} — sem vínculo`])
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    const enviado = t.posts(false).at(-1).body
    assert.deepEqual(enviado.confirmados, ['f1'], 'só a que a janela mostrou os vínculos')
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída; 1 recusada:')
    assert.deepEqual(t.recusadas(), [`${x}: ${SUMIU}`])
    assert.deepEqual(t.linhas(), [], 'a que sumiu some na releitura')
    t.fechar()
  }

  // ---------------------------------------------------------------- (j) 1.001 marcadas
  {
    const t = await montar({ tipo: 'servidor', quantos: { email: 1, fone: 1, servidor: 1001 } })
    assert.equal(t.contador(), '1.001 contas · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 contas · 1.001 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), MOTIVO_LIMITE)
    assert.equal(t.naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    assert.deepEqual(t.posts(), [], 'nem a conferência vai ao servidor')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  // ---------------------------------------------------------------- (i) as permissões de hoje
  {
    // Quem edita mas não exclui (o DELETE recusaria): + Incluir sim; caixinhas e lixeira desligadas.
    const t = await montar({ tipo: 'email', role: 'user', permissoes: { view: true, edit: true } })
    assert.ok(t.$('[data-acao="incluir"]'), '+ Incluir para quem edita')
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled)
    assert.ok(t.caixa(t.linhas()[0]).disabled)
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    assert.ok(t.linha(t.linhas()[0]).querySelector('[data-acao="editar"]'), 'edita pelo Código')
    await t.incluir('TESTE-C')
    assert.ok(t.linha('TESTE-C'), 'inclui como hoje')
    t.fechar()
  }
  {
    // Quem só vê: sem + Incluir (como o + Novo cadastro de antes) e sem abrir a edição.
    const t = await montar({ tipo: 'servidor', role: 'user', permissoes: { view: true } })
    assert.equal(t.$('[data-acao="incluir"]'), null)
    assert.equal(t.$('[data-acao="editar"]'), null)
    assert.equal(t.$('[data-acao="editar-id"]'), null)
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled)
    assert.ok(t.caixa(t.linhas()[0]).disabled)
    assert.equal(t.contador(), '115 contas · 0 selecionadas', 'o contador para todos')
    t.fechar()
  }
  {
    // Quem tem as três (os usuários de hoje com a permissão Cadastro): inclui e exclui.
    const t = await montar({ tipo: 'fone', role: 'user', permissoes: { view: true, edit: true, delete: true } })
    assert.ok(t.$('[data-acao="incluir"]'))
    assert.equal(t.caixa(t.linhas()[0]).disabled, false)
    t.fechar()
  }

  // ---------------------------------------------------------------- M-757 (12/12/2026): uma coluna por
  // plataforma do cadastro (Cadastros › Contas › Plataforma), na ordem e com o Nome dele; plataforma
  // incluída = coluna nova (a largura e a linha "Nenhum cadastro." acompanham)
  {
    const plat = requerer('~/composables/usePlataformas')
    const t = await montar({ tipo: 'fone' })
    const cab = () => [...t.el.querySelectorAll('thead th')].map(texto)
    const largura = () => t.$('table').style.minWidth
    assert.deepEqual(cab(), ['', 'Provedor', 'Código', 'ID', 'ML', 'Shopee', 'Amazon', 'AliExpress', 'Temu', 'TikTok', 'Shein', 'Magalu', 'Carrefour', 'Netshoes', 'Site'], 'as 11 de hoje, na ordem e com os nomes de hoje')
    assert.equal(largura(), `${32 + 96 + 200 + 120 + 11 * 110}px`)
    // A leitura do cadastro chega com a tela aberta: o TikTok renomeado e o Mercado Pago no fim.
    const lista = plat.PLATAFORMAS_RESERVA.map((p) => ({ ...p, nome: p.codigo === 'tiktok' ? 'TikTok Shop' : p.nome }))
    plat.aplicarPlataformas([...lista, { codigo: 'mercadopago', nome: 'Mercado Pago', ordem: 12, simbolo: '' }])
    await esperar()
    assert.deepEqual(cab().slice(4), ['ML', 'Shopee', 'Amazon', 'AliExpress', 'Temu', 'TikTok Shop', 'Shein', 'Magalu', 'Carrefour', 'Netshoes', 'Site', 'Mercado Pago'])
    assert.equal(t.el.querySelectorAll('col[data-coluna="plataforma"]').length, 12)
    assert.equal(largura(), `${32 + 96 + 200 + 120 + 12 * 110}px`, 'a tabela cresce uma coluna')
    // A conta da plataforma nova vinculada ao celular aparece na coluna dela.
    t.srv.estado.stores.push({ id: 'st-mp', company_id: 'co-falsa', marketplace: 'mercadopago', apelido_override: null, status: 'active' })
    t.srv.estado.links.push({ cadastro_id: 'f0', store_id: 'st-mp', alias: null })
    await t.clicar('[data-acao="atualizar"]')
    const tds = [...t.linha('11888000000').querySelectorAll('td')].map(texto)
    assert.equal(tds.length, 16)
    assert.equal(tds.at(-1), 'FALSA', 'na coluna Mercado Pago')
    assert.ok(tds.slice(4, -1).every((x) => x === ''), 'nas outras, nada')
    await t.buscar('nada-disso-existe')
    assert.equal(t.$('tbody td[colspan]').getAttribute('colspan'), '16', '"Nenhum cadastro." ocupa as 16')
    t.fechar()
    plat.aplicarPlataformas(plat.PLATAFORMAS_RESERVA)
  }

  console.log('cadastros-lojas-lote-m555: ok')
})().catch((e) => { console.error(e); process.exit(1) })
