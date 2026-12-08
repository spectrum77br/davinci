// Run from apps/web: node tests/nf-cadastros-ncm-produto.cjs
// M-278 (02/12/2026): NF › Cadastros › Faturador — a escolha nova "NCM do produto" na "NCM da
// nota". DOM real (jsdom) com a API controlada; nenhum dado real.
// 1) O ARQUIVO COMO ESTÁ (a trava NCM_PRODUTO_NA_TELA = false, item 7 do pedido): a "NCM da nota"
//    é a de hoje (as 2 opções, na ordem de hoje), sem frase e sem pergunta; o faturador novo nasce
//    em "NCM padrão (fixo)"; só quem já está em "produto" (gravado por fora da tela) vê a opção e
//    pode voltar.
// 2) A TRAVA LIGADA (o dia do item 7): as 3 opções em ordem A–Z, a frase embaixo da escolha, a
//    lista ("produto (4202.12.10)"), a pergunta ao salvar a troca para "NCM do produto" (Cancelar
//    não grava; Ligar grava), quem já está ligado ou vai para outra escolha não é perguntado.
// E nenhum texto novo cita o Bling.
// M-305 (02/12/2026): o texto embaixo da escolha "NCM do produto" virou um só e fixo, com o
// bloqueio do NCM (DICA abaixo, letra por letra; o antigo saiu); nas outras duas opções nenhum
// texto muda ("importacao" com a frase de hoje, "NCM padrão (fixo)" sem frase).
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: window.localStorage })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLOptionElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) globalThis[n] = n === 'window' ? window : window[n]
const ts = require('typescript'), Vue = require('vue'), { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icons = new Proxy({}, { get: (_, n) => ({ render: () => Vue.h('i', { 'data-icon': String(n) }) }) })

const ARQUIVO = path.resolve(__dirname, '../pages/nf-cadastros.vue')
const DICA = 'A nota usa o NCM digitado em cada produto no Estoque. Produto sem NCM: com o bloqueio do NCM ligado, o pedido não é faturado (fica bloqueado até cadastrar); com ele desligado, sai com o NCM padrão. Kit sem NCM próprio sai com o NCM padrão; com o bloqueio ligado, só se todas as peças tiverem NCM.'
const DICA_M278 = 'A nota usa o NCM digitado em cada produto no Estoque. Produto sem NCM sai com o NCM padrão.'
const DICA_IMPORTACAO = 'usa o NCM cadastrado em Compras para o produto; se o produto não tiver NCM, entra o NCM padrão como reserva'
const PERGUNTA = 'Ligar o NCM do produto neste faturador? Confirme só com o ok do contador.'
const TRAVA = 'const NCM_PRODUTO_NA_TELA = false'
const OPCOES_HOJE = [['', 'NCM padrão (fixo)'], ['importacao', 'NCM do produto de importação']]
const OPCOES_AZ = [['produto', 'NCM do produto'], ['importacao', 'NCM do produto de importação'], ['', 'NCM padrão (fixo)']]

let responder
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icons
  if (nome === '~/lib/navGroups') return { TABS_NF: [] }
  if (nome === '~/assets/css/ordemColunas.css') return {}
  if (!/^~\/(lib|composables)\//.test(nome)) return require(nome)
  if (!libs.has(nome)) {
    const modulo = {}
    const fonte = fs.readFileSync(path.resolve(__dirname, '..', nome.slice(2) + '.ts'), 'utf8')
    new Function('exports', 'require', transpile(fonte))(modulo, requerer)
    libs.set(nome, modulo)
  }
  return libs.get(nome)
}
function carregar(liberada) {
  let texto = fs.readFileSync(ARQUIVO, 'utf8')
  if (liberada) {
    assert.equal(texto.split(TRAVA).length, 2, 'a trava existe uma vez')
    texto = texto.replace(TRAVA, 'const NCM_PRODUTO_NA_TELA = true')
  }
  const { descriptor, errors } = parse(texto, { filename: ARQUIVO })
  assert.deepEqual(errors, [])
  assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename: ARQUIVO, id: 'nfc', compilerOptions: { isTS: true } }).errors, [])
  const source = compileScript(descriptor, { id: 'nfc', inlineTemplate: true }).content
  const globals = {
    definePageMeta: () => {},
    useRequestURL: () => new URL(window.location.href),
    useApi: () => ({ api: (...a) => responder(...a) }),
    useCan: () => Vue.computed(() => true),
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(source))(requerer, mod, mod.exports, ...Object.values(globals))
  return mod.exports
}

