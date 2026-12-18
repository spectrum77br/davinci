// Run from apps/web: node tests/chamados-tela-m821.cjs
// M-821 (12/12/2026, dono pelo Harry): a tela NOVA de Pós-venda › Chamados. Monta o
// ChamadosPainel.vue DE VERDADE (jsdom, com a conversa e a peça de seleção de verdade, servidor dublê,
// nada de rede) e confere o que o texto pede:
//  (a) 11 colunas, nesta ordem, sem cores; Status só Humano/Robô/Plataforma/Encerrado ('concluido'
//      também é "Encerrado"); nenhum "Concluído" na tela; nada de Revisão (sem /revisao, sem /dias);
//  (b) Status ▾ abre com os 3 (mostrar=abertos); marcar Encerrado → mostrar=todos; com ?search=, os 4;
//      a barra na ordem da Financeiro › Contas; o Origem ▾ manda origens=;
//  (c) a caixinha "Marcados para encerrar (N)": só admin e só com N > 0; marcada, mostra só eles;
//  (d) clique na linha: a conversa INTEIRA (só na_conversa), a mais nova em cima, "dd/mm/aaaa hh:mm |
//      Robô / Humano (nome) / Plataforma"; Protocolo e Canal corrigíveis (PATCH);
//  (e) Instrução pro robô: só POST /instrucao, sem marcar Revisar;
//  (f) Encerrar (quem encerra e o chamado aberto): a janela "Encerrar chamado" sem valor e sem situação
//      obrigatórios → POST /resolver com valor null e situação null; o toast "Chamado encerrado";
//      Reabrir só no encerrado de vez; quem tem equipe não vê o Encerrar;
//  (g) os props do item 5 (Gerente, M-823): origens fixas (sem Origem ▾; com uma, sem a coluna
//      Origem), modo 'gerente' (sem cabeçalho e sem a aba IA), origensAbrir (uma = fixa; várias = só elas);
//  (h) com mais de 500, o aviso das páginas; o "Bling" da tela virou "pedido".
process.env.TZ = 'America/Sao_Paulo'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/chamados' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame', 'localStorage', 'Document', 'ShadowRoot', 'HTMLInputElement', 'HTMLSelectElement']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const casca = { setup: (_p, { slots }) => () => Vue.h('div', slots.default?.()) }
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return new Proxy({}, { get: () => casca })
  if (nome === 'vue') return Vue
  if (nome.endsWith('.css')) return {}
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}

