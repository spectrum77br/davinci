// Run from apps/web: node tests/selecao-lote.cjs
// M-550 (Harry 06/12/2026, regra 18 do PADRAO-ESTETICO): a peça comum do incluir/excluir "como
// Estoque › Produtos" — composables/useSelecaoLote.ts, components/SelecaoLoteBarra.vue e
// components/SelecaoLoteResultado.vue. Uma tela de mentira ("cores", sem dado real e sem rede) usa
// a peça; os cliques de verdade rodam num DOM do jsdom. Os casos do pedido:
//  (a) "3 cores · 0 selecionadas"; marcar 1: "1 selecionada" e o ×; o × limpa;
//  (b) sem marcadas: lixeira e extras desligados;
//  (c) trocar o filtro limpa a seleção (a releitura depois da ação não);
//  (d) lote com 2 que passam e 1 recusado: "2 excluídas", o recusado com o motivo e ainda marcado;
//  (e) 1.001 ids: recusa tudo sem chamar o servidor;
//  (f) janela com detalhe: Excluir só liga depois dele; com campo de confirmação: só depois de
//      preenchido; a confirmação extra por item só vai para o item cujo detalhe a janela mostrou;
//  (g) sem permissão de excluir: lixeira desligada com a dica; sem nenhuma, as caixinhas também.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'getComputedStyle']) {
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
const libs = new Map()
function requerer(nome) {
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
const sel = requerer('~/composables/useSelecaoLote')

function componente(rel) {
  const fonte = ler(rel)
  // Nenhum texto da peça cita o sistema de hoje.
  assert.doesNotMatch(fonte, /bling/i, rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [])
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content))(requerer, mod, mod.exports)
  return mod.exports.default
}
const Barra = componente('../components/SelecaoLoteBarra.vue')
const Resultado = componente('../components/SelecaoLoteResultado.vue')
assert.doesNotMatch(ler('../composables/useSelecaoLote.ts'), /bling/i)

