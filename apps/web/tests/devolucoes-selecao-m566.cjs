// Run from apps/web: node tests/devolucoes-selecao-m566.cjs
// M-566 (06/12/2026, pedido do dono, regra 18): Devoluções passa à peça comum de seleção
// (composables/useSelecaoLote.ts, M-550). Monta a página pages/devolucoes.vue DE VERDADE no jsdom,
// com a peça de verdade e o servidor dublê (sem rede, sem dado real), e confere os testes do pedido
// que dá para cobrir sem a produção:
//  (a) caixinha na 1ª coluna (antes de Data); "+ Incluir" (branco, depois do Atualizar) abre o
//      mesmo que o "nova devolução", que sumiu; o contador antigo "N pedidos · N de N produtos"
//      sumiu e entrou "N produtos · 0 selecionados"; o chip "Em aberto N pedidos" ficou. Quem
//      remove lançamento: caixinhas ligadas, lixeira liga ao marcar; quem não remove: lixeira e
//      caixinhas desligadas com a dica;
//  (b) o contador segue aba, chip, filtro e busca; trocar limpa a seleção (o Atualizar também);
//  (c) marcar 1: a janela com a linha (Nº na plataforma · SKU · produto), o aviso em destaque, o
//      que o remover de hoje confirma; sai só aquele lançamento ("1 removido") e a linha fica,
//      na etapa que o servidor dá;
//  (d) 1 lançada e 1 sem lançamento: a 1ª sai, a 2ª é recusada com o motivo e segue marcada;
//  (e) Selecionar todos, o × limpa; sem marcadas, lixeira desligada;
//  (f) clicar na linha abre a janela de hoje; a caixinha e o "+ obs." não abrem.
// (g) — o Histórico — é do servidor (tests/test_devolucao_remover_lancamentos.py).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/devolucoes' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLTextAreaElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'localStorage']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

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
const libs = new Map()
function requerer(nome) {
  if (nome === '~/composables/usePlataformas') return PLATAFORMAS_FALSO
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [])
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content.replace(/import\.meta\.\w+/g, 'false')))(requerer, mod, mod.exports)
  return { comp: mod.exports.default, fonte }
}

// ---------------------------------------------------------------- o ambiente (o Nuxt de mentira)
let perms = { edit: true, delete: true }
let chamadas = []
let avisos = []
let perguntas = []
let respostaPrompt = null
let servidor = null
Object.assign(globalThis, {
  definePageMeta: () => {},
  useRoute: () => ({ query: {} }),
  useToasts: () => ({ push: (t) => { avisos.push(t); return avisos.length }, dismiss: () => {} }),
  useIsAdmin: () => Vue.computed(() => false),
  useCan: (_recurso, acao) => Vue.computed(() => !!perms[acao]),
  useApi: () => ({
    api: async (url, opts = {}) => {
      const metodo = opts.method || 'GET'
      const body = opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))
      chamadas.push({ url, metodo, body })
      return JSON.parse(JSON.stringify(await servidor(url, metodo, body)))
    },
  }),
  // O relógio de 2 em 2 min da página não roda no teste.
  setInterval: () => 0,
  clearInterval: () => {},
})
window.prompt = (t) => { perguntas.push(t); return respostaPrompt }
window.confirm = (t) => { perguntas.push(t); return true }

const { comp: Pagina, fonte } = componente('../pages/devolucoes.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')
// O bloco do lançamento e o do chamado da janela grande: dublês (só a janela abrir importa aqui).
const ATTRS_DOS_DUBLES = {}
const duble = (nome, expor = {}) => Vue.defineComponent({
  name: nome,
  inheritAttrs: false,
  setup(_p, { expose, attrs }) {
    expose(expor)
    ATTRS_DOS_DUBLES[nome] = attrs // M-770: o que a página manda ao bloco
    return () => Vue.h('div', { [`data-duble-${nome}`]: '' })
  },
})
const Lancar = duble('DevolucaoLancar', {
  temMudancaNaoSalva: () => false, ocupado: () => false, recarregar: () => {}, gravarLink: async () => null,
  anexarFotos: async () => false, removerFoto: async () => {}, linhasParaPrevia: () => [], prazoContestacao: () => null,
})
const ChamadoBloco = duble('DevolucaoChamado', { recarregar: async () => {} })
const Informar = duble('InformarThreemaModal')
// M-1090: o símbolo da plataforma (components/PlataformaSimbolo.vue) no título da janela.
const Simbolo = Vue.defineComponent({
  name: 'PlataformaSimbolo',
  props: { plataforma: { type: String, default: null }, tamanho: { type: Number, default: 16 }, decorativo: Boolean },
  setup(p) { return () => Vue.h('i', { 'data-duble-simbolo': '', 'data-plataforma': p.plataforma, 'data-tamanho': p.tamanho }) },
})

