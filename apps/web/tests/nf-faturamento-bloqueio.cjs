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
// M-708 (10/12/2026): o Estoque de venda pela RESERVA (commits 0159560e, bfb14728, 2913f2ec). A tela não
// mudou: o servidor escreve o motivo em `erro_faturamento` e nos pulados/avisos do Enfileirar. Confere:
//  - o title (tooltip) do selo do Faturamento com os textos do servidor em "pendente" (espera a
//    próxima volta), "sem_estoque" (o código da peça na reserva; com a anotação do Observar na frente)
//    e "erro" (a anotação na frente do erro de antes); o selo, a cor e o contador não mudam;
//  - o aviso amarelo do Enfileirar com os pulados "Estoque de venda: …" (sem a faixa vermelha) e, no
//    422 só com eles, o aviso com o código (o motivo fica no title depois do Recarregar);
//  - o aviso dos `avisos` do Enfileirar (Observar · pelo Estoque iria …), kind "warning".
// M-807 (11/12/2026): a barra nova (Atualizar no lugar do Recarregar, Data no lugar da Janela, busca "Buscar por
// número ou nome...", contador "N pedidos · N selecionados"); sem as colunas Etiqueta e Impressão. O resto da
// tela nova está em tests/nf-faturamento-m807.cjs.
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLOptionElement', 'HTMLAnchorElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) globalThis[n] = n === 'window' ? window : window[n]
const ts = require('typescript'), Vue = require('vue'), { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
globalThis.history = window.history // o vue-router olha o history do navegador ao navegar
const { createRouter, createMemoryHistory, RouterLink } = require('vue-router')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icons = new Proxy({}, { get: (_, n) => ({ render: () => Vue.h('i', { 'data-icon': String(n) }) }) })
// M-807: os menus da barra (reka-ui) abertos sempre; a ordem das colunas e o Excel, os de verdade.
const { pecaDaOrdem } = require('./topo-cadastros.cjs')
const caixa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const pecas = {
  'reka-ui': { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', attrs, slots.default?.()) } },
  '~/composables/useOrdemColunas': pecaDaOrdem({ localStorage: window.localStorage }),
  '~/lib/planilhaXlsx': (() => { const m = {}; new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../lib/planilhaXlsx.ts'), 'utf8')))(m, require); return m })(),
  '~/lib/date': { isoToday: () => '2026-12-11' },
}

// O download da planilha: sem navegação de verdade.
window.HTMLAnchorElement.prototype.click = function () {}
URL.createObjectURL = () => 'blob:teste'
URL.revokeObjectURL = () => {}
let confirmacoes = []
globalThis.confirm = (msg) => { confirmacoes.push(msg); return true }

const ARQUIVO = path.resolve(__dirname, '../pages/nf-faturamento.vue')
const TRAVA = 'const ABRIR_PRODUTO_NA_TELA = true'
const FIM = 'Cadastre no produto (Estoque) para faturar.'
const VERMELHO = ['bg-[rgb(254,226,226)]', 'text-[rgb(153,27,27)]']
const CINZA = ['bg-gray-100', 'text-gray-600']

// ---------------------------------------------------------------- a API de mentira
let resposta = []
let notasResp = []
let enfileirarResp = null
let planilhaResp = null
let conferirResp = null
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
        if (url.startsWith('/api/notas-fiscais/pos-vendas?')) return { items: structuredClone(notasResp), total: notasResp.length }
        if (url.startsWith('/api/nf-cadastro/faturamento/conferir-frete/')) {
          const r = conferirResp
          if (r.erro) throw r.erro
          return structuredClone(r)
        }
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
  const req = (n) => (n === 'lucide-vue-next' ? icons : n === '~/lib/navGroups' ? { TABS_NF: [] } : n === '~/composables/usePlataformas' ? pecaDasPlataformas() : n in pecas ? pecas[n] : require(n))
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(source))(req, mod, mod.exports, ...Object.values(globals))
  return mod.exports
}

// M-772: o cadastro de Plataformas (composables/usePlataformas.ts, o de verdade), uma vez por processo.
let plataformasLidas = null
function pecaDasPlataformas() {
  if (!plataformasLidas) {
    plataformasLidas = {}
    new Function('exports', 'require', transpile(fs.readFileSync(path.resolve(__dirname, '../composables/usePlataformas.ts'), 'utf8')))(plataformasLidas, require)
  }
  return plataformasLidas
}
globalThis.fetch = async (url, opts) => {
  // M-772: a leitura do cadastro de Plataformas (as 11 de hoje) não entra nas chamadas da tela.
  if (url === '/api/plataformas') return { ok: true, status: 200, json: async () => [['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'], ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site']].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' })) }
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
  // M-1084: a coluna Pedido saiu; a linha continua marcada pelo nº de hoje (data-pedido)
  const linhaDe = (numero) => el.querySelector(`tbody tr[data-pedido="${numero}"]`)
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
  const recarregar = () => click(botao(el, /^Atualizar$/))
  const enfileirar = async (numero, r) => { enfileirarResp = r; await marcar(numero); await click(botao(el, /^Enfileirar/)) }
  const planilha = async (numero, r) => { planilhaResp = r; await marcar(numero); await click(botao(el, /^Gerar planilha/)) }
  const fim = () => { assert.deepEqual(avisos, []); app.unmount(); el.remove() }
  return { el, router, linhaDe, celula, selo, texto, contador, faixa, faixaTexto, marcar, recarregar, enfileirar, planilha, fim }
}

