// Run from apps/web: node tests/chamados-plataformas-m771.cjs
// M-771 (11/12/2026), a TELA (itens 6–9 e 13): Pós-venda › Chamados segue o cadastro de Plataforma
// (Cadastros › Contas). O servidor (services/chamados.py, plataforma_canonica) devolve as opções e os
// totais das abas pelo CÓDIGO (ml, shopee...); a tela:
//  (a) o Plataforma ▾ (M-821: eram as abas): rótulo = Nome do cadastro ("ML", não "Mercado Livre");
//      ordem do cadastro, depois o Melhor Envio, depois o que está fora; marcar manda
//      ?plataforma=<código>;
//  (b) o nome em MAIÚSCULAS (a dica da Atualização "plataforma · ML", subtítulo da exclusão,
//      histórico) vem do cadastro; texto fora do cadastro continua como vinha;
//  (c) o aviso da exclusão com o artigo de hoje ("no ML", "na Shopee", "no Melhor Envio", "na
//      plataforma"); plataforma nova do cadastro: "na <Nome>";
//  (d) o botão Conciliação vai pela aba do código, só as 5 que têm aba lá;
//  (e) renomear e reordenar no cadastro muda o menu na hora, sem publicar código.
// Monta o ChamadosPainel.vue DE VERDADE (jsdom, servidor dublê, nada de rede) com o composable de
// verdade (composables/usePlataformas, a base M-756); as funções do item (b)–(d) rodam tiradas do
// próprio componente.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/chamados' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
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
const plat = requerer('~/composables/usePlataformas')
const ONZE = [['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site']]
const usarCadastro = (pares) => plat.aplicarPlataformas(pares.map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' })))
usarCadastro(ONZE)

let G = null
const AUTO = {
  ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
  onBeforeUnmount: Vue.onBeforeUnmount, onMounted: Vue.onMounted,
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useToasts: () => ({ push() {}, success() {}, error() {}, warning() {}, info() {} }),
  useAuthStore: () => ({ user: G.user }),
  useCan: () => Vue.computed(() => true),
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ replace: async () => {} }), // M-830: a aba do administrador vai para o endereço
}
const fontePainel = ler('../components/ChamadosPainel.vue')
function componente(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return mod.exports.default
}
const Painel = componente('../components/ChamadosPainel.vue')
const nada = { render: () => null }
const STUBS = {
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  NuxtLink: { props: ['to'], setup: (_p, { slots, attrs }) => () => Vue.h('a', attrs, slots.default?.()) },
  ChamadoServidor: nada, ChamadosIa: nada, InformarThreemaModal: nada, ObservacaoPopover: nada, ChamadoConversa: nada,
  AtendimentoIconePlataforma: nada, LayoutColunasMenu: nada, SelecaoLoteBarra: nada, SelecaoLoteCaixa: nada, SelecaoLoteResultado: nada,
}

