// Run from apps/web: node tests/chamados-selecao-lote.cjs
// M-564 (06/12/2026, pedido do dono, regra 18): Pós-venda › Chamados sem a lixeira no Raio-X e na
// conversa; caixinha na frente de cada linha; "+ Incluir" branco na barra depois do Atualizar (no
// lugar do "novo chamado"); à direita a peça comum da M-550 (Selecionar todos | lixeira | "73
// chamados · 0 selecionados" ×). A janela da lixeira junta os marcados por pedido — a nova situação
// no topo (vale para todos, sem padrão; a linha troca), uma linha por pedido com os chamados, a
// situação atual e os lançamentos de devolução com caixinha; o chamado sem pedido numa linha só
// dele — e o Excluir chama a rota nova UMA LINHA POR VEZ ("Excluindo 1 de 4…").
// M-821 (12/12/2026): o Raio-X virou a conversa (ChamadoConversa.vue), a Revisão saiu, as abas de
// plataforma viraram o Plataforma ▾ e o "Bling" da janela virou "pedido".
//
// Monta o ChamadosPainel.vue DE VERDADE num DOM do jsdom (com a peça de verdade e a conversa de
// verdade), com um servidor dublê (nenhum dado real, nada de rede). Os testes do pedido que dão
// para cobrir sem produção:
//  (a) sem lixeira na conversa e no histórico; caixinha por linha; a linha abre a conversa, a
//      caixinha, o copiar e o Msgs não;
//  (b) + Incluir abre a janela de hoje (a busca pelo pedido);
//  (c) marcar 2: a lixeira liga; × limpa; marcar 1 e trocar um filtro (Plataforma, Origem, Status): limpa;
//  (d) marcar 5 (2 do mesmo pedido, 1 de outro, 2 sem pedido): 4 linhas, uma com "2 chamados deste
//      pedido", 2 sem situação; Excluir só liga com a situação; Cancelar não muda nada;
//  (e) Excluir: "Excluindo 1 de 4…"; os 5 saem; uma chamada por linha (a situação uma vez por
//      pedido, cada lançamento uma vez);
//  (f) estorno recusado num pedido: sai só o sem pedido; os 2 do pedido seguem marcados, recusados
//      com o mesmo motivo e os passos; o erro de rede numa linha também é recusa (não some);
//  (g) Selecionar todos com Shopee: o contador e o × limpa;
//  (h) não administrador com a de excluir chamado: + Incluir e lixeira funcionam (sem a de excluir
//      lançamentos, as caixinhas dos lançamentos ficam desligadas); sem a de excluir chamado: as
//      caixinhas e a lixeira desligadas com a dica (o servidor recusa: tests/test_chamados_excluir_varios.py).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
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

// O mundo de cada montagem (o usuário, o servidor dublê e os avisos) — as auto-importações do Nuxt
// leem daqui.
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
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ replace: async () => {} }), // M-830: a aba do administrador vai para o endereço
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
const sel = requerer('~/composables/useSelecaoLote')

const nada = { render: () => null }
const STUBS = {
  Button: { props: ['disabled', 'size', 'variant', 'type'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) },
  NuxtLink: { props: ['to'], setup: (_p, { slots, attrs }) => () => Vue.h('a', attrs, slots.default?.()) },
  ChamadoServidor: nada, ChamadosIa: nada, InformarThreemaModal: nada, ObservacaoPopover: nada, AtendimentoIconePlataforma: nada,
  LayoutColunasMenu: nada, ChamadoConversa: Conversa, SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado,
  // M-1029: o símbolo da plataforma (o de verdade lê o cadastro): guarda o código
  PlataformaSimbolo: { props: ['plataforma', 'tamanho'], setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma }) },
}