// ── M-807 × M-303: o pedido pendente e bloqueado que já tem a NF embalagem emitida aparece "OK" (a nota
// fecha a etapa), sem o texto do bloqueio e fora do contador; o sem nota continua "Bloqueado".
async function bloqueioComANota() {
  resposta = [linha(311870, { bloqueio: NCM }), linha(311871, { bloqueio: NCM }), linha(311872, { bloqueio: { modo: 'observar', texto: 'Falta a DUIMP: dg9.sp', skus: ['dg9.sp'] } })]
  const nf = { nota_id: 'n1', emitente: 'FIORE EMBALAGENS LTDA', cnpj: '1', numero: '9748', valor: 3.18, data_emissao: '2026-12-02 10:00:00', via: 'pedido', xml_guardado: true }
  notasResp = [311870, 311872].map((n) => ({
    pedido_bling: String(n), pedido_marketplace: `MLB${n}`, data_envio: '2026-12-02', envio_com_hora: false, loja: 'fiore', plataforma: 'ml',
    sku: 'x', produto: 'y', valor: 1, nf_embalagem: nf, nf_produto: null, pedido_cancelado: false,
  }))
  auth.user = { role: 'admin', erp: true }
  const t = await montar(false)
  assert.equal(t.selo('311870').textContent.trim(), 'OK', 'a NF embalagem fecha a etapa')
  assert.equal(t.texto('311870'), null, 'sem o texto do bloqueio')
  assert.equal(t.selo('311872').textContent.trim(), 'OK', 'o "observar" com nota também')
  assert.equal(t.texto('311872'), null)
  assert.equal(t.selo('311871').textContent.trim(), 'Bloqueado', 'sem nota: como antes')
  assert.equal(t.contador(), '3 pedidos · 0 selecionados · 1 bloqueado', 'só o sem nota conta')
  t.fim()
  notasResp = []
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
  assert.equal(t.contador(), '4 pedidos · 0 selecionados', 'contador da barra nova')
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
  // M-807: as colunas de Etiqueta (Emissão, Impressão, Imprimir) saíram
  const titulos = [...t.el.querySelectorAll('thead th')].map((th) => th.textContent.trim())
  assert.ok(!titulos.includes('Etiqueta') && !titulos.includes('Impressão') && !titulos.includes('Imprimir'), titulos.join('|'))
  assert.deepEqual([...t.el.querySelectorAll('tbody tr')].map((tr) => tr.dataset.pedido),
    resposta.map((r) => r.pedido_bling), 'a ordem das linhas é a do servidor')
  // M-1084: a célula mostra o nº da plataforma (a coluna Pedido saiu)
  assert.deepEqual([...t.el.querySelectorAll('tbody tr')].map((tr) => tr.querySelectorAll('td')[2].textContent.trim()),
    resposta.map((r) => r.pedido_marketplace))
  // contador: 8 ativos e 1 observar, sobre todas as linhas, também filtrado
  assert.equal(t.contador(), '11 pedidos · 0 selecionados · 8 bloqueados · 1 sem DUIMP ou NCM')
  const busca = t.el.querySelector('input[placeholder="Buscar por número ou nome..."]')
  busca.value = '311902'; busca.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()
  assert.equal(t.contador(), '1 pedido · 0 selecionados · 8 bloqueados · 1 sem DUIMP ou NCM', 'o filtro não muda a conta do bloqueio')
  busca.value = ''; busca.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()
  // 1 bloqueado (singular), só observar, e zero depois de cadastrar o NCM + Recarregar
  resposta = [linha(311870, { bloqueio: NCM }), linha(311902)]
  await t.recarregar()
  assert.equal(t.contador(), '2 pedidos · 0 selecionados · 1 bloqueado')
  resposta = [linha(311900, { bloqueio: { modo: 'observar', texto: 'x', skus: [] } })]
  await t.recarregar()
  assert.equal(t.contador(), '1 pedido · 0 selecionados · 1 sem DUIMP ou NCM')
  resposta = [linha(311870)]
  await t.recarregar()
  assert.equal(t.contador(), '1 pedido · 0 selecionados', 'zero: só o contador')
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
  assert.equal(t.faixaTexto(), `1 pedido não entrou na fila. ML MLB311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual([...t.faixa().querySelectorAll('strong')].map((s) => s.textContent), ['ML MLB311870'], 'M-1084: o nº da plataforma em negrito')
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
    lines: ['ML MLB311870: falta o NCM do produto dg1021.pi', '311999: sem estoque'] }, 'M-1084: o aviso amarelo com o nº da plataforma; fora das linhas, o nº como veio')

  // Recarregar, Janela e busca não a tiram (o Enfileirar já releu a lista)
  await t.recarregar()
  assert.ok(t.faixa(), 'Recarregar não tira')
  const trinta = t.el.querySelector('[data-menu="data"] input[data-data="dias30"]')
  trinta.checked = true; trinta.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
  assert.ok(chamadas.some((c) => c.url.includes('por=compra&de=2026-11-12&ate=2026-12-11')))
  assert.ok(t.faixa(), 'Data não tira')
  const busca = t.el.querySelector('input[placeholder="Buscar por número ou nome..."]')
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
  assert.equal(t.faixaTexto(), `1 pedido não entrou na fila. ML MLB311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [], '422 só com bloqueados: sem o aviso do código')
  // 422 misto: a faixa com o bloqueado e o aviso com o código
  const misto = { data: { detail: { code: 'nf_nenhum_pedido_gerado', pulados: [
    { numero: '311870', motivo: 'falta o NCM do produto dg1021.pi', bloqueado: true }, { numero: '311871', motivo: 'sem estoque' }] } } }
  await t.enfileirar('311870', { erro: misto })
  assert.equal(t.faixaTexto(), `1 pedido não entrou na fila. ML MLB311870: falta o NCM do produto dg1021.pi. ${FIM}`)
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
  assert.equal(t.faixaTexto(), `1 pedido não entrou na planilha. ML MLB311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.find((x) => x.kind === 'warning'), { kind: 'warning', title: '1 pedido(s) na planilha · 1 pulado(s)',
    lines: ['ML MLB311870: falta o NCM do produto dg1021.pi'] }, 'M-1084: o aviso amarelo com o nº da plataforma')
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
  assert.equal(t.faixaTexto(), `1 pedido não entrou na planilha. ML MLB311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [{ kind: 'error', title: 'Não foi possível gerar a planilha', lines: 'nf_nenhum_pedido_gerado' }])
  // 422 com os pulados no cabeçalho (como o arquivo): também lê
  toasts = []
  await t.planilha('311870', { status: 422, json: { detail: { code: 'nf_nenhum_pedido_gerado' } }, headers: { 'X-Pedidos-Pulados-Detalhe': b64(p1) } })
  assert.equal(t.faixaTexto(), `1 pedido não entrou na planilha. ML MLB311870: falta o NCM do produto dg1021.pi. ${FIM}`)
  assert.deepEqual(toasts.filter((x) => x.kind === 'error'), [])
  // e o Enfileirar troca pela dele
  await t.enfileirar('311870', { comandos: 1, pedidos_ok: 1, pulados: tres })
  assert.match(t.faixaTexto(), /^3 pedidos não entraram na fila\./)

  // nada é gravado além dos dois botões
  assert.deepEqual([...new Set(chamadas.filter((c) => c.method !== 'GET').map((c) => c.url))].sort(),
    ['/api/nf-cadastro/faturamento/enfileirar', '/api/nf-cadastro/faturamento/gerar-planilha'])
  t.fim()
}

