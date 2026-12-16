// Run from apps/web: node tests/pricing-resumo-ordem-colunas.cjs
// Tabela de Preços › Resumo — M-479 (04/12/2026): no Layout ▾, arrastar a linha troca Resumo, Erro e
// Melhoria de lugar entre si; as 6 primeiras colunas ficam paradas. Num DOM de mentira (jsdom), o
// PrecosResumo.vue inteiro com a peça comum de verdade (composables/useOrdemColunas.ts; as regras dela em
// ordem-colunas.cjs). Só dados FALSOS.
// M-828 (13/12/2026): a coluna Erro (Sim/Não) saiu e o "Resumo" se chama "Erro" (chave 'resumo'): as
// colunas que trocam de lugar são duas, Erro (resumo) e Melhoria. A 1ª coluna é a caixinha de seleção
// (a peça do excluir em massa, aqui com dublês; testada em gerentes-m828.cjs). A leitura continua com
// Erro = Sim (a linha sem erro não aparece). A chave guardada com 'erro' não quebra.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { pretendToBeVisual: true, url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'Document', 'ShadowRoot', 'getComputedStyle', 'localStorage']) {
  Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
globalThis.requestAnimationFrame = () => 0
globalThis.cancelAnimationFrame = () => {}
// O jsdom não desenha: no menu, linha de 24px e caixa aberta do Filtrar de 72px.
const alturaDe = (el) => 24 + (el.querySelector('[data-caixa-filtro]') ? 72 : 0)
window.HTMLElement.prototype.getBoundingClientRect = function rect() {
  let top = 0
  for (let el = this.previousElementSibling; el; el = el.previousElementSibling) top += alturaDe(el)
  return { top, bottom: top + alturaDe(this), height: alturaDe(this) }
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
const rodar = (fonte, requerer, fora = {}) => {
  const r = ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS }, reportDiagnostics: true })
  assert.deepEqual(r.diagnostics, [])
  const mod = {}
  new Function('exports', 'require', ...Object.keys(fora), r.outputText)(mod, requerer, ...Object.values(fora))
  return mod
}
const lib = rodar(ler('lib/ordemColunas.ts'))
const peca = rodar(ler('composables/useOrdemColunas.ts'), (n) => (
  n === 'vue' ? Vue : n === '~/lib/ordemColunas' ? lib : n === '~/assets/css/ordemColunas.css' ? {} : assert.fail(n)))
// M-828: a peça do excluir em massa (a de verdade; a barra, a caixinha e o resultado, dublês).
const selecaoLote = rodar(ler('composables/useSelecaoLote.ts'), (n) => (n === 'vue' ? Vue : assert.fail(n)))

