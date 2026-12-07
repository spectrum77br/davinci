// Run from apps/web: node tests/chamados-ia-lote-m565.cjs
// M-565 (06/12/2026, pedido do dono, regra 18): Chamados › IA de Chamado (Manual) inclui,
// desativa e exclui como Estoque › Produtos, pela peça comum da M-550. Saem da regra o
// "desativar", o lápis e a lixeira, e o "nova regra". Na barra do Manual, "+ Incluir" (o
// formulário de hoje); à direita, Selecionar todos | Desativar (Ativar, com todas as marcadas
// desativadas) | lixeira | "12 regras · 0 selecionadas" ×. Desativar e lixeira mandam as marcadas
// às rotas de lote (…/regras/desativar-varios, /ativar-varios e /excluir-varios).
//
// Monta o componente DE VERDADE num DOM do jsdom (com a peça de verdade), com um servidor dublê
// (as 12 regras "reais" são do dublê; nada de rede). Os testes do pedido:
//  (a) sem desativar/editar/apagar na linha; "12 regras · 0 selecionadas";
//  (b) "+ Incluir" cria T1 ("TESTE PADRÃO, nunca aplicar" / "nada") como o "nova regra": 13;
//  (c) clicar em T1 abre a edição e salva; a caixinha não abre; só T1: "1 selecionada" e "×";
//  (d) sem marcadas, Desativar e lixeira desligados; "Selecionar todos": "13 selecionadas"; "×";
//  (e) T2; T1 e T2 marcadas; lixeira: janela com as duas e o aviso; Cancelar não apaga; Excluir
//      apaga só as duas: "2 excluídas", 12;
//  (f) T3: Desativar (janela com T3, botão "Desativar"): só ela, "1 desativada", fica na lista e
//      no contador; marcada só ela, o botão vira "Ativar" (o "ativar" de hoje) e reativa: "1
//      ativada"; T3 sai pela lixeira; 12;
//  (g) "O que ela decidiu", o liga/desliga e o "quem recebe o aviso" iguais.
// E as marcadas: válidas + recusadas ("já desativada", que segue marcada e vira "Ativar"), sem
// rede, o limite de 1.000 e sem permissão (sem + Incluir, caixinhas e botões desligados com a
// dica; e o 403 do servidor). Nunca vai ao servidor regra "real".
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/chamados?tab=ia' })
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
window.HTMLElement.prototype.scrollIntoView = function () {}
window.matchMedia = () => ({ matches: true })
// O confirm() do navegador só no liga/desliga (como hoje); as marcadas perguntam na janela da peça.
let respostaConfirm = null
const perguntas = []
globalThis.confirm = (t) => {
  perguntas.push(t)
  if (respostaConfirm === null) throw new Error(`confirm() inesperado: ${t}`)
  return respostaConfirm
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
  const c = /^~\/composables\/(.+)$/.exec(nome)
  if (!c) return require(nome)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(ler(`../composables/${c[1]}.ts`)))(requerer, mod, mod.exports)
  cache.set(nome, mod.exports)
  return mod.exports
}

// O mundo de cada montagem (o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
  onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount,
  useApi: () => ({ api: (...a) => G.api(...a) }),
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
const { comp: ChamadosIa, fonte } = componente('../components/ChamadosIa.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')

const STUBS = {
  Button: {
    props: ['disabled', 'size', 'variant'],
    setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled || undefined }, slots.default?.()),
  },
  StatCard: {
    props: ['label', 'value', 'hint', 'icon', 'tone', 'compact'],
    setup: (p) => () => Vue.h('div', { 'data-stat': p.label }, [Vue.h('span', { 'data-valor': '' }, String(p.value)), Vue.h('small', { 'data-dica': '' }, p.hint)]),
  },
  SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado,
}

const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const semRede = () => Object.assign(new Error('[POST] <no response> Failed to fetch'), { statusCode: undefined })
const SUMIU = 'Regra não encontrada (já foi excluída?).'
const TESTE = 'TESTE PADRÃO, nunca aplicar'