// ---------------------------------------------------------------- M-708 (10/12/2026)
// Os textos exatos do servidor (apps/api/app/routers/nf.py), montados como ele monta:
//  - quem espera (Ligado): _PREFIXO_ESPERA "Estoque de venda: " (nf.py:1906) + a razão + " — o pedido
//    espera a próxima volta" (_motivo_espera, nf.py:1957-1958);
//  - Observar: nota_observar (nf.py:1951-1954), "Disponível −1" com o sinal de menos U+2212 (_com_sinal);
//  - a anotação vai À FRENTE do motivo de hoje, com " | " (_anotar_estoque_venda, nf.py:2476).
// Status sem linha em nf_faturamento chega como "pendente" (COALESCE, nf.py:809).
const NAO_RESERVOU = 'Estoque de venda: o Estoque ainda não reservou este pedido — o pedido espera a próxima volta' // nf.py:2225
const NAO_ACHOU = 'Estoque de venda: o Estoque não achou a peça: zz9 (não está no Estoque) — o pedido espera a próxima volta' // nf.py:2235, _sem_peca 2043-2047, rótulo 1893
const ARMAZEM_VAZIO = 'Estoque de venda: a reserva está num armazém sem a peça (dg054.ci: Disponível −3), e dg054.sp tem 5 —' +
  ' falta trocar o armazém do pedido — o pedido espera a próxima volta' // nf.py:2369-2373 (o "dg054.sp tem 5" de _numero_tem_em_outro_armazem)