let G = null
const AUTO = {
  ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
  onBeforeUnmount: Vue.onBeforeUnmount, onMounted: Vue.onMounted,
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useToasts: () => ({
    push: (t) => G.toasts.push(t), success: (t, l) => G.toasts.push({ kind: 'success', title: t, lines: l }),
    error: (t, l) => G.toasts.push({ kind: 'error', title: t, lines: l }), warning() {}, info() {},
  }),
  useAuthStore: () => ({ user: G.user }),
  useCan: (r, a) => Vue.computed(() => G.user?.role === 'admin' || G.user?.permissions?.[r]?.[a] === true),
  useRoute: () => (G.rota ??= { query: G.query || {} }),
  // M-830: a aba do administrador vai para o endereço (router.replace); guarda o que foi pedido e troca o endereço.
  useRouter: () => ({ replace: async (to) => { (G.trocas ??= []).push(JSON.parse(JSON.stringify(to))); G.rota.query = to.query } }),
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
const { comp: Painel, fonte: fontePainel } = componente('../components/ChamadosPainel.vue')
const { comp: Conversa, fonte: fonteConversa } = componente('../components/ChamadoConversa.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')
const tela = requerer('~/lib/chamadosTela')

const nada = { render: () => null }
const STUBS = {
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  NuxtLink: { props: ['to'], setup: (_p, { slots, attrs }) => () => Vue.h('a', attrs, slots.default?.()) },
  ChamadoServidor: nada, InformarThreemaModal: nada, ObservacaoPopover: nada, LayoutColunasMenu: nada,
  ChamadosIa: { render: () => Vue.h('div', { 'data-aba-ia': '' }) },
  // M-830: o Gerente da Chamados (o GerenteArea de verdade tem o teste dele): mostra o que a aba passa.
  GerenteArea: { props: ['area', 'aba'], setup: (p, { attrs }) => () => Vue.h('div', { ...attrs, 'data-gerente-dubla': '', 'data-area': p.area, 'data-sub-aba': p.aba }) },
  AtendimentoIconePlataforma: { props: ['plataforma', 'tamanho', 'decorativo'], setup: (p) => () => Vue.h('i', { 'data-icone-plataforma': p.plataforma }) },
  ChamadoConversa: Conversa, SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado,
}

// ---------------------------------------------------------------- o servidor dublê (dados inventados)
function linhaChamado(id, o) {
  return {
    id, data: '2026-12-01', pedido_bling: null, pedido_marketplace: null, plataforma: 'shopee', conta: 'Teste',
    conta_nome: null, conta_arquivada: false, cliente: null, mensagens_conversa: 0, ultima_acao_quem: null,
    produto: 'produto de teste', sku: 'zz-teste', status_bling: 'Problemas', status_bling_atual: 'Problemas',
    origem: 'devolucao', origem_ref: null, chamado: null, chamado_url: null, canal: 'manual', chamado_de_tela: false,
    leitura_robo_at: null, alterar_status_bling: null, valor_recuperado: null, valor_sugerido: null, auto_ligada: false, auto_dias: null,
    auto_mensagem: null, auto_ultimo_envio_at: null, auto_proximo_envio_at: null, resolvido: false, resolvido_at: null,
    observacao: null, created_at: '2026-12-01T12:00:00Z', updated_at: '2026-12-01T12:00:00Z', mensagens_total: 0,
    ultima_mensagem_at: null, status_plataforma: null, status_plataforma_at: null, status_aba: 'analise_humano',
    status_aba_at: null, ultima_resposta_at: null, ultima_resposta_direcao: null, ultima_resposta_autor: null, anexos_auto: [],
    revisao_estado: 'falta', revisao_tipo: null, revisao_ate: null, revisao_motivo: null, revisao_por_nome: null,
    ...o,
  }
}
const MSGS = [
  { id: 'm1', direcao: 'recebida', tipo: 'resposta', texto: 'O comprador abriu a reclamação.', autor_nome: 'monitor', created_at: '2026-12-02T13:00:00Z', quem: 'plataforma', na_conversa: true, status: 'registrada', anexos: [] },
  { id: 'm2', direcao: 'enviada', tipo: 'replica', texto: 'Enviamos as fotos do produto.', autor_nome: 'Ana', created_at: '2026-12-03T14:30:00Z', quem: 'humano', na_conversa: true, status: 'enviada', anexos: [] },
  { id: 'm3', direcao: 'interna', tipo: 'instrucao', texto: 'abra disputa', autor_nome: 'Ana', created_at: '2026-12-03T15:00:00Z', quem: 'humano', na_conversa: false, status: 'registrada', anexos: [] },
  { id: 'm4', direcao: 'enviada', tipo: 'replica', texto: 'Seguimos aguardando a análise.', autor_nome: 'IA de Chamado', created_at: '2026-12-04T10:05:00Z', quem: 'robo', na_conversa: true, status: 'enviada', anexos: [] },
]
function mundo({ user, total = null, query = null, podeEncerrar = null } = {}) {
  const w = {
    user,
    query,
    toasts: [],
    chamadas: [],
    chamados: [
      linhaChamado('c1', { pedido_bling: '900001', pedido_marketplace: '2512010001ABC', chamado: 'P1', conta: 'Loja Antiga', conta_nome: 'Loja Nova', cliente: 'Maria Silva', mensagens_conversa: 3, mensagens_total: 4, ultima_acao_at: '2026-12-04T10:05:00Z', ultima_acao_quem: 'robo', status_aba: 'analise_robo', plataforma: 'ml', revisao_tipo: 'encerrar' }),
      linhaChamado('c2', { pedido_bling: '900002', pedido_marketplace: 'MKT2', chamado: 'P2', conta_nome: 'Loja Parada', conta_arquivada: true, origem: 'logistica', status_aba: 'aguard_plataforma' }),
      linhaChamado('c3', { pedido_marketplace: 'MKT3', origem: 'estoque', status_aba: 'analise_humano', status_bling: null, status_bling_atual: null }),
      linhaChamado('c4', { pedido_bling: '900004', pedido_marketplace: 'MKT4', status_aba: 'encerrado', status_aba_motivo: 'plataforma encerrou: ganhamos', valor_sugerido: '120.00' }),
      linhaChamado('c5', { pedido_bling: '900005', pedido_marketplace: 'MKT5', status_aba: 'concluido', resolvido: true, resolvido_at: '2026-12-05T18:00:00Z' }),
    ],
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    if (url.startsWith('/api/chamados?')) {
      const q = new URLSearchParams(url.split('?')[1])
      const mostrar = q.get('mostrar')
      const origens = q.has('origens') ? q.get('origens').split(',').filter(Boolean) : null
      const items = w.chamados.filter((c) => (mostrar === 'todos' || (mostrar === 'resolvidos' ? c.resolvido : !c.resolvido))
        && (!origens || origens.includes(c.origem)) && (!q.get('plataforma') || c.plataforma === q.get('plataforma')))
      const totais = {}
      for (const c of items) totais[c.plataforma] = (totais[c.plataforma] || 0) + 1
      return { items, total: total ?? items.length, limit: 500, offset: 0, plataformas: Object.keys(totais), plataforma_totais: totais, contas: ['Loja Antiga', 'Teste'], pode_encerrar: podeEncerrar ?? user.role === 'admin' }
    }
    if (url === '/api/chamados/situacoes') return { nomes: ['Em aberto', 'Resolvido', 'Cancelado'] }
    if (/^\/api\/chamados\/[^/]+\/mensagens$/.test(url)) return url.includes('/c1/') ? MSGS : []
    if (/^\/api\/chamados\/[^/]+\/emails$/.test(url)) return { total: 0, ocultos: 0, itens: [] }
    let m = /^\/api\/chamados\/([^/?]+)$/.exec(url)
    if (m && metodo === 'PATCH') {
      const c = w.chamados.find((x) => x.id === decodeURIComponent(m[1]))
      Object.assign(c, opts.body)
      return { ...c }
    }
    m = /^\/api\/chamados\/([^/]+)\/instrucao$/.exec(url)
    if (m && metodo === 'POST') {
      const c = w.chamados.find((x) => x.id === m[1])
      c.instrucao_pendente = opts.body.texto
      return { ...c }
    }
    m = /^\/api\/chamados\/([^/]+)\/resolver$/.exec(url)
    if (m && metodo === 'POST') {
      if (user.role !== 'admin') throw recusa(403, { code: 'chamado_encerrar_so_sem_equipe', message: 'Quem tem equipe não encerra.' })
      const c = w.chamados.find((x) => x.id === m[1])
      c.resolvido = !!opts.body.resolvido
      if (c.resolvido) { c.status_aba = 'concluido'; c.valor_recuperado = opts.body.valor_recuperado } else c.status_aba = 'analise_humano'
      return { ...c }
    }
    if (url === '/api/chamados/pedido-lookup?pedido=900009') {
      return { data: '2026-12-10', pedido_bling: '900009', pedido_marketplace: 'MKT9', plataforma: 'shopee', conta: 'Teste', produto: 'x', sku: 'y', status_bling: 'Em aberto' }
    }
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
async function montar(w, props = {}) {
  G = w
  localStorage.clear()
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Painel, props) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s) || document.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const trocar = async (alvo, valor, evento = 'change') => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.value = valor
    no.dispatchEvent(new window.Event(evento))
    await esperar()
  }
  return {
    el, $, $$, clicar, trocar,
    linhas: () => $$('tbody tr[id^="chamado-"]').map((tr) => tr.id.slice(8)),
    linha: (id) => $(`#chamado-${id}`),
    celula: (id, col) => $(`#chamado-${id} td[data-coluna="${col}"]`),
    pedidosLista: () => w.chamadas.filter(([m, u]) => m === 'GET' && u.startsWith('/api/chamados?')).map(([, u]) => new URLSearchParams(u.split('?')[1])),
    fechar: () => { app.unmount(); el.remove() },
  }
}

