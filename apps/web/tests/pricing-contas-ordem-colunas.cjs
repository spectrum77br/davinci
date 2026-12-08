// Run from apps/web: node tests/pricing-contas-ordem-colunas.cjs
// Tabela de Preços › Contas — M-477 (04/12/2026): no Layout ▾, arrastar Catálogo ML, Equipe, Kit, Comissão
// ou Obs muda a ordem das colunas; as outras ficam paradas. Num DOM de mentira (jsdom), o trecho real da
// página (menu, cabeçalho, linha nova do + Incluir, linhas e Excel) com a peça comum de verdade
// (composables/useOrdemColunas.ts; as regras dela em ordem-colunas.cjs). Só dados FALSOS.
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
// O jsdom não desenha: no menu, linhas de 24px.
window.HTMLElement.prototype.getBoundingClientRect = function rect() {
  const top = [...(this.parentElement?.children ?? [])].indexOf(this) * 24
  return { top, bottom: top + 24, height: 24 }
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
const js = (fonte, module = ts.ModuleKind.CommonJS) => {
  const r = ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module }, reportDiagnostics: true })
  assert.deepEqual(r.diagnostics, [])
  return r.outputText
}
const rodar = (fonte, requerer) => {
  const mod = {}
  new Function('exports', 'require', js(fonte))(mod, requerer)
  return mod
}
const lib = rodar(ler('lib/ordemColunas.ts'))
const { useOrdemColunas } = rodar(ler('composables/useOrdemColunas.ts'), (n) => (
  n === 'vue' ? Vue : n === '~/lib/ordemColunas' ? lib : n === '~/assets/css/ordemColunas.css' ? {} : assert.fail(n)))

// ---------- o trecho real da página
const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor } = parse(ler('pages/pricing/[tab].vue'), { filename })
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const declaracao = (nome) => {
  const st = source.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
    || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
  assert.ok(st, `${nome} existe na página`)
  return st.getText(source)
}
const aOrdem = source.statements.find((s) => s.getText(source).includes('useOrdemColunas(COLUNAS_CONTAS')).getText(source)
const codigo = js([
  ...['MAX_CATEGORIAS_VENDA', 'COLUNAS_LAYOUT_CONTAS', 'CHAVE_COLUNAS_OCULTAS_CONTAS', 'colunasOcultasContas', 'mostraColunaConta',
    'lerColunasOcultasContas', 'lerPreferencia', 'gravarPreferencia', 'alternarNaLista', 'STORE_NOTE_FIELDS', 'camposAnotacao',
    'COLUNAS_CONTAS', 'CHAVE_COLUNAS_ORDEM_CONTAS'].map(declaracao),
  aOrdem,
  ...['opcoesLayoutContas', 'colunasContasNaTela', 'tiposAba', 'nTiposAba', 'colunasContas', 'linhasExcelContas'].map(declaracao),
  // As duas linhas do onMounted da página.
  `onMounted(() => {${/colunasOcultasContas\.value = ler[^\n]*\n\s*watch\(colunasOcultasContas,[^\n]*/.exec(setup)[0]}\n})`,
].join('\n'), ts.ModuleKind.ESNext)

const contas = tpl.slice(tpl.indexOf("tab === 'contas'"), tpl.indexOf("tab === 'tabela'")) // M-529: a seção da sub-aba Produtos (que vinha depois) saiu; a de Vendas é a seguinte
const iMenu = contas.indexOf('>', contas.indexOf('data-menu-layout-contas')) + 1
const menu = contas.slice(iMenu, contas.indexOf('</PopoverContent>', iMenu))
const tela = compileTemplate({
  source: `<div><div v-if="menuAberto" data-menu>${menu}</div>${contas.slice(contas.indexOf('<table'), contas.indexOf('</table>'))}</table></div>`,
  filename: 'tela', id: 'tela', compilerOptions: { isTS: true },
})
assert.deepEqual(tela.errors, [])
const { render } = rodar(tela.code, require)

