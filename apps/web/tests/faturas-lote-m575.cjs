// Run from apps/web: node tests/faturas-lote-m575.cjs
// M-575 (06/12/2026, pedido do dono, regra 18): Financeiro › Contas a pagar inclui e exclui como
// Estoque › Produtos, pela peça comum da M-550. Barra: recarregar | + Incluir (branco, no lugar do
// "Nova fatura" da direita: a mesma janela "Nova fatura") e, à direita, Selecionar todos | lixeira |
// "24 faturas · 0 selecionadas" ×. Caixinha na 1ª coluna e no canto do cartão (vista estreita): só
// marca. Clicar na linha/cartão abre o "Editar fatura" de hoje, sem o "remover". Tela de risco
// (dinheiro): a janela lista as marcadas com Serviço, Detalhes, Valor e Vencimento, o total em R$
// ("N sem valor"), o aviso do dinheiro, a pergunta de hoje no plural e "Não dá para desfazer."; o
// Excluir liga ao abrir (sem detalhe do servidor). A lixeira manda as marcadas para POST
// /api/faturas/excluir-varios.
//
// Monta o ContasAPagarTabela.vue DE VERDADE num DOM do jsdom (com a peça de verdade), com um servidor
// dublê: 24 faturas de mentira (12 sem valor, como hoje), nenhuma fatura real, nada de rede. Os
// testes do pedido:
//  (a) caixinha em cada linha e em cada cartão; recarregar | + Incluir; sem "Nova fatura"; 24;
//  (b) + Incluir abre "Nova fatura"; criar TESTE fatura A (1,00) e B (2,00), 31/12/2030: 26;
//  (c) a linha TESTE abre "Editar fatura" sem "remover"; a caixinha não abre; também no cartão;
//  (d) sem marcadas, lixeira desligada;
//  (e) as 2 TESTE: "26 faturas · 2 selecionadas"; a janela com as 2 (Serviço, Detalhes, Valor,
//      Vencimento), total R$ 3,00, pergunta no plural, aviso, Excluir ligado; Cancelar não apaga;
//  (e2) só a A: "1 selecionada"; "×" limpa; marcar de novo e recarregar limpa;
//  (f) as 2 TESTE e Excluir: "2 excluídas", saem só elas, 24, as 24 de antes iguais;
//  (g) Selecionar todos: "24 faturas · 24 selecionadas"; "×" limpa;
//  (i) a página continua só de administrador (middleware); sem ser administrador, nada liga;
//  mais: a recusada segue marcada com o motivo; "N sem valor"; com 1, "Remover esta fatura?";
//  a rota inteira recusada (403); 1.001 marcadas; nenhum DELETE de uma nem confirm().
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/financeiro/contas-a-pagar' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'HTMLInputElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: window.localStorage })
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
  if (nome === 'vue') return Vue
  if (nome === '~/assets/css/ordemColunas.css') return {}
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}

