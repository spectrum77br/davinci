// Run from apps/web: node tests/store-info-selecao-m568.cjs
// M-568 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Cadastros › Contas incluir e
// excluir "como Estoque › Produtos". A página de verdade (pages/store-info.vue) com o topo de
// Cadastros de verdade, a peça de seleção de verdade (composables/useSelecaoLote.ts e
// components/SelecaoLote*.vue) e um DUBLÊ do servidor (as contas na memória; as rotas de lote fazem
// em cada conta o que o servidor faz: a que não existe mais é recusada). Só dados FALSOS, nenhuma
// rede; os cliques de verdade rodam num DOM do jsdom. Os testes do pedido:
//  (a) sem a última coluna; a caixinha só nas contas (grupo não tem); Arquivar e lixeira desligados
//      sem marcadas;
//  (b) "N contas · 0 selecionadas"; Selecionar todos: "N selecionadas"; × limpa. Filtro só Amazon
//      (Layout): N e Selecionar todos só das visíveis; tirar o filtro limpa;
//  (c) + Incluir (branco, no lugar do + Nova conta) cria TESTE-A e TESTE-B; editar a célula de
//      TESTE-A grava;
//  (d) marcar as 2 e Arquivar: janela com os 2 nomes (Plataforma · Conta) e o aviso; Cancelar não
//      muda nada; confirmar: "2 arquivadas", saem da lista e estão em Arquivadas;
//  (e) em Arquivadas, marcar TESTE-A e voltar à lista: 0 selecionadas. Marcar as 2 e Desarquivar:
//      "2 desarquivadas";
//  (f) marcar as 2 e lixeira: lista os 2 nomes; Cancelar não muda nada;
//  (g) com as 2 marcadas, TESTE-B excluída "em outra aba" e Arquivar: TESTE-A arquiva; TESTE-B
//      recusada com o motivo e segue marcada; × limpa;
//  (h) em Arquivadas, Cartões: sem "Ativar conta" e "Excluir" (e, na lista, sem "Arquivar");
//      marcar TESTE-A no cartão: "1 selecionada"; em Tabela continua marcada;
//  (i) em Arquivadas, com TESTE-A marcada, Excluir: só ela sai; não sobra conta de teste.
// E o resto: a caixinha não edita nem abre nada; a busca, o Atualizar e a troca lista/Arquivadas
// limpam; trocar Cartões/Tabela não; quem não é administrador: caixinhas, Arquivar e lixeira
// desligados com "Só administrador", sem + Incluir; nenhum texto novo cita o sistema de hoje.
// O contrato da peça (revisão da M-550): sem detalhe por item, a tela nunca pede o "só conferir" (o
// dublê recusa como o servidor) e nada vai como confirmado; a recusa da rota inteira (sem permissão,
// erro de rede) é recusa de todas, que seguem marcadas e na lista; a janela aberta fecha se a
// seleção perde uma conta (a busca mudou) e nada vai ao servidor.
const assert = require('node:assert/strict')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const REL = 'pages/store-info.vue'
const FONTE = ler(REL)
const { descriptor, errors } = parse(FONTE, { filename: REL })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'store-m568' })
const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'store-m568', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])