const CHAVE = 'precos.contas.colunasOrdem'
const FABRICA = ['catalogo', 'salvado', 'equipe', 'kit', 'comissao', 'margem-frete', 'afiliado_pct', 'desconto_pct', 'ads', 'custo_total_pct', 'margem_minima_pct', 'obs']
const SO_ADMIN = ['kit', 'comissao', 'margem-frete', 'margem_minima_pct']
const TIPOS = ['Acessórios', 'Regular']
// O que cada coluna mostra: no cabeçalho, na linha de adicionar e nas duas contas (a do ML com par e a Shopee).
const COLUNAS = {
  // M-585: a caixinha (nas duas contas; a da Shopee fica travada).
  catalogo: [['Catálogo ML'], ['—'], ['[catalogo]'], ['[catalogo]']],
  // M-586: a caixinha Salvado (nas duas contas).
  salvado: [['Salvado'], ['—'], ['[exige_anuncio_salvado]'], ['[exige_anuncio_salvado]']],
  equipe: [['Equipe'], ['—'], ['Equipe 1'], ['Equipe 2']],
  kit: [['Kit'], ['[novo-kit]'], ['3'], ['4']],
  comissao: [['Comissão'], ['[nova-comissao]'], ['14% · 19%'], ['16%']],
  'margem-frete': [TIPOS.map((t) => `${t}margfrete`), ['—', '—', '—', '—'], ['m1', 'f1', 'm2', 'f2'], ['m1', 'f1', 'm2', 'f2']],
  afiliado_pct: [['Afiliado'], ['—'], ['[conta-afiliado_pct]%'], ['[conta-afiliado_pct]%']],
  desconto_pct: [['Desconto'], ['—'], ['[conta-desconto_pct]%'], ['[conta-desconto_pct]%']],
  ads: [['Ads'], ['—'], ['%'], ['%']],
  custo_total_pct: [['Custo total'], ['—'], ['[conta-custo_total_pct]%'], ['[conta-custo_total_pct]%']],
  margem_minima_pct: [['Margemmínima'], ['—'], ['[conta-margem_minima_pct]%'], ['[conta-margem_minima_pct]%']],
  obs: [['Obs'], ['—'], ['ver'], ['—']],
}
const ROTULO = (c) => COLUNAS[c][0][0]
const NO_MENU = ['catalogo', 'salvado', 'equipe', 'kit', 'comissao', 'obs']
const ML = { id: 'ml', name: 'forpaper', platform: 'mercadolivre', par: true, kit_number: 3, commission: '14% · 19%', equipe: 'Equipe 1', observation: 'ver' }
const SHOPEE = { id: 'sh', name: 'bravo', platform: 'shopee', kit_number: 4, commission: '16%', equipe: 'Equipe 2', observation: null }
for (const a of [ML, SHOPEE]) for (const n of [1, 2]) Object.assign(a, { [`margin${n}`]: `m${n}`, [`shipping${n}`]: `f${n}` })
const esperar = async () => { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() }
const nada = () => null

