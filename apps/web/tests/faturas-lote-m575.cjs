// Run from apps/web: node tests/faturas-lote-m575.cjs
// M-575 (06/12/2026, pedido do dono, regra 18) na Contas nova (M-727, 10/12/2026): Financeiro ›
// Contas › Pagar inclui e exclui como Estoque › Produtos, pela peça comum da M-550. Barra: … |
// Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | "24 contas · 0 selecionadas" ×.
// Caixinha na 1ª coluna e no canto do cartão (vista estreita): só marca. Clicar na linha/cartão abre
// o "Editar conta a pagar", sem "remover". Tela de risco (dinheiro): a janela lista as marcadas com
// Fornecedor, Parcela, Valor e Vencimento, o total em R$ ("N sem valor"), o aviso do dinheiro, a
// pergunta do "remover" de antes no plural e "Não dá para desfazer."; o Excluir liga ao abrir (sem
// detalhe do servidor). A lixeira manda as marcadas para POST /api/financeiro/contas/pagar/excluir-varios.
// A Pagar aceita valor zero e negativo (crédito), como a Contas a pagar de antes.
//
// Monta o ContasTabela.vue DE VERDADE num DOM do jsdom (com a peça de verdade), com um servidor
// dublê: 24 contas de mentira (12 sem valor, como hoje), nenhuma conta real, nada de rede. Os
// testes do pedido:
//  (a) caixinha em cada linha e em cada cartão; Atualizar | + Incluir; 24;
//  (b) + Incluir abre "Incluir conta a pagar"; criar TESTE conta A (1,00) e B (2,00), 31/12/2030: 26;
//  (c) a linha TESTE abre "Editar conta a pagar" sem "remover"; a caixinha não abre; também no cartão;
//  (d) sem marcadas, lixeira desligada;
//  (e) as 2 TESTE: "26 contas · 2 selecionadas"; a janela com as 2 (Fornecedor, Parcela, Valor,
//      Vencimento), total R$ 3,00, pergunta no plural, aviso, Excluir ligado; Cancelar não apaga;
//  (e2) só a A: "1 selecionada"; "×" limpa; marcar de novo e Atualizar limpa;
//  (f) as 2 TESTE e Excluir: "2 excluídas", saem só elas, 24, as 24 de antes iguais;
//  (g) Selecionar todos: "24 contas · 24 selecionadas"; "×" limpa;
//  (i) sem ser administrador, nada liga (a página: tests/financeiro-contas-m727.cjs);
//  mais: a recusada segue marcada com o motivo; "N sem valor"; com 1, "Remover esta conta?";
//  a rota inteira recusada (403); 1.001 marcadas; nenhum DELETE de uma nem confirm().
// M-1102 (18/12/2026): as colunas da conta completa e a janela com Empresa e Categoria (obrigatórias no Incluir),
// com as listas da GET /api/financeiro/contas/opcoes.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/financeiro/contas/pagar' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'HTMLInputElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: window.localStorage })
// O "remover" de antes perguntava pelo confirm(); a tela não pode chamá-lo.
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
// O Popover do reka-ui: o botão fica, o conteúdo (Layout ▾, Centro de custo ▾) não abre aqui.
const caixaReka = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class }, slots.default?.()) }
const reka = { PopoverRoot: caixaReka, PopoverTrigger: caixaReka, PopoverPortal: caixaReka, PopoverContent: { setup: () => () => null } }
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === 'reka-ui') return reka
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

// O relógio da prévia (300 ms depois da última tecla) fica preso: o teste o dispara na hora certa,
// sem depender da velocidade da máquina. Os outros relógios correm normais.
const relogios = new Map()
let relogioN = 0
const RELOGIO = {
  setTimeout: (fn, ms, ...a) => {
    if (ms !== 300) return setTimeout(fn, ms, ...a)
    const id = `previa-${++relogioN}`
    relogios.set(id, fn)
    return id
  },
  clearTimeout: (id) => { if (!relogios.delete(id)) clearTimeout(id) },
}
const dispararPrevia = () => { const fs = [...relogios.values()]; relogios.clear(); fs.forEach((f) => f()) }