// ═══════════════════════════════════════════════ os módulos (a peça de verdade)
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// O menu do Layout ▾ desenhado aberto, no lugar (popover-root, popover-content…).
const reka = new Proxy({}, { get: (_, nome) => ({ inheritAttrs: false, setup: (_p, { slots }) => () => Vue.h(nome.replace(/[A-Z]/g, (l, i) => (i ? '-' : '') + l.toLowerCase()), slots.default?.()) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome === '~/lib/menuCelula') return { vMenuCelula: {} }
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

// ═══════════════════════════════════════════════ dados falsos e o dublê do servidor
const conta = (id, platform, extra = {}) => ({
  id, platform, account_name: id, user_id: null, departments: ['celular'], has_password: false, has_pricing: true, has_integration: false,
  integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id: null,
  nf_impressao_id: null, nf_impressao_extra_ids: [], etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null,
  uf_restrictions: [], excecoes: [], commercial_team: 1, flex_tag: null, cpf_name: null, server: null, cnpj: null, email: null, phone: null,
  shipping_address: null, return_address: null, observation: null, bling_store_id: null, upseseller: null, archived_at: null, sort_order: 0, ...extra,
})
// 3 do Mercado Livre, 2 da Shopee e 2 da Amazon; 1 arquivada (Temu).
const BASE = () => [
  conta('ml-a', 'mercadolivre'), conta('ml-b', 'ml'), conta('ml-c', 'mercadolivre'),
  conta('sh-a', 'shopee'), conta('sh-b', 'shopee'),
  conta('am-a', 'amazon'), conta('am-b', 'amazon'),
  conta('velha', 'temu', { archived_at: '2026-11-01' }),
]
const NAO_ENCONTRADA = 'Conta não encontrada (já foi excluída?).'
const SEM_CONFERIR = 'Esta tela não tem a conferência por item.'
const FALHA = 'Não deu para concluir agora. Tente de novo.'
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })

function dubleApi({ admin }) {
  const banco = BASE()
  const calls = []
  // A próxima chamada de lote falha inteira: 'sem-permissao' (403 do servidor) ou 'rede' (sem resposta).
  const falhar = { proxima: null }
  let novas = 0
  const lote = (acao, ids) => {
    const chave = { 'arquivar-varios': 'arquivados', 'desarquivar-varios': 'desarquivados', 'excluir-varios': 'excluidos' }[acao]
    if (ids.length > 1000) return { [chave]: [], recusados: ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
    const feitos = [], recusados = []
    for (const id of ids) {
      const i = banco.findIndex((c) => c.id === id)
      if (i < 0) { recusados.push({ id, nome: id, motivo: NAO_ENCONTRADA }); continue }
      if (acao === 'arquivar-varios') banco[i].archived_at = '2026-12-07T00:00:00Z'
      else if (acao === 'desarquivar-varios') banco[i].archived_at = null
      else banco.splice(i, 1)
      feitos.push(id)
    }
    return { [chave]: feitos, recusados, notas: [] }
  }
  const api = async (url, options = {}) => {
    const metodo = options.method ?? 'GET'
    calls.push([metodo, url, options.body])
    const m = /^\/api\/pricing\/store-info\/(arquivar-varios|desarquivar-varios|excluir-varios)$/.exec(url)
    if (m) {
      if (!admin) throw erro(403, { code: 'admin_only' })
      const f = falhar.proxima
      falhar.proxima = null
      if (f === 'sem-permissao') throw erro(403, { code: 'admin_only' })
      if (f === 'rede') throw new TypeError('fetch failed')
      // Como o servidor (services/excluir_varios.responder_lote sem `conferir_um`): o "só conferir"
      // é recusado sem mexer em nada.
      if (options.body.so_conferir) throw erro(400, SEM_CONFERIR)
      return lote(m[1], options.body.ids)
    }
    if (metodo === 'POST' && url === '/api/pricing/store-info') {
      if (!admin) throw erro(403, { code: 'admin_only' })
      const nova = conta(`nova-${++novas}`, options.body.platform, { account_name: options.body.account_name ?? null })
      banco.push(nova)
      return structuredClone(nova)
    }
    if (metodo === 'PATCH') {
      const c = banco.find((x) => url.endsWith(`/${x.id}`))
      return structuredClone(Object.assign(c, options.body))
    }
    if (url.startsWith('/api/pricing/store-info')) {
      const arquivadas = url.includes('archived=true')
      return structuredClone(banco.filter((c) => !!c.archived_at === arquivadas))
    }
    if (url === '/api/produto-cadastros/listas') return { tags_envio: ['.sp'] }
    return []
  }
  return { api, banco, calls, falhar }
}

// ═══════════════════════════════════════════════ a página no jsdom
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}

async function montar({ admin = true } = {}) {
  const { api, banco, calls, falhar } = dubleApi({ admin })
  const armazenado = new Map()
  const localStorage = { getItem: (k) => (armazenado.has(k) ? armazenado.get(k) : null), setItem: (k, v) => { armazenado.set(k, String(v)) }, removeItem: (k) => { armazenado.delete(k) } }
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', status: 'active', permissions: { lojas_info: { view: true } } } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth,
    useApi: () => ({ api }),
    confirm: () => true, navigator: { clipboard: { writeText: async () => {} } }, localStorage,
  }
  const requireMock = (nome) => {
    if (nome === '~/composables/useOrdemColunas') return pecaDaOrdem({ onMounted: Vue.onMounted, localStorage })
    return requerer(nome)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, mod, mod.exports, ...Object.values(globals))
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
  const comp = { ...mod.exports.default, render: t.exports.render }

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  registrarTopo(app, { user: auth.user, rota: '/store-info' })
  app.component('Button', { inheritAttrs: false, setup: (_p, { slots, attrs }) => () => Vue.h('button', { type: 'button', onClick: attrs.onClick, disabled: attrs.disabled }, slots.default?.()) })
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
  // As contas da tabela (na ordem da tela) e as marcadas nela.
  const linhas = () => $$('tbody tr[id^="store-row-"]').map((tr) => tr.id.replace('store-row-', ''))
  const caixa = (id) => $(`#store-row-${id} input[data-selecionar]`)
  const caixaCartao = (id) => $(`[data-cartao="${id}"] input[data-selecionar]`)
  const marcadas = () => linhas().filter((id) => caixa(id).checked)
  const linhaDeNome = (nome) => $$('tbody tr[id^="store-row-"]').find((tr) => tr.textContent.includes(nome))
  const idDe = (nome) => linhaDeNome(nome)?.id.replace('store-row-', '')
  const lotes = () => calls.filter(([m, u]) => m === 'POST' && /-varios$/.test(u))
  const barra = () => $('[data-cadastros-barra]')
  return {
    el, $, $$, clicar, texto, janela, contador, linhas, caixa, caixaCartao, marcadas, linhaDeNome, idDe, lotes, barra, banco, calls, falhar,
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ─────────────── o código: sem a coluna dos botões nem as ações de uma conta só
  assert.doesNotMatch(FONTE, /archiveRow|unarchiveRow|archiveBusy|remove\(row\)|ArchiveRestore/, 'saíram as ações de uma conta')
  assert.doesNotMatch(FONTE, /'Ativar conta'|>\s*Nova conta\s*</, 'sem "Ativar conta" e sem "Nova conta"')
  assert.doesNotMatch(FONTE, /<!-- actions: arquivar\/ativar \+ delete -->/)
  const novo = FONTE.slice(FONTE.indexOf('// =========================================================== as marcadas (M-568)'), FONTE.indexOf('function toggleArchivedView'))
  assert.ok(novo.length > 200)
  assert.doesNotMatch(novo, /bling/i, 'os textos novos não citam o sistema de hoje')

  // ─────────────── (a), (b): a coluna, a barra, o contador, Selecionar todos, o filtro do Layout
  {
    const t = await montar()
    // A barra: busca | Layout | Atualizar | Arquivadas | + Incluir | Selecionar todos | Arquivar | lixeira | contador.
    const ordem = [...t.barra().querySelectorAll('[data-campo], [data-acao], [data-contador]')]
      .filter((n) => !n.closest('popover-content'))
      .map((n) => n.dataset.campo || n.dataset.acao || 'contador')
    assert.deepEqual(ordem, ['busca', 'layout', 'atualizar', 'arquivadas', 'incluir', 'selecionar-todos', 'extra-arquivar', 'excluir-selecionados', 'contador'])
    assert.equal(t.$('[data-acao="incluir"]').className, 'btn btn-sm h-7 py-0', '+ Incluir branco')
    assert.equal(t.texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(t.$('[data-acao="incluir"] [data-icone="Plus"]'), 'com o +')
    assert.equal(t.$('[data-acao="nova-conta"]'), null, 'saiu o Nova conta')
    assert.equal(t.texto(t.$('[data-acao="extra-arquivar"]')), 'Arquivar')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').getAttribute('aria-label'), 'Excluir selecionadas')

    // (a) A 1ª coluna é a da caixinha (cabeçalho vazio); sem a última (a dos botões).
    const ths = t.$$('thead th')
    assert.equal(ths[0].getAttribute('data-coluna'), 'selecao')
    assert.equal(t.texto(ths[0]), '')
    assert.equal(t.texto(ths[1]), 'Plataforma')
    // M-676: a coluna Exceções saiu (as regras ficam na janela da Restrição); a última é a Restrição.
    assert.equal(t.texto(ths.at(-1)), 'Restrição', 'a última é a Restrição (saiu a dos botões)')
    assert.equal(ths.length, 25, '24 colunas + a da caixinha (M-996: sem o Bling ID)')
    // A caixinha só nas contas: a linha de grupo não tem (e ocupa a tabela toda).
    const grupos = t.$$('tbody tr.bg-muted\\/60')
    assert.equal(grupos.length, 3)
    for (const g of grupos) {
      assert.equal(g.querySelector('input'), null, 'grupo sem caixinha')
      assert.equal(g.querySelector('td').getAttribute('colspan'), '25')
    }
    assert.deepEqual(t.linhas(), ['am-a', 'am-b', 'ml-a', 'ml-b', 'ml-c', 'sh-a', 'sh-b'])
    for (const id of t.linhas()) {
      const tr = t.$(`#store-row-${id}`)
      assert.equal(tr.querySelectorAll('td').length, 25, 'uma célula por coluna + a da caixinha')
      assert.equal(tr.querySelector('td').getAttribute('data-coluna'), 'selecao', 'a caixinha é a 1ª')
      assert.equal(tr.querySelectorAll('[data-icone="Archive"], [data-icone="ArchiveRestore"], [data-icone="Trash2"]').length, 0, 'sem botões na linha')
    }
    assert.equal(t.caixa('ml-a').getAttribute('aria-label'), 'Selecionar ML · ml-a', 'Plataforma · Conta')
    // Arquivar e lixeira desligados sem marcadas.
    assert.equal(t.$('[data-acao="extra-arquivar"]').disabled, true)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true)

    // (b) "7 contas · 0 selecionadas" (sem os grupos); Selecionar todos; × limpa.
    assert.equal(t.contador(), '7 contas · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '7 contas · 7 selecionadas')
    assert.deepEqual(t.marcadas(), t.linhas())
    assert.equal(t.$('[data-acao="extra-arquivar"]').disabled, false)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '7 contas · 0 selecionadas', '× limpa')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.lotes().length, 0, 'nada foi ao servidor')

    // Filtro só Amazon (Layout ▾ › Plataforma › Filtrar): N e Selecionar todos só das visíveis.
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-layout-filtrar="platform"]')
    const quadro = t.$('[data-quadro="platform"]')
    await t.clicar([...quadro.querySelectorAll('button')].find((b) => t.texto(b) === 'Limpar'))
    await t.clicar(quadro.querySelector('input[data-valor="Amazon"]'))
    assert.deepEqual(t.linhas(), ['am-a', 'am-b'])
    assert.equal(t.contador(), '2 contas · 0 selecionadas', 'o filtro limpou a seleção')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '2 contas · 2 selecionadas')
    // Tirar o filtro limpa.
    await t.clicar([...t.$('[data-quadro="platform"]').querySelectorAll('button')].find((b) => t.texto(b) === 'Marcar todas'))
    assert.equal(t.linhas().length, 7)
    assert.equal(t.contador(), '7 contas · 0 selecionadas', 'tirar o filtro limpou')

    // A busca limpa; o Atualizar limpa (e relê); trocar Cartões/Tabela não limpa.
    await t.clicar(t.caixa('sh-a'))
    assert.equal(t.contador(), '7 contas · 1 selecionada')
    const busca = t.$('input[data-campo="busca"]')
    busca.value = 'sh'
    busca.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(t.contador(), '2 contas · 0 selecionadas', 'a busca limpou')
    busca.value = ''
    busca.dispatchEvent(new window.Event('input'))
    await esperar()
    await t.clicar(t.caixa('sh-a'))
    const botaoModo = (nome) => t.$$('button[aria-pressed]').find((b) => t.texto(b) === nome)
    await t.clicar(botaoModo('Tabela'))
    await t.clicar(botaoModo('Cartões'))
    assert.equal(t.contador(), '7 contas · 1 selecionada', 'trocar de modo não limpa')
    const leituras = t.calls.filter(([m, u]) => m === 'GET' && u === '/api/pricing/store-info').length
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.calls.filter(([m, u]) => m === 'GET' && u === '/api/pricing/store-info').length, leituras + 1, 'o Atualizar releu')
    assert.equal(t.contador(), '7 contas · 0 selecionadas', 'o Atualizar limpou')

    // A caixinha não edita nem abre nada.
    await t.clicar(t.caixa('ml-a'))
    assert.equal(t.$('#store-row-ml-a input[type="text"]'), null, 'nenhuma célula em edição')
    assert.equal(t.janela(), null)
    assert.equal(t.calls.filter(([m]) => m === 'PATCH').length, 0)
    t.fechar()
  }

  // ─────────────── (c)…(i): as contas de teste, do começo ao fim
  {
    const t = await montar()
    // (c) + Incluir cria TESTE-A e TESTE-B (a mesma linha nova do Nova conta).
    for (const [nome, plataforma] of [['TESTE-A', 'shopee'], ['TESTE-B', 'amazon']]) {
      await t.clicar('[data-acao="incluir"]')
      assert.equal(t.$('[data-acao="incluir"]').disabled, true, 'desligado com a linha nova aberta, como o de antes')
      const nova = t.$('#new-store-account').closest('tr')
      assert.equal(nova.querySelector('td').getAttribute('data-coluna'), 'selecao', 'a linha nova sem caixinha')
      assert.equal(nova.querySelector('td').children.length, 0)
      assert.equal(nova.querySelectorAll('td').length, 5)
      assert.equal(nova.querySelector('[data-nova-conta-larga]').getAttribute('colspan'), '21', 'a larga ocupa o resto (25 − 4; M-996)')
      const sel = nova.querySelector('select')
      sel.value = plataforma
      sel.dispatchEvent(new window.Event('change'))
      const campo = t.$('#new-store-account')
      campo.value = nome
      campo.dispatchEvent(new window.Event('input'))
      await esperar()
      await t.clicar(nova.querySelector('[data-icone="Check"]').closest('button'))
      assert.equal(t.$('#new-store-account'), null, 'a linha nova fechou')
    }
    const posts = t.calls.filter(([m, u]) => m === 'POST' && u === '/api/pricing/store-info').map((c) => c[2])
    assert.deepEqual(posts, [{ platform: 'shopee', account_name: 'TESTE-A' }, { platform: 'amazon', account_name: 'TESTE-B' }])
    const A = t.idDe('TESTE-A'), B = t.idDe('TESTE-B')
    assert.ok(A && B)
    assert.equal(t.contador(), '9 contas · 0 selecionadas')
    // Editar a célula de TESTE-A grava (a edição na célula não muda).
    const span = [...t.$(`#store-row-${A}`).querySelectorAll('span')].find((s) => t.texto(s) === 'TESTE-A')
    await t.clicar(span)
    const ed = t.$(`#store-row-${A} input[type="text"]`)
    assert.ok(ed, 'a célula abriu para editar')
    ed.value = 'TESTE-A2'
    ed.dispatchEvent(new window.Event('input'))
    ed.dispatchEvent(new window.Event('blur'))
    await esperar()
    assert.deepEqual(t.calls.filter(([m]) => m === 'PATCH').map((c) => [c[1], c[2]]), [[`/api/pricing/store-info/${A}`, { account_name: 'TESTE-A2' }]])
    assert.equal(t.banco.find((c) => c.id === A).account_name, 'TESTE-A2')
    const NOME_A = 'Shopee · TESTE-A2', NOME_B = 'Amazon · TESTE-B'

    // (d) Marcar as 2 e Arquivar: a janela com os 2 nomes e o aviso; Cancelar não muda nada.
    await t.clicar(t.caixa(A))
    await t.clicar(t.caixa(B))
    assert.equal(t.contador(), '9 contas · 2 selecionadas')
    await t.clicar('[data-acao="extra-arquivar"]')
    const j = t.janela()
    assert.ok(j, 'abriu a janela')
    assert.equal(t.texto(j.querySelector('[data-texto="titulo"]')), 'Arquivar selecionadas')
    assert.equal(t.texto(j.querySelector('[data-texto="frase"]')), 'Arquivar as 2 contas marcadas? Elas saem de Contas, Vendas e Produtos, e o sync para de empurrar estoque/preço. Reversível em "Arquivadas".')
    assert.deepEqual([...j.querySelectorAll('[data-lista-selecao] li')].map(t.texto), [NOME_B, NOME_A], 'Plataforma · Conta, na ordem da tela')
    assert.equal(t.texto(j.querySelector('[data-acao="confirmar-selecao"]')), 'Arquivar')
    assert.equal(j.querySelector('[data-acao="confirmar-selecao"]').disabled, false, 'sem detalhe por item: liga logo')
    await t.clicar(j.querySelector('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.lotes().length, 0, 'Cancelar não muda nada')
    assert.equal(t.contador(), '9 contas · 2 selecionadas')
    // Confirmar: "2 arquivadas"; saem da lista e da seleção; estão em Arquivadas.
    await t.clicar('[data-acao="extra-arquivar"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.lotes().map((c) => [c[1], c[2]]), [['/api/pricing/store-info/arquivar-varios', { ids: [B, A], confirmados: [], vistos: {} }]], 'só as marcadas, numa chamada, nenhuma confirmada')
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '2 arquivadas.')
    assert.ok(!t.linhas().includes(A) && !t.linhas().includes(B), 'saíram da lista')
    assert.equal(t.contador(), '7 contas · 0 selecionadas')
    await t.clicar('[data-acao="arquivadas"]')
    assert.deepEqual(t.linhas().sort(), [A, B, 'velha'].sort(), 'estão em Arquivadas')

    // (h) Em Arquivadas, Cartões: sem "Ativar conta" e "Excluir"; caixinha no canto; marcar TESTE-A
    // no cartão: "1 selecionada"; em Tabela continua marcada.
    assert.equal(t.$('[data-acao="incluir"]'), null, 'sem + Incluir em Arquivadas (como o Nova conta)')
    assert.equal(t.texto(t.$('[data-acao="extra-desarquivar"]')), 'Desarquivar', 'Arquivar vira Desarquivar')
    assert.equal(t.$('[data-acao="extra-arquivar"]'), null)
    const modo = (nome) => t.$$('button[aria-pressed]').find((b) => t.texto(b) === nome)
    await t.clicar(modo('Cartões')) // o + Incluir tinha passado para Tabela
    const cartaoA = t.$(`[data-cartao="${A}"]`)
    assert.ok(cartaoA, 'os cartões')
    assert.match(cartaoA.className, /\brelative\b/)
    assert.match(cartaoA.querySelector('[data-caixa-selecao]').className, /absolute left-2 top-2/, 'caixinha no canto')
    const botoesCartao = [...cartaoA.querySelectorAll('button')].map(t.texto)
    assert.ok(botoesCartao.includes('Editar na tabela'), '"Editar na tabela" fica')
    for (const b of ['Ativar conta', 'Excluir', 'Arquivar']) assert.ok(!botoesCartao.includes(b), `sem "${b}" no cartão`)
    await t.clicar(t.caixaCartao(A))
    assert.equal(t.contador(), '3 contas · 1 selecionada')
    assert.equal(t.$(`#store-row-${A}`).querySelector('input[type="text"]'), null, 'o cartão não abriu nada')
    await t.clicar(modo('Tabela'))
    assert.equal(t.$(`[data-cartao="${A}"]`), null, 'no modo Tabela')
    assert.equal(t.caixa(A).checked, true, 'em Tabela continua marcada')
    assert.equal(t.contador(), '3 contas · 1 selecionada')
    await t.clicar(modo('Cartões'))

    // (e) Em Arquivadas, TESTE-A marcada e voltar à lista: 0 selecionadas.
    await t.clicar('[data-acao="arquivadas"]')
    assert.equal(t.contador(), '7 contas · 0 selecionadas', 'trocar lista/Arquivadas limpa')
    await t.clicar('[data-acao="arquivadas"]')
    assert.equal(t.contador(), '3 contas · 0 selecionadas')
    // Marcar as 2 e Desarquivar: "2 desarquivadas".
    await t.clicar(t.caixa(A))
    await t.clicar(t.caixa(B))
    await t.clicar('[data-acao="extra-desarquivar"]')
    assert.equal(t.texto(t.janela().querySelector('[data-texto="titulo"]')), 'Desarquivar selecionadas')
    assert.deepEqual([...t.janela().querySelectorAll('[data-lista-selecao] li')].map(t.texto), [NOME_B, NOME_A])
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.lotes().at(-1).slice(1, 2), ['/api/pricing/store-info/desarquivar-varios'])
    assert.deepEqual(t.lotes().at(-1)[2].ids, [B, A])
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '2 desarquivadas.')
    assert.deepEqual(t.linhas(), ['velha'])
    await t.clicar('[data-acao="arquivadas"]')
    assert.ok(t.linhas().includes(A) && t.linhas().includes(B), 'voltaram à lista')

    // (f) Marcar as 2 e lixeira: lista os 2 nomes; Cancelar não muda nada.
    await t.clicar(t.caixa(A))
    await t.clicar(t.caixa(B))
    const antes = t.lotes().length
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.texto(t.janela().querySelector('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(t.texto(t.janela().querySelector('[data-texto="frase"]')), 'Excluir as 2 contas marcadas?', 'o aviso de exclusão de hoje')
    assert.deepEqual([...t.janela().querySelectorAll('[data-lista-selecao] li')].map(t.texto), [NOME_B, NOME_A])
    assert.match(t.janela().querySelector('[data-acao="confirmar-selecao"]').className, /btn-destructive/)
    await t.clicar(t.janela().querySelector('[data-acao="cancelar-selecao"]'))
    assert.equal(t.lotes().length, antes, 'Cancelar não muda nada')
    assert.ok(t.banco.some((c) => c.id === A) && t.banco.some((c) => c.id === B))
    assert.equal(t.contador(), '9 contas · 2 selecionadas')

    // (g) TESTE-B excluída "em outra aba"; Arquivar: TESTE-A arquiva, TESTE-B recusada com o
    // motivo e segue marcada; × limpa.
    t.banco.splice(t.banco.findIndex((c) => c.id === B), 1)
    await t.clicar('[data-acao="extra-arquivar"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.lotes().at(-1)[2].ids, [B, A])
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '1 arquivada; 1 recusada:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(t.texto), [`${NOME_B}: ${NAO_ENCONTRADA}`])
    assert.ok(!t.linhas().includes(A), 'TESTE-A saiu')
    assert.ok(t.linhas().includes(B), 'TESTE-B fica na tela (sem reler, como antes)')
    assert.deepEqual(t.marcadas(), [B], 'a recusada segue marcada')
    assert.equal(t.contador(), '8 contas · 1 selecionada')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '8 contas · 0 selecionadas', '× limpa')
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)

    // (i) Em Arquivadas, TESTE-A marcada e Excluir: só ela sai; não sobra conta de teste.
    await t.clicar('[data-acao="arquivadas"]')
    assert.deepEqual(t.linhas().sort(), [A, 'velha'].sort())
    await t.clicar(t.caixa(A))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.texto(t.janela().querySelector('[data-texto="frase"]')), 'Excluir a conta marcada?')
    assert.deepEqual([...t.janela().querySelectorAll('[data-lista-selecao] li')].map(t.texto), [NOME_A])
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.lotes().at(-1).slice(1), ['/api/pricing/store-info/excluir-varios', { ids: [A], confirmados: [], vistos: {} }])
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '1 excluída.')
    assert.deepEqual(t.linhas(), ['velha'], 'só ela saiu')
    assert.ok(!t.banco.some((c) => /^TESTE-/.test(c.account_name || '')), 'não sobra conta de teste')
    assert.equal(t.calls.filter(([m]) => m === 'DELETE').length, 0, 'nenhum DELETE de uma conta: tudo pela rota das marcadas')
    assert.ok(t.lotes().every((c) => !c[2].so_conferir), 'sem detalhe por item: a tela nunca pede o "só conferir"')
    t.fechar()
  }

  // ─────────────── a rota recusa inteira (sem permissão, sem rede): todas recusadas, marcadas e na lista
  {
    const t = await montar()
    await t.clicar(t.caixa('sh-a'))
    await t.clicar(t.caixa('sh-b'))
    for (const [falha, motivo] of [['sem-permissao', 'Só administrador.'], ['rede', FALHA]]) {
      t.falhar.proxima = falha
      await t.clicar('[data-acao="extra-arquivar"]')
      await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
      assert.equal(t.janela(), null)
      assert.equal(t.texto(t.$('[data-texto="resultado"]')), '0 arquivadas; 2 recusadas:', falha)
      assert.deepEqual(t.$$('[data-lista-recusados] li').map(t.texto), [`Shopee · sh-a: ${motivo}`, `Shopee · sh-b: ${motivo}`], falha)
      assert.deepEqual(t.marcadas(), ['sh-a', 'sh-b'], `${falha}: seguem marcadas`)
      assert.ok(t.linhas().includes('sh-a') && t.linhas().includes('sh-b'), `${falha}: seguem na lista`)
      assert.ok(t.banco.every((c) => c.id === 'velha' || !c.archived_at), `${falha}: nada arquivou`)
    }
    // De novo, com a rota de pé: as 2 arquivam.
    await t.clicar('[data-acao="extra-arquivar"]')
    await t.clicar(t.janela().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(t.texto(t.$('[data-texto="resultado"]')), '2 arquivadas.')
    assert.equal(t.contador(), '5 contas · 0 selecionadas')

    // A janela aberta fecha se a seleção perde uma conta (a busca mudou): nada vai ao servidor.
    await t.clicar(t.caixa('am-a'))
    await t.clicar(t.caixa('am-b'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(t.janela())
    const antes = t.lotes().length
    const busca = t.$('input[data-campo="busca"]')
    busca.value = 'am-a'
    busca.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(t.janela(), null, 'a janela fechou')
    assert.equal(t.lotes().length, antes, 'nada foi ao servidor')
    assert.equal(t.contador(), '1 conta · 0 selecionadas')
    assert.ok(t.banco.some((c) => c.id === 'am-a') && t.banco.some((c) => c.id === 'am-b'))
    assert.ok(t.lotes().every((c) => !c[2].so_conferir))
    t.fechar()
  }

  // ─────────────── quem não é administrador
  {
    const t = await montar({ admin: false })
    assert.equal(t.$('[data-acao="incluir"]'), null, 'sem + Incluir (como o Nova conta)')
    assert.equal(t.contador(), '7 contas · 0 selecionadas')
    for (const s of ['[data-acao="selecionar-todos"]', '[data-acao="extra-arquivar"]', '[data-acao="excluir-selecionados"]']) {
      assert.equal(t.$(s).disabled, true, s)
    }
    assert.equal(t.$('[data-acao="extra-arquivar"]').title, 'Só administrador')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Só administrador')
    assert.equal(t.caixa('ml-a').disabled, true, 'caixinhas desligadas')
    assert.equal(t.caixa('ml-a').closest('[data-caixa-selecao]').title, 'Só administrador')
    await t.clicar(t.caixa('ml-a'))
    assert.equal(t.contador(), '7 contas · 0 selecionadas', 'não marca')
    assert.equal(t.lotes().length, 0)
    t.fechar()
  }

  console.log('store-info-selecao-m568: (a)–(i) com a página de verdade, a peça da M-550 e o dublê do servidor; ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
