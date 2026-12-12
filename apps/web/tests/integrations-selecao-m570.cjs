// Run from apps/web: node tests/integrations-selecao-m570.cjs
// M-570 (07/12/2026, pedido do dono; regra 18): Cadastros › Integrações inclui e exclui como Estoque ›
// Produtos, com a peça comum da M-550. A página DE VERDADE (pages/integrations.vue, o setup e o
// template compilados) montada num DOM do jsdom, com o topo de Cadastros, a barra, a caixinha e o
// resultado da peça de verdade; o servidor é de mentira (só contas FALSAS, nenhuma rede): a lista,
// o testar, o Autorizar (devolve um endereço da própria página), o Modo férias e a POST
// /api/integrations/excluir-varios (cada id pela exclusão de hoje; sem integracoes/delete, 403).
// Os casos do pedido (o que dá para cobrir sem a produção):
//  (a) 46 cartões com caixinha, sem lápis nem lixeira; "46 integrações · 0 selecionadas"; lixeira
//      desligada; a barra: filtro | Atualizar | + Incluir (branco) | Selecionar todos | lixeira |
//      contador;
//  (b) + Incluir abre a janela de "Nova (manual)" (sem integração em edição); cria TESTE-PADRAO-1
//      (Mercado Livre) e -2 (Shopee): 48;
//  (c) clicar no cartão (ou no nome) abre a edição; fechar sem salvar não grava nada;
//  (d) filtro "TESTE-PADRAO": "2 integrações"; Selecionar todos marca as 2; limpar o filtro:
//      "48 integrações · 0 selecionadas";
//  (e) marcar as 2; lixeira: a janela só com elas ("ML · TESTE-PADRAO-1") e o aviso das
//      credenciais, Excluir ligado; Cancelar não apaga;
//  (f) no TESTE-PADRAO-1, testar, Autorizar e Modo férias não marcam nem editam; o Autorizar abre
//      o endereço da plataforma; o Modo férias pede a confirmação (Cancelar: nada grava);
//  (g) sem integracoes/delete: lixeira e caixinhas desligadas com a dica, e o servidor recusa (a
//      permissão tirada com a tela aberta: as 2 voltam recusadas e marcadas); sem integracoes/edit:
//      + Incluir desligado com a dica e o cartão não abre;
//  (h) Excluir as 2: "2 excluídas", 46; a exclusão de uma (DELETE) nunca é chamada;
//  (i) Selecionar todos: "46 integrações · 46 selecionadas"; "×": "0 selecionadas";
//  (j) Automações igual (a aba troca e limpa a seleção).
// E mais: a recusada segue marcada com o motivo; o Atualizar limpa; 1.001 marcadas: a janela avisa
// e não liga.
// M-778 (11/12/2026): o nome da plataforma (grupo, cartão, Excluir, busca) e a ordem dos grupos vêm
// do cadastro de Plataforma (composables/usePlataformas.ts, a base M-756: aqui um dublê reativo com
// as 11 de hoje): "MERCADO LIVRE" virou "ML", "TIKTOK SHOP" virou "TIKTOK", Temu antes de TikTok,
// o Bling (ERP) depois das do cadastro e, por último, os códigos fora do cadastro em A–Z com o texto
// de hoje. Renomear no cadastro muda na hora; plataforma nova entra no lugar dela.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'localStorage']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
// O Modo férias pergunta com o confirm() do navegador: aqui, a pessoa sempre clica em Cancelar.
const perguntas = []
globalThis.confirm = window.confirm = (msg) => { perguntas.push(String(msg)); return false }
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- os módulos e componentes
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// M-778: o dublê do cadastro de Plataforma (o contrato da M-756: lista/nome/ordem; fora do cadastro,
// nome() devolve o 2º argumento ou o código cru e ordem() 9999).
const ONZE = [['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site']]
const cadastro = Vue.ref([])
const usarCadastro = (pares) => { cadastro.value = pares.map(([codigo, nome], k) => ({ codigo, nome, ordem: k + 1, simbolo: '' })) }
usarCadastro(ONZE)
const dubleDoCadastro = {
  usePlataformas: () => ({
    lista: () => cadastro.value,
    nome: (c, padrao) => cadastro.value.find((p) => p.codigo === c)?.nome ?? (padrao ?? c),
    ordem: (c) => cadastro.value.find((p) => p.codigo === c)?.ordem ?? 9999,
  }),
}
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/composables/usePlataformas') return dubleDoCadastro
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) throw new Error(`import inesperado: ${nome}`)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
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
}
const vazio = (nome) => ({ name: nome, setup: () => () => Vue.h('span', { 'data-stub': nome }) })
// O Button da tela (components/ui/button): um <button> com os atributos e o clique.
const Botao = {
  inheritAttrs: false,
  props: ['size', 'variant'],
  setup: (_, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs }, slots.default?.()),
}
// A janela de "Nova (manual)" / edição (components/IntegrationFormModal.vue tem teste próprio): aqui
// só o que a página manda (aberta, qual integração edita) e o "criar" da conta falsa.
let criarNaJanela = async () => {}
const Janela = {
  props: ['open', 'editing', 'stores', 'companies'],
  emits: ['update:open', 'created', 'updated'],
  setup: (p, { emit }) => () => (p.open
    ? Vue.h('div', { 'data-janela-integracao': '', 'data-editando': p.editing ? p.editing.name : '' }, [
      Vue.h('button', { type: 'button', 'data-janela-fechar': '', onClick: () => emit('update:open', false) }, 'fechar'),
      Vue.h('button', {
        type: 'button',
        'data-janela-criar': '',
        onClick: async () => { await criarNaJanela(); emit('created'); emit('update:open', false) },
      }, 'criar'),
    ])
    : null),
}

