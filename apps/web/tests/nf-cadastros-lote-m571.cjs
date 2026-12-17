// Run from apps/web: node tests/nf-cadastros-lote-m571.cjs
// M-571 (06/12/2026, pedido do dono, regra 18): NF Faturador › Cadastros (Faturador, Etiqueta e
// Impressão) inclui e exclui como Estoque › Produtos, pela peça comum da M-550, do mesmo jeito nas
// três sub-abas. Barra: recarregar | + Incluir (branco, no lugar do "Novo faturador" / "Nova
// etiqueta" / "Nova impressão": a mesma janela do criar) e, à direita, Selecionar todos | lixeira |
// "8 faturadores · 0 selecionados" ×. Caixinha na 1ª coluna (marca sem abrir a janela); clicar no
// resto da linha abre a janela de hoje, sem o "remover". A lixeira manda as marcadas para POST
// /api/nf-cadastro/excluir-varios com o tipo da sub-aba (sem "só conferir": o Excluir liga assim
// que a janela abre); a janela traz a pergunta do "remover" de hoje e o aviso da emissão.
//
// Monta o pages/nf-cadastros.vue DE VERDADE num DOM do jsdom (com a peça de verdade), com um
// servidor dublê (nenhum cadastro real, nada de rede). Os testes do pedido, em CADA sub-aba:
//  (a) caixinha, recarregar | + Incluir, Selecionar todos | lixeira desligada | 8/8/4;
//  (b) + Incluir abre a janela certa; criar TESTE-1 e TESTE-2: o contador sobe 2;
//  (c) TESTE-1 abre a edição sem "remover" e salva como hoje; a caixinha não abre;
//  (d) só TESTE-1: singular; com TESTE-2: "2 selecionados/as"; a janela com os 2, a pergunta de
//      hoje e o aviso, Excluir ligado; apaga só os 2;
//  (e) TESTE-3 e TESTE-4 com o TESTE-4 recusado pelo servidor: sai só o aceito; o recusado fica
//      marcado, com o motivo;
//  (f) Selecionar todos: contador e lixeira; "×" limpa sem abrir a janela; trocar de sub-aba e
//      recarregar limpam;
//  (g) com e sem a permissão de hoje (nf_faturador › editar / excluir; administrador sempre); a
//      rota inteira recusada (403) e 1.001 marcados;
//  (h) no fim, sem TESTE-, 8/8/4, e nenhum DELETE de um item.
// M-772 (11/12/2026): a Plataforma da etiqueta virou a lista de Cadastros › Plataformas (grava o
// código). Aqui o cadastro de mentira tem as 11 de hoje e TESTE-1…TESTE-4 (códigos teste-1…
// teste-4): na Etiqueta, o "digitar TESTE-1" vira escolher TESTE-1 na lista, o POST/PATCH leva o
// código e a lista mostra o Nome (o resto do teste é o mesmo). As regras da lista estão em
// tests/nf-cadastros-etiqueta-plataforma-m772.cjs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/nf-cadastros' })
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: window.localStorage })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'HTMLInputElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
// O "remover" de hoje perguntava pelo confirm(); a tela nova não pode chamá-lo.
let confirms = 0
globalThis.confirm = () => { confirms++; return true }
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/assets/css/ordemColunas.css') return {}
  if (nome === 'vue') return Vue
  if (nome === '~/lib/navGroups') return { TABS_NF: [] }
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}

// M-772: o cadastro de Plataformas de mentira (o composables/usePlataformas.ts de verdade lê daqui).
const CADASTRO_PLATAFORMAS = [
  ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'],
  ['site', 'Site'], ['teste-1', 'TESTE-1'], ['teste-2', 'TESTE-2'], ['teste-3', 'TESTE-3'], ['teste-4', 'TESTE-4'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' }))
const servirPlataformas = async (url) => {
  assert.equal(url, '/api/plataformas')
  return { ok: true, status: 200, json: async () => structuredClone(CADASTRO_PLATAFORMAS) }
}
globalThis.fetch = servirPlataformas
globalThis.$fetch = async (url) => (await servirPlataformas(url)).json()
// O que a etiqueta grava para o nome escolhido (o código); nas outras sub-abas, o próprio texto.
const gravado = (tipo, nome) => (tipo === 'etiqueta' ? CADASTRO_PLATAFORMAS.find((p) => p.nome === nome)?.codigo ?? nome : nome)

// O mundo de cada montagem (a pessoa e o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  definePageMeta: () => {},
  useRequestURL: () => new URL(G.site ?? window.location.href),
  useApi: () => ({ api: (...a) => G.api(...a) }),
  // Como o composables/useCan.ts: administrador pode tudo; os outros, o que a permissão diz.
  useCan: (recurso, acao) => Vue.computed(() => G.user.role === 'admin' || G.user.permissions?.[recurso]?.[acao] === true),
}
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return { comp: mod.exports.default, fonte }
}
const { comp: Pagina, fonte } = componente('../pages/nf-cadastros.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')