// Os componentes do shadcn (auto-import do Nuxt) no mínimo: o botão, a caixa e o rótulo.
const Button = { props: ['variant', 'size'], setup: (_, { slots }) => () => Vue.h('button', { type: 'button' }, slots.default?.()) }
const Input = {
  props: ['modelValue'],
  emits: ['update:modelValue'],
  setup: (p, { emit }) => () => Vue.h('input', { value: p.modelValue, onInput: (e) => emit('update:modelValue', e.target.value) }),
}
const Label = { setup: (_, { slots }) => () => Vue.h('label', null, slots.default?.()) }

const tick = async () => { for (let i = 0; i < 4; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const click = async (el) => { assert.ok(el, 'elemento existe'); el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const botao = (raiz, texto) => [...raiz.querySelectorAll('button')].find((b) => b.textContent.trim() === texto)
const selectNcm = (el) => [...el.querySelectorAll('select')].find((s) => [...s.options].some((o) => o.textContent.trim() === 'NCM padrão (fixo)'))
const opcoes = (el) => [...selectNcm(el).options].map((o) => [o.value, o.textContent.trim()])
async function escolher(el, valor) {
  const s = selectNcm(el); assert.ok(s, 'a escolha "NCM da nota" existe')
  s.value = valor; s.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
}
async function digitarNome(el, nome) {
  const i = el.querySelector('input[placeholder="ex: Bling Avulso"]')
  i.value = nome; i.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()
}

const fat = (o) => ({ id: 'f', nome: 'x', modo: 'bling', nf_cheia: true, percentual: null, sku_fonte: 'principal', nome_fonte: 'produto', ncm: '4202.12.10', ncm_fonte: null, observacao_duimp: false, ads_power: null, usuario: null, has_senha: false, observacao: null, sort_order: 0, ...o })
const LISTA = [
  fat({ id: 'a', nome: 'a padrão' }),
  fat({ id: 'b', nome: 'b importação', ncm_fonte: 'importacao' }),
  fat({ id: 'c', nome: 'c produto', ncm_fonte: 'produto' }),
  fat({ id: 'd', nome: 'd produto sem padrão', ncm_fonte: 'produto', ncm: null }),
]

async function montar(liberada) {
  const chamadas = []
  responder = async (url, opts = {}) => {
    chamadas.push({ url, method: opts.method || 'GET', body: opts.body })
    if (url === '/api/nf-cadastro/faturadores' && !opts.method) return LISTA
    if (opts.method === 'PATCH' || opts.method === 'POST') return {}
    throw Error(`${opts.method} ${url}`)
  }
  const M = carregar(liberada)
  const el = document.createElement('div'); document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(M.default) }) })
  const mudo = { render: () => null }
  for (const [n, c] of Object.entries({ Button, Input, Label, RouteTabs: mudo, FaturadorUploadNf: mudo, SelecaoLoteBarra: mudo, SelecaoLoteCaixa: mudo, SelecaoLoteResultado: mudo })) app.component(n, c)
  const avisos = []; app.config.warnHandler = (m) => { if (!/Suspense/.test(m)) avisos.push(m) }
  app.mount(el); await tick()
  const linhas = [...el.querySelectorAll('table.tabela-padrao')[0].querySelectorAll('tbody tr')]
  const fim = () => { assert.deepEqual(avisos, []); app.unmount(); el.remove() }
  return { el, linhas, gravacoes: () => chamadas.filter((c) => c.method !== 'GET'), fim }
}

