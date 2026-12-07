// Run from apps/web: node tests/atendimento-lote-m563.cjs
// M-563 (06/12/2026, pedido do dono, regra 18): Atendimento › Respostas prontas e Manual do agente
// (regras) incluem e excluem como Estoque › Produtos, pela peça comum da M-550. Saem o lápis, a
// lixeira da linha e o "nova resposta"/"nova regra"; ficam o ativar/desativar (e o desativar na
// equipe) e o "+ regra" de cada assunto. Na barra, depois do atualizar/"recarregar o manual",
// "+ Incluir" (o formulário de hoje); à direita, Selecionar todos | lixeira | "55 respostas · 0
// selecionadas" ×. A lixeira exclui as marcadas uma por uma pelo DELETE de hoje (sem rota nova).
//
// Monta os componentes DE VERDADE num DOM do jsdom (com a peça de verdade), com um servidor dublê
// (nenhuma resposta ou regra real, nada de rede). Os testes do pedido:
//  (a) Respostas: "+ Incluir" cria "TESTE padrão 1" e "2" com "ativa" desmarcada: "57 respostas";
//      marcar as 2: "· 2 selecionadas"; janela com a linha cinza e o aviso; Excluir: "2 excluídas"
//      e 55;
//  (b) Regras: as 2 criadas pelo servidor já desativadas ("TESTE padrão — nunca usar"); "+ Incluir"
//      só abre e cancela; 51 → 49 (a tela lista só as regras por assunto: as 16 de segurança e as
//      4 de estilo ficam no banco, fora da tela); janela "0 regras ativas", sem a frase de
//      segurança;
//  (c) Cancelar não apaga nada; (d) sem marcadas, lixeira desligada; "×" limpa;
//  (e) busca "TESTE padrão": "Selecionar todos" marca só as 2; apagar a busca limpa;
//  (f) a linha abre a edição; a caixinha, o ativar/desativar e o desativar na equipe não (com
//      outro formulário aberto e escrito, pergunta antes de largar);
//  (g) sem lixeira e lápis nas linhas; "nova resposta"/"nova regra" sumiram; Fatos sem caixinha.
// E a exclusão de várias: válidas + recusadas (a recusada segue marcada, com a identificação e o
// motivo), sem rede, o limite de 1.000 e sem permissão (caixinhas e lixeira desligadas, "Sem
// permissão para excluir"; na equipe, só as linhas dela).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/atendimento' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Document', 'ShadowRoot', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
window.HTMLElement.prototype.scrollIntoView = function () {}
window.matchMedia = () => ({ matches: true })
// O confirm() do navegador: a exclusão não pergunta mais por ele (a janela da peça pergunta); só
// o "largar o formulário aberto" ao clicar em outra linha. Cada montagem diz a resposta.
globalThis.confirm = (msg) => {
  G.confirms.push(msg)
  if (G.confirmar === undefined) throw new Error(`confirm() inesperado: ${msg}`)
  return G.confirmar
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const cache = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (cache.has(nome)) return cache.get(nome)
  let exp
  const c = /^~\/composables\/(.+)$/.exec(nome)
  const v = /^~\/components\/(.+\.vue)$/.exec(nome)
  if (c) {
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(ler(`../composables/${c[1]}.ts`)))(requerer, mod, mod.exports)
    exp = mod.exports
  } else if (v) {
    // Só o <script> comum (as funções e os tipos exportados).
    const { descriptor } = parse(ler(`../components/${v[1]}`), { filename: v[1] })
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
    exp = mod.exports
  } else {
    return require(nome)
  }
  cache.set(nome, exp)
  return exp
}

// O mundo de cada montagem (o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
  onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount,
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useToasts: () => ({ error: (t, l) => G.toasts.push(['erro', t, l]), success: (t) => G.toasts.push(['ok', t]), warning() {}, info() {} }),
  useIsAdmin: () => Vue.computed(() => true),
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
const { comp: Modelos, fonte: fonteModelos } = componente('../components/AtendimentoModelos.vue')
const { comp: Manual, fonte: fonteManual } = componente('../components/AtendimentoManual.vue')
const { comp: ManualForm } = componente('../components/AtendimentoManualForm.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')
const M = requerer('~/components/AtendimentoManual.vue')

const STUBS = {
  Button: {
    props: ['disabled', 'size', 'variant'],
    setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled || undefined }, slots.default?.()),
  },
  AtendimentoManualForm: ManualForm,
  SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado,
}

const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const semRede = () => Object.assign(new Error('[DELETE] <no response> Failed to fetch'), { statusCode: undefined })
const PRONTA_DE_TODOS = { code: 'resposta_de_todos_so_admin', detail: 'Esta resposta pronta é para todos: só o admin muda ou apaga.' }
const SO_ADMIN_AUTO = { code: 'so_admin', detail: 'Esta regra vale para uma loja no envio automático: só admin muda.' }