// A página: o setup (com os globais do Nuxt passados à mão) e o template, compilados.
const arqPagina = path.join(__dirname, '../pages/integrations.vue')
const fontePagina = fs.readFileSync(arqPagina, 'utf8')
const pagina = (() => {
  const { descriptor, errors } = parse(fontePagina, { filename: arqPagina })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id: 'integrations-m570' })
  const tp = compileTemplate({
    source: descriptor.template.content,
    filename: arqPagina,
    id: 'integrations-m570',
    compilerOptions: { isTS: true, bindingMetadata: sc.bindings },
  })
  assert.deepEqual(tp.errors, [])
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  return { codigo: transpile(sc.content), render: tmod.exports.render }
})()

// ---------------------------------------------------------------- o servidor de mentira
const MOTIVO_LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const MOTIVO_FALHA = 'Não deu para concluir agora. Tente de novo.'
const AVISO = 'Estas são as credenciais de acesso às plataformas. Depois de excluir, a conta deixa de se comunicar com a plataforma até ser incluída e autorizada de novo.'
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { statusCode: status, data: { detail } })
// 46 contas falsas em 8 seções (como hoje na produção).
const POR_PLATAFORMA = { ml: 10, shopee: 10, amazon: 5, tiktok: 5, temu: 4, magalu: 4, carrefour: 4, bling: 4 }
function contas(extras = 0) {
  const lista = []
  let n = 0
  for (const [platform, q] of Object.entries(POR_PLATAFORMA)) {
    for (let k = 1; k <= q; k++) lista.push(conta(`f${++n}`, platform, `Conta Falsa ${String(k).padStart(2, '0')}`))
  }
  for (let k = 0; k < extras; k++) lista.push(conta(`x${k}`, 'shopee', `Extra Falsa ${String(k).padStart(4, '0')}`))
  return lista
}
function conta(id, platform, name) {
  return {
    id, user_id: 'u1', store_id: null, company_id: null, platform, name, status: 'active',
    token_expires_at: null, last_test_at: null, last_test_ok: null, last_error: null, vacation_mode: false,
    carrefour_stock_write_enabled: true, carrefour_price_write_enabled: false, temu_stock_write_enabled: true,
    temu_loja: null, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
  }
}

