// Run from apps/web: node tests/importacao-cotacao-m990.cjs
// M-990 (Prévia 157, Parte D, 16/12/2026; o dono aprovou as fotos) — Compras › Celular/Eletro/Mala:
// a Cotação em lista (igual nos três), a sub-aba Simulador e as janelas Simular fator e Fotos. O
// servidor é o das M-987 a M-989 (aqui, uma API falsa com os números do pedido: Simulador com o câmbio
// 5,7691 e US$ 20,38 × 2.050 → fator 2,05; a airfryer, US$ 19,30 × 2.270 com o câmbio 5,70 → fator
// 2,03, chega por R$ 223,84, preço base R$ 240,00). Partes:
//  1. as regras soltas (lib/importacaoCotacao.ts): números brasileiros, o que se digita, os valores do
//     produto e o `proprio` (só o que muda), os textos;
//  2. a Cotação DE VERDADE (components/ImportacaoCotacao.vue, com as janelas e as caixas de verdade):
//     a barra e a contagem, as colunas, a setinha da Descrição, "—" e o número das Fotos, o Simular só
//     com Valor USD, a busca, o Layout ▾ (colunas e Filtrar), gravar na linha (600 ms, sem piscar), a
//     lixeira, + Incluir produto, + Incluir fornecedor (só o administrador), a releitura de 60 s e os
//     pulos, o Celular vazio, quem só vê;
//  3. a janela Simular fator: os grupos, o câmbio editável, o `proprio` só com o que mudou, "Usar fator
//     2,03", a linha atualizada (fator, Fotos +1, o preço base igual) e o aviso do PDF que não subiu;
//  4. a janela Fotos: "Nenhuma foto ainda", a pasta, Anexar e arrastar, o PDF como "PDF", a recusa do
//     tipo, o ✕ com a pergunta;
//  5. a aba Simulador DE VERDADE (components/ImportacaoSimulador.vue): os grupos, o câmbio do dia
//     travado, alíquotas em % (gravadas em fração), o quadro Teste e "Fator: 2,05", quem só vê, sem câmbio;
//  6. a página (pages/importacao.vue) e o acesso dos grupos (lib/acessoGrupos.ts): o Simulador é a
//     última sub-aba nos três, a Cotação e o Simulador são os componentes, a matriz e a Cotação do
//     Celular saíram (o custo do lote antigo ainda lê os parâmetros guardados).
process.env.TZ = 'America/Sao_Paulo'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement',
  'HTMLTextAreaElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'FormData',
  'File', 'Blob', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileStyle } = require('vue/compiler-sfc')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const LIBS = {}
function lib(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, (nome) => LIBS[nome] || require(nome))
  return mod.exports
}
LIBS['~/lib/importacaoFiltros'] = lib('../lib/importacaoFiltros.ts')
const R = LIBS['~/lib/importacaoCotacao'] = lib('../lib/importacaoCotacao.ts')
LIBS['~/composables/useOrdemColunas'] = require('./topo-cadastros.cjs').pecaDaOrdem({ onMounted: Vue.onMounted, localStorage: window.localStorage })

const icone = { render: () => Vue.h('i') }
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
// O Popover do reka-ui como dublê: o menu aparece no lugar (sempre aberto).
const REKA = {
  PopoverRoot: passa,
  PopoverTrigger: passa,
  PopoverPortal: passa,
  PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', { ...attrs }, slots.default?.()) },
}
const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
const espera = (ms) => new Promise((r) => setTimeout(r, ms))
const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await espera(0) } }
const copia = (x) => JSON.parse(JSON.stringify(x))

function componenteDe(rel) {
  const file = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(file, 'utf8'), { filename: file })
  assert.deepEqual(errors, [], `${rel}: parse`)
  const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const css = compileStyle({ source: descriptor.styles.map((s) => s.content).join('\n'), filename: file, id: 'data-v-x', scoped: true })
  assert.deepEqual(css.errors, [], `${rel}: CSS`)
  const mod = { exports: {} }
  const requerer = (nome) => {
    if (nome === 'vue') return Vue
    if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
    if (nome === 'reka-ui') return REKA
    if (LIBS[nome]) return LIBS[nome]
    throw new Error(`import inesperado em ${rel}: ${nome}`)
  }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return { C: mod.exports.default, descriptor, fonte: fs.readFileSync(file, 'utf8'), css: css.code }
}

// ─── o servidor de mentira ─────────────────────────────────────────────────────────────────────
const SIMULADOR = {
  frete_seguro_usd: 6500, frete_nacional_brl: 3000, inspecao_usd: 300,
  aliquota_ii: 0.18, aliquota_ipi: 0.0975, aliquota_pis: 0.021, aliquota_cofins: 0.0965, aliquota_afrmm: 0.08,
  armazenagem_brl: 2500, corretagem_cambio_brl: 300, despachante_honorarios_brl: 1500, despachante_sda_brl: 400,
  taxa_bl_brl: 600, taxa_siscomex_brl: 154.23,
  aliquota_icms: 0.18, aliquota_impostos_fed: 0.1125, aliquota_taxas_gerais: 0.02, aliquota_intermediacao: 0.03,
  cambio_dia: 5.7691, data_cambio: '2026-12-16', pode_editar: true,
}
const AIR = 'airfryer vidro UAF001 M1 110/220v'
const item = (id, produto, fornecedor, o = {}) => ({
  id, categoria: 'eletro', produto, descricao: null, moq: null, valor_usd: null, valor_brl: null, fator: null,
  fornecedor_id: fornecedor ? `f-${fornecedor}` : null, fornecedor_nome: fornecedor, simulador_proprio: {}, arquivos: 0,
  criado_por_nome: 'eduardo', criado_em: '2026-12-16T12:00:00Z', atualizado_em: '2026-12-16T12:00:00Z', ...o,
})
// Os 9 produtos do Eletro, de 4 fornecedores (a contagem do pedido).
const ELETRO = () => [
  item('c-air', AIR, 'anbolife', { descricao: 'Air fryer de vidro 4,5 L, 1.200 W\nCesto removível', moq: 2270, valor_usd: 19.3, valor_brl: 240 }),
  item('c-pan', 'panela elétrica 5L', 'anbolife', { moq: 1500, valor_usd: 12.4, valor_brl: 150, arquivos: 1 }),
  item('c-cha', 'chaleira inox 1,8L', 'anbolife', { moq: 3000, valor_brl: 89.9 }),
  item('c-liq', 'liquidificador 600W', 'ningbo kitchen', { moq: 1800, valor_usd: 9.75 }),
  item('c-bat', 'batedeira planetária', 'ningbo kitchen', { valor_usd: 31.2, arquivos: 3 }),
  item('c-fer', 'ferro a vapor', 'zhongshan home', { valor_usd: 6.1 }),
  item('c-asp', 'aspirador vertical', 'zhongshan home', { descricao: 'Sem fio, bateria 2.000 mAh' }),
  item('c-caf', 'cafeteira italiana', 'são paulo trading', { valor_usd: 4.5 }),
  item('c-sec', 'secador de cabelo', 'são paulo trading', { valor_usd: 7.8, moq: 5000 }),
]
const erro = (status, detail) => Object.assign(new Error(String(status)), { status, statusCode: status, data: { detail } })
const servidor = {}
const chamadas = []
const perguntas = []
const respostas = []
const toasts = []
function reiniciarServidor() {
  Object.assign(servidor, {
    sim: copia(SIMULADOR),
    itens: { eletro: ELETRO(), celular: [], mala: [item('c-mala', 'mala listrada 20', 'king trading', { categoria: 'mala', valor_usd: 22 })] },
    arquivos: { 'c-pan': [{ id: 'a-pan1', nome: 'panela.jpg', tipo: 'foto', tamanho: 120000, enviado_por_nome: 'eduardo', enviado_em: '2026-12-15T15:00:00Z' }] },
    fornecedores: ['anbolife', 'ningbo kitchen', 'zhongshan home', 'são paulo trading', 'king trading'],
    pdfFalha: null,
    megaFora: false,
    segurar: {},
    falhar: new Set(),
    novos: 0,
  })
  chamadas.length = 0
  perguntas.length = 0
  respostas.length = 0
  toasts.length = 0
}
function todos() {
  return Object.values(servidor.itens).flat()
}
function conta({ valor_unitario_usd: v, quantidade: q, proprio }) {
  const cambio = proprio?.cambio ?? servidor.sim.cambio_dia
  if (cambio == null) throw erro(422, { code: 'sem_cambio' })
  const fator = v === 20.38 && q === 2050 && proprio?.cambio == null ? 2.05
    : v === 19.3 && q === 2270 && cambio === 5.7 ? 2.03 : 2.1
  const fob = v * q
  const ii = servidor.sim.aliquota_ii
  const total = fob * fator
  return {
    cambio, data_cambio: '2026-12-16', cambio_proprio: proprio?.cambio != null,
    linhas: [
      { label: 'Valor FOB', usd: fob, brl: fob * cambio, aliquota: null, destaque: false },
      { label: 'II', usd: fob * ii, brl: fob * ii * cambio, aliquota: ii, destaque: false },
      { label: 'Total do processo', usd: total, brl: total * cambio, aliquota: null, destaque: true },
    ],
    total_processo_usd: total, total_processo_brl: total * cambio,
    valor_unidade_usd: v * fator, valor_unidade_brl: fator === 2.03 ? 223.84 : Math.round(v * fator * cambio * 100) / 100,
    fator,
  }
}
const listaDeArquivos = (it) => ({ pasta: `/uranyx/Cotação/${it.produto}`, arquivos: copia(servidor.arquivos[it.id] ?? []), pode_editar: servidor.podeEditarFotos ?? true })
async function apiFalsa(url, opts = {}) {
  const metodo = opts.method || 'GET'
  const [rota, qs] = url.split('?')
  const q = Object.fromEntries(new URLSearchParams(qs))
  const corpo = opts.body instanceof window.FormData ? opts.body.getAll('files').map((f) => f.name) : opts.body
  chamadas.push(`${metodo} ${url}${corpo === undefined ? '' : ` ${JSON.stringify(corpo)}`}`)
  const chave = `${metodo} ${rota}`
  if (servidor.segurar[chave]) await servidor.segurar[chave].promessa
  if (servidor.falhar.has(chave)) throw erro(500, { code: 'erro_teste' })
  await Promise.resolve()
  if (rota === '/api/importacao/simulador' && metodo === 'GET') return copia(servidor.sim)
  if (rota === '/api/importacao/simulador' && metodo === 'PATCH') {
    for (const [k, v] of Object.entries(opts.body)) servidor.sim[k] = v
    return copia(servidor.sim)
  }
  if (rota === '/api/importacao/simulador/calcular') return conta(opts.body)
  if (rota === '/api/importacao/cotacao-itens' && metodo === 'GET') return copia(servidor.itens[q.categoria] ?? [])
  if (rota === '/api/importacao/cotacao-itens' && metodo === 'POST') {
    const novo = item(`c-novo-${++servidor.novos}`, opts.body.produto ?? '', null, { categoria: opts.body.categoria })
    servidor.itens[opts.body.categoria].push(novo)
    return copia(novo)
  }
  if (rota === '/api/financeiro/agentes/fornecedor' && metodo === 'POST') {
    if (servidor.fornecedores.includes(opts.body.nome)) throw erro(409, { code: 'nome_repetido', mensagem: 'Já existe um fornecedor com esse nome.' })
    servidor.fornecedores.push(opts.body.nome)
    return { id: `f-${opts.body.nome}`, nome: opts.body.nome }
  }
  const m = /^\/api\/importacao\/cotacao-itens\/([^/]+)(?:\/(usar-fator|arquivos)(?:\/([^/]+))?)?$/.exec(rota)
  if (m) {
    const [, id, sub, arq] = m
    const it = todos().find((x) => x.id === id)
    if (!it) throw erro(404, { code: 'nao_encontrado' })
    if (!sub && metodo === 'PATCH') {
      for (const [k, v] of Object.entries(opts.body)) it[k] = v
      if ('fornecedor_id' in opts.body) it.fornecedor_nome = String(opts.body.fornecedor_id ?? '').replace(/^f-/, '') || null
      it.atualizado_em = '2026-12-16T13:00:00Z'
      return copia(it)
    }
    if (!sub && metodo === 'DELETE') {
      for (const k of Object.keys(servidor.itens)) servidor.itens[k] = servidor.itens[k].filter((x) => x.id !== id)
      return null
    }
    if (sub === 'usar-fator') {
      const calc = conta({ valor_unitario_usd: opts.body.valor_usd ?? it.valor_usd, quantidade: opts.body.quantidade, proprio: opts.body.proprio })
      Object.assign(it, { fator: calc.fator, moq: opts.body.quantidade, valor_usd: opts.body.valor_usd ?? it.valor_usd, simulador_proprio: opts.body.proprio ?? {} })
      let pdf
      if (servidor.pdfFalha) pdf = { ok: false, nome: null, aviso: servidor.pdfFalha }
      else {
        const nome = `simulacao fator ${String(calc.fator).replace('.', ',')}.pdf`
        ;(servidor.arquivos[id] ??= []).push({ id: `a-${id}-${(servidor.arquivos[id] ?? []).length + 1}`, nome, tipo: 'pdf', tamanho: 9000, enviado_por_nome: 'eduardo', enviado_em: '2026-12-16T14:00:00Z' })
        it.arquivos = servidor.arquivos[id].length
        pdf = { ok: true, nome, aviso: null }
      }
      return { item: copia(it), calculo: calc, pdf }
    }
    if (sub === 'arquivos' && !arq && metodo === 'GET') return listaDeArquivos(it)
    if (sub === 'arquivos' && !arq && metodo === 'POST') {
      const files = opts.body.getAll('files')
      if (!files.length) throw erro(400, { code: 'no_files' })
      const recusados = files.filter((f) => !/\.(jpe?g|png|heic|webp|pdf)$/i.test(f.name)).map((f) => f.name)
      if (recusados.length) throw erro(400, { code: 'tipo_nao_aceito', arquivos: recusados })
      if (servidor.megaFora) throw erro(503, { code: 'mega_sidecar' })
      const lista = (servidor.arquivos[id] ??= [])
      for (const f of files) {
        lista.push({ id: `a-${id}-${lista.length + 1}-${f.name}`, nome: f.name, tipo: /\.pdf$/i.test(f.name) ? 'pdf' : 'foto', tamanho: f.size, enviado_por_nome: 'eduardo', enviado_em: '2026-12-16T15:30:00Z' })
      }
      it.arquivos = lista.length
      return listaDeArquivos(it)
    }
    if (sub === 'arquivos' && arq && metodo === 'DELETE') {
      servidor.arquivos[id] = (servidor.arquivos[id] ?? []).filter((a) => a.id !== decodeURIComponent(arq))
      it.arquivos = servidor.arquivos[id].length
      return servidor.megaFora
        ? { ok: true, mega: false, aviso: 'Saiu da lista, mas o MEGA não levou o arquivo para a lixeira.' }
        : { ok: true, mega: true, aviso: null }
    }
  }
  throw new Error(`rota inesperada: ${metodo} ${url}`)
}
function segura() {
  let soltar
  const promessa = new Promise((r) => { soltar = r })
  return { promessa, soltar }
}
const gravacoes = () => chamadas.filter((c) => !c.startsWith('GET '))