const CORES = [
  { id: 1, nome: 'Azul', tipo: 'fria' },
  { id: 2, nome: 'Verde', tipo: 'fria' },
  { id: 3, nome: 'Vermelho', tipo: 'quente' },
]
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const esperar = async () => {
  for (let i = 0; i < 6; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const adiado = () => {
  let resolver
  const p = new Promise((r) => { resolver = r })
  return { p, resolver }
}

// A tela de mentira: as cores, um filtro (todas / fria / quente) que limpa a seleção, a tabela
// com a caixinha da 1ª coluna, a barra e o aviso do fim. `aoTerminar` relê (`relida` dá a lista nova).
function montar({ excluir = {}, extras = [], relida = null, comCampo = false } = {}) {
  const filtro = Vue.ref('todas')
  const lista = Vue.ref(CORES.map((c) => ({ ...c })))
  const texto = Vue.ref('')
  const visiveis = Vue.computed(() => lista.value.filter((c) => filtro.value === 'todas' || c.tipo === filtro.value))
  let releituras = 0
  let selecao = null
  const Pagina = {
    setup() {
      selecao = sel.useSelecaoLote({
        itens: visiveis,
        idDe: (c) => c.id,
        nomeDe: (c) => c.nome,
        singular: 'cor',
        plural: 'cores',
        genero: 'a',
        limparAo: [filtro],
        excluir: { dica: 'Só administrador', ...(comCampo ? { podeConfirmar: () => texto.value === 'EXCLUIR' } : {}), ...excluir },
        extras,
        aoTerminar: async () => {
          releituras++
          lista.value = [] // a tela que esvazia para reler
          await new Promise((r) => setTimeout(r, 0))
          lista.value = (relida ? relida(lista.value) : CORES).map((c) => ({ ...c }))
        },
      })
      const slots = comCampo
        ? { janela: () => Vue.h('input', { 'data-confirmacao': '', value: texto.value, onInput: (e) => { texto.value = e.target.value } }) }
        : {}
      return () => Vue.h('div', [
        Vue.h('div', { 'data-barra': '' }, [Vue.h(Barra, { selecao }, slots)]),
        Vue.h(Resultado, { selecao }),
        Vue.h('table', [Vue.h('tbody', visiveis.value.map((c) => Vue.h('tr', { key: c.id, 'data-cor': c.nome }, [
          Vue.h('td', [Vue.h('input', {
            type: 'checkbox', 'data-selecionar': '', checked: selecao.marcado(c), disabled: !selecao.podeMarcar,
            onChange: () => selecao.alternar(c),
          })]),
          Vue.h('td', c.nome),
        ])))]),
      ])
    },
  }
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp(Pagina)
  app.config.warnHandler = () => {}
  app.mount(el)
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const linha = (nome) => $(`tr[data-cor="${nome}"] input[data-selecionar]`)
  const marcadas = () => [...el.querySelectorAll('tr[data-cor]')].filter((tr) => tr.querySelector('input').checked).map((tr) => tr.dataset.cor)
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  return {
    el, $, clicar, linha, marcadas, contador, filtro, lista, texto,
    get selecao() { return selecao },
    get releituras() { return releituras },
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // Os textos.
  assert.equal(sel.contadorLote(3, 0, 'cor', 'cores', 'a'), '3 cores · 0 selecionadas')
  assert.equal(sel.contadorLote(1, 1, 'cor', 'cores', 'a'), '1 cor · 1 selecionada')
  assert.equal(sel.contadorLote(1234, 2, 'produto', 'produtos'), '1.234 produtos · 2 selecionados')
  assert.equal(sel.resultadoLoteTexto({ feitos: ['1', '2'], recusados: [] }, 'excluíd', 'a'), '2 excluídas.')
  assert.equal(sel.resultadoLoteTexto({ feitos: ['1'], recusados: [{ id: '3', nome: 'x', motivo: 'y' }] }, 'arquivad', 'o'), '1 arquivado; 1 recusado:')
  assert.equal(sel.erroLote(erro(409, { message: 'Em uso.' })), 'Em uso.')
  assert.equal(sel.erroLote(erro(403, 'Só administrador.')), 'Só administrador.')
  assert.equal(sel.erroLote(new Error('rede')), sel.MOTIVO_FALHA_LOTE)

  // A barra: Selecionar todos | extras | lixeira | contador, nesta ordem.
  {
    const t = montar({ excluir: { lote: async () => ({}) }, extras: [{ chave: 'arquivar', rotulo: 'Arquivar', verbo: 'arquivad', lote: async () => ({}) }] })
    await esperar()
    const html = t.$('[data-selecao]').innerHTML
    const ordem = ['data-acao="selecionar-todos"', 'data-acao="extra-arquivar"', 'data-acao="excluir-selecionados"', 'data-contador'].map((s) => html.indexOf(s))
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), 'Selecionar todos, extras, lixeira, contador')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').getAttribute('aria-label'), 'Excluir selecionadas')
    assert.ok(t.$('[data-acao="excluir-selecionados"] [data-icone="Trash2"]'), 'a lixeira')
    assert.equal(t.$('[data-acao="incluir"]'), null, 'o + Incluir é da tela')
    t.fechar()
  }

  // (a) e (b): o contador, o × e os botões desligados sem marcadas.
  {
    const t = montar({ excluir: { lote: async () => ({}) }, extras: [{ chave: 'arquivar', rotulo: 'Arquivar', lote: async () => ({}) }] })
    await esperar()
    assert.equal(t.contador(), '3 cores · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'sem o × sem marcadas')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true, '(b) lixeira desligada')
    assert.equal(t.$('[data-acao="extra-arquivar"]').disabled, true, '(b) extra desligado')
    await t.clicar(t.$('[data-acao="excluir-selecionados"]'))
    assert.equal(t.$('[data-janela="selecao-lote"]'), null, 'desligada não abre')
    await t.clicar(t.linha('Verde'))
    assert.equal(t.contador(), '3 cores · 1 selecionada')
    assert.deepEqual(t.marcadas(), ['Verde'])
    assert.ok(t.$('[data-acao="limpar-selecao"]'), 'o × aparece')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, false)
    assert.equal(t.$('[data-acao="extra-arquivar"]').disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '3 cores · 0 selecionadas', 'o × limpa')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    // Selecionar todos: as visíveis; de novo, desmarca.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), ['Azul', 'Verde', 'Vermelho'])
    assert.equal(t.$('[data-acao="selecionar-todos"]').checked, true)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }

  // (c) Trocar o filtro limpa a seleção; "Selecionar todos" marca só as visíveis do filtro.
  {
    const t = montar({ excluir: { lote: async () => ({}) } })
    await esperar()
    await t.clicar(t.linha('Azul'))
    await t.clicar(t.linha('Vermelho'))
    assert.equal(t.contador(), '3 cores · 2 selecionadas')
    t.filtro.value = 'fria'
    await esperar()
    assert.equal(t.contador(), '2 cores · 0 selecionadas', 'o filtro limpou')
    assert.equal(t.selecao.selecionados.length, 0)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), ['Azul', 'Verde'])
    t.filtro.value = 'todas'
    await esperar()
    assert.deepEqual(t.marcadas(), [], 'voltar o filtro não marca de novo')
    t.fechar()
  }

  // (d) Lote: 2 passam, 1 recusado com o motivo; o recusado segue marcado depois da releitura.
  {
    const pedidos = []
    const t = montar({
      excluir: {
        lote: async (ids) => {
          pedidos.push(ids)
          return { excluidos: ['1', '2'], recusados: [{ id: '3', nome: 'Vermelho', motivo: 'Em uso em 3 produtos.' }] }
        },
      },
      relida: () => CORES.filter((c) => c.id === 3),
    })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    const jan = t.$('[data-janela="selecao-lote"]')
    assert.ok(jan, 'a janela abriu')
    assert.equal(jan.querySelector('[data-texto="titulo"]').textContent, 'Excluir selecionadas')
    assert.equal(jan.querySelector('[data-texto="frase"]').textContent, 'Excluir as 3 cores marcadas?')
    assert.deepEqual([...jan.querySelectorAll('[data-lista-selecao] li')].map((li) => li.textContent.trim()), ['Azul', 'Verde', 'Vermelho'])
    const botao = jan.querySelector('[data-acao="confirmar-selecao"]')
    assert.equal(botao.textContent.trim(), 'Excluir')
    assert.equal(botao.disabled, false, 'sem detalhe: liga logo')
    assert.match(botao.className, /btn-destructive/)
    await t.clicar(botao)
    assert.deepEqual(pedidos, [['1', '2', '3']], 'só os marcados e listados na janela')
    assert.equal(t.$('[data-janela="selecao-lote"]'), null)
    assert.equal(t.releituras, 1)
    const aviso = t.$('[data-aviso="resultado-selecao"]')
    assert.ok(aviso)
    assert.match(aviso.className, /text-destructive/)
    assert.equal(aviso.querySelector('[data-texto="resultado"]').textContent, '2 excluídas; 1 recusada:')
    assert.deepEqual([...aviso.querySelectorAll('[data-lista-recusados] li')].map((li) => li.textContent), ['Vermelho: Em uso em 3 produtos.'])
    assert.deepEqual(t.marcadas(), ['Vermelho'], 'o recusado continua marcado (a tela esvaziou e releu)')
    assert.equal(t.contador(), '1 cor · 1 selecionada')
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    t.fechar()
  }

  // Item por item (sem rota de lote), com o extra "Arquivar": o "N de M", a recusa com a frase de
  // hoje, o verbo da tela e a cor do botão.
  {
    const feitos = []
    const pausa = adiado()
    const t = montar({
      excluir: { lote: async () => ({}) },
      extras: [{
        chave: 'arquivar', rotulo: 'Arquivar', verbo: 'arquivad', andamento: true,
        umPorUm: async (c) => {
          if (c.id === 1) await pausa.p
          if (c.id === 2) throw erro(409, { message: 'Já arquivada.' })
          feitos.push(c.id)
        },
      }],
    })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="extra-arquivar"]')
    const jan = t.$('[data-janela="selecao-lote"]')
    assert.equal(jan.querySelector('[data-texto="titulo"]').textContent, 'Arquivar selecionadas')
    assert.match(jan.querySelector('[data-acao="confirmar-selecao"]').className, /btn-primary/)
    t.$('[data-acao="confirmar-selecao"]').click()
    await esperar()
    assert.equal(t.$('[data-acao="confirmar-selecao"]').textContent.replace(/\s+/g, ' ').trim(), '1 de 3…')
    assert.equal(t.$('[data-acao="cancelar-selecao"]').disabled, true, 'não fecha enquanto roda')
    pausa.resolver()
    await esperar()
    assert.deepEqual(feitos, [1, 3])
    assert.equal(t.$('[data-texto="resultado"]').textContent, '2 arquivadas; 1 recusada:')
    assert.deepEqual([...t.el.querySelectorAll('[data-lista-recusados] li')].map((li) => li.textContent), ['Verde: Já arquivada.'])
    assert.deepEqual(t.marcadas(), ['Verde'], 'os que passaram saem da seleção; o recusado fica')
    t.fechar()
  }

  // (e) 1.001 ids: recusa tudo sem chamar o servidor (lote ou item por item).
  {
    const muitos = Array.from({ length: 1001 }, (_, i) => ({ id: i + 1, nome: `Cor ${i + 1}` }))
    let chamou = 0
    const o = { idDe: (c) => c.id, nomeDe: (c) => c.nome }
    for (const acao of [{ chave: 'excluir', rotulo: 'Excluir', lote: async () => { chamou++; return {} } }, { chave: 'excluir', rotulo: 'Excluir', umPorUm: async () => { chamou++ } }]) {
      const r = await sel.rodarAcaoLote(acao, muitos, o)
      assert.deepEqual(r.feitos, [])
      assert.equal(r.recusados.length, 1001)
      assert.ok(r.recusados.every((x) => x.motivo === sel.MOTIVO_LIMITE_LOTE))
      assert.equal(r.recusados[0].nome, 'Cor 1')
    }
    assert.equal(chamou, 0)
    // 1.000 ainda vão.
    const r = await sel.rodarAcaoLote({ chave: 'excluir', rotulo: 'Excluir', lote: async (ids) => ({ excluidos: ids }) }, muitos.slice(0, 1000), o)
    assert.equal(r.feitos.length, 1000)
    // O lote não confia na resposta: id que não foi pedido não conta; o que não voltou é recusado.
    const r2 = await sel.rodarAcaoLote({ chave: 'excluir', rotulo: 'Excluir', lote: async () => ({ excluidos: ['1', '99'] }) }, muitos.slice(0, 2), o)
    assert.deepEqual(r2, { feitos: ['1'], recusados: [{ id: '2', nome: 'Cor 2', motivo: sel.MOTIVO_FALHA_LOTE }] })
    // A rota caiu: todos recusados com a frase.
    const r3 = await sel.rodarAcaoLote({ chave: 'excluir', rotulo: 'Excluir', lote: async () => { throw erro(403, 'Só administrador.') } }, muitos.slice(0, 2), o)
    assert.deepEqual(r3.recusados.map((x) => x.motivo), ['Só administrador.', 'Só administrador.'])
  }

  // (f) Janela com detalhe: Excluir só liga depois que ele chega; a confirmação extra só para o
  // item cujo detalhe a janela mostrou.
  {
    const chegada = adiado()
    const vistos = []
    const t = montar({
      excluir: {
        detalhe: () => chegada.p,
        umPorUm: async (c, ctx) => { vistos.push([c.id, ctx.detalheVisto]) },
      },
    })
    await esperar()
    await t.clicar(t.linha('Azul'))
    await t.clicar(t.linha('Verde'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.$('[data-acao="confirmar-selecao"]').disabled, true, 'sem o detalhe, desligado')
    assert.ok(t.$('[data-aviso="detalhe-carregando"]'))
    chegada.resolver({ 1: 'em uso em 3 produtos' })
    await esperar()
    assert.equal(t.$('[data-aviso="detalhe-carregando"]'), null)
    assert.equal(t.$('[data-acao="confirmar-selecao"]').disabled, false, 'o detalhe chegou: liga')
    assert.deepEqual([...t.el.querySelectorAll('[data-lista-selecao] li')].map((li) => li.textContent.replace(/\s+/g, ' ').trim()), ['Azul — em uso em 3 produtos', 'Verde'])
    await t.clicar('[data-acao="confirmar-selecao"]')
    assert.deepEqual(vistos, [[1, true], [2, false]])
    assert.equal(t.$('[data-texto="resultado"]').textContent, '2 excluídas.')
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }
  // (f) O detalhe que não chega deixa o botão desligado, com a frase.
  {
    const t = montar({ excluir: { detalhe: async () => { throw erro(500, 'Fora do ar.') }, umPorUm: async () => {} } })
    await esperar()
    await t.clicar(t.linha('Azul'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.$('[data-aviso="detalhe-erro"]').textContent, 'Fora do ar.')
    assert.equal(t.$('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar('[data-acao="cancelar-selecao"]')
    assert.equal(t.$('[data-janela="selecao-lote"]'), null)
    assert.deepEqual(t.marcadas(), ['Azul'], 'cancelar não mexe na seleção')
    t.fechar()
  }
  // (f) Campo de confirmação da tela (slot da janela): só liga depois de preenchido.
  {
    let foi = 0
    const t = montar({ comCampo: true, excluir: { botao: 'Excluir de vez', lote: async (ids) => { foi++; return { excluidos: ids } } } })
    await esperar()
    await t.clicar(t.linha('Vermelho'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.$('[data-texto="frase"]').textContent, 'Excluir a cor marcada?')
    const botao = t.$('[data-acao="confirmar-selecao"]')
    assert.equal(botao.textContent.trim(), 'Excluir de vez')
    assert.equal(botao.disabled, true, 'campo vazio: desligado')
    const campo = t.$('[data-janela="selecao-lote"] [data-confirmacao]')
    assert.ok(campo, 'o conteúdo da tela na janela')
    campo.value = 'EXCLUIR'
    campo.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(t.$('[data-acao="confirmar-selecao"]').disabled, false, 'preenchido: liga')
    await t.clicar('[data-acao="confirmar-selecao"]')
    assert.equal(foi, 1)
    t.fechar()
  }

  // (g) Sem permissão de excluir: lixeira desligada com a dica; sem nenhuma, as caixinhas também.
  {
    const t = montar({ excluir: { pode: false, lote: async () => ({}) } })
    await esperar()
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    assert.equal(lixeira.disabled, true)
    assert.equal(lixeira.title, 'Só administrador')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true, 'sem nenhuma permissão: Selecionar todos desligado')
    assert.ok([...t.el.querySelectorAll('[data-selecionar]')].every((i) => i.disabled), 'e as caixinhas das linhas')
    t.selecao.alternar(CORES[0])
    t.selecao.alternarTodos()
    assert.equal(t.selecao.selecionados.length, 0, 'nem pelo código')
    assert.equal(t.contador(), '3 cores · 0 selecionadas')
    t.fechar()
  }
  {
    // Pode arquivar mas não excluir: as caixinhas ligam; a lixeira segue desligada com a dica.
    const pode = Vue.ref(false)
    const t = montar({
      excluir: { pode, lote: async () => ({}) },
      extras: [{ chave: 'arquivar', rotulo: 'Arquivar', pode: true, lote: async () => ({}) }],
    })
    await esperar()
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, false)
    await t.clicar(t.linha('Azul'))
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Só administrador')
    assert.equal(t.$('[data-acao="extra-arquivar"]').disabled, false)
    assert.equal(t.$('[data-acao="extra-arquivar"]').title, 'Arquivar selecionadas')
    // A permissão que chega depois (ref da tela) liga a lixeira.
    pode.value = true
    await esperar()
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, false)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Excluir selecionadas')
    t.fechar()
  }

  // Guardar entre páginas (como o Estoque): a linha que sai da tela continua marcada e vai na janela.
  {
    const pagina = Vue.ref(1)
    const itens = Vue.computed(() => (pagina.value === 1 ? CORES.slice(0, 2) : CORES.slice(2)))
    const s = sel.useSelecaoLote({ itens, idDe: (c) => c.id, nomeDe: (c) => c.nome, singular: 'cor', plural: 'cores', genero: 'a', guardarEntrePaginas: true, total: 3, excluir: { lote: async () => ({}) } })
    s.alternar(CORES[0])
    pagina.value = 2
    await esperar()
    s.alternar(CORES[2])
    assert.deepEqual(s.selecionados.map((c) => c.nome), ['Azul', 'Vermelho'])
    assert.equal(s.contador, '3 cores · 2 selecionadas')
    await s.abrir(s.excluir)
    assert.deepEqual(s.janelaItens.map((c) => c.nome), ['Azul', 'Vermelho'])
    s.fechar()
  }

  console.log('selecao-lote: ok')
})().catch((e) => { console.error(e); process.exit(1) })