// ---------------------------------------------------------------- o servidor dublê
const SITUACOES = ['Em aberto', 'Problemas', 'Resolvido', 'Perdimento', 'Cancelado']
function linhaChamado(id, o) {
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
const lancamento = (id, o = {}) => ({
  id, sku: 'zz-teste', produtos: 'produto de teste', condicao_produto: 'Usado', motivo_devolucao: 'Não recebido',
  data_devolvido_estoque: null, estoque_status: null, estoque_estornavel: false, estoque_mov_sku: null,
  estoque_mov_qty: null, marcado_padrao: true, manutencao: false, ...o,
})

// Os chamados e lançamentos de teste: 2 pedidos (A com 2 chamados, B com 1), 2 sem pedido e 1 do
// Mercado Livre. `falhar`: o pedido cujo estorno a "plataforma" recusa; `quebrar`: a linha cuja
// chamada cai (erro de rede).
function mundo({ user, falhar = null, quebrar = null } = {}) {
  const w = {
    user,
    toasts: [],
    chamados: [
      linhaChamado('c1', { pedido_bling: '900001', pedido_marketplace: 'MKT1', chamado: 'P1', conta: 'Teste A' }),
      linhaChamado('c2', { pedido_bling: '900001', pedido_marketplace: 'MKT1', chamado: 'P2', conta: 'Teste A' }),
      linhaChamado('c3', { pedido_bling: '900002', pedido_marketplace: 'MKT2', chamado: 'P3', conta: 'Teste B', origem: 'logistica' }),
      linhaChamado('c4', { pedido_marketplace: 'MKT4', chamado: 'P4', status_bling: null, status_bling_atual: null }),
      linhaChamado('c5', { status_bling: null, status_bling_atual: null }),
      linhaChamado('c6', { pedido_bling: '900003', chamado: 'P6', plataforma: 'mercado livre', conta: 'Teste ML' }),
    ],
    lancamentos: { 900001: [lancamento('dA')], 900002: [lancamento('dB', { marcado_padrao: false })], 900003: [] },
    situacao: {}, // pedido → [situações aplicadas]
    removidos: [], // lançamentos removidos (cada vez)
    chamadas: [], // [método, url, corpo]
    conferidos: [], // os ids de cada "só conferir"
    linhas: [], // o corpo de cada linha excluída
    pausa: null, // segura a próxima linha (andamento)
    falhar,
    quebrar,
  }
  const pode = (r, a) => user.role === 'admin' || user.permissions?.[r]?.[a] === true
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    if (url.startsWith('/api/chamados?')) {
      const q = new URLSearchParams(url.split('?')[1])
      const plat = q.get('plataforma')
      const items = w.chamados.filter((c) => !plat || c.plataforma === plat)
      const totais = {}
      for (const c of w.chamados) totais[c.plataforma] = (totais[c.plataforma] || 0) + 1
      return { items, total: items.length, limit: 100, offset: 0, plataformas: Object.keys(totais), plataforma_totais: totais, contas: [], pode_encerrar: user.role === 'admin' }
    }
    if (url === '/api/chamados/situacoes') return { nomes: SITUACOES }
    if (url === '/api/chamados/dias') throw recusa(404, 'not_found')
    if (url === '/api/chamados/atualizar' && metodo === 'POST') return { enfileirado: false, job_id: null, pedido_em: null, por: null, pode_atualizar_em: null }
    if (/^\/api\/chamados\/[^/]+\/mensagens$/.test(url)) return []
    if (/^\/api\/chamados\/[^/]+\/emails$/.test(url)) return { total: 0, ocultos: 0, itens: [] }
    if (url === '/api/chamados/excluir-varios' && metodo === 'POST') {
      if (!pode('chamados', 'delete')) throw recusa(403, { code: 'forbidden', resource: 'chamados', action: 'delete' })
      const b = opts.body
      if (b.so_conferir) {
        w.conferidos.push([...b.ids])
        const detalhes = {}
        const recusados = []
        for (const id of b.ids) {
          const c = w.chamados.find((x) => x.id === id)
          if (!c) { recusados.push({ id, nome: id, motivo: 'Chamado não encontrado (já tinha saído).' }); continue }
          const numero = (c.pedido_bling || '').trim()
          detalhes[id] = {
            chamado_id: id, pedido_bling: c.pedido_bling, plataforma: c.plataforma, status_bling_atual: c.status_bling_atual,
            exige_situacao: !!numero, abertura_enviada: false, pode_excluir_lancamentos: pode('devolucoes', 'delete'),
            lancamentos: numero ? (w.lancamentos[numero] || []) : [],
          }
        }
        return { detalhes, recusados }
      }
      w.linhas.push(JSON.parse(JSON.stringify(b)))
      if (w.pausa) { const p = w.pausa; w.pausa = null; await p.p }
      const chs = b.ids.map((id) => w.chamados.find((x) => x.id === id))
      if (chs.some((c) => !c)) {
        return { excluidos: [], recusados: b.ids.map((id) => ({ id, nome: id, motivo: 'Chamado não encontrado (já tinha saído).' })), notas: [] }
      }
      const numero = (chs[0].pedido_bling || '').trim()
      if (w.quebrar && w.quebrar === (numero || b.ids[0])) throw new Error('rede')
      // M-1026: o servidor prefere o nº do pedido na plataforma, com o Nome da plataforma
      const rotulo = { shopee: 'Shopee', 'mercado livre': 'ML' }
      const nome = (c) => `${c.pedido_marketplace ? `pedido ${[rotulo[c.plataforma], c.pedido_marketplace].filter(Boolean).join(' ')}` : c.pedido_bling ? `pedido ${c.pedido_bling}` : 'sem pedido'} · ${c.chamado ? `chamado ${c.chamado}` : 'chamado sem nº'}`
      const passos = []
      if (numero && b.situacao) {
        ;(w.situacao[numero] ||= []).push(b.situacao)
        passos.push(`situação do pedido já trocada para ${b.situacao}`)
      }
      if (w.falhar === numero) {
        const motivo = `O Bling recusou o estorno do estoque: o lançamento NÃO foi excluído · ${passos.join(' · ')}; o chamado ficou`
        return { excluidos: [], recusados: chs.map((c) => ({ id: c.id, nome: nome(c), motivo })), notas: [] }
      }
      for (const d of b.devolucoes) {
        w.removidos.push(d)
        w.lancamentos[numero] = (w.lancamentos[numero] || []).filter((x) => x.id !== d)
      }
      w.chamados = w.chamados.filter((c) => !b.ids.includes(c.id))
      const feito = [b.situacao && numero ? `situação do pedido → ${b.situacao}` : '', b.devolucoes.length ? `${b.devolucoes.length} lançamento removido` : ''].filter(Boolean).join(' · ')
      return { excluidos: b.ids, recusados: [], notas: feito ? chs.map((c) => ({ id: c.id, nome: nome(c), motivo: feito })) : [] }
    }
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const adiado = () => {
  let resolver
  const p = new Promise((r) => { resolver = r })
  return { p, resolver }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null

async function montar(w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Painel) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const linha = (id) => $(`#chamado-${id}`)
  const caixa = (id) => linha(id)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const marcados = () => $$('tbody tr[id^="chamado-"]').filter((tr) => tr.querySelector('input[data-selecionar]')?.checked).map((tr) => tr.id.slice(8))
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const escolher = async (seletor, valor) => {
    const s = typeof seletor === 'string' ? naJanela(seletor) : seletor
    assert.ok(s, `achou ${seletor}`)
    s.value = valor
    s.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  return {
    el, $, $$, clicar, linha, caixa, marcados, contador, escolher,
    conversaAberta: () => [...el.querySelectorAll('[data-conversa] span')].map(texto).find((t) => t.startsWith('Conversa ·')) || null,
    // os filtros da barra (o reka-ui é uma casca: as caixinhas dos menus ficam na página)
    filtro: (s) => el.querySelector(s),
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, ids) => { for (const id of ids) await t.clicar(t.caixa(id)) }

const ADMIN = { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} }
const EQUIPE = {
  id: 'u2', role: 'user', email: 'equipe@x',
  permissions: { chamados: { view: true, edit: true, delete: true }, devolucoes: { view: true, edit: true, delete: false } },
}
const SEM_EXCLUIR = {
  id: 'u3', role: 'user', email: 'equipe2@x',
  permissions: { chamados: { view: true, edit: true, delete: false }, devolucoes: { view: true, edit: true, delete: true } },
}

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  assert.doesNotMatch(fonteConversa, /Trash2|'excluir'|canDelete/, 'a conversa não tem a lixeira')
  assert.doesNotMatch(fontePainel, /openExcluir|confirmarExcluir|novo chamado<\/|\/excluir`/, 'a janela de um chamado e o "novo chamado" saíram')
  assert.match(fontePainel, /<SelecaoLoteCaixa :selecao="selecao" :item="row" \/>/)

  // (a) caixinha por linha; a linha abre a conversa; a caixinha, o copiar e o Msgs não;
  //     sem lixeira na conversa e no histórico.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.equal(t.$$('tbody tr[id^="chamado-"]').length, 6)
    for (const c of w.chamados) assert.ok(t.caixa(c.id), `caixinha na frente de ${c.id}`)
    assert.equal(t.$('thead tr:last-child th').getAttribute('aria-label'), 'Seleção', 'a 1ª coluna é a da caixinha')
    assert.equal(t.contador(), '6 chamados · 0 selecionados')
    await t.clicar(t.linha('c1').querySelector('td[data-coluna="conta"]'))
    assert.equal(t.conversaAberta(), 'Conversa · MKT1', 'a linha abre a conversa')
    assert.equal(document.querySelector('[title="excluir chamado e lançamentos"]'), null, 'sem lixeira na conversa')
    assert.ok(!t.$$('[data-icone="Trash2"]').some((i) => !i.closest('[data-selecao]')), 'nenhuma lixeira fora da barra')
    await t.clicar(t.caixa('c3'))
    assert.deepEqual(t.marcados(), ['c3'])
    assert.equal(t.conversaAberta(), 'Conversa · MKT1', 'a caixinha só marca: a conversa não trocou')
    globalThis.navigator.clipboard = { writeText: async () => {} }
    await t.clicar(t.linha('c3').querySelector('[data-acao="copiar-pedido"]'))
    assert.equal(t.conversaAberta(), 'Conversa · MKT1', 'o copiar não abre a conversa')
    assert.deepEqual(t.marcados(), ['c3'], 'nem mexe na seleção')
    // o histórico (pelo Msgs): sem a lixeira do chamado, e a conversa da direita fica
    await t.clicar(t.linha('c1').querySelector('[data-acao="msgs"]'))
    assert.ok(document.body.textContent.includes('Registrar'), 'o histórico abriu')
    assert.equal(t.conversaAberta(), 'Conversa · MKT1')
    assert.equal(document.querySelector('[title="excluir chamado e lançamentos"]'), null, 'sem lixeira no histórico')
    t.fechar()
  }

  // (b) + Incluir: branco, depois do Atualizar, abre a janela de hoje (a busca pelo pedido).
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da barra')
    assert.equal(texto(incluir), 'Incluir')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(texto(incluir.previousElementSibling), 'Atualizar', 'logo depois do Atualizar')
    assert.equal(t.$('input[placeholder="nº do pedido na plataforma (ex.: 2612162AWPSD54)"]'), null)
    await t.clicar(incluir)
    assert.ok(t.$('input[placeholder="nº do pedido na plataforma (ex.: 2612162AWPSD54)"]'), 'abre a busca pelo pedido de hoje')
    t.fechar()
  }

  // (c) marcar 2: lixeira liga; × limpa; marcar 1 e trocar um filtro (Plataforma ▾, Origem ▾,
  //     Status ▾): limpa; o Atualizar também limpa.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const lixeira = () => t.$('[data-acao="excluir-selecionados"]')
    assert.equal(lixeira().disabled, true, 'sem marcados, a lixeira fica desligada')
    await marcar(t, ['c1', 'c4'])
    assert.equal(t.contador(), '6 chamados · 2 selecionados')
    assert.equal(lixeira().disabled, false, 'a lixeira liga')
    assert.equal(lixeira().getAttribute('title'), 'Excluir selecionados')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.deepEqual(t.marcados(), [], 'o × limpa')
    for (const chip of [
      () => t.filtro('[data-plataforma="shopee"]'), // Plataforma ▾ (o c1 é da Shopee: segue à vista)
      () => t.filtro('[data-origem="vendas"]'), // Origem ▾ (desmarcar Vendas)
      () => t.filtro('[data-status="encerrado"]'), // Status ▾ (marcar Encerrado)
    ]) {
      await t.clicar(t.caixa('c1'))
      assert.deepEqual(t.marcados(), ['c1'])
      await t.clicar(chip())
      assert.deepEqual(t.marcados(), [], 'trocar o filtro limpa')
      assert.equal(t.contador().endsWith('· 0 selecionados'), true)
    }
    await t.clicar(t.filtro('[data-plataforma="all"]'))
    await t.clicar(t.caixa('c2'))
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.marcados(), [], 'o Atualizar limpa')
    t.fechar()
  }

  // (d) e (e): os 5 de teste (2 do pedido 900001, 1 do 900002, 2 sem pedido) — 4 linhas; Cancelar
  //     não muda nada; Excluir uma linha por vez.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await marcar(t, ['c1', 'c2', 'c3', 'c4', 'c5'])
    assert.equal(t.contador(), '6 chamados · 5 selecionados')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(w.conferidos, [['c1', 'c2', 'c3', 'c4', 'c5']], 'a prévia de hoje de cada um, pelo "só conferir"')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir chamados selecionados')
    assert.match(texto(naJanela('[data-texto="frase"]')), /^5 chamados em 4 linhas \(uma por pedido\)\./)
    const linhas = [...janela().querySelectorAll('[data-linha-exclusao]')]
    assert.deepEqual(linhas.map((l) => l.dataset.linhaExclusao), ['pedido:900001', 'pedido:900002', 'chamado:c4', 'chamado:c5'])
    assert.equal(texto(linhas[0].querySelector('[data-aviso="mesmo-pedido"]')), '2 chamados deste pedido')
    assert.equal(linhas.filter((l) => l.querySelector('[data-aviso="mesmo-pedido"]')).length, 1)
    // M-1029 (Prévia 180): o título com símbolo + nº do pedido na plataforma (sai o do Bling) e o
    // subtítulo sem a plataforma em maiúsculas
    assert.equal(texto(linhas[0].querySelector('[data-titulo-linha]')), 'MKT1')
    assert.equal(linhas[0].querySelector('[data-titulo-linha] [data-simbolo]').dataset.simbolo, 'shopee')
    assert.doesNotMatch(texto(linhas[0]), /900001|SHOPEE/)
    assert.match(texto(linhas[0]), /Teste A · produto de teste/)
    assert.match(texto(linhas[0]), /Chamados: P1, P2/)
    assert.match(texto(linhas[0]), /Situação do pedido:\s*Problemas\s*→/)
    assert.equal(linhas.filter((l) => l.querySelector('[data-sem-situacao]')).length, 2, '2 sem situação')
    assert.equal(texto(linhas[2].querySelector('[data-titulo-linha]')), 'Sem pedido no sistema · MKT4')
    assert.equal(linhas[2].querySelector('[data-titulo-linha] [data-simbolo]').dataset.simbolo, 'shopee')
    assert.match(texto(linhas[2]), /Sem pedido no sistema: sem situação nem lançamentos\./)
    assert.equal(texto(linhas[3].querySelector('[data-titulo-linha]')), 'Sem pedido')
    assert.doesNotMatch(texto(janela()), /Bling/, 'a janela fala "pedido", não "Bling" (M-821)')
    assert.equal(linhas[2].querySelector('[data-lancamento]'), null, 'sem pedido: sem lançamentos')
    assert.equal(linhas[3].querySelector('select'), null, 'sem pedido: sem situação')
    // os lançamentos, com caixinha e o padrão de hoje (o que abre chamado vem marcado)
    assert.equal(linhas[0].querySelector('[data-lancamento="dA"] input').checked, true)
    assert.equal(linhas[1].querySelector('[data-lancamento="dB"] input').checked, false)
    // as situações do topo: as de fechamento da Logística primeiro, depois as outras (sem padrão)
    const topo = naJanela('[data-situacao-topo]')
    assert.equal(topo.value, '', 'sem padrão')
    assert.deepEqual([...topo.options].map((o) => o.textContent.trim()), ['escolha…', 'Resolvido', 'Perdimento', '──────', 'Em aberto', 'Problemas', 'Cancelado'])
    const botao = () => naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(botao().disabled, true, 'Excluir desligado sem a situação')
    // a troca numa linha só não basta: a outra linha com pedido também precisa
    await t.escolher(linhas[1].querySelector('[data-situacao-linha]'), 'Perdimento')
    assert.equal(botao().disabled, true)
    await t.escolher('[data-situacao-topo]', 'Resolvido')
    assert.equal(botao().disabled, false, 'com a situação, Excluir liga')
    assert.match(texto(linhas[0].querySelector('[data-situacao-linha] option')), /Resolvido \(a do topo\)/)
    // Cancelar não muda nada
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(w.linhas, [], 'nenhuma linha foi ao servidor')
    assert.deepEqual(t.marcados(), ['c1', 'c2', 'c3', 'c4', 'c5'], 'seguem marcados')
    assert.equal(w.chamados.length, 6)

    // (e) de novo: a janela nova vem zerada; dB marcado à mão; a linha B troca para Perdimento.
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(naJanela('[data-situacao-topo]').value, '', 'a janela nova vem sem situação')
    await t.escolher('[data-situacao-topo]', 'Resolvido')
    const l2 = janela().querySelector('[data-linha-exclusao="pedido:900002"]')
    await t.escolher(l2.querySelector('[data-situacao-linha]'), 'Perdimento')
    await t.clicar(l2.querySelector('[data-lancamento="dB"] input'))
    w.pausa = adiado()
    const pausa = w.pausa
    botao().click()
    await esperar()
    assert.equal(texto(botao()), 'Excluindo 1 de 4…', 'o andamento conta as linhas da janela')
    pausa.resolver()
    await esperar()
    assert.equal(janela(), null)
    assert.equal(texto(t.$('[data-texto="resultado"]')), '5 excluídos.')
    assert.match(texto(t.$('[data-lista-notas]')), /pedido Shopee MKT1 · chamado P1: situação do pedido → Resolvido · 1 lançamento removido/)
    // uma chamada por linha; a situação uma vez por pedido; cada lançamento uma vez
    assert.deepEqual(w.linhas.map((b) => b.ids), [['c1', 'c2'], ['c3'], ['c4'], ['c5']])
    assert.deepEqual(w.linhas.map((b) => b.situacao), ['Resolvido', 'Perdimento', null, null])
    assert.deepEqual(w.linhas.map((b) => b.devolucoes), [['dA'], ['dB'], [], []])
    assert.deepEqual(w.linhas.map((b) => b.confirmados), [['c1', 'c2'], ['c3'], ['c4'], ['c5']], 'a prévia de cada um foi mostrada')
    assert.deepEqual(w.situacao, { 900001: ['Resolvido'], 900002: ['Perdimento'] })
    assert.deepEqual(w.removidos, ['dA', 'dB'])
    assert.deepEqual(w.chamados.map((c) => c.id), ['c6'])
    assert.deepEqual(t.$$('tbody tr[id^="chamado-"]').map((tr) => tr.id), ['chamado-c6'], 'a lista foi relida')
    assert.deepEqual(t.marcados(), [])
    assert.equal(t.contador(), '1 chamado · 0 selecionados')
    t.fechar()
  }

  // (f) estorno recusado no pedido 900001: sai só o sem pedido; os 2 do pedido seguem marcados,
  //     recusados com o mesmo motivo e os passos.
  {
    const w = mundo({ user: ADMIN, falhar: '900001' })
    const t = await montar(w)
    await marcar(t, ['c1', 'c2', 'c5'])
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(janela().querySelectorAll('[data-linha-exclusao]').length, 2)
    await t.escolher('[data-situacao-topo]', 'Resolvido')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluído; 2 recusados:')
    const recusados = t.$$('[data-lista-recusados] li').map(texto)
    assert.equal(recusados.length, 2)
    const motivos = new Set(recusados.map((r) => r.replace(/^pedido Shopee MKT1 · chamado P[12]: /, '')))
    assert.equal(motivos.size, 1, 'o mesmo motivo nos 2')
    assert.match([...motivos][0], /NÃO foi excluído · situação do pedido já trocada para Resolvido; o chamado ficou$/)
    assert.deepEqual(t.marcados(), ['c1', 'c2'], 'os 2 do pedido seguem marcados')
    assert.deepEqual(w.chamados.map((c) => c.id), ['c1', 'c2', 'c3', 'c4', 'c6'], 'só o sem pedido saiu')
    t.fechar()
  }
  // O erro de rede numa linha é recusa (os chamados dela seguem marcados); as outras linhas seguem.
  {
    const w = mundo({ user: ADMIN, quebrar: '900002' })
    const t = await montar(w)
    await marcar(t, ['c3', 'c5'])
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.escolher('[data-situacao-topo]', 'Resolvido')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluído; 1 recusado:')
    assert.equal(texto(t.$('[data-lista-recusados] li')), `pedido Shopee MKT2 · chamado P3: ${sel.MOTIVO_FALHA_LOTE}`)
    assert.deepEqual(t.marcados(), ['c3'])
    assert.deepEqual(w.linhas.map((b) => b.ids), [['c3'], ['c5']])
    t.fechar()
  }

  // (g) Selecionar todos com Shopee: o contador e o × limpa.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar(t.filtro('[data-plataforma="shopee"]'))
    assert.equal(t.$$('tbody tr[id^="chamado-"]').length, 5)
    assert.equal(t.contador(), '5 chamados · 0 selecionados')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '5 chamados · 5 selecionados')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '5 chamados · 0 selecionados')
    assert.deepEqual(w.linhas, [])
    assert.equal(w.conferidos.length, 0)
    // com um filtro da página (Status sem Humano), o total é o das linhas à vista
    await t.clicar(t.filtro('[data-status="humano"]'))
    assert.equal(t.contador(), '0 chamados · 0 selecionados')
    t.fechar()
  }

  // (h) não administrador com a de excluir chamado: + Incluir e lixeira funcionam; sem a de excluir
  //     lançamentos, os lançamentos ficam (caixinhas desligadas, nada vai).
  {
    const w = mundo({ user: EQUIPE })
    const t = await montar(w)
    assert.equal(t.$('[data-acao="incluir"]').disabled, false)
    await marcar(t, ['c1'])
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, false)
    await t.clicar('[data-acao="excluir-selecionados"]')
    const l1 = janela().querySelector('[data-linha-exclusao="pedido:900001"]')
    assert.match(texto(l1), /sem permissão pra excluir lançamentos/)
    assert.equal(l1.querySelector('[data-lancamento="dA"] input').disabled, true)
    assert.equal(l1.querySelector('[data-lancamento="dA"] input').checked, false, 'sem a permissão, nada vem marcado')
    await t.escolher('[data-situacao-topo]', 'Resolvido')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluído.')
    assert.deepEqual(w.linhas.map((b) => b.devolucoes), [[]], 'os lançamentos ficaram')
    t.fechar()
  }
  // Sem a de excluir chamado: caixinhas e lixeira desligadas, com a dica; + Incluir segue a de editar.
  {
    const w = mundo({ user: SEM_EXCLUIR })
    const t = await montar(w)
    assert.equal(t.$('[data-acao="incluir"]').disabled, false)
    assert.equal(t.caixa('c1').disabled, true)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').getAttribute('title'), 'Sem permissão para excluir chamados')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    t.fechar()
  }
  // Só ver (sem editar): + Incluir desligado, como o "novo chamado" de hoje.
  {
    const w = mundo({ user: { id: 'u4', role: 'user', email: 'v@x', permissions: { chamados: { view: true } } } })
    const t = await montar(w)
    assert.equal(t.$('[data-acao="incluir"]').disabled, true)
    t.fechar()
  }

  // A prévia que não carregou num chamado: a linha mostra o motivo; sem a prévia, os lançamentos
  // ficam (como a janela de hoje: só o chamado e a situação).
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await marcar(t, ['c1', 'c2'])
    w.chamados = w.chamados.filter((c) => c.id !== 'c2') // saiu por outro caminho
    await t.clicar('[data-acao="excluir-selecionados"]')
    const l1 = janela().querySelector('[data-linha-exclusao="pedido:900001"]')
    assert.match(texto(l1.querySelector('[data-aviso="previa-falhou"]')), /^pedido Shopee MKT1 · chamado P2: Chamado não encontrado \(já tinha saído\)\.$/)
    assert.match(texto(l1), /sem a prévia, os lançamentos ficam/)
    assert.equal(l1.querySelector('[data-lancamento="dA"] input').disabled, true)
    await t.escolher('[data-situacao-topo]', 'Resolvido')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.linhas.map((b) => [b.ids, b.devolucoes, b.confirmados]), [[['c1', 'c2'], [], ['c1']]])
    t.fechar()
  }

  console.log('chamados-selecao-lote: ok')
})().catch((err) => {
  console.error(err)
  process.exit(1)
})