Object.assign(globalThis, {
  useApi: () => ({ api: async () => { throw new Error('usa o api de quem abriu') }, url: (p) => `https://davinci.invalid${p}` }),
  useAuthStore: () => ({ isAdmin: true, user: { role: 'admin', permissions: {} } }),
  useToasts: () => ({
    success: (t, x) => toasts.push(['success', t, x]),
    error: (t, x) => toasts.push(['error', t, x]),
    warning: (t, x) => toasts.push(['warning', t, x]),
    info: (t, x) => toasts.push(['info', t, x]),
  }),
})
const perguntar = (t) => { perguntas.push(t); return respostas.length ? respostas.shift() : true }
window.confirm = perguntar
globalThis.confirm = perguntar

// ─── a tela ────────────────────────────────────────────────────────────────────────────────────
const COTACAO = componenteDe('../components/ImportacaoCotacao.vue')
const SIMULADOR_ABA = componenteDe('../components/ImportacaoSimulador.vue')
const SIMULAR = componenteDe('../components/ImportacaoSimularFator.vue')
const FOTOS = componenteDe('../components/ImportacaoCotacaoFotos.vue')
const CAMPOS = componenteDe('../components/ImportacaoSimuladorCampos.vue')
const CONTA = componenteDe('../components/ImportacaoSimuladorConta.vue')
const CAIXAS = componenteDe('../components/ImportacaoCaixas.vue')

// A lista do Fornecedor (a de verdade é testada em tests/importacao-m754.cjs): o dublê mostra o nome e,
// clicado, escolhe o `proximoFornecedor`.
let proximoFornecedor = null
const fornecedoresMontados = []
const FORNECEDOR = {
  props: { valor: null, nome: null, api: null, desligado: Boolean, rotulo: null, compacto: Boolean, pelaEsquerda: Boolean },
  emits: ['escolher'],
  setup(p, { emit }) {
    fornecedoresMontados.push(p)
    return () => Vue.h('button', {
      type: 'button', 'data-fornecedor-lista': '', disabled: p.desligado || undefined,
      onClick: () => { if (proximoFornecedor) emit('escolher', proximoFornecedor) },
    }, p.nome || 'Escolher fornecedor')
  },
}
const avisosVue = []
function registrar(app) {
  app.component('ImportacaoCaixas', CAIXAS.C)
  app.component('ImportacaoFornecedor', FORNECEDOR)
  app.component('ImportacaoSimularFator', SIMULAR.C)
  app.component('ImportacaoCotacaoFotos', FOTOS.C)
  app.component('ImportacaoSimuladorCampos', CAMPOS.C)
  app.component('ImportacaoSimuladorConta', CONTA.C)
  app.config.warnHandler = (m) => avisosVue.push(m)
}
let aberta = null
function limpar() {
  if (aberta) aberta.unmount()
  aberta = null
  for (const n of [...document.body.childNodes]) n.remove()
}
async function montarCotacao({ categoria = 'eletro', podeEditar = true, podeExcluir = true, admin = true } = {}) {
  limpar()
  fornecedoresMontados.length = 0
  const raiz = document.createElement('div')
  document.body.appendChild(raiz)
  const comp = Vue.ref(null)
  const app = Vue.createApp({ setup: () => () => Vue.h(COTACAO.C, { ref: comp, categoria, podeEditar, podeExcluir, admin, api: apiFalsa }) })
  registrar(app)
  app.mount(raiz)
  aberta = app
  await tick()
  return { comp, raiz }
}
async function montarSimulador() {
  limpar()
  const raiz = document.createElement('div')
  document.body.appendChild(raiz)
  const comp = Vue.ref(null)
  const app = Vue.createApp({ setup: () => () => Vue.h(SIMULADOR_ABA.C, { ref: comp, api: apiFalsa }) })
  registrar(app)
  app.mount(raiz)
  aberta = app
  await tick()
  return { comp, raiz }
}

