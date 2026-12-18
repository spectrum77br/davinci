// node tests/devolucao-lancar.cjs
// Bloco de LANÇAMENTO da janela do painel de Devoluções (16/11/2026, Vinicius:
// "precisamos colocar o lançar tudo já nesse painel"). O bloco carrega as
// regras da tela antiga (pages/devolucoes-antigo.vue): travas de link e de
// vídeo, estoque no Bling pelos modais, manutenção, fotos. A lixeira por peça
// saiu da janela na M-566 (06/12/2026): remover o lançamento é pela lixeira da
// lista do painel (pages/devolucoes.vue, tests/devolucoes-selecao-m566.cjs).
//
// Monta o components/DevolucaoLancar.vue DE VERDADE no jsdom, com API falsa e
// modais dublês, e confere os corpos de POST/PATCH e as travas.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const base = path.join(__dirname, '..')
const req = (n) => require(require.resolve(n, { paths: [base] }))
const { JSDOM } = req('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FormData', 'File']) globalThis[n] = n === 'window' ? window : window[n]
const ts = req('typescript')
const Vue = req('vue')
const { parse, compileScript } = req('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

const file = path.join(base, 'components/DevolucaoLancar.vue')
const { descriptor, errors } = parse(fs.readFileSync(file, 'utf8'), { filename: file })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'lancar', inlineTemplate: true })
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// M-770: o cadastro de plataformas de mentira (a base M-756 lê /api/plataformas): as 11 de hoje.
const PLATAFORMAS_CADASTRO = Vue.ref([
  ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'],
  ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site'],
].map(([codigo, nome], i) => ({ codigo, nome, ordem: i + 1, simbolo: '' })))
const codigoDaPlataformaFalso = (v) => { const k = String(v ?? '').toLowerCase().replace(/\s+/g, ''); return k === 'mercadolivre' ? 'ml' : k }
const PLATAFORMAS_FALSO = {
  codigoDaPlataforma: codigoDaPlataformaFalso,
  usePlataformas: () => {
    const achar = (c) => PLATAFORMAS_CADASTRO.value.find((p) => p.codigo === codigoDaPlataformaFalso(c))
    return {
      lista: () => PLATAFORMAS_CADASTRO.value,
      nome: (c, padrao) => achar(c)?.nome ?? (padrao ?? String(c ?? '')),
      ordem: (c) => achar(c)?.ordem ?? 9999,
      simbolo: (c) => achar(c)?.simbolo ?? '',
      carregado: Vue.ref(true),
      carregar: async () => {},
    }
  },
}
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === '~/composables/usePlataformas') return PLATAFORMAS_FALSO
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/lib/linkMega') {
    const m = { exports: {} }
    new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.join(base, 'lib/linkMega.ts'), 'utf8')))(require, m, m.exports)
    return m.exports
  }
  throw new Error(`import inesperado: ${nome}`)
}
const mod = { exports: {} }
new Function('require', 'module', 'exports', transpile(script.content.replace(/import\.meta\.server/g, 'false')))(requerer, mod, mod.exports)
const Componente = mod.exports.default

const tick = async () => { for (let i = 0; i < 8; i++) { await Promise.resolve(); await Vue.nextTick(); await new Promise((r) => setTimeout(r, 0)) } }

// ── ambiente falso ──────────────────────────────────────────────────────────
let email = 'alguem@tuta.com'
let avisos = []
let fechados = []
let seqAviso = 0
let chamadas = []
let rotas = []
let perguntas = []
let respostaConfirm = true
let respostaPrompt = null
let modalResposta = {}
Object.assign(globalThis, {
  ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
  onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount,
  useAuthStore: () => ({ get user() { return { email } } }),
  useToasts: () => ({
    push: (t, ttl) => { const id = ++seqAviso; avisos.push({ id, ...t, ttl }); return id },
    dismiss: (id) => { fechados.push(id) },
  }),
  useApi: () => ({
    api: async (url, opts = {}) => {
      const metodo = opts.method || 'GET'
      const body = opts.body instanceof window.FormData ? { __arquivo: opts.body.get('file').name } : (opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body)))
      chamadas.push({ url, metodo, body })
      const r = rotas.find((x) => x.metodo === metodo && (typeof x.url === 'string' ? x.url === url : x.url.test(url)))
      if (!r) throw new Error(`rota inesperada: ${metodo} ${url}`)
      const out = typeof r.resposta === 'function' ? r.resposta({ url, body }) : r.resposta
      if (out && out.__erro) { const e = new Error('falhou'); e.data = { detail: out.__erro }; if (out.__status) e.status = out.__status; throw e }
      return JSON.parse(JSON.stringify(out))
    },
  }),
  confirm: (t) => { perguntas.push(t); return respostaConfirm },
})
window.prompt = (t, sugerido) => { perguntas.push(t); return respostaPrompt === '__sugerido' ? sugerido : respostaPrompt }

// Modal dublê: aberto, responde sozinho (confirm com a resposta programada, ou cancel).
// M-597: a recusa do servidor (422 dos campos do produto novo) volta para a janela de estoque,
// que continua aberta; o dublê responde com `modalResposta['<nome>:depois']` (ou cancela).
const modalDuble = (nome) => Vue.defineComponent({
  name: nome,
  props: ['open', 'sku', 'soldSku', 'condicao', 'fullDestino', 'custo', 'soNovo', 'enviando', 'recusa', 'produtos'],
  emits: ['confirm', 'cancel'],
  setup(p, { emit }) {
    janelas[nome] = p
    Vue.watch(() => p.open, (v) => {
      if (!v) return
      const r = modalResposta[nome]
      modalResposta.abertos = [...(modalResposta.abertos || []), { nome, sku: p.sku ?? p.soldSku, condicao: p.condicao, custo: p.custo, soNovo: p.soNovo, produtos: p.produtos }]
      queueMicrotask(() => (r === undefined || r === null ? emit('cancel') : emit('confirm', r)))
    })
    Vue.watch(() => p.recusa, (rec) => {
      if (!rec) return
      modalResposta.recusas = [...(modalResposta.recusas || []), { nome, open: p.open, enviando: p.enviando, ...rec }]
      const r = modalResposta[`${nome}:depois`]
      queueMicrotask(() => (r === undefined || r === null ? emit('cancel') : emit('confirm', r)))
    })
    return () => null
  },
})
// As props vivas de cada dublê (a janela está aberta? esperando o servidor?).
const janelas = {}

// Relógio falso do componente (o de 60 s da conferência): o teste dispara na mão.
let relogios = []
window.setTimeout = (fn, ms) => { relogios.push({ fn, ms, vivo: true }); return relogios.length }
window.clearTimeout = (id) => { if (relogios[id - 1]) relogios[id - 1].vivo = false }

const linha = (over = {}) => ({
  id: 'L1', data: '2026-11-08T12:00:00Z', pedido_bling: '306120', pedido_marketplace: 'MKT1', conta: 'vortan', cliente: 'Marcos',
  situacao_bling_id: 1, situacao_bling_nome: 'Aguardando Devolução', sku: 'f105.ci', produtos: 'Fossibot F105', custo_produto: 612,
  condicao_produto: null, link_abertura: null, reembolso: false, motivo_devolucao: null, link_envio: null, custo_manutencao: null,
  tecnico: null, devolver_estoque: false, manutencao: false, observacao: null, troca_condicao: null,
  estoque_suffix: null, quantidade: 1, estoque_destino_sku: null, estoque_nova_tag: null, manutencao_destino: null, tag: 'ci',
  data_devolvido_estoque: null, prazo: null, prazo_contestacao: null, estoque_mov_sku: null, estoque_mov_bling_id: null,
  estoque_mov_action: null, estoque_mov_qty: null, estoque_mov_revertido_at: null, estoque_status: null, estoque_erro: null,
  created_at: '2026-11-16T10:00:00Z', updated_at: '2026-11-16T10:00:00Z', anexos: [], ...over,
})
const peca = (over = {}) => ({
  data: '2026-11-08T12:00:00Z', pedido_bling: '306120', pedido_marketplace: 'MKT1', conta: 'vortan', sku: 'b056.24', produtos: 'Mala 24',
  quantidade: 1, custo_produto: 100, nome_destinatario: 'Marcos', cep_destino: '60000000', ja_devolvido: false, ...over,
})