// ---------------------------------------------------------------- os dados (de mentira)
const lanc = (over = {}) => ({
  id: 'D1', sku: 'b009.18', produtos: 'Mala 18', quantidade: 1, condicao: 'Usado', condicao_tela: 'Usado', motivo: null,
  sku_lancado: 'b009.18.us', estoque_status: 'ok', data_devolvido_estoque: '2026-12-03T12:00:00Z', estoque_tag: 'us',
  fechado_em: '2026-12-03T12:00:00Z', manutencao_pendente: false, tecnico: null, prazo_manutencao: null, link_envio: null,
  link_abertura: null, observacao: null, anexos: [], created_at: '2026-12-03T12:00:00Z', custo_produto: null, custo_manutencao: null,
  ...over,
})
const item = (over = {}) => ({
  pedido_bling: '700001', pedido_marketplace: 'MK700001', data: '2026-12-01T12:00:00Z', aguardando_devolucao_data: '2026-12-02',
  aguardando_devolucao_data_estimada: false, dias_em_devolucao: 4, devolucao_chegou_em: null, plataforma: 'Shopee',
  loja: 'Shopee Teste', cliente: 'Cliente Teste', cidade: null, uf: null, sku: 'b009.18', produto: 'Mala 18', quantidade: 1,
  rastreio: 'BR1', localizacao: null, localizacao_data: null, entrega_localizacao: null, ida_situacao: null, lancada: false,
  observacao: null, prazo_resposta: null, acao_resposta: null, reembolso: null, reembolso_valor: null, reembolso_em: null,
  reembolso_detalhe: null, fila: 'acompanhamento', fila_manual: false, prazo_texto: null, prazo_ate: null, amazon_cancelar: false,
  amazon_cancelar_texto: null, video_status: 'nao_solicitado', video_link: null, video_solicitado_em: null,
  video_solicitado_por: null, video_enviado_em: null, video_enviado_por: null, video_sem_motivo: null,
  video_refazer_motivo: null, situacao_bling_id: '83957', situacao_bling_nome: 'Aguardando Devolução', etapa: 'aguardando',
  falta_lancar: false, prazo_em: null, prazo_tipo: null, prazo_estado: null, prazo_dica: null, lancamentos: [], lancamentos_da_linha: [],
  condicao_tela: null, sku_lancado: null, estoque_tag: null, fechado_em: null, lancamentos_a_mais: 0, chamado: null,
  abrir_chamado: null, tem_chamado_aberto: false, conta: null, pronto_resolver: null, resolvido: false, resolvido_at: null,
  resolvido_como: null, resolvido_por_nome: null, primeira_do_pedido: true, linhas_do_pedido: 1,
  ...over,
})
const TEXTO_D1 = 'b009.18 (Usado): o estoque devolvido sai (1 un. de b009.18.us)'
const ID_LANCADA = '700001|b009.18'
const ID_SEM = '700001|b009.24'
// Pedido 700001 (Shopee): 2 produtos, só a mala 18 lançada (Usado). 700002 (Mercado Livre): sem
// lançamento. 700003 (Shopee): Fraude. 4 produtos, 3 pedidos.
function painel(removido) {
  const doPedido = removido ? [] : [lanc()]
  const etapa = removido ? 'aguardando' : 'chegou'
  return {
    items: [
      item({ sku: 'b009.18', produto: 'Mala 18', lancamentos: doPedido, lancamentos_da_linha: doPedido.map((l) => l.id), etapa, linhas_do_pedido: 2, condicao_tela: removido ? null : 'Usado' }),
      item({ sku: 'b009.24', produto: 'Mala 24', lancamentos: doPedido, etapa, linhas_do_pedido: 2, primeira_do_pedido: false }),
      item({ pedido_bling: '700002', pedido_marketplace: 'ML700002', plataforma: 'Mercado Livre', loja: 'ML Conta', sku: 'c001.ci', produto: 'Celular' }),
      item({ pedido_bling: '700003', pedido_marketplace: 'MK700003', sku: 'e010', produto: 'Airfryer', etapa: 'fraude', fila: 'fraude' }),
    ],
    total_pedidos: 3, como_terminou: [], pode_mover_painel: false, pode_resolver: false, ve_custo: false, com_cerca_de_equipe: false,
  }
}
// O servidor dublê: a lista, o resumo e a rota de lote (que respeita o "só conferir").
function novoServidor(lista = painel) {
  const estado = { removido: false, removerChamadas: [] }
  const fn = async (url, metodo, body) => {
    if (metodo === 'GET' && url.startsWith('/api/devolucoes-painel?mostrar=')) return lista(estado.removido)
    if (metodo === 'GET' && url === '/api/devolucoes-painel/resumo') return { desde: null, dias: [], ve_custo: false }
    if (metodo === 'GET' && url === '/api/devolutions/situacoes-bling') return { items: [] }
    if (metodo === 'POST' && url === '/api/devolutions/remover-lancamentos') {
      estado.removerChamadas.push(body)
      const lancada = (id) => id === ID_LANCADA && !estado.removido
      if (body.so_conferir) {
        const detalhes = {}
        const recusados = []
        for (const id of body.ids) {
          if (lancada(id)) {
            detalhes[id] = {
              texto: TEXTO_D1, pedido_bling: '700001', situacao_bling_nome: 'Aguardando Devolução', tem_chamado: true,
              outras_decidem: false, pecas: [{ id: 'D1', sku: 'b009.18', quantidade: 1, condicao_produto: 'Usado', manutencao: false }],
            }
          } else recusados.push({ id, nome: id, motivo: 'Sem lançamento.' })
        }
        return { detalhes, recusados }
      }
      const removidos = []
      const recusados = []
      const notas = []
      for (const id of body.ids) {
        const ok = lancada(id) && body.confirmados.includes(id) && body.vistos[id] === TEXTO_D1
        if (ok) {
          removidos.push(id)
          notas.push({ id, nome: id, motivo: 'Pedido voltou para Aguardando Devolução · chamado apagado. Estoque estornado.' })
        } else recusados.push({ id, nome: id, motivo: lancada(id) ? 'Confira na janela antes de remover.' : 'Sem lançamento.' })
      }
      if (removidos.length) estado.removido = true
      return { removidos, recusados, notas }
    }
    throw new Error(`rota inesperada: ${metodo} ${url}`)
  }
  return Object.assign(fn, { estado })
}

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const janelaSel = () => document.querySelector('[data-janela="selecao-lote"]')