// ---------------------------------------------------------------- o servidor dublê
const regra = (id, o = {}) => ({
  id, quando: `Quando real ${id}`, faca: `Faça real ${id}.`, plataforma: null, ativa: true, autor: 'Vinicius',
  created_at: '2026-10-01T12:00:00Z', updated_at: '2026-10-01T12:00:00Z', ...o,
})
const decisao = { mensagem_id: 'm1', chamado_id: 'c1', pedido_bling: '293413', plataforma: 'shopee', conta: 'forpaper', quando: '2026-12-06T12:00:00Z', texto: 'Análise da IA de Chamado [pede_medidas]: pediu medidas → precisa de humano', avaliacao: null }
// `proibido`: o servidor recusa as rotas de lote com 403 (a permissão de verdade).
function mundo({ n = 12, regras = null, rede = false, proibido = false } = {}) {
  const w = {
    chamadas: [], // [método, url, corpo]
    regras: regras ?? Array.from({ length: n }, (_, i) => regra(`r${i + 1}`, { plataforma: i % 3 === 0 ? 'shopee' : null })),
    ligada: true,
    novas: 0,
  }
  const reais = new Set(w.regras.map((r) => r.id))
  w.reaisMexidas = () => w.chamadas.filter(([m, u, b]) => m !== 'GET' && (/\/regras\/r\d+$/.test(u) || (b?.ids || []).some((id) => reais.has(id))))
  w.lotes = (acao) => w.chamadas.filter(([m, u]) => m === 'POST' && u === `/api/chamados/ia/regras/${acao}-varios`).map(([, , b]) => b.ids)
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body && JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    const estado = () => ({ nome: 'IA de Chamado', ligada: w.ligada, exclusivo: true, ultima_passada: new Date().toISOString(), esperando: 3, regras: w.regras.map((r) => ({ ...r })), decisoes: [{ ...decisao }] })
    if (url === '/api/chamados/ia' && metodo === 'GET') return estado()
    if (url === '/api/chamados/ia' && metodo === 'PATCH') {
      w.ligada = opts.body.ligada
      return estado()
    }
    if (url === '/api/chamados/ia/regras' && metodo === 'POST') {
      const r = regra(`t${++w.novas}`, { quando: opts.body.quando, faca: opts.body.faca, plataforma: opts.body.plataforma, autor: 'Teste' })
      w.regras.push(r)
      return { ...r }
    }
    const lote = /^\/api\/chamados\/ia\/regras\/(excluir|desativar|ativar)-varios$/.exec(url)
    if (lote && metodo === 'POST') {
      if (rede) throw semRede()
      if (proibido) throw recusa(403, { code: 'forbidden', resource: 'chamados', action: 'edit' })
      const b = opts.body
      if (b.so_conferir) throw recusa(400, 'Esta tela não tem a conferência por item.')
      const chave = { excluir: 'excluidos', desativar: 'desativados', ativar: 'ativados' }[lote[1]]
      const feitos = []
      const recusados = []
      for (const id of [...new Set(b.ids)]) {
        const r = w.regras.find((x) => x.id === id)
        if (!r) recusados.push({ id, nome: id, motivo: SUMIU })
        else if (lote[1] === 'excluir') { w.regras = w.regras.filter((x) => x.id !== id); feitos.push(id) }
        else if (lote[1] === 'desativar' && !r.ativa) recusados.push({ id, nome: r.quando, motivo: 'já desativada' })
        else if (lote[1] === 'ativar' && r.ativa) recusados.push({ id, nome: r.quando, motivo: 'já ativa' })
        else { r.ativa = lote[1] === 'ativar'; feitos.push(id) }
      }
      return { [chave]: feitos, recusados, notas: [] }
    }
    const uma = /^\/api\/chamados\/ia\/regras\/([^/]+)$/.exec(url)
    if (uma && metodo === 'PATCH') {
      const r = w.regras.find((x) => x.id === uma[1])
      Object.assign(r, opts.body)
      return { ...r }
    }
    const av = /^\/api\/chamados\/ia\/decisoes\/([^/]+)\/avaliacao$/.exec(url)
    if (av && metodo === 'PUT') return { ...decisao, avaliacao: { certo: true, correcao: null, autor: 'Teste', quando: '2026-12-06T12:00:00Z' } }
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

async function montar(props, w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(ChamadosIa, props) })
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
  const botao = (rotulo, raiz = el) => [...raiz.querySelectorAll('button')].find((b) => texto(b) === rotulo)
  const linha = (id) => $(`li[data-regra="${id}"]`)
  const caixa = (id) => linha(id)?.querySelector('[data-coluna="selecao"] input')
  const ids = () => $$('li[data-regra]').map((li) => li.dataset.regra)
  const marcadas = () => $$('li[data-regra]').filter((li) => li.querySelector('[data-coluna="selecao"] input').checked).map((li) => li.dataset.regra)
  const idPeloQuando = (q) => $$('li[data-regra]').find((li) => texto(li).includes(q))?.dataset.regra
  return {
    el, $, $$, clicar, digitar, botao, linha, caixa, ids, marcadas, idPeloQuando,
    marcar: async (...l) => { for (const id of l) await clicar(caixa(id)) },
    contador: () => $('[data-contador]').firstChild.textContent.trim(),
    lixeira: () => $('[data-acao="excluir-selecionados"]'),
    desativar: () => $('[data-acao="extra-desativar"]'),
    ativar: () => $('[data-acao="extra-ativar"]'),
    todos: () => $('[data-acao="selecionar-todos"]'),
    resultado: () => texto($('[data-texto="resultado"]')),
    recusados: () => [...el.querySelectorAll('[data-lista-recusados] li')].map(texto),
    edicao: () => $('[data-editando]'),
    fechar: () => { app.unmount(); el.remove() },
  }
}