// ---------- a tela inteira; de mentira, só o servidor, os avisos, os ícones, os menus (sempre abertos) e o arquivo do Excel
const filename = path.resolve(__dirname, '../components/PrecosResumo.vue')
const { descriptor } = parse(ler('components/PrecosResumo.vue'), { filename })
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
// A tela usa a peça comum, sem arrasto próprio.
assert.match(setup, /import \{ useOrdemColunas \} from '~\/composables\/useOrdemColunas'/)
assert.equal((setup.match(/useOrdemColunas\(/g) || []).length, 1)
assert.doesNotMatch(setup + tpl, /pointermove|data-ordem-traco|draggable=|lib\/ordemColunas/)

const menuAberto = Vue.ref(true) // o do Layout
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const conteudo = {
  inheritAttrs: false,
  setup: (_, { slots, attrs }) => () => ('data-menu-layout-resumo' in attrs && !menuAberto.value ? null
    : Vue.h('div', { class: attrs.class, ...Object.fromEntries(Object.entries(attrs).filter(([k]) => k.startsWith('data-'))) }, slots.default?.())),
}
const planilhas = []
const chamadas = []
const compilado = compileScript(descriptor, { id: 'precos-resumo', inlineTemplate: true })
const { default: PrecosResumo } = rodar(compilado.content, (n) => ({
  vue: Vue,
  'lucide-vue-next': new Proxy({}, { get: () => ({ render: () => Vue.h('svg') }) }),
  'reka-ui': { PopoverRoot: passa, PopoverTrigger: passa, PopoverPortal: passa, PopoverContent: conteudo },
  '~/lib/date': { isoToday: () => '2026-12-04' },
  '~/lib/planilhaXlsx': { gerarXlsx: (linhas) => { planilhas.push(linhas); return new Uint8Array() }, TIPO_XLSX: 'xlsx' },
  '~/composables/useOrdemColunas': peca,
  '~/composables/useSelecaoLote': selecaoLote,
  // M-769: o cadastro de Plataforma (dublê com as 11 de hoje) e a peça real da Vendas.
  '~/composables/usePlataformas': { usePlataformas: () => require('./plataformas-vendas-duble.cjs').usePlataformas() },
  '~/lib/plataformasVendas': { plataformasVendas: require('./plataformas-vendas-duble.cjs').plataformasVendas },
}[n] ?? assert.fail(n)), {
  useApi: () => ({
    api: async (url, opts) => {
      chamadas.push(`${opts?.method ?? 'GET'} ${url}`)
      if (opts?.method === 'PATCH') return { ...LINHAS.find((l) => url.includes(l.id)), melhoria_equipe: opts.body.melhoria_equipe }
      return { linhas: url.includes('dept=celular') ? LINHAS.map((l) => ({ ...l })) : [], cortado: false }
    },
  }),
  useToasts: () => ({ error: (...a) => assert.fail(a.join(' ')) }),
  useIsAdmin: () => Vue.computed(() => true),
  URL: { createObjectURL: () => '#', revokeObjectURL() {} },
})

const linha = (id, hora, erro, melhoria = null) => ({
  id, lote_id: id, tarefa_id: 't', conta_id: 'c', plataforma: 'amazon', conta: `conta ${id}`, equipe: '1', equipes: [{ numero: 1, nome: 'Equipe 1' }], tarefa: `Tarefa ${id}`,
  executada_em: `2026-12-04T${hora}:00-03:00`, modo: 'equipe', resumo: `Resumo ${id}`, erro, erro_detalhe: erro ? `Detalhe ${id}` : null,
  melhoria: null, melhoria_por_nome: null, melhoria_em: null, melhoria_equipe: melhoria,
})
const LINHAS = [linha('r1', '12:00', true), linha('r2', '11:00', true, 'Conferir o token'), linha('r3', '10:00', false)]
const DEPTOS = [{ slug: 'celular', nome: 'Celular', segmentId: 's1' }, { slug: 'mala', nome: 'Mala', segmentId: 's2' }]
const CHAVE = 'precos.resumo.colunasOrdem'
const CHAVE_OCULTAS = 'precos.resumo.colunasOcultas'
const PARADAS = ['Centro de custo', 'Plataforma', 'Conta', 'Equipe', 'Tarefa', 'Data e hora']
const FABRICA = ['resumo', 'melhoria']
const ROTULOS = { resumo: 'Erro', melhoria: 'Melhoria' }
const esperar = async () => { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() }

async function montar({ guardado = {}, limpar = true, props = { departamentos: DEPTOS } } = {}) {
  if (limpar) localStorage.clear()
  for (const [k, v] of Object.entries(guardado)) localStorage.setItem(k, v)
  menuAberto.value = true
  const el = document.body.appendChild(document.createElement('div'))
  const app = Vue.createApp(PrecosResumo, props)
  app.config.warnHandler = (m) => { throw new Error(m) }
  // M-828: dublês das peças auto-importadas (a seleção é conferida em gerentes-m828.cjs).
  app.component('SelecaoLoteBarra', { props: ['selecao'], render: () => Vue.h('div', { 'data-selecao': '' }) })
  app.component('SelecaoLoteCaixa', { props: ['selecao', 'item'], render: () => Vue.h('input', { type: 'checkbox', 'data-selecionar': '' }) })
  app.component('SelecaoLoteResultado', { props: ['selecao'], render: () => null })
  app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho', 'decorativo'], render: () => Vue.h('i') })
  app.mount(el)
  await esperar()
  const q = (s) => el.querySelector(s)
  const qq = (s) => [...el.querySelectorAll(s)]
  const t = {
    q, qq,
    clicar: async (s) => { q(s).click(); await esperar() },
    menu: () => qq('[data-layout-item]').map((x) => x.querySelector('.truncate').textContent),
    cab: () => [...q('thead tr').cells].map((c) => c.textContent.trim()),
    corpo: (n = 0) => [...qq('[data-linha-resumo]')[n].cells].map((c) => c.textContent.trim()),
    linhaDe: (c) => q(`[data-layout-item="${c}"]`),
    caixa: (c) => q(`[data-campo="layout-${c}"]`),
    fechar: () => { app.unmount(); el.remove() },
  }
  return t
}
const ponteiro = (tipo, alvo, y) => alvo.dispatchEvent(new window.PointerEvent(tipo, {
  bubbles: true, cancelable: true, button: 0, isPrimary: true, pointerId: 1, clientX: 50, clientY: y,
}))
const meio = (el) => { const r = el.getBoundingClientRect(); return r.top + r.height / 2 }
// Arrasta a linha `c` para antes de `antesDe` (null = depois da última), sem soltar.
async function levar(t, c, antesDe, { pelaAlca = true } = {}) {
  const pega = t.linhaDe(c).querySelector(pelaAlca ? '.ordem-alca' : '.truncate')
  const y = meio(t.linhaDe(c).parentElement)
  const alvo = antesDe ? meio(t.linhaDe(antesDe).parentElement) - 2 : 900
  ponteiro('pointerdown', pega, y)
  ponteiro('pointermove', pega, y + 5 * Math.sign(alvo - y))
  ponteiro('pointermove', pega, alvo)
  await Vue.nextTick()
  return { pega, alvo }
}
// Solta; o clique que o navegador manda em seguida vai junto.
async function soltar(t, { pega, alvo }) {
  ponteiro('pointerup', pega, alvo)
  pega.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }))
  await esperar()
}
const arrastar = async (t, c, antesDe, op) => soltar(t, await levar(t, c, antesDe, op))
// Menu, cabeçalho e linhas na ordem `naTela` (`noMenu`: as três, marcadas ou não).
// M-721: as 6 primeiras não arrastam, mas o Layout também as esconde (`fixas` = false no Limpar).
// M-828: a 1ª célula é a caixinha (sem texto); a Melhoria é o campo (sem texto); a Plataforma, o símbolo
// com o nome para o leitor de tela.
function confere(t, naTela, onde, noMenu = naTela, fixas = true) {
  assert.deepEqual(t.menu(), noMenu.map((c) => ROTULOS[c]), `${onde}: menu`)
  assert.deepEqual(t.cab(), ['', ...(fixas ? PARADAS : []), ...naTela.map((c) => ROTULOS[c])], `${onde}: cabeçalho`)
  const celulas = { resumo: 'Resumo r1', melhoria: '' }
  const paradas = ['Celular', 'Amazon', 'conta r1', 'Equipe 1', 'Tarefa r1', '04/12/2026 12:00']
  assert.deepEqual(t.corpo(), ['', ...(fixas ? paradas : []), ...naTela.map((c) => celulas[c])], `${onde}: linha`)
}

