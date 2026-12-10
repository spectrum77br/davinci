// node tests/devolucoes-antigo-manutencao-m695.cjs
// M-695 (revisão de 10/12/2026, commit 7a99c046): a tela antiga de Devoluções
// (pages/devolucoes-antigo.vue, aba Lançamentos) com a linha finalizada pela subaba Manutenção
// do Pedidos. Essa linha vai ao Bling com outra observação: o `estoque_obs` do servidor é
// "Manutenção finalizada · pedido N" (apps/api/app/services/devolution_stock_return.py:1265-1273,
// `OBS_MANUTENCAO_FINALIZADA` e `_obs`; posto no DevolutionOut em
// apps/api/app/schemas/devolutions.py:139-152). Com a entrada "sem confirmação", os botões
// "Tentar de novo" e "Já entrou" da coluna "Data devolvido estoque" mandam procurar ESSE texto no
// extrato — com o "Devolução pedido N" de antes a pessoa não acharia a entrada e lançaria de novo.
//
// A página DE VERDADE (o <script setup> e o template compilados) montada no jsdom, aberta na aba
// Lançamentos (`?tab=lancamentos`), com o servidor de mentira (só dados FALSOS, nenhuma rede),
// o confirm/prompt do navegador respondidos pelo teste. Confere o que cada botão envia (rota e
// corpo) e o que a tela mostra (a célula, as perguntas e os avisos do canto).
// A hora da célula ("pedido em 10/12/26, 10:00") é a de Brasília, em qualquer máquina.
process.env.TZ = 'America/Sao_Paulo'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const base = path.join(__dirname, '..')
const req = (n) => require(require.resolve(n, { paths: [base] }))
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = req('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/devolucoes-antigo?tab=lancamentos' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'FormData', 'File', 'getComputedStyle', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
// O TransitionGroup dos avisos tira o aviso fechado no quadro seguinte (o jsdom não tem quadros).
globalThis.requestAnimationFrame = (cb) => setImmediate(() => cb(Date.now()))
const ts = req('typescript')
const Vue = req('vue')
const { parse, compileScript } = req('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

// ── a página ───────────────────────────────────────────────────────────────────
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  const m = /^~\/lib\/(.+)$/.exec(nome)
  if (!m) throw new Error(`import inesperado: ${nome}`)
  if (!libs.has(nome)) {
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.join(base, `lib/${m[1]}.ts`), 'utf8')))(requerer, mod, mod.exports)
    libs.set(nome, mod.exports)
  }
  return libs.get(nome)
}
const arqPagina = path.join(base, 'pages/devolucoes-antigo.vue')
const { descriptor, errors } = parse(fs.readFileSync(arqPagina, 'utf8'), { filename: arqPagina })
assert.deepEqual(errors, [])
const codigoPagina = transpile(
  compileScript(descriptor, { id: 'devolucoes-antigo-m695', inlineTemplate: true }).content.replace(/import\.meta\.server/g, 'false'),
)

// ── ambiente falso ─────────────────────────────────────────────────────────────
let chamadas = []
let rotas = []
let perguntas = []
let respostasConfirm = []
let respostaPrompt = null
// O navegador: confirm/prompt respondidos pelo teste (a ordem das respostas é a das perguntas).
globalThis.confirm = (t) => { perguntas.push({ tipo: 'confirm', texto: t }); return respostasConfirm.length ? respostasConfirm.shift() : false }
window.confirm = globalThis.confirm
window.prompt = (t, sugerido) => { perguntas.push({ tipo: 'prompt', texto: t, sugerido }); return respostaPrompt }
// Relógios da página (avisos que fecham sozinhos, conferência de 60 s): ficam parados.
window.setTimeout = () => 0
window.clearTimeout = () => {}

async function api(url, opts = {}) {
  const metodo = opts.method || 'GET'
  const body = opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))
  chamadas.push({ url, metodo, body })
  const r = rotas.find((x) => x.metodo === metodo && (typeof x.url === 'string' ? x.url === url : x.url.test(url)))
  if (!r) throw new Error(`rota inesperada: ${metodo} ${url}`)
  const out = typeof r.resposta === 'function' ? await r.resposta({ url, body }) : r.resposta
  if (out && out.__erro) { const e = new Error(`[API] ${out.__status || 400}`); e.status = out.__status; e.data = { detail: out.__erro }; throw e }
  return JSON.parse(JSON.stringify(out))
}