async function montar({ permissoes = { edit: true, delete: true }, lista = painel, filtroSalvo = null } = {}) {
  perms = permissoes
  chamadas = []
  avisos = []
  perguntas = []
  respostaPrompt = null
  localStorage.clear()
  if (filtroSalvo) localStorage.setItem('devolucoes-novo:filtros', JSON.stringify(filtroSalvo))
  servidor = novoServidor(lista)
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp(Pagina)
  app.component('SelecaoLoteBarra', Barra)
  app.component('SelecaoLoteCaixa', Caixa)
  app.component('SelecaoLoteResultado', Resultado)
  app.component('DevolucaoLancar', Lancar)
  app.component('DevolucaoChamado', ChamadoBloco)
  app.component('InformarThreemaModal', Informar)
  app.component('PlataformaSimbolo', Simbolo)
  const erros = []
  app.config.errorHandler = (e) => { erros.push(e) }
  app.config.warnHandler = (m) => { erros.push(new Error(`aviso do Vue: ${m}`)) }
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const caixa = (nome) => el.querySelector(`input[data-selecionar][aria-label="Selecionar ${nome}"]`)
  const linha = (nome) => caixa(nome)?.closest('tr')
  const marcadas = () => [...el.querySelectorAll('input[data-selecionar]')].filter((x) => x.checked).map((x) => x.getAttribute('aria-label').replace(/^Selecionar /, ''))
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const escolher = async (sel, valor) => {
    sel.value = valor
    sel.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  return {
    el, $, clicar, caixa, linha, marcadas, contador, lixeira, escolher, erros,
    painelLido: () => chamadas.filter((c) => c.url.startsWith('/api/devolucoes-painel?mostrar=')).length,
    fim: () => {
      app.unmount()
      el.remove()
      assert.deepEqual(erros.map(String), [], 'sem erro nem aviso do Vue')
    },
  }
}

const MALA18 = 'MK700001 · b009.18 · Mala 18'
const MALA24 = 'MK700001 · b009.24 · Mala 24'
const CELULAR = 'ML700002 · c001.ci · Celular'
const AIRFRYER = 'MK700003 · e010 · Airfryer'

;(async () => {
  // A página usa a peça comum (não reimplementa) e não guarda seleção entre filtros.
  assert.match(fonte, /from '~\/composables\/useSelecaoLote'/)
  assert.doesNotMatch(fonte, /guardarEntrePaginas/)
  assert.doesNotMatch(fonte.slice(fonte.indexOf('\n<template>')).replace(/<!--[\s\S]*?-->/g, ''), /nova devolução/, 'o botão "nova devolução" saiu')

  // (a) caixinhas, "+ Incluir", contador novo, chip "Em aberto" — quem remove lançamento
  {
    const t = await montar()
    // A caixinha é a 1ª coluna, antes de Data.
    const cab = [...t.el.querySelectorAll('thead tr:first-child th')]
    assert.equal(cab[0].getAttribute('aria-label'), 'Seleção')
    assert.equal(t.el.querySelector('colgroup col').dataset.coluna, 'selecao')
    const tds = [...t.linha(MALA18).children]
    assert.equal(tds[0].dataset.coluna, 'selecao')
    assert.ok(tds[0].querySelector('[data-caixa-selecao]'), 'a caixinha na 1ª célula')
    assert.equal(texto(tds[1]), '01/12', 'depois dela, a Data')
    assert.equal(t.el.querySelectorAll('tbody input[data-selecionar]').length, 4, 'uma caixinha por produto')
    // "+ Incluir" branco logo depois do Atualizar; o "nova devolução" e o contador antigo sumiram.
    const atualizar = t.$('[data-acao="atualizar"]')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(atualizar.nextElementSibling, incluir, '+ Incluir depois do Atualizar')
    assert.equal(texto(incluir), 'Incluir')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), 'com o +')
    assert.match(incluir.className, /\bbtn btn-sm h-7 py-0\b/)
    assert.doesNotMatch(incluir.className, /bg-primary|btn-primary/, 'branco')
    assert.doesNotMatch(texto(t.el), /nova devolução/)
    assert.doesNotMatch(texto(t.el), /\d+ pedidos · \d+ de \d+ produtos/, 'o contador de antes saiu')
    assert.equal(t.contador(), '4 produtos · 0 selecionados')
    const emAberto = [...t.el.querySelectorAll('button')].find((b) => /^EM ABERTO|^Em aberto/.test(texto(b)))
    assert.deepEqual([...emAberto.querySelectorAll('span')].map(texto), ['Em aberto', '3', 'pedidos'], 'o chip "Em aberto N pedidos" ficou')
    // A ordem da barra da direita: Selecionar todos | lixeira | contador.
    const html = t.$('[data-selecao]').innerHTML
    const ordem = ['data-acao="selecionar-todos"', 'data-acao="excluir-selecionados"', 'data-contador'].map((s) => html.indexOf(s))
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), 'Selecionar todos, lixeira, contador')
    // Quem remove lançamento: caixinhas ligadas; a lixeira só liga ao marcar.
    assert.ok([...t.el.querySelectorAll('input[data-selecionar]')].every((x) => !x.disabled))
    assert.equal(t.lixeira().disabled, true, 'sem marcadas, lixeira desligada')
    assert.equal(t.lixeira().title, 'Remover lançamento dos selecionados', 'a dica da lixeira')
    assert.equal(t.lixeira().getAttribute('aria-label'), 'Remover lançamento dos selecionados')
    await t.clicar(t.caixa(MALA18))
    assert.equal(t.lixeira().disabled, false, 'marcou: a lixeira liga')
    assert.equal(t.contador(), '4 produtos · 1 selecionado')
    // "+ Incluir" faz o mesmo que o "nova devolução" de antes: o número do pedido.
    respostaPrompt = null
    await t.clicar(incluir)
    assert.deepEqual(perguntas, ['Número do pedido na plataforma:'])
    respostaPrompt = '700002'
    await t.clicar(incluir)
    // M-1090: o título com o nº da plataforma (a busca segue aceitando o nº de hoje).
    assert.match(texto(t.el), /Devolução · ML700002 · Celular/, 'abre a janela do pedido, como antes')
    t.fim()
  }

  // (a) quem hoje não remove lançamento: lixeira e caixinhas desligadas, com a dica
  {
    const t = await montar({ permissoes: { edit: true, delete: false } })
    const dica = 'Sem permissão para remover lançamento'
    assert.ok(t.$('[data-acao="incluir"]'), 'quem cria devolução continua incluindo')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, dica)
    const caixas = [...t.el.querySelectorAll('input[data-selecionar]')]
    assert.ok(caixas.length === 4 && caixas.every((x) => x.disabled), 'caixinhas desligadas')
    assert.equal(t.caixa(MALA18).closest('[data-caixa-selecao]').title, dica)
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    await t.clicar(t.caixa(MALA18))
    assert.deepEqual(t.marcadas(), [])
    t.fim()
    // Sem editar: sem o "+ Incluir" (como o "nova devolução" de hoje).
    const s = await montar({ permissoes: { edit: false, delete: true } })
    assert.equal(s.$('[data-acao="incluir"]'), null)
    assert.equal(s.caixa(MALA18).disabled, false)
    s.fim()
  }

  // (b) o contador segue aba, chip, filtro e busca; trocar limpa; o Atualizar limpa
  {
    const t = await montar()
    const aba = (nome) => [...t.el.querySelectorAll('button')].find((b) => texto(b).startsWith(nome))
    await t.clicar(t.caixa(MALA18))
    await t.clicar(aba('ML')) // M-770: o Nome do cadastro
    assert.equal(t.contador(), '1 produto · 0 selecionados', 'a aba: só o do Mercado Livre, seleção limpa')
    await t.clicar(aba('Todas'))
    assert.equal(t.contador(), '4 produtos · 0 selecionados')
    // O chip (cartão) Fraude.
    await t.clicar(t.caixa(MALA18))
    const fraude = [...t.el.querySelectorAll('button')].find((b) => texto(b).startsWith('Fraude'))
    await t.clicar(fraude)
    assert.equal(t.contador(), '1 produto · 0 selecionados', 'o chip Fraude')
    await t.clicar(fraude)
    assert.equal(t.contador(), '4 produtos · 0 selecionados')
    // O filtro Etapa.
    await t.clicar(t.caixa(CELULAR))
    const etapa = [...t.el.querySelectorAll('select')].find((s) => [...s.options].some((o) => o.value === 'chegou'))
    await t.escolher(etapa, 'chegou')
    assert.equal(t.contador(), '2 produtos · 0 selecionados', 'Etapa Chegou: os 2 produtos do 700001')
    await t.escolher(etapa, 'all')
    // A busca.
    await t.clicar(t.caixa(CELULAR))
    const busca = t.$('input[placeholder^="buscar pedido"]')
    busca.value = 'airfryer'
    busca.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(t.contador(), '1 produto · 0 selecionados', 'a busca')
    busca.value = ''
    busca.dispatchEvent(new window.Event('input'))
    await esperar()
    // O Atualizar limpa e relê.
    await t.clicar(t.caixa(AIRFRYER))
    const antes = t.painelLido()
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '4 produtos · 0 selecionados', 'o Atualizar limpa')
    assert.equal(t.painelLido(), antes + 1)
    t.fim()
  }

  // (c) + (d): 1 lançada e 1 sem lançamento, do mesmo pedido
  {
    const t = await montar()
    await t.clicar(t.caixa(MALA18))
    await t.clicar(t.caixa(MALA24))
    await t.clicar(t.lixeira())
    const j = janelaSel()
    assert.ok(j, 'a janela abriu')
    assert.equal(texto(j.querySelector('[data-texto="titulo"]')), 'Remover lançamento')
    assert.equal(texto(j.querySelector('[data-texto="frase"]')), 'Remover o lançamento dos 2 produtos marcados? Esta ação não pode ser desfeita.')
    // O "só conferir" é a MESMA rota de lote.
    const conferir = servidor.estado.removerChamadas[0]
    assert.deepEqual(conferir, { ids: [ID_LANCADA, ID_SEM], so_conferir: true })
    // Cada linha: Nº na plataforma · SKU · produto — o detalhe do servidor.
    const itens = [...j.querySelectorAll('[data-lista-selecao] li')].map(texto)
    assert.deepEqual(itens, [`${MALA18} — ${TEXTO_D1}`, `${MALA24} — Sem lançamento.`])
    assert.equal(texto(j.querySelector('[data-aviso="mexe-no-estoque"]')), 'Remove só o LANÇAMENTO e MEXE NO ESTOQUE, como o remover de hoje. A devolução NÃO é apagada.')
    const desfaz = texto(j.querySelector('[data-desfaz]'))
    assert.match(desfaz, /^O DaVinci também desfaz:/)
    assert.match(desfaz, /se não sobrar outra linha que decida a situação: ela volta para a de antes da devolução \(hoje: Aguardando Devolução\), se ninguém mudou à mão/)
    assert.match(desfaz, /o chamado aberto automaticamente é apagado/)
    assert.doesNotMatch(texto(j), /bling/i, 'os textos novos não citam o sistema de hoje')
    const botao = j.querySelector('[data-acao="confirmar-selecao"]')
    assert.equal(texto(botao), 'Excluir lançamento')
    assert.equal(botao.disabled, false)
    const leiturasAntes = t.painelLido()
    await t.clicar(botao)
    // Só a linha que a janela mostrou confirma, com o texto que ela mostrou.
    assert.deepEqual(servidor.estado.removerChamadas[1], { ids: [ID_LANCADA, ID_SEM], confirmados: [ID_LANCADA], vistos: { [ID_LANCADA]: TEXTO_D1 } })
    assert.equal(janelaSel(), null, 'a janela fechou')
    const fim = t.$('[data-aviso="resultado-selecao"]')
    assert.equal(texto(fim.querySelector('[data-texto="resultado"]')), '1 removido; 1 recusado:')
    assert.deepEqual([...fim.querySelectorAll('[data-lista-recusados] li')].map(texto), [`${MALA24}: Sem lançamento.`])
    assert.deepEqual([...fim.querySelectorAll('[data-lista-notas] li')].map(texto), [`${MALA18}: Pedido voltou para Aguardando Devolução · chamado apagado. Estoque estornado.`])
    // Relê a lista; a linha da lançada continua lá, agora sem lançamento (Aguardando).
    assert.equal(t.painelLido(), leiturasAntes + 1)
    assert.ok(t.linha(MALA18), 'a linha NÃO é apagada')
    assert.equal(texto(t.linha(MALA18).querySelector('[data-etapa]')), 'Aguardando')
    // A recusada segue marcada; a que saiu, não.
    assert.deepEqual(t.marcadas(), [MALA24])
    assert.equal(t.contador(), '4 produtos · 1 selecionado')
    t.fim()
  }

  // (c) marcar 1 só: "1 removido"; nenhum DELETE de peça (tudo pela rota de lote)
  {
    const t = await montar()
    await t.clicar(t.caixa(MALA18))
    await t.clicar(t.lixeira())
    assert.equal(texto(janelaSel().querySelector('[data-texto="frase"]')), 'Remover o lançamento do produto marcado? Esta ação não pode ser desfeita.')
    await t.clicar(janelaSel().querySelector('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 removido.')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(chamadas.filter((c) => c.metodo === 'DELETE').length, 0)
    // Cancelar não manda nada.
    await t.clicar(t.caixa(CELULAR))
    await t.clicar(t.lixeira())
    const n = servidor.estado.removerChamadas.length
    await t.clicar(janelaSel().querySelector('[data-acao="cancelar-selecao"]'))
    assert.equal(janelaSel(), null)
    assert.equal(servidor.estado.removerChamadas.length, n)
    t.fim()
  }

  // (e) Selecionar todos; o × limpa; sem marcadas, lixeira desligada
  {
    const t = await montar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '4 produtos · 4 selecionados')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '4 produtos · 0 selecionados')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    t.fim()
  }

  // (f) clicar na linha abre a janela de hoje; a caixinha e o "+ obs." não abrem
  {
    const t = await montar()
    await t.clicar(t.caixa(CELULAR).closest('td'))
    assert.doesNotMatch(texto(t.el), /Devolução · ML700002/, 'a célula da caixinha não abre a janela')
    await t.clicar(t.caixa(CELULAR))
    assert.doesNotMatch(texto(t.el), /Devolução · ML700002/, 'a caixinha não abre a janela')
    await t.clicar(t.linha(CELULAR).querySelector('[data-obs]'))
    assert.ok(t.$('[data-obs-edit]'), '+ obs. abre o campo da observação, como hoje')
    assert.doesNotMatch(texto(t.el), /Devolução · ML700002/, '+ obs. não abre a janela')
    t.$('[data-obs-edit]').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await esperar()
    await t.clicar(t.linha(CELULAR).children[7])
    assert.match(texto(t.el), /Devolução · ML700002 · Celular/, 'clicar na linha abre a janela grande')
    t.fim()
  }

  // Revisão de 07/12: a coluna Condição mostra em cada linha as peças que o servidor diz que são
  // dela (lancamentos_da_linha) — o que a lixeira da linha tira. Mala de vários tamanhos num pedido
  // de 2 produtos: cada linha com as suas (antes as 6 iam para a 1ª linha visível e a outra ficava
  // com "—"); a busca que esconde a 1ª linha não joga as peças dela na outra.
  {
    const peca = (id, sku) => lanc({ id, sku, sku_lancado: `${sku}.us` })
    const doPedido = [peca('M1', 'b079.14'), peca('M4', 'b097.16'), peca('M2', 'b079.20'), peca('M5', 'b097.20'), peca('M3', 'b079.24'), peca('M6', 'b097.24')]
    const comum = { pedido_bling: '700010', pedido_marketplace: 'MK700010', lancamentos: doPedido, linhas_do_pedido: 2, etapa: 'chegou' }
    const malas = () => ({
      ...painel(false),
      items: [
        item({ ...comum, sku: 'b079.14.20.24', produto: 'Kit Malas 79', lancamentos_da_linha: ['M1', 'M2', 'M3'] }),
        item({ ...comum, sku: 'b097.16.20.24', produto: 'Kit Malas 97', lancamentos_da_linha: ['M4', 'M5', 'M6'], primeira_do_pedido: false }),
      ],
      total_pedidos: 1,
    })
    const t = await montar({ lista: malas })
    const K79 = 'MK700010 · b079.14.20.24 · Kit Malas 79'
    const K97 = 'MK700010 · b097.16.20.24 · Kit Malas 97'
    const condicao = (nome) => [...t.linha(nome).querySelector('[data-condicao]').querySelectorAll('span.font-mono')].map(texto)
    assert.deepEqual(condicao(K79), ['b079.14.us', 'b079.20.us', 'b079.24.us'])
    assert.deepEqual(condicao(K97), ['b097.16.us', 'b097.20.us', 'b097.24.us'])
    const busca = t.$('input[placeholder^="buscar pedido"]')
    busca.value = 'malas 97'
    busca.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(t.linha(K79), undefined, 'a busca esconde a linha da b079')
    assert.deepEqual(condicao(K97), ['b097.16.us', 'b097.20.us', 'b097.24.us'], 'a b097 não ganha as peças da b079')
    t.fim()
  }

  // Revisão de 07/12: o pedido que repete o produto (o mesmo SKU em duas linhas) é UM produto na
  // seleção — as duas caixinhas marcam juntas, conta 1 e a janela lista 1 (sem chave repetida).
  {
    const fone = lanc({ id: 'C1', sku: 'c001.ci', sku_lancado: 'c001.ci' })
    const repetido = { pedido_bling: '700020', pedido_marketplace: 'MK700020', sku: 'c001.ci', produto: 'Celular', linhas_do_pedido: 2, lancamentos: [fone], lancamentos_da_linha: ['C1'], etapa: 'chegou' }
    const dup = () => ({
      ...painel(false),
      items: [item(repetido), item({ ...repetido, primeira_do_pedido: false }), item({ pedido_bling: '700002', pedido_marketplace: 'ML700002', plataforma: 'Mercado Livre', sku: 'c001.ci', produto: 'Celular' })],
      total_pedidos: 2,
    })
    const t = await montar({ lista: dup })
    const NOME = 'MK700020 · c001.ci · Celular'
    assert.equal(t.contador(), '2 produtos · 0 selecionados')
    await t.clicar(t.caixa(NOME))
    const caixas = [...t.el.querySelectorAll(`input[data-selecionar][aria-label="Selecionar ${NOME}"]`)]
    assert.equal(caixas.length, 2)
    assert.ok(caixas.every((x) => x.checked), 'as duas linhas do mesmo produto marcam juntas')
    assert.equal(t.contador(), '2 produtos · 1 selecionado')
    await t.clicar(t.lixeira())
    assert.deepEqual([...janelaSel().querySelectorAll('[data-lista-selecao] li')].map(texto), [`${NOME} — Sem lançamento.`])
    assert.deepEqual(servidor.estado.removerChamadas[0].ids, ['700020|c001.ci'])
    await t.clicar(janelaSel().querySelector('[data-acao="cancelar-selecao"]'))
    t.fim()
  }

  // A janela da lixeira não fica aberta por cima de uma lista que mudou: o relógio espera.
  assert.match(fonte, /if \(!janela\.value && !selecao\.janelaAcao && !selecao\.rodando && !loading\.value/)

  // ---------------------------------------------------------------- M-770: segue o cadastro de plataformas
  {
    const M770 = () => ({
      ...painel(false),
      items: [
        item({ pedido_bling: '1', pedido_marketplace: 'A1', plataforma: 'Mercado Livre', loja: 'ML Jlas 2', sku: 's1', produto: 'P1' }),
        item({ pedido_bling: '2', pedido_marketplace: 'A2', plataforma: 'mercadolivre', loja: 'Mercado Livre Fiore', sku: 's2', produto: 'P2' }),
        item({ pedido_bling: '3', pedido_marketplace: 'A3', plataforma: 'Temu', loja: 'Temu Loja X', sku: 's3', produto: 'P3' }),
        item({ pedido_bling: '4', pedido_marketplace: 'A4', plataforma: 'Shopee', loja: 'Shopee Teste', sku: 's4', produto: 'P4' }),
        item({ pedido_bling: '5', pedido_marketplace: 'A5', plataforma: 'Melhor Envio', loja: 'ME Conta', sku: 's5', produto: 'P5' }),
        item({ pedido_bling: '6', pedido_marketplace: 'A6', plataforma: 'TikTok Shop', loja: 'TikTok Shop Loja', sku: 's6', produto: 'P6' }),
        item({ pedido_bling: '7', pedido_marketplace: 'A7', plataforma: 'Shopee', loja: 'Temu Revenda', sku: 's7', produto: 'P7' }),
      ],
      total_pedidos: 7,
    })
    const t = await montar({ lista: M770 })
    const abas = () => [...t.el.querySelector('h1').nextElementSibling.querySelectorAll('button')].map(texto)
    // Todas e depois as do cadastro, na ordem dele, com o Nome; ML/Shopee/Amazon/TikTok sempre à vista;
    // Temu porque tem devolução; AliExpress (0) não; "Outras" só o não reconhecido (Melhor Envio).
    assert.deepEqual(abas(), ['Todas 7', 'ML 2', 'Shopee 2', 'Amazon 0', 'Temu 1', 'TikTok 1', 'Outras 1'])
    const celula = (n) => t.linha(n).querySelector('.line-clamp-2')
    // A coluna Conta sem o prefixo (os apelidos de antes + código e Nome do cadastro) e, em "Todas", o Nome embaixo.
    assert.equal(texto(celula('A1 · s1 · P1')), 'Jlas 2')
    assert.equal(texto(celula('A1 · s1 · P1').nextElementSibling), 'ML')
    assert.equal(texto(celula('A2 · s2 · P2')), 'Fiore')
    assert.equal(texto(celula('A3 · s3 · P3')), 'Loja X', 'plataforma nova também perde o prefixo')
    assert.equal(texto(celula('A3 · s3 · P3').nextElementSibling), 'Temu')
    assert.equal(texto(celula('A5 · s5 · P5')), 'ME Conta')
    assert.equal(texto(celula('A5 · s5 · P5').nextElementSibling), 'Melhor Envio', 'não reconhecida: o texto gravado')
    assert.equal(texto(celula('A6 · s6 · P6')), 'Loja', '"TikTok Shop" sai inteiro, como antes')
    assert.equal(texto(celula('A7 · s7 · P7')), 'Temu Revenda', 'conta da Shopee que começa com "Temu" não perde a palavra')
    // A aba Temu filtra pelo código.
    const aba = (nome) => [...t.el.querySelector('h1').nextElementSibling.querySelectorAll('button')].find((b) => texto(b).replace(/ \d+$/, '') === nome)
    await t.clicar(aba('Temu'))
    assert.equal(t.contador(), '1 produto · 0 selecionados')
    await t.clicar(aba('ML'))
    assert.equal(t.contador(), '2 produtos · 0 selecionados', '"Mercado Livre" e "mercadolivre" na aba ML')
    assert.equal(JSON.parse(localStorage.getItem('devolucoes-novo:filtros')).p, 'ml', 'guarda o código')
    await t.clicar(aba('Outras'))
    assert.equal(t.contador(), '1 produto · 0 selecionados')
    await t.clicar(aba('Todas'))
    // O Excel: o Nome do cadastro; não reconhecida, o texto gravado. M-1089: sem a coluna 'Bling',
    // Plataforma é a [2] e Conta a [3].
    let blob = null
    const criar = URL.createObjectURL
    URL.createObjectURL = (b) => { blob = b; return 'blob:teste' }
    window.HTMLAnchorElement.prototype.click = function () {}
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => (b.title || '').startsWith('Baixa as')))
    URL.createObjectURL = criar
    const csv = await blob.text()
    const linhaCsv = (pedido) => csv.split('\r\n').find((l) => l.includes(`"${pedido}"`)).split(';')
    assert.equal(linhaCsv('A1')[2], '"ML"')
    assert.equal(linhaCsv('A1')[3], '"Jlas 2"')
    assert.equal(linhaCsv('A3')[2], '"Temu"')
    assert.equal(linhaCsv('A5')[2], '"Melhor Envio"')
    // A janela: Nome no topo; o bloco Chamado recebe o MESMO valor de antes ("Mercado Livre").
    await t.clicar(t.linha('A1 · s1 · P1'))
    assert.ok(texto(t.el).includes('Jlas 2 · ML'), 'topo da janela com o Nome do cadastro')
    assert.equal(ATTRS_DOS_DUBLES.DevolucaoChamado?.plataforma, 'Mercado Livre', 'o bloco Chamado não muda')
    // Renomear no cadastro muda a aba sem publicar código.
    const antes = PLATAFORMAS_CADASTRO.value
    PLATAFORMAS_CADASTRO.value = antes.map((x) => (x.codigo === 'ml' ? { ...x, nome: 'Meli Renomeado' } : x))
    await esperar()
    assert.ok(abas().includes('Meli Renomeado 2'))
    PLATAFORMAS_CADASTRO.value = antes
    await esperar()
    t.fim()
  }
  // ---------------------------------------------------------------- M-1089 (Prévia 185): sem "Bling" e "Status Bling"
  {
    const M1089 = () => ({
      ...painel(false),
      items: [
        ...painel(false).items,
        // Balcão: sem nº da plataforma, a célula mostra o nº que o pedido já tem.
        item({ pedido_bling: '313800', pedido_marketplace: null, plataforma: null, loja: 'Balcão', sku: 'x9', produto: 'Fone', situacao_bling_nome: 'Atendido' }),
      ],
      total_pedidos: 4,
    })
    const t = await montar({ lista: M1089 })
    const cabecalho = [...t.el.querySelectorAll('thead tr:nth-child(2) th')].map(texto)
    assert.deepEqual(cabecalho.slice(0, 7), ['Data', 'Nº na plataforma', 'Conta', 'Cliente', 'SKU', 'Produto', 'Etapa'], 'a coluna Bling saiu')
    assert.ok(!cabecalho.includes('Bling') && !cabecalho.includes('Status Bling'), 'sem "Bling" e sem "Status Bling"')
    assert.equal(cabecalho[cabecalho.length - 2], 'Chamado', 'depois do Chamado vem a Obs. (o Status Bling saiu)')
    assert.doesNotMatch(texto(t.el), /Status Bling/, 'a faixa "Status Bling dos pedidos" saiu')
    assert.doesNotMatch(texto(t.el), /clique numa etiqueta/)
    // As larguras: cada <col> casa com uma coluna, e os grupos de cima somam o mesmo.
    const cols = t.el.querySelectorAll('colgroup col').length
    const grupos = [...t.el.querySelectorAll('thead tr:first-child th')].reduce((s, th) => s + Number(th.getAttribute('colspan') || 1), 0)
    assert.equal(cols, 18, '18 colunas sem custo (eram 20)')
    assert.equal(grupos, cols)
    assert.equal([...t.linha(MALA18).children].length, cols)
    assert.deepEqual([...t.el.querySelectorAll('thead tr:first-child th')].map((th) => th.getAttribute('colspan')), [null, '6', '5', '3', '3'])
    assert.match(t.el.querySelector('table').className, /min-w-\[1670px\]/)
    // A célula do nº: negrito na 1ª linha do pedido e apagada na 2ª; o balcão com o nº de hoje.
    const numero = (nome) => t.linha(nome).querySelector('[data-numero-pedido]')
    assert.equal(texto(numero(MALA18)), 'MK700001')
    assert.match(numero(MALA18).className, /font-bold/)
    assert.doesNotMatch(numero(MALA18).className, /text-muted-foreground/)
    assert.match(numero(MALA24).className, /text-muted-foreground/, '2ª linha do mesmo pedido apagada')
    assert.equal(texto(numero('313800 · x9 · Fone')), '313800', 'sem nº da plataforma: o nº de hoje')
    assert.doesNotMatch(texto(t.linha('313800 · x9 · Fone')), /Atendido/, 'a situação não aparece na linha')
    // O Excel: sem 'Bling' e sem 'Status Bling'; o balcão leva o nº de hoje em 'Nº na plataforma'.
    let blob = null
    const criar = URL.createObjectURL
    URL.createObjectURL = (b) => { blob = b; return 'blob:teste' }
    window.HTMLAnchorElement.prototype.click = function () {}
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => (b.title || '').startsWith('Baixa as')))
    URL.createObjectURL = criar
    const csv = (await blob.text()).replace(/^﻿/, '')
    const [cab, ...linhas] = csv.split('\r\n').map((l) => l.split(';').map((c) => c.replace(/^"|"$/g, '')))
    assert.deepEqual(cab.slice(0, 3), ['Data', 'Nº na plataforma', 'Plataforma'])
    assert.ok(!cab.includes('Bling') && !cab.includes('Status Bling'), 'o Excel sem as duas colunas')
    assert.equal(cab[cab.length - 1], 'Observação')
    assert.equal(cab[cab.length - 2], 'Chamado')
    assert.ok(linhas.every((l) => l.length === cab.length), 'cada linha com o mesmo nº de colunas do cabeçalho')
    assert.ok(linhas.some((l) => l[1] === '313800'), 'balcão: o nº de hoje na coluna do nº da plataforma')
    assert.ok(!csv.includes('Aguardando Devolução') && !csv.includes('Atendido'), 'a situação não vai pro Excel')
    t.fim()
  }
  // ---------------------------------------------------------------- M-1090 (Prévia 185): janela, avisos e lixeira com o nº da plataforma
  {
    const M1090 = () => ({
      ...painel(false),
      items: [
        ...painel(false).items,
        item({ pedido_bling: '313800', pedido_marketplace: null, plataforma: null, loja: 'Balcão', sku: 'x9', produto: 'Fone' }),
      ],
      total_pedidos: 4, pode_resolver: true, como_terminou: ['Perdimento'],
    })
    const t = await montar({ lista: M1090 })
    const base = servidor
    const DET = (pedido) => ({
      texto: TEXTO_D1, pedido_bling: pedido, situacao_bling_nome: 'Aguardando Devolução', tem_chamado: false, outras_decidem: false,
      pecas: [{ id: `D-${pedido}`, sku: 'b009.18', quantidade: 1, condicao_produto: 'Usado', manutencao: false }],
    })
    servidor = Object.assign(async (url, metodo, body) => {
      if (metodo === 'GET' && url === '/api/devolutions/situacoes-bling') return { items: [{ id: 83957, nome: 'Aguardando Devolução' }, { id: 9, nome: 'Atendido' }] }
      if (metodo === 'POST' && url === '/api/devolutions/pedido/700001/situacao-bling') return { situacao_nome: 'Atendido', via_desvio: true }
      if (metodo === 'POST' && url === '/api/devolucoes-painel/700001/resolver') return { situacao_bling_nome: 'Resolvido', via_desvio: true }
      if (metodo === 'GET' && url === '/api/devolucoes-painel?pedido=999') return { items: [] }
      if (metodo === 'POST' && url === '/api/devolutions/remover-lancamentos' && body.so_conferir) {
        return { detalhes: { [ID_LANCADA]: DET('700001'), '700002|c001.ci': DET('700002') }, recusados: [] }
      }
      return base(url, metodo, body)
    }, { estado: base.estado })
    const janelaGrande = () => t.$('[data-titulo-janela]')?.closest('.fixed')
    // Shopee: o símbolo + o nº da plataforma no título; o bloco Pedido sem "Pedido Bling".
    await t.clicar(t.linha(MALA18))
    const titulo = t.$('[data-titulo-janela]')
    assert.equal(texto(titulo), 'Devolução · MK700001 · Mala 18')
    const simbolo = titulo.querySelector('[data-duble-simbolo]')
    assert.ok(simbolo, 'com o símbolo da plataforma')
    assert.equal(simbolo.dataset.plataforma, 'shopee')
    assert.equal(simbolo.dataset.tamanho, '14')
    assert.ok(titulo.firstChild.textContent.startsWith('Devolução ·') && titulo.textContent.indexOf('MK700001') > titulo.textContent.indexOf('·'), 'o símbolo vem antes do nº')
    assert.equal(texto(t.$('[data-numero-janela]')), 'MK700001')
    assert.doesNotMatch(texto(janelaGrande()), /Pedido Bling/)
    assert.doesNotMatch(texto(janelaGrande()), /Bling/, 'a janela sem a palavra Bling')
    assert.match(texto(janelaGrande()), /Situação: /)
    assert.match(texto(janelaGrande()), /Nova situação/)
    assert.match(texto(janelaGrande()), /Situação atual: Aguardando Devolução/)
    // O bloco do lançamento recebe o pedido de hoje (rotas) e o texto dos avisos.
    assert.equal(ATTRS_DOS_DUBLES.DevolucaoLancar.pedido, '700001', 'a prop pedido não muda')
    assert.equal(ATTRS_DOS_DUBLES.DevolucaoLancar['pedido-texto'], 'Shopee MK700001')
    assert.equal(ATTRS_DOS_DUBLES.DevolucaoChamado.pedido, '700001', 'o bloco Chamado segue pelo pedido de hoje')
    // Mudar a situação: a pergunta e o aviso com o nome + nº; a rota segue pelo nº de hoje.
    const sel = [...janelaGrande().querySelectorAll('select')].find((x) => [...x.options].some((o) => o.value === '9'))
    await t.escolher(sel, '9')
    assert.equal(perguntas.at(-1), 'Mudar o pedido Shopee MK700001 para “Atendido”?')
    const aviso = avisos.find((a) => a.title === 'Pedido Shopee MK700001 → Atendido')
    assert.ok(aviso, 'aviso com o nome e o nº da plataforma')
    assert.deepEqual(aviso.lines, ['Só aceitou passando por Aguardando Devolução antes.'])
    assert.ok(chamadas.some((c) => c.metodo === 'POST' && c.url === '/api/devolutions/pedido/700001/situacao-bling'))
    // Resolver: o aviso com o nome + nº e a situação sem a palavra Bling.
    const como = [...janelaGrande().querySelectorAll('select')].find((x) => [...x.options].some((o) => o.value === 'Perdimento'))
    await t.escolher(como, 'Perdimento')
    await t.clicar([...janelaGrande().querySelectorAll('button')].find((b) => texto(b) === 'resolver'))
    const resolvido = avisos.find((a) => a.title === 'Pedido Shopee MK700001 resolvido')
    assert.ok(resolvido, 'aviso do Resolver com o nome e o nº da plataforma')
    assert.deepEqual(resolvido.lines, ['Situação: Resolvido (só aceitou passando por Aguardando Devolução)'])
    assert.ok(chamadas.some((c) => c.metodo === 'POST' && c.url === '/api/devolucoes-painel/700001/resolver'), 'a rota segue pelo nº de hoje')
    assert.ok(!avisos.some((a) => /Bling/.test(`${a.title} ${(a.lines || []).join(' ')}`)), 'nenhum aviso com a palavra Bling')
    // Balcão (sem nº da plataforma): o nº de hoje, sem símbolo.
    await t.clicar(t.linha('313800 · x9 · Fone'))
    assert.equal(texto(t.$('[data-titulo-janela]')), 'Devolução · 313800 · Fone')
    assert.equal(t.$('[data-titulo-janela] [data-duble-simbolo]'), null, 'sem símbolo')
    assert.equal(texto(t.$('[data-numero-janela]')), '313800', 'sem nº da plataforma: o de hoje')
    assert.equal(ATTRS_DOS_DUBLES.DevolucaoLancar['pedido-texto'], '313800')
    await t.clicar([...janelaGrande().querySelectorAll('button')].find((b) => /^fechar/.test(texto(b))))
    // Incluir com um número que não existe: a dica nova.
    respostaPrompt = '999'
    await t.clicar('[data-acao="incluir"]')
    assert.deepEqual(avisos.at(-1).lines, ['Confira o número do pedido na plataforma.'])
    assert.equal(t.$('[data-acao="incluir"]').title, 'Lançar a devolução de um pedido que não está na lista (digite o número do pedido na plataforma)')
    // Lixeira em lote com dois pedidos: o nº da plataforma de cada um.
    await t.clicar(t.caixa(MALA18))
    await t.clicar(t.caixa(CELULAR))
    await t.clicar(t.lixeira())
    const desfaz = texto(janelaSel().querySelector('[data-desfaz]'))
    assert.match(desfaz, /— pedidos MK700001, ML700002/)
    assert.doesNotMatch(desfaz, /\b70000[12]\b/, 'sem o nº de hoje')
    await t.clicar(janelaSel().querySelector('[data-acao="cancelar-selecao"]'))
    // O reabrir também avisa com o nome + nº (o pedido resolvido não está na lista de abertas).
    assert.match(fonte, /`Pedido \$\{pedidoTexto\(p\)\} voltou pra lista de abertas`/)
    assert.match(fonte, /'Tem lançamento sendo gravado \(pode demorar alguns segundos\)\.'/)
    t.fim()
  }
  // O filtro guardado aceita qualquer código do cadastro ('temu'), 'outras' e 'todas'; o resto não.
  for (const [p, esperado] of [['temu', 'Temu'], ['outras', 'Outras'], ['todas', 'Todas'], ['xyz', 'Todas']]) {
    const t = await montar({ filtroSalvo: { p, c: 'all', e: 'all' } })
    const ativa = [...t.el.querySelector('h1').nextElementSibling.querySelectorAll('button')].find((b) => b.className.includes('border-primary'))
    assert.equal(texto(ativa).replace(/ \d+$/, ''), esperado, p)
    t.fim()
  }

  // O servidor desenha com a reserva; depois de montar, as abas são redesenhadas (a :key muda), para a aba
  // marcada não ficar no lugar errado depois de reordenar o cadastro (a hidratação não acerta a classe).
  const fonteDev = ler('../pages/devolucoes.vue')
  // M-1089: a faixa da situação e as funções que só ela usava saíram (o recorte 'bling:' também).
  assert.doesNotMatch(fonteDev, /statusPills|SITUACAO_DOT|duasLinhas|'bling:'/)
  assert.match(fonteDev, /<div :key="montado \? 'abas' : 'abas-servidor'" class="flex flex-wrap gap-0\.5 text-xs font-semibold">\s*<button\s+v-for="t in PLATAFORMAS"/)
  assert.match(fonteDev, /onMounted\(\(\) => \{ montado\.value = true \}\)/)

  console.log('ok — Devoluções: seleção da M-566')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