async function montar({ dept = 'celular', admin = true, guardado = {} } = {}) {
  localStorage.clear()
  for (const [k, v] of Object.entries(guardado)) localStorage.setItem(k, v)
  const { ref, computed, reactive } = Vue
  let servidor = 0
  const grupos = [{ platform: 'mercadolivre', rows: [ML] }, { platform: 'shopee', rows: [SHOPEE] }]
  const ctx = {
    isAdmin: ref(admin), department: ref(dept), TYPE_HEADERS: ref({ celular: TIPOS, eletro: TIPOS, mala: TIPOS }),
    accountsGrouped: ref(grupos), ads: ref(null),
    parDe: (a) => (a.par ? { classico: a, premium: a } : null), textoComissaoPar: () => '14% · 19%', tipoDaContaSolta: () => '',
    platformLabel: (p) => p, podeTerCatalogo: (a) => a.platform === 'mercadolivre', catalogoAtivo: () => true, rotuloEquipes: (a) => a.equipe,
    fmtCommission: (v) => v, fmtMargin: (v) => v, fmtShipping: (v) => v, adsDa: () => ({}), pctGeralAds: nada,
    api: () => { servidor++ },
  }
  const fora = {
    newAcc: reactive({ platform: 'shopee', name: '', kit_number: null, commission: '' }), showAddAcc: ref(true), addingAcc: false, PLATFORMS: [],
    accountsLoading: false, accounts: grupos.flatMap((g) => g.rows), accountsFiltered: grupos.flatMap((g) => g.rows), accountsCurrent: [],
    comissaoPadraoMl: () => '14% · 19%', canEditContas: false, erroPlataforma: null, slotPopoverAccountId: null,
    selecaoContas: {}, // M-572: a caixinha (componente da peça da M-550) é dublê aqui; ela é testada em pricing-contas-selecao-m572.cjs
    isEditing: () => false, isFlashed: () => false, editValue: '', textoAnotacao: () => '', anotacaoTravada: () => false,
    estourouCustoTotal: nada, avisoNoCampo: nada, avisoAberto: nada, tituloAnotacao: () => '', modoAds: nada, tituloBotaoAds: () => '', adsErro: false,
    comissaoMlId: null,
    // M-585: a caixinha do Catálogo ML (a lógica é testada em pricing-contas-ml-par.cjs).
    catalogoMarcadoNaTela: () => true, caixaCatalogoTravada: () => true, dicaCaixaCatalogo: () => '',
    podeAbrirMargensCatalogo: () => false, contaCatalogoDesligar: null, contaMargensCatalogo: null,
    // M-586: a caixinha Salvado (a lógica é testada em pricing-contas-salvado-m586.cjs).
    salvadoMarcadoNaTela: () => true, caixaSalvadoTravada: () => true, dicaCaixaSalvado: () => '',
  }
  for (const f of ['submitNewAcc', 'startEditAccount', 'setEditInputRef', 'commitEditAccount', 'cancelEdit', 'alternarJanelaComissao', 'gravarAnotacao',
    'desfazerAnotacao', 'abrirOuFecharAds', 'alternarCaixaCatalogo', 'abrirMargensCatalogo', 'alternarCaixaSalvado']) fora[f] = nada
  const menuAberto = ref(true)
  const el = document.body.appendChild(document.createElement('div'))
  let pg
  const app = Vue.createApp({
    setup() {
      const de = { ...Vue, useOrdemColunas, localStorage, ...ctx }
      const expor = ['opcoesLayoutContas', 'mostraColunaConta', 'colunasOcultasContas', 'alternarNaLista', 'colunasContasNaTela', 'colunasContas',
        'tiposAba', 'nTiposAba', 'ordemOriginalContas', 'pegarColunaConta', 'classeDaColunaConta', 'estiloDaColunaConta', 'cabecalhoDaColunaConta', 'colunasContasOrdenadas',
        'linhasExcelContas']
      const nomes = Object.keys(de).filter((n) => /^[A-Za-z_]\w*$/.test(n))
      pg = new Function(...nomes, `${codigo}\nreturn { ${expor.join(', ')} }`)(...nomes.map((n) => de[n]))
      return { ...ctx, ...fora, ...pg, menuAberto, dicaDaAlca: 'Arraste para mudar a ordem' }
    },
    render,
  })
  const soSlot = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
  for (const c of ['PopoverRoot', 'PopoverTrigger']) app.component(c, soSlot)
  for (const c of ['PopoverPortal', 'PopoverContent', 'Loader2', 'Check', 'X', 'Tags', 'ChevronDown', 'Search', 'SelecaoLoteCaixa']) {
    app.component(c, { inheritAttrs: false, render: () => null })
  }
  app.config.warnHandler = (m) => { throw new Error(m) }
  app.mount(el)
  await esperar()
  const q = (s) => el.querySelector(s)
  const qq = (s) => [...el.querySelectorAll(s)]
  const texto = (c) => [...c.querySelectorAll('input')].map((i) => `[${i.dataset.campo}]`).join('') + c.textContent.trim()
  const t = {
    el, q, qq, pg, fora, menuAberto, ctx, servidor: () => servidor,
    menu: () => qq('[data-ordem-item]').map((x) => x.textContent.trim()),
    // M-572 (07/12/2026): 3 fixas no começo (a caixinha, Plataforma e Conta) e nenhuma no fim (a lixeira saiu).
    linhas: () => [q('thead tr'), ...qq('tbody tr')].map((tr) => [...tr.cells].slice(3).map(texto)),
    // As quatro linhas (cabeçalho, adicionar e as duas contas) com as colunas `chaves`, alinhadas.
    confere: (chaves, onde) => {
      const esperadas = [0, 1, 2, 3].map((i) => chaves.flatMap((c) => COLUNAS[c][i]))
      assert.deepEqual(t.linhas(), esperadas, onde)
      const larguras = [q('thead tr'), ...qq('tbody tr')].map((tr) => [...tr.cells].reduce((n, c) => n + c.colSpan, 0))
      assert.deepEqual(larguras, Array(4).fill(pg.colunasContas.value), `${onde}: largura`)
      for (const tr of [q('thead tr'), ...qq('tbody tr')]) {
        assert.deepEqual([...tr.cells].slice(0, 3).map((c) => c.dataset.colunaFixa), ['selecao', 'plataforma', 'conta'], `${onde}: grudadas no começo`)
      }
    },
    guardada: () => JSON.parse(localStorage.getItem(CHAVE)),
    linhaDe: (c) => q(`[data-ordem-item="${c}"]`),
    caixa: (c) => q(`[data-campo="layout-contas-${c}"]`),
    fechar: () => { app.unmount(); el.remove() },
  }
  return t
}
const ponteiro = (tipo, alvo, y) => alvo.dispatchEvent(new window.PointerEvent(tipo, {
  bubbles: true, cancelable: true, button: 0, isPrimary: true, pointerId: 1, clientX: 50, clientY: y,
}))
const meio = (el) => el.getBoundingClientRect().top + 12
// Arrasta a linha `c` para antes de `antesDe` (null = depois da última), sem soltar.
async function levar(t, c, antesDe, pega = t.linhaDe(c).querySelector('.ordem-alca')) {
  const y = meio(t.linhaDe(c))
  const alvo = antesDe ? meio(t.linhaDe(antesDe)) - 2 : 900
  ponteiro('pointerdown', pega, y)
  ponteiro('pointermove', pega, y + 5)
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
async function arrastar(t, c, antesDe, pega) { await soltar(t, await levar(t, c, antesDe, pega)) }
const sem = (lista, ...fora) => lista.filter((c) => !fora.includes(c))

;(async () => {
  // ---------- sem ordem guardada: como hoje, nos três departamentos, com e sem ADM
  for (const dept of ['celular', 'eletro', 'mala']) {
    for (const admin of [true, false]) {
      const t = await montar({ dept, admin })
      const onde = `${dept} ${admin ? 'ADM' : 'equipe'}`
      t.confere(admin ? FABRICA : sem(FABRICA, ...SO_ADMIN), onde)
      assert.deepEqual(t.menu(), (admin ? NO_MENU : sem(NO_MENU, ...SO_ADMIN)).map(ROTULO), `${onde}: só as do Layout, na ordem da tabela`)
      assert.equal(localStorage.length, 0, 'abrir não grava')
      t.fechar()
    }
  }

  // ---------- 5 e 7) o menu: Ordem original sozinho no alto, a alça fora do label e as medidas
  {
    const t = await montar()
    const original = t.q('[data-acao="layout-contas-ordem-original"]')
    assert.equal(t.q('[data-menu]').firstElementChild.textContent, 'Ordem original')
    assert.equal(original.type, 'button')
    const limpar = /class="([^"]*)" data-acao="layout-limpar"/.exec(tpl)[1]
    assert.equal(original.className, limpar, 'como o Limpar da aba Tabela')
    for (const b of t.qq('[data-ordem-item]')) {
      const linha = b.querySelector('.ordem-linha')
      assert.match(linha.className, /\bh-6\b.*\btext-xs\b/)
      const alca = linha.querySelector('.ordem-alca')
      assert.deepEqual([alca.title, alca.closest('label')], ['Arraste para mudar a ordem', null])
    }
    assert.match(setup, /dica: dicaDaAlca,\n  cabecalho: cabecalhoDaColuna,\n\} = useOrdemColunas\(/)
    t.fechar()
  }

  // ---------- 3, 4, 6, 9 e 10) o exemplo: Obs antes de Catálogo ML; igual em Mala e ao recarregar
  {
    const t = await montar()
    // O digitado na linha nova (+ Incluir), os th e os td de hoje (largura, alinhamento, título, data-*) ficam.
    t.fora.newAcc.name = 'conta nova'
    t.q('[data-campo="nova-comissao"]').value = '12'
    t.q('[data-campo="nova-comissao"]').dispatchEvent(new window.Event('input'))
    await esperar()
    const celulas = () => t.qq('tr').map((tr) => [...tr.cells].map((c) => c.outerHTML).sort())
    const [antes, excel] = [celulas(), t.pg.linhasExcelContas()]
    const campo = t.q('[data-campo="nova-comissao"]')
    const pega = await levar(t, 'obs', 'catalogo')
    assert.ok(t.linhaDe('catalogo').classList.contains('ordem-traco-antes'))
    t.confere(FABRICA, 'a tabela só muda ao soltar')
    assert.equal(localStorage.getItem(CHAVE), null)
    await soltar(t, pega)
    const nova = ['obs', ...sem(FABRICA, 'obs')]
    t.confere(nova, 'Obs no começo')
    assert.deepEqual(t.menu(), ['Obs', 'Catálogo ML', 'Salvado', 'Equipe', 'Kit', 'Comissão'])
    assert.equal(localStorage.getItem(CHAVE), JSON.stringify(nova), 'a lista inteira, com as paradas do meio')
    assert.deepEqual(celulas(), antes, 'cada célula com o conteúdo de hoje')
    assert.deepEqual([t.q('[data-campo="nova-comissao"]') === campo, campo.value, t.q('#new-acc-name').value], [true, '12', 'conta nova'])
    assert.ok(t.q('[data-menu]'), 'o menu fica aberto')
    assert.equal(t.servidor(), 0)
    // O Excel não segue a ordem da tela.
    assert.deepEqual(t.pg.linhasExcelContas(), excel)
    assert.deepEqual(excel[0], ['Plataforma', 'Conta', 'Catálogo ML', 'Salvado', 'Equipe', 'Kit', 'Comissão', 'Acessórios marg', 'Acessórios frete',
      'Regular marg', 'Regular frete', 'Afiliado (%)', 'Desconto (%)', 'Ads (%)', 'Custo total (%)', 'Margem mínima (%)', 'Obs'])
    t.ctx.department.value = 'mala'
    await esperar()
    t.confere(nova, 'mesma ordem em Mala')
    t.fechar()
    const r = await montar({ dept: 'mala', guardado: { [CHAVE]: JSON.stringify(nova) } })
    r.confere(nova, 'ao recarregar')
    // ML na linha de adicionar: a comissão usual, no mesmo lugar.
    r.fora.newAcc.platform = 'mercadolivre'
    await esperar()
    assert.equal(r.linhas()[1][5], '14% · 19%') // M-586: a Salvado antes da Comissão
    r.fechar()
  }

  // ---------- 2 e 4) as paradas, o traço no fim e soltar onde estava
  {
    const t = await montar()
    // Onde estava: nada muda nem grava, mesmo com as paradas entre ela e a linha de baixo.
    await arrastar(t, 'comissao', 'obs')
    await arrastar(t, 'kit', 'comissao')
    await arrastar(t, 'obs', null)
    t.confere(FABRICA, 'soltar onde estava')
    assert.equal(localStorage.getItem(CHAVE), null)
    // Equipe entre Comissão e Obs: logo antes de Obs, após a Margem mínima.
    await arrastar(t, 'equipe', 'obs')
    t.confere([...sem(FABRICA, 'equipe', 'obs'), 'equipe', 'obs'], 'Equipe antes de Obs')
    // No fim: logo depois da coluna da última linha.
    const fim = await levar(t, 'kit', null)
    assert.deepEqual(t.qq('.ordem-traco-depois').map((x) => x.dataset.ordemItem), ['obs'])
    await soltar(t, fim)
    t.confere([...sem(FABRICA, 'equipe', 'kit', 'obs'), 'equipe', 'obs', 'kit'], 'Kit no fim')
    // Com a última linha no começo da tabela, o fim do menu é antes das paradas.
    for (const c of ['kit', 'obs', 'equipe']) await arrastar(t, c, 'catalogo')
    await arrastar(t, 'equipe', null)
    const paradas = sem(FABRICA, ...NO_MENU)
    assert.deepEqual(t.guardada(), ['kit', 'obs', 'catalogo', 'salvado', 'comissao', 'equipe', ...paradas])
    // As paradas na mesma ordem entre si.
    assert.deepEqual(t.guardada().filter((c) => paradas.includes(c)), paradas)
    t.fechar()
  }

  // ---------- 5, 6 e 8) o clique de soltar, o clique simples, a escondida e o arrasto cancelado
  {
    const t = await montar()
    const nome = (c) => t.linhaDe(c).querySelector('label span')
    await arrastar(t, 'obs', 'catalogo', nome('obs'))
    assert.deepEqual([t.menu()[0], t.caixa('obs').checked], ['Obs', true], 'pelo nome; o clique de soltar não marca')
    // Clique simples (menos de 4px): desmarca, sem mexer na ordem.
    const guardada = localStorage.getItem(CHAVE)
    ponteiro('pointerdown', nome('obs'), 36); ponteiro('pointermove', nome('obs'), 39); ponteiro('pointerup', nome('obs'), 39)
    nome('obs').click()
    await esperar()
    t.confere(sem(t.guardada(), 'obs'), 'Obs escondida')
    assert.deepEqual([t.menu()[0], localStorage.getItem(CHAVE), localStorage.getItem('precos.contas.colunasOcultas')], ['Obs', guardada, 'obs'])
    // Escondida também anda e guarda o lugar.
    await arrastar(t, 'obs', 'kit')
    assert.equal(t.caixa('obs').checked, false)
    t.caixa('obs').click()
    await esperar()
    t.confere(['catalogo', 'salvado', 'equipe', 'obs', ...sem(FABRICA, 'catalogo', 'salvado', 'equipe', 'obs')], 'volta no lugar dela')
    // Esc ou menu redesenhado no meio: nada muda.
    const ordem = localStorage.getItem(CHAVE)
    const a = await levar(t, 'comissao', 'catalogo')
    document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await soltar(t, a)
    const b = await levar(t, 'comissao', 'catalogo')
    t.menuAberto.value = false
    await Vue.nextTick()
    ponteiro('pointerup', document.body, b.alvo)
    t.menuAberto.value = true
    await esperar()
    assert.deepEqual([localStorage.getItem(CHAVE), t.menu()], [ordem, ['Catálogo ML', 'Salvado', 'Equipe', 'Obs', 'Kit', 'Comissão']])
    // Ordem original: a de fábrica, sem a chave nova; as caixinhas ficam.
    t.caixa('equipe').click()
    await esperar()
    t.q('[data-acao="layout-contas-ordem-original"]').click()
    await esperar()
    t.confere(sem(FABRICA, 'equipe'), 'Ordem original')
    assert.deepEqual([localStorage.getItem(CHAVE), localStorage.getItem('precos.contas.colunasOcultas')], [null, 'equipe'])
    t.fechar()
  }

  // ---------- 10) sem administrador: as do ADM ficam guardadas no lugar; a tela as pula
  {
    const guardada = ['kit', 'obs', 'comissao', 'catalogo', 'salvado', 'equipe', ...sem(FABRICA, ...NO_MENU)]
    const t = await montar({ admin: false, guardado: { [CHAVE]: JSON.stringify(guardada) } })
    t.confere(sem(guardada, ...SO_ADMIN), 'sem ADM')
    assert.deepEqual(t.menu(), ['Obs', 'Catálogo ML', 'Salvado', 'Equipe'])
    await arrastar(t, 'obs', 'catalogo') // onde estava, com a Comissão (escondida dele) no meio
    assert.deepEqual(t.guardada(), guardada)
    await arrastar(t, 'equipe', 'obs')
    const depois = ['kit', 'equipe', 'obs', 'comissao', 'catalogo', 'salvado', ...sem(FABRICA, ...NO_MENU)]
    assert.deepEqual(t.guardada(), depois)
    t.ctx.isAdmin.value = true
    await esperar()
    t.confere(depois, 'ADM no mesmo navegador')
    t.fechar()
  }

  // ---------- 10) chave estragada, desconhecida, repetida e faltando (ler não grava)
  for (const [texto, esperada] of [
    ['{{{', FABRICA], ['kit,obs', FABRICA], ['null', FABRICA],
    [JSON.stringify(['obs', 'observation', 'plataforma', 'conta', ...sem(FABRICA, 'obs')]), ['obs', ...sem(FABRICA, 'obs')]],
    [JSON.stringify(['kit', ...FABRICA]), ['kit', ...sem(FABRICA, 'kit')]],
    [JSON.stringify(['obs', 'catalogo', 'equipe', 'kit', 'comissao']), ['obs', ...sem(FABRICA, 'obs')]],
  ]) {
    const t = await montar({ guardado: { [CHAVE]: texto } })
    t.confere(esperada, texto)
    assert.equal(localStorage.getItem(CHAVE), texto)
    t.fechar()
  }

  // Menu só com as cores do tema e sem texto a mais.
  assert.doesNotMatch(menu, /(text|bg|border)-(blue|yellow|amber|green|red)-\d/)
  console.log('pricing-contas-ordem-colunas: ok')
})().catch((e) => { console.error(e); process.exit(1) })