// ── 1) o arquivo como está: a trava desligada, a tela de hoje
async function travaDesligada() {
  const { el, linhas, gravacoes, fim } = await montar(false)

  // Editar quem está em "NCM padrão (fixo)": as 2 opções de hoje, sem frase; ir para "importacao"
  // grava sem pergunta.
  await click(linhas[0])
  assert.match(el.textContent, /Editar faturador/)
  assert.deepEqual(opcoes(el), OPCOES_HOJE)
  assert.equal(selectNcm(el).value, '')
  assert.equal(el.querySelector('[data-ncm-produto-dica]'), null)
  await escolher(el, 'importacao')
  await click(botao(el, 'Salvar'))
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.equal(gravacoes().length, 1); assert.equal(gravacoes()[0].body.ncm_fonte, 'importacao')

  // "importacao": as 2 de hoje.
  await click(linhas[1])
  assert.deepEqual(opcoes(el), OPCOES_HOJE)
  assert.equal(selectNcm(el).value, 'importacao')
  await click(botao(el, 'cancelar'))

  // Faturador novo: as 2 de hoje, nasce em "NCM padrão (fixo)" e cria sem pergunta.
  await click(el.querySelector('[data-acao="incluir"]')) // M-571: o + Incluir (era o "Novo faturador")
  assert.deepEqual(opcoes(el), OPCOES_HOJE)
  assert.equal(selectNcm(el).value, '')
  await digitarNome(el, 'novo')
  await click(botao(el, 'Criar'))
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.equal(gravacoes().length, 2)
  assert.equal(gravacoes()[1].method, 'POST'); assert.equal(gravacoes()[1].body.ncm_fonte, null)

  // Quem já está em "produto" (gravado por fora da tela): vê a escolha, a frase, salva sem pergunta
  // e pode voltar para "NCM padrão (fixo)".
  await click(linhas[2])
  assert.deepEqual(opcoes(el), OPCOES_AZ)
  assert.equal(selectNcm(el).value, 'produto')
  assert.equal(el.querySelector('[data-ncm-produto-dica]').textContent.trim(), DICA)
  await escolher(el, '')
  await click(botao(el, 'Salvar'))
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.equal(gravacoes().length, 3)
  assert.equal(gravacoes()[2].url, '/api/nf-cadastro/faturadores/c'); assert.equal(gravacoes()[2].body.ncm_fonte, null)

  // Depois de fechar quem está em "produto", o próximo volta às 2 de hoje.
  await click(linhas[0])
  assert.deepEqual(opcoes(el), OPCOES_HOJE)
  await click(botao(el, 'cancelar'))
  fim()
}

