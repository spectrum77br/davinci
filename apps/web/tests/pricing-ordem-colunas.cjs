// Run from apps/web: node tests/pricing-ordem-colunas.cjs
// Tabela de Preços — M-476 (04/12/2026): no Layout ▾, arrastar a linha da coluna muda a ordem; o menu
// segue a ordem da tabela, o Kit anda inteiro e Descrição, custo e contas ficam parados. Num DOM de
// mentira (jsdom), o trecho real da página (colunas, menu, cabeçalho e linhas da grade) com a peça comum
// de verdade (composables/useOrdemColunas.ts; as regras dela em ordem-colunas.cjs). Só dados FALSOS.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { pretendToBeVisual: true, url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'getComputedStyle', 'localStorage']) {
  Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
// Os quadros (a rolagem na borda) só andam quando o teste manda.
let quadros = []
globalThis.requestAnimationFrame = (f) => quadros.push(f)
globalThis.cancelAnimationFrame = () => { quadros = [] }
// O jsdom não desenha: no menu de 200px, linha de 24px e caixa aberta do Filtrar de 72px.
const alturaDe = (el) => 24 + (el.querySelector('[data-caixa-filtro]') ? 72 : 0)
window.HTMLElement.prototype.getBoundingClientRect = function rect() {
  if (this.matches('[data-menu]')) return { top: 0, bottom: 200, height: 200 }
  let top = -this.parentElement.scrollTop
  for (let el = this.previousElementSibling; el; el = el.previousElementSibling) top += alturaDe(el)
  return { top, bottom: top + alturaDe(this), height: alturaDe(this) }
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
const entre = (texto, ini, fim) => {
  const a = texto.indexOf(ini)
  const b = texto.indexOf(fim, a)
  assert.ok(a >= 0 && b > a, `${ini} … ${fim}`)
  return texto.slice(a, b)
}
// A página usa a peça comum, sem arrasto próprio.
assert.match(setup, /import \{ useOrdemColunas \} from '~\/composables\/useOrdemColunas'/)
assert.equal((setup.match(/useOrdemColunas\(/g) || []).length, 2, 'a Tabela e a Contas (M-477)')
assert.doesNotMatch(setup + tpl, /pointermove|data-ordem-traco|draggable=/)

const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const declaracao = (nome) => {
  const st = source.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
    || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
  assert.ok(st, `${nome} existe na página`)
  return st.getText(source)
}
const aoMontar = source.statements.find((s) => ts.isExpressionStatement(s) && s.getText(source).startsWith('onMounted(')
  && s.getText(source).includes('CHAVE_OCULTAR_COLUNA_7D')).getText(source)
const codigo = js([
  ...['CHAVE_OCULTAR_KITS', 'CHAVE_OCULTAR_ESTOQUE_ANTIGA', 'CHAVE_OCULTAR_COLUNA_ESTOQUE', 'CHAVE_OCULTAR_COLUNA_7D',
    'CHAVE_OCULTAR_COLUNA_30D', 'CHAVE_OCULTAR_COLUNA_REPOSICAO', 'CHAVE_OCULTAR_CONDICAO', 'CHAVE_OCULTAR_MODELO',
    'CHAVE_OCULTAR_CATEGORIA_VENDA', 'CHAVE_OCULTAR_CONDICAO_VENDA', 'CHAVE_COLUNAS_OCULTAS_CONTAS', 'lerPreferencia', 'gravarPreferencia',
    'textoCondicao', 'tituloCondicao', 'textoModelo', 'tituloModelo', 'textoCategoriaVenda', 'textoCondicaoVenda', 'tituloCondicaoVenda',
    'textoVendas', 'tituloVendas', 'alternarFiltroLayoutAberto'].map(declaracao),
  // Das larguras ao estiloFixa, inteiro: as colunas, a ordem, o menu e a posição das fixas.
  entre(setup, 'const LARGURA_PRODUTO', '// =========================================================== accounts state'),
  `let paginaMontada = false\n${aoMontar}`,
].join('\n'), ts.ModuleKind.ESNext)

const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
const iMenu = tabela.indexOf('>', tabela.indexOf('data-menu-layout')) + 1
const menu = tabela.slice(iMenu, tabela.indexOf('</PopoverContent>', iMenu))
const linha = entre(tabela.slice(tabela.indexOf('<tbody')), '<tr\n              v-for="(prod, rowIdx) in filteredGridProducts"', '<!-- Account cells')
const tela = compileTemplate({
  source: `<div><div v-if="menuAberto" data-menu style="overflow-y: auto">${menu}</div><table>${entre(tabela, '<thead', '</thead>')}</thead><tbody>${linha}`
    + '<td v-for="acc in gridAccounts" :key="acc.id" :data-linha="rowIdx">{{ acc.id }}</td></tr></tbody></table></div>',
  filename: 'tela', id: 'tela', compilerOptions: { isTS: true },
})
assert.deepEqual(tela.errors, [])
const { render } = rodar(tela.code, require)

const CONTAS = [{ id: 'c1' }, { id: 'c2' }]
const PRODS = ['p1', 'p2'].map((id, i) => ({
  id, sku: `sku${i}`, name: `Produto ${i}`, condicao_nomes: ['Novo'], modelo_nomes: [`Modelo ${i}`], categoria_venda: 'regular',
  condicao_venda_resumos: ['piso 5%'], ...Object.fromEntries(Array.from({ length: 8 }, (_, k) => [`cost_kit${k + 1}`, 101 + k])),
}))
const CHAVE = 'precos.colunasOrdem'
const FABRICA = ['condicao', 'modelo', 'categoriaVenda', 'condicaoVenda', 'estoque', 'v7', 'v30', 'reposicao', 'kit']
const ROTULOS = {
  condicao: 'Condição', modelo: 'Produto modelo', categoriaVenda: 'Categoria de venda', condicaoVenda: 'Condição de venda',
  estoque: 'Estoque', v7: '7d', v30: '30d', reposicao: 'Reposição', kit: 'Kit',
}
const KITS = [1, 2, 3, 4, 5, 6, 7, 8]
const esperar = async () => { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() }

async function montar({ dept = 'celular', admin = true, guardado = {} } = {}) {
  localStorage.clear()
  for (const [k, v] of Object.entries(guardado)) localStorage.setItem(k, v)
  const { ref, computed } = Vue
  const ctx = {
    isAdmin: ref(admin), department: ref(dept), kitCount: computed(() => (ctx.department.value === 'celular' ? 8 : 1)),
    filtroKitExiste: computed(() => ctx.isAdmin.value && ctx.department.value === 'celular'), kitsMarcadosFiltro: ref(null),
    filtroLayoutAberto: ref(null), filtros: ref([]),
    colunasOcultasContas: ref([]), lerColunasOcultasContas: () => [], talvezCarregarMegaStatus: () => {},
    estoqueEstado: ref('ok'), vendas7Estado: ref('ok'), vendasEstado: ref('ok'),
  }
  const fora = {
    // A grade.
    filteredGridProducts: PRODS, gridAccounts: CONTAS, accountGroups: [{ label: 'Shopee', accounts: CONTAS }], nomeColuna: (a) => a.id,
    tipoDe: () => '', platformLabel: () => '', stockMap: { p1: 7, p2: 7 }, salesMap7d: { p1: 8, p2: 8 }, salesMap30d: { p1: 9, p2: 9 },
    formulaReposicao: 'fórmula', tituloEstoque: () => 'parcelas', tituloReposicao: () => 'conta', textoReposicao: () => '-3',
    kitTitulo: (k) => `Kit ${k} = nome`, isEditing: () => false, isFlashed: () => false, canEditProdutos: true, editValue: '',
    startEditProduct: () => {}, setEditInputRef: () => {}, commitEditProduct: () => {}, cancelEdit: () => {},
    // As caixas do Filtrar.
    filtroLinhaLigado: (f) => ctx.filtros.value.includes(f), temBuscaFiltroModelo: false, buscaFiltroModelo: '', OPCAO_MAIOR_QUE: 'maior',
    opcoesNaCaixa: () => [{ value: 'a', label: 'Opção A' }], opcaoFiltroMarcada: () => true, textoMaiorQue: () => '', definirMaiorQue: () => {},
    marcarOpcaoFiltro: (f) => { ctx.filtros.value = [...ctx.filtros.value, f] }, marcarTodasDoFiltro: () => {}, textoPisoCondicaoVenda: '',
    definirPisoCondicaoVenda: () => {},
  }
  const menuAberto = ref(true)
  const el = document.body.appendChild(document.createElement('div'))
  let pg
  const app = Vue.createApp({
    setup() {
      const de = { ...Vue, useOrdemColunas, localStorage, ...ctx }
      // `expor`: tudo o que o menu e a grade usam do trecho da página.
      const expor = ['colunasOrdenadas', 'ordemOriginal', 'pegarColuna', 'classeDaColuna', 'estiloDaColuna', 'dicaDaAlca', 'itensLayout',
        'colunaLayoutVisivel', 'mostrarColunaLayout', 'marcarColunasLayout', 'kitsNaGrade', 'colunasNaGrade', 'colunasFixas', 'larguraGrade',
        'fixasSoltas', 'restoFixasSoltas', 'estiloFixa', 'textoCondicao', 'tituloCondicao', 'textoModelo', 'tituloModelo',
        'textoCategoriaVenda', 'textoCondicaoVenda', 'tituloCondicaoVenda', 'textoVendas', 'tituloVendas', 'alternarFiltroLayoutAberto']
      const nomes = Object.keys(de).filter((n) => /^[A-Za-z_]\w*$/.test(n))
      pg = new Function(...nomes, `${codigo}\nreturn { ${expor.join(', ')} }`)(...nomes.map((n) => de[n]))
      return { ...ctx, ...fora, ...pg, menuAberto }
    },
    render,
  })
  app.config.warnHandler = (m) => { throw new Error(m) }
  app.mount(el)
  await esperar()
  const q = (s) => el.querySelector(s)
  const qq = (s) => [...el.querySelectorAll(s)]
  const t = {
    el, q, qq, pg, ctx, menuAberto, esperar,
    menu: () => qq('[data-layout-item]').map((x) => x.querySelector('.truncate').textContent),
    cab: () => [...qq('thead tr')[2].cells].map((c) => c.textContent.trim()),
    corpo: (n = 0) => [...qq('tbody tr')[n].cells].map((c) => c.textContent.trim()),
    fixas: () => pg.colunasFixas.value.map((c) => `${c.chave}@${c.left}`),
    guardada: () => JSON.parse(localStorage.getItem(CHAVE)),
    linhaDe: (c) => q(`[data-layout-item="${c}"]`),
    fechar: () => { app.unmount(); el.remove() },
  }
  return t
}
const ponteiro = (tipo, alvo, y, x = 50) => alvo.dispatchEvent(new window.PointerEvent(tipo, {
  bubbles: true, cancelable: true, button: 0, isPrimary: true, pointerId: 1, clientX: x, clientY: y,
}))
const meio = (el) => { const r = el.getBoundingClientRect(); return r.top + r.height / 2 }
// Arrasta a linha `c` para antes de `antesDe` (null = depois da última), sem soltar.
async function levar(t, c, antesDe, { pelaAlca = true } = {}) {
  const l = t.linhaDe(c)
  const pega = l.querySelector(pelaAlca ? '.ordem-alca' : '.truncate')
  const y = meio(l.parentElement)
  ponteiro('pointerdown', pega, y)
  const alvo = antesDe ? meio(t.linhaDe(antesDe).parentElement) - 2 : 900
  ponteiro('pointermove', pega, y + 5 * Math.sign(alvo - y))
  ponteiro('pointermove', pega, alvo)
  await Vue.nextTick()
  return { pega, alvo }
}
// Solta; o clique que o navegador manda em seguida vai junto.
async function soltar(t, { pega, alvo }) {
  ponteiro('pointerup', pega, alvo)
  pega.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }))
  await t.esperar()
}
async function arrastar(t, c, antesDe, op) { await soltar(t, await levar(t, c, antesDe, op)) }