;(async () => {
  // ---------- o exemplo do pedido (M-828: agora, a Melhoria antes do Erro)
  {
    const t = await montar()
    confere(t, FABRICA, 'sem chave')
    assert.equal(localStorage.length, 0, 'abrir não grava')
    assert.equal(t.qq('.ordem-alca').length, 2, 'a alça só nas duas')
    // O detalhe aberto, as linhas e o servidor: nada muda com o arrasto; cada célula vai inteira.
    await t.clicar('[data-linha-resumo]')
    const celulas = () => Object.fromEntries([t.q('thead tr'), ...t.qq('[data-linha-resumo]')]
      .flatMap((tr, i) => [...tr.cells].map((c) => [`${i} ${c.dataset.coluna ?? c.textContent.trim()}`, c.outerHTML])))
    const antes = [celulas(), t.q('[data-detalhe-resumo]').outerHTML, t.q('[data-acao="layout-resumo"]').outerHTML]
    const trs = t.qq('tbody tr')
    const lidas = chamadas.length
    await t.clicar('[data-acao="excel-resumo"]')

    await arrastar(t, 'melhoria', 'resumo')
    const nova = ['melhoria', 'resumo']
    confere(t, nova, 'depois de soltar')
    assert.equal(localStorage.getItem(CHAVE), '["melhoria","resumo"]')
    assert.deepEqual(antes, [celulas(), t.q('[data-detalhe-resumo]').outerHTML, t.q('[data-acao="layout-resumo"]').outerHTML],
      'th e td com largura, lado, title e data-coluna; detalhe aberto; o Layout igual')
    assert.deepEqual(t.qq('tbody tr'), trs, 'as mesmas linhas: a rolagem fica')
    assert.equal(chamadas.length, lidas, 'sem reler o servidor')
    const larguras = [...t.q('thead tr').cells].slice(-2).map((c) => [c.dataset.coluna, (/ w-\[(\d+)px\]/.exec(c.className) || [])[1] ?? null])
    assert.deepEqual(larguras, [['melhoria', '230'], ['resumo', null]])
    // O Excel segue a ordem de fábrica (M-828: o "Resumo" sai como "Erro"; sem a coluna Sim/Não).
    await t.clicar('[data-acao="excel-resumo"]')
    assert.deepEqual(planilhas[0][0], [...PARADAS, 'Erro', 'Melhoria'])
    assert.deepEqual(planilhas[1], planilhas[0])

    // Melhoria na frente: o clique no campo não abre nem fecha a linha; o do Erro (resumo) é o da linha.
    const tds = () => [...t.q('[data-linha-resumo]').cells].slice(-2)
    assert.deepEqual(tds().map((c) => c.dataset.coluna), ['melhoria', 'resumo'])
    for (const abertas of [0, 1]) { // aberta: o 1º clique fecha, o 2º abre
      tds()[1].click()
      await esperar()
      assert.equal(t.qq('[data-detalhe-resumo]').length, abertas, 'Erro (resumo): o clique da linha')
    }
    tds()[0].click()
    await esperar()
    assert.equal(t.qq('[data-detalhe-resumo]').length, 1, 'a Melhoria não fecha a linha')
    const campo = tds()[0].querySelector('[data-campo="melhoria-equipe"]')
    campo.focus()
    campo.value = 'Trocar o token'
    campo.dispatchEvent(new window.Event('input', { bubbles: true }))
    campo.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    assert.equal(chamadas.at(-1), 'PATCH /api/pricing/resumo/r1/melhoria-equipe')
    assert.deepEqual(tds().map((c) => c.classList.contains('bg-emerald-50')), [true, false])
    t.fechar()
    // Recarregar: igual.
    const r = await montar({ limpar: false })
    confere(r, ['melhoria', 'resumo'], 'recarregada')
    r.fechar()
  }
  // Um departamento só: sem a coluna Departamento, as outras cinco paradas.
  {
    const t = await montar({ props: { departamento: 'celular', segmentId: 's1', departamentoNome: 'Celular' }, guardado: { [CHAVE]: '["melhoria","resumo","erro"]' } })
    assert.deepEqual(t.cab(), ['', ...PARADAS.slice(1), 'Melhoria', 'Erro'], "M-828: a chave guardada com 'erro' não quebra")
    t.fechar()
  }
  console.log('pricing-resumo-ordem-colunas: tabela ok')

  // ---------- o menu: o alto, a alça, o clique simples e a caixa do Filtrar
  {
    const t = await montar()
    const alto = t.q('[data-acao="layout-marcar-todas"]').parentElement
    assert.equal(alto.textContent, 'Marcar todas·Limpar·Ordem original')
    assert.match(alto.className, /\bgap-\[6px\] whitespace-nowrap\b/)
    const [limpar, original] = ['layout-limpar', 'layout-ordem-original'].map((a) => t.q(`[data-acao="${a}"]`))
    assert.deepEqual([original.type, original.className], ['button', limpar.className])
    for (const l of t.qq('.ordem-linha')) {
      const alca = l.querySelector('.ordem-alca')
      assert.equal(alca.title, 'Arraste para mudar a ordem')
      assert.equal(alca.closest('label'), null, 'fora do label')
    }
    // Clique simples no nome marca e desmarca; segurar o nome arrasta, e o clique do soltar não marca.
    const nome = t.linhaDe('resumo').querySelector('.truncate')
    ponteiro('pointerdown', nome, 12); ponteiro('pointermove', nome, 14); ponteiro('pointerup', nome, 14)
    nome.click()
    await esperar()
    assert.equal(t.caixa('resumo').checked, false)
    confere(t, ['melhoria'], 'Erro (resumo) desmarcado', FABRICA)
    await arrastar(t, 'resumo', null, { pelaAlca: false })
    assert.equal(t.caixa('resumo').checked, false)
    confere(t, ['melhoria'], 'a escondida também anda', ['melhoria', 'resumo'])

    // A caixa aberta do Filtrar anda com a linha da Melhoria; caixinha, Filtrar e a caixa não arrastam.
    await t.clicar('[data-filtrar="melhoria"]')
    const caixa = t.q('[data-caixa-filtro="melhoria"]')
    const ordem = t.menu()
    for (const parado of [t.caixa('melhoria'), t.q('[data-filtrar="melhoria"]'), caixa, caixa.querySelector('label')]) {
      ponteiro('pointerdown', parado, 12); ponteiro('pointermove', parado, 900); ponteiro('pointerup', parado, 900)
      await esperar()
      assert.deepEqual(t.menu(), ordem)
    }
    const pega = await levar(t, 'melhoria', null)
    assert.ok(caixa.closest('.ordem-levantada'), 'levantada com a linha')
    assert.deepEqual(t.qq('.ordem-traco-depois').map((x) => x.dataset.ordemItem), ['resumo'])
    assert.equal(t.cab()[7], 'Melhoria', 'a tabela só muda ao soltar')
    await soltar(t, pega)
    assert.deepEqual(t.menu(), ['Erro', 'Melhoria'])
    assert.equal(t.linhaDe('melhoria').nextElementSibling, t.q('[data-caixa-filtro="melhoria"]'), 'menu e caixa continuam abertos')
    // Dentro da caixa aberta o traço vai para antes do bloco da Melhoria, nunca entre a linha e a caixa.
    await arrastar(t, 'melhoria', 'resumo')
    const bloco = t.linhaDe('melhoria').parentElement
    const alca = t.linhaDe('resumo').querySelector('.ordem-alca')
    const y = bloco.getBoundingClientRect().top + 30
    ponteiro('pointerdown', alca, meio(t.linhaDe('resumo').parentElement)); ponteiro('pointermove', alca, y)
    await Vue.nextTick()
    assert.deepEqual(t.qq('.ordem-traco-antes').map((x) => x.dataset.ordemItem), ['melhoria'])
    ponteiro('pointercancel', alca, y)
    t.fechar()
  }
  // Esc, pointercancel ou menu fechado no meio: nada muda.
  {
    const t = await montar()
    const a = await levar(t, 'melhoria', 'resumo')
    document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await soltar(t, a)
    const b = await levar(t, 'melhoria', 'resumo')
    ponteiro('pointercancel', b.pega, b.alvo)
    await soltar(t, b)
    const c = await levar(t, 'melhoria', 'resumo')
    menuAberto.value = false
    await Vue.nextTick()
    ponteiro('pointerup', document.body, c.alvo)
    menuAberto.value = true
    await esperar()
    confere(t, FABRICA, 'cancelado')
    assert.equal(localStorage.getItem(CHAVE), null)
    t.fechar()
  }
  console.log('pricing-resumo-ordem-colunas: menu ok')

  // ---------- guardada neste navegador; caixinhas e filtro não mexem na ordem
  {
    const t = await montar()
    // M-828: a leitura continua com Erro = Sim (sem o Filtrar dele no Layout): a r3, sem erro, não aparece.
    assert.equal(t.qq('[data-linha-resumo]').length, 2)
    assert.equal(t.q('[data-filtrar="erro"]'), null, 'sem o Filtrar do Erro (Sim/Não)')
    await arrastar(t, 'melhoria', 'resumo')
    const nova = ['melhoria', 'resumo']
    assert.equal(t.q('[data-acao="layout-resumo"]').dataset.filtroLigado, undefined, 'a ordem própria não acende o Layout')
    assert.equal(t.qq('[data-linha-resumo]').length, 2, 'o filtro fica')
    // Esconder e mostrar o Erro (resumo): volta depois da Melhoria.
    await t.clicar('[data-campo="layout-resumo"]')
    confere(t, ['melhoria'], 'escondida', nova)
    assert.equal(localStorage.getItem(CHAVE_OCULTAS), 'resumo')
    await t.clicar('[data-campo="layout-resumo"]')
    confere(t, nova, 'de volta no lugar')
    await t.clicar('[data-acao="layout-limpar"]')
    confere(t, [], 'Limpar', nova, false)
    assert.equal(t.qq('[data-linha-resumo]').length, 2, 'Limpar: as linhas ficam')
    await t.clicar('[data-acao="layout-marcar-todas"]')
    confere(t, nova, 'Marcar todas')
    assert.equal(localStorage.getItem(CHAVE), JSON.stringify(nova))
    // Ordem original: a de fábrica, sem a chave nova; as caixinhas ficam.
    await t.clicar('[data-campo="layout-melhoria"]')
    await t.clicar('[data-acao="layout-ordem-original"]')
    confere(t, ['resumo'], 'Ordem original', FABRICA)
    assert.deepEqual({ ...localStorage }, { [CHAVE_OCULTAS]: 'melhoria' })
    assert.equal(t.qq('[data-linha-resumo]').length, 2)
    t.fechar()
  }
  // M-828: o Layout guardado com a coluna Erro (Sim/Não) escondida não quebra (a chave 'erro' é ignorada).
  {
    const t = await montar({ guardado: { [CHAVE_OCULTAS]: 'erro,melhoria' } })
    confere(t, ['resumo'], 'oculta com erro', FABRICA)
    t.fechar()
  }
  // ---------- M-721: o Filtrar das outras colunas (Conta com a barra, Tarefa, Data e hora, Resumo, Melhoria)
  {
    const r4 = {
      ...linha('r4', '09:00', true), executada_em: '2026-12-03T09:00:00-03:00', plataforma: 'shopee', conta: 'Kia',
      equipe: '1 / 2', equipes: [{ numero: 1, nome: 'Equipe 1' }, { numero: 2, nome: 'Equipe 2' }], tarefa: 'Corrigir anúncios\n1. Amazon\n2. Shopee', resumo: '',
    }
    LINHAS.push(r4)
    try {
      const t = await montar()
      const contas = () => t.qq('[data-linha-resumo]').map((tr) => tr.cells[3].textContent.trim())
      const opcoes = (c) => t.qq(`[data-caixa-filtro="${c}"] [data-opcao-filtro]`).map((x) => x.dataset.opcaoFiltro.slice(c.length + 1))
      const marcar = async (v) => { t.q(`[data-opcao-filtro="${v}"]`).click(); await esperar() }
      const digitar = async (campo, texto) => {
        const i = t.q(`[data-campo="${campo}"]`)
        i.value = texto
        i.dispatchEvent(new window.Event('input', { bubbles: true }))
        await esperar()
      }
      const rotulo = (c) => t.q(`[data-filtrar="${c}"]`).textContent.trim()
      // As 6 primeiras no Layout: caixinha e Filtrar, sem alça (não trocam de lugar).
      assert.deepEqual(t.qq('[data-layout-fixa]').map((x) => x.dataset.layoutFixa), ['departamento', 'plataforma', 'conta', 'equipe', 'tarefa', 'data'])
      assert.equal(t.qq('[data-layout-fixas] .ordem-alca').length, 0)
      // M-828: sem o Filtrar do Erro (Sim/Não); a leitura continua com Erro = Sim (a r3 não aparece).
      assert.deepEqual(t.qq('[data-filtrar]').map((x) => x.textContent.trim()), ['Filtrar', 'Filtrar', 'Filtrar', 'Filtrar', 'Filtrar', 'Filtrar', 'Filtrar', 'Filtrar'])
      assert.deepEqual(contas(), ['conta r1', 'conta r2', 'Kia'])
      assert.equal(t.q('[data-acao="layout-resumo"]').dataset.filtroLigado, undefined)
      // Conta: o mesmo estado do botão Contas da barra; a busca encolhe a lista.
      await t.clicar('[data-filtrar="conta"]')
      assert.deepEqual(t.qq('[data-caixa-filtro]').map((c) => c.dataset.caixaFiltro), ['conta'])
      assert.deepEqual(opcoes('conta'), ['conta r1', 'conta r2', 'conta r3', 'kia'])
      await marcar('conta:kia')
      assert.deepEqual(contas(), ['conta r1', 'conta r2'])
      assert.equal(rotulo('conta'), 'Filtro ligado')
      assert.equal(t.q('[data-acao="layout-resumo"]').dataset.filtroLigado, '1', 'o botão Layout fica cheio')
      const naBarra = t.qq('[data-menu-contas] label').find((l) => l.textContent.trim() === 'Kia')
      assert.equal(naBarra.querySelector('input').checked, false, 'desmarcada também no Contas ▾')
      naBarra.querySelector('input').click()
      await esperar()
      assert.equal(t.q('[data-opcao-filtro="conta:kia"]').checked, true, 'e o contrário')
      assert.deepEqual(contas(), ['conta r1', 'conta r2', 'Kia'])
      await digitar('busca-filtro-conta', 'KI')
      assert.deepEqual(opcoes('conta'), ['kia'])
      await t.clicar('[data-acao="filtro-conta-limpar"]')
      assert.deepEqual(contas(), ['conta r1', 'conta r2'], 'Limpar com busca: só a encontrada')
      await t.clicar('[data-acao="filtro-conta-marcar-todas"]')
      assert.deepEqual(contas(), ['conta r1', 'conta r2', 'Kia'])
      // Tarefa: pelo título (o 1º item).
      await t.clicar('[data-filtrar="tarefa"]')
      assert.equal(t.q('[data-campo="busca-filtro-tarefa"]').value, '', 'a busca zera ao trocar de caixa')
      assert.deepEqual(opcoes('tarefa'), ['Corrigir anúncios', 'Tarefa r1', 'Tarefa r2', 'Tarefa r3'])
      await marcar('tarefa:Tarefa r1')
      assert.deepEqual(contas(), ['conta r2', 'Kia'])
      await marcar('tarefa:Tarefa r1')
      // Data e hora: por dia, do mais novo.
      await t.clicar('[data-filtrar="data"]')
      assert.deepEqual(opcoes('data'), ['2026-12-04', '2026-12-03'])
      assert.deepEqual(t.qq('[data-caixa-filtro="data"] label').map((l) => l.textContent.trim()), ['04/12/2026', '03/12/2026'])
      await marcar('data:2026-12-04')
      assert.deepEqual(contas(), ['Kia'])
      assert.equal(rotulo('data'), 'Filtro ligado')
      await marcar('data:2026-12-04')
      // Resumo: o texto digitado (sem acento, sem maiúscula) e o "— (vazio)".
      await t.clicar('[data-filtrar="resumo"]')
      assert.deepEqual(t.qq('[data-caixa-filtro="resumo"] label').map((l) => l.textContent.trim()), ['Com texto', '— (vazio)'])
      await digitar('busca-filtro-resumo', 'RESUMO R2')
      assert.deepEqual(contas(), ['conta r2'])
      assert.equal(rotulo('resumo'), 'Filtro ligado')
      await digitar('busca-filtro-resumo', '')
      await marcar('resumo:vazio')
      assert.deepEqual(contas(), ['conta r1', 'conta r2'], 'sem o Kia (resumo vazio)')
      await marcar('resumo:vazio')
      // Melhoria: M-828, a da equipe (`melhoria_equipe`), em qualquer linha.
      await t.clicar('[data-filtrar="melhoria"]')
      await marcar('melhoria:vazio')
      assert.deepEqual(contas(), ['conta r2'])
      await marcar('melhoria:vazio')
      await digitar('busca-filtro-melhoria', 'token')
      assert.deepEqual(contas(), ['conta r2'])
      // Excel: as linhas filtradas e as colunas à vista (Conta escondida).
      await t.clicar('[data-campo="layout-conta"]')
      planilhas.length = 0
      await t.clicar('[data-acao="excel-resumo"]')
      assert.equal(planilhas.length, 1)
      assert.equal(planilhas[0].length, 2, 'cabeçalho + 1 linha')
      assert.ok(!planilhas[0][0].includes('Conta'), 'sem a coluna escondida')
      assert.ok(planilhas[0][0].includes('Melhoria'))
      // Nada de filtro guardado: só as colunas, na chave de sempre.
      assert.deepEqual({ ...localStorage }, { [CHAVE_OCULTAS]: 'conta' })
      t.fechar()
    } finally {
      LINHAS.splice(LINHAS.indexOf(r4), 1)
    }
  }
  // Chave estragada, desconhecida, repetida ou incompleta (ler não grava).
  for (const [texto, esperada] of [
    // M-828: a chave guardada antes, com a coluna Erro (Sim/Não), vale sem ela (o 'erro' é ignorado).
    ['{{{', FABRICA], ['erro,resumo', FABRICA], ['null', FABRICA], ['[]', FABRICA],
    ['["melhoria","plataforma","x","resumo","erro"]', ['melhoria', 'resumo']],
    ['["erro","resumo","erro","melhoria"]', ['resumo', 'melhoria']],
    ['["melhoria","resumo","erro"]', ['melhoria', 'resumo']],
    ['["erro","melhoria"]', ['resumo', 'melhoria']], // a 1ª da fábrica, no começo
  ]) {
    const t = await montar({ guardado: { [CHAVE]: texto } })
    confere(t, esperada, texto)
    assert.equal(localStorage.getItem(CHAVE), texto)
    t.fechar()
  }
  console.log('pricing-resumo-ordem-colunas: ok')
})().catch((e) => { console.error(e); process.exit(1) })
