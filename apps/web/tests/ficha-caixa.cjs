// node tests/ficha-caixa.cjs — o painel da direita da Caixa é a ficha do pedido (M-886, 14/12/2026).
// O dono: "tire tudo o que tem hoje do lado direito e deixe só com a ficha da tela Pedidos", em 3
// abas (Pedido | Produto | Cupom), sem margem e sem "Visto desde".
//  - lib/fichaPedido.ts: quem pode o quê, quem recebe o valor do produto tirado, o que vai no POST;
//  - AtendimentoPedido: lê a ficha ao abrir e a cada painel novo, os grupos com "—" no vazio, o
//    "Alterar cliente e endereço" só com a permissão, a venda sem ficha e o que saiu da tela;
//  - AtendimentoFichaProdutos: os botões só com os `pode_*`, a busca, as três gravações com a
//    Idempotency-Key e os textos da tela Pedidos;
//  - AtendimentoConversa: o que ainda passa para o painel.
// Aqui: o setup e o template de verdade (Vue SSR) com a API falsa. Dados inventados.
require('./requerer-til.cjs')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const C = (n) => path.resolve(__dirname, '../components', n)
function sfc(nome) {
  const { descriptor, errors } = parse(fs.readFileSync(C(nome), 'utf8'), { filename: C(nome) })
  assert.deepEqual(errors, [], nome)
  return descriptor
}
// O `useAcessoDaTroca` e os componentes filhos leem as auto-importações do Nuxt.
Object.assign(globalThis, { computed: Vue.computed, ref: Vue.ref, useAuthStore: () => ({ user: {} }), useCan: () => Vue.ref(false) })
const icones = new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
const requerer = (nome) => (nome === 'lucide-vue-next' ? icones : require(nome))