// ── 2) a trava ligada (o dia do item 7)
async function travaLigada() {
  const { el, linhas, gravacoes, fim } = await montar(true)

  // a lista: "produto (4202.12.10)", com a frase no title; o mobile igual. M-571: a caixinha de
  // seleção entrou na frente (o NCM passou de 8ª para 9ª célula).
  const ncmDe = (nome) => linhas.find((t) => t.textContent.includes(nome)).querySelectorAll('td')[8]
  assert.equal(ncmDe('a padrão').textContent.trim(), '4202.12.10')
  assert.equal(ncmDe('b importação').textContent.trim(), 'produto importação (4202.12.10)')
  assert.equal(ncmDe('c produto').textContent.trim(), 'produto (4202.12.10)')
  assert.equal(ncmDe('c produto').getAttribute('title'), DICA)
  assert.equal(ncmDe('d produto sem padrão').textContent.trim(), 'produto')
  const cartoes = el.querySelector('.md\\:hidden').textContent.replace(/\s+/g, ' ')
  assert.match(cartoes, /c produto.*NCM:\s*produto \(4202\.12\.10\)/)
  assert.match(cartoes, /d produto sem padrão.*NCM:\s*produtoAdsPower/)

  // editar o "a" (padrão): as 3 opções A–Z, sem frase; trocar para "produto" mostra a frase
  await click(linhas[0])
  assert.match(el.textContent, /Editar faturador/)
  assert.deepEqual(opcoes(el), OPCOES_AZ)
  assert.equal(selectNcm(el).value, '')
  assert.equal(el.querySelector('[data-ncm-produto-dica]'), null)
  await escolher(el, 'produto')
  assert.equal(el.querySelector('[data-ncm-produto-dica]').textContent.trim(), DICA)

  // Salvar pergunta; Cancelar não grava e deixa o formulário aberto.
  await click(botao(el, 'Salvar'))
  const pergunta = el.querySelector('[data-ncm-produto-pergunta]')
  assert.ok(pergunta, 'a pergunta aparece')
  assert.equal(pergunta.querySelector('p').textContent.trim(), PERGUNTA)
  assert.deepEqual([...pergunta.querySelectorAll('button')].map((b) => b.textContent.trim()), ['Cancelar', 'Ligar'])
  assert.equal(gravacoes().length, 0, 'nada gravado antes da resposta')
  await click(botao(pergunta, 'Cancelar'))
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.equal(gravacoes().length, 0, 'Cancelar não grava')
  assert.match(el.textContent, /Editar faturador/, 'o formulário continua aberto')
  // Clicar fora da pergunta também cancela.
  await click(botao(el, 'Salvar'))
  await click(el.querySelector('[data-ncm-produto-pergunta]'))
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.equal(gravacoes().length, 0)
  // Ligar grava (o resto do faturador como estava).
  await click(botao(el, 'Salvar'))
  await click(botao(el.querySelector('[data-ncm-produto-pergunta]'), 'Ligar'))
  assert.equal(gravacoes().length, 1)
  const [patch] = gravacoes()
  assert.equal(patch.url, '/api/nf-cadastro/faturadores/a'); assert.equal(patch.method, 'PATCH')
  assert.equal(patch.body.ncm_fonte, 'produto'); assert.equal(patch.body.ncm, '4202.12.10')
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.doesNotMatch(el.textContent, /Editar faturador/, 'fecha ao gravar')

  // quem já está em "produto" salva sem pergunta; ir para outra escolha também não pergunta
  await click(linhas[2])
  await click(botao(el, 'Salvar'))
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.equal(gravacoes().length, 2); assert.equal(gravacoes()[1].body.ncm_fonte, 'produto')
  await click(linhas[1])
  await escolher(el, '')
  await click(botao(el, 'Salvar'))
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.equal(gravacoes().length, 3); assert.equal(gravacoes()[2].body.ncm_fonte, null)

  // faturador novo: nasce em "NCM padrão (fixo)"; criar com "produto" pergunta
  await click(el.querySelector('[data-acao="incluir"]')) // M-571: o + Incluir (era o "Novo faturador")
  assert.deepEqual(opcoes(el), OPCOES_AZ)
  assert.equal(selectNcm(el).value, '')
  await digitarNome(el, 'novo')
  await escolher(el, 'produto')
  await click(botao(el, 'Criar'))
  assert.ok(el.querySelector('[data-ncm-produto-pergunta]'))
  await click(botao(el.querySelector('[data-ncm-produto-pergunta]'), 'Cancelar'))
  assert.equal(gravacoes().length, 3, 'Cancelar não cria')
  await click(botao(el, 'Criar'))
  await click(botao(el.querySelector('[data-ncm-produto-pergunta]'), 'Ligar'))
  assert.equal(gravacoes().length, 4)
  assert.equal(gravacoes()[3].method, 'POST'); assert.equal(gravacoes()[3].body.ncm_fonte, 'produto')
  // Novo sem mexer na escolha: grava em "NCM padrão (fixo)" sem pergunta.
  await click(el.querySelector('[data-acao="incluir"]')) // M-571: o + Incluir (era o "Novo faturador")
  await digitarNome(el, 'outro')
  await click(botao(el, 'Criar'))
  assert.equal(el.querySelector('[data-ncm-produto-pergunta]'), null)
  assert.equal(gravacoes().length, 5); assert.equal(gravacoes()[4].body.ncm_fonte, null)
  fim()
}