// O mundo de cada montagem (a pessoa e o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
let metaDaPagina = null
const AUTO = {
  definePageMeta: (m) => { metaDaPagina = m },
  useFinanceiroContasApi: () => ({ api: (...a) => G.api(...a), bloquear: () => {} }),
  // Como o composables/useIsAdmin.ts.
  useIsAdmin: () => Vue.computed(() => G.user.role === 'admin'),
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
const { comp: Pagina, fonte: rota } = componente('../pages/financeiro/contas-a-pagar.vue')
const { comp: Tabela, fonte } = componente('../components/ContasAPagarTabela.vue')
const { comp: Layout } = componente('../components/FinanceiroLayoutColunas.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')

const STUBS = {
  FinanceiroContasAcesso: { setup: (_, { slots }) => () => Vue.h('div', slots.default()) },
  FinanceiroBloquear: componente('../components/FinanceiroBloquear.vue').comp,
  ContasAPagarTabela: Tabela,
  FinanceiroLayoutColunas: Layout,
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  Label: { setup: (_p, { slots }) => () => Vue.h('label', slots.default?.()) },
  Input: {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue'],
    setup: (p, { attrs, emit }) => () => Vue.h('input', { ...attrs, type: p.type || 'text', value: p.modelValue, onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
  SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado,
}

const AVISO = 'Atenção: faturas envolvem dinheiro. Confira serviço, valor e vencimento antes de excluir.'
const SUMIU = 'Fatura não encontrada.'

// ---------------------------------------------------------------- o servidor dublê
// 24 faturas de mentira (como a produção hoje: 24, 12 sem valor, serviço repetido).
const fatura = (id, servico, detalhes, valor, venc) => ({
  id, servico, detalhes, plano: null, valor, data_vencimento: venc, created_by: null,
  created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
})
function vinteQuatro(n = 24) {
  return Array.from({ length: n }, (_, i) => {
    const k = String(i + 1).padStart(2, '0')
    // as de número par sem valor (12 de 24); três "hostinguer" com detalhes diferentes
    const servico = i < 3 ? 'hostinguer' : `servico-de-teste-${k}`
    return fatura(`real-${k}`, servico, i < 3 ? `site-${k}.com\noutro-${k}.com` : null, i % 2 ? null : `${i + 1}0.00`, '2027-06-15')
  })
}

// `recusar`: os serviços que o servidor recusa ("outra pessoa já removeu"); `rotaRecusa`: 403.
function mundo({ user, recusar = [], rotaRecusa = null, n = 24 } = {}) {
  const w = {
    user,
    chamadas: [], // [método, url, corpo]
    lotes: [], // o corpo de cada POST da lixeira
    dados: vinteQuatro(n),
    recusar: new Set(recusar),
    rotaRecusa,
    novas: 0,
  }
  w.reaisAntes = JSON.stringify(w.dados)
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    const admin = w.user.role === 'admin'
    if (url === '/api/faturas/excluir-varios' && metodo === 'POST') {
      const b = opts.body
      w.lotes.push(JSON.parse(JSON.stringify(b)))
      if (!admin || w.rotaRecusa === 403) throw recusa(403, { code: 'admin_only' })
      if (b.so_conferir) throw recusa(400, 'Esta tela não tem a conferência por item.')
      if (b.ids.length > 1000) return { excluidos: [], recusados: b.ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
      const excluidos = []
      const recusados = []
      for (const id of b.ids) {
        const x = w.dados.find((y) => y.id === id)
        if (!x || w.recusar.has(x.servico)) recusados.push({ id, nome: x ? x.servico : id, motivo: SUMIU })
        else {
          w.dados = w.dados.filter((y) => y.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    if (!admin) throw recusa(403, { code: 'admin_only' })
    if (url === '/api/faturas' && metodo === 'GET') return w.dados.map((x) => ({ ...x }))
    if (url === '/api/faturas' && metodo === 'POST') {
      const b = opts.body
      const nova = fatura(`nova-${++w.novas}`, b.servico, b.detalhes, b.valor == null ? null : Number(b.valor).toFixed(2), b.data_vencimento)
      nova.plano = b.plano
      w.dados.push(nova)
      return { ...nova }
    }
    const m = /^\/api\/faturas\/([^/]+)$/.exec(url)
    if (m && metodo === 'PATCH') {
      const x = w.dados.find((y) => y.id === m[1])
      Object.assign(x, opts.body)
      return { ...x }
    }
    if (m && metodo === 'DELETE') throw new Error('a tela não usa mais o DELETE de uma fatura')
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
  // As linhas da tabela (a caixinha na 1ª coluna; o Serviço na 2ª) e os cartões (vista estreita).
  const linhas = () => $$('table.tabela-padrao tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  const linha = (servico) => linhas().find((tr) => texto(tr.children[1]) === servico)
  const caixa = (servico) => linha(servico)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const cartoes = () => $$('[data-cartao]')
  const cartao = (servico) => cartoes().find((c) => texto(c.querySelector('.font-medium')) === servico)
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
  // + Incluir → a janela "Nova fatura" de hoje → Criar.
  const criar = async (servico, valor, venc = '2030-12-31') => {
    await clicar('[data-acao="incluir"]')
    const m = modal('Nova fatura')
    assert.ok(m, 'a janela "Nova fatura" abriu')
    await digitar(m.querySelector('input[placeholder="ex: Hostinguer"]'), servico)
    if (valor != null) await digitar(m.querySelector('input[placeholder="ex: 300,00"]'), valor)
    await digitar(m.querySelector('input[type="date"]'), venc)
    await clicar(botao(m, 'Criar'))
    assert.equal(modal('Nova fatura'), null, 'a janela fechou')
  }
  return {
    el, $, $$, clicar, linhas, linha, caixa, cartoes, cartao, marcadas, contador, lixeira, modal, botao, digitar, criar, avisos,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, servicos) => { for (const s of servicos) await t.clicar(t.caixa(s)) }
const testes = (w) => w.dados.filter((x) => String(x.servico).startsWith('TESTE'))
const linhasDaJanela = () => [...naJanela('[data-faturas-janela]').querySelectorAll('tbody tr')].map((tr) => [...tr.children].map(texto))

const ADMIN = { id: 'u-adm', role: 'admin', email: 'adm@teste', permissions: {} }
const PESSOA = { id: 'u-pessoa', role: 'user', email: 'pessoa@teste', permissions: { nf_faturador: { view: true, edit: true, delete: true } } }

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  assert.doesNotMatch(fonte, /removeFatura|Trash2|> remover<|remover\s*<\/Button>|Nova fatura\s*<\/Button>/, 'o "remover" e o botão "Nova fatura" saíram')
  assert.doesNotMatch(fonte, /method: 'DELETE'/, 'a tela não chama mais o DELETE de uma fatura')
  assert.doesNotMatch(fonte, /confirm\(/, 'sem o confirm() de hoje')
  assert.ok(fonte.includes(`const AVISO_DINHEIRO = '${AVISO}'`), 'o aviso da janela, letra por letra')
  for (const t of [AVISO, 'Remover esta fatura?', 'Remover as 2 faturas selecionadas?', 'Não dá para desfazer.']) assert.doesNotMatch(t, /bling/i, 'texto novo sem citar o Bling')
  assert.ok(fonte.includes('<SelecaoLoteCaixa :selecao="selecao" :item="f" />'), 'a caixinha da linha')
  assert.ok(fonte.includes('<SelecaoLoteCaixa :selecao="selecao" :item="f" canto />'), 'a caixinha no canto do cartão')
  // (i) a página continua só de administrador (o menu: tests/menu-configuracoes-integracoes.cjs).
  assert.match(rota, /definePageMeta\(\{\s*middleware: \['admin'\],\s*\}\)/, 'a página continua só de administrador')

  // (a) caixinha em cada linha e cartão; barra recarregar | + Incluir | a peça; 24; sem "Nova fatura".
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.equal(texto(t.$('h1')), 'Contas a pagar')
    const barra = t.$('h1').nextElementSibling
    const filhos = [...barra.children].map((c) => (c.matches('[data-selecao]') ? 'peça' : texto(c)))
    assert.deepEqual(filhos, ['Layout', 'recarregar', 'Incluir', 'Bloquear', 'peça'], 'barra de contas a pagar')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da barra do molde')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.ok(!texto(barra).includes('Nova fatura'), 'sem o "Nova fatura" da direita')
    const peca = t.$('[data-selecao]')
    assert.match(peca.className, /\bml-auto\b/, 'a peça à direita')
    assert.deepEqual(
      [...peca.children].map((c) => (c.matches('label') ? texto(c) : c.getAttribute('data-acao') || (c.matches('[data-contador]') ? 'contador' : null))).filter(Boolean),
      ['Selecionar todos', 'excluir-selecionados', 'contador'],
      'Selecionar todos | lixeira | contador (sem extras)',
    )
    assert.equal(t.contador(), '24 faturas · 0 selecionadas')
    assert.equal(t.linhas().length, 24)
    assert.deepEqual(metaDaPagina, { middleware: ['admin'] }, '(i) a página continua só de administrador')
    // As colunas de hoje, na ordem de hoje, depois da caixinha (cabeçalho vazio).
    const ths = t.$$('table.tabela-padrao thead th')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção')
    assert.equal(texto(ths[0]), '', 'cabeçalho vazio')
    assert.deepEqual(ths.slice(1).map(texto), ['Serviço', 'Detalhes', 'Plano', 'Valor', 'Vencimento', 'Status'])
    assert.match(ths[1].className, /\btext-left\b/, 'o Serviço continua à esquerda')
    assert.ok(t.linhas().every((tr) => tr.children[0].querySelector('input[data-selecionar]')), 'uma caixinha por linha')
    // Valores de hoje: "—" sem valor, o número com vírgula; 12 de 24 sem valor.
    assert.equal(t.linhas().filter((tr) => texto(tr.children[4]) === '—').length, 12)
    // (a) na vista estreita: uma caixinha no canto de cima à esquerda de cada cartão.
    assert.equal(t.cartoes().length, 24)
    for (const c of t.cartoes()) {
      assert.match(c.className, /\brelative\b/, 'o cartão segura a caixinha do canto')
      const cx = c.querySelector(':scope > [data-caixa-selecao]')
      assert.ok(cx, 'caixinha no cartão')
      assert.match(cx.className, /\babsolute left-2 top-2\b/, 'no canto de cima à esquerda')
      // O space-y-2 do Tailwind 3 põe margem em cima de quem vem depois do 1º filho: no cartão,
      // a caixinha (1º filho) empurraria o cabeçalho para baixo. O espaçamento de hoje fica no miolo.
      assert.doesNotMatch(c.className, /\bspace-y-/, 'o cartão sem space-y (a caixinha é o 1º filho)')
      const miolo = c.querySelector(':scope > [data-cartao-miolo]')
      assert.ok(miolo && cx.nextElementSibling === miolo && miolo.nextElementSibling === null, 'caixinha + o miolo de hoje')
      assert.match(miolo.className, /\bgap-y-1\b/, 'espaçamento entre os campos visíveis do cartão')
    }
    assert.equal(t.lixeira().disabled, true, '(d) sem marcadas, lixeira desligada')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, false)
    assert.deepEqual(t.avisos, [])
    t.fechar()
  }

  // A tabela e os cartões respeitam a ordem e a visibilidade gravadas neste navegador.
  localStorage.setItem('financeiro.contasAPagar.colunasOrdem', JSON.stringify(['valor', 'servico', 'detalhes', 'plano', 'vencimento', 'status']))
  localStorage.setItem('financeiro.contasAPagar.colunasOcultas', 'detalhes,plano')
  {
    const t = await montar(mundo({ user: ADMIN, n: 1 }))
    const ths = t.$$('table.tabela-padrao thead th')
    assert.deepEqual(ths.map(texto), ['', 'Valor', 'Serviço', 'Vencimento', 'Status'])
    assert.deepEqual(ths.slice(1).map(th => th.dataset.ordemTh), ['valor', 'servico', 'vencimento', 'status'])
    assert.equal(texto(t.linhas()[0].children[1]), '10,00')
    assert.deepEqual([...t.cartoes()[0].querySelectorAll('[data-campo]')].map(el => el.dataset.campo), ['valor', 'servico', 'vencimento', 'status'])
    t.fechar()
  }
  localStorage.clear()

  // Preserva os centavos em reais e uma mudança simultânea em outro campo.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.criar('TESTE milhar', '1.234,56')
    const conta = testes(w)[0]
    assert.equal(conta.valor, '1234.56')
    await t.clicar(t.linha('TESTE milhar').children[1])
    const ed = t.modal('Editar fatura')
    const campoValor = ed.querySelector('input[inputmode="decimal"]')
    await t.digitar(campoValor, 'valor inválido')
    await t.clicar(t.botao(ed, 'Salvar'))
    assert.ok(t.modal('Editar fatura'))
    assert.equal(w.chamadas.filter(([metodo]) => metodo === 'PATCH').length, 0)
    conta.plano = 'Plano atualizado por outra pessoa'
    await t.digitar(campoValor, '0,00')
    await t.clicar(t.botao(ed, 'Salvar'))
    assert.equal(conta.valor, 0)
    assert.equal(conta.plano, 'Plano atualizado por outra pessoa')
    await t.criar('TESTE sem valor', null)
    assert.equal(testes(w)[1].valor, null)
    await t.criar('TESTE crédito', '-14,10')
    assert.equal(testes(w)[2].valor, '-14.10')
    t.fechar()
  }

  // (b)–(f) com as TESTE criadas pela tela.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)

    // (b) + Incluir abre "Nova fatura"; TESTE fatura A (1,00) e B (2,00): 26.
    await t.criar('TESTE fatura A', '1,00')
    await t.criar('TESTE fatura B', '2,00')
    const posts = w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/faturas')
    assert.deepEqual(posts.map(([, , b]) => [b.servico, b.valor, b.data_vencimento]), [['TESTE fatura A', 1, '2030-12-31'], ['TESTE fatura B', 2, '2030-12-31']], 'o POST de sempre')
    assert.equal(t.contador(), '26 faturas · 0 selecionadas', 'o contador subiu 2')

    // (c) a linha TESTE abre "Editar fatura" sem "remover"; salva como hoje. A caixinha não abre.
    await t.clicar(t.linha('TESTE fatura A').children[1])
    const ed = t.modal('Editar fatura')
    assert.ok(ed, 'a linha abre "Editar fatura"')
    const botoes = [...ed.querySelectorAll('button')].map(texto)
    assert.ok(!botoes.some((b) => /remover|excluir/i.test(b)), `sem o "remover": ${botoes}`)
    assert.ok(botoes.includes('Salvar') && botoes.includes('cancelar'), 'o resto da janela fica')
    assert.equal(ed.querySelectorAll('input, textarea').length, 5, 'os campos de hoje')
    await t.clicar(t.botao(ed, 'Salvar'))
    const patch = w.chamadas.filter(([m]) => m === 'PATCH')
    assert.equal(patch.length, 1, 'salva como hoje')
    assert.equal(patch[0][1], '/api/faturas/nova-1')
    assert.equal(t.modal('Editar fatura'), null)
    await t.clicar(t.caixa('TESTE fatura A'))
    assert.equal(t.modal('Editar fatura'), null, 'a caixinha não abre a janela')
    assert.deepEqual(t.marcadas(), ['TESTE fatura A'])
    await t.clicar(t.caixa('TESTE fatura A'))
    // (c) na vista estreita: o cartão abre, a caixinha do canto não.
    await t.clicar(t.cartao('TESTE fatura B').querySelector('.font-medium'))
    const edCartao = t.modal('Editar fatura')
    assert.ok(edCartao, 'o cartão abre "Editar fatura"')
    assert.ok(![...edCartao.querySelectorAll('button')].some((b) => /remover|excluir/i.test(texto(b))), 'sem o "remover"')
    await t.clicar(t.botao(edCartao, 'cancelar'))
    await t.clicar(t.cartao('TESTE fatura B').querySelector('[data-caixa-selecao] input'))
    assert.equal(t.modal('Editar fatura'), null, 'a caixinha do cartão não abre a janela')
    assert.deepEqual(t.marcadas(), ['TESTE fatura B'], 'marca a mesma fatura da tabela')
    await t.clicar(t.cartao('TESTE fatura B').querySelector('[data-caixa-selecao] input'))
    assert.deepEqual(t.marcadas(), [])

    // (d) sem marcadas, lixeira desligada.
    assert.equal(t.lixeira().disabled, true)

    // (e2) só a A: singular; "×" limpa; marcar de novo e recarregar limpa.
    await marcar(t, ['TESTE fatura A'])
    assert.equal(t.contador(), '26 faturas · 1 selecionada')
    // Com 1: "Remover esta fatura?".
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover esta fatura?')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(janela(), null, 'o × não abre a janela')
    assert.equal(t.contador(), '26 faturas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    await marcar(t, ['TESTE fatura A'])
    const getsAntes = w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/faturas').length
    await t.clicar('[data-acao="recarregar"]')
    assert.equal(w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/faturas').length, getsAntes + 1, 'relê como hoje')
    assert.equal(t.contador(), '26 faturas · 0 selecionadas', 'recarregar limpa')

    // (e) as 2 TESTE: "2 selecionadas"; a janela com as 2, total R$ 3,00, pergunta no plural,
    //     aviso, "Não dá para desfazer." e Excluir ligado. Cancelar não apaga.
    await marcar(t, ['TESTE fatura A', 'TESTE fatura B'])
    assert.equal(t.contador(), '26 faturas · 2 selecionadas')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover as 2 faturas selecionadas?')
    assert.equal(naJanela('[data-lista-selecao]'), null, 'a lista da peça dá lugar à tabela da tela')
    assert.deepEqual([...janela().querySelectorAll('[data-faturas-janela] thead th')].map(texto), ['Serviço', 'Detalhes', 'Valor', 'Vencimento'])
    assert.deepEqual(linhasDaJanela(), [['TESTE fatura A', '—', '1,00', '31/12/2030'], ['TESTE fatura B', '—', '2,00', '31/12/2030']])
    assert.equal(texto(naJanela('[data-texto="total"]')), 'Total: R$ 3,00')
    assert.equal(texto(naJanela('[data-aviso="dinheiro"]')), AVISO)
    assert.match(naJanela('[data-aviso="dinheiro"]').className, /\bborder-destructive\/50\b.*\btext-destructive\b/, 'o aviso em destaque')
    assert.equal(texto(naJanela('[data-aviso="sem-desfazer"]')), 'Não dá para desfazer.', 'o DELETE de hoje apaga de vez')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null, 'sem conferência no servidor')
    const excluir = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(excluir), 'Excluir')
    assert.equal(excluir.disabled, false, 'o Excluir liga assim que a janela abre')
    assert.equal(w.lotes.length, 0, 'abrir a janela não chama o servidor')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(w.lotes.length, 0, 'Cancelar não chama o servidor')
    assert.equal(testes(w).length, 2, 'Cancelar não apaga')
    assert.equal(t.contador(), '26 faturas · 2 selecionadas', 'e as marcadas seguem marcadas')

    // (f) as 2 TESTE e Excluir: "2 excluídas"; saem só elas; 24; as 24 de antes iguais.
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes, [{ ids: ['nova-1', 'nova-2'], confirmados: [], vistos: {} }], 'só as duas marcadas e listadas')
    assert.equal(janela(), null, 'a janela fechou')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.contador(), '24 faturas · 0 selecionadas')
    assert.equal(testes(w).length, 0)
    assert.equal(JSON.stringify(w.dados), w.reaisAntes, 'as 24 de antes iguais')
    assert.equal(t.linhas().length, 24)

    // A recusada segue marcada, com o motivo; "N sem valor" no total.
    await t.criar('TESTE fatura C', '5,50')
    await t.criar('TESTE fatura D', null)
    await t.criar('TESTE fatura E', '0,25')
    w.recusar.add('TESTE fatura D')
    await marcar(t, ['TESTE fatura C', 'TESTE fatura D', 'TESTE fatura E'])
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover as 3 faturas selecionadas?')
    assert.deepEqual(linhasDaJanela().map((l) => l[2]), ['5,50', '—', '0,25'], 'sem valor = "—"')
    assert.equal(texto(naJanela('[data-texto="total"]')), 'Total: R$ 5,75 · 1 sem valor', 'sem valor conta zero')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas; 1 recusada:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [`TESTE fatura D · 31/12/2030: ${SUMIU}`])
    assert.deepEqual(t.marcadas(), ['TESTE fatura D'], 'a recusada segue marcada')
    assert.equal(t.contador(), '25 faturas · 1 selecionada')
    // Limpeza do teste: sem a recusa, ela sai.
    w.recusar.clear()
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(testes(w).length, 0, 'nenhuma TESTE ficou')
    assert.equal(JSON.stringify(w.dados), w.reaisAntes, 'as 24 de antes iguais')
    assert.ok(!w.chamadas.some(([m]) => m === 'DELETE'), 'nenhum DELETE de uma fatura')
    assert.equal(confirms, 0, 'nenhum confirm() do "remover" de hoje')
    assert.deepEqual(t.avisos, [])
    t.fechar()
  }

  // (g) Selecionar todos só para conferir; "×" limpa logo depois. Nenhuma exclusão.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '24 faturas · 24 selecionadas')
    assert.equal(t.lixeira().disabled, false, 'a lixeira liga')
    // A janela de todas: o total das 12 com valor e "12 sem valor" (só olhar; Cancelar).
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover as 24 faturas selecionadas?')
    assert.equal(linhasDaJanela().length, 24)
    assert.equal(texto(naJanela('[data-texto="total"]')), 'Total: R$ 1.440,00 · 12 sem valor')
    assert.deepEqual(linhasDaJanela()[0], ['hostinguer', 'site-01.com, outro-01.com', '10,00', '15/06/2027'], 'os detalhes de cada uma')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(janela(), null)
    assert.equal(t.contador(), '24 faturas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(w.lotes.length, 0, 'nenhuma exclusão')
    assert.equal(JSON.stringify(w.dados), w.reaisAntes)
    t.fechar()
    // O singular do total.
    const w1 = mundo({ user: ADMIN, n: 1 })
    const t1 = await montar(w1)
    assert.equal(t1.contador(), '1 fatura · 0 selecionadas')
    t1.fechar()
  }

  // A rota inteira recusada (a pessoa deixou de ser administradora com a tela aberta): nada sai e
  // todas seguem marcadas, com o motivo.
  {
    const w = mundo({ user: ADMIN, rotaRecusa: 403 })
    const t = await montar(w)
    await marcar(t, ['servico-de-teste-04', 'servico-de-teste-05'])
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [
      'servico-de-teste-04 · 15/06/2027: Só administrador.',
      'servico-de-teste-05 · 15/06/2027: Só administrador.',
    ])
    assert.deepEqual(t.marcadas(), ['servico-de-teste-04', 'servico-de-teste-05'], 'seguem marcadas')
    assert.equal(JSON.stringify(w.dados), w.reaisAntes)
    t.fechar()
  }

  // (i) sem ser administrador (se chegasse à tela): sem + Incluir; lixeira, Selecionar todos e
  //     caixinhas desligados, com "Só administrador"; nada marca nem vai ao servidor.
  {
    const w = mundo({ user: PESSOA })
    const api = w.api
    w.api = (url, opts = {}) => (url === '/api/faturas' && !opts.method ? Promise.resolve(w.dados.map((x) => ({ ...x }))) : api(url, opts))
    const t = await montar(w)
    assert.equal(t.$('[data-acao="incluir"]'), null, 'sem + Incluir')
    assert.equal(t.contador(), '24 faturas · 0 selecionadas')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Só administrador')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    const c = t.linhas()[0].querySelector('input[data-selecionar]')
    assert.equal(c.disabled, true, 'caixinha desligada')
    assert.equal(c.parentElement.title, 'Só administrador', 'com a dica')
    c.click()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '24 faturas · 0 selecionadas', 'nada marca')
    assert.equal(w.lotes.length, 0)
    t.fechar()
  }

  // Limite de 1.000: 1.001 marcadas — a janela avisa e o Excluir não liga; nada vai ao servidor.
  {
    const w = mundo({ user: ADMIN, n: 1001 })
    const t = await montar(w)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 faturas · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover as 1.001 faturas selecionadas?')
    assert.equal(texto(naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(w.lotes.length, 0)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    // Uma a menos (1.000): liga.
    await t.clicar(t.linhas()[0].querySelector('input[data-selecionar]'))
    await t.clicar(t.lixeira())
    assert.equal(naJanela('[data-aviso="limite"]'), null)
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(w.lotes.length, 0, 'Cancelar não chama o servidor')
    t.fechar()
  }

  console.log('ok — faturas (M-575): caixinha na linha e no cartão, recarregar | + Incluir, Selecionar todos | lixeira | 24 faturas; + Incluir abre "Nova fatura"; a linha/cartão edita sem o "remover"; janela com Serviço/Detalhes/Valor/Vencimento, total em R$, aviso do dinheiro e a pergunta de hoje; só as marcadas saem; recusada fica marcada; × e recarregar limpam; só administrador; 403 e 1.001')
})().catch((e) => { console.error(e); process.exit(1) })
