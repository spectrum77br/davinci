// Run from apps/web: node tests/nf-faturamento-bloqueio.cjs
// M-303 (02/12/2026): NF Faturador › Faturamento (Painel de Faturamento) — pedido sem DUIMP ou sem
// NCM no produto. Só a tela (quem segura é o servidor). DOM real (jsdom) com a API de mentira;
// nenhum dado real. Confere:
//  - sem o campo `bloqueio` (ou null, ou outro modo): a tela de antes ("Pendente" cinza, "N de N");
//  - modo "ativo" em pedido pendente: selo "Bloqueado" (fundo rgb(254,226,226), letra rgb(153,27,27))
//    e, embaixo, o texto (11px, linha 14px, 3px, quebra sem alargar); "observar": "Pendente" e o
//    texto em cinza rgb(107,114,128); pedido que não está pendente: igual a antes;
//  - "Abrir produto": pela constante ABRIR_PRODUTO_NA_TELA — desligada, ninguém vê o link; ligada (como
//    está desde a M-304, que ensinou a moldura a ler o ?sku=), só administrador com ERP completo,
//    /erp-produtos?sku=<1º sku com encodeURIComponent>; é NuxtLink (aqui, o RouterLink de verdade): o
//    clique troca de página dentro do DaVinci, sem recarregar (os quadros do ERP seguem vivos), e o
//    Ctrl+clique fica com o navegador (outra aba);
//  - o contador sobre todas as linhas carregadas: 0, 1, 8, os dois modos e com filtro;
//  - a faixa vermelha depois do Enfileirar e do Gerar planilha: 1, 3 e 11 pedidos ("e mais N"),
//    "na fila" / "na planilha", 422 só com bloqueados (sem o aviso com o código) e misto (com o
//    aviso), planilha com os pulados no JSON ou no cabeçalho, o "×" (Fechar), Recarregar / Janela /
//    busca não a tiram, o próximo clique troca pelo resultado dele (sem bloqueado, some);
//  - o aviso amarelo continua igual, nada é gravado além do clique e nenhum texto novo cita o Bling.
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLOptionElement', 'HTMLAnchorElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) globalThis[n] = n === 'window' ? window : window[n]
const ts = require('typescript'), Vue = require('vue'), { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
globalThis.history = window.history // o vue-router olha o history do navegador ao navegar
const { createRouter, createMemoryHistory, RouterLink } = require('vue-router')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icons = new Proxy({}, { get: (_, n) => ({ render: () => Vue.h('i', { 'data-icon': String(n) }) }) })

// O download da planilha: sem navegação de verdade.
window.HTMLAnchorElement.prototype.click = function () {}
URL.createObjectURL = () => 'blob:teste'
URL.revokeObjectURL = () => {}
globalThis.confirm = () => true

const ARQUIVO = path.resolve(__dirname, '../pages/nf-faturamento.vue')
const TRAVA = 'const ABRIR_PRODUTO_NA_TELA = true'
const FIM = 'Cadastre no produto (Estoque) para faturar.'
const VERMELHO = ['bg-[rgb(254,226,226)]', 'text-[rgb(153,27,27)]']
const CINZA = ['bg-gray-100', 'text-gray-600']

// ---------------------------------------------------------------- a API de mentira
let resposta = []
let enfileirarResp = null
let planilhaResp = null
let chamadas = []
let toasts = []
const auth = Vue.reactive({ user: { role: 'admin', erp: true } })

function carregar(ligada) {
  let texto = fs.readFileSync(ARQUIVO, 'utf8')
  assert.equal(texto.split(TRAVA).length, 2, 'a constante existe uma vez')
  if (!ligada) texto = texto.replace(TRAVA, 'const ABRIR_PRODUTO_NA_TELA = false')
  const { descriptor, errors } = parse(texto, { filename: ARQUIVO })
  assert.deepEqual(errors, [])
  assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename: ARQUIVO, id: 'nff', compilerOptions: { isTS: true } }).errors, [])
  const source = compileScript(descriptor, { id: 'nff', inlineTemplate: true }).content
  const toast = (kind) => (title, lines) => toasts.push({ kind, title, lines })
  const globals = {
    definePageMeta: () => {},
    useApi: () => ({
      url: (p) => p,
      api: async (url, opts = {}) => {
        chamadas.push({ url, method: opts.method || 'GET', body: opts.body })
        if (url.startsWith('/api/nf-cadastro/faturamento?')) return structuredClone(resposta)
        if (url === '/api/nf-cadastro/faturamento/enfileirar') {
          const r = enfileirarResp
          if (r.erro) throw r.erro
          return structuredClone(r)
        }
        throw Error(`${opts.method} ${url}`)
      },
    }),
    useToasts: () => ({
      push: (t) => toasts.push(t), success: toast('success'), error: toast('error'), warning: toast('warning'), info: toast('info'),
    }),
    useCan: () => Vue.computed(() => true),
    useAuthStore: () => auth,
  }
  const mod = { exports: {} }
  const req = (n) => (n === 'lucide-vue-next' ? icons : n === '~/lib/navGroups' ? { TABS_NF: [] } : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(source))(req, mod, mod.exports, ...Object.values(globals))
  return mod.exports
}