const STUBS = {
  RouteTabs: { render: () => null },
  FaturadorUploadNf: { render: () => null },
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  Label: { setup: (_p, { slots }) => () => Vue.h('label', slots.default?.()) },
  Input: {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue'],
    setup: (p, { attrs, emit }) => () => Vue.h('input', { ...attrs, type: p.type || 'text', value: p.modelValue, onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
  SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado,
}

// ---------------------------------------------------------------- as sub-abas
// A rota de cada tipo, a 1ª coluna (o nome na janela), o título das janelas, o campo obrigatório
// da janela do criar, os textos da peça e a pergunta do "remover" de hoje.
const ABAS = {
  faturador: {
    aba: 'Faturador', rota: 'faturadores', campo: 'nome', nova: 'Novo faturador', editar: 'Editar faturador',
    placeholder: 'ex: Bling Avulso', total: 8, contador: (n, m) => `${n} faturadores · ${m === 1 ? '1 selecionado' : `${m} selecionados`}`,
    um: '1 faturador', titulo: 'Excluir selecionados', resultado: (n) => (n === 1 ? '1 excluído' : `${n} excluídos`),
    pergunta1: 'Remover este faturador?', pergunta: (n) => `Remover estes ${n} faturadores?`, sumiu: 'Faturador não encontrado.',
  },
  etiqueta: {
    aba: 'Etiqueta', rota: 'etiquetas', campo: 'plataforma', nova: 'Nova etiqueta', editar: 'Editar etiqueta',
    placeholder: 'ex: amazon, ml, shopee', total: 8, contador: (n, m) => `${n} etiquetas · ${m === 1 ? '1 selecionada' : `${m} selecionadas`}`,
    um: '1 etiqueta', titulo: 'Excluir selecionadas', resultado: (n) => (n === 1 ? '1 excluída' : `${n} excluídas`),
    pergunta1: 'Remover esta etiqueta?', pergunta: (n) => `Remover estas ${n} etiquetas?`, sumiu: 'Etiqueta não encontrada.',
  },
  impressao: {
    aba: 'Impressão', rota: 'impressoes', campo: 'tipo', nova: 'Nova impressão', editar: 'Editar impressão',
    placeholder: 'ex: agencia, correios, proprio, flex', total: 4, contador: (n, m) => `${n} impressões · ${m === 1 ? '1 selecionada' : `${m} selecionadas`}`,
    um: '1 impressão', titulo: 'Excluir selecionadas', resultado: (n) => (n === 1 ? '1 excluída' : `${n} excluídas`),
    pergunta1: 'Remover esta impressão?', pergunta: (n) => `Remover estas ${n} impressões?`, sumiu: 'Impressão não encontrada.',
  },
}
const AVISO = 'Atenção: a exclusão pode afetar a emissão de notas e etiquetas das contas que usam este item.'
const SEM_PERMISSAO = 'Sem permissão.'

// ---------------------------------------------------------------- o servidor dublê
const linhaFat = (id, nome, ordem) => ({
  id, nome, modo: 'bling', nf_cheia: false, percentual: null, sku_fonte: null, nome_fonte: null, ncm: null, ncm_fonte: null,
  observacao_duimp: false, ads_power: null, usuario: 'usuario-teste', has_senha: true, observacao: null, sort_order: ordem,
})
const linhaEtq = (id, plataforma, ordem) => ({ id, plataforma, modo: null, ads_power: null, observacao: null, sort_order: ordem })
const linhaImp = (id, tipo, ordem) => ({ id, tipo, observacao: null, visualizacao: null, usa_etiqueta: true, usa_declaracao: false, usa_nota: false, sort_order: ordem })

// `recusar`: os nomes que o servidor recusa ("outra pessoa já removeu"); `rotaRecusa`: 403.
function mundo({ user, recusar = [], rotaRecusa = null, nFat = 8 } = {}) {
  const w = {
    user,
    chamadas: [], // [método, url, corpo]
    lotes: [], // o corpo de cada POST da lixeira
    dados: {
      faturador: Array.from({ length: nFat }, (_, i) => linhaFat(`fat-${i + 1}`, `Faturador de teste ${i + 1}`, i + 1)),
      etiqueta: Array.from({ length: 8 }, (_, i) => linhaEtq(`etq-${i + 1}`, `etiqueta-teste-${i + 1}`, i + 1)),
      impressao: Array.from({ length: 4 }, (_, i) => linhaImp(`imp-${i + 1}`, `impressao-teste-${i + 1}`, i + 1)),
    },
    recusar: new Set(recusar),
    rotaRecusa,
    novos: 0,
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  const tipoDaRota = Object.fromEntries(Object.entries(ABAS).map(([t, a]) => [a.rota, t]))
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    const pode = (acao) => w.user.role === 'admin' || w.user.permissions?.nf_faturador?.[acao] === true
    if (url === '/api/nf-cadastro/excluir-varios' && metodo === 'POST') {
      const b = opts.body
      w.lotes.push(JSON.parse(JSON.stringify(b)))
      if (!pode('delete') || w.rotaRecusa === 403) throw recusa(403, { code: 'forbidden', resource: 'nf_faturador', action: 'delete' })
      if (b.so_conferir) throw recusa(400, 'Esta tela não tem a conferência por item.')
      if (b.ids.length > 1000) return { excluidos: [], recusados: b.ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
      const a = ABAS[b.tipo]
      const excluidos = []
      const recusados = []
      for (const id of b.ids) {
        const lista = w.dados[b.tipo]
        const x = lista.find((y) => y.id === id) // só na tabela do tipo
        if (!x || [...w.recusar].some((n) => gravado(b.tipo, n) === x[a.campo])) recusados.push({ id, nome: x ? x[a.campo] : id, motivo: a.sumiu })
        else {
          w.dados[b.tipo] = lista.filter((y) => y.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    const m = /^\/api\/nf-cadastro\/(faturadores|etiquetas|impressoes)(?:\/([^/]+))?$/.exec(url)
    if (m) {
      const tipo = tipoDaRota[m[1]]
      if (!m[2] && metodo === 'GET') return w.dados[tipo].map((x) => ({ ...x }))
      if (!m[2] && metodo === 'POST') {
        if (!pode('edit')) throw recusa(403, { code: 'forbidden' })
        const id = `${tipo}-novo-${++w.novos}`
        const novo = tipo === 'faturador'
          ? { ...linhaFat(id, '', 0), ...opts.body, has_senha: !!opts.body.senha }
          : tipo === 'etiqueta' ? { ...linhaEtq(id, '', 0), ...opts.body } : { ...linhaImp(id, '', 0), ...opts.body }
        delete novo.senha
        w.dados[tipo].push(novo)
        return { ...novo }
      }
      const x = w.dados[tipo].find((y) => y.id === m[2])
      if (m[2] && metodo === 'PATCH') {
        Object.assign(x, opts.body)
        return { ...x }
      }
      if (m[2] && metodo === 'DELETE') throw new Error('a tela não usa mais o DELETE de um item')
    }
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null

async function montar(w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  const avisos = []
  app.config.warnHandler = (msg) => { if (!/Suspense/.test(msg)) avisos.push(msg) }
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const aba = (tipo) => clicar([...el.querySelectorAll('.abas-padrao button')].find((b) => texto(b) === ABAS[tipo].aba))
  // As linhas da tabela da sub-aba (a caixinha na 1ª coluna; a 1ª coluna de dados na 2ª).
  const linhas = () => $$('table.tabela-padrao tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  const linha = (nome) => linhas().find((tr) => texto(tr.children[1]) === nome)
  const caixa = (nome) => linha(nome)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const marcadas = () => linhas().filter((tr) => tr.querySelector('input[data-selecionar]').checked).map((tr) => texto(tr.children[1]))
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const modal = (titulo) => [...el.querySelectorAll('h2')].find((h) => texto(h) === titulo)?.closest('.fixed') ?? null
  const botao = (raiz, t) => [...raiz.querySelectorAll('button')].find((b) => texto(b) === t)
  const digitar = async (s, valor) => {
    s.value = valor
    s.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  // O campo obrigatório da janela: o texto (Faturador, Impressão) ou, na Etiqueta (M-772), a
  // plataforma escolhida na lista pelo Nome.
  const preencher = async (m, tipo, nome) => {
    if (tipo !== 'etiqueta') return digitar(m.querySelector(`input[placeholder="${ABAS[tipo].placeholder}"]`), nome)
    const s = m.querySelector('select[data-etq-plataforma]')
    const op = [...s.options].find((o) => texto(o) === nome)
    assert.ok(op, `a opção ${nome} existe`)
    s.value = op.value
    s.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  // + Incluir → a janela do criar de hoje da sub-aba → Criar.
  const criar = async (tipo, nome) => {
    await clicar('[data-acao="incluir"]')
    const m = modal(ABAS[tipo].nova)
    assert.ok(m, `a janela "${ABAS[tipo].nova}" abriu`)
    await preencher(m, tipo, nome)
    await clicar(botao(m, 'Criar'))
    assert.equal(modal(ABAS[tipo].nova), null, 'a janela fechou')
  }
  return {
    el, $, $$, clicar, aba, linhas, linha, caixa, marcadas, contador, lixeira, modal, botao, digitar, preencher, criar, avisos,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, nomes) => { for (const n of nomes) await t.clicar(t.caixa(n)) }
const testes = (w, tipo) => w.dados[tipo].filter((x) => String(x[ABAS[tipo].campo]).startsWith(tipo === 'etiqueta' ? 'teste-' : 'TESTE-'))

const ADMIN = { id: 'u-adm', role: 'admin', email: 'adm@teste', permissions: {} }
const SO_VE = { id: 'u-ve', role: 'user', email: 've@teste', permissions: { nf_faturador: { view: true } } }
const EDITA = { id: 'u-edita', role: 'user', email: 'edita@teste', permissions: { nf_faturador: { view: true, edit: true } } }
const EXCLUI = { id: 'u-exclui', role: 'user', email: 'exclui@teste', permissions: { nf_faturador: { view: true, edit: true, delete: true } } }

;(async () => {
  // Prévia 176 (M-993, 17/12/2026, dono: "Fechar tudo"): o Upload NF pede a caixinha Faturador E o Estoque ›
  // Movimentação (o servidor do Upload NF pede o controle_estoque). Só com o Controle de Estoque não vê aba nenhuma
  // (e a página manda para o 403); com as duas, no portal só o Upload NF e no app as quatro abas.
  const soEstoque = { role: 'user', permissions: { controle_estoque: { view: true } } }
  {
    const w = mundo({ user: soEstoque })
    w.site = 'https://sistema.invalid'
    const t = await montar(w)
    assert.deepEqual(t.$$('.abas-padrao button').map(texto), [])
    assert.ok(!w.chamadas.some(([, url]) => url.startsWith('/api/nf-cadastro/')))
    t.fechar()
  }
  const fatEstoque = { id: 'u-fe', role: 'user', email: 'fe@teste', permissions: { nf_faturador: { view: true }, controle_estoque: { view: true } } }
  for (const [user, site] of [[fatEstoque, 'https://gestaoestoque.com'], [ADMIN, 'https://gestaoestoque.com']]) {
    const w = mundo({ user })
    w.site = site
    const t = await montar(w)
    assert.deepEqual(t.$$('.abas-padrao button').map(texto), ['Upload NF'])
    assert.equal(t.$('[data-acao="layout"]'), null)
    assert.equal(t.$('[data-acao="incluir"]'), null)
    assert.ok(!w.chamadas.some(([, url]) => url.startsWith('/api/nf-cadastro/')))
    t.fechar()
  }
  {
    const w = mundo({ user: fatEstoque })
    w.site = 'https://sistema.invalid'
    const t = await montar(w)
    assert.deepEqual(t.$$('.abas-padrao button').map(texto), ['Faturador', 'Etiqueta', 'Impressão', 'Upload NF'])
    t.fechar()
  }
  {
    const t = await montar(mundo({ user: SO_VE }))
    assert.deepEqual(t.$$('.abas-padrao button').map(texto), ['Faturador', 'Etiqueta', 'Impressão'])
    t.fechar()
  }

  // Cada aba recupera suas próprias colunas na ordem escolhida neste navegador.
  localStorage.setItem('nfCadastro.faturador.colunasOrdem', JSON.stringify(['modo', 'nome', 'nf_cheia', 'observacao_duimp', 'percentual', 'sku_fonte', 'nome_fonte', 'ncm', 'ads_power', 'usuario', 'has_senha']))
  localStorage.setItem('nfCadastro.faturador.colunasOcultas', 'ads_power')
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const colunas = () => t.$$('thead th').map(texto).slice(1)
    assert.deepEqual(colunas().slice(0, 2), ['Modo', 'Nome'])
    assert.ok(!colunas().includes('AdsPower'))
    await t.aba('etiqueta')
    assert.equal(colunas()[0], 'Plataforma')
    assert.ok(colunas().includes('AdsPower'))
    t.fechar()
  }
  localStorage.clear()

  // ---------------------------------------------------------------- o que saiu do código
  assert.doesNotMatch(fonte, /removeFat|removeEtq|removeImp|Trash2|> remover<|Novo faturador<\/Button>|Nova etiqueta\s*<\/Button>|Nova impressão\s*<\/Button>/, 'o "remover" e os "Novo…" saíram')
  assert.doesNotMatch(fonte, /method: 'DELETE'/, 'a tela não chama mais o DELETE de um item')
  for (const t of [AVISO, ...Object.values(ABAS).flatMap((a) => [a.pergunta1, a.pergunta(2)])]) assert.doesNotMatch(t, /bling/i, 'texto novo sem citar o Bling')
  assert.ok(fonte.includes(`const AVISO_EMISSAO = '${AVISO}'`), 'o aviso da janela, letra por letra')
  for (const [sel, it] of [['selFat', 'f'], ['selEtq', 'e'], ['selImp', 'i']]) {
    assert.ok(fonte.includes(`<SelecaoLoteCaixa :selecao="${sel}" :item="${it}" />`), `${sel}: a caixinha da linha`)
  }

  // (a) em cada sub-aba: caixinha na 1ª coluna (sem título); barra recarregar | + Incluir; à
  //     direita Selecionar todos | lixeira desligada | 8/8/4; sem os "Novo…".
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.equal(texto(t.$('h1')), 'Faturador')
    const abas = t.$('.abas-padrao')
    assert.deepEqual([...abas.querySelectorAll('button')].map(texto), ['Faturador', 'Etiqueta', 'Impressão', 'Upload NF'])
    const barra = t.$('[data-acao="incluir"]').parentElement
    assert.ok(t.$('h1').compareDocumentPosition(abas) & Node.DOCUMENT_POSITION_FOLLOWING)
    assert.ok(abas.compareDocumentPosition(barra) & Node.DOCUMENT_POSITION_FOLLOWING)
    const filhos = [...barra.children].map((c) => (c.matches('[data-selecao]') ? 'peça' : texto(c)))
    assert.deepEqual(filhos.filter(Boolean), ['Layout', 'recarregar', 'Incluir', 'peça'], 'layout e ações abaixo das abas')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da barra do molde')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    const peca = t.$('[data-selecao]')
    assert.match(peca.className, /\bml-auto\b/, 'a peça à direita')
    assert.deepEqual([...peca.children].filter((c) => c.tagName !== 'TELEPORT').map((c) => (c.matches('label') ? texto(c) : c.getAttribute('data-acao') || (c.matches('[data-contador]') ? 'contador' : c.tagName))).filter(Boolean).slice(0, 3), ['Selecionar todos', 'excluir-selecionados', 'contador'])
    for (const tipo of ['faturador', 'etiqueta', 'impressao']) {
      const a = ABAS[tipo]
      if (tipo !== 'faturador') await t.aba(tipo)
      assert.equal(t.contador(), a.contador(a.total, 0), `${tipo}: o contador`)
      assert.equal(t.linhas().length, a.total)
      assert.equal(t.lixeira().disabled, true, `${tipo}: a lixeira desligada sem marcadas`)
      assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, false)
      const ths = t.$$('table.tabela-padrao thead th')
      assert.equal(ths[0].getAttribute('aria-label'), 'Seleção', `${tipo}: a 1ª coluna é a da caixinha`)
      assert.equal(texto(ths[0]), '', 'cabeçalho vazio')
      assert.match(ths[1].className, /\btext-left\b/, `${tipo}: a 1ª coluna de dados continua à esquerda`)
      assert.match(t.linhas()[0].children[1].className, /\btext-left\b/)
      assert.ok(t.linhas().every((tr) => tr.children[0].querySelector('input[data-selecionar]')), 'uma caixinha por linha')
      assert.ok(!texto(t.el).includes(a.nova), `${tipo}: sem o botão "${a.nova}"`)
    }
    // Faturador: as colunas de hoje e Usuário/Senha mascarados (só o cadeado).
    await t.aba('faturador')
    assert.deepEqual(t.$$('table.tabela-padrao thead th').slice(1).map(texto), ['Nome', 'Modo', 'NF cheia', 'Obs DUIMP', '%', 'SKU', 'Nome produto', 'NCM', 'AdsPower', 'Usuário', 'Senha'])
    assert.ok(t.linhas()[0].children[11].querySelector('[data-icone="Lock"]'), 'a senha segue só como o cadeado')
    assert.deepEqual(t.avisos, [])
    t.fechar()
  }

  // (b)–(e) em CADA sub-aba, com TESTE- criadas nela.
  for (const tipo of ['faturador', 'etiqueta', 'impressao']) {
    const a = ABAS[tipo]
    const w = mundo({ user: ADMIN, recusar: ['TESTE-4'] })
    const t = await montar(w)
    if (tipo !== 'faturador') await t.aba(tipo)

    // (b) + Incluir abre a janela do criar da sub-aba; TESTE-1 e TESTE-2: o contador sobe 2.
    await t.criar(tipo, 'TESTE-1')
    await t.criar(tipo, 'TESTE-2')
    const posts = w.chamadas.filter(([m, u]) => m === 'POST' && u === `/api/nf-cadastro/${a.rota}`)
    assert.deepEqual(posts.map(([, , b]) => b[a.campo]), ['TESTE-1', 'TESTE-2'].map((n) => gravado(tipo, n)), `${tipo}: o POST de sempre`)
    assert.equal(t.contador(), a.contador(a.total + 2, 0), `${tipo}: o contador subiu 2`)

    // (c) a linha abre a edição de hoje, sem "remover"; salva como hoje. A caixinha não abre.
    await t.clicar(t.linha('TESTE-1').children[1])
    const ed = t.modal(a.editar)
    assert.ok(ed, `${tipo}: a linha abre "${a.editar}"`)
    const botoes = [...ed.querySelectorAll('button')].map(texto)
    assert.ok(!botoes.some((b) => /remover|excluir/i.test(b)), `${tipo}: sem o "remover": ${botoes}`)
    assert.ok(botoes.includes('Salvar') && botoes.includes('cancelar'), 'o resto da janela fica')
    if (tipo === 'etiqueta') assert.equal(ed.querySelector('select[data-etq-plataforma]').value, 'teste-1', 'a etiqueta abre com a plataforma dela')
    await t.preencher(ed, tipo, 'TESTE-1')
    await t.clicar(t.botao(ed, 'Salvar'))
    const patch = w.chamadas.filter(([m]) => m === 'PATCH')
    assert.equal(patch.length, 1, `${tipo}: salva como hoje`)
    assert.equal(patch[0][1], `/api/nf-cadastro/${a.rota}/${tipo}-novo-1`)
    assert.equal(patch[0][2][a.campo], gravado(tipo, 'TESTE-1'))
    assert.equal(t.modal(a.editar), null, 'a janela fechou ao salvar')
    await t.clicar(t.caixa('TESTE-1'))
    assert.equal(t.modal(a.editar), null, `${tipo}: a caixinha não abre a janela`)

    // (d) só TESTE-1: singular; a janela de um, com a pergunta de hoje copiada.
    assert.deepEqual(t.marcadas(), ['TESTE-1'])
    assert.equal(t.contador(), a.contador(a.total + 2, 1), `${tipo}: "1 selecionad(o/a)"`)
    assert.equal(t.lixeira().disabled, false)
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="titulo"]')), a.titulo)
    assert.equal(texto(naJanela('[data-texto="frase"]')), a.pergunta1, `${tipo}: a pergunta do "remover" de hoje`)
    assert.deepEqual([...naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['TESTE-1'])
    assert.equal(texto(naJanela('[data-aviso="emissao"]')), AVISO)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(w.lotes.length, 0, 'Cancelar não chama o servidor')

    // + TESTE-2: "2 selecionad(o/a)s"; a janela com os 2, a pergunta e o aviso; Excluir ligado
    // logo (sem conferência); apaga só os 2.
    await marcar(t, ['TESTE-2'])
    assert.equal(t.contador(), a.contador(a.total + 2, 2))
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), a.pergunta(2))
    assert.deepEqual([...naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto), ['TESTE-1', 'TESTE-2'], 'pela 1ª coluna')
    assert.equal(texto(naJanela('[data-aviso="emissao"]')), AVISO)
    const excluir = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(excluir), 'Excluir')
    assert.equal(excluir.disabled, false, 'o Excluir liga assim que a janela abre')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null)
    assert.equal(w.lotes.length, 0, 'abrir a janela não chama o servidor')
    await t.clicar(excluir)
    assert.deepEqual(w.lotes, [{ tipo, ids: [`${tipo}-novo-1`, `${tipo}-novo-2`], confirmados: [], vistos: {} }], 'só os dois marcados e listados, com o tipo da sub-aba')
    assert.equal(janela(), null, 'a janela fechou')
    assert.equal(texto(t.$('[data-texto="resultado"]')), `${a.resultado(2)}.`)
    assert.equal(t.contador(), a.contador(a.total, 0), 'o contador voltou')
    assert.equal(testes(w, tipo).length, 0)
    assert.equal(w.dados[tipo].length, a.total, 'os outros ficaram')

    // (e) TESTE-3 e TESTE-4, o TESTE-4 recusado pelo servidor: sai só o TESTE-3; o TESTE-4 fica
    //     marcado, com o motivo.
    await t.criar(tipo, 'TESTE-3')
    await t.criar(tipo, 'TESTE-4')
    await marcar(t, ['TESTE-3', 'TESTE-4'])
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), `${a.resultado(1)}; ${tipo === 'faturador' ? '1 recusado' : '1 recusada'}:`)
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [`TESTE-4: ${a.sumiu}`])
    assert.deepEqual(t.marcadas(), ['TESTE-4'], 'o recusado segue marcado')
    assert.equal(t.contador(), a.contador(a.total + 1, 1))
    // Limpeza do teste: sem a recusa, ele sai.
    w.recusar.clear()
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), `${a.resultado(1)}.`)

    // (h) sem TESTE-, o total de antes; nenhum DELETE nem confirm() de hoje.
    assert.equal(testes(w, tipo).length, 0)
    assert.equal(t.contador(), a.contador(a.total, 0))
    assert.ok(!w.chamadas.some(([m]) => m === 'DELETE'), 'nenhum DELETE de um item')
    assert.equal(confirms, 0, 'nenhum confirm() do "remover" de hoje')
    assert.deepEqual(t.avisos, [])
    t.fechar()
  }

  // (f) Selecionar todos (só para ver o contador e a lixeira): "×" limpa sem abrir a janela;
  //     trocar de sub-aba e recarregar limpam. Nenhuma exclusão.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    for (const tipo of ['faturador', 'etiqueta', 'impressao']) {
      const a = ABAS[tipo]
      if (tipo !== 'faturador') await t.aba(tipo)
      await t.clicar('[data-acao="selecionar-todos"]')
      assert.equal(t.contador(), a.contador(a.total, a.total), `${tipo}: todos marcados`)
      assert.equal(t.lixeira().disabled, false, 'a lixeira liga')
      await t.clicar('[data-acao="limpar-selecao"]')
      assert.equal(janela(), null, 'o × não abre a janela')
      assert.equal(t.contador(), a.contador(a.total, 0))
      assert.deepEqual(t.marcadas(), [])
    }
    // Trocar de sub-aba limpa (e voltar não marca de novo).
    await t.aba('faturador')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), ABAS.faturador.contador(8, 8))
    await t.aba('etiqueta')
    assert.equal(t.contador(), ABAS.etiqueta.contador(8, 0), 'a outra sub-aba começa sem marcadas')
    await t.aba('faturador')
    assert.equal(t.contador(), ABAS.faturador.contador(8, 0), 'trocar de sub-aba limpou')
    // Recarregar limpa e relê como hoje.
    await marcar(t, ['Faturador de teste 3'])
    const antes = w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/nf-cadastro/faturadores').length
    await t.clicar('[data-acao="recarregar"]')
    assert.equal(w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/nf-cadastro/faturadores').length, antes + 1)
    assert.equal(t.contador(), ABAS.faturador.contador(8, 0), 'recarregar limpa')
    // O singular do total.
    t.fechar()
    const w1 = mundo({ user: ADMIN, nFat: 1 })
    const t1 = await montar(w1)
    assert.equal(t1.contador(), '1 faturador · 0 selecionados')
    t1.fechar()
    assert.equal(w.lotes.length, 0, 'nenhuma exclusão')
  }

  // (g) a permissão de hoje. Só vê (nf_faturador › ver): sem + Incluir; lixeira, Selecionar todos
  //     e caixinhas desligados, com a dica da peça; a linha abre a janela só de ver (como hoje).
  for (const [user, incluir] of [[SO_VE, false], [EDITA, true]]) {
    const w = mundo({ user })
    const t = await montar(w)
    for (const tipo of ['faturador', 'etiqueta', 'impressao']) {
      const a = ABAS[tipo]
      if (tipo !== 'faturador') await t.aba(tipo)
      assert.equal(!!t.$('[data-acao="incluir"]'), incluir, `${user.id}: + Incluir só para quem via o "${a.nova}"`)
      assert.equal(t.contador(), a.contador(a.total, 0))
      assert.equal(t.lixeira().disabled, true)
      assert.equal(t.lixeira().title, 'Sem permissão')
      assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
      const c = t.linhas()[0].querySelector('input[data-selecionar]')
      assert.equal(c.disabled, true, 'caixinha desligada')
      assert.equal(c.parentElement.title, 'Sem permissão', 'com a dica')
      c.click()
      await t.clicar('[data-acao="selecionar-todos"]')
      assert.equal(t.contador(), a.contador(a.total, 0), 'nada marca')
      await t.clicar(t.linhas()[0].children[1])
      const ed = t.modal(a.editar)
      assert.ok(ed, 'a linha abre a janela, como hoje')
      assert.ok(![...ed.querySelectorAll('button')].some((b) => /remover/i.test(texto(b))))
      await t.clicar(t.botao(ed, incluir ? 'cancelar' : 'fechar'))
    }
    assert.equal(w.lotes.length, 0)
    t.fechar()
  }
  // Com a permissão de excluir (sem ser administrador): marca e exclui.
  {
    const w = mundo({ user: EXCLUI })
    const t = await montar(w)
    await t.criar('faturador', 'TESTE-1')
    await marcar(t, ['TESTE-1'])
    assert.equal(t.lixeira().title, 'Excluir selecionados')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluído.')
    assert.equal(testes(w, 'faturador').length, 0)
    t.fechar()
  }
  // A rota inteira recusada (a pessoa perdeu a permissão com a tela aberta): nada sai e todos
  // seguem marcados, com o motivo.
  {
    const w = mundo({ user: ADMIN, rotaRecusa: 403 })
    const t = await montar(w)
    await t.aba('impressao')
    await marcar(t, ['impressao-teste-1', 'impressao-teste-2'])
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [`impressao-teste-1: ${SEM_PERMISSAO}`, `impressao-teste-2: ${SEM_PERMISSAO}`])
    assert.deepEqual(t.marcadas(), ['impressao-teste-1', 'impressao-teste-2'], 'seguem marcados')
    assert.equal(w.dados.impressao.length, 4)
    // Trocar de sub-aba fecha o aviso do fim.
    await t.aba('etiqueta')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    t.fechar()
  }
  // Limite de 1.000: 1.001 marcados — a janela avisa e o Excluir não liga; nada vai ao servidor.
  {
    const w = mundo({ user: ADMIN, nFat: 1001 })
    const t = await montar(w)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 faturadores · 1.001 selecionados')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(w.lotes.length, 0)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    // Um a menos (1.000): liga.
    await t.clicar(t.caixa('Faturador de teste 1001'))
    await t.clicar(t.lixeira())
    assert.equal(naJanela('[data-aviso="limite"]'), null)
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(w.lotes.length, 0, 'Cancelar não chama o servidor')
    t.fechar()
  }

  console.log('ok — nf-cadastros (M-571): três sub-abas com caixinha, recarregar | + Incluir, Selecionar todos | lixeira | 8/8/4; + Incluir abre o criar de hoje; a linha edita sem o "remover"; janela com a pergunta de hoje e o aviso da emissão; só as marcadas saem; recusado fica marcado; × / sub-aba / recarregar limpam; permissão de hoje; 403 e 1.001')
})().catch((e) => { console.error(e); process.exit(1) })