const OBS = 'Manutenção finalizada · pedido 306120'
// O texto que a conferência do worker grava ao virar "sem confirmação"
// (apps/api/app/services/devolution_stock_return.py:1243-1247).
const ERRO_SEM_CONFIRMACAO = 'O Bling respondeu com erro e a entrada não apareceu em 10 min. Confira o extrato do SKU f105.ci no Bling antes de tentar de novo.'
const linha = (over = {}) => ({
  id: 'L1', data: '2026-11-08T12:00:00Z', pedido_bling: '306120', pedido_marketplace: 'MKT1', conta: 'vortan', cliente: 'Marcos',
  situacao_bling_id: 1, situacao_bling_nome: 'Aguardando Devolução', sku: 'f105.ci', produtos: 'Fossibot F105', custo_produto: 612,
  condicao_produto: 'Manutenção', link_abertura: 'https://x.y/abertura', reembolso: true, motivo_devolucao: null, link_envio: null,
  custo_manutencao: 80, tecnico: 'Shark', devolver_estoque: true, manutencao: true, observacao: null, troca_sku: null, troca_condicao: null,
  estoque_suffix: null, quantidade: 1, estoque_destino_sku: 'f105.ci', estoque_nova_tag: null, estoque_novo_campos: null,
  manutencao_destino: 'Novo', tag: 'ci', data_devolvido_estoque: '2026-12-10T13:00:00Z', prazo: null, prazo_contestacao: null,
  estoque_mov_sku: null, estoque_mov_bling_id: null, estoque_mov_action: null, estoque_mov_qty: null, estoque_mov_revertido_at: null,
  // A linha finalizada pela subaba Manutenção do Pedidos cuja entrada não foi confirmada.
  estoque_status: 'sem_confirmacao', estoque_erro: ERRO_SEM_CONFIRMACAO, estoque_tentativa_at: '2026-12-10T13:00:00Z',
  estoque_conferir_sku: 'f105.ci', estoque_conferir_action: null, estoque_auto_tentativas: 0, estoque_obs: OBS,
  manutencao_finalizada_em: '2026-12-10T13:00:00Z',
  created_at: '2026-11-16T10:00:00Z', updated_at: '2026-12-10T13:00:00Z', anexos: [], ...over,
})
// A linha depois da entrada registrada (o que o servidor devolve nos dois botões).
const entrou = (over = {}) => linha({ estoque_status: 'ok', estoque_erro: null, estoque_conferir_sku: null, estoque_mov_sku: 'f105.ci', estoque_mov_bling_id: 9, estoque_mov_action: 'entry_existing', estoque_mov_qty: 1, ...over })

const vazio = (nome) => ({ name: nome, inheritAttrs: false, setup: () => () => null })
const tick = async () => { for (let i = 0; i < 10; i++) { await Promise.resolve(); await Vue.nextTick(); await new Promise((r) => setTimeout(r, 0)) } }
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