// ---------------------------------------------------------------- servidor dublê (como o da M-771)
function linha(id, o) {
  return {
    id, data: '2026-12-01', pedido_bling: null, pedido_marketplace: null, plataforma: 'shopee', conta: 'Teste',
    produto: 'produto de teste', sku: 'zz-teste', status_bling: 'Problemas', status_bling_atual: 'Problemas',
    origem: 'devolucao', origem_ref: null, chamado: null, chamado_url: null, canal: 'manual', chamado_de_tela: false,
    leitura_robo_at: null, alterar_status_bling: null, valor_recuperado: null, auto_ligada: false, auto_dias: null,
    auto_mensagem: null, auto_ultimo_envio_at: null, auto_proximo_envio_at: null, resolvido: false, resolvido_at: null,
    observacao: null, created_at: '2026-12-01T12:00:00Z', updated_at: '2026-12-01T12:00:00Z', mensagens_total: 0,
    ultima_mensagem_at: null, status_plataforma: null, status_plataforma_at: null, status_aba: 'analise_humano',
    status_aba_at: null, ultima_resposta_at: null, ultima_resposta_direcao: null, ultima_resposta_autor: null, anexos_auto: [],
    revisao_estado: 'falta', revisao_ate: null, revisao_motivo: null, revisao_por_nome: null,
    ...o,
  }
}
// A coluna guarda como cada caminho gravou ("mercado livre", "ml", "Tik Tok"...); o servidor da
// M-771 junta pela chave canônica = o código do cadastro.
const CANONICA = { 'mercado livre': 'ml', ml: 'ml', 'tik tok': 'tiktok', tiktok: 'tiktok', shopee: 'shopee', amazon: 'amazon', temu: 'temu', 'melhor envio': 'melhor envio', xpto: 'xpto' }
function mundo({ servidorDeHoje = false } = {}) {
  const w = {
    user: { role: 'admin', permissions: {} },
    chamadas: [],
    chamados: [
      linha('c1', { plataforma: 'mercado livre', ultima_resposta_at: '2026-12-10T12:00:00Z', ultima_resposta_direcao: 'recebida', ultima_resposta_autor: 'monitor' }),
      linha('c2', { plataforma: 'ml' }),
      linha('c3', { plataforma: 'shopee', ultima_resposta_at: '2026-12-10T12:00:00Z', ultima_resposta_direcao: 'recebida', ultima_resposta_autor: 'monitor' }),
      linha('c4', { plataforma: 'Tik Tok' }),
      linha('c5', { plataforma: 'amazon' }),
      linha('c6', { plataforma: 'temu' }),
      linha('c7', { plataforma: 'melhor envio' }),
      linha('c8', { plataforma: 'xpto' }),
      // o autor gravado como na produção (236 mensagens "Mercado Livre")
      linha('c9', { plataforma: 'ml', ultima_resposta_at: '2026-12-10T12:00:00Z', ultima_resposta_direcao: 'recebida', ultima_resposta_autor: 'Mercado Livre' }),
      linha('c10', { plataforma: 'ml', ultima_resposta_at: '2026-12-10T12:00:00Z', ultima_resposta_direcao: 'recebida', ultima_resposta_autor: 'Bruna · atendente Mercado Livre' }),
    ],
  }
  w.api = async (url, opts = {}) => {
    w.chamadas.push([opts.method || 'GET', url])
    await new Promise((r) => setTimeout(r, 0))
    if (url.startsWith('/api/chamados?')) {
      const pedida = new URLSearchParams(url.split('?')[1]).get('plataforma')
      // servidorDeHoje: o servidor ANTES da M-771 (chave 'mercado livre', o resto em minúsculas)
      const chave = servidorDeHoje
        ? (c) => ({ ml: 'mercado livre', 'tik tok': 'tiktok' })[(c.plataforma || '').trim().toLowerCase()] ?? (c.plataforma || '').trim().toLowerCase()
        : (c) => CANONICA[(c.plataforma || '').trim().toLowerCase()]
      const items = w.chamados.filter((c) => !pedida || chave(c) === pedida || (!servidorDeHoje && chave(c) === CANONICA[pedida]))
      const totais = {}
      for (const c of w.chamados) totais[chave(c)] = (totais[chave(c)] || 0) + 1
      return { items, total: items.length, limit: 100, offset: 0, plataformas: Object.keys(totais).sort(), plataforma_totais: totais, contas: [], pode_encerrar: true }
    }
    if (url === '/api/chamados/situacoes') return { nomes: ['Em aberto'] }
    throw Object.assign(new Error('404'), { statusCode: 404, data: { detail: 'not_found' } })
  }
  return w
}
const esperar = async () => { for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const limpo = (s) => (s || '').replace(/\s+/g, ' ').trim()

// ---------------------------------------------------------------- as funções tiradas do componente
function funcoes() {
  const { descriptor } = parse(fontePainel, { filename: 'ChamadosPainel.vue' })
  const src = ts.createSourceFile('p.ts', descriptor.scriptSetup.content, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  const NOMES = ['cadastroPlataformas', 'APELIDOS_PLATAFORMA', 'chavePlataforma', 'nomePlataforma', 'FORA_DO_CADASTRO', 'rotuloPlataforma',
    'quemFalou', 'ARTIGO_PLATAFORMA', 'plataformaNa', 'ABA_CONCILIACAO', 'linkConciliacao', 'subtituloLinha']
  const nomeDe = (s) => (ts.isFunctionDeclaration(s) ? s.name?.text : ts.isVariableStatement(s) ? s.declarationList.declarations[0].name.getText(src) : null)
  const partes = NOMES.map((n) => {
    const st = src.statements.find((s) => nomeDe(s) === n)
    assert.ok(st, `${n} existe no componente`)
    return ts.transpileModule(st.getText(src), { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  })
  const canConciliacao = { value: true }
  return new Function('usePlataformas', 'canConciliacao', `${partes.join('\n')}\nreturn { ${NOMES.join(', ')} }`)(plat.usePlataformas, canConciliacao)
}

;(async () => {
  // (a) o Plataforma ▾ montado (o reka-ui é uma casca: o menu fica na página)
  G = mundo()
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Painel) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  const menu = el.querySelector('[data-menu-plataforma]')
  assert.ok(menu, 'achou o Plataforma ▾')
  const rotulo = (label) => [...label.querySelectorAll('span')].map((x) => limpo(x.textContent)).join(' ')
  assert.equal(rotulo(menu.querySelector('label')), 'Todas 10')
  const abas = () => [...menu.querySelectorAll('label')].slice(1).map(rotulo)
  assert.deepEqual(abas(), ['ML 4', 'Shopee 1', 'Amazon 1', 'Temu 1', 'TikTok 1', 'Melhor Envio 1', 'xpto 1'],
    'Nome do cadastro; ordem do cadastro, depois Melhor Envio, depois o resto')
  // A dica da Atualização: o nome em maiúsculas vem do cadastro ("ML", não "MERCADO LIVRE")
  const ultima = (id) => el.querySelector(`#chamado-${id} [data-coluna="atualizacao"] span`)?.getAttribute('title') || ''
  assert.match(ultima('c1'), /plataforma · ML\b/)
  assert.match(ultima('c3'), /plataforma · SHOPEE\b/)
  // o autor gravado "Mercado Livre" continua curto na coluna estreita (o Nome do ml no cadastro)
  assert.match(ultima('c9'), /plataforma · ML\b/)
  assert.match(ultima('c10'), /plataforma · Bruna · atendente ML\b/)
  // marcar ML no menu manda o código e traz os 4 ("mercado livre" e "ml" gravados)
  G.chamadas.length = 0
  menu.querySelector('[data-plataforma="ml"]').click()
  await esperar()
  const pedido = G.chamadas.map(([, u]) => u).find((u) => u.startsWith('/api/chamados?'))
  assert.equal(new URLSearchParams(pedido.split('?')[1]).get('plataforma'), 'ml')
  assert.deepEqual([...el.querySelectorAll('tbody tr[id^="chamado-"]')].map((tr) => tr.id), ['chamado-c1', 'chamado-c2', 'chamado-c9', 'chamado-c10'])

  // o botão do menu mostra a escolhida; desmarcar volta a Todas
  assert.equal(limpo(el.querySelector('[data-filtro-plataforma]').textContent), 'ML')
  menu.querySelector('[data-plataforma="ml"]').click()
  await esperar()
  assert.equal(limpo(el.querySelector('[data-filtro-plataforma]').textContent), 'Plataforma')
  assert.equal(el.querySelectorAll('tbody tr[id^="chamado-"]').length, 10)

  // (e) renomear e reordenar no cadastro: o menu muda na hora
  usarCadastro([['shopee', 'Shopee'], ['tiktok', 'TikTok'], ['ml', 'Mercado Livre'], ['amazon', 'Amazon'], ['temu', 'Temu']])
  await esperar()
  assert.deepEqual(abas(), ['Shopee 1', 'TikTok 1', 'Mercado Livre 4', 'Amazon 1', 'Temu 1', 'Melhor Envio 1', 'xpto 1'])
  // a dica da Atualização acompanha o cadastro: maiúsculas pelo item 7; o autor gravado com o Nome do cadastro
  assert.match(ultima('c1'), /plataforma · MERCADO LIVRE\b/)
  assert.match(ultima('c9'), /plataforma · Mercado Livre\b/)
  usarCadastro(ONZE)
  await esperar()
  app.unmount()
  el.remove()

  // (f) a tela com o servidor de antes da M-771 (chave 'mercado livre'): mesmo menu, ML em 1º;
  // marcar ML manda o valor antigo, que aquele servidor entende.
  G = mundo({ servidorDeHoje: true })
  const el2 = document.createElement('div')
  document.body.appendChild(el2)
  const app2 = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Painel) }) })
  app2.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app2.component(n, c)
  app2.mount(el2)
  await esperar()
  const menu2 = el2.querySelector('[data-menu-plataforma]')
  const abas2 = () => [...menu2.querySelectorAll('label')].slice(1).map(rotulo)
  assert.deepEqual(abas2(), ['ML 4', 'Shopee 1', 'Amazon 1', 'Temu 1', 'TikTok 1', 'Melhor Envio 1', 'xpto 1'],
    'com o servidor de antes: o menu é o mesmo (a chave "mercado livre" junta só o que ele juntava)')
  G.chamadas.length = 0
  menu2.querySelector('[data-plataforma="mercado livre"]').click()
  await esperar()
  const pedido2 = G.chamadas.map(([, u]) => u).find((u) => u.startsWith('/api/chamados?'))
  assert.equal(new URLSearchParams(pedido2.split('?')[1]).get('plataforma'), 'mercado livre')
  app2.unmount()
  el2.remove()

  // (b)–(d) as funções do componente
  const f = funcoes()
  assert.equal(f.nomePlataforma('Mercado Livre'), 'ml')
  assert.equal(f.nomePlataforma(' meli '), 'ml')
  assert.equal(f.nomePlataforma('Tik Tok'), 'tiktok')
  assert.equal(f.nomePlataforma('AliExpress'), 'aliexpress', 'o Nome do cadastro também é reconhecido')
  assert.equal(f.nomePlataforma('Melhor  Envio'), 'melhor  envio', 'fora do cadastro: como antes (minúsculas)')
  assert.equal(f.nomePlataforma(null), '')
  assert.equal(f.rotuloPlataforma('mercado livre'), 'ML')
  assert.equal(f.rotuloPlataforma('melhor envio'), 'Melhor Envio')
  assert.equal(f.rotuloPlataforma('xpto'), 'xpto')
  assert.equal(f.quemFalou({ plataforma: 'ml' }, 'recebida', 'monitor'), 'plataforma · ML')
  assert.equal(f.quemFalou({ plataforma: null }, 'recebida', null), 'plataforma · PLATAFORMA')
  assert.equal(f.quemFalou({ plataforma: 'shopee' }, 'recebida', 'Ana (Shopee)'), 'plataforma · Ana (Shopee)', 'o autor de verdade continua')
  // M-1029 (Prévia 180): o subtítulo da linha da janela sem o nome da plataforma (o símbolo vai no título)
  assert.equal(f.subtituloLinha({ plataforma: 'mercado livre', chamados: [{ conta: 'Aguiar 2', produto: 'Mala' }] }), 'Aguiar 2 · Mala')
  assert.equal(f.subtituloLinha({ plataforma: null, chamados: [{ plataforma: 'tiktok', conta: 'X', produto: '' }] }), 'X')
  // (c) o aviso com o artigo
  assert.equal(f.plataformaNa('mercado livre'), 'no ML')
  assert.equal(f.plataformaNa('shopee'), 'na Shopee')
  assert.equal(f.plataformaNa('tik tok'), 'na TikTok')
  assert.equal(f.plataformaNa('amazon'), 'na Amazon')
  assert.equal(f.plataformaNa('temu'), 'na Temu')
  assert.equal(f.plataformaNa('melhor envio'), 'no Melhor Envio')
  assert.equal(f.plataformaNa('xpto'), 'na plataforma')
  assert.equal(f.plataformaNa(null), 'na plataforma')
  assert.equal(f.plataformaNa('carrefour'), 'na Carrefour', 'do cadastro sem artigo fixo: "na <Nome>"')
  // (d) Conciliação: a aba é o código; só as 5
  const conc = (p) => f.linkConciliacao({ plataforma: p, pedido_bling: '900001' })?.query.tab ?? null
  assert.deepEqual(['mercado livre', 'ml', 'shopee', 'Tik Tok', 'amazon', 'temu', 'magalu', 'melhor envio', null].map(conc),
    ['ml', 'ml', 'shopee', 'tiktok', 'amazon', 'temu', null, null, null])
  assert.equal(f.linkConciliacao({ plataforma: 'ml', pedido_bling: null }), null)

  // os textos fixos saíram (o menu e o aviso vêm do cadastro)
  assert.doesNotMatch(fontePainel, /const NOME_ABA\b|const ORDEM_ABA\b|const PLATAFORMA_NA\b/)
  console.log('ok — chamados (M-771, tela): Plataforma ▾ pelo código com o Nome e a ordem do cadastro, maiúsculas do cadastro, aviso com artigo, Conciliação pelo código, cadastro novo na hora')
})().catch((e) => { console.error(e); process.exit(1) })