async function montar({ pecas = [], linhas = [], props = {} } = {}) {
  avisos = []; fechados = []; chamadas = []; perguntas = []; modalResposta = {}; respostaConfirm = true; respostaPrompt = null
  rotas = [
    { metodo: 'GET', url: /^\/api\/devolutions\/order-lookup\?pedido=/, resposta: () => pecas },
    { metodo: 'GET', url: /^\/api\/devolutions\?search=/, resposta: () => ({ items: linhas }) },
  ]
  const mudou = []
  const el = window.document.createElement('div')
  window.document.body.appendChild(el)
  const estado = Vue.reactive({ pedido: '306120', fila: 'acompanhamento', videoLink: null, canEdit: true, isAdmin: true, ...props })
  const alvo = Vue.ref(null)
  const app = Vue.createApp({ render: () => Vue.h(Componente, { ...estado, ref: alvo, onMudou: () => mudou.push(1) }) })
  for (const n of ['DevolucaoManutencaoModal', 'DevolucaoEstoqueModal']) app.component(n, modalDuble(n))
  const erros = []
  app.config.errorHandler = (e) => { erros.push(e) }
  app.config.warnHandler = (m) => { erros.push(new Error(`aviso do Vue: ${m}`)) }
  app.mount(el)
  await tick()
  const cartoes = () => [...el.querySelectorAll('[data-lancamento]')]
  const campo = (cartao, rotulo) => {
    const span = [...cartao.querySelectorAll('span')].find((s) => s.textContent.trim() === rotulo)
    assert.ok(span, `campo ${rotulo}`)
    return span.parentElement.querySelector('select, input, textarea')
  }
  const escolher = async (sel, valor) => { sel.value = valor; sel.dispatchEvent(new window.Event('change', { bubbles: true })); await tick() }
  const digitar = async (inp, valor) => { inp.value = valor; inp.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }
  const botao = (raiz, texto) => [...raiz.querySelectorAll('button')].find((b) => b.textContent.trim().startsWith(texto))
  const clicar = async (b) => { assert.ok(b, 'botão existe'); assert.equal(b.disabled, false, 'botão habilitado'); b.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
  const fim = () => { app.unmount(); el.remove(); assert.deepEqual(erros.map(String), [], 'sem erro/aviso do Vue') }
  // Links e fotos moram em Provas (na janela): chegam ao bloco como props.
  const provas = async (campos) => { Object.assign(estado, campos); await tick() }
  return { el, estado, mudou, cartoes, campo, escolher, digitar, botao, clicar, fim, alvo, provas }
}
const corpo = (metodo, re) => chamadas.filter((c) => c.metodo === metodo && re.test(c.url)).map((c) => c.body)
const titulos = () => avisos.map((a) => a.title)

;(async () => {
  // 1 ─ carga: só o pedido da janela; ja_devolvido fora; lançado antes do rascunho; vídeo no Link envio
  {
    const t = await montar({
      pecas: [peca({ ja_devolvido: true }), peca(), peca({ sku: 'a006+a015', custo_produto: 30, produtos: 'Kit' }), peca({ pedido_bling: '999999', sku: 'x1' })],
      linhas: [linha(), linha({ id: 'OUTRO', pedido_bling: '3061200' })],
      props: { videoLink: 'https://drive.google.com/file/d/abc' },
    })
    const cs = t.cartoes()
    assert.deepEqual(cs.map((c) => c.getAttribute('data-lancamento')), ['L1', 'rascunho', 'rascunho', 'rascunho'])
    assert.match(cs[0].textContent, /lançada 16\/11/)
    assert.match(cs[1].textContent, /falta lançar/)
    assert.match(cs[2].textContent, /a006/); assert.match(cs[3].textContent, /a015/)
    assert.equal(t.campo(cs[2], 'Custo do produto').value, '15', 'kit a+b: custo dividido')
    // os links e as fotos não ficam mais nos cartões (moram em Provas, na janela)
    assert.equal(/Link envio|Link abertura|escolher fotos|anexar foto/.test(t.el.textContent), false)
    assert.equal(t.el.querySelector('input[type=file]'), null)
    assert.ok(t.botao(t.el, 'lançar todas as peças'), '2+ rascunhos: botão do topo')
    // seletor de condição: Novo, Usado, Perdimento(=Sucata) + outros casos; sem Manutenção e,
    // desde a M-1040 (17/12/2026), sem Trocado
    const ops = [...t.campo(cs[1], 'Condição').querySelectorAll('option')].filter((o) => !o.disabled).map((o) => `${o.value}|${o.textContent.trim()}`)
    assert.deepEqual(ops, ['|—', 'Novo|Novo', 'Usado|Usado', 'Sucata|Perdimento', 'Extraviado|Extraviado', 'Não devolvido|Não devolvido'])
    assert.equal(t.campo(cs[1], 'Condição').querySelector('optgroup').label, 'outros casos')
    assert.deepEqual([...t.campo(cs[1], 'Motivo').querySelectorAll('option')].length, 8)
    assert.equal(t.botao(cs[0], 'salvar'), undefined, 'sem mudança: sem salvar')
    t.fim()
  }

  // 2 ─ rascunho: travas (as da tela antiga) e Perdimento grava Sucata
  {
    const t = await montar({ pecas: [peca()] })
    const [c] = t.cartoes()
    await t.escolher(t.campo(c, 'Condição'), 'Sucata')
    await t.clicar(t.botao(c, 'lançar'))
    assert.equal(corpo('POST', /devolutions$/).length, 0)
    assert.match(c.textContent, /Vídeo da abertura obrigatório para Extraviado \/ Perdimento \/ Manutenção: cole o link em Provas/)
    assert.deepEqual(titulos(), ['Peça não lançada'])
    // mala + Golpe sem link de envio
    await t.provas({ linkAbertura: 'https://x.y/abertura' })
    await t.escolher(t.campo(c, 'Motivo'), 'Golpe')
    await t.clicar(t.botao(c, 'lançar'))
    assert.match(c.textContent, /Vídeo do envio obrigatório \(mala\/eletro com motivo que abre chamado\): cole o link em Provas/)
    await t.provas({ linkEnvio: 'nao ha' })
    await t.clicar(t.botao(c, 'lançar'))
    assert.match(c.textContent, /Link de envio precisa ser um endereço http\(s\)/)
    await t.provas({ linkEnvio: 'https://drive.google.com/x' })
    await t.clicar(t.botao(c, 'lançar'))
    assert.match(c.textContent, /Link envio: Cole o link do vídeo na MEGA/)
    assert.equal(corpo('POST', /devolutions$/).length, 0)
    await t.provas({ linkEnvio: 'https://mega.nz/file/AbCdEfGh#0123456789abcdefghijklmnopqrstuvwxyzABCDEFG' })
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: ({ body }) => linha({ id: 'N1', ...body, reembolso: true }) })
    await t.clicar(t.botao(c, 'lançar'))
    const [b] = corpo('POST', /devolutions$/)
    assert.equal(b.condicao_produto, 'Sucata'); assert.equal(b.reembolso, true, 'Sucata liga reembolso'); assert.equal(b.devolver_estoque, false)
    assert.equal(b.motivo_devolucao, 'Golpe'); assert.equal(b.custo_produto, 100); assert.equal(b.quantidade, 1)
    assert.equal(b.link_abertura, 'https://x.y/abertura', 'o link colado em Provas vai no lançamento')
    assert.equal(b.link_envio, 'https://mega.nz/file/AbCdEfGh#0123456789abcdefghijklmnopqrstuvwxyzABCDEFG')
    assert.equal(b.pedido_bling, '306120'); assert.equal(b.sku, 'b056.24'); assert.equal(b.conta, 'vortan'); assert.equal(b.estoque_destino_sku, null)
    assert.deepEqual(modalResposta.abertos, undefined, 'Sucata não abre modal')
    assert.equal(t.mudou.length, 1)
    assert.deepEqual(t.cartoes().map((x) => x.getAttribute('data-lancamento')), ['N1'])
    assert.ok(titulos().includes('Devoluções adicionadas'))
    t.fim()
  }

  // 3 ─ rascunho Novo (não mala): modal de destino → POST com extras e devolver_estoque; fotos sobem depois; modal cancelado mantém
  {
    const t = await montar({ pecas: [peca({ sku: 'f105.ci', custo_produto: 612 })] })
    let [c] = t.cartoes()
    await t.escolher(t.campo(c, 'Condição'), 'Novo')
    // foto escolhida em Provas antes de existir lançamento: chega como prop e sobe com o 1º
    let fotosEnviadas = 0
    await t.provas({ fotos: [new window.File(['x'], 'foto1.jpg', { type: 'image/jpeg' })], onFotosEnviadas: () => { fotosEnviadas += 1 } })
    assert.equal(await t.alvo.value.anexarFotos([new window.File(['y'], 'outra.jpg', { type: 'image/jpeg' })]), false, 'sem lançamento: o pai segura as fotos')
    await t.clicar(t.botao(c, 'lançar')) // modal cancela (sem resposta programada)
    assert.equal(corpo('POST', /devolutions$/).length, 0, 'cancelado: nada criado')
    assert.deepEqual(t.cartoes().map((x) => x.getAttribute('data-lancamento')), ['rascunho'])
    assert.equal(modalResposta.abertos[0].nome, 'DevolucaoEstoqueModal'); assert.equal(modalResposta.abertos[0].sku, 'f105.ci'); assert.equal(modalResposta.abertos[0].condicao, 'Novo')
    modalResposta.DevolucaoEstoqueModal = { destino_sku: 'f105.sa' }
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: ({ body }) => linha({ id: 'N2', ...body, estoque_status: 'ok', estoque_mov_sku: 'f105.sa', estoque_mov_qty: 1, data_devolvido_estoque: '2026-11-16T11:00:00Z', bling_stock_result: { ok: true, action: 'stock_added', sku: 'f105.sa', bling_product_id: 9, message: '+1 em f105.sa' } }) })
    rotas.push({ metodo: 'POST', url: '/api/devolutions/N2/anexos', resposta: () => linha({ id: 'N2', condicao_produto: 'Novo', devolver_estoque: true, estoque_status: 'ok', estoque_mov_sku: 'f105.sa', chamado_ml_status: 'enviada', chamado_plataforma: 'shopee', chamado_enviada_at: '2026-11-10T10:00:00Z', anexos: [{ id: 'A1', filename: 'foto1.jpg', content_type: 'image/jpeg', size_bytes: 1, ml_file_name: null, created_at: '2026-11-16T11:00:01Z' }] }) })
    c = t.cartoes()[0]
    await t.clicar(t.botao(c, 'lançar'))
    const [b] = corpo('POST', /devolutions$/)
    assert.equal(b.condicao_produto, 'Novo'); assert.equal(b.devolver_estoque, true); assert.equal(b.estoque_destino_sku, 'f105.sa'); assert.equal(b.reembolso, false)
    assert.equal(b.estoque_nova_tag, null); assert.equal(b.estoque_suffix, null); assert.equal('troca_sku' in b, false)
    assert.deepEqual(corpo('POST', /anexos$/), [{ __arquivo: 'foto1.jpg' }])
    assert.ok(titulos().includes('Bling · estoque atualizado'))
    assert.ok(titulos().some((x) => /fotos não foram pra contestação/.test(x)), 'aviso das fotos depois da contestação')
    c = t.cartoes()[0]
    assert.equal(c.getAttribute('data-lancamento'), 'N2')
    assert.match(c.textContent, /estoque ok/); assert.match(c.textContent, /f105\.sa/)
    assert.equal(fotosEnviadas, 1, 'avisa o pai pra esvaziar a fila de Provas')
    t.fim()
  }

  // 4 ─ mala Novo: sem modal, destino = o próprio SKU; "lançar todas" valida tudo antes
  {
    const t = await montar({ pecas: [peca(), peca({ sku: 'b057.28' })] })
    const cs = t.cartoes()
    await t.escolher(t.campo(cs[0], 'Condição'), 'Novo')
    await t.escolher(t.campo(cs[1], 'Condição'), 'Extraviado')
    await t.clicar(t.botao(t.el, 'lançar todas as peças'))
    assert.equal(corpo('POST', /devolutions$/).length, 0, 'uma inválida barra todas (como antes)')
    assert.match(t.cartoes()[1].textContent, /Vídeo da abertura obrigatório/)
    await t.provas({ linkAbertura: 'https://x.y/z' })
    let n = 0
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: ({ body }) => linha({ id: `M${++n}`, ...body, created_at: `2026-11-16T10:0${n}:00Z` }) })
    await t.clicar(t.botao(t.el, 'lançar todas as peças'))
    const bs = corpo('POST', /devolutions$/)
    assert.equal(bs.length, 2)
    assert.equal(bs[0].estoque_destino_sku, 'b056.24'); assert.equal(bs[0].devolver_estoque, true)
    assert.equal(bs[1].condicao_produto, 'Extraviado'); assert.equal(bs[1].reembolso, true); assert.equal(bs[1].devolver_estoque, false)
    assert.equal(modalResposta.abertos, undefined)
    assert.equal(t.mudou.length, 1, 'um aviso ao pai no fim do lote')
    assert.deepEqual(t.cartoes().map((x) => x.getAttribute('data-lancamento')), ['M1', 'M2'])
    t.fim()
  }

  // 5 ─ lançado: salvar explícito, corpo do PATCH, legado do link_envio
  {
    const t = await montar({ linhas: [linha({ link_envio: 'nao ha', condicao_produto: 'Não devolvido', observacao: 'obs' })] })
    let [c] = t.cartoes()
    // a observação não está mais no cartão (mora no bloco Chamado da janela)
    assert.equal([...c.querySelectorAll('span')].some((x) => x.textContent.trim() === 'Observação'), false)
    await t.digitar(t.campo(c, 'Custo manutenção'), '45')
    assert.ok(t.botao(c, 'salvar')); assert.ok(t.botao(c, 'desfazer')); assert.match(c.textContent, /não salvo/)
    assert.equal(chamadas.filter((x) => x.metodo === 'PATCH').length, 0, 'nada salva sozinho')
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: ({ body }) => { const { link_envio, ...r } = body; return linha({ link_envio: 'nao ha', ...r }) } })
    await t.clicar(t.botao(c, 'salvar'))
    let [b] = corpo('PATCH', /L1$/)
    assert.equal('link_envio' in b, false, 'texto legado não tocado não vai no corpo')
    assert.deepEqual(Object.keys(b).sort(), ['condicao_produto', 'custo_manutencao', 'custo_produto', 'devolver_estoque', 'estoque_destino_sku', 'estoque_nova_tag', 'estoque_suffix', 'link_abertura', 'manutencao_destino', 'motivo_devolucao', 'observacao', 'quantidade', 'reembolso', 'tecnico', 'troca_condicao'])
    assert.equal(b.observacao, 'obs', 'a observação salva vai como estava'); assert.equal(b.custo_manutencao, 45); assert.equal(b.condicao_produto, 'Não devolvido'); assert.equal(b.custo_produto, 612); assert.equal(b.quantidade, 1)
    assert.equal(t.mudou.length, 1)
    c = t.cartoes()[0]
    assert.equal(t.botao(c, 'salvar'), undefined, 'salvo: botão some')
    // link novo colado em Provas: texto que não é endereço é recusado, sem ir ao servidor
    assert.match(await t.alvo.value.gravarLink('link_envio', 'nao ha mesmo'), /Link de envio precisa ser um endereço http\(s\)/)
    assert.match(await t.alvo.value.gravarLink('link_envio', 'https://drive.google.com/x'), /Vídeo do envio: Cole o link do vídeo na MEGA/)
    assert.equal(corpo('PATCH', /L1$/).length, 1)
    assert.equal(t.botao(t.cartoes()[0], 'salvar'), undefined)
    // custo com vírgula
    await t.digitar(t.campo(t.cartoes()[0], 'Custo do produto'), '1.234,56')
    await t.clicar(t.botao(t.cartoes()[0], 'salvar'))
    assert.equal(corpo('PATCH', /L1$/)[1].custo_produto, 1234.56)
    await t.digitar(t.campo(t.cartoes()[0], 'Custo do produto'), 'abc')
    await t.clicar(t.botao(t.cartoes()[0], 'salvar'))
    assert.equal(corpo('PATCH', /L1$/).length, 2, 'número inválido não salva')
    t.fim()
  }

  // 6 ─ lançado: mudar condição → modais + devolver_estoque + aviso do Bling; cancelar não salva
  {
    const t = await montar({ linhas: [linha()] })
    let [c] = t.cartoes()
    await t.escolher(t.campo(c, 'Condição'), 'Usado')
    await t.clicar(t.botao(c, 'salvar')) // cancela o modal
    assert.equal(chamadas.filter((x) => x.metodo === 'PATCH').length, 0)
    assert.equal(t.campo(t.cartoes()[0], 'Condição').value, 'Usado', 'cancelado: o cartão fica como a pessoa deixou')
    modalResposta.DevolucaoEstoqueModal = { nova_tag: '-' }
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: ({ body }) => linha({ ...body, estoque_status: 'falhou', estoque_erro: 'Bling 429', estoque_conferir_action: 'auto_retry', estoque_auto_tentativas: 1, bling_stock_result: { ok: false, action: 'error', sku: null, bling_product_id: null, message: 'Bling recusou' } }) })
    await t.clicar(t.botao(t.cartoes()[0], 'salvar'))
    const [b] = corpo('PATCH', /L1$/)
    assert.equal(b.condicao_produto, 'Usado'); assert.equal(b.devolver_estoque, true); assert.equal(b.estoque_nova_tag, '-'); assert.equal(b.estoque_destino_sku, null); assert.equal(b.reembolso, false)
    const info = avisos.find((a) => a.title === 'Atualizando o estoque no Bling…')
    assert.ok(info && info.ttl === 0 && fechados.includes(info.id), 'aviso fixo aberto e fechado na resposta')
    assert.ok(titulos().includes('Bling ocupado · o DaVinci tenta de novo sozinho'))
    c = t.cartoes()[0]
    assert.match(c.textContent, /tentando sozinho/); assert.match(c.textContent, /Estoque NÃO entrou/); assert.match(c.textContent, /tentando de novo sozinho \(1 de 5\)/)
    assert.ok(t.botao(c, 'Tentar de novo'))
    // Tentar de novo: pergunta + corpo
    rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/estoque/tentar-de-novo', resposta: () => linha({ condicao_produto: 'Usado', devolver_estoque: true, estoque_nova_tag: '-', estoque_status: 'ok', estoque_mov_sku: 'z0340', estoque_mov_qty: 1 }) })
    await t.clicar(t.botao(c, 'Tentar de novo'))
    assert.equal(perguntas.at(-1), 'Lançar de novo a entrada de 1 un. (produto z novo) no Bling?')
    assert.deepEqual(corpo('POST', /tentar-de-novo$/), [{ confirmo_conferi_no_bling: false }])
    assert.ok(titulos().includes('Entrada registrada'))
    assert.match(t.cartoes()[0].textContent, /z0340/)
    const amb = avisos.find((a) => a.title === 'Bling ocupado · o DaVinci tenta de novo sozinho')
    t.fim()
    assert.ok(fechados.includes(amb.id), 'aviso âmbar fechado ao desmontar')
  }

  // 7 ─ manutenção: pergunta Sim/Não, sair exige custo, reembolso, estoque travado, voltou do técnico só pra quem pode
  {
    email = 'alguem@tuta.com'
    const t = await montar({ linhas: [linha({ condicao_produto: 'Manutenção', link_abertura: 'https://x.y/a', reembolso: true, prazo: '2026-12-16T10:00:00Z', tecnico: 'Shark' })] })
    let [c] = t.cartoes()
    assert.equal(t.campo(c, 'Vai pra manutenção?').value, 'sim')
    assert.equal(t.campo(c, 'Condição').disabled, false, 'dá pra clicar em "com o técnico" e trocar (17/11)')
    assert.match(t.campo(c, 'Condição').selectedOptions[0].textContent, /com o técnico/)
    assert.match(c.textContent, /16\/12\/26/)
    assert.equal(t.botao(c, 'voltou do técnico'), undefined, 'e-mail fora da lista não vê')
    await t.escolher(t.campo(c, 'Vai pra manutenção?'), 'nao')
    await t.escolher(t.campo(c, 'Condição'), 'Sucata')
    await t.clicar(t.botao(c, 'salvar'))
    assert.equal(chamadas.filter((x) => x.metodo === 'PATCH').length, 0)
    assert.ok(titulos().includes('Custo de manutenção obrigatório'))
    await t.digitar(t.campo(c, 'Custo manutenção'), '80,5')
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: ({ body }) => linha({ ...body, manutencao: true }) })
    await t.clicar(t.botao(c, 'salvar'))
    const [b] = corpo('PATCH', /L1$/)
    assert.equal(b.condicao_produto, 'Sucata'); assert.equal(b.custo_manutencao, 80.5); assert.equal(b.reembolso, true); assert.equal(b.tecnico, 'Shark')
    assert.equal(modalResposta.abertos, undefined, 'Sucata não abre modal')
    t.fim()

    // quem pode: voltou do técnico → modal Manutenção (Usado) → modal destino → PATCH
    email = 'Sthevem7@tuta.com'
    const u = await montar({ linhas: [linha({ condicao_produto: 'Manutenção', link_abertura: 'https://x.y/a', reembolso: true })] })
    c = u.cartoes()[0]
    modalResposta.DevolucaoManutencaoModal = { tipo: 'Usado' }
    modalResposta.DevolucaoEstoqueModal = { destino_sku: 'dg020.us' }
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: ({ body }) => linha({ ...body, manutencao: true, estoque_status: 'conferindo', data_devolvido_estoque: '2026-11-16T12:00:00Z', bling_stock_result: { ok: false, action: 'unconfirmed', sku: null, bling_product_id: null, message: 'pode ter entrado' } }) })
    await u.clicar(u.botao(c, 'voltou do técnico'))
    const [p] = corpo('PATCH', /L1$/)
    assert.equal(p.condicao_produto, 'Manutenção'); assert.equal(p.devolver_estoque, true); assert.equal(p.manutencao_destino, 'Usado'); assert.equal(p.estoque_destino_sku, 'dg020.us')
    assert.deepEqual(modalResposta.abertos.map((m) => `${m.nome}:${m.condicao || ''}`), ['DevolucaoManutencaoModal:', 'DevolucaoEstoqueModal:Usado'])
    assert.ok(titulos().includes('Bling · conferindo a entrada'))
    c = u.cartoes()[0]
    assert.match(c.textContent, /Conferindo no Bling…/)
    assert.equal(u.botao(c, 'Tentar de novo'), undefined, 'conferindo: sem botões')
    // estoque travado: mudar a condição é barrado e o seletor volta
    await u.escolher(u.campo(c, 'Vai pra manutenção?'), 'nao')
    assert.equal(u.campo(u.cartoes()[0], 'Vai pra manutenção?').value, 'sim')
    assert.ok(titulos().includes('Espere a conferência do estoque'))
    // M-566: a janela não tem mais lixeira (remover é pela lista)
    assert.equal(c.querySelector('button[title^="Remover lançamento"]'), null)
    assert.equal(chamadas.filter((x) => x.metodo === 'DELETE').length, 0)
    u.fim()
    email = 'alguem@tuta.com'
  }

  // 8 ─ sem confirmação: Já entrou (prompt com sugestão) e SKU diferente
  {
    const t = await montar({ linhas: [linha({ condicao_produto: 'Usado', devolver_estoque: true, estoque_status: 'sem_confirmacao', estoque_conferir_sku: 'f105.us', estoque_erro: 'sem resposta' })] })
    const [c] = t.cartoes()
    assert.match(c.textContent, /Entrada não confirmada/)
    respostaPrompt = '__sugerido'
    rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/estoque/ja-entrou', resposta: ({ body }) => (body.confirmo_outro_sku ? linha({ estoque_status: 'ok', estoque_mov_sku: 'f105.us' }) : { __erro: { code: 'estoque_sku_diferente', message: 'A entrada foi em X. Confirma?' } }) })
    await t.clicar(t.botao(c, 'Já entrou'))
    assert.match(perguntas[0], /Em qual SKU você viu a entrada "Devolução pedido 306120"/)
    assert.match(perguntas[1], /Só confirme se a entrada foi lançada à mão nesse SKU\./)
    assert.deepEqual(corpo('POST', /ja-entrou$/), [{ sku: 'f105.us' }, { sku: 'f105.us', confirmo_outro_sku: true }])
    assert.match(t.cartoes()[0].textContent, /estoque ok/)
    assert.equal(t.mudou.length, 1)
    t.fim()
  }

  // 8b ─ M-695 (revisão de 10/12/2026): a linha finalizada pela subaba Manutenção do Pedidos foi
  // ao Bling com outra observação ("Manutenção finalizada · pedido N", o `estoque_obs` do
  // servidor). O "Tentar de novo" e o "Já entrou" mandam procurar ESSE texto no extrato; com o
  // "Devolução pedido N", a pessoa não acharia a entrada e lançaria de novo (2ª entrada).
  {
    const obs = 'Manutenção finalizada · pedido 306120'
    const t = await montar({ linhas: [linha({ condicao_produto: 'Manutenção', manutencao: true, manutencao_destino: 'Novo', devolver_estoque: true, estoque_destino_sku: 'f105.ci', estoque_status: 'sem_confirmacao', estoque_conferir_sku: 'f105.ci', estoque_erro: 'sem resposta', estoque_obs: obs })] })
    const [c] = t.cartoes()
    respostaConfirm = false
    await t.clicar(t.botao(c, 'Tentar de novo'))
    assert.ok(perguntas[0].includes(`procure a entrada "${obs}"`), perguntas[0])
    respostaPrompt = null
    await t.clicar(t.botao(t.cartoes()[0], 'Já entrou'))
    assert.ok(perguntas[1].includes(`Em qual SKU você viu a entrada "${obs}"`), perguntas[1])
    assert.ok(perguntas.every((p) => !p.includes('Devolução pedido')))
    assert.equal(chamadas.filter((x) => x.metodo === 'POST').length, 0, 'nada lançado nem registrado')
    t.fim()
  }

  // 8c ─ M-695 (revisão de 10/12/2026): a linha finalizada pela subaba Manutenção do Pedidos
  // (`manutencao_finalizada_em`) não muda mais a condição, o destino nem a entrada por aqui. O
  // cartão não tem essa trava (o campo só vem na linha): a pessoa troca a condição, passa pela
  // janela do estoque e salva; o servidor recusa o PATCH com 409 `manutencao_finalizada`
  // (apps/api/app/routers/devolutions.py:2998-3006; a mensagem, `_MSG_MANUTENCAO_FINALIZADA`, em
  // :164-168). O cartão mostra a mensagem do servidor e o aviso vermelho "Linha não salva"; a
  // linha NÃO fica como salva: segue "não salvo" com o salvar, a condição como a pessoa deixou,
  // nada é relido e o pai não é avisado.
  {
    const msg = 'Este lançamento foi finalizado na subaba Manutenção do Pedidos: a condição, o destino e a entrada no estoque não mudam mais por aqui. Atualize a tela.'
    const t = await montar({ linhas: [linha({ condicao_produto: 'Manutenção', manutencao: true, manutencao_destino: 'Novo', devolver_estoque: true, link_abertura: 'https://x.y/a', reembolso: true, tecnico: 'Shark', custo_manutencao: 80, estoque_destino_sku: 'f105.ci', estoque_status: 'ok', estoque_mov_sku: 'f105.ci', estoque_mov_qty: 1, data_devolvido_estoque: '2026-12-10T13:00:00Z', manutencao_finalizada_em: '2026-12-10T13:00:00Z', estoque_obs: 'Manutenção finalizada · pedido 306120' })] })
    let [c] = t.cartoes()
    assert.match(t.campo(c, 'Condição').selectedOptions[0].textContent, /voltou do técnico: Novo/)
    await t.escolher(t.campo(c, 'Condição'), 'Usado')
    assert.match(t.cartoes()[0].textContent, /não salvo/)
    modalResposta.DevolucaoEstoqueModal = { destino_sku: 'f105.us' }
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: () => ({ __status: 409, __erro: { code: 'manutencao_finalizada', message: msg } }) })
    await t.clicar(t.botao(t.cartoes()[0], 'salvar'))
    const pats = corpo('PATCH', /L1$/)
    assert.equal(pats.length, 1, 'um PATCH, sem repetir')
    assert.deepEqual([pats[0].condicao_produto, pats[0].devolver_estoque, pats[0].estoque_destino_sku], ['Usado', true, 'f105.us'])
    c = t.cartoes()[0]
    assert.equal(c.getAttribute('data-lancamento'), 'L1')
    assert.ok(c.textContent.includes(msg), 'a mensagem do servidor fica no cartão')
    assert.deepEqual(avisos.filter((a) => a.title === 'Linha não salva').map((a) => [a.kind, a.lines]), [['error', [msg]]])
    assert.ok(!titulos().includes('Lançamento salvo'))
    // a linha não fica como salva
    assert.match(c.textContent, /não salvo/)
    assert.ok(t.botao(c, 'salvar'), 'o salvar continua')
    assert.equal(t.campo(c, 'Condição').value, 'Usado', 'a condição fica como a pessoa deixou (nada foi gravado)')
    assert.equal(t.alvo.value.temMudancaNaoSalva(), true)
    assert.equal(t.mudou.length, 0, 'o pai não é avisado')
    assert.equal(chamadas.filter((x) => x.metodo === 'GET' && x.url === '/api/devolutions/L1').length, 0, 'não relê a linha (só o 409 da conferência relê)')
    assert.equal(janelas.DevolucaoEstoqueModal.open, false, 'a janela do estoque fecha')
    assert.equal(modalResposta.recusas, undefined, 'o 409 não vira recusa da janela')
    const info = avisos.find((a) => a.title === 'Atualizando o estoque no Bling…')
    assert.ok(info && fechados.includes(info.id), 'o aviso de "Atualizando…" fecha com a resposta')
    t.fim()
  }

  // 9 ─ M-566 (06/12/2026): a lixeira por peça SAIU da janela — remover o lançamento é
  // pela lixeira da lista (linha marcada). Nenhum cartão lançado tem o botão, nem com
  // todas as permissões, e nada chama o DELETE da peça.
  {
    const t = await montar({ pecas: [peca({ ja_devolvido: true })], linhas: [linha({ sku: 'b056.24', condicao_produto: 'Sucata', tem_chamado: true, chamado_numero: 'C-1', estoque_mov_sku: 'b056.24.us', estoque_mov_qty: 1 })] })
    const [c] = t.cartoes()
    assert.equal(c.getAttribute('data-lancamento'), 'L1')
    assert.equal(c.querySelector('button[title^="Remover lançamento"]'), null)
    assert.equal(t.el.querySelector('[data-icone="Trash2"]'), null)
    assert.equal(chamadas.filter((x) => x.metodo === 'DELETE').length, 0)
    t.fim()
  }

  // 10 ─ Fraude sem vídeo; valor antigo fora da lista; senha; não-admin; sem editar
  {
    const t = await montar({ pecas: [peca({ sku: 'x100' })], props: { fila: 'fraude', isAdmin: false } })
    const [c] = t.cartoes()
    assert.equal([...c.querySelectorAll('span')].some((s) => s.textContent.trim() === 'Custo do produto'), false, 'custo só admin')
    await t.escolher(t.campo(c, 'Motivo'), 'Golpe')
    await t.clicar(t.botao(c, 'lançar'))
    assert.match(c.textContent, /Vídeo obrigatório: pedido em Fraude/)
    t.estado.videoLink = 'https://drive.google.com/v'; await tick()
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: ({ body }) => linha({ id: 'F1', ...body }) })
    await t.clicar(t.botao(t.cartoes()[0], 'lançar'))
    assert.equal(corpo('POST', /devolutions$/)[0].link_envio, 'https://drive.google.com/v'); assert.equal(corpo('POST', /devolutions$/)[0].custo_produto, 100)
    t.fim()

    const a = await montar({ linhas: [linha({ condicao_produto: 'Entregue', motivo_devolucao: 'Tamanho', senha_status: 'falhou', senha_erro: 'loja deslogada', chamado_plataforma: 'tiktok', tem_chamado: true, chamado_numero: 'C-9', chamado_ml_status: 'pendente', chamado_ml_erro: 'devolucao_sem_foto' })] })
    const [d] = a.cartoes()
    assert.equal(a.campo(d, 'Condição').value, 'Entregue'); assert.equal(a.campo(d, 'Motivo').value, 'Tamanho')
    assert.match(d.textContent, /Senha: não saiu — loja deslogada/)
    rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/senha/pedir-de-novo', resposta: () => linha({ senha_status: 'pendente', senha_erro: null }) })
    await a.clicar(a.botao(d, '↻ pedir de novo'))
    assert.equal(perguntas.at(-1), 'Pedir de novo a senha ao comprador do pedido 306120 no chat da TikTok?\n\nResolva antes o que impediu (ex.: conta deslogada no AdsPower).')
    a.fim()
    // Prévia 185 (M-1090): a janela manda o pedido em texto (nome + nº da plataforma); a rota segue pelo pedido.
    const a2 = await montar({
      linhas: [linha({ condicao_produto: 'Entregue', motivo_devolucao: 'Tamanho', senha_status: 'falhou', senha_erro: 'loja deslogada', chamado_plataforma: 'tiktok' })],
      props: { pedidoTexto: 'TikTok 5859' },
    })
    rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/senha/pedir-de-novo', resposta: () => linha({ senha_status: 'pendente', senha_erro: null }) })
    await a2.clicar(a2.botao(a2.cartoes()[0], '↻ pedir de novo'))
    assert.equal(perguntas.at(-1), 'Pedir de novo a senha ao comprador do pedido TikTok 5859 no chat da TikTok?\n\nResolva antes o que impediu (ex.: conta deslogada no AdsPower).')
    assert.ok(chamadas.some((c) => c.metodo === 'POST' && c.url === '/api/devolutions/L1/senha/pedir-de-novo'), 'a rota não muda')
    a2.fim()

    const r = await montar({ pecas: [peca()], linhas: [linha()], props: { canEdit: false } })
    assert.deepEqual([...r.el.querySelectorAll('button:not([data-mostrar])')].map((b) => b.title.slice(0, 18)), [], 'sem editar: nenhum botão — fora o mostrar/esconder, que é só de ver (a lixeira saiu na M-566)')
    assert.ok([...r.el.querySelectorAll('select, input, textarea')].every((x) => x.disabled))
    r.fim()

    const v = await montar({})
    assert.match(v.el.textContent, /nada pra lançar neste pedido/)
    v.fim()
  }

  // 11 ─ conferência a cada 60 s; erro estoque_conferindo no PATCH relê; recarregar() preserva edição
  {
    relogios = []
    const t = await montar({ linhas: [linha({ condicao_produto: 'Novo', devolver_estoque: true, estoque_status: 'conferindo', data_devolvido_estoque: '2026-11-16T12:00:00Z' }), linha({ id: 'L2', sku: 'f106', created_at: '2026-11-16T10:05:00Z' })] })
    const vivos = () => relogios.filter((r) => r.vivo)
    assert.equal(vivos().length, 1); assert.equal(vivos()[0].ms, 60000)
    // edição não salva no L2 + recarregar(): a edição fica
    await t.digitar(t.campo(t.cartoes()[1], 'Custo manutenção'), '77')
    rotas[1].resposta = () => ({ items: [linha({ condicao_produto: 'Novo', devolver_estoque: true, estoque_status: 'conferindo' }), linha({ id: 'L2', sku: 'f106', created_at: '2026-11-16T10:05:00Z', produtos: 'Fossibot F106' })] })
    await t.alvo.value.recarregar(); await tick()
    assert.equal(t.campo(t.cartoes()[1], 'Custo manutenção').value, '77', 'recarregar não apaga o que a pessoa digitou')
    assert.match(t.cartoes()[1].textContent, /Fossibot F106/, 'mas traz o que mudou no servidor')
    assert.equal(t.alvo.value.temMudancaNaoSalva(), true)
    assert.equal(t.mudou.length, 0, 'recarregar não avisa o pai (sem laço)')
    // PATCH barrado por conferência: relê e volta ao salvo
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: () => ({ __erro: { code: 'estoque_conferindo', message: 'em conferência' } }) })
    rotas.push({ metodo: 'GET', url: '/api/devolutions/L1', resposta: () => linha({ condicao_produto: 'Novo', devolver_estoque: true, estoque_status: 'conferindo', custo_manutencao: 12 }) })
    await t.digitar(t.campo(t.cartoes()[0], 'Custo manutenção'), '99')
    await t.clicar(t.botao(t.cartoes()[0], 'salvar'))
    assert.equal(t.campo(t.cartoes()[0], 'Custo manutenção').value, '12')
    assert.match(t.cartoes()[0].textContent, /em conferência/)
    // o relógio dispara: entrada confirmada
    rotas = rotas.filter((r) => !(r.metodo === 'GET' && r.url === '/api/devolutions/L1'))
    rotas.push({ metodo: 'GET', url: '/api/devolutions/L1', resposta: () => linha({ condicao_produto: 'Novo', devolver_estoque: true, estoque_status: 'ok', estoque_mov_sku: 'f105.ci', estoque_mov_qty: 1 }) })
    // Prévia 185 (M-1090): com a prop pedidoTexto, o aviso leva o nome e o nº da plataforma.
    Object.assign(t.estado, { pedidoTexto: 'Shopee 2612162AWPSD54' }); await tick()
    const r = vivos()[0]; r.vivo = false; await r.fn(); await tick()
    assert.ok(titulos().includes('Entrada confirmada'), 'sem a palavra Bling')
    assert.ok(!titulos().includes('Bling · entrada confirmada'))
    assert.deepEqual(avisos.find((a) => a.title === 'Entrada confirmada').lines, ['f105.ci · pedido Shopee 2612162AWPSD54'])
    assert.match(t.cartoes()[0].textContent, /estoque ok/)
    assert.equal(t.mudou.length, 1, 'estado do estoque mudou sozinho: avisa o pai')
    assert.equal(vivos().length, 0, 'nada mais a conferir: relógio parado')
    t.fim()
  }

  // 12 ─ linha antiga Trocado (M-1040: a troca acabou; o seletor ainda mostra o valor salvo), Esc
  // cancela só o modal, anexar/remover foto, rascunho "já voltou do técnico"
  {
    const t = await montar({ linhas: [linha({ condicao_produto: 'Trocado', troca_condicao: 'Usado', devolver_estoque: true, estoque_status: 'ok', estoque_mov_sku: 'dg020.us', estoque_mov_qty: 1 })] })
    let [c] = t.cartoes()
    const sel = t.campo(c, 'Condição')
    assert.equal(sel.value, 'Trocado', 'a linha antiga continua Trocado')
    assert.equal(sel.selectedOptions[0].textContent.trim(), 'Trocado')
    assert.deepEqual([...sel.querySelectorAll('option')].filter((o) => !o.disabled).map((o) => o.value), ['', 'Novo', 'Usado', 'Sucata', 'Extraviado', 'Não devolvido', 'Trocado'])
    assert.equal([...sel.querySelector('optgroup').querySelectorAll('option')].some((o) => o.value === 'Trocado'), false, 'Trocado só como valor antigo, fora de "outros casos"')
    assert.equal(t.botao(c, 'salvar'), undefined, 'sem mudança: sem salvar')
    // anexar e remover: quem manda é o bloco Provas da janela (métodos expostos)
    c = t.cartoes()[0]
    rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/anexos', resposta: () => linha({ condicao_produto: 'Trocado', anexos: [{ id: 'A1', filename: 'v.mp4', content_type: 'video/mp4', size_bytes: 1, ml_file_name: null, created_at: '2026-11-16T11:00:01Z' }] }) })
    await t.digitar(t.campo(c, 'Custo manutenção'), '33')
    const antesDeAnexar = t.mudou.length
    assert.equal(await t.alvo.value.anexarFotos([new window.File(['x'], 'v.mp4', { type: 'video/mp4' })]), true, 'com lançamento: sobe na hora')
    await tick()
    assert.deepEqual(corpo('POST', /L1\/anexos$/), [{ __arquivo: 'v.mp4' }])
    assert.equal(t.mudou.length, antesDeAnexar + 1, 'avisa o pai (Provas relê as fotos)')
    c = t.cartoes()[0]
    assert.equal(t.campo(c, 'Custo manutenção').value, '33', 'foto anexada não apaga o que estava sendo digitado')
    rotas.push({ metodo: 'DELETE', url: '/api/devolutions/anexos/A1', resposta: () => null })
    await t.alvo.value.removerFoto('A1'); await tick()
    assert.equal(chamadas.filter((x) => x.metodo === 'DELETE' && /anexos\/A1$/.test(x.url)).length, 1)
    assert.ok(titulos().includes('Foto removida'))
    // link colado em Provas com lançamento salvo: grava só esse campo no lançamento
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: ({ body }) => linha({ condicao_produto: 'Trocado', ...body }) })
    assert.equal(await t.alvo.value.gravarLink('link_abertura', 'https://x.y/abertura'), null)
    assert.deepEqual(corpo('PATCH', /L1$/).at(-1), { link_abertura: 'https://x.y/abertura' })
    assert.equal(t.campo(t.cartoes()[0], 'Custo manutenção').value, '33', 'gravar o link não mexe no que está digitado no cartão')
    t.fim()

    // Esc com o modal aberto: cancela o modal e não chega ao window (a janela do pai não fecha)
    modalResposta = {}
    const e = await montar({ linhas: [linha()] })
    const duble = modalResposta
    let chegou = 0
    const ouvinte = () => { chegou += 1 }
    window.addEventListener('keydown', ouvinte)
    // modal que NÃO responde sozinho: deixa aberto
    const original = globalThis.queueMicrotask
    globalThis.queueMicrotask = () => {}
    await e.escolher(e.campo(e.cartoes()[0], 'Condição'), 'Usado')
    e.botao(e.cartoes()[0], 'salvar').dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick()
    globalThis.queueMicrotask = original
    assert.equal(modalResposta.abertos.length, 1)
    assert.match(e.botao(e.cartoes()[0], 'salvando').textContent, /salvando…/)
    window.document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); await tick()
    assert.equal(chegou, 0, 'Esc não passa adiante com o modal aberto')
    assert.ok(e.botao(e.cartoes()[0], 'salvar'), 'modal cancelado: cartão solto, nada salvo')
    assert.equal(chamadas.filter((x) => x.metodo === 'PATCH').length, 0)
    window.document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); await tick()
    assert.equal(chegou, 1, 'sem modal aberto o Esc segue pro pai')
    window.removeEventListener('keydown', ouvinte)
    e.fim()

    // rascunho de Manutenção com "já voltou do técnico" (só pra quem pode) + Sim→Não devolve a condição
    email = 'joffer4@tuta.com'
    const m = await montar({ pecas: [peca({ sku: 'dg020.ci' })] })
    c = m.cartoes()[0]
    await m.escolher(m.campo(c, 'Condição'), 'Usado')
    await m.escolher(m.campo(c, 'Vai pra manutenção?'), 'sim')
    assert.match(m.campo(c, 'Condição').selectedOptions[0].textContent, /vai pro técnico/)
    assert.equal(m.campo(c, 'Técnico').disabled, false)
    await m.escolher(m.campo(c, 'Vai pra manutenção?'), 'nao')
    assert.equal(m.campo(c, 'Condição').value, 'Usado'); assert.equal(m.campo(c, 'Técnico').disabled, true)
    await m.escolher(m.campo(c, 'Vai pra manutenção?'), 'sim')
    await m.provas({ linkAbertura: 'https://x.y/a' })
    await m.escolher(m.campo(c, 'Técnico'), 'Shark')
    const caixa = c.querySelector('input[type=checkbox]')
    assert.ok(caixa, 'quem pode vê o "já voltou do técnico"')
    caixa.checked = true; caixa.dispatchEvent(new window.Event('change', { bubbles: true })); await tick()
    modalResposta.DevolucaoManutencaoModal = { tipo: 'Sucata' }
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: ({ body }) => linha({ id: 'MN', ...body }) })
    await m.clicar(m.botao(c, 'lançar'))
    const [pm] = corpo('POST', /devolutions$/)
    assert.equal(pm.condicao_produto, 'Manutenção'); assert.equal(pm.devolver_estoque, true); assert.equal(pm.manutencao_destino, 'Sucata'); assert.equal(pm.reembolso, true); assert.equal(pm.tecnico, 'Shark')
    assert.deepEqual(modalResposta.abertos.map((x) => x.nome), ['DevolucaoManutencaoModal'], 'Sucata na manutenção: sem modal de destino')
    m.fim()
    email = 'alguem@tuta.com'
    // sem a permissão: Manutenção lança sem modal e sem estoque
    const n = await montar({ pecas: [peca({ sku: 'dg020.ci' })] })
    c = n.cartoes()[0]
    await n.escolher(n.campo(c, 'Vai pra manutenção?'), 'sim')
    assert.equal(c.querySelector('input[type=checkbox]'), null)
    await n.provas({ linkAbertura: 'https://x.y/a' })
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: ({ body }) => linha({ id: 'MN2', ...body }) })
    await n.clicar(n.botao(c, 'lançar'))
    assert.equal(corpo('POST', /devolutions$/)[0].devolver_estoque, false); assert.equal(modalResposta.abertos, undefined)
    n.fim()
  }

  // 13 ─ reembolso do rascunho vale pela condição FINAL: "Vai pra manutenção? Sim"
  // por engano e de volta pro Não não manda reembolso de um produto que voltou Novo
  {
    const t = await montar({ pecas: [peca({ sku: 'f105.ci' })] })
    const [c] = t.cartoes()
    await t.escolher(t.campo(c, 'Vai pra manutenção?'), 'sim')
    await t.escolher(t.campo(c, 'Vai pra manutenção?'), 'nao')
    await t.escolher(t.campo(c, 'Condição'), 'Novo')
    modalResposta.DevolucaoEstoqueModal = { destino_sku: 'f105.sa' }
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: ({ body }) => linha({ id: 'R1', ...body }) })
    await t.clicar(t.botao(c, 'lançar'))
    const [b] = corpo('POST', /devolutions$/)
    assert.equal(b.condicao_produto, 'Novo'); assert.equal(b.reembolso, false, 'engano no Sim/Não não deixa reembolso ligado')
    t.fim()
  }

  // 14 ─ mostrar / esconder: linha-resumo com a condição na cor; todo cartão vem fechado;
  // o que tem pendência não esconde
  {
    const visivel = (c) => c.querySelector('[data-corpo]').style.display !== 'none'
    // relógio lançado Novo (estoque ok) + celular no técnico + duas peças por lançar
    const t = await montar({
      pecas: [peca({ sku: 'a003.pi', ja_devolvido: true }), peca({ sku: 'g1s.ra', ja_devolvido: true }), peca({ sku: 'x1' }), peca({ sku: 'x2' })],
      linhas: [
        linha({ id: 'R1', sku: 'a003.pi', condicao_produto: 'Novo', devolver_estoque: true, estoque_status: 'ok', estoque_mov_sku: 'a003.pi', estoque_mov_qty: 1 }),
        linha({ id: 'C1', sku: 'g1s.ra', condicao_produto: 'Manutenção', tecnico: 'Shark', prazo: '2026-11-20T12:00:00Z', link_abertura: 'https://x.y/a' }),
      ],
    })
    let cs = t.cartoes()
    assert.deepEqual(cs.map(visivel), [false, false, false, false])
    assert.equal(cs[0].querySelector('[data-resumo-condicao]').textContent.trim(), 'Novo')
    assert.match(cs[0].textContent, /estoque ok · a003\.pi/)
    assert.match(cs[1].querySelector('[data-resumo-condicao]').textContent, /no técnico · Shark · até 20\/11/)
    assert.match(cs[3].textContent, /falta lançar/)
    // verde só no que terminou: o relógio que entrou no estoque sim; o celular com o técnico não
    assert.equal(cs[0].querySelector('[data-terminou]').getAttribute('data-terminou'), 'sim')
    assert.match(cs[0].querySelector('[data-terminou]').textContent, /lançada 16\/11/)
    assert.equal(cs[1].querySelector('[data-terminou]').getAttribute('data-terminou'), 'nao')
    assert.match(cs[1].querySelector('[data-terminou]').textContent, /desde 16\/11/)
    // mostrar abre; esconder fecha
    await t.clicar(cs[1].querySelector('[data-mostrar]'))
    assert.equal(visivel(t.cartoes()[1]), true)
    await t.clicar(t.cartoes()[1].querySelector('[data-mostrar]'))
    assert.equal(visivel(t.cartoes()[1]), false)
    // mudança não salva prende aberto (não dá pra esconder o que não foi salvo)
    await t.clicar(t.cartoes()[0].querySelector('[data-mostrar]'))
    await t.digitar(t.campo(t.cartoes()[0], 'Custo manutenção'), '15')
    assert.equal(t.cartoes()[0].querySelector('[data-mostrar]').disabled, true)
    assert.equal(visivel(t.cartoes()[0]), true)
    // rascunho mexido também não esconde
    await t.escolher(t.campo(t.cartoes()[3], 'Condição'), 'Novo')
    assert.equal(visivel(t.cartoes()[3]), true)
    assert.equal(t.cartoes()[3].querySelector('[data-mostrar]').disabled, true)
    t.fim()

    // estoque que não entrou: a peça fica aberta sozinha
    const e = await montar({
      pecas: [peca({ sku: 'a003.pi', ja_devolvido: true }), peca({ sku: 'x1', ja_devolvido: true })],
      linhas: [
        linha({ id: 'E1', sku: 'a003.pi', condicao_produto: 'Novo', devolver_estoque: true, estoque_status: 'falhou', estoque_erro: 'Bling 429' }),
        linha({ id: 'E2', sku: 'x1', condicao_produto: 'Sucata', link_abertura: 'https://x.y/a' }),
      ],
    })
    assert.deepEqual(e.cartoes().map(visivel), [true, false])
    assert.equal(e.cartoes()[1].querySelector('[data-resumo-condicao]').textContent.trim(), 'Perdimento')
    e.fim()
  }

  // 15 ─ correções da revisão cética
  {
    // (6) sair da Manutenção pelo "Não" sem escolher a condição: não salva vazio
    const m = await montar({ pecas: [peca({ ja_devolvido: true })], linhas: [linha({ condicao_produto: 'Manutenção', link_abertura: 'https://x.y/a', reembolso: true, tecnico: 'Shark' })] })
    let [c] = m.cartoes()
    await m.escolher(m.campo(c, 'Vai pra manutenção?'), 'nao')
    await m.digitar(m.campo(c, 'Custo manutenção'), '80')
    await m.clicar(m.botao(c, 'salvar'))
    assert.equal(corpo('PATCH', /devolutions\/L1$/).length, 0, 'condição vazia ao sair da manutenção não vai pro servidor')
    assert.match(m.cartoes()[0].textContent, /Escolha como a peça voltou do técnico/)
    assert.equal(m.alvo.value.ocupado(), false)
    m.fim()

    // (17/11) voltou do técnico pela própria Condição: "com o técnico" → Novo, sem
    // passar pelo "Vai pra manutenção?". Sai da manutenção, custo obrigatório, modal do estoque.
    const v = await montar({ pecas: [peca({ ja_devolvido: true })], linhas: [linha({ condicao_produto: 'Manutenção', link_abertura: 'https://x.y/a', reembolso: true, tecnico: 'Shark', prazo: '2026-12-11T10:00:00Z' })] })
    ;[c] = v.cartoes()
    await v.escolher(v.campo(c, 'Condição'), 'Novo')
    c = v.cartoes()[0]
    assert.equal(v.campo(c, 'Condição').value, 'Novo')
    assert.equal(v.campo(c, 'Vai pra manutenção?').value, 'nao', 'saiu da manutenção sozinho')
    await v.clicar(v.botao(c, 'salvar'))
    assert.equal(corpo('PATCH', /devolutions\/L1$/).length, 0, 'sem custo de manutenção não salva')
    assert.ok(titulos().includes('Custo de manutenção obrigatório'))
    await v.digitar(v.campo(c, 'Custo manutenção'), '50')
    modalResposta.DevolucaoEstoqueModal = { destino_sku: 'f105.sa' }
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: ({ body }) => linha({ ...body, manutencao: true, estoque_status: 'ok', estoque_mov_sku: 'f105.sa' }) })
    await v.clicar(v.botao(c, 'salvar'))
    const [pv] = corpo('PATCH', /devolutions\/L1$/)
    assert.equal(pv.condicao_produto, 'Novo'); assert.equal(pv.devolver_estoque, true); assert.equal(pv.estoque_destino_sku, 'f105.sa'); assert.equal(pv.custo_manutencao, 50)
    v.fim()

    // (3) erro sem resposta no POST: relê; a linha foi criada → vira lançamento, sem 2º POST
    let criada = false
    const t = await montar({ pecas: [peca({ sku: 'b056.24' })] })
    rotas.length = 0
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: () => { criada = true; throw Object.assign(new Error('fetch failed'), {}) } })
    rotas.push({ metodo: 'GET', url: /^\/api\/devolutions\/order-lookup\?pedido=/, resposta: () => [peca({ sku: 'b056.24', ja_devolvido: criada })] })
    rotas.push({ metodo: 'GET', url: /^\/api\/devolutions\?search=/, resposta: () => ({ items: criada ? [linha({ id: 'Z1', sku: 'b056.24', condicao_produto: 'Extraviado', link_abertura: 'https://x.y/a' })] : [] }) })
    ;[c] = t.cartoes()
    await t.escolher(t.campo(c, 'Condição'), 'Extraviado')
    await t.escolher(t.campo(c, 'Motivo'), 'Não recebido')
    await t.provas({ linkAbertura: 'https://x.y/a' })
    await t.clicar(t.botao(c, 'lançar'))
    assert.deepEqual(t.cartoes().map((x) => x.getAttribute('data-lancamento')), ['Z1'], 'a peça criada no servidor aparece lançada')
    assert.ok(titulos().includes('O lançamento entrou — não lance de novo'))
    assert.equal(corpo('POST', /devolutions$/).length, 1)
    t.fim()
  }

  // 16 ─ travas aprovadas em 16/11: peça que JÁ entrou no estoque não vira Perdimento /
  // Extraviado / manutenção por cima (o estoque não seria estornado, ou entraria 2×)
  {
    const t = await montar({ pecas: [peca({ ja_devolvido: true })], linhas: [linha({ condicao_produto: 'Novo', devolver_estoque: true, estoque_status: 'ok', estoque_mov_sku: 'f105.sa', estoque_mov_qty: 1 })] })
    const [c] = t.cartoes()
    await t.escolher(t.campo(c, 'Condição'), 'Sucata')
    assert.equal(t.campo(c, 'Condição').value, 'Novo', 'o seletor volta')
    assert.match(c.textContent, /já entrou no estoque \(f105\.sa\).*marque a linha deste produto na lista e remova o lançamento pela lixeira/)
    // Pedido resolvido (aberto pelo "procurar no histórico") não está na lista de Abertas: diz onde achar a linha.
    assert.match(c.textContent, /Pedido já resolvido: a linha aparece em Mostrar: Todas, com o Período começando antes da data do pedido\./)
    await t.escolher(t.campo(c, 'Vai pra manutenção?'), 'sim')
    assert.equal(t.campo(c, 'Vai pra manutenção?').value, 'nao')
    assert.match(c.textContent, /Pra mandar pra manutenção, marque a linha deste produto na lista/)
    // Novo → Usado continua passando (o sistema refaz a entrada)
    await t.escolher(t.campo(c, 'Condição'), 'Usado')
    assert.equal(t.campo(c, 'Condição').value, 'Usado')
    assert.equal(chamadas.filter((x) => x.metodo === 'PATCH').length, 0)
    t.fim()
    // sem movimento registrado (lançamento antigo): não trava — a lixeira não teria o que estornar
    const v = await montar({ pecas: [peca({ ja_devolvido: true })], linhas: [linha({ condicao_produto: 'Novo', devolver_estoque: true })] })
    await v.escolher(v.campo(v.cartoes()[0], 'Condição'), 'Extraviado')
    assert.equal(v.campo(v.cartoes()[0], 'Condição').value, 'Extraviado')
    v.fim()
  }

  // 17 ─ observação do pedido (bloco Chamado): rascunho recebe pela prop; lançado grava só o campo
  {
    const t = await montar({ pecas: [peca({ sku: 'x9' })], linhas: [linha()] })
    await t.provas({ observacao: 'veio um sabonete' })
    assert.equal(t.alvo.value.linhasParaPrevia().find((l) => l.sku === 'x9').observacao, 'veio um sabonete')
    rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: ({ body }) => linha({ ...body }) })
    assert.equal(await t.alvo.value.gravarLink('observacao', 'veio um sabonete'), null)
    assert.deepEqual(corpo('PATCH', /L1$/).at(-1), { observacao: 'veio um sabonete' })
    t.fim()
  }

  // 18 ─ M-597: "Criar novo" recusado pelo servidor (422 dos campos do produto novo): a recusa
  //      vai para a janela, que continua aberta; confirmar de novo reenvia com as respostas novas
  {
    const t = await montar({ pecas: [peca({ sku: 'a073', produtos: 'Kit 2 Rodinha Omaska', custo_produto: 10 })] })
    const c = t.cartoes()[0]
    await t.escolher(t.campo(c, 'Condição'), 'Novo')
    modalResposta.DevolucaoEstoqueModal = { nova_tag: '-', campos: {} }
    modalResposta['DevolucaoEstoqueModal:depois'] = { nova_tag: '-', campos: { cor_id: 'cor-preto' } }
    let n = 0
    rotas.push({
      metodo: 'POST', url: '/api/devolutions',
      resposta: ({ body }) => (++n === 1
        ? { __status: 422, __erro: { code: 'falta_preencher', message: 'Falta preencher: Cor. Nada foi criado.', faltam: ['Cor'] } }
        : linha({ id: 'N18', ...body, estoque_status: 'ok', estoque_mov_sku: 'z2839', estoque_mov_qty: 1, bling_stock_result: { ok: true, action: 'product_created', sku: 'z2839', bling_product_id: 5, message: 'z2839 · +1' } })),
    })
    await t.clicar(t.botao(c, 'lançar'))
    assert.deepEqual(modalResposta.abertos.map((m) => `${m.nome}:${m.sku}:${m.condicao}:${m.custo}`), ['DevolucaoEstoqueModal:a073:Novo:10'], 'a janela recebe o custo da linha')
    assert.deepEqual(modalResposta.recusas.map((r) => [r.open, r.enviando, r.message, r.faltam]), [[true, false, 'Falta preencher: Cor. Nada foi criado.', ['Cor']]], 'a recusa aparece na janela aberta')
    const bs = corpo('POST', /devolutions$/)
    assert.equal(bs.length, 2, 'reenviou depois da resposta')
    assert.deepEqual([bs[0].estoque_nova_tag, bs[0].estoque_novo_campos], ['-', {}])
    assert.deepEqual([bs[1].estoque_nova_tag, bs[1].estoque_novo_campos, bs[1].devolver_estoque], ['-', { cor_id: 'cor-preto' }, true])
    assert.equal(janelas.DevolucaoEstoqueModal.open, false, 'deu certo: a janela fecha')
    assert.equal(t.cartoes()[0].getAttribute('data-lancamento'), 'N18')
    assert.ok(!titulos().includes('Peça não lançada'), 'a recusa não virou erro do cartão')
    t.fim()
  }
  // 18b ─ cancelar depois da recusa: nada é criado, o cartão mostra o erro de sempre e a janela fecha
  {
    const t = await montar({ pecas: [peca({ sku: 'a073', custo_produto: 10 })] })
    const c = t.cartoes()[0]
    await t.escolher(t.campo(c, 'Condição'), 'Usado')
    modalResposta.DevolucaoEstoqueModal = { nova_tag: '-', campos: { ncm: '123' } }
    rotas.push({ metodo: 'POST', url: '/api/devolutions', resposta: () => ({ __status: 422, __erro: { code: 'ncm_invalido', message: 'NCM inválido: use os 8 números, com ou sem pontos (ex.: 8517.13.00).', campo: 'NCM' } }) })
    await t.clicar(t.botao(c, 'lançar'))
    assert.equal(modalResposta.recusas[0].campo, 'NCM')
    assert.equal(corpo('POST', /devolutions$/).length, 1)
    assert.equal(janelas.DevolucaoEstoqueModal.open, false)
    assert.deepEqual(t.cartoes().map((x) => x.getAttribute('data-lancamento')), ['rascunho'])
    assert.match(t.cartoes()[0].textContent, /NCM inválido/)
    assert.ok(titulos().includes('Peça não lançada'))
    t.fim()
  }
  // 18c ─ o produto novo não nasceu por falta de campo ("faltam_campos"): o Tentar de novo abre a
  //       janela só com o Criar novo e vai com as respostas (sem a pergunta do confirm)
  {
    const t = await montar({ linhas: [linha({ condicao_produto: 'Usado', devolver_estoque: true, estoque_nova_tag: '-', estoque_status: 'falhou', estoque_conferir_action: 'faltam_campos', estoque_erro: 'Falta preencher: Cor. Nada foi criado.' })] })
    const c = t.cartoes()[0]
    assert.match(c.textContent, /Falta preencher: Cor\. Nada foi criado\./)
    modalResposta.DevolucaoEstoqueModal = { nova_tag: '-', campos: { cor_id: 'cor-preto' } }
    rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/estoque/tentar-de-novo', resposta: () => linha({ condicao_produto: 'Usado', devolver_estoque: true, estoque_nova_tag: '-', estoque_status: 'ok', estoque_mov_sku: 'z2840', estoque_mov_qty: 1 }) })
    await t.clicar(t.botao(c, 'Tentar de novo'))
    assert.deepEqual(modalResposta.abertos.map((m) => [m.nome, m.sku, m.condicao, m.custo, m.soNovo]), [['DevolucaoEstoqueModal', 'f105.ci', 'Usado', 612, true]])
    assert.deepEqual(perguntas, [], 'a janela é a confirmação')
    assert.deepEqual(corpo('POST', /tentar-de-novo$/), [{ confirmo_conferi_no_bling: false, estoque_novo_campos: { cor_id: 'cor-preto' } }])
    assert.equal(janelas.DevolucaoEstoqueModal.open, false)
    assert.match(t.cartoes()[0].textContent, /z2840/)
    t.fim()
  }
  // 18e ─ M-596 (acabamento, 07/12/2026): o Tentar de novo de uma falha comum (com a pergunta de
  //       sempre) recusado por falta de campo do produto novo: a janela abre só com o Criar novo,
  //       com a recusa e o texto da linha, e o reenvio vai com as respostas
  {
    const falhou = { condicao_produto: 'Usado', devolver_estoque: true, estoque_nova_tag: '-', estoque_status: 'falhou', estoque_erro: 'Bling 500' }
    const t = await montar({ linhas: [linha(falhou)] })
    const resp = { nova_tag: '-', campos: { cor_id: 'cor-preto' } }
    modalResposta.DevolucaoEstoqueModal = resp
    modalResposta['DevolucaoEstoqueModal:depois'] = resp
    let n = 0
    rotas.push({
      metodo: 'POST', url: '/api/devolutions/L1/estoque/tentar-de-novo',
      resposta: () => (++n === 1
        ? { __status: 422, __erro: { code: 'falta_preencher', message: 'Falta preencher: Cor. Nada foi criado.', faltam: ['Cor'] } }
        : linha({ ...falhou, estoque_status: 'ok', estoque_erro: null, estoque_mov_sku: 'z2842', estoque_mov_qty: 1 })),
    })
    await t.clicar(t.botao(t.cartoes()[0], 'Tentar de novo'))
    assert.equal(perguntas.length, 1, 'a pergunta de sempre antes de mandar')
    assert.deepEqual(modalResposta.abertos.map((m) => [m.nome, m.sku, m.condicao, m.custo, m.soNovo, m.produtos]), [['DevolucaoEstoqueModal', 'f105.ci', 'Usado', 612, true, 'Fossibot F105']])
    assert.deepEqual(modalResposta.recusas.map((r) => [r.message, r.faltam]), [['Falta preencher: Cor. Nada foi criado.', ['Cor']]])
    assert.deepEqual(corpo('POST', /tentar-de-novo$/), [
      { confirmo_conferi_no_bling: false },
      { confirmo_conferi_no_bling: false, estoque_novo_campos: { cor_id: 'cor-preto' } },
    ])
    assert.equal(janelas.DevolucaoEstoqueModal.open, false, 'deu certo: a janela fecha')
    assert.match(t.cartoes()[0].textContent, /z2842/)
    t.fim()
  }
  // 18f ─ ERP fora do ar no Tentar de novo: erro temporário, a janela não abre
  {
    const t = await montar({ linhas: [linha({ condicao_produto: 'Usado', devolver_estoque: true, estoque_nova_tag: '-', estoque_status: 'falhou', estoque_erro: 'Bling 500' })] })
    modalResposta.DevolucaoEstoqueModal = { nova_tag: '-', campos: {} }
    rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/estoque/tentar-de-novo', resposta: () => ({ __status: 503, __erro: { code: 'erp_fora_do_ar', message: 'ERP fora do ar, tente de novo em instantes.' } }) })
    await t.clicar(t.botao(t.cartoes()[0], 'Tentar de novo'))
    assert.equal(modalResposta.abertos, undefined, 'o ERP fora do ar não abre a janela')
    assert.equal(corpo('POST', /tentar-de-novo$/).length, 1)
    assert.ok(avisos.some((a) => a.title === 'Não deu para registrar o estoque' && (a.lines || []).some((l) => /ERP fora do ar/.test(l))))
    t.fim()
  }
  // 18g ─ M-596 (revisão, 07/12/2026): o Bling não respondeu à consulta do ".us" no Tentar de novo
  //       (503 bling_indisponivel): erro temporário, nada estornado; a janela "só Criar novo" não abre
  {
    const t = await montar({ linhas: [linha({ condicao_produto: 'Usado', devolver_estoque: true, estoque_status: 'falhou', estoque_erro: 'Bling 500' })] })
    modalResposta.DevolucaoEstoqueModal = { nova_tag: '-', campos: {} }
    rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/estoque/tentar-de-novo', resposta: () => ({ __status: 503, __erro: { code: 'bling_indisponivel', message: 'O Bling não respondeu, tente de novo em instantes.' } }) })
    await t.clicar(t.botao(t.cartoes()[0], 'Tentar de novo'))
    assert.equal(modalResposta.abertos, undefined, 'o Bling sem responder não abre a janela')
    assert.equal(corpo('POST', /tentar-de-novo$/).length, 1)
    assert.ok(avisos.some((a) => a.title === 'Não deu para registrar o estoque' && (a.lines || []).includes('O Bling não respondeu, tente de novo em instantes.')))
    assert.match(t.cartoes()[0].textContent, /O Bling não respondeu, tente de novo em instantes\./, 'o erro fica no cartão')
    t.fim()
  }
  // 18d ─ M-596 (revisão, 07/12/2026): o produto novo nasceu e o ERP recusou a Categoria: o aviso
  //       verde fica na tela até a pessoa fechar (como o da Tag de envio); o de sempre fecha sozinho
  for (const [mensagem, fixo] of [
    ['Produto z2841 criado · +1 unidade(s). A Categoria Mala não entrou no ERP (Categoria ou categoria superior inativa.): Escolha a Categoria de z2841 no Produtos 2.', true],
    ['Produto z2841 criado · +1 unidade(s)', false],
  ]) {
    const t = await montar({ pecas: [peca({ sku: 'b005.20', custo_produto: 100 })] })
    const c = t.cartoes()[0]
    await t.escolher(t.campo(c, 'Condição'), 'Usado')
    modalResposta.DevolucaoEstoqueModal = { nova_tag: '-', campos: {} }
    rotas.push({
      metodo: 'POST', url: '/api/devolutions',
      resposta: ({ body }) => linha({ id: 'N18d', ...body, estoque_status: 'ok', estoque_mov_sku: 'z2841', estoque_mov_qty: 1, bling_stock_result: { ok: true, action: 'product_created_avulso', sku: 'z2841', bling_product_id: 7, message: mensagem } }),
    })
    await t.clicar(t.botao(c, 'lançar'))
    const verdes = avisos.filter((a) => a.kind === 'success' && (a.lines || []).includes(mensagem))
    assert.deepEqual(verdes.map((a) => a.ttl === 0), [fixo], mensagem)
    t.fim()
  }

  // M-770: o nome da plataforma vem de Cadastros › Plataforma pelo código, com os apelidos de antes
  // ('mercado livre' → ml); fora do cadastro, em MAIÚSCULAS como antes; vazio = ml, como antes.
  {
    for (const [plat, nome] of [['mercado livre', 'ML'], ['ml', 'ML'], ['tiktok', 'TikTok'], ['temu', 'Temu'], ['melhor envio', 'MELHOR ENVIO'], [null, 'ML']]) {
      const m = await montar({ linhas: [linha({ senha_status: 'sem_canal', chamado_plataforma: plat })] })
      assert.match(m.cartoes()[0].textContent, new RegExp(`Senha: ${nome} não deixa falar com o comprador`), String(plat))
      m.fim()
    }
    // Renomear no cadastro muda o nome sem publicar código.
    const antes = PLATAFORMAS_CADASTRO.value
    PLATAFORMAS_CADASTRO.value = antes.map((x) => (x.codigo === 'ml' ? { ...x, nome: 'Meli Renomeado' } : x))
    const m = await montar({ linhas: [linha({ senha_status: 'sem_canal', chamado_plataforma: 'ml' })] })
    assert.match(m.cartoes()[0].textContent, /Senha: Meli Renomeado não deixa falar com o comprador/)
    m.fim()
    PLATAFORMAS_CADASTRO.value = antes
  }

  // Revisão da M-770: os avisos decidem pelo CÓDIGO da plataforma, não pelo nome que aparece. Com o
  // cadastro renomeado ("Mercado Livre", "Shopee BR"), a instrução continua a da plataforma certa.
  {
    const antes = PLATAFORMAS_CADASTRO.value
    PLATAFORMAS_CADASTRO.value = antes.map((x) => (x.codigo === 'ml' ? { ...x, nome: 'Mercado Livre' } : x.codigo === 'shopee' ? { ...x, nome: 'Shopee BR' } : x))
    // troca de motivo com a contestação já enviada: ML responde na mediação; os outros, no Seller Center
    for (const [plat, esperado] of [['ml', /Responda na mediação/], ['mercado livre', /Responda na mediação/], ['shopee', /Seller Center/]]) {
      const t = await montar({ linhas: [linha({ condicao_produto: 'Não devolvido', chamado_plataforma: plat })] })
      await t.digitar(t.campo(t.cartoes()[0], 'Custo manutenção'), '45')
      rotas.push({ metodo: 'PATCH', url: '/api/devolutions/L1', resposta: ({ body }) => linha({ ...body, chamado_plataforma: plat, chamado_troca_motivo: 'ja_enviada' }) })
      await t.clicar(t.botao(t.cartoes()[0], 'salvar'))
      const aviso = avisos.find((a) => a.title === 'Contestação anterior já está na plataforma')
      assert.ok(aviso, `aviso da troca: ${plat}`)
      assert.match(aviso.lines.join(' '), esperado, plat)
      t.fim()
    }
    // fotos depois da contestação: a Shopee (mesmo renomeada) guarda para a prova extra; o ML usa a Réplica
    for (const [plat, esperado] of [['shopee', /Se a Shopee pedir prova extra/], ['ml', /use a Réplica manual/]]) {
      const t = await montar({ linhas: [linha({ condicao_produto: 'Novo', chamado_plataforma: plat })] })
      rotas.push({ metodo: 'POST', url: '/api/devolutions/L1/anexos', resposta: () => linha({ condicao_produto: 'Novo', chamado_ml_status: 'enviada', chamado_plataforma: plat, chamado_enviada_at: '2026-11-10T10:00:00Z', anexos: [{ id: 'A1', filename: 'foto1.jpg', content_type: 'image/jpeg', size_bytes: 1, ml_file_name: null, created_at: '2026-11-16T11:00:01Z' }] }) })
      await t.alvo.value.anexarFotos([new window.File(['x'], 'foto1.jpg', { type: 'image/jpeg' })])
      await new Promise((r) => setImmediate(r))
      const aviso = avisos.find((a) => /fotos não foram pra contestação/.test(a.title))
      assert.ok(aviso, `aviso das fotos: ${plat}`)
      assert.match(aviso.lines.join(' '), esperado, plat)
      t.fim()
    }
    PLATAFORMAS_CADASTRO.value = antes
  }

  console.log('ok — DevolucaoLancar')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