const SEM_ESTOQUE_RESERVA = 'Aguardando Cancelamento — saldo negativo: dg054.ci' // nf.py:2885 e nf_auto_enfileirar.py:599; o código é o do item da reserva (nf.py:2349)
const OBSERVAR_B1 = 'Observar · pelo Estoque iria para Aguardando Cancelamento (b1: Disponível −1)' // nf.py:1951-1954
const OBSERVAR_NA_FRENTE = `${OBSERVAR_B1} | Aguardando Cancelamento — saldo negativo: b1` // nf.py:2476 (+ 2885 com o código do Bling, o de hoje)
const ERP_SEM_RESPOSTA_ERRO = 'Estoque de venda: a reserva do Estoque não respondeu — o pedido espera a próxima volta | falha na importação' // nf.py:2206 + 2476 + 3325
const OBSERVAR_PROCESSANDO = 'Observar · pelo Estoque iria para Aguardando Cancelamento (dg056: Disponível −1)' // nf.py:1951-1954 (anotado depois do "processando", nf.py:2972)

// ── 5) M-708: o title do selo do Faturamento com o motivo do Estoque de venda
async function seloEstoqueDeVenda() {
  resposta = [
    linha(830001, { erro_faturamento: NAO_RESERVOU }),
    linha(830002, { erro_faturamento: NAO_ACHOU }),
    linha(830003, { erro_faturamento: ARMAZEM_VAZIO }),
    linha(830004, { status_faturamento: 'sem_estoque', erro_faturamento: SEM_ESTOQUE_RESERVA }),
    linha(830005, { status_faturamento: 'sem_estoque', erro_faturamento: OBSERVAR_NA_FRENTE }),
    linha(830006, { status_faturamento: 'erro', erro_faturamento: ERP_SEM_RESPOSTA_ERRO }),
    linha(830007, { status_faturamento: 'processando', erro_faturamento: OBSERVAR_PROCESSANDO }),
    linha(830008),
  ]
  auth.user = { role: 'admin', erp: true }
  const t = await montar(true)
  const esperado = [
    ['830001', 'Pendente', CINZA, NAO_RESERVOU],
    ['830002', 'Pendente', CINZA, NAO_ACHOU],
    ['830003', 'Pendente', CINZA, ARMAZEM_VAZIO],
    ['830004', 'Sem estoque', ['bg-orange-100', 'text-orange-700'], SEM_ESTOQUE_RESERVA],
    ['830005', 'Sem estoque', ['bg-orange-100', 'text-orange-700'], OBSERVAR_NA_FRENTE],
    ['830006', 'Erro', ['bg-red-100', 'text-red-700'], ERP_SEM_RESPOSTA_ERRO],
    ['830007', 'Processando', ['bg-amber-100', 'text-amber-700'], OBSERVAR_PROCESSANDO],
    ['830008', 'Pendente', CINZA, ''],
  ]
  for (const [n, rotulo, cores, title] of esperado) {
    const s = t.selo(n)
    assert.equal(s.textContent.trim(), rotulo, `${n}: "${rotulo}"`)
    assert.ok(temClasses(s, cores), `${n}: as cores do "${rotulo}"`)
    assert.equal(s.getAttribute('title'), title, `${n}: o title é o motivo do servidor, inteiro`)
    assert.equal(t.texto(n), null, `${n}: o motivo do Estoque de venda não vira texto embaixo (não é bloqueio)`)
  }
  // o "Sem estoque" leva o código da peça na reserva (dg054.ci) no fim, onde quem lê os códigos acha
  assert.match(t.selo('830004').getAttribute('title'), /saldo negativo: dg054\.ci$/)
  // a anotação do Observar vem À FRENTE do motivo de hoje
  assert.ok(t.selo('830005').getAttribute('title').startsWith('Observar · pelo Estoque iria para Aguardando Cancelamento ('))
  assert.equal(t.contador(), '8 pedidos · 0 selecionados', 'o contador não conta o Estoque de venda (só o bloqueio da M-303)')
  assert.equal(t.faixa(), null)
  // a anotação seguinte troca a anterior (nf.py:2475-2476): Recarregar mostra a nova
  resposta = [linha(830001, { erro_faturamento: NAO_ACHOU }), linha(830006, { status_faturamento: 'erro', erro_faturamento: 'falha na importação' })]
  await t.recarregar()
  assert.equal(t.selo('830001').getAttribute('title'), NAO_ACHOU)
  assert.equal(t.selo('830006').getAttribute('title'), 'falha na importação', 'sem a anotação: só o erro de antes')
  t.fim()
}