const ADMIN = { id: 'u1', role: 'admin', email: 'admin@teste', permissions: {} }
const EQUIPE = { id: 'u2', role: 'user', email: 'equipe@teste', permissions: { chamados: { view: true, edit: true, delete: true }, chamados_ia: { view: true, edit: true, delete: false } } }
// 16/12/2026: a IA de Chamado tem a caixinha dela; com Chamados e sem ela, a subaba não aparece.
const SEM_IA = { ...EQUIPE, permissions: { chamados: EQUIPE.permissions.chamados } }

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  for (const nome of ['ChamadoRaioX', 'ChamadoRevisaoSeletor', 'ChamadosDias']) {
    assert.ok(!fs.existsSync(path.resolve(__dirname, `../components/${nome}.vue`)), `${nome}.vue saiu`)
    assert.doesNotMatch(fontePainel, new RegExp(`<${nome}\\b`), `${nome} não é montado`)
  }
  assert.doesNotMatch(fontePainel, /\/revisao`|'\/api\/chamados\/dias'|\/dias\/|marcarRevisao|instruirERevisar/, 'sem Revisão e sem /dias')
  assert.doesNotMatch(fontePainel, /modo === 'juridico'|enviarJuridico|juridicoCfgOpen/, 'sem o modo e a janela do jurídico')
  const semComentarios = (f) => f.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '')
  assert.doesNotMatch(semComentarios(fontePainel + fonteConversa), /Pedir conclusão|pedir_conclusao/, 'sem "Pedir conclusão"')
  assert.match(fontePainel, /@click="avisoIaCfgOpen = true">quem recebe o aviso<\/Button>/, 'o "quem recebe o aviso" fica')

  // ---------------------------------------------------------------- (a) 11 colunas, Status, sem Concluído
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const cab = t.$$('thead th').map(texto)
    assert.deepEqual(cab, ['', 'Pedido marketplace', 'Plataforma', 'Conta', 'Data', 'Cliente', 'Situação', 'Origem', 'Msgs', 'Protocolo', 'Status', 'Atualização'])
    assert.equal(t.$('thead th').getAttribute('aria-label'), 'Seleção')
    // abre com Humano, Robô e Plataforma (o servidor: mostrar=abertos); o Encerrado c4 fica de fora
    assert.equal(t.pedidosLista()[0].get('mostrar'), 'abertos')
    assert.equal(t.pedidosLista()[0].get('limit'), '500')
    assert.ok(!t.pedidosLista()[0].has('origens'), 'Origem toda marcada = sem filtro')
    assert.deepEqual(t.linhas(), ['c1', 'c2', 'c3'])
    assert.deepEqual(['humano', 'robo', 'plataforma', 'encerrado'].map((s) => t.$(`[data-status="${s}"]`).checked), [true, true, true, false])
    // as células
    const c1 = (col) => texto(t.celula('c1', col))
    assert.equal(c1('pedido_marketplace'), '2512010001ABC')
    assert.ok(t.celula('c1', 'pedido_marketplace').querySelector('[data-acao="copiar-pedido"] svg path'), 'o copiar ao lado')
    assert.equal(t.celula('c1', 'plataforma').querySelector('[data-icone-plataforma]').getAttribute('data-icone-plataforma'), 'ml', 'o símbolo da plataforma')
    assert.equal(c1('conta'), 'Loja Nova', 'o nome do cadastro (conta_nome)')
    assert.equal(texto(t.celula('c2', 'conta').querySelector('[data-arquivada]')), 'arquivada')
    assert.equal(texto(t.celula('c2', 'conta')).replace(/arquivada$/, ''), 'Loja Parada')
    assert.ok(t.celula('c2', 'conta').querySelector('[data-arquivada]').className.includes('text-muted-foreground'), '"arquivada" em cinza')
    assert.equal(c1('data'), '01/12/2026')
    assert.equal(c1('cliente'), 'Maria Silva')
    assert.equal(c1('situacao'), 'Problemas')
    assert.equal(c1('origem'), 'Devolução')
    assert.equal(texto(t.celula('c3', 'origem')), 'Estoque', 'origem nova da M-819')
    assert.equal(c1('msgs'), '3', 'só as falas (mensagens_conversa)')
    assert.equal(c1('protocolo'), 'P1')
    assert.equal(c1('status'), 'Robô')
    assert.equal(texto(t.celula('c2', 'status')), 'Plataforma')
    assert.equal(texto(t.celula('c3', 'status')), 'Humano')
    assert.equal(c1('atualizacao'), '04/12 07:05 | Robô')
    // sem cores: nenhuma célula com fundo ou texto colorido
    for (const td of t.$$('tbody td')) {
      assert.doesNotMatch(td.innerHTML, /(bg|text)-(red|amber|emerald|green|blue|indigo|violet|orange|yellow|sky|rose)-/, 'a tabela não tem cores')
    }
    // marcar Encerrado: o servidor manda todos (mostrar=todos); 'encerrado' e 'concluido' = "Encerrado"
    await t.clicar('[data-status="encerrado"]')
    assert.equal(t.pedidosLista().at(-1).get('mostrar'), 'todos')
    assert.deepEqual(t.linhas(), ['c1', 'c2', 'c3', 'c4', 'c5'])
    assert.equal(texto(t.celula('c4', 'status')), 'Encerrado')
    assert.equal(texto(t.celula('c5', 'status')), 'Encerrado', "'concluido' mostra Encerrado")
    assert.doesNotMatch(texto(t.el), /Conclu[íi]do|Concluir|Pedir conclusão|Revisão|Raio-X|Onde agir|Fixos com data/, 'sem Concluído, Revisão, Raio-X e Onde agir')
    // só Encerrado: os abertos somem da página
    for (const s of ['humano', 'robo', 'plataforma']) await t.clicar(`[data-status="${s}"]`)
    assert.deepEqual(t.linhas(), ['c4', 'c5'])
    assert.ok(!w.chamadas.some(([, u]) => /revisao|\/dias/.test(u)), 'nada de /revisao nem /dias')
    t.fechar()
  }

  // ---------------------------------------------------------------- (b) a barra, ?search= e Origem ▾
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const barra = t.$('[data-barra-chamados]')
    const ordem = [...barra.children].map((n) => n.getAttribute('data-filtro-plataforma') !== null ? 'Plataforma'
      : n.querySelector?.('[data-campo="busca-chamados"]') ? 'Busca'
        : n.dataset?.acao || (n.matches?.('[data-filtro-plataforma],[data-filtro-conta],[data-filtro-origem],[data-filtro-status],[data-filtro-data]') ? n.textContent.trim() : null)
          || [...n.querySelectorAll?.('[data-filtro-plataforma],[data-filtro-conta],[data-filtro-origem],[data-filtro-status],[data-filtro-data]') ?? []].map((b) => texto(b)).join('|') || null).filter(Boolean)
    assert.deepEqual(ordem.slice(0, 9), ['Busca', 'Plataforma', 'Contas', 'Origem', 'Status', 'Data', 'excel', 'atualizar', 'incluir'], 'a barra na ordem da Financeiro › Contas')
    assert.ok(barra.querySelector('[data-selecao]'), 'Selecionar todos + lixeira à direita')
    // Origem ▾: desmarcar Vendas manda as outras
    await t.clicar('[data-origem="vendas"]')
    const origens = t.pedidosLista().at(-1).get('origens').split(',')
    assert.ok(!origens.includes('vendas') && origens.includes('devolucao') && origens.includes('juridico') && origens.includes('melhor_envio'))
    // "Todas" (Plataforma ▾ e Contas ▾) já marcada: clicar de novo não desmarca (sempre há uma escolha)
    for (const sel of ['[data-plataforma="all"]', '[data-conta="all"]']) {
      const lidas = t.pedidosLista().length
      await t.clicar(sel)
      assert.equal(t.$(sel).checked, true, `${sel} continua marcada`)
      assert.ok(!t.pedidosLista().slice(lidas).some((p) => p.has('plataforma') || p.has('conta')), 'e o filtro segue "todas"')
    }
    await t.clicar('[data-plataforma="ml"]')
    assert.equal(t.pedidosLista().at(-1).get('plataforma'), 'ml')
    await t.clicar('[data-plataforma="all"]')
    assert.equal(t.$('[data-plataforma="all"]').checked, true)
    assert.equal(t.pedidosLista().at(-1).get('plataforma'), null, 'Todas volta a todas')
    t.fechar()
    // ?search= (link da Devoluções): abre com os 4 Status
    const w2 = mundo({ user: ADMIN, query: { search: '900005' } })
    const t2 = await montar(w2)
    assert.equal(t2.pedidosLista()[0].get('search'), '900005')
    assert.equal(t2.pedidosLista()[0].get('mostrar'), 'todos')
    assert.deepEqual(['humano', 'robo', 'plataforma', 'encerrado'].map((s) => t2.$(`[data-status="${s}"]`).checked), [true, true, true, true])
    t2.fechar()
  }

  // ---------------------------------------------------------------- (c) a caixinha dos marcados para encerrar
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const caixinha = t.$('[data-caixinha-encerrar]')
    assert.equal(texto(caixinha), 'Marcados para encerrar (1)')
    await t.clicar(caixinha.querySelector('input'))
    assert.deepEqual(t.linhas(), ['c1'], 'marcada, só os marcados')
    t.fechar()
    const t2 = await montar(mundo({ user: EQUIPE }))
    assert.equal(t2.$('[data-caixinha-encerrar]'), null, 'só administrador')
    t2.fechar()
    const w3 = mundo({ user: ADMIN })
    w3.chamados.forEach((c) => { c.revisao_tipo = null })
    const t3 = await montar(w3)
    assert.equal(t3.$('[data-caixinha-encerrar]'), null, 'com N = 0 a caixinha some')
    t3.fechar()
  }

  // ---------------------------------------------------------------- (d) (e) (f) a conversa, a instrução e o Encerrar
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar(t.celula('c1', 'cliente'))
    const conversa = t.$('[data-conversa]')
    assert.ok(conversa, 'a linha abre a conversa')
    assert.match(texto(conversa), /^Conversa · 2512010001ABC/)
    assert.equal(texto(conversa.querySelector('[data-conversa-resumo]')), 'ML · Loja Nova · Devolução · Robô')
    // só as falas (a instrução não), a mais nova em cima, com a hora e quem
    const falas = [...conversa.querySelectorAll('[data-fala]')]
    assert.deepEqual(falas.map((f) => f.dataset.fala), ['m4', 'm2', 'm1'])
    assert.deepEqual(falas.map((f) => texto(f.querySelector('[data-fala-cabecalho]'))), [
      '04/12/2026 07:05 | Robô', '03/12/2026 11:30 | Humano (Ana)', '02/12/2026 10:00 | Plataforma',
    ])
    assert.match(texto(conversa), /Conversa \(3\) · a mais nova em cima/)
    // Protocolo e Canal continuam corrigíveis (PATCH do chamado)
    await t.trocar(conversa.querySelector('[data-campo="protocolo"]'), 'P1-NOVO')
    let patch = w.chamadas.filter(([m]) => m === 'PATCH').at(-1)
    assert.equal(patch[1], '/api/chamados/c1')
    assert.deepEqual(patch[2], { chamado: 'P1-NOVO' }, 'só o protocolo vai (não regrava Observação/Valor de outra pessoa)')
    assert.equal(texto(t.celula('c1', 'protocolo')), 'P1-NOVO')
    await t.trocar(t.$('[data-conversa] [data-campo="canal"]'), 'robo')
    patch = w.chamadas.filter(([m]) => m === 'PATCH').at(-1)
    assert.deepEqual(patch[2], { canal: 'robo' })
    // O Atualizar relê a conversa aberta junto com a lista
    const falasLidas = () => w.chamadas.filter(([m, u]) => m === 'GET' && u === '/api/chamados/c1/mensagens').length
    const lidasAntes = falasLidas()
    await t.clicar('[data-acao="atualizar"]')
    assert.ok(t.$('[data-conversa]'), 'a conversa segue aberta')
    assert.equal(falasLidas(), lidasAntes + 1, 'e as falas são lidas de novo')
    // (e) Instrução pro robô: só POST /instrucao (nada de /revisao)
    const antes = w.chamadas.length
    await t.trocar(t.$('[data-conversa] [data-campo="instrucao"]'), 'peça as fotos de novo', 'input')
    await t.clicar(t.$('[data-conversa] [data-acao="instruir"]'))
    const depois = w.chamadas.slice(antes).filter(([m]) => m !== 'GET')
    assert.deepEqual(depois.map(([m, u]) => `${m} ${u}`), ['POST /api/chamados/c1/instrucao'])
    assert.deepEqual(depois[0][2], { texto: 'peça as fotos de novo' })
    assert.equal(w.toasts.at(-1).title, 'Instrução registrada')
    // (f) Encerrar: a janela sem obrigatórios
    await t.clicar(t.$('[data-conversa] [data-acao="encerrar"]'))
    const janela = t.$('[data-janela-encerrar]')
    // M-1028 (Prévia 180): o nº do pedido na plataforma, com o símbolo, no lugar do nº do Bling
    assert.match(texto(janela), /^Encerrar chamado · 2512010001ABC/)
    assert.doesNotMatch(janela.innerHTML, /text-red-500">\*|ring-red-500/, 'sem asterisco e sem borda vermelha')
    assert.equal(janela.querySelector('[data-campo="situacao-encerrar"]').value, '', '"não alterar"')
    assert.equal(texto(janela.querySelector('[data-campo="situacao-encerrar"] option')), '— não alterar')
    assert.doesNotMatch(texto(janela), /Bling/, 'a janela fala "pedido"')
    const confirmar = janela.querySelector('[data-acao="confirmar-encerrar"]')
    assert.equal(texto(confirmar), 'Encerrar')
    assert.equal(confirmar.disabled, false, 'sem valor e sem situação, o Encerrar liga')
    await t.clicar(confirmar)
    const resolver = w.chamadas.filter(([m, u]) => m === 'POST' && u.endsWith('/resolver')).at(-1)
    assert.equal(resolver[1], '/api/chamados/c1/resolver')
    assert.deepEqual(resolver[2], { resolvido: true, situacao: null, valor_recuperado: null, observacao: null })
    assert.deepEqual(w.toasts.at(-1), { kind: 'success', title: 'Chamado encerrado', lines: 'sem valor' })
    assert.deepEqual(t.linhas(), ['c2', 'c3'], 'com Status sem Encerrado, a linha sai da lista')
    assert.equal(t.$('[data-conversa]'), null, 'e a conversa dela fecha')
    // o valor sugerido vem preenchido; digitar texto avisa em vez de mandar
    await t.clicar('[data-status="encerrado"]')
    await t.clicar(t.celula('c4', 'cliente'))
    await t.clicar(t.$('[data-conversa] [data-acao="encerrar"]'))
    assert.equal(t.$('[data-campo="valor-encerrar"]').value, '120,00', 'o valor sugerido entra do jeito brasileiro')
    await t.trocar('[data-campo="situacao-encerrar"]', 'Resolvido')
    await t.clicar('[data-acao="confirmar-encerrar"]')
    const r2 = w.chamadas.filter(([m, u]) => m === 'POST' && u.endsWith('/resolver')).at(-1)
    assert.deepEqual(r2[2], { resolvido: true, situacao: 'Resolvido', valor_recuperado: 120, observacao: null })
    assert.match(w.toasts.at(-1).lines, /^lucro de R\$\s120,00 · situação do pedido → Resolvido$/)
    // encerrado de vez: Reabrir (e nada de Encerrar nem de instrução)
    const conv = t.$('[data-conversa]')
    assert.ok(conv.querySelector('[data-acao="reabrir"]'))
    assert.equal(conv.querySelector('[data-acao="encerrar"]'), null)
    assert.equal(conv.querySelector('[data-instrucao]'), null)
    globalThis.confirm = () => true
    window.confirm = () => true
    await t.clicar(conv.querySelector('[data-acao="reabrir"]'))
    const r3 = w.chamadas.filter(([m, u]) => m === 'POST' && u.endsWith('/resolver')).at(-1)
    assert.deepEqual(r3[2], { resolvido: false })
    assert.ok(t.$('[data-conversa] [data-acao="encerrar"]'), 'reaberto, o Encerrar volta')
    // Reaberto com valor (120): o campo vem com ele; apagado, o valor velho é apagado (PATCH só dele)
    // antes do /resolver, que só grava valor quando vem um.
    await t.clicar(t.$('[data-conversa] [data-acao="encerrar"]'))
    const campoValor = t.$('[data-campo="valor-encerrar"]')
    assert.equal(campoValor.value, '120,00')
    assert.equal(campoValor.type, 'text', 'campo de texto: o numérico do navegador jogava a vírgula fora')
    // valor que não dá para ler (3 casas, duas vírgulas): avisa em vez de encerrar sem valor
    await t.trocar(campoValor, '1.23456', 'input')
    let n0 = w.chamadas.length
    await t.clicar('[data-acao="confirmar-encerrar"]')
    assert.deepEqual(w.chamadas.slice(n0).filter(([m]) => m !== 'GET'), [], 'nada foi mandado')
    assert.match(texto(t.$('[data-janela-encerrar]')), /o valor precisa ser um número/)
    await t.trocar(campoValor, '', 'input')
    n0 = w.chamadas.length
    await t.clicar('[data-acao="confirmar-encerrar"]')
    assert.deepEqual(w.chamadas.slice(n0).filter(([m]) => m !== 'GET').map(([m, u, b]) => [m, u, b]), [
      ['PATCH', '/api/chamados/c4', { valor_recuperado: null }],
      ['POST', '/api/chamados/c4/resolver', { resolvido: true, situacao: null, valor_recuperado: null, observacao: null }],
    ])
    assert.equal(w.chamados.find((c) => c.id === 'c4').valor_recuperado, null, 'o valor velho saiu')
    assert.equal(w.toasts.at(-1).lines, 'sem valor')
    t.fechar()
  }
  // Quem tem equipe (pode_encerrar falso): a conversa sem Encerrar (nada no lugar)
  {
    const w = mundo({ user: EQUIPE })
    const t = await montar(w)
    await t.clicar(t.celula('c1', 'cliente'))
    assert.ok(t.$('[data-conversa]'))
    assert.equal(t.$('[data-conversa] [data-acao="encerrar"]'), null)
    assert.ok(t.$('[data-conversa] [data-instrucao]'), 'a instrução continua')
    t.fechar()
  }

  // ---------------------------------------------------------------- (g) os props do Gerente (M-823)
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w, { origens: ['estoque'], modo: 'gerente', origensAbrir: ['estoque'] })
    assert.equal(t.$('[data-cabecalho-chamados]'), null, 'sem o cabeçalho')
    assert.equal(t.$('h1'), null)
    assert.doesNotMatch(texto(t.el), /IA de Chamado/, 'sem a aba IA')
    assert.equal(t.$('[data-filtro-origem]'), null, 'sem o Origem ▾')
    assert.equal(t.pedidosLista()[0].get('origens'), 'estoque')
    assert.deepEqual(t.linhas(), ['c3'])
    assert.ok(!t.$$('thead th').map(texto).includes('Origem'), 'com uma origem, a coluna Origem sai')
    assert.equal(t.$$('thead th').length, 11)
    // + Incluir com a origem da área já marcada e fixa
    await t.clicar('[data-acao="incluir"]')
    await t.trocar(t.$('input[placeholder="nº do pedido na plataforma (ex.: 2612162AWPSD54)"]'), '900009', 'input')
    await t.clicar([...t.$$('[data-incluir] button')].find((b) => texto(b) === 'buscar'))
    const sel = t.$('[data-campo="origem-incluir"]')
    assert.equal(sel.value, 'estoque')
    assert.equal(sel.disabled, true)
    assert.deepEqual([...sel.options].map((o) => o.value), ['', 'estoque'])
    t.fechar()
    // várias origens: a coluna fica; o Incluir escolhe só entre elas
    const w2 = mundo({ user: ADMIN })
    const t2 = await montar(w2, { origens: ['estoque', 'logistica'], modo: 'gerente', origensAbrir: ['estoque', 'logistica'] })
    assert.equal(t2.pedidosLista()[0].get('origens'), 'estoque,logistica')
    assert.ok(t2.$$('thead th').map(texto).includes('Origem'))
    await t2.clicar('[data-acao="incluir"]')
    await t2.trocar(t2.$('input[placeholder="nº do pedido na plataforma (ex.: 2612162AWPSD54)"]'), '900009', 'input')
    await t2.clicar([...t2.$$('[data-incluir] button')].find((b) => texto(b) === 'buscar'))
    const sel2 = t2.$('[data-campo="origem-incluir"]')
    assert.equal(sel2.value, '')
    assert.equal(sel2.disabled, false)
    assert.deepEqual([...sel2.options].map((o) => o.value), ['', 'logistica', 'estoque'])
    t2.fechar()
    // sem os props: tudo como na tela de Chamados (10 origens no Incluir, cabeçalho e aba IA)
    const t3 = await montar(mundo({ user: ADMIN }))
    assert.ok(t3.$('[data-cabecalho-chamados]'))
    assert.match(texto(t3.$('[data-cabecalho-chamados]')), /IA de Chamado/)
    await t3.clicar('[data-acao="incluir"]')
    await t3.trocar(t3.$('input[placeholder="nº do pedido na plataforma (ex.: 2612162AWPSD54)"]'), '900009', 'input')
    await t3.clicar([...t3.$$('[data-incluir] button')].find((b) => texto(b) === 'buscar'))
    assert.deepEqual([...t3.$('[data-campo="origem-incluir"]').options].map((o) => o.value),
      ['', 'margem', 'logistica', 'devolucao', 'vendas', 'atendimento', 'estoque', 'conciliacao', 'contas', 'marketing', 'juridico'])
    t3.fechar()
  }

  // ---------------------------------------------------------------- (i) M-827: o visual da Pedidos
  {
    const t = await montar(mundo({ user: ADMIN }))
    const cab = t.$('[data-cabecalho-chamados]')
    // o título em cima (22px/600, sem moldura) e EMBAIXO a fileira de subabas no padrão
    assert.ok(!/\brounded-md\b|\bborder\b|bg-card/.test(cab.className), 'sem a moldura')
    assert.equal(cab.children[0].tagName, 'H1')
    assert.equal(cab.children[0].className, 'text-[22px] font-semibold tracking-[-0.55px]')
    assert.equal(texto(cab.children[0]), 'Chamados')
    const fileira = cab.querySelector('.abas-padrao[data-abas-chamados]')
    assert.ok(fileira && cab.children[1].contains(fileira), 'a fileira vem depois do título')
    const abas = [...fileira.children]
    // M-830 (13/12/2026): o administrador tem o "Gerente" na frente; a tela continua abrindo na lista
    assert.deepEqual(abas.map((b) => [b.tagName, texto(b), b.classList.contains('aba-padrao')]), [['BUTTON', 'Gerente', true], ['BUTTON', 'Chamados', true], ['BUTTON', 'IA de Chamado', true]])
    assert.deepEqual(abas.map((b) => b.classList.contains('aba-ativa')), [false, true, false])
    // 16px entre título e fileira (space-y-4) e entre fileira e barra (pb-1.5 + os 10px do painel);
    // o resto do painel (barra, tabela, paginação e as janelas) segue a 10px, como antes
    assert.match(cab.className, /\bspace-y-4\b/)
    assert.match(cab.className, /\bpb-1\.5\b/)
    assert.match(t.el.querySelector('.chamados-panel').className, /\bspace-y-2\.5\b/)
    assert.doesNotMatch(t.el.querySelector('.chamados-panel').className, /\bspace-y-4\b/)
    // o limite de altura da tabela desconta o título e a fileira
    assert.match(t.$('[data-tabela-chamados]').parentElement.className, /max-h-\[calc\(100vh-267px\)\]/)
    // a fileira troca o mesmo `tab` de antes
    await t.clicar('[data-abas-chamados] [data-aba="ia"]')
    assert.ok(t.$('[data-aba-ia]'), 'IA de Chamado abre a tela de sempre')
    assert.equal(t.$('[data-tabela-chamados]'), null)
    assert.deepEqual([...t.$$('[data-abas-chamados] button')].map((b) => b.classList.contains('aba-ativa')), [false, false, true])
    await t.clicar('[data-abas-chamados] [data-aba="chamados"]')
    // a tabela no padrão: sem tamanho, cor e alinhamento próprios; Pedido marketplace à esquerda
    const tabela = t.$('[data-tabela-chamados]')
    assert.ok(tabela.classList.contains('tabela-padrao'))
    assert.ok(!tabela.classList.contains('text-[11.5px]'))
    const thead = tabela.querySelector('thead')
    assert.ok(!/bg-muted|text-muted-foreground/.test(thead.className), 'o cabeçalho na cor do tema')
    for (const th of tabela.querySelectorAll('thead th')) {
      assert.ok(!th.classList.contains('font-semibold'), `${th.dataset.coluna}: sem negrito próprio`)
      assert.equal(th.classList.contains('text-left'), th.dataset.coluna === 'pedido_marketplace', `${th.dataset.coluna}: só o Pedido marketplace à esquerda`)
    }
    const linha = t.linha('c1')
    assert.ok(!/hover:bg-muted|\bborder-b\b/.test(linha.className), 'sem hover e traço próprios (vêm do padrão)')
    assert.ok(linha.querySelector('[data-coluna="pedido_marketplace"]').classList.contains('text-left'))
    assert.ok(!linha.querySelector('[data-coluna="cliente"]').classList.contains('text-left'))
    // os textos em bloco (Conta, Cliente, Protocolo…) centralizados na célula (mx-auto)
    for (const col of ['conta', 'cliente', 'protocolo', 'data']) {
      assert.ok(linha.querySelector(`[data-coluna="${col}"] > span`).classList.contains('mx-auto'), `${col} centralizada`)
    }
    // a linha da conversa aberta fica marcada (aria-selected): o mouse não apaga o destaque
    assert.equal(linha.getAttribute('aria-selected'), null)
    await t.clicar(t.celula('c1', 'cliente'))
    assert.equal(t.linha('c1').getAttribute('aria-selected'), 'true')
    assert.equal(t.linha('c2').getAttribute('aria-selected'), null)
    // fechar a conversa tira a marca
    await t.clicar(t.celula('c1', 'cliente'))
    assert.equal(t.$('[data-conversa]'), null)
    assert.equal(t.linha('c1').getAttribute('aria-selected'), null)
    t.fechar()
    // não administrador: a mesma fileira e a mesma tabela
    const semIa = await montar(mundo({ user: SEM_IA, query: { tab: 'ia' } }))
    assert.deepEqual([...semIa.$$('[data-abas-chamados] button')].map((b) => texto(b)), ['Chamados'], 'sem a caixinha da IA, nem a subaba')
    assert.equal(semIa.$('[data-aba-ia]'), null, 'nem pelo endereço (?tab=ia)')
    semIa.fechar()
    const t2 = await montar(mundo({ user: EQUIPE }))
    assert.deepEqual([...t2.$$('[data-abas-chamados] button')].map((b) => texto(b)), ['Chamados', 'IA de Chamado'])
    assert.ok(t2.$('[data-tabela-chamados]').classList.contains('tabela-padrao'))
    t2.fechar()
    // Gerente: sem título e sem fileira, com a tabela no padrão novo (espaçamento de antes)
    const t3 = await montar(mundo({ user: ADMIN }), { origens: ['estoque'], modo: 'gerente', origensAbrir: ['estoque'] })
    assert.equal(t3.$('[data-abas-chamados]'), null)
    assert.equal(t3.$('h1'), null)
    assert.ok(t3.$('[data-tabela-chamados]').classList.contains('tabela-padrao'))
    assert.match(t3.el.querySelector('.chamados-panel').className, /\bspace-y-2\.5\b/)
    assert.match(t3.$('[data-tabela-chamados]').parentElement.className, /max-h-\[calc\(100vh-220px\)\]/, 'no Gerente, o limite de antes')
    t3.fechar()
  }

  // ---------------------------------------------------------------- (j) M-830: a aba Gerente (só o administrador)
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.ok(t.$('[data-tabela-chamados]'), 'abre na lista, como hoje')
    assert.equal(t.$('[data-gerente-dubla]'), null)
    const leituras = () => t.pedidosLista().length
    const antes = leituras()
    await t.clicar('[data-abas-chamados] [data-aba="gerente"]')
    const g = t.$('[data-gerente-dubla]')
    assert.ok(g, 'o Gerente aparece')
    assert.equal(g.dataset.area, 'chamados', 'a lista PRÓPRIA da Chamados')
    // Marco 14/12/2026: o Gerente da Chamados abre em "Casos" (o que o Gerente de Chamados responderia).
    assert.equal(g.dataset.subAba, 'casos', 'abre em Casos')
    assert.ok(g.hasAttribute('data-gerente-da-chamados'))
    assert.equal(t.$('[data-tabela-chamados]'), null, 'sem a lista de chamados embaixo')
    assert.equal(t.$('[data-aba-ia]'), null)
    assert.deepEqual(t.$$('[data-abas-chamados] button').map((b) => b.classList.contains('aba-ativa')), [true, false, false])
    assert.equal(leituras(), antes, 'ir ao Gerente não relê os chamados')
    await t.clicar('[data-abas-chamados] [data-aba="chamados"]')
    assert.ok(t.$('[data-tabela-chamados]'), 'volta para a lista')
    assert.equal(t.$('[data-gerente-dubla]'), null)
    assert.equal(leituras(), antes + 1, 'voltar relê a lista (como ao voltar da IA)')
    // a aba vai para o endereço (F5 e link): ?tab=gerente&gerente=tarefas; de volta à lista, sem tab
    assert.deepEqual(w.trocas, [{ query: { tab: 'gerente', gerente: 'casos' } }, { query: {} }])
    t.fechar()
    // ?tab=gerente abre no Gerente; &gerente=resumo, no Resumo (o link do sino)
    const t2 = await montar(mundo({ user: ADMIN, query: { tab: 'gerente', gerente: 'resumo' } }))
    assert.equal(t2.$('[data-gerente-dubla]').dataset.subAba, 'resumo')
    assert.deepEqual(t2.$$('[data-abas-chamados] button').map((b) => b.classList.contains('aba-ativa')), [true, false, false])
    t2.fechar()
    // quem não é administrador: sem a aba; ?tab=gerente abre na lista
    const t3 = await montar(mundo({ user: EQUIPE, query: { tab: 'gerente', gerente: 'resumo' } }))
    assert.deepEqual(t3.$$('[data-abas-chamados] button').map((b) => texto(b)), ['Chamados', 'IA de Chamado'])
    assert.equal(t3.$('[data-gerente-dubla]'), null)
    assert.ok(t3.$('[data-tabela-chamados]'))
    await t3.clicar('[data-abas-chamados] [data-aba="ia"]')
    // M-966: a aba aberta vai para o endereço de todos (o Local do Histórico sai dele); o ?gerente= não.
    assert.deepEqual(G.trocas, [{ query: { tab: 'ia' } }])
    t3.fechar()
    // no modo 'gerente' (a sub-aba Chamados dos outros Gerentes): nem fileira, nem Gerente, mesmo com ?tab=gerente
    const t4 = await montar(mundo({ user: ADMIN, query: { tab: 'gerente' } }), { origens: ['estoque'], modo: 'gerente', origensAbrir: ['estoque'] })
    assert.equal(t4.$('[data-abas-chamados]'), null)
    assert.equal(t4.$('[data-gerente-dubla]'), null)
    assert.ok(t4.$('[data-tabela-chamados]'))
    t4.fechar()
  }

  // ---------------------------------------------------------------- (h) o aviso das páginas e o "Bling"
  {
    const w = mundo({ user: ADMIN, total: 567 })
    const t = await montar(w)
    assert.match(texto(t.$('[data-aviso-paginas]')), /São 567 chamados .* páginas de 500: Status, Data, a caixinha e o Filtrar do Layout valem só para a página 1 de 2/)
    assert.ok(t.$('[data-paginas]'))
    // o "Bling" saiu da barra, da tabela e da conversa
    await t.clicar(t.celula('c1', 'cliente'))
    for (const s of ['[data-barra-chamados]', '[data-tabela-chamados]', '[data-conversa]']) {
      assert.doesNotMatch(texto(t.$(s)).replace(/Bling 44/g, ''), /\bBling\b/, `${s} sem "Bling"`)
    }
    t.fechar()
    const t2 = await montar(mundo({ user: ADMIN }))
    assert.equal(t2.$('[data-aviso-paginas]'), null, 'até 500, sem aviso')
    t2.fechar()
  }

  // ---------------------------------------------------------------- as regras puras (lib/chamadosTela.ts)
  // Valor do Encerrar do jeito brasileiro
  {
    const ler = tela.lerValorDigitado
    assert.equal(ler(''), null)
    assert.equal(ler('  '), null)
    assert.equal(ler('149,90'), 149.9)
    assert.equal(ler('149.90'), 149.9)
    assert.equal(ler('1.234,56'), 1234.56)
    assert.equal(ler('1.234'), 1234)
    assert.equal(ler('R$ 1.234.567,8'), 1234567.8)
    assert.equal(ler('1234'), 1234)
    for (const ruim of ['1.23456', '12,5,3', '-5', 'abc', '1,234.56', '12,345']) assert.ok(Number.isNaN(ler(ruim)), ruim)
    assert.equal(tela.valorParaCampo(79.9), '79,90')
    assert.equal(tela.valorParaCampo(120), '120,00')
  }
  {
    assert.equal(tela.mostrarDoStatus(['humano', 'robo', 'plataforma']), 'abertos')
    assert.equal(tela.mostrarDoStatus(['encerrado']), 'todos')
    // 18/12/2026 (Marco): Verificação — captcha / quebra-cabeça na loja — tem Status próprio,
    // aberto ao entrar na tela.
    assert.equal(tela.statusDaLinha({ status_aba: 'verificacao' }), 'verificacao')
    assert.equal(tela.rotuloStatus({ status_aba: 'verificacao' }), 'Verificação')
    assert.equal(tela.statusDaLinha({ status_aba: 'verificacao', resolvido: true }), 'encerrado')
    assert.ok(tela.STATUS_AO_ABRIR.includes('verificacao') && !tela.STATUS_AO_ABRIR.includes('encerrado'))
    assert.equal(tela.mostrarDoStatus(tela.STATUS_AO_ABRIR), 'abertos')
    assert.deepEqual(tela.STATUS_TELA.map((s) => s.rotulo), ['Humano', 'Verificação', 'Robô', 'Plataforma', 'Encerrado'])
    for (const e of ['shopee_captcha_humano', 'humano: quebra-cabeça na página', 'código de verificação por SMS']) assert.ok(tela.erroDeVerificacao(e), e)
    for (const e of ['formulário mudou', 'ml_caixa_vazia_em_verificacao', '', null]) assert.ok(!tela.erroDeVerificacao(e), String(e))
    assert.equal(tela.statusDaLinha({ status_aba: 'analise_humano', resolvido: true }), 'encerrado', 'fechado de vez = Encerrado')
    assert.equal(tela.rotuloStatus({ status_aba: 'concluido', resolvido: true }), 'Encerrado')
    assert.equal(tela.textoAtualizacao({ ultima_acao_at: '2026-12-04T10:05:00Z', ultima_acao_quem: 'humano' }), '04/12 07:05 | Humano')
    assert.equal(tela.textoAtualizacao({ ultima_acao_at: '2026-12-04T10:05:00Z', ultima_acao_quem: null }), '04/12 07:05')
    assert.equal(tela.textoAtualizacao({ ultima_acao_at: null, resolvido_at: '2026-12-05T18:00:00Z' }), '05/12 15:00')
    assert.deepEqual(tela.falasDaConversa(MSGS).map((m) => m.id), ['m4', 'm2', 'm1'])
    const rot = { plataforma: (p) => (p === 'ml' ? 'ML' : p), origem: (o) => o }
    const excel = tela.linhasExcel([linhaChamado('x', { pedido_marketplace: 'A1', conta_nome: 'Loja', conta_arquivada: true, mensagens_conversa: 2, plataforma: 'ml' })], tela.COLUNAS, rot)
    assert.deepEqual(excel[0], tela.COLUNAS.map((c) => c.rotulo))
    assert.equal(excel[1][0], 'A1')
    assert.equal(excel[1][2], 'Loja (arquivada)')
    assert.equal(excel[1][7], 2, 'Msgs como número')
    assert.equal(tela.nomeArquivoExcel('2026-12-13'), 'chamados-2026-12-13.xlsx')
  }

  console.log('chamados-tela-m821: ok — 11 colunas sem cores, Status sem Concluído, sem Revisão, caixinha só admin, conversa inteira, instrução sem /revisao, Encerrar sem valor/situação, props do Gerente, aviso de páginas, visual da Pedidos (M-827), aba Gerente só do administrador (M-830)')
})().catch((err) => {
  console.error(err)
  process.exit(1)
})