function servidor({ extras = 0, apagar = true } = {}) {
  const estado = { lista: contas(extras), calls: [], podeApagar: apagar, falhar: new Set(), novo: 0 }
  // M-778: o servidor diz o Nome do cadastro (o Bling, fixo).
  const rotulo = (c) => (c === 'bling' ? 'Bling (ERP)' : dubleDoCadastro.usePlataformas().nome(c))
  function excluirVarios(body) {
    const ids = body.ids.map(String)
    if (ids.length > 1000) {
      const recusados = ids.map((id) => ({ id, nome: id, motivo: MOTIVO_LIMITE }))
      return body.so_conferir ? { detalhes: {}, recusados } : { excluidos: [], recusados, notas: [] }
    }
    const detalhes = {}
    const recusados = []
    const excluidos = []
    for (const id of ids) {
      const i = estado.lista.find((x) => x.id === id)
      if (!i) recusados.push({ id, nome: id, motivo: 'Integração não encontrada.' })
      else if (body.so_conferir) detalhes[id] = ''
      else if (estado.falhar.has(id)) recusados.push({ id, nome: `${rotulo(i.platform)} · ${i.name}`, motivo: MOTIVO_FALHA })
      else excluidos.push(id)
    }
    if (body.so_conferir) return { detalhes, recusados }
    estado.lista = estado.lista.filter((i) => !excluidos.includes(i.id))
    return { excluidos, recusados, notas: [] }
  }
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    estado.calls.push({ url, metodo, body: opts.body ? JSON.parse(JSON.stringify(opts.body)) : undefined })
    if (metodo === 'GET' && url === '/api/integrations') return structuredClone(estado.lista)
    if (metodo === 'GET' && (url === '/api/companies' || url === '/api/stores')) return []
    if (metodo === 'GET' && /^\/api\/integrations\/[\w-]+\/carrefour-writes$/.test(url)) {
      return { linked: 0, pending: 0, review: 0, confirmed: 0, blocked: false, last_error: null }
    }
    if (metodo === 'POST' && url === '/api/integrations/excluir-varios') {
      if (!estado.podeApagar) throw recusa(403, { code: 'forbidden', resource: 'integracoes', action: 'delete' })
      return excluirVarios(opts.body)
    }
    if (metodo === 'POST' && url === '/api/integrations') {
      const i = conta(`n${++estado.novo}`, opts.body.platform, opts.body.name)
      estado.lista.push(i)
      return structuredClone(i)
    }
    if (metodo === 'POST' && /^\/api\/integrations\/[\w-]+\/test$/.test(url)) return { ok: true, detail: null }
    if (metodo === 'GET' && /^\/api\/integrations\/(ml|shopee|tiktok|magalu)\/start\?/.test(url)) {
      return { url: 'http://localhost/#autorizar-na-plataforma', state: 'falso' }
    }
    throw recusa(404, { code: 'not_found' })
  }
  return { estado, api }
}

const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()