async function montar(linhas) {
  chamadas = []; perguntas = []; respostasConfirm = []; respostaPrompt = null
  rotas = [
    { metodo: 'GET', url: /^\/api\/devolutions\?/, resposta: () => ({ items: linhas, total: linhas.length, total_pedidos: linhas.length, reembolso_itens: 0, reembolso_pedidos: 0 }) },
    { metodo: 'GET', url: '/api/devolutions/acompanhamento', resposta: { items: [], total_pedidos: 0 } },
    { metodo: 'GET', url: '/api/devolutions/situacoes-bling', resposta: { items: [] } },
  ]
  const g = {
    definePageMeta: () => {},
    useApi: () => ({ api }),
    useCan: () => Vue.computed(() => true),
    useIsAdmin: () => Vue.computed(() => true),
    useAuthStore: () => ({ user: { email: 'alguem@tuta.com' } }),
    useRoute: () => ({ query: { tab: 'lancamentos' } }),
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount,
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, codigoPagina)(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const Pagina = mod.exports.default
  const el = window.document.createElement('div')
  window.document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Pagina) }) })
  // O Button do shadcn: um <button> de verdade (o clique e o disabled passam pelos attrs).
  app.component('Button', { setup: (_, { slots }) => () => Vue.h('button', slots.default?.()) })
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: String(p.to || '') }, slots.default?.()) })
  for (const n of ['PageHeader', 'StatCard', 'ObservacaoPopover', 'InformarThreemaModal', 'DevolucaoEstoqueModal', 'DevolucaoManutencaoModal', 'DevolucaoTrocaSkuModal']) app.component(n, vazio(n))
  const erros = []
  app.config.errorHandler = (e) => { erros.push(e) }
  app.config.warnHandler = (m) => { erros.push(new Error(`aviso do Vue: ${m}`)) }
  app.mount(el)
  await tick()
  // A célula da coluna "Data devolvido estoque" da linha do pedido 306120 (aba Lançamentos).
  const celula = () => {
    const tabela = [...el.querySelectorAll('table')].find((tb) => [...tb.querySelectorAll('thead th')].some((th) => texto(th) === 'Data devolvido estoque'))
    assert.ok(tabela, 'a tabela da aba Lançamentos')
    const col = [...tabela.querySelectorAll('thead tr:nth-child(2) th')].findIndex((th) => texto(th) === 'Data devolvido estoque')
    const tr = [...tabela.querySelectorAll('tbody tr')].find((x) => x.textContent.includes('306120'))
    assert.ok(tr, 'a linha do pedido 306120 está na tabela')
    return tr.children[col]
  }
  const botaoJaEntrou = () => celula().querySelector('button[data-estoque-ja-entrou]')
  const botaoTentar = () => celula().querySelector('button[data-estoque-tentar]')
  // Os avisos do canto (topo à direita): título e linhas, como a pessoa lê.
  const avisos = () => [...el.querySelectorAll('div.fixed.top-4.right-4 > div')].map((d) => ({
    titulo: texto(d.querySelector('.font-semibold')),
    linhas: [...d.querySelectorAll('li')].map(texto),
  }))
  const clicar = async (b) => { assert.ok(b, 'o botão existe'); assert.equal(b.disabled, false, 'botão habilitado'); b.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
  const fim = () => { app.unmount(); el.remove(); assert.deepEqual(erros.map(String), [], 'sem erro/aviso do Vue') }
  return { el, celula, botaoJaEntrou, botaoTentar, avisos, clicar, fim }
}
const posts = () => chamadas.filter((c) => c.metodo === 'POST').map((c) => [c.url, c.body])
// A entrada pendente da célula (o bloco com data-estoque-status), ou null quando já entrou.
const pendente = (td) => td.querySelector('[data-estoque-status]')?.getAttribute('data-estoque-status') ?? null
// Resposta do servidor que fica no ar até o teste soltar (para ver a tela no meio do caminho).
function pendurada() {
  let soltar
  const promessa = new Promise((r) => { soltar = r })
  return { resposta: () => promessa, soltar }
}
const ROTA_TENTAR = '/api/devolutions/L1/estoque/tentar-de-novo'
const ROTA_JA_ENTROU = '/api/devolutions/L1/estoque/ja-entrou'
// As perguntas da tela, montadas do `estoque_obs` do servidor (pages/devolucoes-antigo.vue,
// tentarEstoqueDeNovo e estoqueJaEntrou).
const PERGUNTA_TENTAR = 'A entrada de f105.ci não foi confirmada — ela PODE ter entrado.\n\n'
  + `Abra o extrato de estoque de f105.ci no Bling e procure a entrada "${OBS}". Se ela existir, use "Já entrou" (lançar de novo dobra o estoque).\n\n`
  + 'Conferi no Bling e a entrada NÃO existe. Lançar agora?'
const PERGUNTA_JA_ENTROU = `Em qual SKU você viu a entrada "${OBS}" no extrato do Bling?\n\n`
  + 'O DaVinci só registra (não lança nada no Bling) — e o estorno ao excluir volta a funcionar.'
// A célula com a entrada registrada: a data do pedido e o SKU em verde, sem os botões.
function confereEntrou(t, sku) {
  const td = t.celula()
  assert.equal(pendente(td), null, 'a entrada não está mais pendente')
  assert.equal(td.querySelector('button'), null, 'sem "Já entrou" nem "Tentar de novo"')
  const chip = td.querySelector('span[title^="Estoque devolvido no Bling"]')
  assert.ok(chip, 'o SKU da entrada em verde')
  assert.equal(texto(chip), sku)
  assert.equal(chip.getAttribute('title'), `Estoque devolvido no Bling: +1 un. em ${sku}`)
  assert.equal(texto(td.querySelector('span')), '10/12/26, 10:00')
}

