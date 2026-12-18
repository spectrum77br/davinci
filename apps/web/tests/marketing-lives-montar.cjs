// Monta a tela de VERDADE de Marketing › Lives (components/MarketingLives.vue, compilada) num DOM do
// jsdom, com as peças de verdade (SelecaoLote*, LayoutColunasMenu, AtendimentoCaixaFiltroBotao) e
// um DUBLÊ do servidor: nenhuma rede, nenhuma live real (só lives de mentira). Para
// tests/marketing-lives-lote-m562.cjs e tests/marketing-lives-tabela-m998.cjs. Sozinho não testa
// nada.
//
// A recarga sozinha de 30 s é o relógio de mentira (`tique()`); os menus (reka-ui) ficam sempre
// abertos (as caixinhas dos filtros e do Layout ficam no DOM para clicar).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.exemplo/' })
for (const nome of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'localStorage']) {
  Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// Os menus (reka-ui): sempre abertos, com os atributos do conteúdo.
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const conteudo = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', attrs, slots.default?.()) }
const reka = { PopoverRoot: passa, PopoverTrigger: passa, PopoverPortal: passa, PopoverContent: conteudo }
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === 'reka-ui') return reka
  if (/^~\/assets\//.test(nome)) return {}
  const m = /^~\/(lib|composables|utils)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    libs.set(nome, exp)
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
  }
  return libs.get(nome)
}

// As globais do Nuxt que a tela usa (auto-import), trocadas a cada montagem.
const G = {}
const NOMES_GLOBAIS = ['useApi', 'useToasts', 'useCan', 'useAuthStore']
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...NOMES_GLOBAIS, transpile(s.content))(
    requerer, mod, mod.exports, ...NOMES_GLOBAIS.map((n) => (...a) => G[n](...a)),
  )
  return { comp: mod.exports.default, fonte, descriptor }
}
// O símbolo da plataforma (o de verdade lê o cadastro de plataformas): um <i> com o código.
const PlataformaSimbolo = Vue.defineComponent({
  props: { plataforma: String, tamanho: Number, decorativo: Boolean },
  setup: (p) => () => Vue.h('i', { 'data-simbolo': p.plataforma, 'data-tamanho': p.tamanho }),
})
const PECAS = {
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue').comp,
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue').comp,
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue').comp,
  LayoutColunasMenu: componente('../components/LayoutColunasMenu.vue').comp,
  AtendimentoCaixaFiltroBotao: componente('../components/AtendimentoCaixaFiltroBotao.vue').comp,
  PlataformaSimbolo,
}
const TELA = componente('../components/MarketingLives.vue')

