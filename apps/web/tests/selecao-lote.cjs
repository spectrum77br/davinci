// Run from apps/web: node tests/selecao-lote.cjs
// M-550 (Harry 06/12/2026, regra 18 do PADRAO-ESTETICO): a peça comum do incluir/excluir "como
// Estoque › Produtos" — composables/useSelecaoLote.ts, components/SelecaoLoteBarra.vue,
// SelecaoLoteCaixa.vue e SelecaoLoteResultado.vue. Uma tela de mentira ("cores", sem dado real e
// sem rede) usa a peça numa tabela e em cartões; os cliques de verdade rodam num DOM do jsdom. Os
// casos do pedido:
//  (a) "3 cores · 0 selecionadas"; marcar 1: "1 selecionada" e o ×; o × limpa;
//  (b) sem marcadas: lixeira e extras desligados;
//  (c) trocar o filtro limpa a seleção (o Atualizar também; a releitura depois da ação não);
//  (d) lote com 2 que passam e 1 recusado: "2 excluídas", o recusado com o motivo e ainda marcado;
//  (e) 1.001 ids: recusa tudo sem chamar o servidor; a janela avisa e não liga o botão;
//  (f) janela com detalhe: Excluir só liga depois dele; com campo de confirmação: só depois de
//      preenchido; a confirmação extra por item só vai para o item cujo detalhe a janela mostrou;
//  (g) sem permissão de excluir: lixeira desligada com a dica; sem nenhuma, as caixinhas também.
// E o resto do contrato: extras (Arquivar; Inativar ↔ Ativar) com notas "já estava inativa", item
// por item com "N de M", `executar` da tela, guardar entre páginas, a caixinha que não abre a
// edição (linha e cartão), a rota de lote (rotaDeLote) e os textos (gênero, plural, verbo).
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
  return { comp: mod.exports.default, fonte }
}
const { comp: Barra, fonte: fonteBarra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa, fonte: fonteCaixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')
assert.doesNotMatch(ler('../composables/useSelecaoLote.ts'), /bling/i)
assert.doesNotMatch(ler('../components/SelecaoLote.LEIAME.md'), /bling/i)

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
const texto = (no) => no.textContent.replace(/\s+/g, ' ').trim()
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null

// A tela de mentira: as cores, um filtro (todas / fria / quente) que limpa a seleção, o Atualizar
// (limpa e relê), a tabela (ou os cartões) com a caixinha da peça, a barra e o aviso do fim. Clicar
// na linha/cartão "abre a edição" (conta em `edicoes`). `aoTerminar` relê (`relida` dá a lista nova).
function montar({ excluir = {}, extras = [], relida = null, comCampo = false, cartoes = false, opcoes = {}, aoTerminar = null } = {}) {
  const filtro = Vue.ref('todas')
  const versao = Vue.ref(0) // a "página" que a releitura pode mexer
  const lista = Vue.ref(CORES.map((c) => ({ ...c })))
  const campo = Vue.ref('')
  const visiveis = Vue.computed(() => lista.value.filter((c) => filtro.value === 'todas' || c.tipo === filtro.value))
  const edicoes = []
  let releituras = 0
  let selecao = null
  const reler = async () => {
    releituras++
    lista.value = [] // a tela que esvazia para reler
    await new Promise((r) => setTimeout(r, 0))
    lista.value = (relida ? relida(lista.value) : CORES).map((c) => ({ ...c }))
  }
  const Pagina = {
    setup() {
      selecao = sel.useSelecaoLote({
        itens: visiveis,
        idDe: (c) => c.id,
        nomeDe: (c) => c.nome,
        singular: 'cor',
        plural: 'cores',
        genero: 'a',
        limparAo: [filtro, versao],
        excluir: { dica: 'Só administrador', ...(comCampo ? { podeConfirmar: () => campo.value === 'EXCLUIR', aoAbrir: () => { campo.value = '' } } : {}), ...excluir },
        extras,
        aoTerminar: aoTerminar ? (r) => aoTerminar(r, { reler, versao }) : reler,
        ...opcoes,
      })
      const slots = comCampo
        ? { janela: () => Vue.h('input', { 'data-confirmacao': '', value: campo.value, onInput: (e) => { campo.value = e.target.value } }) }
        : {}
      const atualizar = async () => { selecao.limpar(); await reler() }
      return () => Vue.h('div', [
        Vue.h('div', { 'data-barra': '' }, [
          Vue.h('button', { 'data-acao': 'atualizar', onClick: atualizar }, 'Atualizar'),
          Vue.h(Barra, { selecao }, slots),
        ]),
        Vue.h(Resultado, { selecao }),
        cartoes
          ? Vue.h('div', { 'data-cartoes': '' }, visiveis.value.map((c) => Vue.h('div', {
            key: c.id, class: 'relative', 'data-cor': c.nome, onClick: () => edicoes.push(c.nome),
          }, [Vue.h(Caixa, { selecao, item: c, canto: true }), Vue.h('span', c.nome)])))
          : Vue.h('table', [Vue.h('tbody', visiveis.value.map((c) => Vue.h('tr', { key: c.id, 'data-cor': c.nome, onClick: () => edicoes.push(c.nome) }, [
            Vue.h('td', { onClick: (e) => e.stopPropagation() }, [Vue.h(Caixa, { selecao, item: c })]),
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
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const linha = (nome) => $(`[data-cor="${nome}"] input[data-selecionar]`)
  const marcadas = () => [...el.querySelectorAll('[data-cor]')].filter((tr) => tr.querySelector('input[data-selecionar]').checked).map((tr) => tr.dataset.cor)
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  return {
    el, $, clicar, linha, marcadas, contador, filtro, versao, lista, campo, edicoes,
    get selecao() { return selecao },
    get releituras() { return releituras },
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ---------------------------------------------------------------- os textos
  assert.equal(sel.contadorLote(3, 0, 'cor', 'cores', 'a'), '3 cores · 0 selecionadas')
  assert.equal(sel.contadorLote(1, 1, 'cor', 'cores', 'a'), '1 cor · 1 selecionada')
  assert.equal(sel.contadorLote(1620, 2, 'produto', 'produtos'), '1.620 produtos · 2 selecionados')
  assert.equal(sel.contadorLote(16, 0, 'modelo', 'modelos', 'o'), '16 modelos · 0 selecionados')
  assert.equal(sel.resultadoLoteTexto({ feitos: ['1', '2'], recusados: [] }, 'excluíd', 'a'), '2 excluídas.')
  assert.equal(sel.resultadoLoteTexto({ feitos: ['1'], recusados: [] }, 'excluíd', 'a'), '1 excluída.')
  assert.equal(sel.resultadoLoteTexto({ feitos: ['1'], recusados: [{ id: '3', nome: 'x', motivo: 'y' }] }, 'arquivad', 'o'), '1 arquivado; 1 recusado:')
  assert.equal(sel.resultadoLoteTexto({ feitos: [], recusados: [{ id: '3', nome: 'x', motivo: 'y' }, { id: '4', nome: 'z', motivo: 'y' }] }, 'removid', 'o'), '0 removidos; 2 recusados:')
  // O verbo vem do rótulo (a tela pode trocar): removidos, desabilitados, arquivadas, inativadas.
  assert.deepEqual(['Excluir', 'Arquivar', 'Desarquivar', 'Inativar', 'Ativar', 'Desabilitar', 'Remover', 'Desativar'].map(sel.participioLote),
    ['excluíd', 'arquivad', 'desarquivad', 'inativad', 'ativad', 'desabilitad', 'removid', 'desativad'])
  assert.deepEqual(['Excluir', 'Arquivar', 'Remover', 'Desabilitar'].map(sel.gerundioLote), ['Excluindo', 'Arquivando', 'Removendo', 'Desabilitando'])
  assert.equal(sel.erroLote(erro(409, { mensagem: 'Em uso.' })), 'Em uso.')
  assert.equal(sel.erroLote(erro(409, { message: 'Em uso.' })), 'Em uso.')
  assert.equal(sel.erroLote(erro(403, 'Só administrador.')), 'Só administrador.')
  assert.equal(sel.erroLote(erro(403, { code: 'admin_only' })), 'Só administrador.', 'o código da permissão vira a frase')
  assert.equal(sel.erroLote(erro(403, { code: 'forbidden', resource: 'marcas', action: 'delete' })), 'Sem permissão.')
  assert.equal(sel.erroLote(new Error('rede')), sel.MOTIVO_FALHA_LOTE)
  assert.equal(sel.detalheTextoLote('em uso em 3 produtos'), 'em uso em 3 produtos')
  assert.equal(sel.detalheTextoLote({ texto: 'Celular', produtos: 3 }), 'Celular')
  assert.equal(sel.detalheTextoLote({ produtos: 3 }), '')

  // ---------------------------------------------------------------- o desenho (o da M-543)
  assert.match(fonteBarra, /class="btn btn-sm h-7 w-7 p-0 max-lg:w-10"/, 'lixeira quadrada de 28px (40px no celular)')
  assert.match(fonteBarra, /<span class="flex items-center gap-1 whitespace-nowrap text-xs text-muted-foreground" data-contador>/, 'contador 12px cinza')
  assert.match(fonteBarra, /class="inline-flex size-5 items-center justify-center rounded text-sm leading-none hover:bg-muted"/, '× de 20px')
  assert.match(fonteBarra, /class="size-4 shrink-0 accent-primary"/, 'Selecionar todos: caixinha de 16px na cor do tema')
  assert.match(fonteBarra, /<Teleport to="body">/, 'a janela no <body>, por cima da barra')
  assert.match(fonteCaixa, /class="size-4 align-middle accent-primary"/, 'a caixinha da linha: 16px na cor do tema')

  // A barra: Selecionar todos | extras | lixeira | contador, nesta ordem; o + Incluir é da tela.
  {
    const t = montar({ excluir: { lote: async () => ({}) }, extras: [{ chave: 'arquivar', rotulo: 'Arquivar', lote: async () => ({}) }] })
    await esperar()
    const html = t.$('[data-selecao]').innerHTML
    const ordem = ['data-acao="selecionar-todos"', 'data-acao="extra-arquivar"', 'data-acao="excluir-selecionados"', 'data-contador'].map((s) => html.indexOf(s))
    assert.ok(ordem.every((i, k) => i >= 0 && (k === 0 || i > ordem[k - 1])), 'Selecionar todos, extras, lixeira, contador')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').getAttribute('aria-label'), 'Excluir selecionadas')
    assert.ok(t.$('[data-acao="excluir-selecionados"] [data-icone="Trash2"]'), 'a lixeira')
    assert.equal(t.$('[data-acao="incluir"]'), null, 'o + Incluir é da tela')
    t.fechar()
  }

  // (a) e (b): o contador, o × e os botões desligados sem marcadas; a caixinha não abre a edição.
  {
    const t = montar({ excluir: { lote: async () => ({}) }, extras: [{ chave: 'arquivar', rotulo: 'Arquivar', lote: async () => ({}) }] })
    await esperar()
    assert.equal(t.contador(), '3 cores · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'sem o × sem marcadas')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true, '(b) lixeira desligada')
    assert.equal(t.$('[data-acao="extra-arquivar"]').disabled, true, '(b) extra desligado')
    await t.clicar(t.$('[data-acao="excluir-selecionados"]'))
    assert.equal(janela(), null, 'desligada não abre')
    await t.clicar(t.linha('Verde'))
    assert.equal(t.contador(), '3 cores · 1 selecionada')
    assert.deepEqual(t.marcadas(), ['Verde'])
    assert.deepEqual(t.edicoes, [], 'a caixinha só marca: não abre a edição')
    assert.equal(t.linha('Verde').getAttribute('aria-label'), 'Selecionar Verde')
    assert.ok(t.$('[data-acao="limpar-selecao"]'), 'o × aparece')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, false)
    assert.equal(t.$('[data-acao="extra-arquivar"]').disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '3 cores · 0 selecionadas', 'o × limpa')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    // Clicar na linha (fora da caixinha) é da tela: abre a edição e não marca.
    await t.clicar(t.$('[data-cor="Azul"] td:nth-child(2)'))
    assert.deepEqual(t.edicoes, ['Azul'])
    assert.deepEqual(t.marcadas(), [])
    // Selecionar todos: as visíveis; de novo, desmarca.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), ['Azul', 'Verde', 'Vermelho'])
    assert.equal(t.contador(), '3 cores · 3 selecionadas')
    assert.equal(t.$('[data-acao="selecionar-todos"]').checked, true)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }

  // Cartões: a caixinha no canto; clicar nela não abre o cartão.
  {
    const t = montar({ cartoes: true, excluir: { lote: async () => ({}) } })
    await esperar()
    const caixa = t.$('[data-cor="Verde"] [data-caixa-selecao]')
    assert.match(caixa.className, /absolute left-2 top-2/, 'no canto de cima à esquerda')
    await t.clicar(t.linha('Verde'))
    assert.deepEqual(t.marcadas(), ['Verde'])
    assert.deepEqual(t.edicoes, [], 'o cartão não abriu')
    await t.clicar(caixa) // o canto em volta da caixinha também não abre
    assert.deepEqual(t.edicoes, [])
    await t.clicar(t.$('[data-cor="Azul"] span:last-child'))
    assert.deepEqual(t.edicoes, ['Azul'], 'o resto do cartão abre')
    assert.equal(t.contador(), '3 cores · 1 selecionada')
    t.fechar()
  }

  // (c) Trocar o filtro limpa a seleção; o Atualizar também; "Selecionar todos" só as do filtro.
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
    await t.clicar(t.linha('Verde'))
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.releituras, 1)
    assert.deepEqual(t.marcadas(), [], 'o Atualizar limpou')
    assert.equal(t.contador(), '3 cores · 0 selecionadas')
    t.fechar()
  }

  // (d) Lote: 2 passam, 1 recusado com o motivo; o recusado segue marcado depois da releitura
  // (a tela esvazia a lista para reler e ainda mexe na "página" no meio).
  {
    const pedidos = []
    const t = montar({
      excluir: {
        lote: async (ids, ctx) => {
          pedidos.push([ids, ctx.confirmados])
          return { excluidos: ['1', 2], recusados: [{ id: '3', nome: 'Vermelho', motivo: 'Em uso em 3 produtos.' }], notas: [] }
        },
      },
      relida: () => CORES.filter((c) => c.id === 3),
      aoTerminar: async (_r, { reler, versao }) => { versao.value++; await reler() },
    })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(janela(), 'a janela abriu (no body)')
    assert.equal(t.el.querySelector('[data-janela]'), null, 'fora da barra')
    assert.equal(naJanela('[data-texto="titulo"]').textContent, 'Excluir selecionadas')
    assert.equal(naJanela('[data-texto="frase"]').textContent, 'Excluir as 3 cores marcadas?')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), ['Azul', 'Verde', 'Vermelho'])
    const botao = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(botao.textContent.trim(), 'Excluir')
    assert.equal(botao.disabled, false, 'sem detalhe: liga logo')
    assert.match(botao.className, /btn-destructive/)
    await t.clicar(botao)
    assert.deepEqual(pedidos, [[['1', '2', '3'], []]], 'só os marcados e listados na janela; nenhum confirmado por padrão')
    assert.equal(janela(), null)
    assert.equal(t.releituras, 1)
    const aviso = t.$('[data-aviso="resultado-selecao"]')
    assert.ok(aviso)
    assert.match(aviso.className, /text-destructive/)
    assert.equal(aviso.querySelector('[data-texto="resultado"]').textContent, '2 excluídas; 1 recusada:')
    assert.deepEqual([...aviso.querySelectorAll('[data-lista-recusados] li')].map((li) => li.textContent), ['Vermelho: Em uso em 3 produtos.'])
    assert.deepEqual(t.marcadas(), ['Vermelho'], 'o recusado continua marcado (a releitura não limpou)')
    assert.equal(t.contador(), '1 cor · 1 selecionada')
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    t.fechar()
  }
  // (d) A resposta não manda: id que não foi pedido não conta; o que não voltou é recusado.
  {
    const o = { idDe: (c) => c.id, nomeDe: (c) => c.nome }
    const r = await sel.rodarAcaoLote({ chave: 'excluir', rotulo: 'Excluir', lote: async () => ({ excluidos: ['1', '99'] }) }, CORES.slice(0, 2), o)
    assert.deepEqual(r, { feitos: ['1'], recusados: [{ id: '2', nome: 'Verde', motivo: sel.MOTIVO_FALHA_LOTE }], notas: [] })
    // A chave dos extras ("arquivados") vale como a dos que passaram; a frase do fim vem junto.
    const r2 = await sel.rodarAcaoLote({ chave: 'arquivar', rotulo: 'Arquivar', lote: async () => ({ arquivados: [1, 2], recusados: [], notas: [{ id: 2, motivo: 'já estava arquivada' }], mensagem: 'Pronto.' }) }, CORES.slice(0, 2), o)
    assert.deepEqual(r2, { feitos: ['1', '2'], recusados: [], notas: [{ id: '2', nome: 'Verde', motivo: 'já estava arquivada' }], mensagem: 'Pronto.' })
    // A rota caiu (ex. sem permissão): todos recusados com a frase.
    const r3 = await sel.rodarAcaoLote({ chave: 'excluir', rotulo: 'Excluir', lote: async () => { throw erro(403, { code: 'admin_only' }) } }, CORES.slice(0, 2), o)
    assert.deepEqual(r3.recusados.map((x) => x.motivo), ['Só administrador.', 'Só administrador.'])
    assert.deepEqual(r3.feitos, [])
  }

  // Item por item (sem rota de lote), com o extra "Arquivar": o "N de M", a recusa com a frase de
  // hoje, o verbo do rótulo e a cor do botão.
  {
    const feitos = []
    const pausa = adiado()
    const t = montar({
      excluir: { lote: async () => ({}) },
      extras: [{
        chave: 'arquivar', rotulo: 'Arquivar', andamento: true,
        umPorUm: async (c) => {
          if (c.id === 1) await pausa.p
          if (c.id === 2) throw erro(409, { mensagem: 'Já arquivada.' })
          feitos.push(c.id)
          return 'ok' // o que a rota de hoje responde não vira nota
        },
      }],
    })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="extra-arquivar"]')
    assert.equal(naJanela('[data-texto="titulo"]').textContent, 'Arquivar selecionadas')
    assert.equal(naJanela('[data-texto="frase"]').textContent, 'Arquivar as 3 cores marcadas?')
    assert.match(naJanela('[data-acao="confirmar-selecao"]').className, /btn-primary/)
    naJanela('[data-acao="confirmar-selecao"]').click()
    await esperar()
    assert.equal(texto(naJanela('[data-acao="confirmar-selecao"]')), 'Arquivando 1 de 3…')
    assert.equal(naJanela('[data-acao="cancelar-selecao"]').disabled, true, 'não fecha enquanto roda')
    janela().click() // nem clicando fora
    await esperar()
    assert.ok(janela())
    pausa.resolver()
    await esperar()
    assert.deepEqual(feitos, [1, 3])
    assert.equal(t.$('[data-texto="resultado"]').textContent, '2 arquivadas; 1 recusada:')
    assert.deepEqual([...t.el.querySelectorAll('[data-lista-recusados] li')].map((li) => li.textContent), ['Verde: Já arquivada.'])
    assert.equal(t.$('[data-lista-notas]'), null)
    assert.deepEqual(t.marcadas(), ['Verde'], 'os que passaram saem da seleção; o recusado fica')
    t.fechar()
  }

  // Extras que trocam com a aba (Inativar ↔ Ativar), com a nota "já estava inativa": conta como
  // feita e sai da seleção; só a recusada por regra fica.
  {
    const inativas = Vue.ref(false)
    const inativar = { chave: 'inativar', rotulo: 'Inativar', lote: async (ids) => ({ inativados: ids.filter((id) => id !== '3'), notas: [{ id: '2', motivo: 'já estava inativa' }], recusados: [{ id: '3', motivo: 'Sem permissão.' }] }) }
    const ativar = { chave: 'ativar', rotulo: 'Ativar', lote: async (ids) => ({ ativados: ids }) }
    const t = montar({ excluir: { lote: async () => ({}) }, extras: () => (inativas.value ? [ativar] : [inativar]) })
    await esperar()
    assert.ok(t.$('[data-acao="extra-inativar"]'))
    assert.equal(t.$('[data-acao="extra-ativar"]'), null)
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="extra-inativar"]')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.$('[data-texto="resultado"]').textContent, '2 inativadas; 1 recusada:')
    assert.deepEqual([...t.el.querySelectorAll('[data-lista-notas] li')].map((li) => li.textContent), ['Verde: já estava inativa'])
    assert.deepEqual(t.marcadas(), ['Vermelho'], 'a "já estava" saiu da seleção; a recusada ficou')
    inativas.value = true
    await esperar()
    assert.equal(t.$('[data-acao="extra-inativar"]'), null)
    assert.ok(t.$('[data-acao="extra-ativar"]'), 'na aba das inativas, Ativar')
    await t.clicar('[data-acao="extra-ativar"]')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.$('[data-texto="resultado"]').textContent, '1 ativada.')
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }

  // `executar`: a tela faz a ação do jeito dela (ex. um pedido por grupo) e conta o "N de M" das
  // linhas da janela; o resultado volta por item.
  {
    const pausa = adiado()
    const t = montar({
      excluir: {
        andamento: true,
        executar: async (itens, ctx) => {
          ctx.aoAndar(0, 2)
          await pausa.p
          ctx.aoAndar(1, 2)
          return { excluidos: itens.filter((c) => c.tipo === 'fria').map((c) => c.id), recusados: [{ id: 3, motivo: 'O estorno foi recusado lá fora.' }] }
        },
      },
    })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    naJanela('[data-acao="confirmar-selecao"]').click()
    await esperar()
    assert.equal(texto(naJanela('[data-acao="confirmar-selecao"]')), 'Excluindo 1 de 2…')
    pausa.resolver()
    await esperar()
    assert.equal(t.$('[data-texto="resultado"]').textContent, '2 excluídas; 1 recusada:')
    assert.deepEqual(t.marcadas(), ['Vermelho'])
    t.fechar()
  }

  // (e) 1.001 ids: recusa tudo sem chamar o servidor (lote ou item por item).
  {
    const muitos = Array.from({ length: 1001 }, (_, i) => ({ id: i + 1, nome: `Cor ${i + 1}`, tipo: 'fria' }))
    let chamou = 0
    const o = { idDe: (c) => c.id, nomeDe: (c) => c.nome }
    for (const acao of [
      { chave: 'excluir', rotulo: 'Excluir', lote: async () => { chamou++; return {} } },
      { chave: 'excluir', rotulo: 'Excluir', umPorUm: async () => { chamou++ } },
      { chave: 'excluir', rotulo: 'Excluir', executar: async () => { chamou++; return {} } },
    ]) {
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
    // Na tela: a janela avisa, não pede o detalhe e o botão não liga.
    let detalhou = 0
    const t = montar({ excluir: { detalhe: async () => { detalhou++; return {} }, lote: async () => { chamou++; return {} } }, relida: () => muitos })
    await esperar()
    t.lista.value = muitos.map((c) => ({ ...c }))
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 cores · 1.001 selecionadas')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(naJanela('[data-aviso="limite"]').textContent, sel.MOTIVO_LIMITE_LOTE)
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null)
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.selecao.confirmar()
    assert.equal(detalhou, 0)
    assert.equal(chamou, 0)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  // (f) Janela com detalhe: Excluir só liga depois que ele chega; a confirmação extra só para o
  // item cujo detalhe a janela mostrou (item por item: `detalheVisto`).
  {
    const chegada = adiado()
    const vistos = []
    const t = montar({
      excluir: {
        detalhe: () => chegada.p,
        umPorUm: async (c, ctx) => { vistos.push([c.id, ctx.detalheVisto, ctx.detalhe ?? null]) },
      },
    })
    await esperar()
    await t.clicar(t.linha('Azul'))
    await t.clicar(t.linha('Verde'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true, 'sem o detalhe, desligado')
    assert.ok(naJanela('[data-aviso="detalhe-carregando"]'))
    assert.equal(texto(naJanela('[data-aviso="detalhe-carregando"]')), 'Conferindo…')
    chegada.resolver({ 1: 'em uso em 3 produtos' })
    await esperar()
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null)
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false, 'o detalhe chegou: liga')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), ['Azul — em uso em 3 produtos', 'Verde'])
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(vistos, [[1, true, 'em uso em 3 produtos'], [2, false, null]])
    assert.equal(t.$('[data-texto="resultado"]').textContent, '2 excluídas.')
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }
  // (f) Com a rota de lote: o detalhe é o "só conferir" da mesma rota, os recusados dele aparecem
  // como o detalhe, e a exclusão leva `confirmados` = só os que a janela mostrou.
  {
    const corpos = []
    const api = async (url, opts) => {
      corpos.push([url, opts.method, opts.body])
      if (opts.body.so_conferir) return { detalhes: { 1: 'sem uso', 3: { texto: 'em uso em 2 produtos', produtos: 2 } }, recusados: [{ id: '2', nome: 'Verde', motivo: 'fixo, não pode sair' }] }
      return { excluidos: ['1'], recusados: [{ id: '2', motivo: 'fixo, não pode sair' }, { id: '3', motivo: 'em uso em 2 produtos' }], notas: [] }
    }
    const rota = sel.rotaDeLote({ api, url: '/api/cores/excluir-varios', idDe: (c) => c.id, corpo: () => ({ destino: null }) })
    const t = montar({ excluir: { ...rota } })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), ['Azul — sem uso', 'Verde — fixo, não pode sair', 'Vermelho — em uso em 2 produtos'])
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    // O Verde só mostrou o motivo da recusa da conferência: não vale como confirmado.
    assert.deepEqual(corpos, [
      ['/api/cores/excluir-varios', 'POST', { destino: null, ids: ['1', '2', '3'], so_conferir: true }],
      ['/api/cores/excluir-varios', 'POST', {
        destino: null, ids: ['1', '2', '3'], confirmados: ['1', '3'], vistos: { 1: 'sem uso', 3: 'em uso em 2 produtos' },
      }],
    ])
    assert.deepEqual(t.marcadas(), ['Verde', 'Vermelho'])
    t.fechar()
  }
  // (f) O detalhe que não chega deixa o botão desligado, com a frase e o "Tentar de novo".
  {
    let vez = 0
    const t = montar({ excluir: { detalhe: async () => { if (!vez++) throw erro(500, 'Fora do ar.'); return { 1: 'sem uso' } }, umPorUm: async () => {} } })
    await esperar()
    await t.clicar(t.linha('Azul'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(naJanela('[data-aviso="detalhe-erro"] span')), 'Fora do ar.')
    assert.equal(texto(naJanela('[data-acao="detalhe-de-novo"]')), 'Tentar de novo')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="detalhe-de-novo"]'))
    assert.equal(naJanela('[data-aviso="detalhe-erro"]'), null)
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(t.marcadas(), ['Azul'], 'cancelar não mexe na seleção')
    t.fechar()
  }
  // (f) Campo de confirmação da tela (slot da janela): só liga depois de preenchido; ao abrir de
  // novo, a tela zera o campo (aoAbrir). Botão, título e frase da tela; sem a lista (a frase já diz).
  {
    let foi = 0
    const t = montar({
      comCampo: true,
      excluir: {
        botao: 'Excluir de vez', titulo: 'Excluir empresas', lista: false,
        frase: (l) => `${l.length === 1 ? 'Será excluída' : 'Serão excluídas'}: ${l.map((c) => c.nome).join(', ')}.`,
        lote: async (ids) => { foi++; return { excluidos: ids } },
      },
    })
    await esperar()
    await t.clicar(t.linha('Vermelho'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(naJanela('[data-texto="titulo"]').textContent, 'Excluir empresas')
    assert.equal(naJanela('[data-texto="frase"]').textContent, 'Será excluída: Vermelho.')
    assert.equal(naJanela('[data-lista-selecao]'), null)
    const botao = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(botao.textContent.trim(), 'Excluir de vez')
    assert.equal(botao.disabled, true, 'campo vazio: desligado')
    const campo = naJanela('[data-confirmacao]')
    assert.ok(campo, 'o conteúdo da tela na janela')
    campo.value = 'EXCLUIR'
    campo.dispatchEvent(new window.Event('input'))
    await esperar()
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false, 'preenchido: liga')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.campo.value, '', 'a janela nova começa com o campo vazio')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    t.campo.value = 'EXCLUIR'
    await esperar()
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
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
    assert.equal(t.$('[data-acao="selecionar-todos"]').closest('label').title, 'Só administrador')
    assert.ok([...t.el.querySelectorAll('[data-selecionar]')].every((i) => i.disabled), 'e as caixinhas das linhas')
    assert.equal(t.$('[data-caixa-selecao]').title, 'Só administrador')
    t.selecao.alternar(CORES[0])
    t.selecao.alternarTodos()
    await t.selecao.abrir(t.selecao.excluir)
    assert.equal(t.selecao.selecionados.length, 0, 'nem pelo código')
    assert.equal(janela(), null)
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
  {
    // A tela diz quem marca (ex. Operação › Produtos: a caixinha serve a outras ações): marca sem
    // poder excluir; só a lixeira desliga, com a dica.
    const t = montar({ excluir: { pode: false, dica: 'Só administrador', lote: async () => ({}) }, opcoes: { podeMarcar: true } })
    await esperar()
    await t.clicar(t.linha('Verde'))
    assert.deepEqual(t.marcadas(), ['Verde'])
    assert.equal(t.$('[data-acao="excluir-selecionados"]').disabled, true)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Só administrador')
    t.fechar()
  }

  // Guardar entre páginas (como o Estoque): a linha que sai da tela continua marcada, conta e vai na
  // janela; o detalhe pela consulta de hoje, um por vez (detalheItemPorItem).
  {
    const pagina = Vue.ref(1)
    const itens = Vue.computed(() => (pagina.value === 1 ? CORES.slice(0, 2) : CORES.slice(2)))
    const consultas = []
    const s = sel.useSelecaoLote({
      itens, idDe: (c) => c.id, nomeDe: (c) => c.nome, singular: 'cor', plural: 'cores', genero: 'a', guardarEntrePaginas: true, total: 3,
      excluir: {
        detalhe: sel.detalheItemPorItem((c) => c.id, async (c) => { consultas.push(c.id); if (c.id === 3) throw erro(404, { code: 'not_found' }); return 'sem uso' }),
        umPorUm: async () => {},
      },
    })
    s.alternar(CORES[0])
    pagina.value = 2
    await esperar()
    s.alternar(CORES[2])
    assert.deepEqual(s.selecionados.map((c) => c.nome), ['Azul', 'Vermelho'])
    assert.equal(s.contador, '3 cores · 2 selecionadas')
    await s.abrir(s.excluir)
    assert.deepEqual(s.janelaItens.map((c) => c.nome), ['Azul', 'Vermelho'])
    assert.deepEqual(consultas, [1, 3])
    assert.deepEqual(s.janelaItens.map((c) => s.detalheTexto(c)), ['sem uso', 'Não encontrado.'])
    s.fechar()
  }

  // Revisão: a consulta que FALHOU mostra o motivo mas não confirma o item (nem no item por item,
  // nem na rota de lote); só o detalhe de verdade confirma.
  {
    const vistos = []
    const consulta = sel.detalheItemPorItem((c) => c.id, async (c) => {
      if (c.id === 2) throw new Error('rede')
      return c.id === 1 ? 'em uso em 3 produtos' : { texto: 'sem uso', produtos: 0 }
    })
    const t = montar({ excluir: { detalhe: consulta, umPorUm: async (c, ctx) => { vistos.push([c.id, ctx.detalheVisto]) } } })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto),
      ['Azul — em uso em 3 produtos', `Verde — ${sel.MOTIVO_FALHA_LOTE}`, 'Vermelho — sem uso'])
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(vistos, [[1, true], [2, false], [3, true]])
    assert.equal(sel.detalheVistoLote(sel.detalheFalhouLote('x')), false)
    assert.equal(sel.detalheVistoLote(''), false)
    assert.equal(sel.detalheVistoLote({ produtos: 3 }), true)
    t.fechar()
  }
  // Revisão: a rota que não conhece o "só conferir" (respondeu como exclusão) não liga o botão.
  {
    const api = async (_url, opts) => ({ excluidos: opts.body.ids, recusados: [] })
    const rota = sel.rotaDeLote({ api, url: '/api/x/excluir-varios', idDe: (c) => c.id })
    const t = montar({ excluir: { ...rota } })
    await esperar()
    await t.clicar(t.linha('Azul'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(naJanela('[data-aviso="detalhe-erro"] span')), sel.MOTIVO_SEM_CONFERIR)
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }
  // Revisão: só a lista da chave da ação conta como feita; outra lista da resposta não tira
  // ninguém da seleção.
  {
    const o = { idDe: (c) => c.id, nomeDe: (c) => c.nome }
    const r = await sel.rodarAcaoLote({ chave: 'arquivar', rotulo: 'Arquivar', lote: async () => ({ pendentes: ['1', '2'], arquivados: [] }) }, CORES.slice(0, 2), o)
    assert.deepEqual(r.feitos, [])
    assert.deepEqual(r.recusados.map((x) => x.id), ['1', '2'])
    const r2 = await sel.rodarAcaoLote({ chave: 'arquivar', rotulo: 'Arquivar', lote: async () => ({ avisos: ['1'], arquivados: ['2'] }) }, CORES.slice(0, 2), o)
    assert.deepEqual(r2.feitos, ['2'])
    // A chave da tela (`resposta`) e a do verbo trocado (Excluir com verbo 'removid': 'excluidos').
    const r3 = await sel.rodarAcaoLote({ chave: 'mover', rotulo: 'Mover', resposta: 'movidos_para_e', lote: async () => ({ movidos_para_e: [1] }) }, CORES.slice(0, 1), o)
    assert.deepEqual(r3.feitos, ['1'])
    const r4 = await sel.rodarAcaoLote({ chave: 'excluir', rotulo: 'Excluir', verbo: 'removid', lote: async () => ({ excluidos: [1] }) }, CORES.slice(0, 1), o)
    assert.deepEqual(r4.feitos, ['1'])
    const r5 = await sel.rodarAcaoLote({ chave: 'desabilitar', rotulo: 'Desabilitar', lote: async () => ({ desabilitados: [1] }) }, CORES.slice(0, 1), o)
    assert.deepEqual(r5.feitos, ['1'])
  }
  // Revisão: com a janela aberta, a seleção que muda (a volta do navegador troca a sub-aba e
  // limpa; a releitura tira uma linha) muda a janela: nunca vai linha que deixou de ser marcada.
  {
    const lotes = []
    const t = montar({ excluir: { lote: async (ids) => { lotes.push(ids); return { excluidos: ids } } } })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.ok(janela())
    t.filtro.value = 'quente' // limparAo, com a janela aberta
    await esperar()
    assert.equal(janela(), null, 'a seleção limpou: a janela fechou')
    assert.deepEqual(lotes, [])
    t.filtro.value = 'todas'
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    t.lista.value = CORES.filter((c) => c.id !== 2).map((c) => ({ ...c })) // outra aba tirou o Verde
    await esperar()
    assert.equal(janela(), null, 'a seleção perdeu o Verde: a janela fechou')
    assert.deepEqual(t.marcadas(), ['Azul', 'Vermelho'])
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual([...janela().querySelectorAll('[data-lista-selecao] li')].map(texto), ['Azul', 'Vermelho'])
    assert.equal(naJanela('[data-texto="frase"]').textContent, 'Excluir as 2 cores marcadas?')
    // Releitura que troca as linhas por versões novas (mesmos ids): a janela continua.
    t.lista.value = t.lista.value.map((c) => ({ ...c }))
    await esperar()
    assert.ok(janela())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(lotes, [['1', '3']], 'só o que continuou marcado e listado')
    t.fechar()
  }
  // Revisão: o × que a pessoa clica enquanto a tela relê depois da ação vale (os recusados não
  // voltam a ser marcados por cima); sem mexer, o recusado continua marcado.
  {
    const pausa = adiado()
    const t = montar({
      excluir: { lote: async () => ({ excluidos: ['1'], recusados: [{ id: '2', motivo: 'Em uso.' }] }) },
      aoTerminar: async (_r, { reler }) => { await pausa.p; await reler() },
    })
    await esperar()
    await t.clicar(t.linha('Azul'))
    await t.clicar(t.linha('Verde'))
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.marcadas(), ['Verde'])
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.deepEqual(t.marcadas(), [])
    pausa.resolver()
    await esperar()
    assert.deepEqual(t.marcadas(), [], 'o × da pessoa valeu')
    // Resposta torta (notas/recusados que não são lista): não quebra; o que passou conta.
    const r = await sel.rodarAcaoLote({ chave: 'excluir', rotulo: 'Excluir', lote: async () => ({ excluidos: [1], notas: {}, recusados: 'x' }) }, CORES.slice(0, 2), { idDe: (c) => c.id, nomeDe: (c) => c.nome })
    assert.deepEqual(r.feitos, ['1'])
    assert.deepEqual(r.recusados.map((x) => x.id), ['2'])
    t.fechar()
  }
  // Revisão: clique duplo no Excluir manda uma vez só; erro de rede no meio do item por item é
  // recusa (nunca "excluída") e o item segue marcado.
  {
    const pausa = adiado()
    const chamadas = []
    const t = montar({
      excluir: {
        andamento: true,
        umPorUm: async (c) => {
          chamadas.push(c.id)
          if (c.id === 1) await pausa.p
          if (c.id === 2) throw new TypeError('Failed to fetch')
        },
      },
    })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar('[data-acao="excluir-selecionados"]') // a lixeira duas vezes: uma janela só
    assert.equal(document.querySelectorAll('[data-janela="selecao-lote"]').length, 1)
    const botao = naJanela('[data-acao="confirmar-selecao"]')
    botao.click()
    botao.click()
    const terceira = t.selecao.confirmar()
    await esperar()
    pausa.resolver()
    await terceira
    await esperar()
    assert.deepEqual(chamadas, [1, 2, 3], 'cada um uma vez')
    assert.equal(t.$('[data-texto="resultado"]').textContent, '2 excluídas; 1 recusada:')
    assert.deepEqual([...t.el.querySelectorAll('[data-lista-recusados] li')].map((li) => li.textContent), [`Verde: ${sel.MOTIVO_FALHA_LOTE}`])
    assert.deepEqual(t.marcadas(), ['Verde'])
    t.fechar()
  }
  // Revisão: o foco vai para a janela (Esc fecha, o Tab não sai dela) e volta à lixeira.
  {
    const t = montar({ excluir: { lote: async () => ({}) } })
    await esperar()
    await t.clicar(t.linha('Azul'))
    const lixeira = t.$('[data-acao="excluir-selecionados"]')
    lixeira.focus()
    await t.clicar(lixeira)
    const caixa = naJanela('[role="dialog"]')
    assert.equal(document.activeElement, caixa, 'o foco foi para a janela')
    const cancelar = naJanela('[data-acao="cancelar-selecao"]')
    const excluirBotao = naJanela('[data-acao="confirmar-selecao"]')
    excluirBotao.focus()
    caixa.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }))
    assert.equal(document.activeElement, cancelar, 'Tab no último volta ao primeiro')
    cancelar.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true }))
    assert.equal(document.activeElement, excluirBotao, 'Shift+Tab no primeiro vai ao último')
    caixa.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await esperar()
    assert.equal(janela(), null, 'Esc fechou')
    assert.equal(document.activeElement, lixeira, 'o foco voltou à lixeira')
    assert.deepEqual(t.marcadas(), ['Azul'])
    t.fechar()
  }

  console.log('selecao-lote: ok')
})().catch((e) => { console.error(e); process.exit(1) })