// O componente inteiro, com as auto-importações por parâmetro.
function componente(nome, g) {
  const d = sfc(nome)
  const script = compileScript(d, { id: nome, inlineTemplate: false })
  const tpl = compileTemplate({ source: d.template.content, filename: C(nome), id: nome, compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(tpl.errors, [], `${nome}: template compila`)
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, t, t.exports)
  return { comp: mod.exports.default, render: t.exports.render }
}
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim()
const esperar = async () => { for (let i = 0; i < 4; i++) await new Promise((r) => setImmediate(r)) }

const VUE = { ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick }
// `api` = (url, opts) => resposta (ou erro lançado).
function montar(nome, props, { api = async () => { throw new Error('sem rota') }, filhos = {} } = {}) {
  const chamadas = []
  const avisos = []
  const emitidos = []
  const montados = []
  const relogio = []
  const aviso = (tipo) => (t, l) => avisos.push([tipo, t, ...(l === undefined ? [] : [l])])
  const g = {
    ...VUE,
    onMounted: (fn) => montados.push(fn),
    onBeforeUnmount: () => {},
    useApi: () => ({ url: (v) => v, api: async (url, o = {}) => { chamadas.push({ url, metodo: o.method || 'GET', body: o.body, chave: o.headers?.['Idempotency-Key'] }); return api(url, o) } }),
    useToasts: () => ({ success: aviso('ok'), error: aviso('erro'), info: aviso('info'), warning: aviso('aviso') }),
    setTimeout: (fn, ms) => { relogio.push({ fn, ms }); return relogio.length },
    clearTimeout: (n) => { if (n) relogio[n - 1].fn = null },
    localStorage: { getItem: () => null, setItem: () => {} },
    window: { prompt: () => {}, addEventListener: () => {}, removeEventListener: () => {} },
  }
  const { comp, render } = componente(nome, g)
  const reativo = Vue.reactive({ ...props })
  for (const [k, v] of Object.entries(comp.props || {})) {
    if (!(k in reativo)) reativo[k] = v && typeof v === 'object' && 'default' in v ? (typeof v.default === 'function' ? v.default() : v.default) : undefined
  }
  const quieto = console.warn
  console.warn = () => {}
  let bruto
  try {
    bruto = comp.setup(reativo, { emit: (...a) => emitidos.push(a), expose: () => {}, attrs: {}, slots: {} })
  } finally { console.warn = quieto }
  const raiz = { ...comp, render, setup: () => bruto }
  async function html() {
    const a = Vue.createSSRApp({ render: () => Vue.h(raiz, { ...reativo }) })
    a.config.warnHandler = () => {}
    const todos = { AtendimentoFichaGrupo: deVerdade('AtendimentoFichaGrupo.vue'), AtendimentoFichaBusca: deVerdade('AtendimentoFichaBusca.vue'), ...filhos }
    for (const [n, c] of Object.entries(todos)) a.component(n, c)
    return (await renderToString(a)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return {
    html, chamadas, avisos, emitidos, props: reativo, s: Vue.proxyRefs(bruto),
    async montar() { for (const fn of montados) await fn(); await esperar() },
    async digitado() { const p = relogio.filter((x) => x.fn); for (const x of p) { const fn = x.fn; x.fn = null; await fn() } await esperar(); return p.map((x) => x.ms) },
  }
}
const prontos = {}
function deVerdade(nome) {
  if (!prontos[nome]) { const { comp, render } = componente(nome, VUE); prontos[nome] = { ...comp, render } }
  return prontos[nome]
}

// ─── a ficha inventada ──────────────────────────────────────────────────────
const ficha = (o = {}) => ({
  estado: 'ficha', motivo: null, texto: null, status: null, total: null, criado_em: null, itens_resumo: null,
  numero: '399001', numero_loja: '261214ABC01X',
  cliente: { nome: 'M***a S***a', documento: '•••.456.789-••', conta: null, situacao_na_conta: 'Guardado' },
  produtos: [
    { sku: 'CEL-01', nome: 'Celular Inventado 128 GB', quantidade: 1, valor_total: 1315.61, componentes: [{ sku: 'PELIC-9', nome: 'Película', quantidade: 2 }] },
    { sku: 'CAPA-02', nome: 'Capa Inventada', quantidade: 2, valor_total: 40, componentes: [] },
  ],
  totais: { itens: 2, quantidades: 3, produtos: 1355.61, frete: 0, ve_frete_plataforma: false, frete_plataforma: 12.34, desconto: 5, total: 1350.61 },
  alteracoes: [{ id: 1, data: '14/12/2026', hora: '20:50', usuario: 'ana@exemplo.com', texto: 'Produto trocado' }],
  detalhes: { numero_pedido: '399001', data_venda: '14/12/2026', numero_loja_virtual: '261214ABC01X', origem: 'Shopee', situacao: 'Em aberto' },
  transportador: { logistica: 'Shopee Xpress', servico: null },
  endereco: { nome: 'M***a S***a', cep: '00000-•••', uf: 'SP', cidade: 'Cidade Inventada', bairro: 'Centro', endereco: 'Rua •••', numero: '•••', complemento: null, telefone: '•••• 0000' },
  adicionais: { guardado_em: '2026-12-14T23:50:00Z', falta: 'CPF, telefone', corrigido: [{ quem: 'ana@exemplo.com', quando: '2026-12-14T23:55:00Z', campos: ['Nome', 'CEP'] }] },
  pode_alterar: false, aviso_nota: null, pode_incluir: false, pode_tirar: false, pode_tirar_o_unico: false, incluidos: [], estoque: null, pode_alterar_cliente: false,
  ...o,
})
const PODE = { pode_alterar: true, pode_incluir: true, pode_tirar: true, pode_tirar_o_unico: true, estoque: { 'cel-01': { disponivel: 7, falta: false }, 'CAPA-02': { disponivel: 0, falta: true } } }
const semFicha = (motivo, o = {}) => ficha({
  estado: 'sem_ficha', motivo, numero: null, numero_loja: null, cliente: null, produtos: [], totais: null, alteracoes: [], detalhes: null, transportador: null, endereco: null, adicionais: null,
  texto: { sem_pedido: 'Conversa sem pedido.', aguardando_pagamento: 'Pedido aguardando pagamento.', fora_do_sistema: 'Pedido ainda não chegou ao sistema.', erp_fora: 'Não foi possível ler agora.' }[motivo], ...o,
})
const conversa = (o = {}) => ({ id: 'c1', plataforma: 'shopee', canal: 'chat', pedido_marketplace: '261214ABC01X', somente_leitura: false, email: null, ...o })
const retrato = (pedido) => ({
  pedido, moeda: 'BRL', status: 'READY', status_texto: 'A enviar', itens: [{ titulo: `Anúncio do ${pedido}`, preco: 10, quantidade: 1 }], valor_pago: 100, total: 110, frete: 10,
  pagamento_metodo: 'Pix', pago_em: null, criado_em: null, enviado_em: null, concluido_em: null, nf: { numero: '77', status: null }, logistica: { transportadora: 'Inventada' }, atualizado_em: '2026-12-14T23:00:00Z',
})
const pnl = (o = {}) => ({ pedido: { numero_bling: '399001' }, estoque: { itens: [] }, links: {}, margem: { margem: 10 }, ...o })
const FICHA = '/api/atendimento/conversas/c1/ficha'

// Componentes de outras frentes: só a marca de que apareceram.
const marca = (nome, props = []) => ({ props, setup: () => () => Vue.h('div', { [`data-${nome}`]: '' }) })
const VIZINHOS = {
  AtendimentoAgCancelamento: marca('ag', ['ag']), AtendimentoBrindeAcoes: marca('brinde-acoes', ['integrationId', 'pedido']),
  AtendimentoEmailVenda: marca('emails', ['conversaId', 'sinal']), AtendimentoDevolucaoPedido: marca('devolucao', ['r']), AtendimentoIconePlataforma: marca('icone'),
}
function painel(props = {}, api) {
  const base = { conversa: conversa(), contexto: null, pedidoMkt: null, canEdit: true, painel: pnl() }
  return montar('AtendimentoPedido.vue', { ...base, ...props }, {
    api, filhos: { ...VIZINHOS, AtendimentoFichaProdutos: { props: ['ficha'], setup: (p) => () => Vue.h('div', { 'data-produtos-de': p.ficha.numero }) } },
  })
}
// "rótulo valor" lido da tela, dentro do grupo.
const valorDe = (h, rotulo) => {
  const m = new RegExp(`<dt[^>]*>${rotulo.replace(/[/]/g, '\\/')}</dt><dd[^>]*>([\\s\\S]*?)</dd>`).exec(h)
  assert.ok(m, `a linha ${rotulo}`)
  return m[1]
}

async function daLib() {
  const L = require('~/lib/fichaPedido')
  const um = (o) => ficha({ ...PODE, produtos: ficha().produtos.slice(0, 1), ...o })
  assert.equal(L.podeAlterar(ficha(PODE)), true)
  assert.equal(L.podeAlterar(ficha({ ...PODE, numero: null })), false, 'sem número não há rota')
  assert.equal(L.podeIncluir(ficha({ ...PODE, pode_alterar: false })), false, 'incluir depende do alterar')
  assert.equal(L.podeTirar(ficha({ ...PODE, pode_tirar_o_unico: false })), true, 'dois itens')
  assert.equal(L.podeTirar(um({ pode_tirar_o_unico: false })), false, 'o único, sem a chave dele')
  assert.equal(L.podeTirar(um({ pode_tirar: false })), true, 'o único, com a chave dele')
  assert.equal(L.valorDaFicha(1315.61), '1.315,61')
  assert.equal(L.valorDaFicha(null), '—')
  assert.equal(L.dataHoraDaFicha('2026-12-14T23:50:00Z').replace(/\s/g, ' '), '14/12/2026, 20:50')
  // O disponível, sem maiúscula e sem leitura.
  assert.deepEqual(L.estoqueDe(ficha(PODE), 'CEL-01'), { disponivel: 7, falta: false })
  assert.equal(L.estoqueDe(ficha(), 'CEL-01'), null)
  // Quem fica com o valor: um VENDIDO; o incluído por aqui só se não houver outro.
  const f = ficha({ ...PODE, incluidos: ['capa-02'], produtos: [...ficha().produtos, { sku: 'FONE-3', nome: 'Fone', quantidade: 1, valor_total: 10, componentes: [] }] })
  assert.equal(L.quemFica(f, 'CEL-01').sku, 'FONE-3')
  assert.equal(L.quemFica(ficha({ incluidos: ['CAPA-02'] }), 'CEL-01').sku, 'CAPA-02')
  assert.equal(L.textoDeTirar(f, f.produtos[1]), 'Capa Inventada (CAPA-02) sai do pedido. Ele foi incluído por aqui a 0,01: o total da venda continua 1.350,61.')
  assert.equal(L.textoDeTirar(f, f.produtos[0]), 'Celular Inventado 128 GB (CEL-01) sai do pedido. O valor dele (1.315,61) passa para Fone: o total da venda e a nota continuam 1.350,61.')
  assert.match(L.textoDeTirar(um(), um().produtos[0]), /o pedido fica sem produto.*O total da venda deixa de ser 1\.350,61 e a nota não sai sozinha\.$/)
}

async function doPainel() {
  // ─── as abas e o que saiu ───
  let m = painel({ pedidoMkt: retrato('261214ABC01X') }, async () => ficha())
  assert.match(texto(await m.html()), /Carregando…/, 'antes da resposta')
  await m.montar()
  assert.deepEqual(m.chamadas.map((c) => c.url), [FICHA], 'uma leitura ao abrir')
  let h = await m.html()
  assert.deepEqual([...h.matchAll(/role="tab"[^>]*>([\s\S]*?)<\/button>/g)].map((x) => texto(x[1])), ['Pedido', 'Produto', 'Cupom'])
  assert.equal(m.s.aba, 'pedido')
  const abas = {}
  for (const a of ['pedido', 'produto', 'cupom']) { m.s.aba = a; abas[a] = await m.html() }
  const tudo = texto(Object.values(abas).join(' '))
  for (const saiu of [/margem/i, /Visto desde/i, /em breve/i, /Bling/, /garantia/i, /Nota fiscal/i, /Informações logísticas/i, /Reembolso ao cliente/i, /Observações/i, /No DaVinci/, /Outras compras/i, /Avaliação/i, /Lucro/i]) {
    assert.doesNotMatch(tudo, saiu, `saiu da tela: ${saiu}`)
  }
  assert.ok(!abas.pedido.includes('Anúncio do'), 'com a ficha, sem o retrato')

  // ─── os grupos, na ordem da tela Pedidos ───
  assert.deepEqual([...abas.pedido.matchAll(/<h3[^>]*>([^<]*)<\/h3>/g)].map((x) => x[1]), ['Dados do cliente', 'Endereço de entrega', 'Transportador', 'Detalhes da venda', 'Dados adicionais'])
  const esperado = {
    'Cliente': 'M***a S***a', 'CPF/CNPJ': '•••.456.789-••', 'Conta': '—', 'Situação na conta': 'Guardado', 'CEP': '00000-•••', 'Complemento': '—', 'Telefone': '•••• 0000',
    'Logística': 'Shopee Xpress', 'Serviço': '—', 'Número do pedido': '399001', 'Data da venda': '14/12/2026', 'Número loja virtual': '261214ABC01X', 'Origem canal venda': 'Shopee', 'Situação': 'Em aberto',
    'O que falta na leitura': 'CPF, telefone',
  }
  for (const [r, v] of Object.entries(esperado)) assert.equal(valorDe(abas.pedido, r), v, r)
  assert.match(valorDe(abas.pedido, 'Comprador guardado em'), /14\/12\/2026, 20:50/)
  assert.match(valorDe(abas.pedido, 'Corrigido à mão'), /^ana@exemplo\.com, 14\/12\/2026, 20:55: Nome, CEP$/)
  assert.ok(!abas.pedido.includes('data-ficha-alterar-cliente'), 'sem a permissão, sem o botão')
  assert.match(abas.produto, /data-produtos-de="399001"/)
  // Venda que o sistema copiou (sem o cliente): "—", não erro.
  m = painel({}, async () => ficha({ cliente: null, endereco: null, adicionais: null }))
  await m.montar()
  assert.equal(valorDe(await m.html(), 'CPF/CNPJ'), '—')

  // ─── a releitura: painel novo, produto mudado e a resposta atrasada ───
  const respostas = []
  m = painel({ painel: null }, () => new Promise((ok, erro) => respostas.push({ ok, erro })))
  void m.montar()
  await esperar()
  m.props.painel = pnl()
  await esperar()
  assert.equal(m.chamadas.length, 1, 'o primeiro painel não dobra a leitura')
  respostas[0].ok(ficha())
  await esperar()
  m.props.painel = pnl()
  await esperar()
  assert.deepEqual(m.chamadas.map((c) => c.url), [FICHA, `${FICHA}?atualizar=1`], 'painel novo: relê sem a memória')
  m.s.aoMudarProduto()
  assert.deepEqual(m.emitidos, [['recarregarPainel', false]])
  assert.equal(m.chamadas.length, 3)
  respostas[2].ok(ficha({ numero: '3' }))
  await esperar()
  respostas[1].ok(ficha({ numero: '2' }))
  await esperar()
  assert.equal(m.s.ficha.numero, '3', 'a resposta atrasada não entra por cima')
  // A releitura que falha não apaga o que estava na tela.
  for (const falha of ['erro', 'erp_fora']) {
    m.props.painel = pnl()
    await esperar()
    if (falha === 'erro') respostas.at(-1).erro(new Error('500'))
    else respostas.at(-1).ok(semFicha('erp_fora'))
    await esperar()
    assert.equal(m.s.ficha.numero, '3', falha)
  }
  // O pedido da conversa mudou: a ficha do outro sai já, sem esperar a resposta.
  m.props.conversa = conversa({ pedido_marketplace: 'OUTRO' })
  await esperar()
  assert.equal(m.s.ficha, null)
  assert.match(texto(await m.html()), /Carregando…/)
  assert.equal(m.chamadas.at(-1).url, FICHA)

  // ─── sem ficha ───
  // O ERP não respondeu: a frase, e o retrato da plataforma se houver.
  m = painel({ pedidoMkt: retrato('261214ABC01X') }, async () => { throw new Error('500') })
  await m.montar()
  h = await m.html()
  assert.match(texto(h), /Não foi possível ler agora\..*Anúncio do 261214ABC01X.*Valor pago pelo comprador/)
  assert.doesNotMatch(texto(h), /Nota fiscal|Informações logísticas/)
  m.s.aba = 'produto'
  assert.match(texto(await m.html()), /Não foi possível ler agora\./)
  // Não pago sem retrato (TikTok): o que o índice guarda.
  m = painel({ conversa: conversa({ plataforma: 'tiktok' }) }, async () => semFicha('aguardando_pagamento', { status: 'Aguardando pagamento', total: 89.9, criado_em: '2026-12-14T12:30:00Z', itens_resumo: '1× Fone inventado' }))
  await m.montar()
  h = await m.html()
  assert.equal(valorDe(h, 'Status'), 'Aguardando pagamento')
  assert.match(valorDe(h, 'Total'), /89,90/)
  assert.equal(valorDe(h, 'Itens'), '1× Fone inventado')
  m.s.aba = 'produto'
  assert.match(texto(await m.html()), /Cupom —/, 'a aba Produto sem ficha é "—"')
  // Pergunta de pré-venda: o porquê, sempre na aba Pedido, mesmo com anúncio.
  m = painel({ conversa: conversa({ pedido_marketplace: null, anuncio_titulo: 'Mala inventada' }) }, async () => semFicha('sem_pedido'))
  await m.montar()
  assert.equal(m.s.aba, 'pedido')
  assert.match(texto(await m.html()), /Conversa sem pedido ligado/)
  m = painel({ conversa: conversa({ plataforma: 'amazon' }) }, async () => semFicha('fora_do_sistema'))
  await m.montar()
  assert.match(texto(await m.html()), /ainda não vem pela API\. 261214ABC01X/)

  // ─── o que fica em cima e embaixo ───
  const dev = { id: 'd1', do_pedido: true, aberta: true, pedido_marketplace: '261214ABC01X', prazo_em: null }
  m = painel({ conversa: conversa({ email: 'x@exemplo.com' }), emailsSinal: 2, reclamacoes: { itens: [dev], abertas: 1, prazo_mais_curto: null }, painel: pnl({ ag_cancelamento: { codigo: 'sem_estoque' } }) }, async () => ficha())
  await m.montar()
  h = await m.html()
  const ordem = ['data-devolucao', 'data-ag', 'Dados do cliente', 'Dados adicionais', 'data-emails'].map((x) => h.indexOf(x))
  assert.ok(ordem.every((v, i) => v >= 0 && (!i || v > ordem[i - 1])), `a ordem da aba Pedido: ${ordem}`)
}

// A aba Cupom (M-887): `painel.cupom` e, com o pedido da oferta pago, os botões do `painel.brinde`.
const cupom = (o = {}) => ({
  plataforma: 'shopee', pago: false, centro: 'celular', total: 2182.95, piso: 1601, ate: 2200, nome: 'Uranyx Fone bluetooth', codigo: 'a003',
  pedido_criado: '2026-12-14T20:32:00+00:00', mensagem: { enviada_em: '2026-12-14T23:50:00+00:00', texto: 'Oi! Você ganha 1 Fone\nde presente.' },
  aguardando_pagamento: true, situacao: null, sem_oferta: false, ...o,
})
const FRASE = 'Se o cliente pagar depois da mensagem, o brinde entra sozinho no pedido (R$ 0,01) e aparece também em Produto e em Alterações.'
async function doCupom() {
  const m = painel({}, async () => ficha())
  await m.montar()
  m.s.aba = 'cupom'
  const aba = async (dados) => { m.props.painel = dados === null ? null : pnl(dados); return m.html() }
  const linhas = (h) => [...h.matchAll(/<dt[^>]*>([^<]*)<\/dt><dd[^>]*>([^<]*)<\/dd>/g)].map((x) => [x[1], x[2]])
  const titulos = (h) => [...h.matchAll(/<h3[^>]*>([^<]*)<\/h3>/g)].map((x) => x[1])

  // Com oferta, não pago (a foto 3).
  let h = await aba({ cupom: cupom() })
  assert.deepEqual(titulos(h), ['Brinde do cupom', 'Oferta', 'Brinde no pedido'], 'sem contagem nem símbolo')
  assert.deepEqual(linhas(h), [
    ['Centro de custo', 'Celular'], ['Total do pedido', '2.182,95'], ['Faixa', 'R$ 1.601 a 2.200'], ['Brinde', 'Uranyx Fone bluetooth'], ['Código', 'a003'],
    ['Pedido criado', '14/12/2026, 17:32'], ['Mensagem enviada', '14/12/2026, 20:50'], ['Aguardando pagamento', 'Sim'],
    ['Situação', '—'],
  ])
  assert.match(h, /<p[^>]*whitespace-pre-line[^>]*bg-muted[^>]*data-cupom-mensagem[^>]*>Oi! Você ganha 1 Fone\nde presente\.<\/p>/, 'o texto num quadro cinza')
  assert.match(h, /<section[^>]*data-brinde-pedido/)
  assert.ok(texto(h).includes(FRASE))
  assert.ok(!h.includes('data-brinde-acoes'), 'ainda não pago: sem os botões')
  assert.ok(!/amber|Brinde da oferta/.test(h), 'a caixa âmbar saiu')

  // Pago com brinde: os avisos e os botões de antes, a situação em texto simples.
  const brinde = (o = {}) => ({ integration_id: 'i1', pedido: 'P1', rotulo: 'Uranyx Fone bluetooth', sku_sugerido: 'a003', estado: null, pode_adicionar: true, motivo: null, erro: null, ...o })
  const pago = (o = {}) => cupom({ pago: true, aguardando_pagamento: false, ...o })
  h = await aba({ cupom: pago(), brinde: brinde() })
  assert.ok(linhas(h).some(([r, v]) => r === 'Total da venda' && v === '2.182,95') && !texto(h).includes('Total do pedido'))
  assert.ok(linhas(h).some(([r, v]) => r === 'Aguardando pagamento' && v === 'Não'))
  assert.match(h, /data-brinde-pedido[\s\S]*data-brinde-acoes/)
  for (const [estado, nome] of [['adicionado', 'Adicionado'], ['dispensado', 'Dispensado'], ['expirado', 'Expirado'], ['incerto', 'Incerto']]) {
    h = await aba({ cupom: pago({ situacao: estado }), brinde: brinde({ estado, pode_adicionar: false, erro: 'Atenção: o total em Pedidos mudou.' }) })
    assert.deepEqual(linhas(h).at(-1), ['Situação', nome])
    assert.equal(h.includes('Brinde não adicionado em 12 h: a NF seguiu sem ele.'), estado === 'expirado')
    assert.equal(h.includes('Atenção: o total em Pedidos mudou.'), estado === 'incerto')
  }

  // Sem brinde: abaixo da 1ª faixa; nada de código nem da frase.
  h = await aba({ cupom: cupom({ centro: 'mala', total: 292, piso: null, ate: 299, nome: null, codigo: null, mensagem: null }) })
  assert.deepEqual(linhas(h).slice(0, 4), [['Centro de custo', 'Mala'], ['Total do pedido', '292,00'], ['Faixa', 'abaixo de R$ 300'], ['Brinde', 'Sem brinde']])
  assert.ok(!texto(h).includes('Código') && !texto(h).includes(FRASE) && !h.includes('data-cupom-mensagem'))
  assert.ok(linhas(h).some(([r, v]) => r === 'Mensagem enviada' && v === '—'))
  // A última faixa, e o pedido de que pouco se sabe.
  h = await aba({ cupom: cupom({ centro: 'eletro', piso: 2201, ate: null }) })
  assert.ok(texto(h).includes('Centro de custo Eletro') && texto(h).includes('Faixa R$ 2.201 em diante'))
  h = await aba({ cupom: cupom({ centro: null, total: null, piso: null, ate: null, nome: null, codigo: null, pedido_criado: null, mensagem: null, aguardando_pagamento: false }) })
  assert.deepEqual(linhas(h).map((x) => x[1]), ['—', '—', '—', 'Sem brinde', '—', '—', 'Não', '—'])

  // Fora da Shopee e do TikTok: a frase com o nome da plataforma, sem "Brinde no pedido".
  const sem = (o = {}) => cupom({ plataforma: 'amazon', pago: true, centro: 'mala', total: 292, piso: null, ate: 299, nome: null, codigo: null, pedido_criado: null, mensagem: null, aguardando_pagamento: false, sem_oferta: true, ...o })
  h = await aba({ cupom: sem() })
  assert.deepEqual(titulos(h), ['Brinde do cupom', 'Oferta'])
  assert.deepEqual(linhas(h), [['Centro de custo', 'Mala'], ['Total da venda', '292,00'], ['Faixa', 'abaixo de R$ 300'], ['Brinde', 'Sem brinde'], ['Mensagem', '—']])
  assert.ok(texto(h).endsWith('A Amazon não avisa pedido aguardando pagamento: este pedido já chegou pago.'))
  assert.match(await aba({ cupom: sem({ plataforma: 'ml' }) }), /O Mercado Livre não avisa pedido aguardando pagamento: este pedido já chegou pago\./)
  // A AliExpress põe o pedido no sistema antes de receber: sem a prova, a frase não diz que pagou.
  assert.match(await aba({ cupom: sem({ plataforma: 'aliexpress', pago: false }) }), /O AliExpress não avisa pedido aguardando pagamento\.</)

  // Sem cupom: "—"; lendo e sem resposta, cada um com a sua palavra.
  assert.match(await aba({ cupom: null }), /data-ficha-cupom[^>]*><p[^>]*>—<\/p>/)
  assert.match(await aba({}), /data-ficha-cupom[^>]*><p[^>]*>—<\/p>/, 'API antiga')
  m.props.painelCarregando = true
  assert.match(await aba(null), /data-ficha-cupom[^>]*><p[^>]*>Carregando…<\/p>/)
  Object.assign(m.props, { painelCarregando: false, painelErro: 'falhou' })
  assert.match(await aba(null), /data-ficha-cupom[^>]*><p[^>]*>Não foi possível ler agora\.<\/p>/)
  // Só o bloco do cupom falhou: quem tem brinde a pôr continua com os botões.
  h = await aba({ cupom: null, brinde: brinde() })
  assert.deepEqual(titulos(h), ['Brinde no pedido'])
  assert.match(h, /data-brinde-acoes/)

  // Nenhum "Bling" na aba, nem na confirmação do brinde.
  for (const nome of ['AtendimentoFichaGrupo.vue', 'AtendimentoBrindeAcoes.vue']) assert.ok(!/bling/i.test(texto(sfc(nome).template.content)), nome)
  const tpl = sfc('AtendimentoPedido.vue').template.content
  const daAba = tpl.slice(tpl.indexOf('<!-- ═══ CUPOM'), tpl.indexOf('<AtendimentoTroca\n'))
  assert.ok(daAba.includes('data-ficha-cupom') && !/bling/i.test(daAba))
}

async function doComprador() {
  const inteira = ficha({ pode_alterar_cliente: true, cliente: { nome: 'Maria Inventada', nome_guardado: 'Maria Inventada', documento: '000.000.000-00', conta: null, situacao_na_conta: null }, endereco: { ...ficha().endereco, nome: 'Maria Inventada', cep: '00000-000' } })
  let resposta
  const m = painel({}, async (url) => (url === FICHA || url.endsWith('atualizar=1') ? inteira : resposta()))
  await m.montar()
  assert.match(await m.html(), /data-ficha-alterar-cliente[^>]*>Alterar cliente e endereço</)
  m.s.abrirComprador()
  let h = await m.html()
  assert.deepEqual([...h.matchAll(/data-ficha-campo="([^"]+)"/g)].map((x) => x[1]), [
    'buyer.name', 'buyer.document', 'recipient.name', 'recipient.postal_code', 'recipient.state', 'recipient.city', 'recipient.district', 'recipient.street', 'recipient.number', 'recipient.complement', 'recipient.phone',
  ])
  assert.equal((h.match(/maxlength="120"/g) || []).length, 11)
  assert.match(texto(h), /A correção fica guardada só no DaVinci: a etiqueta e a nota que a conta emite seguem com o dado da conta\. Cancelar Salvar/)
  assert.ok(!h.includes('data-ficha-alterar-cliente'), 'aberto, o botão sai')

  // A recusa do servidor fica com a frase dele, e o digitado continua.
  m.s.editar.agora.recipient.postal_code = '11111-111'
  m.s.editar.agora.buyer.name = 'Maria Corrigida'
  resposta = () => { throw { data: { detail: { code: 'cep', message: 'CEP inválido.' } } } }
  await m.s.salvarComprador()
  assert.deepEqual(m.avisos.at(-1), ['erro', 'CEP inválido.'])
  assert.equal(m.s.editar.agora.recipient.postal_code, '11111-111')
  resposta = () => { throw new Error('rede') }
  await m.s.salvarComprador()
  assert.deepEqual(m.avisos.at(-1), ['erro', 'Não foi possível guardar agora. Nada mudou.'])
  await esperar()
  assert.deepEqual(m.chamadas.slice(-2).map((x) => x.url), [`${FICHA}/comprador`, `${FICHA}?atualizar=1`], 'sem resposta não se sabe se guardou: relê')
  // Reler a ficha (a cada 2 min) ou trocar de aba não apaga o digitado.
  m.props.painel = pnl()
  m.s.aba = 'cupom'
  await esperar()
  assert.equal(m.s.editar.agora.buyer.name, 'Maria Corrigida')
  // Guardou: só o que mudou vai, com o número do pedido para conferir; a resposta já é a ficha.
  resposta = () => ({ ...inteira, cliente: { ...inteira.cliente, nome: 'Maria Corrigida' }, changed: ['Cliente', 'CEP'], adicionais: { guardado_em: null, falta: 'telefone', corrigido: [] } })
  const antes = m.chamadas.length
  await m.s.salvarComprador()
  assert.deepEqual(m.chamadas.slice(antes), [{ url: `${FICHA}/comprador`, metodo: 'POST', body: { buyer: { name: 'Maria Corrigida' }, recipient: { postal_code: '11111-111' }, numero: '399001' }, chave: undefined }])
  assert.deepEqual(m.avisos.at(-1), ['ok', 'Guardado: Cliente, CEP.', 'Ainda falta: telefone.'])
  assert.equal(m.s.editar, null)
  assert.equal(m.s.ficha.cliente.nome, 'Maria Corrigida')
  // Nada mudou.
  m.s.abrirComprador()
  resposta = () => ({ ...inteira, changed: [] })
  await m.s.salvarComprador()
  assert.deepEqual(m.avisos.at(-1), ['info', 'Nada mudou.'])
  // Guardou, e o sistema de pedidos caiu antes da releitura: fica a ficha que já estava.
  m.s.abrirComprador()
  resposta = () => ({ estado: 'sem_ficha', motivo: 'erp_fora', texto: 'Não foi possível ler agora.', changed: ['CEP'] })
  await m.s.salvarComprador()
  await esperar()
  assert.deepEqual(m.avisos.at(-1).slice(0, 2), ['ok', 'Guardado: CEP.'])
  assert.equal(m.s.ficha.numero, '399001')
  assert.equal(m.s.editar, null)
  // O pedido da conversa mudou com o formulário aberto: fecha, sem guardar no outro.
  m.s.abrirComprador()
  m.props.conversa = conversa({ pedido_marketplace: 'OUTRO' })
  await esperar()
  assert.equal(m.s.editar, null)
  assert.equal(m.avisos.at(-1)[1], 'O pedido da conversa mudou')
}

// A loja esconde o nome do comprador: a ficha mostra o do destinatário, mas o "Alterar cliente"
// parte do que está guardado (vazio). Digitar o nome que aparece na ficha também guarda.
async function doNomeEscondido() {
  const f = ficha({ pode_alterar_cliente: true, cliente: { nome: 'Maria Inventada', nome_guardado: null, documento: null, conta: null, situacao_na_conta: null } })
  const m = painel({}, async (url) => (url.endsWith('/comprador') ? { ...f, changed: ['Cliente'] } : f))
  await m.montar()
  assert.equal(valorDe(await m.html(), 'Cliente'), 'Maria Inventada')
  m.s.abrirComprador()
  assert.equal(m.s.editar.agora.buyer.name, '')
  m.s.editar.agora.buyer.name = 'Maria Inventada'
  await m.s.salvarComprador()
  assert.deepEqual(m.chamadas.at(-1).body.buyer, { name: 'Maria Inventada' })
}

async function dosProdutos() {
  const abrir = (o, api) => montar('AtendimentoFichaProdutos.vue', { ficha: ficha(o) }, { api })
  // ─── sem permissão: a tabela, sem botão nenhum ───
  let m = abrir({ motivo: 'A nota já saiu.', aviso_nota: 'não aparece' })
  let h = await m.html()
  for (const b of ['data-ficha-incluir', 'data-ficha-alterar', 'data-ficha-tirar', 'data-ficha-estoque']) assert.ok(!h.includes(b), b)
  let t = texto(h)
  assert.match(t, /Itens do pedido de venda Produto Qtd Valor total Celular Inventado 128 GB CEL-01 1 1\.315,61 Película PELIC-9 2 — Capa Inventada CAPA-02 2 40,00/)
  assert.match(t, /A nota já saiu\./, 'o porquê')
  assert.doesNotMatch(t, /não aparece|margem|R\$/i)
  assert.deepEqual([...h.matchAll(/<h3[^>]*>([^<]*)<\/h3>/g)].map((x) => x[1]), ['Itens do pedido de venda', 'Totais', 'Alterações'])
  for (const [r, v] of Object.entries({ 'Nº de itens': '2', 'Soma das quantidades': '3', 'Total dos itens': '1.355,61', 'Frete': '0,00', 'Desconto': '5,00', 'Total da venda': '1.350,61' })) assert.equal(valorDe(h, r), v, r)
  assert.ok(!h.includes('Frete da plataforma'), 'só quem tem Pedidos vê')
  assert.match(t, /Data e hora Usuário Alteração 14\/12\/2026 20:50 ana@exemplo\.com Produto trocado/)
  m = abrir({ totais: { ...ficha().totais, ve_frete_plataforma: true }, alteracoes: [] })
  h = await m.html()
  assert.equal(valorDe(h, 'Frete da plataforma'), '12,34')
  assert.match(texto(h), /Nenhuma alteração neste pedido\./)

  // ─── com permissão ───
  m = abrir({ ...PODE, aviso_nota: 'Fora do padrão a nota não sai sozinha.' })
  h = await m.html()
  assert.equal((h.match(/data-ficha-alterar/g) || []).length, 2)
  assert.equal((h.match(/data-ficha-tirar/g) || []).length, 2)
  t = texto(h)
  assert.match(t, /CEL-01 estoque 7 · Alterar/)
  assert.match(t, /CAPA-02 sem estoque · Alterar/)
  assert.match(t, /Fora do padrão a nota não sai sozinha\./)
  // Cada `pode_*` manda no seu botão.
  h = await abrir({ ...PODE, pode_incluir: false, pode_tirar: false }).html()
  assert.ok(!h.includes('data-ficha-incluir') && !h.includes('data-ficha-tirar') && h.includes('data-ficha-alterar'))
  h = await abrir({ ...PODE, numero: null }).html()
  assert.ok(!/data-ficha-(incluir|alterar|tirar)/.test(h) && !h.includes('Alterações'), 'sem o número do pedido')

  // ─── Trocar por ───
  const achados = { itens: Array.from({ length: 10 }, (_, i) => ({ sku: `NOVO-${i}`, nome: `Celular novo ${i}`, disponivel: i + 1 })), total: 23 }
  let gravar = () => ({})
  m = abrir(PODE, async (url, o) => (o.method === 'POST' ? gravar() : achados))
  const [cel, capa] = ficha().produtos
  m.s.abrir('trocar', cel)
  assert.match(texto(await m.html()), /Trocar por Só aparecem produtos com estoque disponível\. Cancelar Salvar/)
  m.s.caixa.q = 'ce'
  m.s.buscar()
  m.s.caixa.q = ' celular '
  m.s.buscar()
  assert.match(texto(await m.html()), /Buscando…/)
  assert.deepEqual(await m.digitado(), [250], 'espera parar de digitar')
  assert.deepEqual(m.chamadas.map((c) => c.url), ['/api/pedidos-venda/399001/produtos-com-estoque?q=celular&quantidade=1&sem=CEL-01'])
  h = await m.html()
  assert.equal((h.match(/data-ficha-achado/g) || []).length, 8)
  assert.match(texto(h), /NOVO-0 · disponível 1/)
  assert.match(texto(h), /Mostrando 8 de 23; continue digitando\./)
  await m.s.gravar()
  assert.equal(m.chamadas.length, 1, 'sem escolha não grava')
  m.s.escolher('NOVO-1')
  // A rede caiu: de novo com a MESMA chave; outra escolha, chave nova.
  gravar = () => { throw new Error('rede') }
  await m.s.gravar()
  assert.deepEqual(m.avisos.at(-1), ['erro', 'Não foi possível alterar agora. Tente de novo.'])
  gravar = () => { throw { data: { detail: { code: 'sem_estoque', message: 'O produto ficou sem estoque.' } } } }
  await m.s.gravar()
  assert.deepEqual(m.avisos.at(-1), ['erro', 'O produto ficou sem estoque.'])
  m.s.escolher('NOVO-2')
  gravar = () => ({})
  await m.s.gravar()
  const posts = m.chamadas.filter((c) => c.metodo === 'POST')
  assert.deepEqual(posts.map((c) => [c.url, c.body.sku_antes, c.body.sku_depois]), [
    ['/api/pedidos-venda/399001/trocar-produto', 'CEL-01', 'NOVO-1'], ['/api/pedidos-venda/399001/trocar-produto', 'CEL-01', 'NOVO-1'], ['/api/pedidos-venda/399001/trocar-produto', 'CEL-01', 'NOVO-2'],
  ])
  assert.ok(posts[0].chave && posts[0].chave.length >= 16, 'com a Idempotency-Key')
  assert.equal(posts[1].chave, posts[0].chave, 'a nova tentativa não grava duas vezes')
  assert.notEqual(posts[2].chave, posts[0].chave, 'outra escolha é outro pedido')
  assert.deepEqual(m.avisos.at(-1), ['ok', 'Produto trocado no pedido 261214ABC01X.'])
  assert.deepEqual(m.emitidos, [['mudou']])
  assert.equal(m.s.caixa, null, 'gravou: a caixa fecha')

  // ─── Incluir ───
  m.s.abrir('trocar', capa)
  assert.equal(m.s.caixa.quantidade, 2, 'o disponível é conferido para a quantidade do item')
  m.s.abrir('incluir')
  assert.equal(m.s.caixa.tipo, 'incluir', 'uma caixa por vez')
  assert.match(texto(await m.html()), /Incluir produto Entra com Qtd 1 e valor 0,01; o total da venda não muda\. Cancelar Incluir/)
  m.s.caixa.q = 'fone'
  m.s.buscar()
  await m.digitado()
  assert.equal(m.chamadas.at(-1).url, '/api/pedidos-venda/399001/produtos-com-estoque?q=fone&quantidade=1&sem=CEL-01&sem=CAPA-02&incluir=1')
  m.s.escolher('NOVO-3')
  gravar = () => ({ aviso: 'A nota precisa ser conferida.' })
  await m.s.gravar()
  assert.deepEqual([m.chamadas.at(-1).url, m.chamadas.at(-1).body], ['/api/pedidos-venda/399001/incluir-produto', { sku: 'NOVO-3' }])
  assert.deepEqual(m.avisos.at(-1), ['aviso', 'A nota precisa ser conferida.'])

  // ─── a lixeira ───
  m.s.abrir('tirar', capa)
  t = texto(await m.html())
  assert.match(t, /Tirar este produto do pedido\? Capa Inventada \(CAPA-02\) sai do pedido\. O valor dele \(40,00\) passa para Celular Inventado 128 GB: o total da venda e a nota continuam 1\.350,61\. Cancelar Tirar/)
  // Gravando: nada abre por cima, e a caixa não fecha.
  let soltar
  gravar = () => new Promise((ok) => { soltar = () => ok({}) })
  const indo = m.s.gravar()
  await esperar()
  m.s.fechar()
  m.s.abrir('incluir')
  assert.equal(m.s.caixa.tipo, 'tirar')
  assert.match(texto(await m.html()), /Tirando…/)
  await m.s.gravar()
  assert.equal(m.chamadas.filter((c) => c.url.endsWith('/tirar-produto')).length, 1, 'dois cliques, uma gravação')
  soltar()
  await indo
  assert.deepEqual(m.chamadas.at(-1).body, { sku: 'CAPA-02', sku_recebe: 'CEL-01' })
  assert.deepEqual(m.avisos.at(-1), ['ok', 'Produto tirado do pedido 261214ABC01X.'])

  // ─── o mesmo código em duas linhas: uma caixa só, na primeira ───
  m = abrir({ ...PODE, produtos: [ficha().produtos[1], ficha().produtos[0], ficha().produtos[1]] })
  for (const tipo of ['tirar', 'trocar']) {
    m.s.abrir(tipo, ficha().produtos[1])
    h = await m.html()
    assert.equal((h.match(/data-ficha-caixa/g) || []).length, 1, tipo)
    assert.ok(h.indexOf('data-ficha-caixa') < h.indexOf('CEL-01'), 'na primeira linha')
  }

  // ─── o pedido fake (17/12/2026): a lixeira no único produto e o pedido que fica sem produto ───
  const unico = { ...PODE, pode_tirar: false, produtos: [ficha().produtos[0]], totais: { ...ficha().totais, itens: 1, quantidades: 1, produtos: 1315.61, frete: 12, desconto: 0, total: 1327.61 } }
  m = abrir(unico, async () => ({}))
  h = await m.html()
  assert.equal((h.match(/data-ficha-tirar/g) || []).length, 1, 'a lixeira no último produto')
  m.s.abrir('tirar', ficha().produtos[0])
  assert.match(texto(await m.html()), /Celular Inventado 128 GB \(CEL-01\) sai do pedido e o pedido fica sem produto: nada fica reservado nem sai do estoque por ele\. O total da venda deixa de ser 1\.327,61 e a nota não sai sozinha\. Cancelar Tirar/)
  await m.s.gravar()
  assert.deepEqual(m.chamadas.at(-1).body, { sku: 'CEL-01', sku_recebe: '' })
  assert.deepEqual(m.emitidos, [['mudou']])
  // A ficha relida (o servidor já manda o pedido sem produto e os totais do espelho).
  const vazio = { ...unico, pode_tirar_o_unico: false, produtos: [], totais: { ...unico.totais, itens: 0, quantidades: 0, produtos: 0, desconto: 0, total: 12 } }
  h = await abrir(vazio).html()
  assert.ok(!h.includes('data-ficha-tirar') && !/data-ficha-produto[^s]/.test(h), 'sem produto e sem lixeira')
  assert.match(texto(h), /Produto Qtd Valor total — Totais/)
  for (const [r, v] of Object.entries({ 'Nº de itens': '0', 'Soma das quantidades': '0', 'Total dos itens': '0,00', 'Frete': '12,00', 'Desconto': '0,00', 'Total da venda': '12,00' })) assert.equal(valorDe(h, r), v, r)

  // ─── a busca vazia, sem achados e com erro ───
  let r = { itens: [], total: 0 }
  m = abrir(PODE, async () => { if (!r) throw new Error('x'); return r })
  m.s.abrir('incluir')
  m.s.caixa.q = 'nada'
  m.s.buscar()
  await m.digitado()
  assert.match(texto(await m.html()), /Nada encontrado com estoque disponível\./)
  r = null
  m.s.buscar()
  await m.digitado()
  assert.match(texto(await m.html()), /Não foi possível buscar agora\./)
  m.s.abrir('incluir')
  assert.equal(m.s.caixa, null, 'o mesmo botão de novo fecha')
}

function daConversa() {
  const d = sfc('AtendimentoConversa.vue')
  const tag = /<AtendimentoPedido\n[\s\S]*?\/>/.exec(d.template.content)[0]
  assert.deepEqual([...tag.matchAll(/\s(:?@?[a-z][a-z-]*)(?==)/g)].map((x) => x[1]).sort(), [
    ':key', 'ref', ':conversa', ':contexto', ':pedido-mkt', ':can-edit', ':leitura-ativa', ':atualizavel', ':painel', ':painel-carregando', ':painel-erro', ':emails-sinal', ':reclamacoes',
    '@fechar', '@atualizado', '@recarregar-painel', '@abrir-imagem', '@devolucao-respondida',
  ].sort())
  for (const n of ['AtendimentoPedido.vue', 'AtendimentoFichaProdutos.vue', 'AtendimentoFichaBusca.vue', 'AtendimentoFichaGrupo.vue']) {
    assert.doesNotMatch(sfc(n).template.content, /(?<!numero)Bling|margem/i, `${n}: a tela não fala disso`)
  }
}

;(async () => {
  await daLib()
  await doPainel()
  await doCupom()
  await doComprador()
  await doNomeEscondido()
  await dosProdutos()
  daConversa()
  console.log('ok: ficha-caixa')
})().catch((e) => { console.error(e); process.exit(1) })