// "+ Incluir" → o formulário do "nova regra" de hoje → salvar.
async function incluir(t, nome) {
  await t.clicar('[data-acao="incluir"]')
  const quando = t.$('textarea[placeholder^="ex.: a Shopee pedir prova"]')
  assert.ok(quando, 'o formulário de hoje abriu')
  await t.digitar(quando, `${TESTE} · ${nome}`)
  await t.digitar(t.$('textarea[placeholder^="ex.: responder com o vídeo"]'), 'nada')
  await t.clicar(t.botao('salvar'))
  assert.equal(t.$('textarea[placeholder^="ex.: a Shopee pedir prova"]'), null, 'o formulário fechou')
  return t.idPeloQuando(`${TESTE} · ${nome}`)
}

;(async () => {
  // ================================================================ o que saiu do código
  {
    const tpl = semComentarios(fonte.slice(fonte.indexOf('<template>')))
    assert.doesNotMatch(tpl, /> nova regra|Pencil|Trash2|alternarRegra|apagar\(r\)|title="editar"|title="apagar"/, 'desativar, lápis, lixeira e "nova regra" saíram da linha')
    assert.doesNotMatch(fonte, /method: 'DELETE' \}\)\s*\n\s*if \(estado/, 'a lixeira de uma regra saiu')
    // (o `pedido_bling` da decisão é o nome do campo de hoje, não texto da tela)
    assert.doesNotMatch(semComentarios(fonte).replace(/^\s*\/\/.*$/gm, '').replace(/pedido_bling/g, ''), /bling/i, 'nenhum texto cita o Bling')
    // O resto da tela continua: liga/desliga com o aviso de hoje, ✓/✗, "virar regra".
    assert.match(fonte, /Desligar a IA de Chamado\?\\n\\nEla para de receber e de decidir chamados até alguém religar\. O manual fica guardado\./)
    assert.match(tpl, /virar regra/)
    // "quem recebe o aviso" mora na barra da aba (ChamadosPainel.vue), que este pedido não toca.
    assert.match(ler('../components/ChamadosPainel.vue'), /@click="avisoIaCfgOpen = true">quem recebe o aviso<\/Button>/)
  }

  // ================================================================ (a) … (f): quem edita chamados
  {
    const w = mundo()
    const t = await montar({ canEdit: true }, w)
    // (a) sem desativar/editar/apagar na linha; o contador; a barra do Manual.
    assert.equal(t.ids().length, 12)
    assert.equal(t.contador(), '12 regras · 0 selecionadas')
    for (const li of t.$$('li[data-regra]')) {
      assert.deepEqual([...li.querySelectorAll('button')].map(texto), [], 'nenhum botão na regra')
      assert.equal(li.querySelectorAll('[data-icone="Pencil"], [data-icone="Trash2"]').length, 0)
    }
    assert.ok(!t.botao('nova regra'), '"nova regra" saiu')
    const barra = t.$('[data-barra-manual]')
    assert.deepEqual([...barra.children].map((c) => (c.matches('[data-selecao]') ? 'peça' : c.dataset.acao)), ['incluir', 'peça'])
    assert.equal(t.$('[data-acao="incluir"]').className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da peça')
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(t.$('[data-acao="incluir"] [data-icone="Plus"]'), '"+ Incluir"')
    const peca = barra.querySelector('[data-selecao]')
    assert.deepEqual(
      [...peca.children].filter((c) => c.tagName !== 'TELEPORT' && c.nodeType === 1).map((c) => c.dataset.acao || (c.matches('[data-contador]') ? 'contador' : texto(c))),
      ['Selecionar todos', 'extra-desativar', 'excluir-selecionados', 'contador'],
      'Selecionar todos | Desativar | lixeira | contador',
    )
    assert.equal(texto(t.desativar()), 'Desativar')
    // A caixinha antes do número.
    const li1 = t.linha('r1')
    assert.equal(li1.children[0].dataset.coluna, 'selecao')
    assert.equal(texto(li1.querySelector('[data-linha-regra] span')), '1')
    assert.equal(t.caixa('r1').getAttribute('aria-label'), 'Selecionar 1. Quando real r1')
    // O cartão "Regras no manual" como hoje (só as ativas, as desativadas na dica).
    assert.equal(texto(t.$('[data-stat="Regras no manual"] [data-valor]')), '12')
    assert.equal(texto(t.$('[data-stat="Regras no manual"] [data-dica]')), '0 desativada(s)')

    // (b) "+ Incluir" cria T1 como o "nova regra": 13.
    const t1 = await incluir(t, 'T1')
    assert.deepEqual(w.chamadas.filter(([m, u]) => m === 'POST' && u === '/api/chamados/ia/regras').map(([, , b]) => b), [{ quando: `${TESTE} · T1`, faca: 'nada', plataforma: null }])
    assert.equal(t.contador(), '13 regras · 0 selecionadas')
    assert.equal(t.ids()[12], t1, 'no fim, com o número 13')

    // (c) clicar em T1 abre a edição de hoje e salva; a caixinha não abre.
    await t.clicar(t.linha(t1).querySelector('[data-linha-regra] .whitespace-pre-line'))
    assert.ok(t.edicao(), 'a regra abriu a edição')
    const [q, f] = t.edicao().querySelectorAll('textarea')
    assert.equal(q.value, `${TESTE} · T1`)
    await t.digitar(f, 'nada (editada)')
    await t.clicar(t.botao('salvar', t.edicao()))
    assert.equal(t.edicao(), null)
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PATCH').map(([, u, b]) => [u, b]), [[`/api/chamados/ia/regras/${t1}`, { quando: `${TESTE} · T1`, faca: 'nada (editada)', plataforma: null }]])
    // Pelo teclado: Enter na regra.
    t.linha(t1).querySelector('[data-linha-regra]').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    assert.ok(t.edicao(), 'Enter na regra também abre')
    await t.clicar(t.edicao().querySelectorAll('button')[1])
    await t.marcar(t1)
    assert.equal(t.edicao(), null, 'a caixinha não abre a edição')
    assert.equal(t.contador(), '13 regras · 1 selecionada')
    assert.ok(t.$('[data-acao="limpar-selecao"]'), '×')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '13 regras · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)

    // (d) sem marcadas, Desativar e lixeira desligados; Selecionar todos só para conferir; ×.
    assert.equal(t.desativar().disabled, true)
    assert.equal(t.lixeira().disabled, true)
    await t.clicar(t.todos())
    assert.equal(t.contador(), '13 regras · 13 selecionadas')
    assert.equal(t.desativar().disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '13 regras · 0 selecionadas')

    // (e) T2; T1 e T2 marcadas; lixeira: janela com as duas e o aviso; Cancelar; Excluir.
    const t2 = await incluir(t, 'T2')
    assert.equal(t.contador(), '14 regras · 0 selecionadas')
    await t.marcar(t1, t2)
    assert.equal(t.contador(), '14 regras · 2 selecionadas')
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 2 regras marcadas?')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), [`13. ${TESTE} · T1`, `14. ${TESTE} · T2`])
    assert.equal(texto(naJanela('[data-aviso="desativar"]')), 'Se for só por um tempo, use "Desativar" — elas ficam guardadas.')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null, 'sem detalhe por regra')
    assert.equal(texto(naJanela('[data-acao="confirmar-selecao"]')), 'Excluir')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false, 'Excluir liga logo')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(w.lotes('excluir'), [], 'Cancelar não apaga')
    assert.equal(t.contador(), '14 regras · 2 selecionadas')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(w.lotes('excluir'), [[t1, t2]], 'só as duas marcadas e listadas')
    assert.equal(t.resultado(), '2 excluídas.')
    assert.equal(t.contador(), '12 regras · 0 selecionadas', 'a lista releu')
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'DELETE'), [], 'nenhum DELETE de uma regra')
    // Na janela de uma só, o aviso no singular.
    const tx = await incluir(t, 'TX')
    await t.marcar(tx)
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir a regra marcada?')
    assert.equal(texto(naJanela('[data-aviso="desativar"]')), 'Se for só por um tempo, use "Desativar" — ela fica guardada.')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '1 excluída.')
    assert.equal(t.contador(), '12 regras · 0 selecionadas')

    // (f) T3: Desativar; fica na lista; marcada só ela, "Ativar" (o "ativar" de hoje) reativa.
    const t3 = await incluir(t, 'T3')
    await t.marcar(t3)
    assert.equal(texto(t.desativar()), 'Desativar')
    await t.clicar(t.desativar())
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Desativar selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Desativar a regra marcada?')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), [`13. ${TESTE} · T3`])
    assert.equal(naJanela('[data-aviso="desativar"]'), null, 'o desativar de hoje não tinha aviso')
    assert.equal(texto(naJanela('[data-acao="confirmar-selecao"]')), 'Desativar')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes('desativar'), [[t3]], 'só ela')
    assert.equal(t.resultado(), '1 desativada.')
    assert.equal(w.regras.filter((r) => !r.ativa).map((r) => r.id).join(), t3)
    assert.ok(t.linha(t3), 'a desativada fica na lista')
    assert.match(t.linha(t3).className, /opacity-60/)
    assert.ok(texto(t.linha(t3)).includes('desativada'))
    assert.equal(t.contador(), '13 regras · 0 selecionadas', 'e no contador')
    assert.equal(texto(t.$('[data-stat="Regras no manual"] [data-valor]')), '12', 'o cartão conta só as ativas, como hoje')
    await t.marcar(t3)
    assert.equal(t.desativar(), null)
    assert.equal(texto(t.ativar()), 'Ativar', 'todas as marcadas desativadas: o nome de hoje')
    await t.clicar(t.ativar())
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Ativar selecionadas')
    assert.equal(texto(naJanela('[data-acao="confirmar-selecao"]')), 'Ativar')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes('ativar'), [[t3]])
    assert.equal(t.resultado(), '1 ativada.')
    assert.equal(w.regras.every((r) => r.ativa), true)
    assert.equal(texto(t.desativar()), 'Desativar', 'nada marcado: volta o Desativar')
    // No fim, T3 sai pela lixeira: 12.
    await t.marcar(t3)
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '1 excluída.')
    assert.equal(t.contador(), '12 regras · 0 selecionadas')
    assert.deepEqual(w.regras.map((r) => r.id), Array.from({ length: 12 }, (_, i) => `r${i + 1}`))
    assert.deepEqual(w.reaisMexidas(), [], 'nenhuma regra real foi excluída, desativada nem editada')

    // (g) "O que ela decidiu" e o liga/desliga iguais.
    assert.ok(texto(t.el).includes('O que ela decidiu'))
    assert.ok(t.$('a[href="/chamados?search=293413"]'), 'o pedido abre em outra aba')
    await t.clicar(t.botao('acertou'))
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PUT').map(([, u, b]) => [u, b]), [['/api/chamados/ia/decisoes/m1/avaliacao', { certo: true }]])
    respostaConfirm = false
    await t.clicar(t.botao('desligar'))
    assert.match(perguntas.at(-1), /^Desligar a IA de Chamado\?/)
    assert.equal(w.ligada, true, 'cancelou: nada muda')
    respostaConfirm = true
    await t.clicar(t.botao('desligar'))
    assert.equal(w.ligada, false)
    assert.ok(t.botao('ligar'))
    respostaConfirm = null
    // O "atualizar" (que relê a aba inteira) limpa a seleção.
    await t.marcar('r2')
    assert.equal(t.contador(), '12 regras · 1 selecionada')
    await t.clicar(t.botao('atualizar'))
    assert.equal(t.contador(), '12 regras · 0 selecionadas')
    t.fechar()
  }

  // ================================================================ válidas + recusadas
  // Desativar com uma já desativada entre as marcadas: ela volta recusada ("já desativada") e
  // segue marcada; aí todas as marcadas estão desativadas e o botão vira "Ativar". A que sumiu
  // (outra pessoa apagou) também volta recusada. A edição aberta da que saiu fecha.
  {
    const regras = [
      regra('t1', { quando: `${TESTE} · T1`, faca: 'nada' }),
      regra('t2', { quando: `${TESTE} · T2`, faca: 'nada', ativa: false }),
      regra('t3', { quando: `${TESTE} · T3`, faca: 'nada' }),
    ]
    const w = mundo({ regras })
    const t = await montar({ canEdit: true }, w)
    await t.clicar(t.todos())
    assert.equal(t.contador(), '3 regras · 3 selecionadas')
    assert.equal(texto(t.desativar()), 'Desativar', 'nem todas desativadas: Desativar')
    await t.clicar(t.desativar())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(w.lotes('desativar'), [['t1', 't2', 't3']])
    assert.equal(t.resultado(), '2 desativadas; 1 recusada:')
    assert.deepEqual(t.recusados(), [`2. ${TESTE} · T2: já desativada`])
    assert.deepEqual(t.marcadas(), ['t2'], 'a recusada segue marcada depois da releitura')
    assert.equal(t.contador(), '3 regras · 1 selecionada')
    assert.equal(texto(t.ativar()), 'Ativar')
    // A que sumiu e a que passa: o Excluir das duas marcadas.
    await t.clicar(t.linha('t3').querySelector('[data-linha-regra] .whitespace-pre-line'))
    assert.ok(t.edicao(), 'editando a t3')
    await t.marcar('t3')
    w.regras = w.regras.filter((r) => r.id !== 't2') // outra pessoa apagou a t2
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '1 excluída; 1 recusada:')
    assert.deepEqual(t.recusados(), [`2. ${TESTE} · T2: ${SUMIU}`])
    assert.equal(t.edicao(), null, 'a edição da que saiu fechou')
    assert.deepEqual(t.ids(), ['t1'])
    assert.equal(t.contador(), '1 regra · 0 selecionadas', 'a que sumiu saiu da lista na releitura')
    t.fechar()
  }

  // Sem rede: todas recusadas com a frase simples; seguem marcadas e a lista fica como estava.
  {
    const regras = [regra('t1', { quando: `${TESTE} · T1` }), regra('t2', { quando: `${TESTE} · T2` })]
    const w = mundo({ regras, rede: true })
    const t = await montar({ canEdit: true }, w)
    await t.clicar(t.todos())
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '0 excluídas; 2 recusadas:')
    assert.deepEqual(t.recusados(), [`1. ${TESTE} · T1: Não deu para concluir agora. Tente de novo.`, `2. ${TESTE} · T2: Não deu para concluir agora. Tente de novo.`])
    assert.deepEqual(t.marcadas(), ['t1', 't2'])
    assert.equal(w.regras.length, 2)
    t.fechar()
  }

  // O limite de 1.000: 1.001 marcadas — a janela avisa, o botão desligado, nada vai ao servidor.
  {
    const w = mundo({ n: 1001 })
    const t = await montar({ canEdit: true }, w)
    await t.clicar(t.todos())
    assert.equal(t.contador(), '1.001 regras · 1.001 selecionadas')
    for (const abrir of [t.lixeira, t.desativar]) {
      await t.clicar(abrir())
      assert.equal(texto(naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
      assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
      await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
      await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    }
    assert.deepEqual([...w.lotes('excluir'), ...w.lotes('desativar')], [])
    assert.equal(w.regras.length, 1001)
    t.fechar()
  }

  // Sem permissão (quem só vê chamados): sem "+ Incluir"; caixinhas, Selecionar todos, Desativar e
  // lixeira desligados com a dica; clicar na regra não abre a edição.
  {
    const w = mundo()
    const t = await montar({ canEdit: false }, w)
    assert.equal(t.$('[data-acao="incluir"]'), null)
    assert.equal(t.contador(), '12 regras · 0 selecionadas')
    assert.equal(t.caixa('r1').disabled, true)
    assert.equal(t.todos().disabled, true)
    assert.equal(t.desativar().disabled, true)
    assert.equal(t.desativar().title, 'Sem permissão')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Sem permissão')
    await t.clicar(t.caixa('r1'))
    assert.equal(t.contador(), '12 regras · 0 selecionadas')
    await t.clicar(t.linha('r1').querySelector('[data-linha-regra] .whitespace-pre-line'))
    assert.equal(t.edicao(), null)
    assert.equal(t.linha('r1').querySelector('[data-linha-regra]').getAttribute('tabindex'), null)
    assert.deepEqual(w.chamadas.filter(([m]) => m !== 'GET'), [])
    t.fechar()
  }

  // E o servidor que recusa (403, permissão tirada com a tela aberta): todas recusadas com
  // "Sem permissão." e seguem marcadas.
  {
    const regras = [regra('t1', { quando: `${TESTE} · T1` })]
    const w = mundo({ regras, proibido: true })
    const t = await montar({ canEdit: true }, w)
    await t.marcar('t1')
    await t.clicar(t.desativar())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '0 desativadas; 1 recusada:')
    assert.deepEqual(t.recusados(), [`1. ${TESTE} · T1: Sem permissão.`])
    assert.deepEqual(t.marcadas(), ['t1'])
    assert.equal(w.regras[0].ativa, true)
    t.fechar()
  }

  console.log('chamados-ia-lote-m565: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