globalThis.fetch = async (url, opts) => {
  chamadas.push({ url, method: opts?.method || 'GET', body: opts?.body })
  assert.equal(url, '/api/nf-cadastro/faturamento/gerar-planilha')
  const r = planilhaResp
  const headers = r.headers || {}
  return {
    ok: r.status === 200, status: r.status,
    headers: { get: (n) => (n in headers ? headers[n] : null) },
    json: async () => structuredClone(r.json),
    blob: async () => ({}),
  }
}
const b64 = (v) => Buffer.from(JSON.stringify(v), 'utf8').toString('base64')

// ---------------------------------------------------------------- ajudantes do DOM
const tick = async () => { for (let i = 0; i < 6; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const click = async (el) => { assert.ok(el, 'elemento existe'); el.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
const botao = (raiz, re) => [...raiz.querySelectorAll('button')].find((b) => re.test(b.textContent.trim()))
const limpo = (s) => s.replace(/\s+/g, ' ').trim()

async function montar(ligada) {
  chamadas = []
  toasts = []
  const M = carregar(ligada)
  const el = document.createElement('div'); document.body.appendChild(el)
  // O roteador de verdade (memória): o NuxtLink do Nuxt é o RouterLink por baixo.
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:caminho(.*)*', component: { render: () => null } }] })
  await router.push('/nf-faturamento')
  const app = Vue.createApp({ render: () => Vue.h(M.default) })
  app.use(router)
  app.component('NuxtLink', RouterLink)
  app.component('RouteTabs', { props: ['tabs'], render: () => null })
  const avisos = []; app.config.warnHandler = (m) => avisos.push(m)
  app.mount(el); await tick()
  const linhaDe = (numero) => [...el.querySelectorAll('tbody tr')].find((tr) => tr.querySelectorAll('td')[2]?.textContent.trim() === numero)
  const celula = (numero) => linhaDe(numero).querySelector('[data-celula-faturamento]')
  const selo = (numero) => celula(numero).querySelector('[data-selo-faturamento]')
  const texto = (numero) => celula(numero).querySelector('[data-bloqueio]')
  const contador = () => limpo(el.querySelector('[data-contador]').textContent)
  const faixa = () => el.querySelector('[data-faixa-bloqueio]')
  const faixaTexto = () => limpo(faixa().querySelector('[data-faixa-texto]').textContent)
  // Marca o pedido (o Gerar planilha e o Enfileirar com erro não limpam a seleção: já marcado, fica).
  const marcar = async (numero) => {
    const cb = linhaDe(numero).querySelector('input[type="checkbox"]')
    if (cb.checked) return
    cb.checked = true; cb.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  }
  const recarregar = () => click(botao(el, /^Recarregar$/))
  const enfileirar = async (numero, r) => { enfileirarResp = r; await marcar(numero); await click(botao(el, /^Enfileirar/)) }
  const planilha = async (numero, r) => { planilhaResp = r; await marcar(numero); await click(botao(el, /^Gerar planilha/)) }
  const fim = () => { assert.deepEqual(avisos, []); app.unmount(); el.remove() }
  return { el, router, linhaDe, celula, selo, texto, contador, faixa, faixaTexto, marcar, recarregar, enfileirar, planilha, fim }
}

const linha = (n, o = {}) => ({
  data: '2026-12-02', pedido_bling: String(n), pedido_marketplace: `MLB${n}`, plataforma: 'ML', conta: 'fiore',
  status_bling: 'Em aberto', status_faturamento: 'pendente', erro_faturamento: null, status_etiqueta: 'pendente',
  erro_etiqueta: null, status_impressao: 'pendente', erro_impressao: null, ...o,
})
const NCM = { modo: 'ativo', texto: 'Falta o NCM: dg1021.pi', skus: ['dg1021.pi'] }
const temClasses = (e, classes) => classes.every((c) => e.classList.contains(c))

// ── 1) sem os campos (ou null, ou outro modo): a tela de antes
async function semCampos() {
  resposta = [
    linha(1), linha(2, { bloqueio: null }), linha(3, { bloqueio: { modo: 'outro', texto: 'x', skus: ['a'] } }),
    linha(4, { status_faturamento: 'erro' }),
  ]
  const t = await montar(true)
  for (const n of ['1', '2', '3']) {
    assert.equal(t.selo(n).textContent.trim(), 'Pendente', `${n}: "Pendente"`)
    assert.ok(temClasses(t.selo(n), CINZA), `${n}: cinza`)
    assert.equal(t.texto(n), null, `${n}: sem texto embaixo`)
  }
  assert.equal(t.selo('4').textContent.trim(), 'Erro')
  assert.equal(t.contador(), '4 de 4', 'contador de antes')
  assert.equal(t.faixa(), null)
  assert.equal(t.el.querySelector('[data-abrir-produto]'), null)
  t.fim()
}

// ── 2) ativo e observar, com a constante desligada: ninguém vê o link
async function ativoObservar() {
  resposta = [
    linha(311870, { bloqueio: NCM }),
    ...[1, 2, 3, 4, 5, 6, 7].map((i) => linha(311870 + i, { conta: 'outra', bloqueio: { modo: 'ativo', texto: `Falta a DUIMP: dg${i}.sp`, skus: [`dg${i}.sp`] } })),
    linha(311900, { bloqueio: { modo: 'observar', texto: 'Falta a DUIMP: dg9.sp', skus: ['dg9.sp'] } }),
    // pedido que não está pendente: o selo dele, sem texto, e não conta
    linha(311901, { status_faturamento: 'ok', bloqueio: NCM }),
    linha(311902),
  ]
  auth.user = { role: 'admin', erp: true }
  const t = await montar(false)
  const s = t.selo('311870')
  assert.equal(s.textContent.trim(), 'Bloqueado')
  assert.ok(temClasses(s, ['rounded', 'px-2', 'py-0.5', 'text-xs', 'font-medium', ...VERMELHO]), 'no formato do "Erro", nas cores do pedido')
  assert.ok(!temClasses(s, ['bg-gray-100']))
  const tx = t.texto('311870')
  assert.equal(tx.textContent.trim(), 'Falta o NCM: dg1021.pi', 'só o texto, sem " · " (link desligado)')
  assert.ok(temClasses(tx, ['mt-[3px]', 'text-center', 'text-[11px]', 'leading-[14px]', 'text-foreground', 'whitespace-normal', 'w-0', 'min-w-full']),
    '11px/14px, 3px, no centro, letra escura, quebra sem alargar')
  assert.equal(t.el.querySelector('[data-abrir-produto]'), null, 'constante desligada: ninguém vê o link')
  // observar: "Pendente" e o texto em cinza
  assert.equal(t.selo('311900').textContent.trim(), 'Pendente')
  assert.ok(temClasses(t.selo('311900'), CINZA))
  assert.equal(t.texto('311900').textContent.trim(), 'Falta a DUIMP: dg9.sp')
  assert.ok(temClasses(t.texto('311900'), ['text-[rgb(107,114,128)]', 'text-[11px]']))
  assert.ok(!t.texto('311900').classList.contains('text-foreground'))
  // não pendente: igual a antes
  assert.equal(t.selo('311901').textContent.trim(), 'OK')
  assert.equal(t.texto('311901'), null)
  // os outros selos e colunas não mudam
  assert.equal(t.linhaDe('311870').querySelectorAll('td')[8].textContent.trim(), 'Pendente', 'Etiqueta igual')
  assert.equal(t.linhaDe('311870').querySelectorAll('td')[9].textContent.trim(), 'Pendente', 'Impressão igual')
  assert.deepEqual([...t.el.querySelectorAll('tbody tr')].map((tr) => tr.querySelectorAll('td')[2].textContent.trim()),
    resposta.map((r) => r.pedido_bling), 'a ordem das linhas é a do servidor')
  // contador: 8 ativos e 1 observar, sobre todas as linhas, também filtrado
  assert.equal(t.contador(), '11 de 11 · 8 bloqueados · 1 sem DUIMP ou NCM')
  const busca = t.el.querySelector('input[placeholder="Buscar pedido, conta, status…"]')
  busca.value = '311902'; busca.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()
  assert.equal(t.contador(), '1 de 11 · 8 bloqueados · 1 sem DUIMP ou NCM', 'o filtro não muda a conta')
  busca.value = ''; busca.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()
  // 1 bloqueado (singular), só observar, e zero depois de cadastrar o NCM + Recarregar
  resposta = [linha(311870, { bloqueio: NCM }), linha(311902)]
  await t.recarregar()
  assert.equal(t.contador(), '2 de 2 · 1 bloqueado')
  resposta = [linha(311900, { bloqueio: { modo: 'observar', texto: 'x', skus: [] } })]
  await t.recarregar()
  assert.equal(t.contador(), '1 de 1 · 1 sem DUIMP ou NCM')
  resposta = [linha(311870)]
  await t.recarregar()
  assert.equal(t.contador(), '1 de 1', 'zero: como antes')
  assert.equal(t.selo('311870').textContent.trim(), 'Pendente', 'NCM cadastrado + Recarregar: "Pendente"')
  assert.equal(t.texto('311870'), null)
  t.fim()
}

// ── 3) a constante ligada (como está: a moldura lê o ?sku=, M-304): só admin com ERP completo
async function linkLigado() {
  resposta = [
    linha(311870, { bloqueio: NCM }),
    linha(311871, { bloqueio: { modo: 'ativo', texto: 'Falta a DUIMP: a b/ç', skus: ['a b/ç', 'outro'] } }),
    linha(311872, { bloqueio: { modo: 'ativo', texto: 'Falta o NCM', skus: [] } }),
    linha(311873, { bloqueio: { modo: 'ativo', texto: 'Falta o NCM: dg115.sp+a003.sp', skus: ['dg115.sp+a003.sp'] } }),
    linha(311900, { bloqueio: { modo: 'observar', texto: 'Falta o NCM: dg1021.pi', skus: ['dg1021.pi'] } }),
  ]
  auth.user = { role: 'admin', erp: true }
  const t = await montar(true)
  assert.equal(limpo(t.texto('311870').textContent), 'Falta o NCM: dg1021.pi · Abrir produto')
  const a = t.texto('311870').querySelector('a[data-abrir-produto]')
  assert.equal(a.getAttribute('href'), '/erp-produtos?sku=dg1021.pi', 'link comum para o 1º sku')
  assert.equal(a.textContent.trim(), 'Abrir produto')
  assert.ok(temClasses(a, ['text-primary', 'font-medium', 'no-underline', 'whitespace-nowrap']), 'cor de link do tema, 500, sem sublinhado nem quebra')
  // o código chega inteiro do outro lado (o roteador escreve o endereço do jeito dele; o "+" vai como %2B)
  assert.equal(t.router.resolve(t.texto('311871').querySelector('a').getAttribute('href')).query.sku, 'a b/ç')
  assert.equal(t.texto('311873').querySelector('a').getAttribute('href'), '/erp-produtos?sku=dg115.sp%2Ba003.sp')
  assert.equal(t.router.resolve(t.texto('311873').querySelector('a').getAttribute('href')).query.sku, 'dg115.sp+a003.sp')
  assert.equal(t.texto('311872').textContent.trim(), 'Falta o NCM', 'sem sku: sem link')
  assert.equal(limpo(t.texto('311900').textContent), 'Falta o NCM: dg1021.pi · Abrir produto', 'observar também tem o link')
  // Ctrl+clique (e Shift, Cmd, botão do meio): fica com o navegador — outra aba; aqui nada muda.
  let prevenido = null
  const olhar = (e) => { prevenido = e.defaultPrevented; e.preventDefault() } // e o jsdom não tenta navegar
  document.addEventListener('click', olhar)
  a.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })); await tick()
  document.removeEventListener('click', olhar)
  assert.equal(prevenido, false, 'Ctrl+clique: o navegador abre outra aba')
  assert.equal(t.router.currentRoute.value.fullPath, '/nf-faturamento')
  // O clique comum troca de página DENTRO do DaVinci: o navegador não recarrega (os quadros do ERP ficam
  // vivos, com a trava do cadastro não salvo) e o roteador vai a /erp-produtos?sku=dg1021.pi.
  const clique = new window.MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })
  a.dispatchEvent(clique); await tick()
  assert.equal(clique.defaultPrevented, true, 'o clique não recarrega a página')
  assert.equal(t.router.currentRoute.value.path, '/erp-produtos')
  assert.equal(t.router.currentRoute.value.query.sku, 'dg1021.pi')
  await t.router.push('/nf-faturamento'); await tick()
  // sem o ERP completo, ou sem ser administrador: só o texto
  auth.user = { role: 'admin', erp: false }
  await tick()
  assert.equal(t.el.querySelector('[data-abrir-produto]'), null)
  assert.equal(t.texto('311870').textContent.trim(), 'Falta o NCM: dg1021.pi')
  auth.user = { role: 'user', erp: true }
  await tick()
  assert.equal(t.el.querySelector('[data-abrir-produto]'), null)
  auth.user = { role: 'admin', erp: true }
  await tick()
  assert.ok(t.el.querySelector('[data-abrir-produto]'))
  t.fim()
}