// ---------------------------------------------------------------- o servidor dublê
const EQUIPES = [{ numero: 101, nome: 'Londres' }, { numero: 102, nome: 'Israel' }, { numero: 103, nome: 'Marrocos' }]
const modelo = (id, o = {}) => ({
  id, titulo: `Resposta real ${id}`, texto: `Texto de ${id}.`, plataforma: null, canal: null, categoria: 'rastreio',
  ativo: true, ordem: 0, equipe: null, equipe_nome: null, pode_editar: true, desativada_na_equipe: false,
  desativada_equipes: [], pode_desativar: false, ...o,
})
// `deEquipe`: a pessoa é da Londres (101): mexe só nas da equipe; a "para todos" o servidor recusa.
function mundoModelos({ n = 55, deEquipe = false, lista = null, recusar = {}, rede = [] } = {}) {
  const w = {
    toasts: [],
    confirms: [],
    confirmar: undefined,
    chamadas: [], // [método, url, corpo]
    modelos: lista ?? Array.from({ length: n }, (_, i) => modelo(`m${i + 1}`, { ordem: (i + 1) * 10 })),
    equipes: deEquipe ? { equipes: EQUIPES, minhas: [101], todas: false } : { equipes: EQUIPES, minhas: [], todas: true },
    recusar, // id → [status, detail]
    rede: new Set(rede),
    novas: 0,
  }
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    if (url === '/api/atendimento/modelos' && metodo === 'GET') return w.modelos.map((m) => ({ ...m }))
    if (url === '/api/atendimento/modelos/equipes') return w.equipes
    if (url === '/api/atendimento/modelos' && metodo === 'POST') {
      const b = opts.body
      const equipe = deEquipe ? 101 : b.equipe
      const m = modelo(`nova-${++w.novas}`, { ...b, equipe, equipe_nome: equipe ? EQUIPES.find((e) => e.numero === equipe).nome : null })
      w.modelos.push(m)
      return { ...m }
    }
    const um = /^\/api\/atendimento\/modelos\/([^/]+)(\/ativa-na-equipe)?$/.exec(url)
    if (um) {
      const id = decodeURIComponent(um[1])
      const m = w.modelos.find((x) => x.id === id)
      if (metodo === 'DELETE') {
        if (w.rede.has(id)) throw semRede()
        if (w.recusar[id]) throw recusa(...w.recusar[id])
        if (!m) throw recusa(404, { code: 'modelo_nao_encontrado' })
        if (deEquipe && m.equipe == null) throw recusa(403, PRONTA_DE_TODOS)
        w.modelos = w.modelos.filter((x) => x.id !== id)
        return null
      }
      if (metodo === 'PATCH') {
        Object.assign(m, opts.body)
        return { ...m }
      }
      if (metodo === 'PUT' && um[2]) {
        m.desativada_na_equipe = !opts.body.ativo
        return { ...m }
      }
    }
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

const CATEGORIAS = [
  { id: 'rastreio', nome: 'Rastreio e atraso', ativa: true, ordem: 1 },
  { id: 'reembolso', nome: 'Reembolso e estorno', ativa: true, ordem: 2 },
  { id: 'nota_fiscal', nome: 'Nota fiscal', ativa: true, ordem: 3 },
]
const regra = (id, o = {}) => ({
  id, quando: `Quando real ${id}`, faca: `Faça real ${id}.`, plataforma: null, canal: null, ativa: true,
  updated_at: '2026-11-10T12:00:00Z', tipo: 'categoria', categoria: 'rastreio', prioridade: 100,
  em_conflito: false, conflita_com: [], atualizado_por_nome: null, ...o,
})
// 49 por assunto (5 desativadas; as de assunto diferente em plataformas diferentes para não
// conflitar) + 16 de segurança + 4 de estilo (essas ficam fora da tela, como hoje).
function regrasReais() {
  const cats = ['rastreio', 'reembolso', 'nota_fiscal']
  const plats = [null, 'shopee', 'ml', 'amazon', 'tiktok', 'magalu']
  const l = Array.from({ length: 49 }, (_, i) => regra(`r${i + 1}`, {
    categoria: cats[i % 3], plataforma: plats[Math.floor(i / 3) % 6], prioridade: 100 + i, ativa: i >= 5,
  }))
  for (let i = 0; i < 16; i++) l.push(regra(`seg${i + 1}`, { tipo: 'seguranca', categoria: null }))
  for (let i = 0; i < 4; i++) l.push(regra(`est${i + 1}`, { tipo: 'estilo', categoria: null }))
  return l
}
function mundoManual({ recusar = {}, rede = [] } = {}) {
  const w = {
    toasts: [],
    confirms: [],
    confirmar: undefined,
    chamadas: [],
    regras: regrasReais(),
    recusar,
    rede: new Set(rede),
    novas: 0,
  }
  // O que a pessoa faria pelo servidor (o teste b): criar já desativada.
  w.criarPeloServidor = (corpo) => {
    const r = regra(`teste-${++w.novas}`, { ...corpo })
    w.regras.push(r)
    return r
  }
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    if (url === '/api/atendimento/regras' && metodo === 'GET') return { regras: w.regras.map((r) => ({ ...r })), conflitos: [] }
    if (url === '/api/atendimento/categorias') return CATEGORIAS
    if (url === '/api/atendimento/fatos') {
      return { fatos: [{ id: 1, texto: 'Fato de teste.', fonte: 'dono', escopo: 'global', estado: 'candidato', ativo: false, aprovado_por: null, created_at: '2026-11-10T12:00:00Z' }], contagem: { candidato: 1, ativo: 0, reprovado: 0 } }
    }
    if (url === '/api/atendimento/regras' && metodo === 'POST') return w.criarPeloServidor(opts.body)
    const um = /^\/api\/atendimento\/regras\/([^/]+)$/.exec(url)
    if (um) {
      const id = decodeURIComponent(um[1])
      const r = w.regras.find((x) => x.id === id)
      if (metodo === 'DELETE') {
        if (w.rede.has(id)) throw semRede()
        if (w.recusar[id]) throw recusa(...w.recusar[id])
        if (!r) throw recusa(404, { code: 'regra_nao_encontrada' })
        w.regras = w.regras.filter((x) => x.id !== id)
        return null
      }
      if (metodo === 'PATCH') {
        Object.assign(r, opts.body)
        return { ...r }
      }
    }
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const semComentarios = (s) => s.replace(/<!--[\s\S]*?-->/g, '')
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null

async function montar(Comp, props, w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Comp, props) })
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
  const digitar = async (campo, valor) => {
    campo.value = valor
    campo.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  const escolher = async (s, valor) => {
    s.value = valor
    s.dispatchEvent(new window.Event('change'))
    await esperar()
  }
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const todos = () => $('[data-acao="selecionar-todos"]')
  const resultado = () => texto($('[data-texto="resultado"]'))
  const recusados = () => [...el.querySelectorAll('[data-lista-recusados] li')].map(texto)
  return {
    el, $, $$, clicar, digitar, escolher, contador, lixeira, todos, resultado, recusados,
    fechar: () => { app.unmount(); el.remove() },
  }
}