// O mundo de cada montagem (a pessoa e o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  setTimeout: RELOGIO.setTimeout,
  clearTimeout: RELOGIO.clearTimeout,
  useApi: () => ({ api: (...a) => G.api(...a) }),
  // Como o composables/useIsAdmin.ts.
  useIsAdmin: () => Vue.computed(() => G.user.role === 'admin'),
  // Como o composables/useCan.ts (a ContasTabela lê as caixinhas da Pagar/Receber, M-974).
  useCan: (r, a) => Vue.computed(() => G.user.role === 'admin' || G.user.permissions?.[r]?.[a] === true),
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
const { comp: Tabela, fonte } = componente('../components/ContasTabela.vue')

const STUBS = {
  FinanceiroBloquear: componente('../components/FinanceiroBloquear.vue').comp,
  LayoutColunasMenu: componente('../components/LayoutColunasMenu.vue').comp,
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue').comp,
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue').comp,
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue').comp,
  CopiarTexto: componente('../components/CopiarTexto.vue').comp,
  ContaPagoJanela: componente('../components/ContaPagoJanela.vue').comp,
  NuxtLink: { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) },
}

const AVISO = 'Atenção: contas envolvem dinheiro. Confira parceiro, valor e vencimento antes de excluir.'
const SUMIU = 'Conta não encontrada.'

// ---------------------------------------------------------------- o servidor dublê
// 24 contas de mentira (como a produção hoje: 24, 12 sem valor, fornecedor repetido).
const conta = (id, agente, observacao, valor, venc) => ({
  id, tipo: 'pagar', centro_custo_id: null, centro_custo: null, agente_id: `ag-${agente}`, agente, observacao,
  emissao: null, vencimento: venc, valor, parcela: '—', parcela_tipo: 'so_conta', parcela_numero: null, parcela_total: null,
  frequencia: null, grupo_id: null, origem: 'fatura', created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
})
function vinteQuatro(n = 24) {
  return Array.from({ length: n }, (_, i) => {
    const k = String(i + 1).padStart(2, '0')
    // as de número par sem valor (12 de 24); três "hostinguer" com observações diferentes
    const agente = i < 3 ? 'hostinguer' : `fornecedor-de-teste-${k}`
    return conta(`real-${k}`, agente, i < 3 ? `site-${k}.com\noutro-${k}.com` : null, i % 2 ? null : `${i + 1}0.00`, '2027-06-15')
  })
}
const TESTES = ['TESTE conta A', 'TESTE conta B', 'TESTE conta C', 'TESTE conta D', 'TESTE conta E', 'TESTE milhar', 'TESTE sem valor', 'TESTE crédito']