// ── 6) M-708: o Enfileirar com pulados "Estoque de venda: …" (Ligado) e com avisos (Observar)
async function enfileirarEstoqueDeVenda() {
  resposta = [linha(830001), linha(830002), linha(830003)]
  auth.user = { role: 'admin', erp: true }
  const t = await montar(true)

  // Ligado, 200: 1 na fila, 1 esperando a reserva e 1 sem estoque pela reserva (nf.py:2892 e 2903).
  // O servidor já anotou o motivo de quem espera (nf.py:2972); a lista relida o traz no title.
  toasts = []
  resposta = [linha(830001, { erro_faturamento: NAO_RESERVOU }), linha(830002, { status_faturamento: 'processando' }),
    linha(830003, { status_faturamento: 'sem_estoque', erro_faturamento: SEM_ESTOQUE_RESERVA })]
  await t.enfileirar('830002', {
    comandos: 1, pedidos_ok: 1, avisos: [],
    pulados: [
      { numero: '830003', motivo: 'sem estoque (dg054.ci) — Aguardando Cancelamento' },
      { numero: '830001', motivo: NAO_RESERVOU },
    ],
  })
  assert.deepEqual(toasts, [{ kind: 'warning', title: '1 comando(s) · 1 pedido(s) · 2 pulado(s)', lines: [
    'ML MLB830003: sem estoque (dg054.ci) — Aguardando Cancelamento',
    'ML MLB830001: Estoque de venda: o Estoque ainda não reservou este pedido — o pedido espera a próxima volta',
  ] }], 'o aviso amarelo com o motivo inteiro; avisos vazio: sem o segundo aviso')
  assert.equal(t.faixa(), null, 'Estoque de venda não é bloqueio: sem a faixa vermelha')
  assert.equal(t.selo('830001').getAttribute('title'), NAO_RESERVOU, 'a lista relida traz o motivo no title')
  assert.equal(t.selo('830001').textContent.trim(), 'Pendente')
  assert.equal(t.selo('830003').getAttribute('title'), SEM_ESTOQUE_RESERVA)

  // Ligado, 422 só com quem espera (nf.py:2942-2950): não é bloqueado, então o aviso com o código.
  // A tela não mostra o motivo aí; o servidor já o anotou (nf.py:2944) e o Recarregar o põe no title.
  toasts = []
  resposta = [linha(830001)]
  await t.recarregar()
  await t.enfileirar('830001', { erro: { data: { detail: { code: 'nf_nenhum_pedido_gerado', pulados: [{ numero: '830001', motivo: ARMAZEM_VAZIO }] } } } })
  assert.deepEqual(toasts, [{ kind: 'error', title: 'Não foi possível enfileirar', lines: 'nf_nenhum_pedido_gerado' }])
  assert.equal(t.faixa(), null)
  resposta = [linha(830001, { erro_faturamento: ARMAZEM_VAZIO })]
  await t.recarregar()
  assert.equal(t.selo('830001').getAttribute('title'), ARMAZEM_VAZIO, 'depois do Recarregar, o motivo no title')

  // Observar, 200: nada pulado; o que o Estoque faria vai nos `avisos` (nf.py:2937-2941, 2974).
  toasts = []
  resposta = [linha(830001, { status_faturamento: 'processando', erro_faturamento: OBSERVAR_PROCESSANDO })]
  await t.enfileirar('830001', {
    comandos: 1, pedidos_ok: 1, pulados: [],
    avisos: [{ numero: '830001', motivo: 'Observar · pelo Estoque iria para Aguardando Cancelamento (dg056: Disponível −1)' }],
  })
  assert.deepEqual(toasts.map((x) => [x.kind, x.title]), [
    ['success', '1 comando(s) enfileirado(s) com 1 pedido(s)'],
    ['warning', '1 aviso(s) — o pedido saiu'],
  ])
  assert.deepEqual(toasts[1], { kind: 'warning', title: '1 aviso(s) — o pedido saiu',
    lines: ['ML MLB830001: Observar · pelo Estoque iria para Aguardando Cancelamento (dg056: Disponível −1)'] })
  assert.equal(t.faixa(), null)
  assert.equal(t.selo('830001').getAttribute('title'), OBSERVAR_PROCESSANDO)

  // Observar com 2 pedidos e 2 peças no mesmo pedido (sorted, "; " — nf.py:1953)
  toasts = []
  const doisAvisos = [
    { numero: '830001', motivo: 'Observar · pelo Estoque iria para Aguardando Cancelamento (dg054.ci: Disponível −1; dg056: Disponível −2)' },
    { numero: '830002', motivo: OBSERVAR_B1 },
  ]
  resposta = [linha(830001), linha(830002)]
  await t.recarregar()
  await t.marcar('830001')
  await t.enfileirar('830002', { comandos: 1, pedidos_ok: 2, pulados: [], avisos: doisAvisos })
  assert.deepEqual(toasts.find((x) => x.kind === 'warning'), { kind: 'warning', title: '2 aviso(s) — o pedido saiu', lines: [
    'ML MLB830001: Observar · pelo Estoque iria para Aguardando Cancelamento (dg054.ci: Disponível −1; dg056: Disponível −2)',
    'ML MLB830002: Observar · pelo Estoque iria para Aguardando Cancelamento (b1: Disponível −1)',
  ] })
  assert.equal(toasts.filter((x) => x.kind === 'warning').length, 1, 'um aviso só, com as duas linhas')
  assert.deepEqual(chamadas.filter((c) => c.method === 'POST').at(-1).body, { numeros: ['830001', '830002'] })
  t.fim()
}