;(async () => {
  // ---------- 2, 3 e 4) sem ordem guardada: a de hoje, nos três departamentos, com e sem ADM
  const kitsCab = KITS.map((k) => `kit ${k}`)
  const contas = ['c1', 'c2']
  for (const [dept, admin] of [['celular', true], ['celular', false], ['eletro', true], ['eletro', false], ['mala', true], ['mala', false]]) {
    const t = await montar({ dept, admin })
    const onde = `${dept} ${admin ? 'ADM' : 'equipe'}`
    const celular = dept === 'celular'
    const colunas = FABRICA.filter((c) => (admin || c !== 'condicaoVenda') && (celular || c !== 'kit'))
    assert.deepEqual(t.menu(), [...colunas.map((c) => ROTULOS[c]), 'Pendências'], `${onde}: menu na ordem da tabela, Pendências no fim`)
    const doMeio = colunas.filter((c) => c !== 'kit').map((c) => ROTULOS[c])
    assert.deepEqual(t.cab(), ['Descrição', ...doMeio, ...(celular ? kitsCab : ['custo']), '', ''], onde)
    assert.deepEqual(t.corpo(), ['Produto 0', 'Novo', 'Modelo 0', 'regular', ...(admin ? ['piso 5%'] : []), '7', '8', '9', '-3',
      ...(celular ? KITS.map((k) => String(100 + k)) : ['101']), ...contas], onde)
    assert.equal(localStorage.getItem(CHAVE), null, 'abrir não grava')
    // Pendências: sem alça, sem bloco de coluna e sem "pegar".
    const pend = t.linhaDe('pendencias')
    assert.equal(pend.querySelector('.ordem-alca, input'), null)
    assert.equal(pend.classList.contains('ordem-linha') || 'ordemItem' in pend.parentElement.dataset, false)
    assert.equal(t.qq('.ordem-alca').length, colunas.length)

    // Movem todas: cada coluna do menu para o começo; a Descrição segue em 1º e o custo e as contas no fim.
    for (const c of colunas) {
      await arrastar(t, c, t.q('[data-ordem-item]').dataset.ordemItem)
      const nomes = c === 'kit' ? kitsCab : [ROTULOS[c]]
      const cab = t.cab()
      assert.deepEqual(cab.slice(0, 1 + nomes.length), ['Descrição', ...nomes], `${onde}: ${c}`)
      if (!celular) assert.deepEqual(cab.slice(-3), ['custo', '', ''], `${onde}: custo no fim da esquerda`)
      assert.equal(t.menu().at(-1), 'Pendências')
      // Cabeçalho, células e posição das fixas na mesma ordem; left = soma das larguras antes.
      let left = 0
      const th = [...t.qq('thead tr')[2].cells]
      t.pg.colunasFixas.value.forEach((f, i) => {
        assert.equal(f.left, left, `${onde}: ${f.chave}`)
        for (const celula of [th[i], ...t.qq('tbody tr').map((tr) => tr.cells[i])]) {
          assert.equal(celula.style.left, `${left}px`, `${onde}: ${f.chave}`)
          assert.equal(celula.style.minWidth, `${f.largura}px`)
          if (celula.dataset.coluna) assert.equal(celula.dataset.coluna, f.chave)
        }
        left += f.largura
      })
    }
    t.fechar()
  }
  console.log('pricing-ordem-colunas: três departamentos, com e sem ADM ok')

  // ---------- 3) o exemplo do pedido e o th/td de hoje em qualquer lugar
  {
    const t = await montar({ admin: false })
    const celulas = () => Object.fromEntries([...t.qq('thead tr')[2].cells, ...t.qq('tbody tr')[0].cells]
      .map((c) => [`${c.tagName} ${c.textContent.trim()}`, c.outerHTML.replace(/left: \d+px;/, '')]))
    const antes = celulas()
    await arrastar(t, 'estoque', 'condicao')
    assert.deepEqual(t.fixas().slice(0, 3), ['produto@0', 'estoque@216', 'condicao@272'])
    assert.deepEqual(t.cab().slice(0, 4), ['Descrição', 'Estoque', 'Condição', 'Produto modelo'])
    assert.deepEqual(t.cab().slice(-11), ['Reposição', ...kitsCab, '', ''])
    assert.deepEqual(celulas(), antes, 'título, data-coluna, largura e classes não mudam: só o left')
    // O Kit anda inteiro, do 1 ao 8; com o Filtrar dele ligado, só os marcados, juntos.
    await arrastar(t, 'kit', 'estoque')
    assert.deepEqual(t.fixas().slice(0, 10), ['produto@0', ...KITS.map((k) => `kit${k}@${216 + 56 * (k - 1)}`), 'estoque@664'])
    assert.deepEqual(t.corpo(1).slice(1, 9), KITS.map((k) => String(100 + k)))
    t.ctx.kitsMarcadosFiltro.value = new Set([2, 7])
    await t.esperar()
    assert.deepEqual(t.cab().slice(0, 4), ['Descrição', 'kit 2', 'kit 7', 'Estoque'])
    assert.deepEqual(t.qq('thead tr').slice(0, 2).map((tr) => tr.cells[0].colSpan), [10, 10], 'colspan = as fixas à vista')
    t.fechar()
  }

  // ---------- 4) o alto do menu, a alça e a dica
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
    // Clique simples no nome marca e desmarca, como hoje (menos de 4px não é arrasto).
    const nome = t.linhaDe('estoque').querySelector('.truncate')
    ponteiro('pointerdown', nome, 100); ponteiro('pointermove', nome, 103); ponteiro('pointerup', nome, 103)
    nome.click()
    await t.esperar()
    assert.equal(t.linhaDe('estoque').querySelector('input').checked, false)
    assert.ok(!t.cab().includes('Estoque'))
    // Segurar o nome arrasta; o clique depois de soltar não marca a caixinha.
    await arrastar(t, 'estoque', 'condicao', { pelaAlca: false })
    assert.equal(t.menu()[0], 'Estoque')
    assert.equal(t.linhaDe('estoque').querySelector('input').checked, false, 'a escondida anda e guarda o lugar')
    t.linhaDe('estoque').querySelector('input').click()
    await t.esperar()
    assert.equal(t.cab()[1], 'Estoque')

    // A caixa aberta do Filtrar anda com a linha; caixinha, Filtrar e a caixa não arrastam.
    t.q('[data-filtrar="v7"]').click()
    await t.esperar()
    const caixa = t.q('[data-caixa-filtro="v7"]')
    const ordem = t.menu()
    for (const parado of [t.linhaDe('v7').querySelector('input'), t.q('[data-filtrar="v7"]'), caixa, caixa.querySelector('label')]) {
      const y = meio(t.linhaDe('v7').parentElement)
      ponteiro('pointerdown', parado, y); ponteiro('pointermove', parado, 20); ponteiro('pointerup', parado, 20)
      await t.esperar()
      assert.deepEqual(t.menu(), ordem)
    }
    const pega = await levar(t, 'v7', 'estoque')
    assert.ok(caixa.closest('.ordem-levantada'), 'levantada com a linha')
    assert.ok(t.linhaDe('estoque').parentElement.classList.contains('ordem-traco-antes'))
    assert.equal(t.qq('tbody tr')[0].cells[1].textContent.trim(), '7', 'a tabela só muda ao soltar')
    await soltar(t, pega)
    assert.equal(t.menu()[0], '7d')
    assert.equal(t.linhaDe('v7').nextElementSibling, t.q('[data-caixa-filtro="v7"]'))
    assert.ok(t.q('[data-menu]') && t.ctx.filtroLayoutAberto.value === 'v7', 'menu e caixa continuam abertos')
    // No fim: o traço fica depois da última coluna, nunca depois de Pendências. O menu rola sozinho na borda.
    // Até o fim dele: a linha levantada estica o menu, e ele não rola para o vazio.
    const rola = t.q('[data-menu]')
    const altura = (px) => Object.defineProperty(rola, 'scrollHeight', { value: px, configurable: true })
    Object.defineProperty(rola, 'clientHeight', { value: 200 })
    altura(212)
    const fim = await levar(t, 'v7', null)
    assert.deepEqual(t.qq('.ordem-traco-depois').map((x) => x.dataset.ordemItem), ['kit'])
    altura(900)
    const paradas = [1, 2, 3].map(() => {
      quadros.splice(0).forEach((f) => f())
      return rola.scrollTop
    })
    assert.deepEqual(paradas, [8, 12, 12])
    await soltar(t, fim)
    assert.deepEqual(t.menu().slice(-3), ['Kit', '7d', 'Pendências'])
    t.fechar()
    console.log('pricing-ordem-colunas: menu e arrasto ok')
  }

  // ---------- 5) Esc, pointercancel ou menu redesenhado no meio: nada muda; o Esc não fecha o menu
  {
    const t = await montar()
    const antes = [t.menu(), t.cab()]
    let escDoMenu = 0
    const fechaMenu = (e) => { if (e.key === 'Escape') escDoMenu++ }
    window.addEventListener('keydown', fechaMenu)
    const esc = () => document.body.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    const a = await levar(t, 'estoque', 'condicao')
    esc()
    await soltar(t, a)
    assert.equal(escDoMenu, 0)
    esc()
    assert.equal(escDoMenu, 1, 'fora do arrasto, o Esc é do menu')
    window.removeEventListener('keydown', fechaMenu)
    const b = await levar(t, 'estoque', 'condicao')
    ponteiro('pointercancel', b.pega, b.alvo)
    await soltar(t, b)
    const c = await levar(t, 'estoque', 'condicao')
    t.menuAberto.value = false
    await Vue.nextTick()
    ponteiro('pointerup', document.body, c.alvo)
    t.menuAberto.value = true
    await t.esperar()
    assert.deepEqual([t.menu(), t.cab()], antes)
    assert.equal(localStorage.getItem(CHAVE), null)
    t.fechar()
    console.log('pricing-ordem-colunas: cancelar ok')
  }

  // ---------- 6 e 7) guardada neste navegador; Ordem original; caixinhas e filtros não mexem na ordem
  {
    const t = await montar({ guardado: { 'precos.ocultarKits': '1', 'precos.ocultarColuna7d': '0' } })
    await arrastar(t, 'reposicao', 'condicao')
    const nova = ['reposicao', ...FABRICA.filter((c) => c !== 'reposicao')]
    assert.equal(localStorage.getItem(CHAVE), JSON.stringify(nova), 'a lista das 9 chaves, gravada ao soltar')
    assert.equal(localStorage.getItem('precos.ocultarKits'), '1')
    t.ctx.filtros.value = ['condicao']
    const ocultar = () => Object.keys(localStorage).filter((k) => k.startsWith('precos.ocultar')).sort().map((k) => `${k}=${localStorage.getItem(k)}`)
    // Marcar, desmarcar, Marcar todas e Limpar não mudam a ordem; a escondida guarda o lugar.
    for (const acao of ['layout-limpar', 'layout-marcar-todas']) {
      t.q(`[data-acao="${acao}"]`).click()
      await t.esperar()
      assert.deepEqual([t.guardada(), t.menu()[0]], [nova, 'Reposição'])
    }
    t.linhaDe('reposicao').querySelector('input').click()
    await t.esperar()
    assert.equal(t.cab()[1], 'Condição')
    t.linhaDe('reposicao').querySelector('input').click()
    await t.esperar()
    assert.equal(t.cab()[1], 'Reposição')
    t.linhaDe('modelo').querySelector('input').click()
    await t.esperar()
    const caixas = ocultar()
    t.q('[data-acao="layout-ordem-original"]').click()
    await t.esperar()
    assert.equal(localStorage.getItem(CHAVE), null, 'apaga a chave')
    assert.deepEqual(t.menu(), [...FABRICA.map((c) => ROTULOS[c]), 'Pendências'])
    assert.deepEqual([ocultar(), t.ctx.filtros.value], [caixas, ['condicao']], 'sem mexer em caixinhas e filtros')
    assert.ok(!t.cab().includes('Produto modelo'))
    t.fechar()
  }
  // Uma chave para os 3 departamentos: o Kit (fora do Celular) e a Condição de venda (sem ADM) ficam guardados no lugar.
  {
    const guardada = ['kit', 'estoque', 'condicaoVenda', 'condicao', 'modelo', 'categoriaVenda', 'v7', 'v30', 'reposicao']
    const t = await montar({ dept: 'mala', admin: false, guardado: { [CHAVE]: JSON.stringify(guardada) } })
    assert.deepEqual(t.cab(), ['Descrição', 'Estoque', 'Condição', 'Produto modelo', 'Categoria de venda', '7d', '30d', 'Reposição', 'custo', '', ''])
    assert.deepEqual(t.guardada(), guardada, 'ler não grava')
    await arrastar(t, 'v7', 'condicao')
    const depois = ['kit', 'estoque', 'condicaoVenda', 'v7', 'condicao', 'modelo', 'categoriaVenda', 'v30', 'reposicao']
    assert.deepEqual(t.guardada(), depois)
    t.ctx.department.value = 'celular'
    t.ctx.isAdmin.value = true
    await t.esperar()
    assert.deepEqual(t.menu(), [...depois.map((c) => ROTULOS[c]), 'Pendências'])
    assert.deepEqual(t.cab().slice(0, 11), ['Descrição', ...kitsCab, 'Estoque', 'Condição de venda'])
    // Eletro, mesma chave: … | Reposição | custo | contas.
    t.ctx.department.value = 'eletro'
    await t.esperar()
    assert.deepEqual(t.cab().slice(-4), ['Reposição', 'custo', '', ''])
    t.fechar()
  }
  // Soltar no fim: logo depois da última coluna do menu, antes das que não aparecem.
  {
    const t = await montar({ dept: 'mala' })
    await arrastar(t, 'condicao', null)
    assert.deepEqual(t.guardada(), ['modelo', 'categoriaVenda', 'condicaoVenda', 'estoque', 'v7', 'v30', 'reposicao', 'condicao', 'kit'])
    assert.deepEqual(t.cab().slice(-4), ['Condição', 'custo', '', ''])
    t.fechar()
  }
  // Chave estragada = a de fábrica; desconhecida e repetida saem; a que falta entra depois da anterior dela.
  for (const [texto, esperada] of [
    ['{{{', FABRICA], ['estoque,kit', FABRICA], ['[]', FABRICA], ['null', FABRICA],
    [JSON.stringify(['estoque', 'custo', 'produto', 'olho', ...FABRICA.filter((c) => c !== 'estoque')]), ['estoque', ...FABRICA.filter((c) => c !== 'estoque')]],
    [JSON.stringify(['kit', ...FABRICA]), ['kit', ...FABRICA.slice(0, -1)]],
    [JSON.stringify(['kit', 'condicao', 'estoque', 'v30']), ['kit', 'condicao', 'modelo', 'categoriaVenda', 'condicaoVenda', 'estoque', 'v7', 'v30', 'reposicao']],
  ]) {
    const t = await montar({ guardado: { [CHAVE]: texto } })
    assert.deepEqual(t.pg.colunasOrdenadas.value.map((c) => c.chave), esperada, texto)
    assert.equal(localStorage.getItem(CHAVE), texto)
    t.fechar()
  }
  console.log('pricing-ordem-colunas: guardada ok')

  // ---------- 8) tela estreita: só a Descrição grudada, com as outras na ordem da pessoa
  {
    const t = await montar({ guardado: { [CHAVE]: JSON.stringify(['estoque', ...FABRICA.filter((c) => c !== 'estoque')]) } })
    t.pg.larguraGrade.value = 1150
    await t.esperar()
    const th = [...t.qq('thead tr')[2].cells]
    assert.deepEqual(th.slice(0, 3).map((c) => [c.textContent.trim(), c.style.position]), [['Descrição', ''], ['Estoque', 'static'], ['Condição', 'static']])
    assert.ok(t.qq('tbody tr').every((tr) => tr.cells[0].style.left === '0px' && tr.cells[1].style.position === 'static'))
    t.fechar()
    // A ordem própria não acende o Layout e o Excel não a segue.
    for (const nome of ['filtroLayoutLigado', 'filtroLinhaLigado', 'handleExportExcel']) {
      assert.doesNotMatch(declaracao(nome), /[oO]rdem(Colunas|Original)|colunas(Ordenadas|DoLayout|NaGrade)/, nome)
    }
  }

  // ---------- temas Amarelo e Azul: o menu só com as cores do tema (as da peça também)
  {
    const globais = ler('assets/css/globals.css')
    const peca = ler('assets/css/ordemColunas.css')
    for (const tema of ['amarelo', 'azul']) {
      const bloco = entre(globais, `[data-tema="${tema}"] {`, '}')
      for (const v of ['--primary', '--tema-texto', '--tema-cabecalho']) assert.match(bloco, new RegExp(`${v}:`), `${tema} ${v}`)
    }
    assert.match(peca, /hsl\(var\(--tema-cabecalho\)\)[\s\S]*hsl\(var\(--primary\)\)/)
    assert.doesNotMatch(menu, /(text|bg|border)-(blue|yellow|amber|green|red)-\d/)
    assert.doesNotMatch(menu.replace(/<!--[\s\S]*?-->/g, ''), /Bling/)
  }
  console.log('pricing-ordem-colunas: ok')
})().catch((e) => { console.error(e); process.exit(1) })