;(async () => {
  // 1 ─ a aba Lançamentos mostra a linha finalizada pela Manutenção com a entrada "sem confirmação":
  //     a etiqueta, o texto da conferência, a hora do pedido e os dois botões; ao abrir, nada é enviado
  {
    const t = await montar([linha()])
    const td = t.celula()
    assert.equal(pendente(td), 'sem_confirmacao')
    assert.equal(texto(td.querySelector('[data-estoque-badge]')), 'Entrada não confirmada')
    assert.equal(td.querySelector('[data-estoque-badge]').getAttribute('data-estoque-badge'), 'sem_confirmacao')
    assert.ok([...td.querySelectorAll('span')].some((s) => texto(s) === ERRO_SEM_CONFIRMACAO), 'o texto da conferência na célula')
    assert.ok([...td.querySelectorAll('span')].some((s) => texto(s) === 'pedido em 10/12/26, 10:00'))
    assert.equal(texto(t.botaoJaEntrou()), 'Já entrou')
    assert.equal(t.botaoJaEntrou().title, 'Você viu a entrada no extrato do Bling: o DaVinci só registra (não lança nada)')
    assert.equal(texto(t.botaoTentar()), 'Tentar de novo')
    assert.deepEqual([...td.querySelectorAll('button')].map(texto), ['Já entrou', 'Tentar de novo'])
    assert.deepEqual(posts(), [], 'abrir a tela não envia nada')
    assert.deepEqual(t.avisos(), [])
    t.fim()
  }

  // 2 ─ "Tentar de novo" com o confirm respondido Cancelar (confirm=false): a pergunta manda procurar
  //     a entrada "Manutenção finalizada · pedido 306120" (não "Devolução pedido 306120") e NADA é
  //     enviado; a linha segue como estava
  {
    const t = await montar([linha()])
    respostasConfirm = [false]
    await t.clicar(t.botaoTentar())
    assert.deepEqual(perguntas, [{ tipo: 'confirm', texto: PERGUNTA_TENTAR }])
    assert.ok(perguntas.every((p) => !p.texto.includes('Devolução pedido')))
    assert.deepEqual(posts(), [], 'confirm=false: nenhum POST')
    assert.deepEqual(t.avisos(), [], 'nenhum aviso')
    assert.equal(pendente(t.celula()), 'sem_confirmacao')
    assert.deepEqual([...t.celula().querySelectorAll('button')].map((b) => [texto(b), b.disabled]), [['Já entrou', false], ['Tentar de novo', false]])
    t.fim()
  }

  // 3 ─ "Tentar de novo" confirmado: POST na rota tentar-de-novo com `confirmo_conferi_no_bling: true`
  //     (a linha está "sem confirmação": o servidor recusa sem ele, apps/api/app/routers/devolutions.py:3326-3336).
  //     No ar: o aviso "Atualizando o estoque no Bling…" e os dois botões desligados (o Tentar girando).
  //     Respondido (`entry_existing`, a mensagem de devolution_stock_return.py:1633-1636): o aviso
  //     verde "Bling · estoque atualizado" e a célula com o SKU da entrada
  {
    const t = await montar([linha()])
    const resp = pendurada()
    rotas.push({ metodo: 'POST', url: ROTA_TENTAR, resposta: resp.resposta })
    respostasConfirm = [true]
    await t.clicar(t.botaoTentar())
    assert.deepEqual(perguntas.map((p) => p.texto), [PERGUNTA_TENTAR])
    assert.deepEqual(posts(), [[ROTA_TENTAR, { confirmo_conferi_no_bling: true }]])
    assert.deepEqual(t.avisos(), [{ titulo: 'Atualizando o estoque no Bling…', linhas: ['Pedido 306120 · pode levar alguns segundos, não repita'] }])
    assert.deepEqual([t.botaoJaEntrou().disabled, t.botaoTentar().disabled], [true, true], 'no ar: os dois botões desligados')
    assert.ok(t.botaoTentar().querySelector('[data-icone="Loader2"]'), 'o Tentar de novo girando')
    resp.soltar(entrou({ bling_stock_result: { ok: true, action: 'entry_existing', sku: 'f105.ci', bling_product_id: 9, message: 'SKU f105.ci · +1 unidade(s)' } }))
    await tick()
    assert.deepEqual(t.avisos(), [{ titulo: 'Bling · estoque atualizado', linhas: ['SKU f105.ci · +1 unidade(s)'] }], 'o "Atualizando…" sai; fica o resultado do Bling')
    confereEntrou(t, 'f105.ci')
    assert.equal(posts().length, 1, 'um POST só')
    t.fim()
  }

  // 4 ─ "Já entrou" com o prompt cancelado (ou em branco): a pergunta cita a entrada "Manutenção
  //     finalizada · pedido 306120" e sugere o SKU da entrada; nada é enviado
  {
    const t = await montar([linha()])
    respostaPrompt = null
    await t.clicar(t.botaoJaEntrou())
    assert.deepEqual(perguntas, [{ tipo: 'prompt', texto: PERGUNTA_JA_ENTROU, sugerido: 'f105.ci' }])
    respostaPrompt = '   '
    await t.clicar(t.botaoJaEntrou())
    assert.equal(perguntas.length, 2)
    assert.ok(perguntas.every((p) => !p.texto.includes('Devolução pedido')))
    assert.deepEqual(posts(), [], 'cancelado ou em branco: nenhum POST')
    assert.deepEqual(t.avisos(), [])
    assert.equal(pendente(t.celula()), 'sem_confirmacao')
    t.fim()
  }

  // 5 ─ "Já entrou" com o SKU visto no extrato: POST na rota ja-entrou com `{ sku }` (sem espaços);
  //     nada é lançado no Bling (só registra, apps/api/app/routers/devolutions.py:3401-3412). A tela:
  //     o aviso verde "Entrada registrada" e a célula com o SKU
  {
    const t = await montar([linha()])
    rotas.push({ metodo: 'POST', url: ROTA_JA_ENTROU, resposta: () => entrou() })
    respostaPrompt = '  f105.ci  '
    await t.clicar(t.botaoJaEntrou())
    assert.deepEqual(perguntas.map((p) => p.tipo), ['prompt'], 'sem confirm: só a pergunta do SKU')
    assert.deepEqual(posts(), [[ROTA_JA_ENTROU, { sku: 'f105.ci' }]])
    assert.deepEqual(t.avisos(), [{ titulo: 'Entrada registrada', linhas: ['f105.ci · pedido 306120'] }])
    confereEntrou(t, 'f105.ci')
    t.fim()
  }

  // 6 ─ "Já entrou" num SKU diferente do que o DaVinci mandou: o servidor devolve 409
  //     `estoque_sku_diferente` (a mensagem de apps/api/app/routers/devolutions.py:3461-3475) e a tela
  //     pergunta com ela. Cancelar (confirm=false) não envia mais nada; confirmar reenvia com
  //     `confirmo_outro_sku: true` e registra no SKU informado
  {
    const diferente = 'A entrada que o DaVinci mandou foi em f105.ci. Confirma que ela está em f105.sa?'
    const confirmacao = `${diferente}\n\nSó confirme se a entrada foi lançada à mão nesse SKU.`
    const t = await montar([linha()])
    rotas.push({ metodo: 'POST', url: ROTA_JA_ENTROU, resposta: ({ body }) => (body.confirmo_outro_sku ? entrou({ estoque_mov_sku: 'f105.sa' }) : { __status: 409, __erro: { code: 'estoque_sku_diferente', message: diferente } }) })
    respostaPrompt = 'f105.sa'
    respostasConfirm = [false]
    await t.clicar(t.botaoJaEntrou())
    assert.deepEqual(perguntas.map((p) => [p.tipo, p.texto]), [['prompt', PERGUNTA_JA_ENTROU], ['confirm', confirmacao]])
    assert.deepEqual(posts(), [[ROTA_JA_ENTROU, { sku: 'f105.sa' }]], 'confirm=false: só o primeiro POST')
    assert.deepEqual(t.avisos(), [], 'sem aviso de erro')
    assert.equal(pendente(t.celula()), 'sem_confirmacao', 'a linha segue pendente')
    // de novo, agora confirmando
    respostasConfirm = [true]
    await t.clicar(t.botaoJaEntrou())
    assert.deepEqual(posts(), [
      [ROTA_JA_ENTROU, { sku: 'f105.sa' }],
      [ROTA_JA_ENTROU, { sku: 'f105.sa' }],
      [ROTA_JA_ENTROU, { sku: 'f105.sa', confirmo_outro_sku: true }],
    ])
    assert.deepEqual(t.avisos(), [{ titulo: 'Entrada registrada', linhas: ['f105.sa · pedido 306120'] }])
    confereEntrou(t, 'f105.sa')
    t.fim()
  }

  console.log('ok — devolucoes-antigo M-695 (6 casos)')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