const $ = (s, r = document) => r.querySelector(s)
const $$ = (s, r = document) => [...r.querySelectorAll(s)]
const clicar = async (el) => { assert.ok(el, 'o que clicar'); el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const digitar = async (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }
const mudar = async (el, v) => { if (v !== undefined) el.value = v; el.dispatchEvent(new window.Event('change', { bubbles: true })); await tick() }
const marcar = async (el, sim) => { el.checked = sim; el.dispatchEvent(new window.Event('change', { bubbles: true })); await tick() }
const acao = (nome, r = document) => $(`[data-acao="${nome}"]`, r)
const linha = (id) => $(`tr[data-item="${id}"]`)
const linhasIds = () => $$('tbody tr[data-item]').map((tr) => tr.getAttribute('data-item'))
const celula = (id, chave) => $(`[data-celula="${chave}"]`, linha(id))
const cabecalho = () => $$('thead th').map(texto)
const contagem = () => texto($('[data-contagem-cotacao]'))

;(async () => {
  reiniciarServidor()
  // ═══════════════════════════════════════════════════════════════ 1. as regras
  {
    assert.equal(R.textoUsd(19.3), 'US$ 19,30')
    assert.equal(R.textoReais(240), 'R$ 240,00')
    assert.equal(R.textoReais(223.84), 'R$ 223,84')
    assert.equal(R.textoInteiro(2270), '2.270')
    assert.equal(R.textoFator(2.03), '2,03')
    assert.equal(R.textoCambio(5.7691), '5,7691')
    assert.equal(R.textoCambio(5.7), '5,70')
    assert.equal(R.textoPct(0.18), '18,00%')
    assert.equal(R.textoPct(0.0975), '9,75%')
    for (const f of [R.textoUsd, R.textoReais, R.textoInteiro, R.textoFator, R.textoCambio, R.textoPct]) assert.equal(f(null), '—', 'vazio = "—"')
    assert.equal(R.textoDecimal(6500), '6.500,00')
    // O que se digita: o formato brasileiro, o ponto decimal sem milhar e os símbolos ignorados.
    assert.equal(R.lerNumero('6.500,00'), 6500)
    assert.equal(R.lerNumero('19,3'), 19.3)
    assert.equal(R.lerNumero('5.70'), 5.7)
    assert.equal(R.lerNumero('US$ 19,30'), 19.3)
    assert.equal(R.lerNumero('R$ 240'), 240)
    assert.equal(R.lerNumero('18%'), 18)
    assert.equal(R.lerNumero('  '), null)
    assert.ok(Number.isNaN(R.lerNumero('abc')))
    assert.ok(Number.isNaN(R.lerNumero('-5')), 'negativo não')
    assert.equal(R.lerInteiro('2.270'), 2270)
    assert.ok(Number.isNaN(R.lerInteiro('2,5')))
    // No campo: % em fração (até 100), MOQ inteiro, câmbio maior que zero, dinheiro em centavos.
    assert.equal(R.lerDoCampo('18,00%', 'pct'), 0.18)
    assert.equal(R.lerDoCampo('9,75', 'pct'), 0.0975)
    assert.ok(Number.isNaN(R.lerDoCampo('120', 'pct')))
    assert.equal(R.lerDoCampo('2.270', 'int'), 2270)
    assert.equal(R.lerDoCampo('5,70', 'cambio'), 5.7)
    assert.ok(Number.isNaN(R.lerDoCampo('0', 'cambio')))
    assert.equal(R.lerDoCampo('19,306', 'usd'), 19.31, 'o servidor guarda 2 casas')
    assert.equal(R.textoDoCampo(0.18, 'pct'), '18,00%')
    assert.equal(R.textoDoCampo(6500, 'usd'), '6.500,00')
    assert.equal(R.textoDoCampo(2270, 'int'), '2.270')
    assert.equal(R.textoDoCampo(null, 'usd'), '')
    assert.equal(R.textoCampoInvalido({ chave: 'aliquota_ii', rotulo: 'II', unidade: 'pct' }), 'II: digite a alíquota em %, como 18,00 (de 0 a 100)')
    // Os grupos, na ordem do pedido (as taxas por container em A–Z), e as 18 chaves do PATCH.
    assert.deepEqual(R.GRUPOS_SIMULADOR.map((g) => g.titulo), ['CÂMBIO E FRETE', 'IMPOSTOS NA IMPORTAÇÃO', 'TAXAS POR CONTAINER (R$)', 'SOBRE O SUBTOTAL', 'SOBRE O CIF'])
    const taxas = R.GRUPOS_SIMULADOR[2].campos.map((c) => c.rotulo)
    assert.deepEqual(taxas, ['Armazenagem terminal', 'Corretagem câmbio', 'Despachante honorários', 'Despachante S.D.A', 'Taxa BL', 'Taxa SISCOMEX'])
    assert.deepEqual([...taxas].sort((a, b) => a.localeCompare(b, 'pt-BR')), taxas, 'A–Z')
    assert.deepEqual(R.GRUPOS_SIMULADOR[1].campos.map((c) => c.rotulo), ['II', 'IPI', 'PIS', 'COFINS', 'AFRMM'])
    assert.equal(R.CHAVES_SIMULADOR.length, 18)
    assert.deepEqual([...R.CHAVES_SIMULADOR].sort(), Object.keys(SIMULADOR).filter((k) => !['cambio_dia', 'data_cambio', 'pode_editar'].includes(k)).sort(), 'as do servidor')
    assert.equal(R.rotuloCambio('2026-12-16'), 'Câmbio do dia · PTAX venda 16/12')
    // Os valores do produto e o `proprio`: só o que muda (o câmbio contra o do dia).
    const v = R.valoresDoProduto(SIMULADOR, { cambio: 5.7, aliquota_ii: 0.2, qualquer: 9 })
    assert.equal(v.cambio, 5.7)
    assert.equal(v.aliquota_ii, 0.2)
    assert.equal(v.frete_seguro_usd, 6500)
    assert.equal('qualquer' in v, false, 'chave desconhecida fica fora')
    assert.deepEqual(R.proprioDiferente(SIMULADOR, R.valoresDoProduto(SIMULADOR, null)), {})
    assert.deepEqual(R.proprioDiferente(SIMULADOR, { ...R.valoresDoProduto(SIMULADOR, null), cambio: 5.7, valor_usd: 19.3, moq: 2270 }), { cambio: 5.7 })
    // Os textos.
    assert.equal(R.textoFatorTeste(2.05), 'Fator: 2,05')
    assert.equal(R.textoFatorEstimado({ fator: 2.03, valor_unidade_brl: 223.84 }, 240), 'Fator estimado: 2,03 · chega por R$ 223,84 (preço base R$ 240,00 não muda)')
    assert.equal(R.textoFatorEstimado({ fator: 2.03, valor_unidade_brl: 223.84 }, null), 'Fator estimado: 2,03 · chega por R$ 223,84')
    assert.equal(R.textoUsarFator({ fator: 2.03 }), 'Usar fator 2,03')
    assert.equal(R.textoUsarFator(null), 'Usar fator')
    assert.equal(R.avisoDoPdf({ pdf: { ok: true } }), null)
    assert.equal(R.avisoDoPdf({ pdf: null }), null)
    assert.equal(R.avisoDoPdf({ pdf: { ok: false, aviso: 'O MEGA não respondeu.' } }), 'O MEGA não respondeu.')
    assert.equal(R.avisoDoPdf({ pdf: { ok: false } }), 'O fator foi gravado, mas o PDF não subiu para o MEGA.')
    const eletro = ELETRO()
    assert.equal(R.textoContagemCotacao(eletro), '9 produto(s) · 4 fornecedor(es)')
    assert.equal(R.textoContagemCotacao([]), '0 produto(s) · 0 fornecedor(es)')
    assert.equal(R.textoContagemCotacao([item('x', 'x', null)]), '1 produto(s) · 0 fornecedor(es)')
    assert.deepEqual(R.filtrarCotacao(eletro, { busca: 'ANBO', fornecedores: [] }).map((i) => i.id), ['c-air', 'c-pan', 'c-cha'])
    assert.deepEqual(R.filtrarCotacao(eletro, { busca: 'removivel', fornecedores: [] }).map((i) => i.id), ['c-air'], 'na descrição, sem acento')
    assert.deepEqual(R.filtrarCotacao(eletro, { busca: 'sao paulo', fornecedores: [] }).map((i) => i.id), ['c-caf', 'c-sec'], 'no fornecedor, sem acento')
    assert.deepEqual(R.filtrarCotacao(eletro, { busca: '', fornecedores: ['anbolife', 'ningbo kitchen'] }).map((i) => i.id), ['c-fer', 'c-asp', 'c-caf', 'c-sec'])
    assert.equal(R.filtroFornecedorLigado(eletro, ['anbolife']), true)
    assert.equal(R.filtroFornecedorLigado(eletro, ['quem não está']), false)
    assert.deepEqual(R.opcoesFornecedores([...eletro, item('y', 'y', null)]).map((o) => o.rotulo), ['anbolife', 'ningbo kitchen', 'são paulo trading', 'zhongshan home', '(em branco)'])
    assert.equal(R.podeSimular({ valor_usd: 19.3 }), true)
    assert.equal(R.podeSimular({ valor_usd: null }), false)
    assert.equal(R.podeSimular({ valor_usd: 0 }), false)
    assert.equal(R.textoFotos(0), '—')
    assert.equal(R.textoFotos(3), '3')
    assert.equal(R.tituloSimular({ produto: AIR }), `Simular fator · ${AIR}`)
    assert.equal(R.tituloFotos({ produto: '' }), 'Fotos · (sem nome)')
    assert.equal(R.subtituloDoItem({ fornecedor_nome: 'anbolife', categoria: 'eletro' }), 'anbolife · Eletro')
    assert.equal(R.subtituloDoItem({ fornecedor_nome: null, categoria: 'celular' }), 'Sem fornecedor · Celular')
    assert.equal(R.perguntaExcluirItem({ produto: AIR }), `Excluir produto "${AIR}"?`)
    assert.equal(R.textoPasta('/uranyx/Cotação/airfryer'), 'Guardadas no MEGA: /uranyx/Cotação/airfryer')
    assert.equal(R.rotaArquivo('c-air', 'a1', true), '/api/importacao/cotacao-itens/c-air/arquivos/a1?miniatura=1')
    assert.equal(R.rotaArquivo('c-air', 'a1'), '/api/importacao/cotacao-itens/c-air/arquivos/a1')
    assert.equal(R.textoDataArquivo('2026-12-16T15:30:00Z'), '16/12/2026')
    assert.equal(R.textoDataArquivo('2026-12-17T01:30:00Z'), '16/12/2026', 'no fuso de Brasília')
    assert.equal(R.textoDataArquivo(null), '—')
    // As recusas do servidor.
    assert.equal(R.textoDoErro(erro(422, { code: 'sem_cambio' }), 'x'), 'Sem câmbio: digite o câmbio para fazer a conta.')
    assert.equal(R.textoDoErro(erro(409, { code: 'nome_repetido', mensagem: 'Já existe.' }), 'x'), 'Já existe.')
    assert.equal(R.textoDoErro(erro(400, { code: 'tipo_nao_aceito', arquivos: ['a.xlsx', 'b.doc'] }), 'x'), 'Só fotos e PDF. Não aceito: a.xlsx, b.doc.')
    assert.equal(R.textoDoErro(erro(503, { code: 'mega_sidecar' }), 'x'), 'O MEGA não respondeu. Tente de novo daqui a pouco.')
    assert.equal(R.textoDoErro(erro(403, 'Forbidden'), 'x'), 'Sem permissão para isso.')
    assert.equal(R.textoDoErro(new Error('rede'), 'padrão'), 'padrão')
    assert.equal(R.VAZIO_COTACAO, 'Nenhum produto na cotação')
    assert.equal(R.PLACEHOLDER_BUSCA_COTACAO, 'Buscar por produto, descrição ou fornecedor…')
  }

  // ═══════════════════════════════════════════════════════════════ 2. a Cotação
  {
    reiniciarServidor()
    localStorage.clear()
    const { comp, raiz } = await montarCotacao()
    assert.deepEqual(chamadas, ['GET /api/importacao/cotacao-itens?categoria=eletro'])
    // ── a barra: busca | + Incluir fornecedor | + Incluir produto (amarelo) | Layout ▾ | a contagem ──
    const barra = $('[data-barra-cotacao]')
    assert.equal($('[data-campo="busca-cotacao"]', barra).placeholder, 'Buscar por produto, descrição ou fornecedor…')
    assert.deepEqual($$(':scope > button, :scope > span', barra).map(texto), ['Incluir fornecedor', 'Incluir produto', 'Layout', '9 produto(s) · 4 fornecedor(es)'])
    assert.ok(acao('incluir-produto').classList.contains('btn-primary'), 'Incluir produto na cor do tema (o amarelo)')
    assert.ok(!acao('incluir-fornecedor').classList.contains('btn-primary'))
    // ── as colunas ──
    assert.deepEqual(cabecalho(), ['Produto', 'Descrição', 'MOQ', 'Valor USD', 'Fator', 'Valor R$', 'Fotos', 'Fornecedor', ''])
    assert.deepEqual(linhasIds(), ELETRO().map((i) => i.id))
    assert.equal($('[data-campo-produto="c-air"]').value, AIR)
    assert.equal($('[data-campo-moq="c-air"]').value, '2.270')
    assert.equal($('[data-campo-usd="c-air"]').value, 'US$ 19,30')
    assert.equal($('[data-campo-brl="c-air"]').value, 'R$ 240,00')
    assert.equal(texto($('[data-fator]', linha('c-air'))), '—', 'sem fator até "Usar fator"')
    assert.equal(texto(celula('c-air', 'fornecedor')), 'anbolife')
    assert.equal(texto(celula('c-asp', 'descricao')), 'Sem fio, bateria 2.000 mAh')
    assert.equal(texto(celula('c-pan', 'descricao')), '—')
    assert.equal($('[data-campo-usd="c-asp"]').value, '', 'vazio em branco no campo')
    // Simular só com Valor USD.
    assert.deepEqual(linhasIds().filter((id) => acao('simular', linha(id))), ['c-air', 'c-pan', 'c-liq', 'c-bat', 'c-fer', 'c-caf', 'c-sec'])
    assert.equal(acao('simular', linha('c-cha')), null)
    assert.equal(acao('simular', linha('c-asp')), null)
    // Fotos: "—" ou o número, clicável.
    assert.deepEqual(['c-air', 'c-pan', 'c-bat'].map((id) => texto(acao('fotos', linha(id)))), ['—', '1', '3'])
    assert.equal(acao('fotos', linha('c-air')).tagName, 'BUTTON')
    // A lista do Fornecedor recebe o `api` contado e fica ligada para quem edita.
    assert.ok(fornecedoresMontados.every((p) => typeof p.api === 'function' && p.desligado === false && p.compacto === true))
    // ── a setinha da Descrição abre e fecha a linha de baixo ──
    const setinha = $('[data-setinha="c-air"]')
    assert.equal(setinha.getAttribute('aria-label'), 'Abrir a descrição')
    assert.equal(setinha.hasAttribute('aria-expanded'), false, 'sem aria-expanded: a releitura não confunde com menu aberto')
    await clicar(setinha)
    const desc = $('tr[data-descricao-de="c-air"]')
    assert.ok(desc, 'a linha embaixo')
    assert.equal(desc.previousElementSibling, linha('c-air'))
    assert.equal($('td', desc).colSpan, 9)
    assert.equal($('[data-campo-descricao="c-air"]').value, 'Air fryer de vidro 4,5 L, 1.200 W\nCesto removível')
    assert.equal($('[data-setinha="c-air"]').getAttribute('aria-label'), 'Fechar a descrição')
    assert.equal($('[data-setinha="c-air"]').getAttribute('data-aberta'), '1')
    // Editar a descrição na linha de baixo grava sozinho.
    await digitar($('[data-campo-descricao="c-air"]'), 'Air fryer de vidro 4,5 L')
    await mudar($('[data-campo-descricao="c-air"]'))
    $('[data-campo-descricao="c-air"]').blur()
    await tick()
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-air {"descricao":"Air fryer de vidro 4,5 L"}'])
    assert.equal(texto(celula('c-air', 'descricao')), 'Air fryer de vidro 4,5 L')
    await clicar($('[data-setinha="c-air"]'))
    assert.equal($('tr[data-descricao-de="c-air"]'), null, 'fecha')
    chamadas.length = 0

    // ── a busca (produto, descrição ou fornecedor; sem acento nem maiúscula) ──
    const busca = $('[data-campo="busca-cotacao"]')
    await digitar(busca, 'ANBO')
    assert.deepEqual(linhasIds(), ['c-air', 'c-pan', 'c-cha'])
    assert.equal(contagem(), '3 produto(s) · 1 fornecedor(es)')
    await digitar(busca, 'bateria')
    assert.deepEqual(linhasIds(), ['c-asp'])
    await digitar(busca, 'nada disso')
    assert.equal(texto($('[data-mensagem-cotacao]')), 'Nenhum produto com esse filtro. Limpar filtro')
    assert.equal($('[data-mensagem-cotacao]').colSpan, 9)
    await clicar(acao('limpar-filtro-cotacao'))
    assert.equal(busca.value, '')
    assert.equal(linhasIds().length, 9)
    busca.blur()

    // ── Layout ▾: as colunas (o Produto fica), a ordem e o Filtrar do Fornecedor ──
    const menu = $('[data-menu-layout-cotacao]')
    assert.deepEqual($$('[data-layout-item] label', menu).map(texto), ['Descrição', 'MOQ', 'Valor USD', 'Fator', 'Valor R$', 'Fotos', 'Fornecedor'])
    assert.deepEqual($$('[data-filtrar]', menu).map((b) => [b.getAttribute('data-filtrar'), texto(b)]), [['fornecedor', 'Filtrar']], 'o Filtrar só no Fornecedor')
    assert.ok($$('[data-layout-item]', menu).every((l) => l.querySelector('.ordem-alca')), 'arrastar muda a ordem')
    assert.equal($('[data-campo="layout-cotacao-produto"]', menu), null, 'o Produto não sai')
    await marcar($('[data-campo="layout-cotacao-descricao"]'), false)
    await marcar($('[data-campo="layout-cotacao-fotos"]'), false)
    assert.deepEqual(cabecalho(), ['Produto', 'MOQ', 'Valor USD', 'Fator', 'Valor R$', 'Fornecedor', ''])
    assert.equal(localStorage.getItem('importacao.cotacao.colunasOcultas'), 'descricao,fotos', 'fica neste navegador')
    await clicar(acao('layout-cotacao-marcar-todas'))
    assert.equal(cabecalho().length, 9)
    // Filtrar do Fornecedor: as caixas (A–Z) e a contagem dos que ficam.
    await clicar($('[data-filtrar="fornecedor"]'))
    assert.deepEqual($$('[data-caixa-filtro="fornecedor"] label').map(texto), ['anbolife', 'ningbo kitchen', 'são paulo trading', 'zhongshan home'])
    await marcar($('[data-opcao-filtro="fornecedor:anbolife"]'), false)
    assert.deepEqual(linhasIds(), ['c-liq', 'c-bat', 'c-fer', 'c-asp', 'c-caf', 'c-sec'])
    assert.equal(contagem(), '6 produto(s) · 3 fornecedor(es)')
    assert.equal(acao('layout-cotacao').getAttribute('data-filtro-ligado'), '1', 'Layout aceso com filtro ligado')
    assert.equal(texto($('[data-filtrar="fornecedor"]')), 'Filtro ligado')
    // Menu do filtro aberto (aria-expanded): a releitura pula.
    assert.equal(comp.value.motivoParaPular(), 'janela')
    await clicar(acao('fornecedor-marcar-todas'))
    await clicar($('[data-filtrar="fornecedor"]'))
    assert.equal($('[data-caixa-filtro="fornecedor"]'), null, 'fecha as caixas')
    assert.equal(linhasIds().length, 9)
    assert.equal(acao('layout-cotacao').hasAttribute('data-filtro-ligado'), false)
    assert.deepEqual(gravacoes(), [], 'busca, Layout e Filtrar não gravam')

    // ── gravar na linha: 600 ms depois da última tecla, só o campo; ao sair, o formato ──
    const usd = $('[data-campo-usd="c-air"]')
    await digitar(usd, '19,5')
    assert.equal(comp.value.motivoParaPular(), 'campo', 'cursor no campo: a releitura pula')
    usd.blur()
    await tick()
    assert.equal(comp.value.motivoParaPular(), 'gravando', 'o campo esperando a vez segura a releitura')
    assert.equal(await comp.value.releituraAutomatica(), 'gravando')
    assert.deepEqual(gravacoes(), [], 'ainda não')
    await espera(650)
    await tick()
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-air {"valor_usd":19.5}'])
    assert.equal(usd.value, '19,5', 'sem piscar: o digitado fica')
    assert.equal(comp.value.motivoParaPular(), null)
    // O "change" (sair do campo): no formato, sem gravar de novo.
    await mudar(usd)
    assert.equal(usd.value, 'US$ 19,50')
    assert.equal(gravacoes().length, 1)
    // Ao sair do campo (change), grava na hora e mostra no formato; o seguinte não é apagado.
    chamadas.length = 0
    const moq = $('[data-campo-moq="c-air"]')
    const brl = $('[data-campo-brl="c-air"]')
    await digitar(moq, '2300')
    await mudar(moq)
    assert.equal(moq.value, '2.300')
    await digitar(brl, '245')
    await espera(10)
    await tick()
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-air {"moq":2300}'])
    assert.equal(brl.value, '245', 'a resposta do MOQ não apaga o que se digita no Valor R$')
    assert.equal(document.activeElement, brl)
    await mudar(brl)
    brl.blur()
    await tick()
    assert.deepEqual(gravacoes().slice(1), ['PATCH /api/importacao/cotacao-itens/c-air {"valor_brl":245}'])
    assert.equal(brl.value, 'R$ 245,00')
    assert.equal(texto($('[data-fator]', linha('c-air'))), '—', 'o preço base não mexe no fator')
    // O que não é número: avisa e não grava; vazio limpa (null).
    chamadas.length = 0
    await digitar(usd, 'abc')
    await mudar(usd)
    usd.blur()
    await espera(650)
    assert.deepEqual(gravacoes(), [])
    assert.equal(texto($('[data-aviso-cotacao]')), 'Valor USD: digite um valor, como 19,30.')
    assert.equal(usd.value, 'US$ 19,50', 'volta ao de antes')
    await clicar(acao('fechar-aviso-cotacao'))
    assert.equal($('[data-aviso-cotacao]'), null)
    // Correção da revisão: "1,234.56" (formato americano) não grava o pedaço válido digitado antes ("1,23").
    usd.focus()
    await tick()
    chamadas.length = 0
    await digitar(usd, '1,23')
    await digitar(usd, '1,234.56')
    await mudar(usd)
    usd.blur()
    await espera(650)
    assert.deepEqual(gravacoes(), [], 'nada vai ao servidor')
    assert.equal(texto($('[data-aviso-cotacao]')), 'Valor USD: digite um valor, como 19,30.')
    assert.equal(usd.value, 'US$ 19,50', 'volta ao de antes')
    await clicar(acao('fechar-aviso-cotacao'))
    // Com pausa no meio, o pedaço já gravou: ao sair, grava de novo o valor de antes.
    usd.focus()
    await tick()
    await digitar(usd, '1,23')
    await espera(700)
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-air {"valor_usd":1.23}'])
    await digitar(usd, '1,234.56')
    await mudar(usd)
    usd.blur()
    await espera(650)
    assert.deepEqual(gravacoes(), [
      'PATCH /api/importacao/cotacao-itens/c-air {"valor_usd":1.23}',
      'PATCH /api/importacao/cotacao-itens/c-air {"valor_usd":19.5}',
    ])
    assert.equal(usd.value, 'US$ 19,50')
    await clicar(acao('fechar-aviso-cotacao'))
    chamadas.length = 0
    await digitar($('[data-campo-usd="c-fer"]'), '')
    await mudar($('[data-campo-usd="c-fer"]'))
    $('[data-campo-usd="c-fer"]').blur()
    await tick()
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-fer {"valor_usd":null}'])
    assert.equal(acao('simular', linha('c-fer')), null, 'sem Valor USD, sem Simular')
    // O Produto grava o texto (sem os espaços das pontas).
    chamadas.length = 0
    await digitar($('[data-campo-produto="c-cha"]'), ' chaleira inox 2L ')
    await mudar($('[data-campo-produto="c-cha"]'))
    $('[data-campo-produto="c-cha"]').blur()
    await tick()
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-cha {"produto":"chaleira inox 2L"}'])
    assert.equal($('[data-campo-produto="c-cha"]').value, 'chaleira inox 2L', 'ao sair do campo, sem os espaços das pontas')
    // Correção da revisão: a gravação no meio da digitação não come o espaço do fim nem a quebra de linha (o
    // servidor devolve o texto aparado; o campo continua com o que se digitou até sair dele).
    chamadas.length = 0
    const prodCha = $('[data-campo-produto="c-cha"]')
    await digitar(prodCha, 'chaleira inox ')
    await espera(900)
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-cha {"produto":"chaleira inox"}'])
    assert.equal(prodCha.value, 'chaleira inox ', 'o espaço do fim fica enquanto se digita')
    await digitar(prodCha, 'chaleira inox 3L')
    await espera(900)
    assert.equal(prodCha.value, 'chaleira inox 3L')
    await clicar($('[data-setinha="c-cha"]'))
    chamadas.length = 0
    const descCha = $('[data-campo-descricao="c-cha"]')
    await digitar(descCha, 'Inox 304\n')
    await espera(900)
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-cha {"descricao":"Inox 304"}'])
    assert.equal(descCha.value, 'Inox 304\n', 'a quebra de linha do fim fica enquanto se digita')
    await mudar(descCha)
    descCha.blur()
    await tick()
    assert.equal(descCha.value, 'Inox 304', 'ao sair, aparado')
    await clicar($('[data-setinha="c-cha"]'))
    await mudar(prodCha)
    prodCha.blur()
    await tick()
    chamadas.length = 0
    // A recusa do servidor vira aviso.
    chamadas.length = 0
    servidor.falhar.add('PATCH /api/importacao/cotacao-itens/c-cha')
    await digitar($('[data-campo-moq="c-cha"]'), '10')
    await mudar($('[data-campo-moq="c-cha"]'))
    $('[data-campo-moq="c-cha"]').blur()
    await tick()
    assert.equal(texto($('[data-aviso-cotacao]')), 'Não foi possível gravar o MOQ. Tente de novo.')
    servidor.falhar.clear()
    await clicar(acao('fechar-aviso-cotacao'))

    // ── o Fornecedor da linha ──
    chamadas.length = 0
    proximoFornecedor = { id: 'f-zhongshan home', nome: 'zhongshan home' }
    await clicar($('[data-fornecedor-lista]', linha('c-cha')))
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-cha {"fornecedor_id":"f-zhongshan home"}'])
    assert.equal(texto(celula('c-cha', 'fornecedor')), 'zhongshan home')
    assert.equal(contagem(), '9 produto(s) · 4 fornecedor(es)')
    proximoFornecedor = null

    // ── a lixeira: a pergunta de antes e o DELETE ──
    chamadas.length = 0
    respostas.push(false)
    await clicar(acao('excluir-item', linha('c-sec')))
    assert.deepEqual(perguntas, ['Excluir produto "secador de cabelo"?'])
    assert.deepEqual(gravacoes(), [], 'Cancelar não apaga')
    await clicar(acao('excluir-item', linha('c-sec')))
    assert.deepEqual(gravacoes(), ['DELETE /api/importacao/cotacao-itens/c-sec'])
    assert.equal(linha('c-sec'), null)
    assert.equal(contagem(), '8 produto(s) · 4 fornecedor(es)')

    // ── + Incluir produto: a linha nasce vazia no fim, o cursor vai para o Produto e a busca limpa ──
    chamadas.length = 0
    await digitar(busca, 'airfryer')
    busca.blur()
    await clicar(acao('incluir-produto'))
    assert.deepEqual(gravacoes(), ['POST /api/importacao/cotacao-itens {"categoria":"eletro","produto":""}'])
    assert.equal(busca.value, '', 'a busca limpa para a linha nova aparecer')
    assert.equal(linhasIds().at(-1), 'c-novo-1')
    assert.equal(document.activeElement, $('[data-campo-produto="c-novo-1"]'))
    assert.equal(texto(acao('fotos', linha('c-novo-1'))), '—')
    // A linha com o cursor fica na tela mesmo que a busca não a pegue.
    await digitar($('[data-campo-produto="c-novo-1"]'), 'grill')
    busca.value = 'airfryer'
    busca.dispatchEvent(new window.Event('input', { bubbles: true }))
    await tick()
    assert.deepEqual(linhasIds(), ['c-air', 'c-novo-1'], 'a linha em edição fica')
    await mudar($('[data-campo-produto="c-novo-1"]'))
    $('[data-campo-produto="c-novo-1"]').blur()
    await tick()
    assert.deepEqual(linhasIds(), ['c-air'], 'saindo dela, a busca vale')
    await digitar(busca, '')
    busca.blur()
    await tick()

    // ── + Incluir fornecedor (só o administrador): o nome em minúsculas; o repetido avisa ──
    chamadas.length = 0
    const montadosAntes = fornecedoresMontados.length
    await clicar(acao('incluir-fornecedor'))
    const janelaF = $('[data-janela-fornecedor]')
    assert.ok(janelaF)
    assert.equal(janelaF.getAttribute('aria-modal'), 'true')
    assert.equal(comp.value.motivoParaPular(), 'janela')
    const nome = $('[data-campo="nome-fornecedor"]')
    assert.equal(document.activeElement, nome)
    await digitar(nome, 'AnboLife')
    assert.equal(nome.value, 'anbolife')
    await clicar(acao('confirmar-fornecedor'))
    assert.deepEqual(gravacoes(), ['POST /api/financeiro/agentes/fornecedor {"nome":"anbolife"}'])
    assert.equal(texto($('[data-erro-fornecedor]')), 'Já existe um fornecedor com esse nome.')
    await digitar(nome, 'Guangdong Smart')
    await clicar(acao('confirmar-fornecedor'))
    assert.equal(gravacoes().at(-1), 'POST /api/financeiro/agentes/fornecedor {"nome":"guangdong smart"}')
    assert.equal($('[data-janela-fornecedor]'), null, 'fecha')
    assert.deepEqual(toasts.at(-1), ['success', 'Fornecedor incluído', 'guangdong smart já está na lista do Fornecedor.'])
    assert.ok(fornecedoresMontados.length > montadosAntes, 'as listas das linhas leem de novo (o fornecedor novo aparece)')
    await clicar(acao('incluir-fornecedor'))
    await digitar($('[data-campo="nome-fornecedor"]'), '   ')
    await clicar(acao('confirmar-fornecedor'))
    assert.equal(texto($('[data-erro-fornecedor]')), 'Digite o nome do fornecedor.')
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    $('[data-janela-fornecedor]').parentElement.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await tick()
    assert.equal($('[data-janela-fornecedor]'), null, 'Esc fecha')

    // ── a releitura de 60 s: lê, pula e joga fora o que mudou enquanto lia ──
    chamadas.length = 0
    servidor.itens.eletro.find((i) => i.id === 'c-liq').valor_usd = 9.9
    assert.equal(await comp.value.releituraAutomatica(), 'relida')
    assert.deepEqual(chamadas, ['GET /api/importacao/cotacao-itens?categoria=eletro'])
    await tick()
    assert.equal($('[data-campo-usd="c-liq"]').value, 'US$ 9,90', 'o que o outro gravou entra')
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true })
    assert.equal(await comp.value.releituraAutomatica(), 'aba escondida')
    delete document.visibilityState
    servidor.segurar = { 'GET /api/importacao/cotacao-itens': segura() }
    const lendo = comp.value.releituraAutomatica()
    await espera(5)
    assert.equal(comp.value.motivoParaPular(), 'lendo')
    document.body.dispatchEvent(new window.Event('input', { bubbles: true }))
    servidor.segurar['GET /api/importacao/cotacao-itens'].soltar()
    assert.equal(await lendo, 'descartada', 'alguém digitou enquanto lia')
    servidor.segurar = {}
    // A gravação no ar segura.
    servidor.segurar = { 'PATCH /api/importacao/cotacao-itens/c-liq': segura() }
    await digitar($('[data-campo-moq="c-liq"]'), '1900')
    await mudar($('[data-campo-moq="c-liq"]'))
    $('[data-campo-moq="c-liq"]').blur()
    await tick()
    assert.equal(comp.value.motivoParaPular(), 'gravando', 'a gravação no ar segura')
    servidor.segurar['PATCH /api/importacao/cotacao-itens/c-liq'].soltar()
    await tick()
    servidor.segurar = {}
    assert.equal(comp.value.motivoParaPular(), null)
    assert.deepEqual(avisosVue, [])

    // ── saindo da aba, o que esperava a vez grava na hora ──
    chamadas.length = 0
    await digitar($('[data-campo-usd="c-bat"]'), '33')
    limpar()
    await tick()
    assert.deepEqual(gravacoes(), ['PATCH /api/importacao/cotacao-itens/c-bat {"valor_usd":33}'])
    assert.ok(raiz)
  }

  // ═══════════════════════════════════════════════════════════════ 3. a janela Simular fator
  {
    reiniciarServidor()
    const { comp } = await montarCotacao()
    chamadas.length = 0
    await clicar(acao('simular', linha('c-air')))
    const j = $('[data-janela-simular]')
    assert.ok(j)
    assert.equal(j.getAttribute('role'), 'dialog')
    assert.equal(j.getAttribute('aria-modal'), 'true')
    assert.equal(comp.value.motivoParaPular(), 'janela', 'com a janela aberta, a releitura pula')
    assert.equal(texto($('[data-titulo-janela]', j)), `Simular fator · ${AIR}`)
    assert.equal(texto($('[data-sub-janela]', j)), 'anbolife · Eletro')
    assert.deepEqual($$('[data-titulo-grupo]', j).map(texto), ['PRODUTO', 'CÂMBIO E FRETE', 'IMPOSTOS NA IMPORTAÇÃO', 'TAXAS POR CONTAINER (R$)', 'SOBRE O SUBTOTAL', 'SOBRE O CIF'])
    assert.deepEqual($$('[data-grupo="PRODUTO"] [data-rotulo]', j).map(texto), ['Valor USD', 'MOQ (capacidade do container)'])
    const campo = (k) => $(`[data-valor="${k}"]`, j)
    assert.equal(campo('valor_usd').value, '19,30')
    assert.equal(campo('moq').value, '2.270')
    // Aqui o câmbio é editável (na aba, travado).
    assert.equal(texto($('[data-campo-simulador="cambio"] [data-rotulo]', j)), 'Câmbio do dia · PTAX venda 16/12')
    assert.equal(campo('cambio').value, '5,7691')
    assert.equal(campo('cambio').disabled, false)
    assert.equal($('[data-travado]', j), null)
    assert.equal(campo('aliquota_ii').value, '18,00%')
    assert.equal(campo('frete_seguro_usd').value, '6.500,00')
    assert.equal(campo('taxa_siscomex_brl').value, '154,23')
    assert.equal(texto($('[data-vem-do-simulador]', j)), 'Vêm do Simulador; o que mudar aqui fica só neste produto')
    assert.equal(texto($('[data-vai-para-fotos]', j)), 'A simulação vai para as Fotos do produto')
    // A 1ª conta: tudo do Simulador (proprio vazio).
    assert.deepEqual(chamadas, [
      'GET /api/importacao/simulador',
      'POST /api/importacao/simulador/calcular {"valor_unitario_usd":19.3,"quantidade":2270,"proprio":{}}',
    ])
    assert.equal(texto(acao('usar-fator', j)), 'Usar fator 2,10')
    assert.deepEqual($$('[data-linha-conta]', j).map((tr) => tr.getAttribute('data-linha-conta')), ['Valor FOB', 'II', 'Total do processo'])
    assert.equal(texto($('[data-linha-conta="II"] [data-aliquota]', j)), '18,00%')
    assert.equal(texto($('[data-linha-conta="Valor FOB"] [data-usd]', j)), '43.811,00')
    // O câmbio 5,70 só neste produto: o proprio leva só ele; o campo fica marcado.
    chamadas.length = 0
    await digitar(campo('cambio'), '5,70')
    await mudar(campo('cambio'))
    assert.equal(campo('cambio').value, '5,70')
    assert.equal(campo('cambio').getAttribute('data-proprio'), '1')
    assert.equal(campo('cambio').title, 'Só neste produto (Simulador: 5,7691)')
    assert.equal(campo('aliquota_ii').hasAttribute('data-proprio'), false)
    assert.deepEqual(chamadas, ['POST /api/importacao/simulador/calcular {"valor_unitario_usd":19.3,"quantidade":2270,"proprio":{"cambio":5.7}}'])
    assert.equal(texto($('[data-fator-estimado]', j)), 'Fator estimado: 2,03 · chega por R$ 223,84 (preço base R$ 240,00 não muda)')
    assert.equal(texto(acao('usar-fator', j)), 'Usar fator 2,03')
    assert.ok(acao('usar-fator', j).classList.contains('janela-principal'), 'o botão amarelo')
    // O que não é número: avisa e volta.
    await digitar(campo('aliquota_ii'), '150')
    await mudar(campo('aliquota_ii'))
    assert.equal(texto($('[data-aviso-campo]', j)), 'II: digite a alíquota em %, como 18,00 (de 0 a 100)')
    assert.equal(campo('aliquota_ii').value, '18,00%')
    // Sem MOQ não faz a conta (nem usa o fator).
    await digitar(campo('moq'), '')
    await mudar(campo('moq'))
    assert.equal(texto($('[data-conta-vazia]', j)), 'Preencha o MOQ (capacidade do container) para fazer a conta.')
    assert.equal(acao('usar-fator', j).disabled, true)
    await digitar(campo('moq'), '2.270')
    await mudar(campo('moq'))
    assert.equal(acao('usar-fator', j).disabled, false)
    // Usar fator: grava o fator, o MOQ, o Valor USD e só o que mudou; a linha volta como o servidor gravou.
    chamadas.length = 0
    await clicar(acao('usar-fator', j))
    assert.deepEqual(gravacoes(), ['POST /api/importacao/cotacao-itens/c-air/usar-fator {"quantidade":2270,"valor_usd":19.3,"proprio":{"cambio":5.7}}'])
    assert.equal($('[data-janela-simular]'), null, 'fecha')
    assert.equal(texto($('[data-fator]', linha('c-air'))), '2,03')
    assert.equal(texto(acao('fotos', linha('c-air'))), '1', 'o PDF da simulação nas Fotos')
    assert.equal($('[data-campo-brl="c-air"]').value, 'R$ 240,00', 'o preço base não muda')
    assert.equal($('[data-aviso-cotacao]'), null, 'o PDF subiu: sem aviso')
    // De novo: o câmbio do produto já vem; o PDF não sobe (MEGA fora): o fator fica e avisa.
    servidor.pdfFalha = 'O fator foi gravado, mas o PDF não subiu: o MEGA não respondeu.'
    chamadas.length = 0
    await clicar(acao('simular', linha('c-air')))
    assert.equal($('[data-valor="cambio"]').value, '5,70')
    assert.equal($('[data-valor="cambio"]').getAttribute('data-proprio'), '1')
    assert.equal(chamadas.at(-1), 'POST /api/importacao/simulador/calcular {"valor_unitario_usd":19.3,"quantidade":2270,"proprio":{"cambio":5.7}}')
    await clicar(acao('usar-fator'))
    assert.equal($('[data-janela-simular]'), null)
    assert.equal(texto($('[data-aviso-cotacao]')), 'O fator foi gravado, mas o PDF não subiu: o MEGA não respondeu.')
    assert.equal(texto(acao('fotos', linha('c-air'))), '1', 'sem PDF a mais')
    // Cancelar e Esc fecham sem gravar.
    chamadas.length = 0
    await clicar(acao('simular', linha('c-pan')))
    assert.equal(texto($('[data-sub-janela]')), 'anbolife · Eletro')
    await clicar(acao('cancelar-simular'))
    assert.equal($('[data-janela-simular]'), null)
    await clicar(acao('simular', linha('c-pan')))
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await tick()
    assert.equal($('[data-janela-simular]'), null, 'Esc fecha')
    assert.deepEqual(gravacoes().filter((c) => !c.includes('/simulador/calcular')), [], 'Cancelar não grava')
    // Sem câmbio do dia: a conta diz o que falta.
    servidor.sim.cambio_dia = null
    await clicar(acao('simular', linha('c-pan')))
    assert.equal(texto($('[data-erro-conta]')), 'Sem câmbio: digite o câmbio para fazer a conta.')
    assert.equal(acao('usar-fator').disabled, true)
    await digitar($('[data-valor="cambio"]'), '5,70')
    await mudar($('[data-valor="cambio"]'))
    assert.equal($('[data-erro-conta]'), null)
    assert.equal(acao('usar-fator').disabled, false)
    await clicar(acao('cancelar-simular'))
    assert.deepEqual(avisosVue, [])
  }

  // ═══════════════════════════════════════════════════════════════ 4. a janela Fotos
  {
    reiniciarServidor()
    const { comp } = await montarCotacao()
    chamadas.length = 0
    await clicar(acao('fotos', linha('c-air')))
    const j = $('[data-janela-fotos]')
    assert.ok(j)
    assert.equal(j.getAttribute('aria-modal'), 'true')
    assert.equal(comp.value.motivoParaPular(), 'janela')
    assert.equal(texto($('[data-titulo-janela]', j)), `Fotos · ${AIR}`)
    assert.equal(texto($('[data-sub-janela]', j)), 'anbolife · Eletro')
    assert.deepEqual(chamadas, ['GET /api/importacao/cotacao-itens/c-air/arquivos'])
    assert.equal(texto($('[data-sem-fotos]', j)), 'Nenhuma foto ainda')
    assert.equal(texto($('[data-pasta]', j)), `Guardadas no MEGA: /uranyx/Cotação/${AIR}`)
    assert.equal(texto($('[data-texto-arraste]', j)), 'Arraste as fotos aqui')
    assert.equal(texto(acao('anexar-fotos', j)), 'Anexar fotos')
    assert.ok(acao('anexar-fotos', j).classList.contains('janela-principal'), 'o botão amarelo')
    const campoArq = $('[data-campo-arquivos]', j)
    assert.equal(campoArq.multiple, true, 'várias de uma vez')
    assert.equal(campoArq.accept, 'image/*,.heic,.heif,.jfif,.avif,application/pdf,.pdf')
    // Anexar: o POST com o campo `files`; a grade e o número da coluna.
    chamadas.length = 0
    Object.defineProperty(campoArq, 'files', { configurable: true, value: [new window.File(['a'], 'frente.jpg', { type: 'image/jpeg' }), new window.File(['b'], 'ficha.pdf', { type: 'application/pdf' })] })
    await mudar(campoArq)
    assert.deepEqual(gravacoes(), ['POST /api/importacao/cotacao-itens/c-air/arquivos ["frente.jpg","ficha.pdf"]'])
    assert.equal($('[data-sem-fotos]', j), null)
    assert.deepEqual($$('[data-nome-arquivo]', j).map(texto), ['frente.jpg', 'ficha.pdf'])
    assert.deepEqual($$('[data-data-arquivo]', j).map(texto), ['16/12/2026', '16/12/2026'])
    const img = $('[data-miniatura]', j)
    assert.equal(img.getAttribute('src'), 'https://davinci.invalid/api/importacao/cotacao-itens/c-air/arquivos/a-c-air-1-frente.jpg?miniatura=1')
    assert.equal(img.getAttribute('alt'), 'frente.jpg')
    assert.equal(texto($('[data-arquivo="a-c-air-2-ficha.pdf"] [data-pdf]', j)), 'PDF', 'o PDF aparece como "PDF"')
    assert.equal($('[data-arquivo="a-c-air-2-ficha.pdf"] a', j).getAttribute('href'), 'https://davinci.invalid/api/importacao/cotacao-itens/c-air/arquivos/a-c-air-2-ficha.pdf')
    assert.equal(texto(acao('fotos', linha('c-air'))), '2', 'a coluna Fotos conta')
    // Arrastar e soltar.
    chamadas.length = 0
    const soltar = new window.Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(soltar, 'dataTransfer', { value: { files: [new window.File(['c'], 'lado.png', { type: 'image/png' })] } })
    $('[data-area-fotos]', j).dispatchEvent(soltar)
    await tick()
    assert.deepEqual(gravacoes(), ['POST /api/importacao/cotacao-itens/c-air/arquivos ["lado.png"]'])
    assert.equal(texto(acao('fotos', linha('c-air'))), '3')
    // O que não é foto nem PDF: a recusa diz quais; nada muda.
    Object.defineProperty(campoArq, 'files', { configurable: true, value: [new window.File(['d'], 'planilha.xlsx')] })
    await mudar(campoArq)
    assert.equal(texto($('[data-erro-fotos]', j)), 'Só fotos e PDF. Não aceito: planilha.xlsx.')
    assert.equal($$('[data-arquivo]', j).length, 3)
    // O ✕: pergunta, tira e a coluna conta de novo; o MEGA fora avisa.
    chamadas.length = 0
    respostas.push(false)
    await clicar(acao('tirar-arquivo', $('[data-arquivo="a-c-air-1-frente.jpg"]', j)))
    assert.deepEqual(perguntas.at(-1), 'Tirar "frente.jpg" das Fotos? O arquivo vai para a lixeira do MEGA.')
    assert.deepEqual(gravacoes(), [])
    assert.equal(acao('tirar-arquivo', $('[data-arquivo="a-c-air-1-frente.jpg"]', j)).getAttribute('aria-label'), 'Tirar frente.jpg')
    servidor.megaFora = true
    await clicar(acao('tirar-arquivo', $('[data-arquivo="a-c-air-1-frente.jpg"]', j)))
    assert.deepEqual(gravacoes(), ['DELETE /api/importacao/cotacao-itens/c-air/arquivos/a-c-air-1-frente.jpg'])
    assert.equal($('[data-arquivo="a-c-air-1-frente.jpg"]', j), null)
    assert.equal(texto($('[data-aviso-fotos]', j)), 'Saiu da lista, mas o MEGA não levou o arquivo para a lixeira.')
    assert.equal(texto(acao('fotos', linha('c-air'))), '2')
    // MEGA fora no envio: avisa e nada entra.
    Object.defineProperty(campoArq, 'files', { configurable: true, value: [new window.File(['e'], 'tras.jpg', { type: 'image/jpeg' })] })
    await mudar(campoArq)
    assert.equal(texto($('[data-erro-fotos]', j)), 'O MEGA não respondeu. Tente de novo daqui a pouco.')
    assert.equal(texto(acao('fotos', linha('c-air'))), '2')
    servidor.megaFora = false
    await clicar(acao('fechar-fotos'))
    assert.equal($('[data-janela-fotos]'), null, 'Fechar')
    // A linha com arquivo abre com a grade.
    await clicar(acao('fotos', linha('c-pan')))
    assert.deepEqual($$('[data-nome-arquivo]').map(texto), ['panela.jpg'])
    assert.deepEqual($$('[data-data-arquivo]').map(texto), ['15/12/2026'])
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await tick()
    assert.equal($('[data-janela-fotos]'), null, 'Esc fecha')
    assert.deepEqual(avisosVue, [])
  }

  // ═══════════════════════════════════════════════════════════════ quem só vê, quem edita sem ser admin, o Celular
  {
    reiniciarServidor()
    servidor.podeEditarFotos = false
    await montarCotacao({ podeEditar: false, podeExcluir: false, admin: false })
    assert.equal(acao('incluir-produto'), null)
    assert.equal(acao('incluir-fornecedor'), null)
    assert.ok(acao('layout-cotacao'), 'o Layout fica')
    assert.equal(contagem(), '9 produto(s) · 4 fornecedor(es)')
    assert.deepEqual(cabecalho(), ['Produto', 'Descrição', 'MOQ', 'Valor USD', 'Fator', 'Valor R$', 'Fotos', 'Fornecedor'], 'sem a lixeira')
    assert.equal(acao('excluir-item'), null)
    assert.ok($$('tbody input').every((i) => i.disabled), 'os campos não editam')
    assert.ok(fornecedoresMontados.every((p) => p.desligado === true))
    await clicar($('[data-setinha="c-air"]'))
    assert.equal($('[data-campo-descricao="c-air"]'), null)
    assert.equal(texto($('[data-descricao-leitura]')), 'Air fryer de vidro 4,5 L, 1.200 W Cesto removível')
    // Simula (a conta é de leitura), sem "Usar fator".
    await clicar(acao('simular', linha('c-air')))
    assert.ok($('[data-fator-estimado]'))
    assert.equal(acao('usar-fator'), null)
    assert.equal($('[data-vai-para-fotos]'), null)
    await clicar(acao('cancelar-simular'))
    // As Fotos só se veem.
    await clicar(acao('fotos', linha('c-pan')))
    assert.equal($('[data-area-fotos]'), null)
    assert.equal(acao('tirar-arquivo'), null)
    assert.deepEqual($$('[data-nome-arquivo]').map(texto), ['panela.jpg'])
    await clicar(acao('fechar-fotos'))
    assert.deepEqual(gravacoes().filter((c) => !c.includes('/simulador/calcular')), [], 'só a conta (de leitura)')
    servidor.podeEditarFotos = undefined
    // Quem edita sem ser administrador: inclui produto, não fornecedor.
    await montarCotacao({ podeEditar: true, podeExcluir: false, admin: false })
    assert.ok(acao('incluir-produto'))
    assert.equal(acao('incluir-fornecedor'), null)
    assert.equal(acao('excluir-item'), null)
    // O Celular começa vazio.
    chamadas.length = 0
    await montarCotacao({ categoria: 'celular' })
    assert.deepEqual(chamadas, ['GET /api/importacao/cotacao-itens?categoria=celular'])
    assert.equal(texto($('[data-mensagem-cotacao]')), 'Nenhum produto na cotação')
    assert.equal(contagem(), '0 produto(s) · 0 fornecedor(es)')
    await clicar(acao('incluir-produto'))
    assert.equal(gravacoes().at(-1), 'POST /api/importacao/cotacao-itens {"categoria":"celular","produto":""}')
    assert.equal(linhasIds().length, 1)
    assert.equal($('[data-mensagem-cotacao]'), null)
    // A Mala, a mesma lista.
    await montarCotacao({ categoria: 'mala' })
    assert.deepEqual(linhasIds(), ['c-mala'])
    assert.equal(contagem(), '1 produto(s) · 1 fornecedor(es)')
    // A leitura que falha.
    servidor.falhar.add('GET /api/importacao/cotacao-itens')
    await montarCotacao({ categoria: 'mala' })
    assert.equal(texto($('[data-mensagem-cotacao]')), 'Não foi possível ler a cotação.')
    servidor.falhar.clear()
    limpar()
    assert.deepEqual(avisosVue, [])
  }

  // ═══════════════════════════════════════════════════════════════ 5. a aba Simulador
  {
    reiniciarServidor()
    const { comp } = await montarSimulador()
    assert.deepEqual(chamadas, [
      'GET /api/importacao/simulador',
      'POST /api/importacao/simulador/calcular {"valor_unitario_usd":20.38,"quantidade":2050}',
    ])
    const aba = $('[data-aba-simulador]')
    assert.deepEqual($$('[data-titulo-grupo]', aba).map(texto), ['CÂMBIO E FRETE', 'IMPOSTOS NA IMPORTAÇÃO', 'TAXAS POR CONTAINER (R$)', 'SOBRE O SUBTOTAL', 'SOBRE O CIF'])
    assert.deepEqual($$('[data-grupo="CÂMBIO E FRETE"] [data-rotulo]', aba).map(texto),
      ['Câmbio do dia · PTAX venda 16/12', 'Frete + Seguro por container (US$)', 'Frete nacional (R$)', 'Inspeção pré-embarque (US$)'])
    assert.deepEqual($$('[data-grupo="TAXAS POR CONTAINER (R$)"] [data-rotulo]', aba).map(texto),
      ['Armazenagem terminal', 'Corretagem câmbio', 'Despachante honorários', 'Despachante S.D.A', 'Taxa BL', 'Taxa SISCOMEX'])
    assert.deepEqual($$('[data-grupo="SOBRE O SUBTOTAL"] [data-rotulo]', aba).map(texto), ['ICMS', 'Impostos federais saída NF', 'Taxas gerais de importação'])
    assert.deepEqual($$('[data-grupo="SOBRE O CIF"] [data-rotulo]', aba).map(texto), ['Intermediação'])
    // O câmbio do dia, travado; o resto com o valor à direita, as alíquotas em %.
    assert.equal(texto($('[data-campo-simulador="cambio"] [data-valor-travado]', aba)), '5,7691')
    assert.equal($('[data-valor="cambio"]', aba), null, 'o câmbio não se digita na aba')
    const campo = (k) => $(`[data-valor="${k}"]`, aba)
    assert.deepEqual(['aliquota_ii', 'aliquota_ipi', 'aliquota_pis', 'aliquota_cofins', 'aliquota_afrmm'].map((k) => campo(k).value), ['18,00%', '9,75%', '2,10%', '9,65%', '8,00%'])
    assert.deepEqual(['frete_seguro_usd', 'frete_nacional_brl', 'inspecao_usd', 'taxa_siscomex_brl'].map((k) => campo(k).value), ['6.500,00', '3.000,00', '300,00', '154,23'])
    assert.equal(texto($('[data-simulador-unico]', aba)), 'O mesmo Simulador para Celular, Eletro e Mala')
    // O quadro Teste: o exemplo da planilha (US$ 20,38 × 2.050), a conta e "Fator: 2,05".
    assert.equal(texto($('[data-titulo-teste]', aba)), 'Teste')
    assert.deepEqual([$('[data-teste="valor"]', aba).value, $('[data-teste="quantidade"]', aba).value], ['20,38', '2.050'])
    assert.equal(texto($('[data-fator-teste]', aba)), 'Fator: 2,05')
    assert.deepEqual($$('[data-tabela-conta] thead th', aba).map(texto), ['', 'US$', 'R$'])
    assert.deepEqual($$('[data-linha-conta]', aba).map((tr) => tr.getAttribute('data-linha-conta')), ['Valor FOB', 'II', 'Total do processo'])
    assert.equal(texto($('[data-linha-conta="II"] [data-aliquota]', aba)), '18,00%')
    assert.equal(texto($('[data-linha-conta="Valor FOB"] [data-usd]', aba)), '41.779,00')
    assert.ok($('[data-linha-conta="Total do processo"]', aba).classList.contains('conta-destaque'))
    // Mudar a alíquota: digitada em %, gravada em fração; a conta se refaz.
    chamadas.length = 0
    await digitar(campo('aliquota_ii'), '20')
    await mudar(campo('aliquota_ii'))
    campo('aliquota_ii').blur()
    await tick()
    assert.deepEqual(chamadas, [
      'PATCH /api/importacao/simulador {"aliquota_ii":0.2}',
      'POST /api/importacao/simulador/calcular {"valor_unitario_usd":20.38,"quantidade":2050}',
    ])
    assert.equal(campo('aliquota_ii').value, '20,00%')
    assert.equal(servidor.sim.aliquota_ii, 0.2)
    assert.equal(texto($('[data-linha-conta="II"] [data-aliquota]', aba)), '20,00%')
    // Dinheiro no formato brasileiro.
    chamadas.length = 0
    await digitar(campo('frete_seguro_usd'), '7.000,50')
    await mudar(campo('frete_seguro_usd'))
    assert.equal(chamadas[0], 'PATCH /api/importacao/simulador {"frete_seguro_usd":7000.5}')
    assert.equal(campo('frete_seguro_usd').value, '7.000,50')
    // Inválido: avisa, volta e não grava.
    chamadas.length = 0
    await digitar(campo('aliquota_icms'), '120')
    await mudar(campo('aliquota_icms'))
    assert.deepEqual(gravacoes(), [])
    assert.equal(texto($('[data-aviso-simulador]')), 'ICMS: digite a alíquota em %, como 18,00 (de 0 a 100)')
    assert.equal(campo('aliquota_icms').value, '18,00%')
    await clicar(acao('fechar-aviso-simulador'))
    // A recusa do servidor volta o valor.
    servidor.falhar.add('PATCH /api/importacao/simulador')
    await digitar(campo('aliquota_pis'), '3')
    await mudar(campo('aliquota_pis'))
    campo('aliquota_pis').blur()
    await tick()
    assert.equal(texto($('[data-aviso-simulador]')), 'Não foi possível gravar o valor. Tente de novo.')
    assert.equal(campo('aliquota_pis').value, '2,10%')
    servidor.falhar.clear()
    // O Teste refaz a conta 300 ms depois da última tecla.
    chamadas.length = 0
    await digitar($('[data-teste="valor"]', aba), '19,30')
    await digitar($('[data-teste="quantidade"]', aba), '2.270')
    assert.deepEqual(chamadas, [], 'ainda não')
    await espera(350)
    await tick()
    assert.deepEqual(chamadas, ['POST /api/importacao/simulador/calcular {"valor_unitario_usd":19.3,"quantidade":2270}'])
    assert.equal(texto($('[data-fator-teste]', aba)), 'Fator: 2,10')
    await digitar($('[data-teste="quantidade"]', aba), 'abc')
    await espera(350)
    await tick()
    assert.equal(texto($('[data-conta-vazia]', aba)), 'Quantidade: digite um número inteiro, como 2.050.')
    assert.equal($('[data-fator-teste]', aba), null)
    // Quem só vê (pode_editar do servidor): os campos não editam.
    servidor.sim.pode_editar = false
    await comp.value.ler()
    await tick()
    assert.ok($$('[data-valor]', $('[data-aba-simulador]')).every((i) => i.disabled))
    // Sem câmbio do dia: "—" travado e a conta diz o que falta.
    servidor.sim.cambio_dia = null
    servidor.sim.data_cambio = null
    await montarSimulador()
    assert.equal(texto($('[data-campo-simulador="cambio"] [data-rotulo]')), 'Câmbio do dia · PTAX venda')
    assert.equal(texto($('[data-valor-travado]')), '—')
    assert.equal(texto($('[data-erro-conta]')), 'Sem câmbio: digite o câmbio para fazer a conta.')
    // A leitura que falha.
    servidor.falhar.add('GET /api/importacao/simulador')
    await montarSimulador()
    assert.equal(texto($('[data-simulador-falhou]')), 'Não foi possível ler o Simulador. Tente de novo.')
    servidor.falhar.clear()
    limpar()
    assert.deepEqual(avisosVue, [])
  }

  // ═══════════════════════════════════════════════════════════════ 6. a página e o acesso dos grupos
  {
    const pagina = parse(ler('../pages/importacao.vue')).descriptor
    const S = pagina.scriptSetup.content
    const T = semComentario(pagina.template.content)
    // O Simulador, a última sub-aba nos três; o rótulo.
    assert.match(S, /mala: \['mala', 'resumo', 'cotacao', 'certificacoes', 'simulador'\]/)
    assert.match(S, /eletro: \['mala', 'resumo', 'cotacao', 'certificacoes', 'simulador'\]/)
    assert.match(S, /celular: \['mala', 'resumo', 'cotacao', 'certificacoes', 'frete', 'simulador'\]/)
    assert.match(S, /t === 'simulador' \? 'Simulador'/)
    // A Cotação e o Simulador são os componentes, com o `api` da página (conta as gravações) e um por departamento.
    assert.match(T, /<ImportacaoCotacao\s+v-if="tab === 'cotacao'"\s+:key="`cotacao-\$\{categoria\}`"\s+:categoria="categoria"\s+:pode-editar="canEdit"\s+:pode-excluir="canDelete"\s+:admin="auth\.isAdmin"\s+:api="api"\s*\/>/)
    assert.match(T, /<ImportacaoSimulador v-if="tab === 'simulador'" :api="api" \/>/)
    // A matriz, a Cotação do Celular e a barra Taxa/Adicional/Fretes saíram (com o que ficou sem uso).
    assert.doesNotMatch(S + T, /\/api\/importacao\/cotacao\?|\/api\/importacao\/cotacao\/(produto|produtos|fabricantes|valores)|cotCells|scheduleCot|scheduleSaveCotacao|calcularPrevisto|_cotacaoSaveTimers|CotacaoGrid|addingCot|Tipo frete|Previsto \(R\$\)/)
    assert.doesNotMatch(T, /cot-table|Taxa USD→BRL|Frete regular \(0–1\)/)
    // Os parâmetros guardados continuam lidos no Celular: o custo do lote antigo (custoBRL) usa.
    assert.match(S, /cotacaoParams\.value = await api<CotacaoParams>\(`\/api\/importacao\/cotacao\/params\?\$\{qs\}`\)/)
    assert.match(S, /const cambio = Number\(lote\.taxa \?\? cotacaoParams\.value\.taxa_cambio\)/)
    // A releitura da página não lê a Cotação (a lista se relê sozinha).
    assert.doesNotMatch(S.slice(S.indexOf('function leiturasDaAba'), S.indexOf('function leiturasDaAba') + 1500), /tab\.value === 'cotacao'/)
    // O acesso: o Simulador na caixinha da Compras (a janela do grupo lista as sub-abas da página).
    assert.match(ler('../lib/acessoGrupos.ts'), /\.\.\.com\('importacao', 'Compras', 'Cotação', 'Frete', 'Resumo', 'Simulador'\)/)
    // Nada de "Bling" nem de cor fixa de fundo amarelo nos componentes novos (a cor é a do tema).
    for (const c of [COTACAO, SIMULADOR_ABA, SIMULAR, FOTOS, CAMPOS, CONTA]) {
      const tpl = semComentario(c.descriptor.template.content)
      assert.doesNotMatch(tpl, /Bling/)
      assert.doesNotMatch(c.css, /#f(?:ac|ff|ef)[0-9a-f]{3}|rgb\(25[0-5], 2[0-4]\d, [0-9]{1,2}\)/i, 'sem amarelo fixo')
    }
    // As janelas: por cima de tudo (z-[80]), fundo escuro, fecham clicando fora.
    for (const c of [SIMULAR, FOTOS]) assert.match(c.descriptor.template.content, /<Teleport to="body">\s*<div class="fixed inset-0 z-\[80\] flex items-center justify-center bg-black\/40 p-4" @click\.self=/)
  }

  console.log('importacao-cotacao-m990: regras, a Cotação em lista, Simular fator, Fotos, o Simulador e a página ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