// ── 7) M-1084 (17/12/2026): faixa e avisos com o nº da plataforma (nome + nº), o nº cru fora das
// linhas carregadas; o corpo do Enfileirar segue pelo nº de hoje; Puxar e confirmação sem Bling.
async function m1084() {
  resposta = [
    linha(311870, { bloqueio: NCM }),
    linha(311871, { pedido_marketplace: null }), // balcão: sem nº da plataforma
    linha(311872, { plataforma: null }), // sem o nome da plataforma: só o nº
  ]
  auth.user = { role: 'admin', erp: true }
  const t = await montar(false)
  confirmacoes = []
  toasts = []
  const p = (numero) => ({ numero, motivo: 'falta o NCM do produto dg1021.pi', bloqueado: true })
  await t.enfileirar('311870', { comandos: 1, pedidos_ok: 1, pulados: [p('311870'), p('311871'), p('311872'), p('999001')] })
  assert.deepEqual(confirmacoes, ['Enfileirar a importação de 1 pedido(s)? A marionete vai importar no sistema de destino de cada faturador.'])
  assert.deepEqual([...t.faixa().querySelectorAll('strong')].map((s) => s.textContent), ['ML MLB311870', '311871', 'MLB311872', '999001'],
    'nome + nº da plataforma; sem ele (ou fora das linhas carregadas), o número como veio')
  assert.deepEqual(toasts.find((x) => x.kind === 'warning').lines, [
    'ML MLB311870: falta o NCM do produto dg1021.pi', '311871: falta o NCM do produto dg1021.pi',
    'MLB311872: falta o NCM do produto dg1021.pi', '999001: falta o NCM do produto dg1021.pi',
  ])
  assert.deepEqual(chamadas.filter((c) => c.method === 'POST').at(-1).body, { numeros: ['311870'] }, 'o corpo segue pelo nº de hoje')
  assert.ok(!/bling/i.test(t.el.textContent), 'nunca "Bling" na tela')

  // Puxar do pedido: pelo nº da plataforma; o corpo continua {pedido_bling}; erro sem Bling
  await click(t.el.querySelector('[data-acao="conferir-frete"]'))
  const campo = t.el.querySelector('input[placeholder="Nº do pedido na plataforma"]')
  assert.ok(campo, 'placeholder "Nº do pedido na plataforma"')
  campo.value = '2612162AWPSD54'; campo.dispatchEvent(new window.Event('input', { bubbles: true })); await tick()
  conferirResp = { erro: { data: { detail: { code: 'nf_pedido_nao_encontrado' } } } }
  await click(botao(t.el, /^Puxar$/))
  assert.deepEqual(chamadas.at(-1), { url: '/api/nf-cadastro/faturamento/conferir-frete/auto', method: 'POST', body: { pedido_bling: '2612162AWPSD54' } })
  assert.ok(limpo(t.el.textContent).includes('Pedido não encontrado'))
  await click([...t.el.querySelectorAll('button')].filter((b) => /^Cotar$/.test(b.textContent.trim()))[0])
  assert.deepEqual(chamadas.at(-1), { url: '/api/nf-cadastro/faturamento/conferir-frete/pedido', method: 'POST', body: { pedido_bling: '2612162AWPSD54' } })
  assert.ok(limpo(t.el.textContent).includes('Pedido não encontrado'))
  assert.ok(!/bling/i.test(t.el.textContent), 'nem no Conferir frete')
  t.fim()
}