// Respostas prontas: a linha pelo id; o título; a caixinha; as marcadas.
function linhasModelos(t) {
  const linha = (id) => t.$(`li[data-modelo="${id}"]`)
  const caixa = (id) => linha(id)?.querySelector('[data-coluna="selecao"] input')
  const marcadas = () => t.$$('li[data-modelo]').filter((li) => li.querySelector('[data-coluna="selecao"] input').checked).map((li) => li.dataset.modelo)
  const idPeloTitulo = (titulo) => t.$$('li[data-modelo]').find((li) => texto(li.querySelector('.text-sm.font-medium')) === titulo)?.dataset.modelo
  const marcar = async (...ids) => { for (const id of ids) await t.clicar(caixa(id)) }
  return { linha, caixa, marcadas, idPeloTitulo, marcar }
}
// "+ Incluir" → o formulário de hoje → criar com "ativa" desmarcada.
async function criarResposta(t, titulo) {
  await t.clicar('[data-acao="incluir"]')
  const tituloCampo = t.$('input[placeholder="ex.: Rastreio enviado"]')
  assert.ok(tituloCampo, 'o formulário de hoje abriu')
  await t.digitar(tituloCampo, titulo)
  await t.digitar(t.$('textarea'), 'Texto de teste, nunca usar.')
  const ativa = [...t.$$('label')].find((l) => texto(l) === 'ativa (aparece no menu)').querySelector('input')
  assert.equal(ativa.checked, true, 'o formulário nasce com "ativa" marcada')
  ativa.click()
  await esperar()
  assert.equal(ativa.checked, false)
  await t.clicar([...t.$$('button')].find((b) => texto(b) === 'salvar'))
  assert.equal(t.$('input[placeholder="ex.: Rastreio enviado"]'), null, 'o formulário fechou')
}

// Regras: a linha (o li) pelo id; a caixinha.
function linhasRegras(t) {
  const linha = (id) => t.$(`li[data-regra="${id}"]`)
  const caixa = (id) => linha(id)?.querySelector('[data-coluna="selecao"] input')
  const marcadas = () => t.$$('li[data-regra]').filter((li) => li.querySelector('[data-coluna="selecao"] input')?.checked).map((li) => li.dataset.regra)
  const marcar = async (...ids) => { for (const id of ids) await t.clicar(caixa(id)) }
  return { linha, caixa, marcadas, marcar }
}

const deletes = (w, base) => w.chamadas.filter(([m, u]) => m === 'DELETE' && u.startsWith(base)).map(([, u]) => decodeURIComponent(u.slice(base.length)))