// ── 4) a faixa: Enfileirar e Gerar planilha
async function faixa() {
  resposta = [linha(311870, { bloqueio: NCM }), linha(311871), linha(311872)]
  auth.user = { role: 'admin', erp: true }
  const t = await montar(false)
  assert.equal(t.faixa(), null)

  // 1 bloqueado + 1 pulado por outro motivo, com 1 pedido na fila: o aviso amarelo continua igual
  await t.enfileirar('311870', {
    comandos: 1, pedidos_ok: 1,
    pulados: [{ numero: '311870', motivo: 'falta o NCM do produto dg1021.pi', bloqueado: true }, { numero: '311999', motivo: 'sem estoque' }],
  })
  assert.equal(t.faixaTexto(), `1 pedido não entrou na fila. 311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual([...t.faixa().querySelectorAll('strong')].map((s) => s.textContent), ['311870'], 'número em negrito')
  assert.ok(temClasses(t.faixa(), ['text-[13px]', 'leading-[18px]', 'text-[rgb(153,27,27)]', 'bg-[rgb(254,242,242)]', 'border',
    'border-[rgb(254,202,202)]', 'rounded-lg', 'px-3', 'py-2']), 'o visual da faixa')
  const fechar = t.faixa().querySelector('[data-faixa-fechar]')
  assert.equal(fechar.getAttribute('title'), 'Fechar')
  // entre os filtros e a tabela
  const tabela = t.el.querySelector('table')
  assert.ok(t.faixa().compareDocumentPosition(tabela) & window.Node.DOCUMENT_POSITION_FOLLOWING, 'antes da tabela')
  assert.ok(t.el.querySelector('[data-contador]').compareDocumentPosition(t.faixa()) & window.Node.DOCUMENT_POSITION_FOLLOWING, 'depois dos filtros')
  const amarelo = toasts.find((x) => x.kind === 'warning')
  assert.deepEqual(amarelo, { kind: 'warning', title: '1 comando(s) · 1 pedido(s) · 2 pulado(s)',
    lines: ['311870: falta o NCM do produto dg1021.pi', '311999: sem estoque'] }, 'o aviso amarelo continua igual')

  // Recarregar, Janela e busca não a tiram (o Enfileirar já releu a lista)
  await t.recarregar()
  assert.ok(t.faixa(), 'Recarregar não tira')
  const janela = t.el.querySelector('select')
  janela.value = '30'; janela.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  assert.ok(chamadas.some((c) => c.url.includes('dias=30')))
  assert.ok(t.faixa(), 'Janela não tira')
  const busca = t.el.querySelector('input[placeholder="Buscar pedido, conta, status…"]')
  busca.value = 'nada'; busca.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()
  assert.ok(t.faixa(), 'busca não tira')
  busca.value = ''; busca.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()

  // o "×" fecha
  await click(t.faixa().querySelector('[data-faixa-fechar]'))
  assert.equal(t.faixa(), null)

  // 3 pedidos (motivo com ponto final não dobra o ponto)
  const tres = [
    { numero: '1', motivo: 'falta o NCM do produto a.pi', bloqueado: true },
    { numero: '2', motivo: 'falta a DUIMP do produto b.sp.', bloqueado: true },
    { numero: '3', motivo: 'falta o NCM do produto c.pi', bloqueado: true },
  ]
  await t.enfileirar('311871', { comandos: 1, pedidos_ok: 1, pulados: tres })
  assert.equal(t.faixaTexto(), `3 pedidos não entraram na fila. 1: falta o NCM do produto a.pi; 2: falta a DUIMP do produto b.sp; 3: falta o NCM do produto c.pi. ${FIM}`)

  // 11 pedidos: até 10 e "e mais 1"
  const onze = Array.from({ length: 11 }, (_, i) => ({ numero: String(400 + i), motivo: `m${i}`, bloqueado: true }))
  await t.enfileirar('311871', { comandos: 1, pedidos_ok: 1, pulados: onze })
  assert.equal(t.faixaTexto(),
    `11 pedidos não entraram na fila. ${onze.slice(0, 10).map((p) => `${p.numero}: ${p.motivo}`).join('; ')} e mais 1. ${FIM}`)
  assert.equal(t.faixa().querySelectorAll('strong').length, 10)

  // resultado novo sem bloqueado: some
  await t.enfileirar('311871', { comandos: 1, pedidos_ok: 1, pulados: [] })
  assert.equal(t.faixa(), null, 'sem bloqueado, some')

  // 422 só com bloqueados: a faixa, sem o aviso com o código
  toasts = []
  const so = { data: { detail: { code: 'nf_nenhum_pedido_gerado', pulados: [{ numero: '311870', motivo: 'falta o NCM do produto dg1021.pi', bloqueado: true }] } } }
  await t.enfileirar('311870', { erro: so })
  assert.equal(t.faixaTexto(), `1 pedido não entrou na fila. 311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [], '422 só com bloqueados: sem o aviso do código')
  // 422 misto: a faixa com o bloqueado e o aviso com o código
  const misto = { data: { detail: { code: 'nf_nenhum_pedido_gerado', pulados: [
    { numero: '311870', motivo: 'falta o NCM do produto dg1021.pi', bloqueado: true }, { numero: '311871', motivo: 'sem estoque' }] } } }
  await t.enfileirar('311870', { erro: misto })
  assert.equal(t.faixaTexto(), `1 pedido não entrou na fila. 311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [{ kind: 'error', title: 'Não foi possível enfileirar', lines: 'nf_nenhum_pedido_gerado' }])
  // outro erro (sem pulados): o aviso de antes e a faixa some
  toasts = []
  await t.enfileirar('311870', { erro: { data: { detail: { code: 'nf_outro' } } } })
  assert.equal(t.faixa(), null)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [{ kind: 'error', title: 'Não foi possível enfileirar', lines: 'nf_outro' }])

  // ---------------------------------------------------------------- Gerar planilha
  toasts = []
  const p1 = [{ numero: '311870', motivo: 'falta o NCM do produto dg1021.pi', bloqueado: true }]
  await t.planilha('311871', { status: 200, headers: { 'X-Pedidos-Ok': '1', 'X-Pedidos-Pulados': '1', 'X-Pedidos-Pulados-Detalhe': b64(p1) } })
  assert.equal(t.faixaTexto(), `1 pedido não entrou na planilha. 311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.find((x) => x.kind === 'warning'), { kind: 'warning', title: '1 pedido(s) na planilha · 1 pulado(s)',
    lines: ['311870: falta o NCM do produto dg1021.pi'] }, 'o aviso amarelo continua igual')
  // planilha sem bloqueado: some
  await t.planilha('311871', { status: 200, headers: { 'X-Pedidos-Ok': '1', 'X-Pedidos-Pulados': '0' } })
  assert.equal(t.faixa(), null)
  // 422 só com bloqueados (no JSON): faixa, sem o aviso do código
  toasts = []
  const tresP = tres.map((p) => ({ ...p }))
  await t.planilha('311870', { status: 422, json: { detail: { code: 'nf_nenhum_pedido_gerado', pulados: tresP } } })
  assert.match(t.faixaTexto(), /^3 pedidos não entraram na planilha\. 1: /)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [])
  // 422 misto: faixa e o aviso com o código
  await t.planilha('311870', { status: 422, json: { detail: { code: 'nf_nenhum_pedido_gerado', pulados: [...p1, { numero: '9', motivo: 'sem faturador' }] } } })
  assert.equal(t.faixaTexto(), `1 pedido não entrou na planilha. 311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [{ kind: 'error', title: 'Não foi possível gerar a planilha', lines: 'nf_nenhum_pedido_gerado' }])
  // 422 com os pulados no cabeçalho (como o arquivo): também lê
  toasts = []
  await t.planilha('311870', { status: 422, json: { detail: { code: 'nf_nenhum_pedido_gerado' } }, headers: { 'X-Pedidos-Pulados-Detalhe': b64(p1) } })
  assert.equal(t.faixaTexto(), `1 pedido não entrou na planilha. 311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [])
  // e o Enfileirar troca pela dele
  await t.enfileirar('311870', { comandos: 1, pedidos_ok: 1, pulados: tres })
  assert.match(t.faixaTexto(), /^3 pedidos não entraram na fila\./)

  // nada é gravado além dos dois botões
  assert.deepEqual([...new Set(chamadas.filter((c) => c.method !== 'GET').map((c) => c.url))].sort(),
    ['/api/nf-cadastro/faturamento/enfileirar', '/api/nf-cadastro/faturamento/gerar-planilha'])
  t.fim()
}

async function run() {
  const src = fs.readFileSync(ARQUIVO, 'utf8')
  assert.ok(src.includes(TRAVA), '"Abrir produto" ligado (M-304: a moldura lê o ?sku=)')
  assert.match(fs.readFileSync(path.resolve(__dirname, '../components/ErpTelas.vue'), 'utf8'), /query\??\.sku/,
    'a moldura lê o ?sku= (M-304); se deixar de ler, desligue a constante e ajuste este teste')
  assert.match(src, /M-303 \(02\/12\/2026\)/)
  for (const t of [FIM, 'Bloqueado', 'Abrir produto', 'sem DUIMP ou NCM', 'pedidos não entraram', 'pedido não entrou']) {
    assert.ok(src.includes(t), `texto "${t}" na tela`)
    assert.doesNotMatch(t, /bling/i, 'nenhum texto novo cita o Bling')
  }
  await semCampos()
  await ativoObservar()
  await linkLigado()
  await faixa()
  console.log('ok — nf-faturamento (M-303): selo "Bloqueado"/texto embaixo, "Abrir produto" (constante ligada), contador, faixa vermelha (fila e planilha, 422, Fechar)')
}
run().catch((e) => { console.error(e); process.exit(1) })