// ── 8) M-1009 (17/12/2026): o recado da nota gravado no DaVinci (nf_faturamento.recado). O servidor só manda
// o campo com a troca ligada (BLING_API_BASE); hoje a linha vem sem ele e a dica é a de antes. Com ele, a
// dica do selo é o erro_faturamento e, sem erro, o recado. Nenhum texto novo, selo e cores iguais.
async function recadoNaDica() {
  const RECADO = 'Sem estoque — saldo negativo: b1'
  resposta = [
    linha(830101), // hoje: sem o campo
    linha(830102, { recado: RECADO }), // a troca ligada, o 83955 recusado: pendente, sem erro
    linha(830103, { status_faturamento: 'sem_estoque', erro_faturamento: SEM_ESTOQUE_RESERVA, recado: RECADO }),
    linha(830104, { status_faturamento: 'restricao', erro_faturamento: null, recado: 'restrição' }),
    linha(830105, { recado: null }),
  ]
  auth.user = { role: 'admin', erp: true }
  const t = await montar(true)
  const esperado = [
    ['830101', 'Pendente', ''],
    ['830102', 'Pendente', RECADO],
    ['830103', 'Sem estoque', SEM_ESTOQUE_RESERVA],
    ['830104', 'restricao', 'restrição'], // o rótulo de sempre (badgeLabel não traduz)
    ['830105', 'Pendente', ''],
  ]
  for (const [n, rotulo, title] of esperado) {
    assert.equal(t.selo(n).textContent.trim(), rotulo, `${n}: o selo de antes`)
    assert.equal(t.selo(n).getAttribute('title'), title, `${n}: a dica`)
    assert.equal(t.texto(n), null, `${n}: o recado não vira texto embaixo`)
  }
  assert.equal(t.contador(), '5 pedidos · 0 selecionados', 'o recado não conta como bloqueio')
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
  await seloEstoqueDeVenda()
  await enfileirarEstoqueDeVenda()
  await bloqueioComANota()
  await m1084()
  console.log('ok — nf-faturamento (M-1084): faixa e avisos com nome + nº da plataforma (cru fora das linhas), corpo pelo nº de hoje, Puxar pelo nº da plataforma, textos sem Bling')
  await recadoNaDica()
  console.log('ok — nf-faturamento (M-1009): a dica do selo é o erro e, sem erro, o recado; sem o campo, a de antes')
  console.log('ok — nf-faturamento (M-303 × M-807): pendente + bloqueio + NF embalagem emitida → OK, sem texto, fora do contador')
  console.log('ok — nf-faturamento (M-303): selo "Bloqueado"/texto embaixo, "Abrir produto" (constante ligada), contador, faixa vermelha (fila e planilha, 422, Fechar)')
  console.log('ok — nf-faturamento (M-708): title do selo com o motivo do Estoque de venda (pendente, sem_estoque, erro), aviso amarelo dos pulados e aviso dos avisos (Observar)')
}
run().catch((e) => { console.error(e); process.exit(1) })