// ═══════════════════════════════════════════════ o dublê do servidor
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const uuid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
const quando = (n) => new Date(Date.UTC(2026, 10, 3, 20, 0) + n * 3600000).toISOString()
const LOJAS = [
  { id: uuid(900001), nome: 'Loja TikTok de mentira', plataforma: 'tiktok' },
  { id: uuid(900002), nome: 'Loja Shopee de mentira', plataforma: 'shopee' },
]
// M-1034: os usuários ativos (GET /api/marketing/lives/usuarios, A–Z) e quem está logado (EU).
const USUARIOS = [
  { id: uuid(700001), nome: 'Ana de mentira' },
  { id: uuid(700002), nome: 'Bia de mentira' },
  { id: uuid(700003), nome: 'Eu de mentira' },
  { id: uuid(700004), nome: 'Pessoa de mentira' },
]
const EU = USUARIOS[2]
const PRODUTOS = [
  { codigo: 'zz082', descricao: 'Mala de mentira azul 20' },
  { codigo: 'zz017', descricao: 'Mala de mentira preta 24' },
  { codigo: 'zz030', descricao: 'Nécessaire de mentira' },
]
function live(n, status, extra = {}) {
  const gravou = status === 'gravada' || status === 'gravando'
  return {
    id: uuid(n), plataforma: 'tiktok', link: `https://www.tiktok.com/@mentira${n}/live`,
    integration_id: LOJAS[0].id, loja: LOJAS[0].nome, produtos: 'Mala ABS 28', observacao: null, status,
    titulo: gravou ? `Live de mentira ${n}` : null, canal: gravou ? `mentira${n}` : null, sala_id: null,
    inicio_em: gravou ? quando(n) : null, fim_em: status === 'gravada' ? quando(n + 1) : null,
    duracao_s: status === 'gravada' ? 3600 : null, arquivo: gravou ? `/Users/mentira/lives/${n}.ts` : null,
    tamanho_bytes: status === 'gravada' ? 123456789 : null,
    metricas: gravou ? { espectadores_pico: 80 + n, curtidas: 10, comentarios: 2, serie: [[0, 5, 0], [60, 9, 0]] } : null,
    erro: null, robo_visto_em: gravou ? quando(n + 1) : null, created_at: quando(n - 2), created_by: USUARIOS[3].id, created_by_nome: 'Pessoa de mentira',
    link_mega: null, produtos_codigos: [], produtos_lista: [],
    da_plataforma: gravou ? ['inicio_em', ...(status === 'gravada' ? ['fim_em', 'duracao_s'] : [])] : [],
    ...extra,
  }
}
// O servidor de mentira segue as regras da M-997 que a tela precisa ver: o travado não muda (409),
// o PATCH muda só o que veio, os números à mão vão para `metricas`.
function dubleServidor({ lives = Array.from({ length: 7 }, (_, i) => live(i + 1, 'gravada')), recusarLote = null, produtosFora = false } = {}) {
  let seq = 800000
  const banco = { lives: lives.map((l) => structuredClone(l)), produtosFora }
  const calls = []
  const descricao = (c) => PRODUTOS.find((p) => p.codigo === c)?.descricao ?? c
  function aplicar(l, b) {
    for (const k of ['link_mega', 'inicio_em', 'fim_em', 'espectadores_media', 'total_espectadores', 'seguidores_ganhos']) {
      if (!(k in b)) continue
      if ((l.da_plataforma || []).includes(k)) throw erro(409, { code: k === 'link_mega' ? 'veio_do_gravador' : 'veio_da_plataforma', campo: k })
      if (['inicio_em', 'fim_em', 'link_mega'].includes(k)) l[k] = b[k] == null ? null : k === 'link_mega' ? b[k] : new Date(`${b[k]}-03:00`).toISOString()
      else l.metricas = { ...(l.metricas || {}), [k]: b[k] }
    }
    if ('produtos_codigos' in b) {
      l.produtos_codigos = [...b.produtos_codigos]
      l.produtos_lista = b.produtos_codigos.map((c) => ({ codigo: c, descricao: descricao(c) }))
    }
    for (const k of ['link', 'observacao']) if (k in b) l[k] = b[k] || null
    // M-1034: o Usuário escolhido vira o created_by (o servidor devolve o nome).
    if ('usuario_id' in b) {
      const u = USUARIOS.find((x) => x.id === b.usuario_id)
      if (!u) throw erro(422, { code: 'usuario_invalido' })
      l.created_by = u.id
      l.created_by_nome = u.nome
    }
    if ('integration_id' in b) {
      l.integration_id = b.integration_id
      l.loja = LOJAS.find((x) => x.id === b.integration_id)?.nome ?? null
    }
  }
  const api = async (url, opts = {}) => {
    const method = opts.method || 'GET'
    calls.push({ url, method, body: opts.body ? structuredClone(opts.body) : undefined, query: opts.query ? { ...opts.query } : undefined })
    if (method === 'GET' && url === '/api/marketing/lives') {
      return [...banco.lives].sort((a, b) => b.created_at.localeCompare(a.created_at)).map((l) => structuredClone(l))
    }
    if (method === 'GET' && url === '/api/marketing/lives/lojas') return structuredClone(LOJAS)
    if (method === 'GET' && url === '/api/marketing/lives/usuarios') return structuredClone(USUARIOS)
    if (method === 'GET' && url === '/api/marketing/lives/produtos') {
      if (banco.produtosFora) throw erro(503, { code: 'estoque_fora_do_ar' })
      const q = String(opts.query?.q || '').toLowerCase()
      return PRODUTOS.filter((p) => `${p.descricao} ${p.codigo}`.toLowerCase().includes(q)).slice(0, 8)
    }
    if (method === 'POST' && url === '/api/marketing/lives') {
      const b = opts.body
      const plataforma = /tiktok\.com/.test(b.link) ? 'tiktok' : 'shopee'
      const l = {
        ...live(++seq, 'aguardando'), plataforma, link: b.link, integration_id: null, loja: null,
        produtos: null, observacao: null, created_at: new Date(Date.UTC(2026, 11, 7, 12) + seq).toISOString(),
        created_by: EU.id, created_by_nome: EU.nome,
      }
      aplicar(l, b)
      banco.lives.push(l)
      return structuredClone(l)
    }
    let m = /^\/api\/marketing\/lives\/([^/]+)$/.exec(url)
    if (m && method === 'PATCH') {
      const l = banco.lives.find((x) => x.id === m[1])
      if (!l) throw erro(404, { code: 'live_nao_encontrada' })
      const copia = structuredClone(l)
      aplicar(copia, opts.body)
      Object.assign(l, copia)
      return structuredClone(l)
    }
    m = /^\/api\/marketing\/lives\/([^/]+)\/regravar$/.exec(url)
    if (m && method === 'POST') {
      const l = banco.lives.find((x) => x.id === m[1])
      if (!l || l.status !== 'erro') throw erro(409, { code: 'live_nao_deu_erro' })
      Object.assign(l, { status: 'aguardando', erro: null })
      return structuredClone(l)
    }
    if (url === '/api/marketing/lives/excluir-varios' && method === 'POST') {
      if (recusarLote) throw recusarLote
      assert.equal(opts.body.so_conferir, undefined, 'a tela não pede o "só conferir"')
      assert.deepEqual(opts.body.confirmados, [], 'nada vai como confirmado (sem detalhe por item)')
      assert.deepEqual(opts.body.vistos, {}, 'nenhum detalhe visto')
      const excluidos = []
      const recusados = []
      for (const id of opts.body.ids) {
        const l = banco.lives.find((x) => x.id === id)
        if (!l) recusados.push({ id, nome: id, motivo: 'Live não encontrada.' })
        else if (l.status === 'gravada' || l.status === 'gravando') recusados.push({ id, nome: l.titulo, motivo: `Live ${l.status} não sai.` })
        else {
          banco.lives = banco.lives.filter((x) => x.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    throw new Error(`chamada inesperada: ${method} ${url}`)
  }
  return { api, calls, banco }
}

// ═══════════════════════════════════════════════ a montagem
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

// A recarga sozinha de 30 s: o relógio de mentira guarda o que a tela agendou.
const relogios = []
globalThis.setInterval = (fn, ms) => { relogios.push({ fn, ms, vivo: true }); return relogios.length }
globalThis.clearInterval = (id) => { if (relogios[id - 1]) relogios[id - 1].vivo = false }

function montar({ servidor = dubleServidor(), pode = { criativos: true, lives: false } } = {}) {
  const avisos = []
  G.useApi = () => ({ api: servidor.api })
  G.useToasts = () => Object.fromEntries(['success', 'error', 'warning', 'info'].map((k) => [k, (...a) => avisos.push([k, ...a])]))
  G.useAuthStore = () => ({ user: { id: EU.id, name: EU.nome, role: 'user' } })
  G.useCan = (recurso, acao) => Vue.computed(() => acao === 'edit' && ((recurso === 'marketing_criativos' && pode.criativos) || (recurso === 'marketing_lives' && pode.lives)))

  const el = document.createElement('div')
  document.body.appendChild(el)
  // O link "Abrir" abre outra aba no navegador; aqui, só não navega.
  el.addEventListener('click', (e) => { if (e.target.closest?.('a')) e.preventDefault() }, true)
  const antes = relogios.length
  const app = Vue.createApp(TELA.comp)
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  app.mount(el)

  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (no, valor, evento = 'input') => {
    if (typeof no === 'string') no = $(no) || document.querySelector(no)
    assert.ok(no, 'achou o campo')
    no.value = valor
    no.dispatchEvent(new window.Event(evento, { bubbles: true }))
    await esperar()
  }
  const linhas = () => $$('tbody tr[data-live]')
  const linha = (id) => $(`tbody tr[data-live="${id}"]`)
  const caixa = (id) => linha(id)?.querySelector('input[data-selecionar]')
  const marcadas = () => linhas().filter((c) => c.querySelector('input[data-selecionar]')?.checked).map((c) => c.dataset.live)
  const contador = () => texto($('[data-contador]')).replace(/\s*×$/, '')
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const linhasDaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') || [])].map(texto)
  const excluir = () => naJanela('[data-acao="confirmar-selecao"]')
  const edicao = () => document.querySelector('[data-janela="live"] section[role="dialog"]')
  const tituloEdicao = () => texto(edicao()?.querySelector('#live-titulo'))
  const campo = (c) => edicao()?.querySelector(`[data-campo="${c}"]`)
  const salvar = async () => clicar(edicao().querySelector('[data-acao="salvar"]'))
  const fecharEdicao = async () => clicar(edicao().querySelector('[data-acao="cancelar"]'))
  const cabecalhos = () => $$('thead th').map(texto).slice(1)
  const celula = (id, c) => linha(id)?.querySelector(`[data-celula="${c}"]`)
  const posts = () => servidor.calls.filter((c) => c.url === '/api/marketing/lives/excluir-varios')
  const leituras = () => servidor.calls.filter((c) => c.method === 'GET' && c.url === '/api/marketing/lives').length
  // A recarga sozinha de 30 s (o relógio que a tela agendou, uma vez).
  const tique = async () => {
    const r = relogios.slice(antes).filter((x) => x.vivo)
    assert.equal(r.length, 1, 'um relógio da tela')
    assert.equal(r[0].ms, 30000, 'a cada 30 s')
    r[0].fn()
    await esperar()
  }
  return {
    el, $, $$, clicar, digitar, linhas, linha, caixa, marcadas, contador, lixeira, janela, naJanela,
    linhasDaJanela, excluir, edicao, tituloEdicao, campo, salvar, fecharEdicao, cabecalhos, celula, posts, leituras, tique, servidor, avisos,
    fechar: () => { app.unmount(); el.remove() },
  }
}

module.exports = { Vue, window, TELA, LOJAS, PRODUTOS, USUARIOS, EU, uuid, quando, live, erro, dubleServidor, montar, esperar, texto }