;(async () => {
  // ================================================================ o que saiu do código
  {
    const tm = semComentarios(fonteModelos.slice(fonteModelos.indexOf('<template>')))
    assert.doesNotMatch(tm, /nova resposta|Pencil|Trash2|apagar\(m\)|title="editar"|title="apagar"/, 'lápis, lixeira e "nova resposta" saíram')
    assert.doesNotMatch(fonteModelos + fonteManual, /Apagar a resposta pronta|Apagar a regra\?/, 'a exclusão não pergunta mais pelo confirm() do navegador')
    const tr = semComentarios(fonteManual.slice(fonteManual.indexOf('<template>')))
    assert.doesNotMatch(tr, /> nova regra|Trash2|apagar\(r\)|aria-label="editar a regra"|aria-label="apagar a regra"/, 'lápis, lixeira e "nova regra" saíram')
    assert.match(tr, /:title="`nova regra em \$\{g\.titulo\}`" @click="abrirNova\(g\.assunto\)"/, 'o "+ regra" do assunto ficou')
    // Sem rota nova: só os DELETE de hoje.
    assert.match(fonteModelos, /api\(`\/api\/atendimento\/modelos\/\$\{encodeURIComponent\(m\.id\)\}`, \{ method: 'DELETE' \}\)/)
    assert.match(fonteManual, /api\(`\/api\/atendimento\/regras\/\$\{encodeURIComponent\(r\.id\)\}`, \{ method: 'DELETE' \}\)/)
    assert.doesNotMatch(fonteModelos + fonteManual, /excluir-varios/)
    for (const f of [fonteModelos, fonteManual]) assert.doesNotMatch(semComentarios(f).replace(/^\s*\/\/.*$/gm, ''), /bling/i, 'nenhum texto cita o Bling')
  }

  // ================================================================ as funções da janela das regras
  {
    assert.equal(M.fraseAtivasDoLote([{ ativa: false }, { ativa: false }]), '0 regras ativas, que hoje entram nas respostas que o agente manda sozinho.')
    assert.equal(M.fraseAtivasDoLote([{ ativa: true }, { ativa: false }]), '1 regra ativa, que hoje entra nas respostas que o agente manda sozinho.')
    assert.equal(M.fraseAtivasDoLote([{ ativa: true }, { ativa: true }]), '2 regras ativas, que hoje entram nas respostas que o agente manda sozinho.')
    assert.equal(M.fraseSegurancaDoLote([{ tipo: 'categoria' }, { tipo: null }]), '', 'com 0, some')
    assert.equal(M.fraseSegurancaDoLote([{ tipo: 'seguranca' }, { tipo: 'categoria' }]), '1 é regra de segurança.')
    assert.equal(M.fraseSegurancaDoLote([{ tipo: 'seguranca' }, { tipo: 'seguranca' }]), '2 são regras de segurança.')
    assert.equal(M.quandoCurto({ quando: '  curto\n demais ' }), 'curto demais')
    const longo = 'a'.repeat(79) + ' bcdef'
    assert.equal(M.quandoCurto({ quando: longo }), `${'a'.repeat(79)}…`, '80 letras, sem o espaço do fim')
    assert.equal(M.quandoCurto({ quando: 'x'.repeat(80) }), 'x'.repeat(80))
  }

  // ================================================================ RESPOSTAS PRONTAS
  // A página do Atendimento registra os nomes dos assuntos ao abrir (GET /categorias).
  requerer('~/components/AtendimentoPlataforma.vue').registrarCategorias(CATEGORIAS)
  // (a) + (c) + (d) + (e) + (g): quem mexe na caixa com o `delete` (o admin).
  {
    const w = mundoModelos()
    const t = await montar(Modelos, { canEdit: true, canDelete: true }, w)
    const L = linhasModelos(t)
    // (g) a barra: busca | equipe | plataforma | atualizar | + Incluir | peça; sem "nova resposta".
    const barra = t.$('[data-acao="incluir"]').parentElement
    const filhos = [...barra.children].map((c) => (c.matches('[data-selecao]') ? 'peça' : c.dataset.acao || c.tagName.toLowerCase()))
    assert.deepEqual(filhos, ['div', 'select', 'select', 'atualizar', 'incluir', 'peça'])
    assert.equal(t.$('[data-acao="incluir"]').className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da peça')
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(t.$('[data-acao="incluir"] [data-icone="Plus"]'), '"+ Incluir"')
    assert.ok(!texto(t.el).includes('nova resposta'))
    assert.equal(t.$$('li[data-modelo] [data-icone="Pencil"], li[data-modelo] [data-icone="Trash2"]').length, 0, 'sem lápis e lixeira nas linhas')
    assert.equal(t.$$('li[data-modelo]').length, 55)
    assert.equal(t.contador(), '55 respostas · 0 selecionadas')
    // A caixinha na frente da linha (antes da ordem e do título).
    const li = L.linha('m1')
    assert.equal(li.children[0].dataset.coluna, 'selecao')
    assert.equal(li.children[0].querySelector('input').getAttribute('aria-label'), 'Selecionar Resposta real m1 — todas as contas · Rastreio e atraso · para todos')
    // (d) sem marcadas, a lixeira desligada.
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.todos().disabled, false)

    // (a) + Incluir cria "TESTE padrão 1" e "2" com "ativa" desmarcada: 57.
    await criarResposta(t, 'TESTE padrão 1')
    await criarResposta(t, 'TESTE padrão 2')
    const posts = w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/atendimento/modelos').map(([, , b]) => [b.titulo, b.ativo])
    assert.deepEqual(posts, [['TESTE padrão 1', false], ['TESTE padrão 2', false]])
    assert.equal(t.contador(), '57 respostas · 0 selecionadas')
    const t1 = L.idPeloTitulo('TESTE padrão 1')
    const t2 = L.idPeloTitulo('TESTE padrão 2')
    assert.ok(t1 && t2)

    // (e) busca "TESTE padrão": Selecionar todos marca só as 2; apagar a busca limpa.
    const busca = t.$('input[aria-label="buscar resposta pronta"]')
    await t.digitar(busca, 'TESTE padrão')
    assert.equal(t.contador(), '2 respostas · 0 selecionadas')
    await t.clicar(t.todos())
    assert.equal(t.contador(), '2 respostas · 2 selecionadas')
    assert.deepEqual(L.marcadas().sort(), [t1, t2].sort())
    await t.digitar(busca, '')
    assert.equal(t.contador(), '57 respostas · 0 selecionadas', 'apagar a busca limpa a seleção')

    // (d) marcar 1: "1 selecionada" e ×; o × limpa.
    await L.marcar(t1)
    assert.equal(t.contador(), '57 respostas · 1 selecionada')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '57 respostas · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)

    // (a) marcar as 2: "· 2 selecionadas"; a janela com a linha cinza e o aviso.
    await L.marcar(t1, t2)
    assert.equal(t.contador(), '57 respostas · 2 selecionadas')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 2 respostas marcadas?')
    const itens = [...janela().querySelectorAll('[data-lista-selecao] li')]
    assert.deepEqual(itens.map((x) => texto(x.firstChild)), ['TESTE padrão 1', 'TESTE padrão 2'])
    assert.deepEqual(itens.map((x) => texto(x.querySelector('[data-linha-cinza]'))), ['todas as contas · Rastreio e atraso · para todos', 'todas as contas · Rastreio e atraso · para todos'])
    assert.match(naJanela('[data-linha-cinza]').className, /text-muted-foreground/, 'a linha cinza')
    assert.equal(texto(naJanela('[data-aviso="desativar"]')), 'Se for só por um tempo, use "desativar".')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null, 'sem detalhe do servidor')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false, 'Excluir liga logo')
    // (c) Cancelar não apaga nada.
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(deletes(w, '/api/atendimento/modelos/'), [])
    assert.equal(t.contador(), '57 respostas · 2 selecionadas', 'cancelar mantém as marcadas')
    // Excluir: uma por uma pelo DELETE de hoje → "2 excluídas" e 55.
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(deletes(w, '/api/atendimento/modelos/'), [t1, t2])
    assert.equal(t.resultado(), '2 excluídas.')
    assert.equal(t.contador(), '55 respostas · 0 selecionadas')
    assert.equal(w.modelos.length, 55)
    assert.ok(w.modelos.every((m) => m.titulo.startsWith('Resposta real')), 'nenhuma resposta real saiu')
    t.fechar()
  }

  // (f) a linha abre a edição; a caixinha e o ativar/desativar não. Plataforma e atualizar limpam.
  {
    const w = mundoModelos({ n: 3 })
    const t = await montar(Modelos, { canEdit: true, canDelete: true }, w)
    const L = linhasModelos(t)
    const tituloCampo = () => t.$('input[placeholder="ex.: Rastreio enviado"]')
    await t.clicar(L.linha('m2').querySelector('.text-sm.font-medium'))
    assert.ok(tituloCampo(), 'a linha abriu a edição')
    assert.equal(tituloCampo().value, 'Resposta real m2', 'a edição da resposta da linha (a do lápis de antes)')
    assert.equal(t.$('[data-acao="incluir"]').disabled, true, 'com o formulário aberto, o + Incluir espera')
    await t.clicar([...t.$$('button')].find((b) => texto(b) === 'cancelar'))
    assert.equal(tituloCampo(), null)
    // Pelo teclado: Enter na linha.
    L.linha('m1').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    assert.equal(tituloCampo()?.value, 'Resposta real m1')
    // Como o lápis de antes: com a edição aberta e sem mexer, outra linha abre direto (sem
    // pergunta; o confirm() inesperado quebraria o teste).
    await t.clicar(L.linha('m3').querySelector('.text-sm.font-medium'))
    assert.equal(tituloCampo()?.value, 'Resposta real m3', 'sem mexer: troca direto')
    assert.deepEqual(w.confirms, [])
    await t.clicar([...t.$$('button')].find((b) => texto(b) === 'cancelar'))
    // Com o formulário aberto e escrito, clicar em outra linha pergunta antes de largar.
    await t.clicar('[data-acao="incluir"]')
    await t.digitar(tituloCampo(), 'TESTE padrão rascunho')
    w.confirmar = false
    await t.clicar(L.linha('m2').querySelector('.text-sm.font-medium'))
    assert.deepEqual(w.confirms, ['Largar o que está no formulário para editar esta resposta?'])
    assert.equal(tituloCampo().value, 'TESTE padrão rascunho', 'não: o rascunho fica')
    w.confirmar = true
    await t.clicar(L.linha('m2').querySelector('.text-sm.font-medium'))
    assert.equal(tituloCampo().value, 'Resposta real m2', 'sim: abre a edição da linha')
    // A linha da resposta em edição não recomeça a edição (nem pergunta).
    await t.digitar(tituloCampo(), 'Resposta real m2 mudada')
    await t.clicar(L.linha('m2').querySelector('.text-sm.font-medium'))
    assert.equal(tituloCampo().value, 'Resposta real m2 mudada')
    assert.equal(w.confirms.length, 2)
    w.confirmar = undefined
    await t.clicar([...t.$$('button')].find((b) => texto(b) === 'cancelar'))
    assert.equal(w.chamadas.filter(([m]) => m === 'POST' || m === 'PATCH').length, 0, 'nada gravado')
    // A caixinha só marca.
    await L.marcar('m3')
    assert.equal(tituloCampo(), null, 'a caixinha não abre a edição')
    assert.equal(t.contador(), '3 respostas · 1 selecionada')
    // O desativar só desativa (o PATCH de hoje).
    await t.clicar(L.linha('m1').querySelector('[data-alternar]'))
    assert.equal(tituloCampo(), null, 'o desativar não abre a edição')
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PATCH').map(([, u, b]) => [u, b]), [['/api/atendimento/modelos/m1', { ativo: false }]])
    assert.equal(t.contador(), '3 respostas · 1 selecionada', 'nem mexe na seleção')
    // Trocar a plataforma limpa; o atualizar também.
    await t.escolher(t.$('select[aria-label="filtrar por plataforma"]'), 'shopee')
    assert.equal(t.contador(), '3 respostas · 0 selecionadas')
    await L.marcar('m3')
    await t.escolher(t.$('select[aria-label="filtrar por equipe"]'), 'todos')
    assert.equal(t.contador(), '3 respostas · 0 selecionadas', 'trocar a equipe também limpa')
    await L.marcar('m3')
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '3 respostas · 0 selecionadas', 'o atualizar limpa')
    assert.deepEqual(deletes(w, '/api/atendimento/modelos/'), [])
    t.fechar()
  }

  // Válidas + recusadas: a recusada segue marcada (depois da releitura), com a identificação e o
  // motivo; sem rede também é recusa. A edição aberta da que saiu fecha.
  {
    const lista = [
      modelo('t1', { titulo: 'TESTE padrão 1', ordem: 1 }),
      modelo('t2', { titulo: 'TESTE padrão 2', ordem: 2, plataforma: 'ml', canal: 'pergunta', categoria: null, equipe: 102, equipe_nome: 'Israel' }),
      modelo('t3', { titulo: 'TESTE padrão 3', ordem: 3 }),
      modelo('t4', { titulo: 'TESTE padrão 4', ordem: 4 }),
    ]
    const w = mundoModelos({ lista, recusar: { t2: [403, PRONTA_DE_TODOS] }, rede: ['t4'] })
    const t = await montar(Modelos, { canEdit: true, canDelete: true }, w)
    const L = linhasModelos(t)
    await t.clicar(L.linha('t1').querySelector('.text-sm.font-medium'))
    assert.ok(t.$('input[placeholder="ex.: Rastreio enviado"]'), 'editando a t1')
    await t.clicar(t.todos())
    assert.equal(t.contador(), '4 respostas · 4 selecionadas')
    await t.clicar(t.lixeira())
    assert.deepEqual([...janela().querySelectorAll('[data-linha-cinza]')].map(texto)[1], 'Mercado Livre · Pergunta · Israel', 'sem assunto, a linha cinza não o mostra')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(deletes(w, '/api/atendimento/modelos/'), ['t1', 't2', 't3', 't4'], 'uma por uma, todas as marcadas')
    assert.equal(t.resultado(), '2 excluídas; 2 recusadas:')
    assert.deepEqual(t.recusados(), [
      'TESTE padrão 2 — Mercado Livre · Pergunta · Israel: Esta resposta pronta é para todos: só o admin muda ou apaga.',
      'TESTE padrão 4 — todas as contas · Rastreio e atraso · para todos: Não consegui apagar a resposta pronta — sem conexão com o servidor — confira a internet e tente de novo',
    ])
    assert.deepEqual(L.marcadas(), ['t2', 't4'], 'as recusadas seguem marcadas depois da releitura')
    assert.equal(t.contador(), '2 respostas · 2 selecionadas')
    assert.equal(t.$('input[placeholder="ex.: Rastreio enviado"]'), null, 'a edição da que saiu fechou')
    assert.deepEqual(w.modelos.map((m) => m.id), ['t2', 't4'])
    // O × do aviso fecha; a próxima ação troca o aviso.
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    t.fechar()
  }

  // O limite de 1.000: 1.001 marcadas — a janela avisa, Excluir desligado, nada vai ao servidor.
  {
    const w = mundoModelos({ n: 1001 })
    const t = await montar(Modelos, { canEdit: true, canDelete: true }, w)
    await t.clicar(t.todos())
    assert.equal(t.contador(), '1.001 respostas · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(deletes(w, '/api/atendimento/modelos/'), [])
    assert.equal(w.modelos.length, 1001)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  // Quem é de equipe (Londres): a caixinha só nas da equipe (onde hoje tinha a lixeira); a "para
  // todos", desligada com a dica; Selecionar todos marca só as da equipe; o desativar na equipe
  // não abre nem marca; a linha da "para todos" não abre a edição.
  {
    const lista = [
      modelo('p1', { titulo: 'Para todos 1', ordem: 1, pode_editar: false, pode_desativar: true }),
      modelo('p2', { titulo: 'Para todos 2', ordem: 2, pode_editar: false, pode_desativar: true }),
      modelo('l1', { titulo: 'TESTE padrão L1', ordem: 3, equipe: 101, equipe_nome: 'Londres' }),
      modelo('l2', { titulo: 'TESTE padrão L2', ordem: 4, equipe: 101, equipe_nome: 'Londres' }),
    ]
    const w = mundoModelos({ lista, deEquipe: true })
    const t = await montar(Modelos, { canEdit: false, canDelete: false }, w)
    const L = linhasModelos(t)
    assert.ok(t.$('[data-acao="incluir"]'), 'quem é de equipe via o "nova resposta": vê o + Incluir')
    assert.equal(t.contador(), '4 respostas · 0 selecionadas')
    assert.equal(L.caixa('p1').disabled, true)
    assert.equal(L.caixa('p1').title, 'Sem permissão para excluir')
    assert.equal(L.caixa('l1').disabled, false)
    await t.clicar(t.todos())
    assert.equal(t.contador(), '4 respostas · 2 selecionadas')
    assert.deepEqual(L.marcadas(), ['l1', 'l2'])
    await t.clicar(L.linha('p1').querySelector('[data-alternar-na-equipe]'))
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PUT').map(([, u, b]) => [u, b]), [['/api/atendimento/modelos/p1/ativa-na-equipe', { ativo: false }]])
    assert.equal(t.$('input[placeholder="ex.: Rastreio enviado"]'), null, 'o desativar na equipe não abre a edição')
    assert.equal(t.contador(), '4 respostas · 2 selecionadas')
    await t.clicar(L.linha('p2').querySelector('.text-sm.font-medium'))
    assert.equal(t.$('input[placeholder="ex.: Rastreio enviado"]'), null, 'a "para todos" não abre a edição para quem é de equipe')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(deletes(w, '/api/atendimento/modelos/'), ['l1', 'l2'])
    assert.equal(t.resultado(), '2 excluídas.')
    assert.deepEqual(w.modelos.map((m) => m.id), ['p1', 'p2'])
    t.fechar()
  }

  // Sem permissão para excluir (mexe na caixa sem o `delete`): caixinhas, Selecionar todos e
  // lixeira desligados com a dica; o + Incluir e a edição pela linha continuam.
  {
    const w = mundoModelos({ n: 3 })
    const t = await montar(Modelos, { canEdit: true, canDelete: false }, w)
    const L = linhasModelos(t)
    assert.equal(t.contador(), '3 respostas · 0 selecionadas')
    assert.ok(t.$$('li[data-modelo] [data-coluna="selecao"] input').every((c) => c.disabled && c.title === 'Sem permissão para excluir'))
    assert.equal(t.todos().disabled, true)
    assert.equal(t.todos().closest('label').title, 'Sem permissão para excluir')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Sem permissão para excluir')
    assert.ok(t.$('[data-acao="incluir"]'))
    await t.clicar(L.linha('m1').querySelector('.text-sm.font-medium'))
    assert.equal(t.$('input[placeholder="ex.: Rastreio enviado"]')?.value, 'Resposta real m1')
    t.fechar()
  }
  // Quem só lê (não mexe nem é de equipe): sem + Incluir, caixinhas desligadas, a linha não abre.
  {
    const lista = [modelo('p1', { titulo: 'Para todos 1', pode_editar: false })]
    const w = mundoModelos({ lista })
    w.equipes = { equipes: EQUIPES, minhas: [], todas: false }
    const t = await montar(Modelos, { canEdit: false, canDelete: false }, w)
    const L = linhasModelos(t)
    assert.equal(t.$('[data-acao="incluir"]'), null)
    assert.equal(L.caixa('p1').disabled, true)
    assert.equal(t.lixeira().disabled, true)
    await t.clicar(L.linha('p1'))
    assert.equal(t.$('input[placeholder="ex.: Rastreio enviado"]'), null)
    assert.equal(L.linha('p1').getAttribute('tabindex'), null)
    t.fechar()
  }

  // ================================================================ MANUAL DO AGENTE (regras)
  // (b) + (c) + (d) + (e) + (g)
  {
    const w = mundoManual()
    const t = await montar(Manual, { canEdit: true, canDelete: true }, w)
    const L = linhasRegras(t)
    // (g) a barra: busca | plataforma | recarregar o manual | + Incluir | peça; sem "nova regra".
    const barra = t.$('[data-acao="incluir"]').parentElement
    const filhos = [...barra.children].map((c) => (c.matches('[data-selecao]') ? 'peça' : c.dataset.acao || c.tagName.toLowerCase()))
    assert.deepEqual(filhos, ['div', 'select', 'atualizar', 'incluir', 'peça'])
    assert.equal(t.$('[data-acao="atualizar"]').getAttribute('aria-label'), 'recarregar o manual')
    assert.equal(t.$('[data-acao="incluir"]').className, 'btn btn-sm h-7 py-0')
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(![...t.$$('button')].some((b) => texto(b) === 'nova regra'), 'o "nova regra" saiu')
    assert.ok(t.$$('[data-assunto] header button').some((b) => texto(b) === 'regra' && b.title === 'nova regra em Rastreio e atraso'), 'o "+ regra" do assunto ficou')
    assert.equal(t.$$('li[data-regra] [data-icone="Pencil"], li[data-regra] [data-icone="Trash2"]').length, 0, 'sem lápis e lixeira nas linhas')
    // Só as por assunto (as 16 de segurança e as 4 de estilo ficam fora da tela, como hoje).
    assert.equal(t.$$('li[data-regra]').length, 49)
    assert.equal(t.contador(), '49 regras · 0 selecionadas')
    // Fatos do agente sem caixinha.
    const fatos = t.$('section[aria-labelledby="fatos-do-agente"]')
    assert.ok(fatos && texto(fatos).includes('Fato de teste.'))
    assert.equal(fatos.querySelectorAll('input[type="checkbox"]').length, 0, 'Fatos sem caixinha')
    // A caixinha na frente da regra (antes do nº e do "quando").
    const linha1 = L.linha('r6').querySelector('[data-linha-regra]')
    assert.equal(linha1.children[0].dataset.coluna, 'selecao')
    assert.equal(t.lixeira().disabled, true, '(d) sem marcadas, lixeira desligada')

    // (b) as 2 pelo servidor, já desativadas; recarregar o manual: 51.
    w.criarPeloServidor({ quando: 'TESTE padrão — nunca usar', faca: 'Nada.', ativa: false, categoria: 'rastreio', prioridade: 900 })
    w.criarPeloServidor({ quando: 'TESTE padrão — nunca usar', faca: 'Nada.', ativa: false, categoria: 'nota_fiscal', prioridade: 900 })
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '51 regras · 0 selecionadas')
    // "+ Incluir" só abre o formulário de hoje e cancela.
    await t.clicar('[data-acao="incluir"]')
    const nova = t.$('[data-nova-regra]')
    assert.ok(nova && texto(nova).includes('Nova regra'), 'o formulário de hoje abriu')
    assert.equal(t.$('[data-acao="incluir"]').disabled, true)
    await t.clicar([...nova.querySelectorAll('button')].find((b) => texto(b) === 'cancelar'))
    assert.equal(t.$('[data-nova-regra]'), null)
    assert.equal(w.chamadas.filter(([m]) => m === 'POST').length, 0, 'nada criado pela tela')

    // (e) busca "TESTE padrão": Selecionar todos marca só as 2; apagar a busca limpa.
    const busca = t.$('input[aria-label="buscar nas regras"]')
    await t.digitar(busca, 'TESTE padrão')
    assert.equal(t.contador(), '2 regras · 0 selecionadas')
    await t.clicar(t.todos())
    assert.equal(t.contador(), '2 regras · 2 selecionadas')
    assert.deepEqual(L.marcadas().sort(), ['teste-1', 'teste-2'])
    await t.digitar(busca, '')
    assert.equal(t.contador(), '51 regras · 0 selecionadas')

    // (d) o × limpa.
    await L.marcar('teste-1')
    assert.equal(t.contador(), '51 regras · 1 selecionada')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '51 regras · 0 selecionadas')

    // A janela: o "quando" com onde vale, "0 regras ativas", sem a frase de segurança.
    await L.marcar('teste-1', 'teste-2')
    assert.equal(t.contador(), '51 regras · 2 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 2 regras marcadas?')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), [
      'TESTE padrão — nunca usar — todas as contas',
      'TESTE padrão — nunca usar — todas as contas',
    ])
    assert.equal(texto(naJanela('[data-texto="ativas"]')), '0 regras ativas, que hoje entram nas respostas que o agente manda sozinho.')
    assert.equal(naJanela('[data-texto="seguranca"]'), null, 'sem a frase de segurança')
    assert.equal(texto(naJanela('[data-aviso="desativar"]')), 'Se for só por um tempo, use "desativar" — elas ficam guardadas.')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false, 'Excluir liga logo')
    // (c) Cancelar não apaga nada.
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.deepEqual(deletes(w, '/api/atendimento/regras/'), [])
    // Excluir: "2 excluídas" e 49.
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(deletes(w, '/api/atendimento/regras/'), ['teste-1', 'teste-2'])
    assert.equal(t.resultado(), '2 excluídas.')
    assert.equal(t.contador(), '49 regras · 0 selecionadas')
    assert.equal(w.regras.length, 69, 'as 49 por assunto + 16 de segurança + 4 de estilo continuam')
    t.fechar()
  }

  // Uma ativa marcada: "1 regra ativa, que hoje entra…" e "ela fica guardada". (f) a regra abre a
  // edição; a caixinha, o desativar e o "em conflito com" não. Plataforma e recarregar limpam.
  {
    const w = mundoManual()
    w.regras.find((r) => r.id === 'r7').quando = `Quando muito comprido ${'x'.repeat(100)}`
    const t = await montar(Manual, { canEdit: true, canDelete: true }, w)
    const L = linhasRegras(t)
    await L.marcar('r7')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir a regra marcada?')
    const item = texto(janela().querySelector('[data-lista-selecao] li'))
    assert.equal(item, `${`Quando muito comprido ${'x'.repeat(100)}`.slice(0, 80)}… — Mercado Livre`, 'o "quando" em 80 letras e onde vale')
    assert.equal(texto(naJanela('[data-texto="ativas"]')), '1 regra ativa, que hoje entra nas respostas que o agente manda sozinho.')
    assert.equal(texto(naJanela('[data-aviso="desativar"]')), 'Se for só por um tempo, use "desativar" — ela fica guardada.')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')

    // (f) clicar no "quando" abre a edição da regra (o formulário no lugar dela).
    await t.clicar(L.linha('r8').querySelector('[data-quando]'))
    assert.ok(L.linha('r8').querySelector('textarea, input'), 'a regra abriu a edição')
    assert.equal(L.linha('r8').querySelector('[data-linha-regra]'), null)
    await t.clicar([...L.linha('r8').querySelectorAll('button')].find((b) => texto(b) === 'cancelar'))
    assert.ok(L.linha('r8').querySelector('[data-linha-regra]'))
    // Pelo teclado: Enter na regra.
    L.linha('r9').querySelector('[data-linha-regra]').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    assert.equal(L.linha('r9').querySelector('[data-linha-regra]'), null, 'Enter abre a edição')
    await t.clicar([...L.linha('r9').querySelectorAll('button')].find((b) => texto(b) === 'cancelar'))
    // Com outra regra em edição, clicar nesta pergunta antes (a pergunta do "editar a outra").
    await t.clicar(L.linha('r8').querySelector('[data-quando]'))
    w.confirmar = false
    await t.clicar(L.linha('r12').querySelector('[data-quando]'))
    assert.deepEqual(w.confirms, ['Largar a edição desta regra para editar a outra?'])
    assert.equal(L.linha('r8').querySelector('[data-linha-regra]'), null, 'não: a r8 segue em edição')
    assert.ok(L.linha('r12').querySelector('[data-linha-regra]'))
    w.confirmar = true
    await t.clicar(L.linha('r12').querySelector('[data-quando]'))
    assert.ok(L.linha('r8').querySelector('[data-linha-regra]'))
    assert.equal(L.linha('r12').querySelector('[data-linha-regra]'), null, 'sim: a r12 em edição')
    w.confirmar = undefined
    await t.clicar([...L.linha('r12').querySelectorAll('button')].find((b) => texto(b) === 'cancelar'))
    // A caixinha só marca; o desativar só desativa.
    await L.marcar('r10')
    assert.ok(L.linha('r10').querySelector('[data-linha-regra]'), 'a caixinha não abre a edição')
    await t.clicar(L.linha('r11').querySelector('[data-alternar]'))
    assert.ok(L.linha('r11').querySelector('[data-linha-regra]'), 'o desativar não abre a edição')
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PATCH').map(([, u, b]) => [u, b]), [['/api/atendimento/regras/r11', { ativa: false }]])
    assert.equal(t.contador(), '49 regras · 1 selecionada')
    // Trocar a plataforma limpa; o recarregar o manual também.
    await t.escolher(t.$('select[aria-label="filtrar por plataforma"]'), 'shopee')
    assert.match(t.contador(), / · 0 selecionadas$/)
    await t.escolher(t.$('select[aria-label="filtrar por plataforma"]'), '')
    await L.marcar('r10')
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '49 regras · 0 selecionadas')
    assert.deepEqual(deletes(w, '/api/atendimento/regras/'), [])
    t.fechar()
  }

  // Válidas + recusadas: a ativa que vale para loja no automático (só admin) e a sem rede seguem
  // marcadas depois da releitura, com o "quando", onde vale e o motivo. A edição da que saiu fecha.
  {
    const w = mundoManual({ recusar: { r6: [403, SO_ADMIN_AUTO] }, rede: ['r9'] })
    for (const id of ['r6', 'r7', 'r8', 'r9']) w.regras.find((r) => r.id === id).quando = `TESTE padrão ${id}`
    const t = await montar(Manual, { canEdit: true, canDelete: true }, w)
    const L = linhasRegras(t)
    await t.clicar(L.linha('r7').querySelector('[data-quando]'))
    assert.equal(L.linha('r7').querySelector('[data-linha-regra]'), null, 'editando a r7')
    await t.digitar(t.$('input[aria-label="buscar nas regras"]'), 'TESTE padrão')
    await t.clicar(t.todos())
    assert.equal(t.contador(), '4 regras · 4 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="ativas"]')), '4 regras ativas, que hoje entram nas respostas que o agente manda sozinho.')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(deletes(w, '/api/atendimento/regras/').sort(), ['r6', 'r7', 'r8', 'r9'])
    assert.equal(t.resultado(), '2 excluídas; 2 recusadas:')
    assert.deepEqual(t.recusados().sort(), [
      'TESTE padrão r6 — Shopee: Esta regra vale para uma loja no envio automático: só admin muda.',
      'TESTE padrão r9 — Mercado Livre: Não consegui apagar a regra — sem conexão com o servidor — confira a internet e tente de novo',
    ])
    assert.deepEqual(L.marcadas().sort(), ['r6', 'r9'], 'as recusadas seguem marcadas depois da releitura')
    assert.equal(t.contador(), '2 regras · 2 selecionadas')
    assert.ok(!w.regras.some((r) => r.id === 'r7' || r.id === 'r8'))
    assert.ok(w.regras.some((r) => r.id === 'r6') && w.regras.some((r) => r.id === 'r9'))
    t.fechar()
  }

  // Sem permissão para excluir (edita sem o `delete`): caixinhas, Selecionar todos e lixeira
  // desligados com a dica; o + Incluir e a edição pela regra continuam.
  {
    const w = mundoManual()
    const t = await montar(Manual, { canEdit: true, canDelete: false }, w)
    const L = linhasRegras(t)
    assert.ok(t.$$('li[data-regra] [data-coluna="selecao"] input').every((c) => c.disabled))
    assert.equal(L.caixa('r6').closest('[data-caixa-selecao]').title, 'Sem permissão para excluir')
    assert.equal(t.todos().disabled, true)
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Sem permissão para excluir')
    assert.ok(t.$('[data-acao="incluir"]'))
    await t.clicar(L.linha('r6').querySelector('[data-quando]'))
    assert.equal(L.linha('r6').querySelector('[data-linha-regra]'), null, 'a edição abre')
    t.fechar()
  }
  // Quem só lê: sem + Incluir, caixinhas desligadas, a regra não abre a edição.
  {
    const w = mundoManual()
    const t = await montar(Manual, { canEdit: false, canDelete: false }, w)
    const L = linhasRegras(t)
    assert.equal(t.$('[data-acao="incluir"]'), null)
    assert.equal(L.caixa('r6').disabled, true)
    assert.equal(t.lixeira().disabled, true)
    await t.clicar(L.linha('r6').querySelector('[data-quando]'))
    assert.ok(L.linha('r6').querySelector('[data-linha-regra]'), 'quem só lê não abre a edição')
    assert.equal(L.linha('r6').querySelector('[data-linha-regra]').getAttribute('tabindex'), null)
    assert.equal(t.$$('li[data-regra] [data-alternar]').length, 0, 'nem o desativar')
    t.fechar()
  }

  console.log('atendimento-lote-m563: ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