// ── 3) M-305: o texto embaixo da escolha, um só e fixo; as outras duas opções sem texto novo
const frase = (el, texto) => [...el.querySelectorAll('p')].filter((p) => p.textContent.trim() === texto)
async function textoM305(liberada) {
  const { el, linhas, gravacoes, fim } = await montar(liberada)
  // "importacao": a frase de hoje e nenhuma outra
  await click(linhas[1])
  assert.equal(selectNcm(el).value, 'importacao')
  assert.equal(frase(el, DICA_IMPORTACAO).length, 1)
  assert.equal(el.querySelector('[data-ncm-produto-dica]'), null)
  assert.ok(!el.textContent.includes('bloqueio do NCM'))
  // "NCM padrão (fixo)": sem frase
  await escolher(el, '')
  assert.equal(frase(el, DICA_IMPORTACAO).length, 0)
  assert.equal(el.querySelector('[data-ncm-produto-dica]'), null)
  assert.ok(!el.textContent.includes('bloqueio do NCM'))
  await click(botao(el, 'cancelar'))
  // "NCM do produto": o texto novo, uma vez, letra por letra; o antigo não aparece
  await click(linhas[2])
  assert.equal(selectNcm(el).value, 'produto')
  const dicas = [...el.querySelectorAll('[data-ncm-produto-dica]')]
  assert.equal(dicas.length, 1)
  assert.equal(dicas[0].textContent.trim(), DICA)
  assert.equal(frase(el, DICA).length, 1)
  assert.ok(!el.textContent.includes(DICA_M278))
  await click(botao(el, 'cancelar'))
  assert.equal(gravacoes().length, 0, 'só olhar não grava')
  fim()
}

async function run() {
  // ── o código: a trava nasce desligada, textos exatos e nada cita o Bling nos textos novos
  const src = fs.readFileSync(ARQUIVO, 'utf8')
  assert.ok(src.includes(TRAVA), 'a trava do item 7 nasce desligada')
  assert.ok(src.includes(`const NCM_PRODUTO_DICA = '${DICA}'`))
  assert.ok(src.includes(`const NCM_PRODUTO_PERGUNTA = '${PERGUNTA}'`))
  for (const t of [DICA, PERGUNTA, 'NCM do produto']) assert.doesNotMatch(t, /bling/i)
  assert.match(src, /M-278 \(02\/12\/2026\)/)
  // M-305: um texto só, fixo (a constante literal, sem depender da chave), e o antigo saiu
  assert.match(src, /M-305 \(02\/12\/2026\)/)
  assert.ok(!src.includes(DICA_M278), 'o texto da M-278 saiu')
  assert.equal(src.split('NCM_PRODUTO_DICA').length - 1, 3, 'a constante, o title da lista e a frase embaixo da escolha')
  assert.ok(src.includes(DICA_IMPORTACAO), 'a frase do "importacao" não muda')

  await travaDesligada()
  await travaLigada()
  await textoM305(false)
  await textoM305(true)
  console.log('ok — nf-cadastros (M-278): trava desligada = a tela de hoje; ligada = 3 opções A–Z, frase, lista, pergunta (Cancelar não grava; Ligar grava); M-305: texto novo fixo, outras opções iguais')
}
run().catch((e) => { console.error(e); process.exit(1) })