async function montar({ perms = { edit: true, delete: true }, admin = false, ...opcoes } = {}) {
  window.location.hash = ''
  perguntas.length = 0
  const srv = servidor({ apagar: perms.delete, ...opcoes })
  const g = {
    definePageMeta: () => {},
    useApi: () => ({ api: srv.api }),
    useCan: (recurso, acao) => Vue.computed(() => recurso === 'integracoes' && (acao === 'view' || perms[acao] === true)),
    useIsAdmin: () => Vue.computed(() => admin),
    useRoute: () => ({ query: {} }),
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
  for (const n of ['RouteTabs', 'AutomacoesPanel']) app.component(n, vazio(n))
  app.component('Button', Botao)
  app.component('IntegrationFormModal', Janela)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const cartoes = () => [...el.querySelectorAll('[data-integracao]')]
  const cartao = (nome) => cartoes().find((c) => texto(c.querySelector('.font-medium')) === nome)
  const caixa = (nome) => cartao(nome)?.querySelector('input[data-selecionar]')
  const marcadas = () => cartoes().filter((c) => c.querySelector('input[data-selecionar]')?.checked).map((c) => texto(c.querySelector('.font-medium')))
  const contador = () => texto($('[data-contador]')?.firstChild)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const listaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') ?? [])].map(texto)
  const edicao = () => $('[data-janela-integracao]')
  const resultado = () => $('[data-aviso="resultado-selecao"]')
  const recusadas = () => [...(resultado()?.querySelectorAll('[data-lista-recusados] li') ?? [])].map(texto)
  const lotes = (so = null) => srv.estado.calls.filter((c) => c.url === '/api/integrations/excluir-varios' && (so === null || !!c.body.so_conferir === so))
  const leituras = () => srv.estado.calls.filter((c) => c.metodo === 'GET' && c.url === '/api/integrations').length
  const gravacoes = () => srv.estado.calls.filter((c) => c.metodo !== 'GET' && !c.url.endsWith('/test'))
  const filtrar = async (t) => {
    const campo = $('input[aria-label="Filtrar integrações"]')
    campo.value = t
    campo.dispatchEvent(new Event('input', { bubbles: true }))
    await esperar()
  }
  const idPor = (nome) => srv.estado.lista.find((i) => i.name === nome)?.id
  const grupos = () => [...el.querySelectorAll('h2')].map((h) => texto(h).replace(/ \d+ contas?$/, ''))
  return {
    grupos, el, $, clicar, cartoes, cartao, caixa, marcadas, contador, janela, naJanela, listaJanela, edicao, resultado, recusadas, lotes, leituras, gravacoes, filtrar, idPor, srv,
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}

// Cria uma integração pela janela do "+ Incluir" (a janela de verdade tem teste próprio).
async function criar(t, platform, name) {
  criarNaJanela = () => t.srv.api('/api/integrations', { method: 'POST', body: { store_id: null, platform, name, credentials: {} } })
  await t.clicar('[data-acao="incluir"]')
  assert.equal(t.edicao()?.dataset.editando, '', 'a janela de "Nova (manual)": nenhuma em edição')
  await t.clicar('[data-janela-criar]')
  assert.equal(t.edicao(), null)
}

;(async () => {
  // ---------------------------------------------------------------- o código: a peça, não outra
  assert.match(fontePagina, /from '~\/composables\/useSelecaoLote'/, 'usa a peça da M-550')
  assert.match(fontePagina, /url: '\/api\/integrations\/excluir-varios'/, 'a rota de lote das integrações')
  assert.match(fontePagina, /pode: canDelete,\s*dica: 'Sem permissão para excluir integrações',/)
  assert.match(fontePagina, /singular: 'integração',\s*plural: 'integrações',\s*genero: 'a',/)
  assert.match(fontePagina, /limparAo: \[filter, tab\]/, 'o filtro e a aba limpam')
  assert.doesNotMatch(fontePagina, /SquarePen|Trash2|deleteIntegration|method: 'DELETE'|extras:|guardarEntrePaginas|detalhe:/, 'sem lápis, lixeira por cartão, extras nem detalhe')
  assert.doesNotMatch(fontePagina, /> Nova \(manual\)/, 'o "Nova (manual)" sai da barra')
  // Os textos novos não citam o Bling (a seção "Bling (ERP)" fica).
  const novos = fontePagina.slice(fontePagina.indexOf('M-570 (07/12/2026'))
  assert.doesNotMatch(AVISO + 'Sem permissão para incluir integraçõesSem permissão para excluir integrações', /bling/i)
  assert.ok(novos.includes(AVISO), 'o aviso das credenciais')
  assert.match(fontePagina, /bling: 'Bling \(ERP\)'/, 'a seção do Bling fica')

  // ---------------------------------------------------------------- (a) 46 cartões
  {
    const t = await montar()
    assert.equal(t.cartoes().length, 46)
    for (const c of t.cartoes()) {
      const cx = c.querySelector('[data-caixa-selecao]')
      assert.ok(cx && cx.className.includes('absolute left-2 top-2'), 'caixinha no canto de cima à esquerda')
      assert.ok(c.className.includes('relative'))
      // Fora do espaço entre as linhas do cartão: a 1ª linha continua sendo a 1ª (sem margem nova).
      assert.equal(c.firstElementChild, cx.parentElement, 'a caixinha dentro da 1ª linha do cartão')
      assert.ok(c.firstElementChild.className.includes('pl-5'), 'a 1ª linha abre espaço para a caixinha')
      const input = cx.querySelector('input')
      assert.ok(!input.disabled && !input.checked)
      assert.equal(c.querySelector('[aria-label^="Editar integração"], [aria-label^="Excluir integração"], [data-icone="SquarePen"], [data-icone="Trash2"]'), null, 'sem lápis nem lixeira')
    }
    assert.equal(t.caixa('Conta Falsa 01').getAttribute('aria-label'), 'Selecionar ML · Conta Falsa 01')
    assert.equal(t.contador(), '46 integrações · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled, 'lixeira desligada')
    assert.equal(t.$('[data-selecao] [data-acao^="extra-"]'), null, 'sem extras')
    // M-778: as seções na ordem do cadastro (Temu antes de TikTok), com o Nome do cadastro; o Bling no fim.
    assert.deepEqual(t.grupos(), ['ML', 'SHOPEE', 'AMAZON', 'TEMU', 'TIKTOK', 'MAGALU', 'CARREFOUR', 'BLING (ERP)'])
    // A barra: filtro | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | contador.
    const barra = t.$('[data-cadastros-barra]')
    const nos = [...barra.querySelectorAll('input[aria-label="Filtrar integrações"], [data-acao], [data-contador]')]
    const posicao = (s) => nos.findIndex((n) => n.matches(s))
    const ordem = ['input[aria-label="Filtrar integrações"]', '[data-acao="atualizar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]'].map(posicao)
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), `ordem da barra: ${ordem}`)
    const incluir = t.$('[data-acao="incluir"]')
    assert.deepEqual([texto(incluir), incluir.className, incluir.disabled, incluir.title], ['Incluir', 'btn btn-sm h-7 py-0', false, ''], '+ Incluir branco')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'))
    assert.ok(!/Nova \(manual\)/.test(texto(barra)), 'sem o "Nova (manual)"')
    // Marcar 1: "1 selecionada" e o ×; o × limpa. A caixinha só marca: não abre a edição.
    await t.clicar(t.caixa('Conta Falsa 03'))
    assert.deepEqual([t.marcadas(), t.contador(), t.edicao()], [['Conta Falsa 03'], '46 integrações · 1 selecionada', null])
    assert.ok(!t.$('[data-acao="excluir-selecionados"]').disabled)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.deepEqual([t.marcadas(), t.contador()], [[], '46 integrações · 0 selecionadas'])
    assert.deepEqual(t.gravacoes(), [], 'marcar não grava nada')
    t.fechar()
  }

  // ---------------------------------------------------------------- (b)–(j) o roteiro do pedido
  {
    const t = await montar()
    // (b) + Incluir abre a janela de "Nova (manual)"; TESTE-PADRAO-1 (ML) e -2 (Shopee): 48.
    await criar(t, 'ml', 'TESTE-PADRAO-1')
    await criar(t, 'shopee', 'TESTE-PADRAO-2')
    assert.equal(t.contador(), '48 integrações · 0 selecionadas')
    const [t1, t2] = ['TESTE-PADRAO-1', 'TESTE-PADRAO-2'].map(t.idPor)

    // (c) clicar no cartão (no nome e no corpo) abre a edição; fechar sem salvar não grava.
    await t.clicar(t.cartao('TESTE-PADRAO-1').querySelector('.font-medium'))
    assert.equal(t.edicao()?.dataset.editando, 'TESTE-PADRAO-1', 'o nome abre a edição')
    await t.clicar('[data-janela-fechar]')
    assert.equal(t.edicao(), null)
    await t.clicar(t.cartao('TESTE-PADRAO-1'))
    assert.equal(t.edicao()?.dataset.editando, 'TESTE-PADRAO-1', 'o cartão abre a edição')
    await t.clicar('[data-janela-fechar]')
    assert.deepEqual([t.marcadas(), t.gravacoes().filter((c) => c.metodo === 'PATCH')], [[], []], 'editar não marca nem grava')
    assert.ok(t.cartao('TESTE-PADRAO-1').className.includes('cursor-pointer'))

    // (d) filtro "TESTE-PADRAO": 2; Selecionar todos marca as 2; limpar o filtro: 48, nenhuma.
    await t.filtrar('TESTE-PADRAO')
    assert.equal(t.cartoes().length, 2)
    assert.equal(t.contador(), '2 integrações · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual([t.marcadas(), t.contador()], [['TESTE-PADRAO-1', 'TESTE-PADRAO-2'], '2 integrações · 2 selecionadas'])
    await t.filtrar('')
    assert.deepEqual([t.marcadas(), t.contador()], [[], '48 integrações · 0 selecionadas'], 'limpar o filtro limpa')

    // (f) no TESTE-PADRAO-1: testar, Autorizar e Modo férias não marcam nem editam.
    const c1 = () => t.cartao('TESTE-PADRAO-1')
    const botao = (rotulo) => [...c1().querySelectorAll('.integration-actions button')].find((b) => texto(b).startsWith(rotulo))
    await t.clicar(botao('testar'))
    assert.ok(t.srv.estado.calls.some((c) => c.metodo === 'POST' && c.url === `/api/integrations/${t1}/test`), 'testar chamou o teste')
    assert.deepEqual([t.marcadas(), t.edicao()], [[], null], 'testar não marca nem edita')
    await t.clicar(botao('Autorizar no Mercado Livre'))
    assert.ok(t.srv.estado.calls.some((c) => c.url.startsWith(`/api/integrations/ml/start?integrationId=${t1}&`)))
    assert.equal(window.location.hash, '#autorizar-na-plataforma', 'o Autorizar abre o endereço da plataforma')
    assert.deepEqual([t.marcadas(), t.edicao()], [[], null], 'Autorizar não marca nem edita')
    await t.clicar(botao('Modo férias'))
    assert.equal(perguntas.length, 1, 'o Modo férias pergunta antes')
    assert.match(perguntas[0], /^Ativar modo férias em "TESTE-PADRAO-1"\?/)
    assert.deepEqual([t.marcadas(), t.edicao()], [[], null], 'Modo férias não marca nem edita')
    assert.deepEqual(t.gravacoes().filter((c) => c.metodo === 'PATCH'), [], 'Cancelar na confirmação: nada grava')
    assert.equal(c1().querySelector('.integration-actions').closest('[data-integracao]').dataset.integracao, t1)

    // (e) marcar as 2; a lixeira abre a janela só com elas e o aviso; Excluir ligado; Cancelar não apaga.
    await t.clicar(t.caixa('TESTE-PADRAO-1'))
    await t.clicar(t.caixa('TESTE-PADRAO-2'))
    assert.equal(t.contador(), '48 integrações · 2 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir as 2 integrações marcadas?')
    assert.deepEqual(t.listaJanela(), ['ML · TESTE-PADRAO-1', 'Shopee · TESTE-PADRAO-2'])
    assert.equal(texto(t.naJanela('[data-aviso="credenciais"]')), AVISO, 'o aviso em destaque')
    assert.ok(t.naJanela('[data-aviso="credenciais"]').className.includes('text-destructive'))
    const excluir = t.naJanela('[data-acao="confirmar-selecao"]')
    assert.deepEqual([texto(excluir), excluir.disabled], ['Excluir', false], 'sem detalhe por item: Excluir ligado')
    assert.deepEqual(t.lotes(), [], 'abrir a janela não chama o servidor')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.deepEqual([t.lotes().length, t.cartoes().length, t.marcadas()], [0, 48, ['TESTE-PADRAO-1', 'TESTE-PADRAO-2']])

    // A recusada segue marcada com o motivo (o 1 cai no servidor; o 2 sai): e volta tudo como antes.
    t.srv.estado.falhar.add(t1)
    await t.clicar('[data-acao="excluir-selecionados"]')
    const antes = t.leituras()
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída; 1 recusada:')
    assert.deepEqual(t.recusadas(), [`ML · TESTE-PADRAO-1: ${MOTIVO_FALHA}`])
    assert.equal(t.leituras(), antes + 1, 'relê depois')
    assert.deepEqual([t.marcadas(), t.contador()], [['TESTE-PADRAO-1'], '47 integrações · 1 selecionada'], 'a recusada segue marcada')

    // (h) Excluir: "1 excluída" (com a 2 que já saiu, as 2 de teste), contador 46.
    t.srv.estado.falhar.clear()
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), ['ML · TESTE-PADRAO-1'])
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    assert.deepEqual(t.lotes().map((c) => c.body), [
      { ids: [t1, t2], confirmados: [], vistos: {} },
      { ids: [t1], confirmados: [], vistos: {} },
    ], 'só o Excluir chama a rota, só com as marcadas; nenhuma confirmação extra')
    assert.deepEqual([t.marcadas(), t.contador()], [[], '46 integrações · 0 selecionadas'])
    assert.equal(t.srv.estado.calls.filter((c) => c.metodo === 'DELETE').length, 0, 'a exclusão de uma nunca é chamada')
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.resultado(), null)

    // (i) Selecionar todos: 46 de 46; "×" logo depois: 0. Nada sai.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '46 integrações · 46 selecionadas')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '46 integrações · 0 selecionadas')

    // O Atualizar limpa (e relê).
    await t.clicar(t.caixa('Conta Falsa 02'))
    const lidas = t.leituras()
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual([t.marcadas(), t.leituras()], [[], lidas + 1], 'o Atualizar limpa')

    // (j) Automações igual: a aba troca (o painel de sempre, sem a barra) e limpa a seleção.
    await t.clicar(t.caixa('Conta Falsa 02'))
    const abas = [...t.el.querySelectorAll('.aba-padrao')]
    await t.clicar(abas.find((b) => texto(b) === 'Automações'))
    assert.ok(t.$('[data-stub="AutomacoesPanel"]'))
    assert.equal(t.$('[data-cadastros-barra]'), null)
    assert.equal(t.cartoes().length, 0)
    await t.clicar(abas.find((b) => texto(b) === 'Integrações'))
    assert.deepEqual([t.marcadas(), t.contador()], [[], '46 integrações · 0 selecionadas'], 'trocar de aba limpa')
    assert.equal(t.lotes().length, 2, 'nada mais excluído')
    t.fechar()
  }

  // ---------------------------------------------------------------- (g) sem integracoes/delete
  {
    const t = await montar({ perms: { edit: true, delete: false } })
    assert.equal(t.contador(), '46 integrações · 0 selecionadas')
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    assert.deepEqual([lixeira.disabled, lixeira.title], [true, 'Sem permissão para excluir integrações'])
    for (const c of t.cartoes()) {
      const cx = c.querySelector('input[data-selecionar]')
      assert.ok(cx.disabled)
      assert.equal(cx.closest('[data-caixa-selecao]').title, 'Sem permissão para excluir integrações')
    }
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    await t.clicar(t.caixa('Conta Falsa 01'))
    assert.deepEqual(t.marcadas(), [])
    // Editar continua (tem integracoes/edit).
    await t.clicar(t.cartao('Conta Falsa 01'))
    assert.equal(t.edicao()?.dataset.editando, 'Conta Falsa 01')
    assert.deepEqual(t.lotes(), [])
    t.fechar()
  }
  {
    // A permissão tirada com a tela aberta: o servidor recusa as 2, que seguem marcadas.
    const t = await montar()
    await t.clicar(t.caixa('Conta Falsa 01'))
    await t.clicar(t.caixa('Conta Falsa 02'))
    t.srv.estado.podeApagar = false
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual(t.recusadas(), ['ML · Conta Falsa 01: Sem permissão.', 'ML · Conta Falsa 02: Sem permissão.'])
    assert.deepEqual([t.marcadas(), t.cartoes().length], [['Conta Falsa 01', 'Conta Falsa 02'], 46])
    assert.equal(t.$('.text-red-500'), null, 'nada vai para o aviso de erro da tela')
    t.fechar()
  }
  {
    // Sem integracoes/edit: + Incluir desligado com a dica e o cartão não abre (excluir segue).
    const t = await montar({ perms: { edit: false, delete: true } })
    const incluir = t.$('[data-acao="incluir"]')
    assert.deepEqual([incluir.disabled, incluir.title], [true, 'Sem permissão para incluir integrações'])
    await t.clicar(incluir)
    assert.equal(t.edicao(), null)
    await t.clicar(t.cartao('Conta Falsa 01'))
    await t.clicar(t.cartao('Conta Falsa 01').querySelector('.font-medium'))
    assert.equal(t.edicao(), null, 'sem integracoes/edit o cartão não abre nada')
    assert.ok(!t.cartao('Conta Falsa 01').className.includes('cursor-pointer'))
    // Como hoje: sem a permissão de editar, o Autorizar e o Modo férias não aparecem; o testar fica.
    const rotulos = [...t.cartao('Conta Falsa 01').querySelectorAll('.integration-actions button')].map(texto)
    assert.deepEqual(rotulos, ['testar'])
    await t.clicar(t.caixa('Conta Falsa 01'))
    assert.deepEqual([t.marcadas(), t.contador()], [['Conta Falsa 01'], '46 integrações · 1 selecionada'], 'marcar só precisa de excluir')
    t.fechar()
  }

  // ---------------------------------------------------------------- M-778: o cadastro de Plataforma
  {
    assert.doesNotMatch(fontePagina, /PLATFORM_ORDER/, 'saiu a ordem fixa')
    assert.match(fontePagina, /import \{ usePlataformas \} from '~\/composables\/usePlataformas'/)
    const t = await montar()
    const plataformaDoCartao = (nome) => texto(t.cartao(nome).querySelector('.font-mono'))
    // O nome no cartão é o do cadastro (a caixa alta é só do CSS); o Bling, o de hoje.
    assert.deepEqual(
      ['Conta Falsa 01', 'Conta Falsa 10'].map((n) => t.cartoes().filter((c) => texto(c.querySelector('.font-medium')) === n).map((c) => texto(c.querySelector('.font-mono')))),
      [['ML', 'Shopee', 'Amazon', 'Temu', 'TikTok', 'Magalu', 'Carrefour', 'Bling (ERP)'], ['ML', 'Shopee']],
    )
    // Só os grupos com integração: AliExpress, Shein, Netshoes e Site não aparecem.
    assert.equal(t.grupos().length, 8)
    // A busca procura o Nome do cadastro e o código: "ML" acha as do Mercado Livre (10).
    await t.filtrar('ML')
    assert.deepEqual([t.grupos(), t.cartoes().length], [['ML'], 10])
    await t.filtrar('tiktok')
    assert.deepEqual([t.grupos(), t.cartoes().length], [['TIKTOK'], 5])
    await t.filtrar('erp')
    assert.deepEqual(t.grupos(), ['BLING (ERP)'], 'o Bling pelo nome de hoje')
    await t.filtrar('TikTok Shop')
    assert.deepEqual(t.grupos(), [], 'o nome antigo saiu da tela e da busca')
    await t.filtrar('')

    // Renomear o ml para "Mercado Livre" no cadastro: grupo, cartão e Excluir mudam na hora.
    usarCadastro(ONZE.map(([c, n]) => [c, c === 'ml' ? 'Mercado Livre' : n]))
    await esperar()
    assert.deepEqual(t.grupos().slice(0, 2), ['MERCADO LIVRE', 'SHOPEE'])
    assert.equal(plataformaDoCartao('Conta Falsa 01'), 'Mercado Livre')
    assert.equal(t.caixa('Conta Falsa 01').getAttribute('aria-label'), 'Selecionar Mercado Livre · Conta Falsa 01')
    await t.filtrar('mercado')
    assert.equal(t.cartoes().length, 10, 'a busca acha pelo nome novo')
    await t.filtrar('')
    usarCadastro(ONZE)
    await esperar()
    assert.equal(t.grupos()[0], 'ML')

    // Plataforma nova no cadastro (com integração): o Nome do cadastro, no lugar dela (antes do Bling).
    // Código fora do cadastro: depois do Bling, em A–Z, com o texto de hoje (o TikTok tirado do
    // cadastro volta a "TIKTOK SHOP"; um código sem texto aparece cru).
    t.srv.estado.lista.push(conta('k1', 'kabum', 'Loja KaBuM'), conta('z1', 'zzz', 'Loja Z'))
    usarCadastro([...ONZE.filter(([c]) => c !== 'tiktok'), ['kabum', 'KaBuM']])
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.grupos(), ['ML', 'SHOPEE', 'AMAZON', 'TEMU', 'MAGALU', 'CARREFOUR', 'KABUM', 'BLING (ERP)', 'TIKTOK SHOP', 'ZZZ'])
    assert.deepEqual(['Loja KaBuM', 'Loja Z'].map(plataformaDoCartao), ['KaBuM', 'zzz'])
    assert.equal(t.contador(), '48 integrações · 0 selecionadas')
    await t.clicar(t.caixa('Loja KaBuM'))
    await t.clicar(t.caixa('Loja Z'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), ['KaBuM · Loja KaBuM', 'zzz · Loja Z'], 'a janela na ordem da tela')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.deepEqual(t.lotes(), [], 'nada foi excluído')
    usarCadastro(ONZE)
    t.fechar()
  }

  // ---------------------------------------------------------------- 1.001 marcadas
  {
    const t = await montar({ extras: 955 })
    assert.equal(t.contador(), '1.001 integrações · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 integrações · 1.001 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), MOTIVO_LIMITE)
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled, 'acima de 1.000 o Excluir não liga')
    assert.deepEqual(t.lotes(), [])
    t.fechar()
  }

  console.log('integrations-selecao-m570: ok')
})().catch((e) => { console.error(e); process.exit(1) })