// `recusar`: os fornecedores que o servidor recusa ("outra pessoa já removeu"); `rotaRecusa`: 403.
function mundo({ user, recusar = [], rotaRecusa = null, n = 24 } = {}) {
  const base = '/api/financeiro/contas/pagar'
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
    if (url === `${base}/excluir-varios` && metodo === 'POST') {
      const b = opts.body
      w.lotes.push(JSON.parse(JSON.stringify(b)))
      if (!admin || w.rotaRecusa === 403) throw recusa(403, { code: 'admin_only' })
      if (b.so_conferir) throw recusa(400, 'Esta tela não tem a conferência por item.')
      if (b.ids.length > 1000) return { excluidos: [], recusados: b.ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
      const excluidos = []
      const recusados = []
      for (const id of b.ids) {
        const x = w.dados.find((y) => y.id === id)
        if (!x || w.recusar.has(x.agente)) recusados.push({ id, nome: x ? x.agente : id, motivo: SUMIU })
        else {
          w.dados = w.dados.filter((y) => y.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    if (!admin) throw recusa(403, { code: 'admin_only' })
    // M-1120: a Pagar pede o Centro de custo no Incluir.
    if (url === '/api/centros-custo' && metodo === 'GET') return [{ id: 'cc-1', nome: 'centro falso' }]
    if (url === '/api/financeiro/contas/opcoes' && metodo === 'GET') {
      return {
        empresas: [{ id: 'emp-1', nome: 'empresa falsa' }],
        // M-1116: a aba escolhe pelo "Aparece em" do tipo da categoria (vem do servidor).
        categorias: [{ id: 'cat-1', nome: 'Despesa falsa', grupo_id: null, aparece_em: 'pagar' }],
        contas_financeiras: [],
        parceiros: ['hostinguer', ...TESTES].map((nome) => ({ id: `ag-${nome}`, nome, modelo_categoria_id: null })),
      }
    }
    if (url === `${base}/previa` && metodo === 'POST') return [{ parcela: '—', vencimento: opts.body.vencimento, valor: opts.body.valor }]
    if (url === base && metodo === 'GET') return w.dados.map((x) => ({ ...x }))
    if (url === base && metodo === 'POST') {
      const b = opts.body
      const nova = conta(`nova-${++w.novas}`, b.agente_id.replace(/^ag-/, ''), b.observacao, b.valor, b.vencimento)
      nova.origem = null
      w.dados.push(nova)
      return [{ ...nova }]
    }
    const m = new RegExp(`^${base}/([^/]+)$`).exec(url)
    if (m && metodo === 'PATCH') {
      const x = w.dados.find((y) => y.id === m[1])
      Object.assign(x, opts.body)
      return { ...x }
    }
    if (m && metodo === 'DELETE') throw new Error('a tela não usa o DELETE de uma conta')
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
  const app = Vue.createApp({ render: () => Vue.h(Tabela, { tipo: 'pagar' }) })
  const avisos = []
  app.config.warnHandler = (msg) => avisos.push(msg)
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
  // As linhas da tabela (a caixinha na 1ª coluna; o Fornecedor na 3ª, depois do Centro de custo)
  // e os cartões (vista estreita).
  const linhas = () => $$('table.tabela-padrao tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  const agenteDa = (tr) => texto(tr.querySelector('[data-coluna="agente"]'))
  const linha = (agente) => linhas().find((tr) => agenteDa(tr) === agente)
  const caixa = (agente) => linha(agente)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const cartoes = () => $$('[data-cartao]')
  const cartao = (agente) => cartoes().find((c) => texto(c.querySelector('[data-campo="agente"] span:last-child')) === agente)
  const marcadas = () => linhas().filter((tr) => tr.querySelector('input[data-selecionar]').checked).map(agenteDa)
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const modal = (titulo) => [...el.querySelectorAll('[data-janela="conta"] h3')].find((h) => texto(h) === titulo)?.closest('[data-janela="conta"]') ?? null
  const botao = (raiz, t) => [...raiz.querySelectorAll('button')].find((b) => texto(b) === t)
  const digitar = async (s, valor) => {
    s.value = valor
    s.dispatchEvent(new window.Event(s.tagName === 'SELECT' ? 'change' : 'input'))
    await esperar()
  }
  // + Incluir → a janela "Incluir conta a pagar" → Lançar.
  const criar = async (agente, valor, venc = '2030-12-31') => {
    await clicar('[data-acao="incluir"]')
    const m = modal('Incluir conta a pagar')
    assert.ok(m, 'a janela "Incluir conta a pagar" abriu')
    await digitar(m.querySelector('[data-campo="company_id"]'), 'emp-1')
    await digitar(m.querySelector('[data-campo="agente_id"]'), `ag-${agente}`)
    await digitar(m.querySelector('[data-campo="categoria_id"]'), 'cat-1')
    await digitar(m.querySelector('[data-campo="centro_custo_id"]'), 'cc-1')
    if (valor != null) await digitar(m.querySelector('[data-campo="valor"]'), valor)
    await digitar(m.querySelector('[data-campo="vencimento"]'), venc)
    // O Lançar espera a lista que será lançada (300 ms depois da última tecla): antes dela, o
    // clique não lança nada.
    const lancar = m.querySelector('[data-acao="salvar"]')
    assert.ok(lancar.disabled, 'o Lançar espera a lista')
    await clicar(lancar)
    assert.ok(modal('Incluir conta a pagar'), 'antes da lista, nada é lançado')
    dispararPrevia()
    await esperar()
    assert.ok(!lancar.disabled, 'com a lista na tela, o Lançar liga')
    await clicar(lancar)
    assert.equal(modal('Incluir conta a pagar'), null, 'a janela fechou')
  }
  return {
    el, $, $$, clicar, linhas, linha, caixa, cartoes, cartao, marcadas, contador, lixeira, modal, botao, digitar, criar, avisos,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, agentes) => { for (const a of agentes) await t.clicar(t.caixa(a)) }
const testes = (w) => w.dados.filter((x) => String(x.agente).startsWith('TESTE'))
const linhasDaJanela = () => [...naJanela('[data-contas-janela]').querySelectorAll('tbody tr')].map((tr) => [...tr.children].map(texto))

const ADMIN = { id: 'u-adm', role: 'admin', email: 'adm@teste', permissions: {} }
const PESSOA = { id: 'u-pessoa', role: 'user', email: 'pessoa@teste', permissions: { nf_faturador: { view: true, edit: true, delete: true } } }

;(async () => {
  // ---------------------------------------------------------------- o código
  // 15/12/2026: o único DELETE é o que desfaz o Pago.
  assert.equal((fonte.match(/method: 'DELETE'/g) || []).length, 1)
  assert.match(fonte, /const url = `\$\{base\}\/\$\{c\.id\}\/pago`[\s\S]{0,220}method: 'DELETE'/, 'a tela não chama o DELETE de uma conta')
  assert.doesNotMatch(fonte, /confirm\(/, 'sem confirm()')
  assert.ok(fonte.includes('const AVISO_DINHEIRO = `Atenção: contas envolvem dinheiro. Confira ${aba.agente.toLowerCase()}, valor e vencimento antes de excluir.`'), 'o aviso da janela')
  for (const t of [AVISO, 'Remover esta conta?', 'Remover as 2 contas selecionadas?', 'Não dá para desfazer.']) assert.doesNotMatch(t, /bling/i, 'texto sem citar o Bling')
  assert.ok(fonte.includes('<SelecaoLoteCaixa :selecao="selecao" :item="c" />'), 'a caixinha da linha')
  assert.ok(fonte.includes('<SelecaoLoteCaixa :selecao="selecao" :item="c" canto />'), 'a caixinha no canto do cartão')

  // (a) caixinha em cada linha e cartão; Atualizar | + Incluir | a peça; 24.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const barra = t.$('[data-barra-contas]')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da barra do molde')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(barra.lastElementChild, t.$('[data-selecao]'), 'a peça por último')
    assert.equal(t.$('[data-acao="bloquear"]'), null, 'sem o Bloquear da senha extra (M-727)')
    const peca = t.$('[data-selecao]')
    assert.match(peca.className, /\bml-auto\b/, 'a peça à direita')
    assert.deepEqual(
      [...peca.children].map((c) => (c.matches('label') ? texto(c) : c.getAttribute('data-acao') || (c.matches('[data-contador]') ? 'contador' : null))).filter(Boolean),
      ['Selecionar todos', 'excluir-selecionados', 'contador'],
      'Selecionar todos | lixeira | contador (sem extras)',
    )
    assert.equal(t.contador(), '24 contas · 0 selecionadas')
    assert.equal(t.linhas().length, 24)
    // As colunas, depois da caixinha (cabeçalho vazio).
    const ths = t.$$('table.tabela-padrao thead th')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção')
    assert.equal(texto(ths[0]), '', 'cabeçalho vazio')
    // M-1120: a Pagar sem a coluna Categoria.
    assert.deepEqual(ths.slice(1).map(texto), ['Empresa', 'Centro de custo', 'Parceiro', 'PIX / conta', 'Histórico', 'Nº do documento', 'Emissão', 'Mês de referência', 'Vencimento', 'Valor', 'Parcela', 'Situação', 'Origem', 'Pago'])
    assert.match(ths[4].className, /\btext-left\b/, 'o Parceiro à esquerda')
    assert.ok(t.linhas().every((tr) => tr.children[0].querySelector('input[data-selecionar]')), 'uma caixinha por linha')
    // "—" sem valor; 12 de 24 sem valor.
    assert.equal(t.linhas().filter((tr) => texto(tr.querySelector('[data-coluna="valor"]')) === '—').length, 12)
    // (a) na vista estreita: uma caixinha no canto de cima à esquerda de cada cartão.
    assert.equal(t.cartoes().length, 24)
    for (const c of t.cartoes()) {
      assert.match(c.className, /\brelative\b/, 'o cartão segura a caixinha do canto')
      const cx = c.querySelector(':scope > [data-caixa-selecao]')
      assert.ok(cx, 'caixinha no cartão')
      assert.match(cx.className, /\babsolute left-2 top-2\b/, 'no canto de cima à esquerda')
      assert.doesNotMatch(c.className, /\bspace-y-/, 'o cartão sem space-y (a caixinha é o 1º filho)')
      const miolo = c.querySelector(':scope > [data-cartao-miolo]')
      assert.ok(miolo && cx.nextElementSibling === miolo && miolo.nextElementSibling === null, 'caixinha + o miolo')
      assert.match(miolo.className, /\bgap-y-1\b/, 'espaçamento entre os campos visíveis do cartão')
    }
    assert.equal(t.lixeira().disabled, true, '(d) sem marcadas, lixeira desligada')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, false)
    assert.deepEqual(t.avisos, [])
    t.fechar()
  }

  // A tabela e os cartões respeitam a ordem e a visibilidade gravadas neste navegador.
  localStorage.setItem('financeiro.contas.pagar.colunasOrdem', JSON.stringify(['valor', 'agente', 'centro', 'observacao', 'emissao', 'vencimento', 'parcela']))
  localStorage.setItem('financeiro.contas.pagar.colunasOcultas', 'observacao,emissao,centro')
  {
    const t = await montar(mundo({ user: ADMIN, n: 1 }))
    const ths = t.$$('table.tabela-padrao thead th')
    // M-1102: as colunas novas entram no lugar da fábrica (Empresa no começo; Nº do documento depois do
    // Histórico; Mês de referência depois da Emissão; Situação e Origem depois da Parcela). M-1120: a Categoria saiu.
    assert.deepEqual(ths.map(texto), ['', 'Empresa', 'Valor', 'Parceiro', 'PIX / conta', 'Nº do documento', 'Mês de referência', 'Vencimento', 'Parcela', 'Situação', 'Origem', 'Pago'])
    const visiveis = ['empresa', 'valor', 'agente', 'pagamento', 'documento', 'competencia', 'vencimento', 'parcela', 'situacao', 'origem', 'pago']
    assert.deepEqual(ths.slice(1).map((th) => th.dataset.ordemTh), visiveis)
    assert.equal(texto(t.linhas()[0].children[2]), '10,00')
    assert.deepEqual([...t.cartoes()[0].querySelectorAll('[data-campo]')].map((el) => el.dataset.campo), visiveis)
    t.fechar()
  }
  localStorage.clear()

  // Preserva os centavos em reais e uma mudança simultânea em outro campo; zero e negativo
  // (crédito) passam, como na Contas a pagar de antes.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.criar('TESTE milhar', '1.234,56')
    const nova = testes(w)[0]
    assert.equal(nova.valor, '1234.56')
    await t.clicar(t.linha('TESTE milhar').querySelector('[data-coluna="agente"]'))
    const ed = t.modal('Editar conta a pagar')
    const campoValor = ed.querySelector('[data-campo="valor"]')
    assert.equal(campoValor.value, '1.234,56', 'o valor em reais na janela')
    await t.digitar(campoValor, 'valor inválido')
    await t.clicar(ed.querySelector('[data-acao="salvar"]'))
    assert.ok(t.modal('Editar conta a pagar'))
    assert.match(texto(ed.querySelector('[data-erro-janela]')), /Valor inválido/)
    assert.equal(w.chamadas.filter(([metodo]) => metodo === 'PATCH').length, 0)
    nova.observacao = 'Mudada por outra pessoa'
    await t.digitar(campoValor, '0,00')
    await t.clicar(ed.querySelector('[data-acao="salvar"]'))
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PATCH').map(([, u, b]) => [u, b]), [['/api/financeiro/contas/pagar/nova-1', { valor: '0.00' }]])
    assert.equal(nova.valor, '0.00')
    assert.equal(nova.observacao, 'Mudada por outra pessoa')
    await t.criar('TESTE sem valor', null)
    assert.equal(testes(w)[1].valor, null)
    await t.criar('TESTE crédito', '-14,10')
    assert.equal(testes(w)[2].valor, '-14.10')
    assert.equal(texto(t.linha('TESTE crédito').querySelector('[data-coluna="valor"]')), '-14,10')
    t.fechar()
  }

  // (b)–(f) com as TESTE criadas pela tela.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)

    // (b) + Incluir abre "Incluir conta a pagar"; TESTE conta A (1,00) e B (2,00): 26.
    await t.criar('TESTE conta A', '1,00')
    await t.criar('TESTE conta B', '2,00')
    const posts = w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/financeiro/contas/pagar')
    assert.deepEqual(posts.map(([, , b]) => [b.agente_id, b.valor, b.vencimento, b.repeticao]), [
      ['ag-TESTE conta A', '1.00', '2030-12-31', undefined],
      ['ag-TESTE conta B', '2.00', '2030-12-31', undefined],
    ], 'Só conta: sem Repetição')
    assert.equal(t.contador(), '26 contas · 0 selecionadas', 'o contador subiu 2')

    // (c) a linha TESTE abre "Editar conta a pagar" sem "remover"; a caixinha não abre.
    await t.clicar(t.linha('TESTE conta A').querySelector('[data-coluna="agente"]'))
    const ed = t.modal('Editar conta a pagar')
    assert.ok(ed, 'a linha abre "Editar conta a pagar"')
    const botoes = [...ed.querySelectorAll('button')].map(texto)
    assert.ok(!botoes.some((b) => /remover|excluir/i.test(b)), `sem o "remover": ${botoes}`)
    assert.ok(botoes.includes('Salvar') && botoes.includes('Cancelar'), 'Salvar e Cancelar')
    assert.equal(ed.querySelectorAll('input, textarea, select').length, 11, 'Empresa, Parceiro, Categoria, Centro de custo, Valor, Nº do documento, Emissão, Mês de referência, Vencimento, Conta financeira prevista e Histórico')
    assert.equal(ed.querySelector('[data-repeticao]'), null, 'editar não mexe na Repetição')
    await t.digitar(ed.querySelector('[data-campo="observacao"]'), 'nota')
    await t.clicar(ed.querySelector('[data-acao="salvar"]'))
    const patch = w.chamadas.filter(([m]) => m === 'PATCH')
    assert.deepEqual(patch.map(([, u, b]) => [u, b]), [['/api/financeiro/contas/pagar/nova-1', { observacao: 'nota' }]], 'só o que mudou')
    assert.equal(t.modal('Editar conta a pagar'), null)
    await t.clicar(t.caixa('TESTE conta A'))
    assert.equal(t.modal('Editar conta a pagar'), null, 'a caixinha não abre a janela')
    assert.deepEqual(t.marcadas(), ['TESTE conta A'])
    await t.clicar(t.caixa('TESTE conta A'))
    // (c) na vista estreita: o cartão abre, a caixinha do canto não.
    await t.clicar(t.cartao('TESTE conta B').querySelector('[data-cartao-miolo]'))
    const edCartao = t.modal('Editar conta a pagar')
    assert.ok(edCartao, 'o cartão abre "Editar conta a pagar"')
    await t.clicar(t.botao(edCartao, 'Cancelar'))
    await t.clicar(t.cartao('TESTE conta B').querySelector('[data-caixa-selecao] input'))
    assert.equal(t.modal('Editar conta a pagar'), null, 'a caixinha do cartão não abre a janela')
    assert.deepEqual(t.marcadas(), ['TESTE conta B'], 'marca a mesma conta da tabela')
    await t.clicar(t.cartao('TESTE conta B').querySelector('[data-caixa-selecao] input'))
    assert.deepEqual(t.marcadas(), [])

    // (d) sem marcadas, lixeira desligada.
    assert.equal(t.lixeira().disabled, true)

    // (e2) só a A: singular; "×" limpa; marcar de novo e Atualizar limpa.
    await marcar(t, ['TESTE conta A'])
    assert.equal(t.contador(), '26 contas · 1 selecionada')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover esta conta?')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(janela(), null, 'o × não abre a janela')
    assert.equal(t.contador(), '26 contas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    await marcar(t, ['TESTE conta A'])
    const gets = () => w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/financeiro/contas/pagar').length
    const getsAntes = gets()
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(gets(), getsAntes + 1, 'relê')
    assert.equal(t.contador(), '26 contas · 0 selecionadas', 'Atualizar limpa')

    // (e) as 2 TESTE: "2 selecionadas"; a janela com as 2, total R$ 3,00, pergunta no plural,
    //     aviso, "Não dá para desfazer." e Excluir ligado. Cancelar não apaga.
    await marcar(t, ['TESTE conta A', 'TESTE conta B'])
    assert.equal(t.contador(), '26 contas · 2 selecionadas')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover as 2 contas selecionadas?')
    assert.equal(naJanela('[data-lista-selecao]'), null, 'a lista da peça dá lugar à tabela da tela')
    assert.deepEqual([...janela().querySelectorAll('[data-contas-janela] thead th')].map(texto), ['Parceiro', 'Parcela', 'Valor', 'Vencimento'])
    assert.deepEqual(linhasDaJanela(), [['TESTE conta A', '—', '1,00', '31/12/2030'], ['TESTE conta B', '—', '2,00', '31/12/2030']])
    assert.equal(texto(naJanela('[data-texto="total"]')), 'Total: R$ 3,00')
    assert.equal(texto(naJanela('[data-aviso="dinheiro"]')), AVISO)
    assert.match(naJanela('[data-aviso="dinheiro"]').className, /\bborder-destructive\/50\b.*\btext-destructive\b/, 'o aviso em destaque')
    assert.equal(texto(naJanela('[data-aviso="sem-desfazer"]')), 'Não dá para desfazer.')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null, 'sem conferência no servidor')
    const excluir = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(excluir), 'Excluir')
    assert.equal(excluir.disabled, false, 'o Excluir liga assim que a janela abre')
    assert.equal(w.lotes.length, 0, 'abrir a janela não chama o servidor')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(w.lotes.length, 0, 'Cancelar não chama o servidor')
    assert.equal(testes(w).length, 2, 'Cancelar não apaga')
    assert.equal(t.contador(), '26 contas · 2 selecionadas', 'e as marcadas seguem marcadas')

    // (e2) a conta que nasceu de outra tela: a janela avisa que o que entrou nela fica livre de novo.
    assert.equal(naJanela('[data-aviso="libera"]'), null)
    const comOrigem = async (...origens) => {
      testes(w).forEach((c, i) => { c.origem = origens[i] ?? null })
      await t.clicar('[data-acao="atualizar"]')
      await marcar(t, ['TESTE conta A', 'TESTE conta B'])
      await t.clicar(t.lixeira())
      const aviso = naJanela('[data-aviso="libera"]')
      await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
      return aviso && texto(aviso)
    }
    const FIM = 'ficam livres para entrar em outra conta. Se esta já foi paga, não exclua (daria para pagar de novo): feche e clique em Pago.'
    assert.equal(await comOrigem('manutencao', 'fatura'), `Ao excluir, as peças da Manutenção ${FIM}`)
    assert.equal(await comOrigem('conferencia', 'manutencao'), `Ao excluir, as peças da Manutenção e os envios da Conferência ${FIM}`)
    assert.equal(await comOrigem('devolucao'), `Ao excluir, os pedidos da Devolução ${FIM}`)
    assert.equal(await comOrigem('fatura', 'importacao_lote:abc'), null, 'a conta comum segue sem o aviso')
    assert.equal(await comOrigem(), null)

    // (f) as 2 TESTE e Excluir: "2 excluídas"; saem só elas; 24; as 24 de antes iguais.
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes, [{ ids: ['nova-1', 'nova-2'], confirmados: [], vistos: {} }], 'só as duas marcadas e listadas')
    assert.equal(janela(), null, 'a janela fechou')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.contador(), '24 contas · 0 selecionadas')
    assert.equal(testes(w).length, 0)
    assert.equal(JSON.stringify(w.dados), w.reaisAntes, 'as 24 de antes iguais')
    assert.equal(t.linhas().length, 24)

    // A recusada segue marcada, com o motivo; "N sem valor" no total.
    await t.criar('TESTE conta C', '5,50')
    await t.criar('TESTE conta D', null)
    await t.criar('TESTE conta E', '0,25')
    w.recusar.add('TESTE conta D')
    await marcar(t, ['TESTE conta C', 'TESTE conta D', 'TESTE conta E'])
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover as 3 contas selecionadas?')
    assert.deepEqual(linhasDaJanela().map((l) => l[2]), ['5,50', '—', '0,25'], 'sem valor = "—"')
    assert.equal(texto(naJanela('[data-texto="total"]')), 'Total: R$ 5,75 · 1 sem valor', 'sem valor conta zero')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas; 1 recusada:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [`TESTE conta D · 31/12/2030: ${SUMIU}`])
    assert.deepEqual(t.marcadas(), ['TESTE conta D'], 'a recusada segue marcada')
    assert.equal(t.contador(), '25 contas · 1 selecionada')
    // Limpeza do teste: sem a recusa, ela sai.
    w.recusar.clear()
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(testes(w).length, 0, 'nenhuma TESTE ficou')
    assert.equal(JSON.stringify(w.dados), w.reaisAntes, 'as 24 de antes iguais')
    assert.ok(!w.chamadas.some(([m]) => m === 'DELETE'), 'nenhum DELETE de uma conta')
    assert.equal(confirms, 0, 'nenhum confirm()')
    assert.deepEqual(t.avisos, [])
    t.fechar()
  }

  // (g) Selecionar todos só para conferir; "×" limpa logo depois. Nenhuma exclusão.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '24 contas · 24 selecionadas')
    assert.equal(t.lixeira().disabled, false, 'a lixeira liga')
    // A janela de todas: o total das 12 com valor e "12 sem valor" (só olhar; Cancelar).
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover as 24 contas selecionadas?')
    assert.equal(linhasDaJanela().length, 24)
    assert.equal(texto(naJanela('[data-texto="total"]')), 'Total: R$ 1.440,00 · 12 sem valor')
    assert.deepEqual(linhasDaJanela()[0], ['hostinguer', '—', '10,00', '15/06/2027'])
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(janela(), null)
    assert.equal(t.contador(), '24 contas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(w.lotes.length, 0, 'nenhuma exclusão')
    assert.equal(JSON.stringify(w.dados), w.reaisAntes)
    t.fechar()
    // O singular do total.
    const t1 = await montar(mundo({ user: ADMIN, n: 1 }))
    assert.equal(t1.contador(), '1 conta · 0 selecionadas')
    t1.fechar()
  }

  // A rota inteira recusada (a pessoa deixou de ser administradora com a tela aberta): nada sai e
  // todas seguem marcadas, com o motivo.
  {
    const w = mundo({ user: ADMIN, rotaRecusa: 403 })
    const t = await montar(w)
    await marcar(t, ['fornecedor-de-teste-04', 'fornecedor-de-teste-05'])
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [
      'fornecedor-de-teste-04 · 15/06/2027: Só administrador.',
      'fornecedor-de-teste-05 · 15/06/2027: Só administrador.',
    ])
    assert.deepEqual(t.marcadas(), ['fornecedor-de-teste-04', 'fornecedor-de-teste-05'], 'seguem marcadas')
    assert.equal(JSON.stringify(w.dados), w.reaisAntes)
    t.fechar()
  }

  // (i) sem as caixinhas da Pagar (M-974: Editar e Excluir pelo grupo; se chegasse à tela só com o Ver):
  //     + Incluir, lixeira, Selecionar todos e caixinhas desligados, com "Sem permissão"; a linha não
  //     abre; nada vai ao servidor.
  {
    const w = mundo({ user: PESSOA })
    const api = w.api
    w.api = (url, opts = {}) => (url === '/api/financeiro/contas/pagar' && !opts.method ? Promise.resolve(w.dados.map((x) => ({ ...x }))) : api(url, opts))
    const t = await montar(w)
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.disabled, true, '+ Incluir desligado')
    assert.equal(incluir.title, 'Sem permissão')
    assert.equal(t.contador(), '24 contas · 0 selecionadas')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Sem permissão')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    const c = t.linhas()[0].querySelector('input[data-selecionar]')
    assert.equal(c.disabled, true, 'caixinha desligada')
    assert.equal(c.parentElement.title, 'Sem permissão', 'com a dica')
    c.click()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '24 contas · 0 selecionadas', 'nada marca')
    await t.clicar(t.linhas()[0].querySelector('[data-coluna="agente"]'))
    assert.equal(t.$('[data-janela="conta"]'), null, 'a linha não abre')
    assert.equal(w.lotes.length, 0)
    t.fechar()
  }

  // Limite de 1.000: 1.001 marcadas — a janela avisa e o Excluir não liga; nada vai ao servidor.
  {
    const w = mundo({ user: ADMIN, n: 1001 })
    const t = await montar(w)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 contas · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Remover as 1.001 contas selecionadas?')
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

  console.log('ok — contas a pagar (M-575 na M-727): caixinha na linha e no cartão, Atualizar | + Incluir, Selecionar todos | lixeira | 24 contas; + Incluir abre "Incluir conta a pagar"; a linha/cartão edita sem o "remover"; janela com Fornecedor/Parcela/Valor/Vencimento, total em R$, aviso do dinheiro e a pergunta; só as marcadas saem; recusada fica marcada; × e Atualizar limpam; zero e crédito passam; só administrador; 403 e 1.001')
})().catch((e) => { console.error(e); process.exit(1) })
