// node --test tests/devolucao-estoque-novo-m597.cjs
// M-597 (07/12/2026): na janela "Devolver ao estoque", com "Criar novo" escolhido, o bloco
// "O PRODUTO NOVO NASCE COM" mostra os 11 campos obrigatórios que o servidor manda (M-596) e
// pergunta os que o produto de origem não tem; sem resposta, confirmar fica desligado. A recusa
// do servidor (422) aparece DENTRO da janela, sem perder o que foi preenchido.
//
// Monta o components/DevolucaoEstoqueModal.vue DE VERDADE no jsdom, com API falsa. E roda as
// funções reais da tela antiga (pages/devolucoes-antigo.vue) que deixam a janela esperando o
// servidor e devolvem a ela a recusa.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const base = path.join(__dirname, '..')
const req = (n) => require(require.resolve(n, { paths: [base] }))
const { JSDOM } = req('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/' })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'HTMLSelectElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) globalThis[n] = n === 'window' ? window : window[n]
const ts = req('typescript')
const Vue = req('vue')
const { parse, compileScript } = req('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

const file = path.join(base, 'components/DevolucaoEstoqueModal.vue')
const { descriptor, errors } = parse(fs.readFileSync(file, 'utf8'), { filename: file })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'estoque-novo', inlineTemplate: true })
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  throw new Error(`import inesperado: ${nome}`)
}
const mod = { exports: {} }
new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
const Janela = mod.exports.default

const tick = async () => { for (let i = 0; i < 6; i++) { await Promise.resolve(); await Vue.nextTick(); await new Promise((r) => setTimeout(r, 0)) } }

// ── o que o servidor manda (contrato da M-596) ───────────────────────────────
const ID = { preto: 'c-preto', vermelho: 'c-verm', mala: 'cc-mala', insumos: 'cc-ins', catMala: 'k-mala', catIns: 'k-ins', cvSalvado: 'cv-salv', cvAvulso: 'cv-avul' }
const campo = (c, resposta, valor, id = null, falta = false) => ({ campo: c, resposta, valor, id, falta })
const opcoes = (usado) => ({
  cores: [{ id: ID.preto, nome: 'Preto' }, { id: ID.vermelho, nome: 'Vermelho' }],
  centros: [
    { id: ID.insumos, nome: 'Insumos', categoria_venda_id: null, categoria_venda: null, condicao: usado ? 'Salvado' : 'Novo' },
    { id: ID.mala, nome: 'Mala', categoria_venda_id: usado ? ID.cvSalvado : ID.cvAvulso, categoria_venda: usado ? 'salvado' : 'avulso', condicao: usado ? 'Salvado' : 'Novo' },
  ],
  categorias: [{ id: ID.catIns, nome: 'Insumos', centro_custo_id: ID.insumos }, { id: ID.catMala, nome: 'Mala', centro_custo_id: ID.mala }],
})
const variantes = (b) => [{ suffix: '', sku: b, name: 'Mala 20', exists: true }, { suffix: 'us', sku: `${b}.us`, name: null, exists: false }]
// b005.20 voltou Usado: nada falta.
const B005 = {
  base: 'b005.20', allowed_suffixes: ['us'], variants: variantes('b005.20'),
  novo: {
    sku: 'z2838', tag_envio: '.cd', condicao: 'Salvado', origem: 'b005.20',
    campos: [
      campo('Nome', 'nome', 'MALA DE BORDO 20 SALVADO'), campo('Cor', 'cor_id', 'Preto', ID.preto), campo('Formato', null, 'Simples'),
      campo('Código', null, 'z2838'), campo('Centro de custo', 'centro_custo_id', 'Mala', ID.mala), campo('Categoria', 'categoria_id', 'Mala', ID.catMala),
      campo('Categoria de venda', null, 'salvado', ID.cvSalvado), campo('Condição', null, 'Salvado', 'cond-salv'), campo('Custo', 'custo', 100),
      campo('NCM', 'ncm', '42021210'), campo('DUIMP padrão', 'duimp_padrao', '26BR0001398015-8'),
    ],
    faltam: [], motivo: 'Categoria de venda "salvado" porque voltou Usado; Condição Salvado.', opcoes: opcoes(true),
  },
}
// a073 (Kit 2 Rodinha Omaska) voltou Novo: falta a Cor.
const A073 = {
  base: 'a073', allowed_suffixes: ['us'], variants: [{ suffix: '', sku: 'a073', name: 'Kit 2 Rodinha Omaska', exists: true }],
  novo: {
    sku: 'z2839', tag_envio: null, condicao: 'Novo', origem: 'a073',
    campos: [
      campo('Nome', 'nome', 'KIT 2 RODINHA OMASKA'), campo('Cor', 'cor_id', null, null, true), campo('Formato', null, 'Simples'),
      campo('Código', null, 'z2839'), campo('Centro de custo', 'centro_custo_id', 'Mala', ID.mala), campo('Categoria', 'categoria_id', 'Mala', ID.catMala),
      campo('Categoria de venda', null, 'avulso', ID.cvAvulso), campo('Condição', null, 'Novo', 'cond-novo'), campo('Custo', 'custo', 10),
      campo('NCM', 'ncm', '87141000'), campo('DUIMP padrão', 'duimp_padrao', 'DUIMP DO SEGMENTO'),
    ],
    faltam: ['Cor'], motivo: 'Categoria de venda "avulso" porque voltou Novo e o produto é criado (não tem na tabela); Condição Novo.', opcoes: opcoes(false),
  },
}
// Um produto de origem sem quase nada: Centro, Categoria, NCM, DUIMP, Custo e Nome faltam.
const VAZIO = {
  base: 'x900', allowed_suffixes: [], variants: [],
  novo: {
    sku: 'z2840', tag_envio: null, condicao: 'Salvado', origem: 'x900',
    campos: [
      campo('Nome', 'nome', null, null, true), campo('Cor', 'cor_id', 'Preto', ID.preto), campo('Formato', null, 'Simples'),
      campo('Código', null, 'z2840'), campo('Centro de custo', 'centro_custo_id', null, null, true), campo('Categoria', 'categoria_id', null, null, true),
      campo('Categoria de venda', null, null, null, true), campo('Condição', null, 'Salvado', 'cond-salv'), campo('Custo', 'custo', null, null, true),
      campo('NCM', 'ncm', null, null, true), campo('DUIMP padrão', 'duimp_padrao', null, null, true),
    ],
    faltam: ['Nome', 'Centro de custo', 'Categoria', 'Categoria de venda', 'Custo', 'NCM', 'DUIMP padrão'],
    motivo: 'Sem centro de custo: escolha o centro para achar a Categoria de venda ("salvado" se voltou Usado, "avulso" se Novo).',
    opcoes: opcoes(true),
  },
}
// 07/12/2026 (M-596, acabamento): o b005.20 gravado no centro Insumos, que não tem a "salvado":
// a Categoria de venda falta e quem a janela pergunta é o Centro de custo (`pergunta`).
const pergunta = (c, sim) => ({ ...c, pergunta: sim })
const INSUMOS = {
  base: 'b005.21', allowed_suffixes: [], variants: [],
  novo: {
    sku: 'z2841', tag_envio: null, condicao: 'Salvado', origem: 'b005.21',
    campos: [
      pergunta(campo('Nome', 'nome', 'MALA 21 SALVADO'), false), pergunta(campo('Cor', 'cor_id', 'Preto', ID.preto), false),
      pergunta(campo('Formato', null, 'Simples'), false), pergunta(campo('Código', null, 'z2841'), false),
      pergunta(campo('Centro de custo', 'centro_custo_id', 'Insumos', ID.insumos), true),
      pergunta(campo('Categoria', 'categoria_id', 'Insumos', ID.catIns), false),
      pergunta(campo('Categoria de venda', null, null, null, true), false), pergunta(campo('Condição', null, 'Salvado', 'cond-salv'), false),
      pergunta(campo('Custo', 'custo', 50), false), pergunta(campo('NCM', 'ncm', '42021210'), false),
      pergunta(campo('DUIMP padrão', 'duimp_padrao', 'DUIMP'), false),
    ],
    faltam: ['Categoria de venda'],
    motivo: 'O centro de custo Insumos não tem a categoria de venda "salvado" ativa (Cadastros › Categorias de venda).',
    opcoes: opcoes(true),
  },
}
// O ERP não respondeu: a prévia vem com o erro temporário (nada a perguntar).
const ERP_FORA = { ...A073, base: 'a074', novo: { ...A073.novo, origem: 'a074', erro: 'ERP fora do ar, tente de novo em instantes.' } }
// 07/12/2026 (M-596, revisão): falta a Categoria (a do original está inativa no ERP) e o centro
// do original (Mala) não tem nenhuma que o ERP aceite: o servidor pergunta também o Centro de
// custo (`pergunta`). Sem os `pergunta` (a recusa que chega depois), a janela pergunta sozinha.
const ID_CEL = { centro: 'cc-cel', cvSalvado: 'cv-cel-salv', catAcess: 'k-acess' }
const semCategoria = (sku, comPergunta) => {
  const p = (c, sim) => (comPergunta ? pergunta(c, sim) : c)
  return {
    base: sku, allowed_suffixes: [], variants: [],
    novo: {
      sku: 'z2842', tag_envio: '.cd', condicao: 'Salvado', origem: sku,
      campos: [
        p(campo('Nome', 'nome', 'MALA 22 SALVADO'), false), p(campo('Cor', 'cor_id', 'Preto', ID.preto), false),
        p(campo('Formato', null, 'Simples'), false), p(campo('Código', null, 'z2842'), false),
        p(campo('Centro de custo', 'centro_custo_id', 'Mala', ID.mala), true),
        p(campo('Categoria', 'categoria_id', null, null, true), true),
        p(campo('Categoria de venda', null, 'salvado', ID.cvSalvado), false), p(campo('Condição', null, 'Salvado', 'cond-salv'), false),
        p(campo('Custo', 'custo', 50), false), p(campo('NCM', 'ncm', '42021210'), false), p(campo('DUIMP padrão', 'duimp_padrao', 'DUIMP'), false),
      ],
      faltam: ['Categoria'],
      motivo: 'Categoria de venda "salvado" porque voltou Usado; Condição Salvado. A Categoria "Mala" está inativa no ERP (Produtos 2). Escolha outra.',
      opcoes: {
        cores: opcoes(true).cores,
        centros: [
          { id: ID_CEL.centro, nome: 'Celular', categoria_venda_id: ID_CEL.cvSalvado, categoria_venda: 'salvado', condicao: 'Salvado' },
          { id: ID.mala, nome: 'Mala', categoria_venda_id: ID.cvSalvado, categoria_venda: 'salvado', condicao: 'Salvado' },
        ],
        categorias: [{ id: ID_CEL.catAcess, nome: 'Acessórios', centro_custo_id: ID_CEL.centro }],
      },
    },
  }
}
// 07/12/2026 (M-597, revisão): falta a Categoria e o ERP não aceita NENHUMA Categoria cadastrada
// (a lista veio vazia, em nenhum centro): trocar o centro não resolve, o Centro não é perguntado.
const NENHUMA_CATEGORIA = (() => {
  const b = semCategoria('b005.24', true)
  b.novo.campos = b.novo.campos.map((c) => (c.campo === 'Centro de custo' ? { ...c, pergunta: false } : c))
  b.novo.opcoes = { ...b.novo.opcoes, categorias: [] }
  return b
})()
const PREVIAS = {
  'b005.20': B005, a073: A073, x900: VAZIO, 'b005.21': INSUMOS, a074: ERP_FORA,
  'b005.22': semCategoria('b005.22', true), 'b005.23': semCategoria('b005.23', false),
  'b005.24': NENHUMA_CATEGORIA,
}

let chamadas = []
globalThis.ref = Vue.ref; globalThis.computed = Vue.computed; globalThis.watch = Vue.watch
globalThis.useApi = () => ({
  api: async (url) => {
    chamadas.push(url)
    const m = /^\/api\/devolutions\/sku-suffixes\?sku=([^&]+)&condicao=([^&]+)/.exec(url)
    if (!m) throw new Error(`rota inesperada: ${url}`)
    return JSON.parse(JSON.stringify(PREVIAS[decodeURIComponent(m[1])]))
  },
})

async function montar(props) {
  chamadas = []
  const emitido = []
  const estado = Vue.reactive({ open: false, sku: '', condicao: 'Novo', custo: null, soNovo: false, enviando: false, recusa: null, ...props, open: false })
  const el = window.document.createElement('div')
  window.document.body.appendChild(el)
  const app = Vue.createApp({
    render: () => Vue.h(Janela, { ...estado, onConfirm: (p) => emitido.push(['confirm', p]), onCancel: () => emitido.push(['cancel']) }),
  })
  app.component('Button', {
    inheritAttrs: false,
    props: ['disabled', 'size', 'variant'],
    emits: ['click'],
    setup: (p, { slots, emit }) => () => Vue.h('button', { type: 'button', disabled: !!p.disabled, onClick: () => emit('click') }, slots.default?.()),
  })
  const erros = []
  app.config.errorHandler = (e) => { erros.push(e) }
  app.config.warnHandler = (m) => { erros.push(new Error(`aviso do Vue: ${m}`)) }
  app.mount(el)
  estado.open = true
  await tick()
  const linha = (nome) => el.querySelector(`[data-novo-nasce] tr[data-campo="${nome}"]`)
  const botao = (texto) => [...el.querySelectorAll('button')].find((b) => b.textContent.trim().startsWith(texto))
  const clicar = async (b) => { assert.ok(b, 'botão existe'); b.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() }
  const escolher = async (sel, valor) => { sel.value = valor; sel.dispatchEvent(new window.Event('change', { bubbles: true })); await tick() }
  const digitar = async (inp, valor) => { inp.value = valor; inp.dispatchEvent(new window.Event('input', { bubbles: true })); await tick() }
  const criarNovo = () => clicar([...el.querySelectorAll('button')].find((b) => /código previsto/.test(b.textContent)))
  const confirmar = botao.bind(null, 'confirmar')
  const fim = () => { app.unmount(); el.remove(); assert.deepEqual(erros.map(String), [], 'sem erro/aviso do Vue') }
  return { el, estado, emitido, linha, botao, clicar, escolher, digitar, criarNovo, confirmar, fim }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

// ── tela antiga: as funções reais que deixam a janela esperando o servidor ──────────────────────
const pageFile = path.join(base, 'pages/devolucoes-antigo.vue')
const page = parse(fs.readFileSync(pageFile, 'utf8'), { filename: pageFile })
assert.deepEqual(page.errors, [])
const src = page.descriptor.scriptSetup.content
const ast = ts.createSourceFile('devolucoes.ts', src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
function pegar(nome) {
  const no = ast.statements.find((n) => (ts.isFunctionDeclaration(n) && n.name?.text === nome)
    || (ts.isVariableStatement(n) && n.declarationList.declarations.some((d) => d.name.text === nome)))
  assert.ok(no, `a página tem ${nome}`)
  return src.slice(no.getStart(ast), no.getEnd())
}
function telaAntiga() {
  const fonte = ['ESTOQUE_FECHADO', 'seqEstoque', 'estoqueModal', 'askEstoque', 'onEstoqueConfirm', 'onEstoqueCancel',
    'soltarJanelaDoEstoque', 'destinoDaJanela', 'CODIGOS_DO_NOVO', 'recusaDoNovo', 'comJanelaDoEstoque', 'entradaDaLinha'].map(pegar).join('\n\n')
  return new Function('ref', transpile(`${fonte}
return { estoqueModal, askEstoque, onEstoqueConfirm, onEstoqueCancel, soltarJanelaDoEstoque, comJanelaDoEstoque, destinoDaJanela, entradaDaLinha };`))(Vue.ref)
}
// 07/12/2026 (M-596, revisão): o acaoEstoque de verdade da tela antiga (Tentar de novo), com o
// servidor e os avisos de mentira.
function telaAntigaEstoque(api) {
  const avisos = []
  const fonte = ['ESTOQUE_FECHADO', 'seqEstoque', 'estoqueModal', 'askEstoque', 'onEstoqueConfirm', 'onEstoqueCancel',
    'destinoDaJanela', 'CODIGOS_DO_NOVO', 'ERROS_TEMPORARIOS', 'recusaDoNovo', 'comJanelaDoEstoque', 'tentandoEstoque',
    'acaoEstoque', 'apiError'].map(pegar).join('\n\n')
  const p = new Function('ref', 'api', 'pushToast', 'dismissToast', 'aplicarEstoque', 'showStockToast', 'agendarConferencia', transpile(`${fonte}
return { estoqueModal, onEstoqueCancel, acaoEstoque };`))(Vue.ref, api, (t) => { avisos.push(t); return avisos.length }, () => {}, () => {}, () => {}, () => {})
  return { ...p, avisos }
}
const erro422 = (detail) => { const e = new Error('422'); e.status = 422; e.data = { detail }; return e }

;(async () => {
  // 1 ─ b005.20 Usado: o bloco completo, os 11 com *, nada falta; confirmar ligado
  {
    const t = await montar({ sku: 'b005.20', condicao: 'Usado', custo: 100 })
    assert.deepEqual(chamadas, ['/api/devolutions/sku-suffixes?sku=b005.20&condicao=Usado&custo=100'], 'a prévia leva o custo da linha')
    assert.match(texto(t.el), /z2838 \(código previsto\)/, 'o cartão Criar novo fica igual')
    assert.match(texto(t.el), /Tag de envio: \.cd · Condição: Salvado/)
    assert.equal(t.el.querySelector('[data-novo-nasce]'), null, 'sem Criar novo escolhido, sem o bloco')
    await t.criarNovo()
    const bloco = t.el.querySelector('[data-novo-nasce]')
    assert.ok(bloco)
    assert.match(texto(bloco.querySelector('p')), /^O produto novo nasce com$/i)
    assert.deepEqual([...bloco.querySelectorAll('tr')].map((tr) => texto(tr.querySelector('th'))), [
      'Nome *', 'Cor *', 'Formato *', 'Código *', 'Centro de custo *', 'Categoria *', 'Categoria de venda *',
      'Condição *', 'Custo (R$) *', 'NCM *', 'DUIMP padrão *',
    ])
    assert.deepEqual([...bloco.querySelectorAll('tr')].map((tr) => texto(tr.querySelector('td'))), [
      'MALA DE BORDO 20 SALVADO', 'Preto', 'Simples', 'z2838 (previsto)', 'Mala', 'Mala', 'salvado', 'Salvado', '100,00', '42021210', '26BR0001398015-8',
    ])
    assert.equal(bloco.querySelectorAll('select, input').length, 0, 'nada a perguntar')
    assert.equal(texto(bloco.querySelector('[data-novo-origem]')), 'Vêm do produto de origem b005.20. Categoria de venda "salvado" porque voltou Usado; Condição Salvado.')
    assert.equal(t.el.querySelector('[data-falta-preencher]'), null)
    assert.equal(t.confirmar().disabled, false, 'nada falta: confirmar ligado')
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido, [['confirm', { nova_tag: '-', campos: {} }]], 'sem perguntas: campos vazio (vale o do original)')
    t.fim()
  }

  // 2 ─ a073 Novo: a Cor vira menu em vermelho; confirmar desligado até escolher
  {
    const t = await montar({ sku: 'a073', condicao: 'Novo' })
    assert.deepEqual(chamadas, ['/api/devolutions/sku-suffixes?sku=a073&condicao=Novo'], 'sem custo da linha: a prévia acha o dela')
    await t.criarNovo()
    const cor = t.linha('Cor')
    const menu = cor.querySelector('select')
    assert.ok(menu, 'a Cor que falta é um menu')
    assert.match(menu.className, /border-red-400/, 'borda vermelha')
    assert.deepEqual([...menu.options].map((o) => o.textContent.trim()), ['escolha a cor', 'Preto', 'Vermelho'])
    assert.equal(texto(cor.querySelector('td p')), 'o produto de origem a073 não tem Cor')
    assert.equal(t.linha('Nome').querySelector('input'), null, 'o resto vem do original (texto)')
    assert.equal(texto(t.linha('Categoria de venda').querySelector('td')), 'avulso')
    assert.equal(texto(t.linha('Custo').querySelector('td')), '10,00')
    assert.equal(texto(t.el.querySelector('[data-novo-origem]')), 'Vêm do produto de origem a073. Categoria de venda "avulso" porque voltou Novo e o produto é criado (não tem na tabela); Condição Novo.')
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: Cor')
    assert.equal(t.confirmar().disabled, true, 'falta a Cor: confirmar desligado')
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido, [], 'desligado não manda')
    await t.escolher(menu, ID.vermelho)
    assert.doesNotMatch(t.linha('Cor').querySelector('select').className, /border-red-400/)
    assert.equal(t.el.querySelector('[data-falta-preencher]'), null)
    assert.equal(t.confirmar().disabled, false)
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido, [['confirm', { nova_tag: '-', campos: { cor_id: ID.vermelho } }]], 'só a resposta do que faltava')
    t.fim()
  }

  // 3 ─ o que falta vira a caixa certa; escolher o Centro recalcula Categoria de venda, Condição e o menu de Categoria
  {
    const t = await montar({ sku: 'x900', condicao: 'Usado' })
    await t.criarNovo()
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: Nome, Centro de custo, Categoria, Categoria de venda, Custo, NCM, DUIMP padrão')
    assert.ok(t.linha('Nome').querySelector('input[maxlength="120"]'), 'Nome = texto')
    assert.ok(t.linha('Custo').querySelector('input[type="number"]'), 'Custo = número')
    assert.ok(t.linha('NCM').querySelector('input[inputmode="numeric"]'), 'NCM = caixa de números')
    assert.ok(t.linha('DUIMP padrão').querySelector('input[maxlength="75"]'), 'DUIMP = texto até 75')
    assert.equal(t.linha('Categoria de venda').querySelector('select, input'), null, 'Categoria de venda nunca é perguntada')
    assert.equal(t.linha('Condição').querySelector('select, input'), null, 'Condição nunca é perguntada')
    assert.equal(t.linha('Formato').querySelector('select, input'), null)
    assert.equal(t.linha('Código').querySelector('select, input'), null)
    const categoria = () => t.linha('Categoria').querySelector('select')
    assert.equal(categoria().disabled, true, 'sem centro, a Categoria espera o centro')
    assert.equal(texto(categoria().options[0]), 'escolha o centro de custo antes')
    assert.match(texto(t.el.querySelector('[data-novo-origem]')), /Sem centro de custo: escolha o centro/)
    // centro sem a categoria de venda "salvado": ela continua faltando, com o porquê
    await t.escolher(t.linha('Centro de custo').querySelector('select'), ID.insumos)
    assert.deepEqual([...categoria().options].map((o) => texto(o)), ['escolha a categoria', 'Insumos'], 'só as categorias do centro')
    assert.equal(texto(t.linha('Categoria de venda').querySelector('td')), '—')
    assert.match(texto(t.el.querySelector('[data-novo-origem]')), /O centro de custo Insumos não tem a categoria de venda "salvado" ativa/)
    await t.escolher(categoria(), ID.catIns)
    // trocar o centro: a categoria do outro centro sai; Categoria de venda e Condição do centro novo
    await t.escolher(t.linha('Centro de custo').querySelector('select'), ID.mala)
    assert.deepEqual([...categoria().options].map((o) => texto(o)), ['escolha a categoria', 'Mala'])
    assert.equal(categoria().value, '', 'a Categoria de outro centro sai')
    assert.equal(texto(t.linha('Categoria de venda').querySelector('td')), 'salvado')
    assert.equal(texto(t.linha('Condição').querySelector('td')), 'Salvado')
    assert.match(texto(t.el.querySelector('[data-novo-origem]')), /Categoria de venda "salvado" porque voltou Usado; Condição Salvado\.$/)
    await t.escolher(categoria(), ID.catMala)
    await t.digitar(t.linha('Nome').querySelector('input'), '  Mala   nova  ')
    await t.digitar(t.linha('Custo').querySelector('input'), '35.5')
    await t.digitar(t.linha('NCM').querySelector('input'), '4202.12')
    assert.equal(t.linha('NCM').querySelector('input').value, '420212', 'só números')
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: NCM, DUIMP padrão', 'NCM com menos de 8 números ainda falta')
    await t.digitar(t.linha('NCM').querySelector('input'), '4202.12.10')
    await t.digitar(t.linha('DUIMP padrão').querySelector('input'), '26BR0001398015-8')
    assert.equal(t.el.querySelector('[data-falta-preencher]'), null)
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido.at(-1), ['confirm', { nova_tag: '-', campos: {
      nome: 'Mala   nova', centro_custo_id: ID.mala, categoria_id: ID.catMala, custo: 35.5, ncm: '42021210', duimp_padrao: '26BR0001398015-8',
    } }])
    t.fim()
  }

  // 4 ─ a recusa do servidor (422) aparece na janela, sem perder o que foi preenchido
  {
    const t = await montar({ sku: 'x900', condicao: 'Usado' })
    await t.criarNovo()
    await t.escolher(t.linha('Centro de custo').querySelector('select'), ID.mala)
    await t.escolher(t.linha('Categoria').querySelector('select'), ID.catMala)
    await t.digitar(t.linha('Nome').querySelector('input'), 'Mala nova')
    await t.digitar(t.linha('Custo').querySelector('input'), '35')
    await t.digitar(t.linha('NCM').querySelector('input'), '12345678')
    await t.digitar(t.linha('DUIMP padrão').querySelector('input'), 'a|b')
    await t.clicar(t.confirmar())
    assert.equal(t.emitido.length, 1)
    // a página manda: a janela espera aberta, sem deixar cancelar
    t.estado.enviando = true
    await tick()
    assert.equal(t.confirmar(), undefined, 'enviando: o botão mostra "enviando…"')
    assert.equal(t.botao('enviando').disabled, true)
    await t.clicar(t.botao('cancelar'))
    assert.equal(t.emitido.length, 1, 'enviando: cancelar não fecha')
    assert.equal(t.linha('NCM').querySelector('input').disabled, true)
    // o servidor recusou a DUIMP e disse que falta a Cor (que o original tinha)
    t.estado.enviando = false
    t.estado.recusa = { message: 'A DUIMP padrão não pode ter "|" (ele separa as linhas da etiqueta).', campo: 'DUIMP padrão', faltam: [] }
    await tick()
    assert.equal(texto(t.el.querySelector('[data-recusa]')), 'A DUIMP padrão não pode ter "|" (ele separa as linhas da etiqueta).')
    assert.match(t.linha('DUIMP padrão').querySelector('input').className, /border-red-400/, 'o campo recusado em vermelho')
    assert.equal(t.linha('DUIMP padrão').querySelector('input').value, 'a|b', 'o que foi preenchido fica')
    assert.equal(t.linha('NCM').querySelector('input').value, '12345678')
    assert.equal(t.linha('Categoria').querySelector('select').value, ID.catMala)
    assert.deepEqual(chamadas.length, 1, 'não recarrega a prévia')
    t.estado.recusa = { message: 'Falta preencher: Cor. Nada foi criado.', faltam: ['Cor'] }
    await tick()
    assert.equal(texto(t.el.querySelector('[data-recusa]')), 'Falta preencher: Cor. Nada foi criado.')
    assert.ok(t.linha('Cor').querySelector('select'), 'a Cor que o servidor diz faltar vira pergunta')
    assert.equal(t.confirmar().disabled, true)
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: Cor')
    await t.escolher(t.linha('Cor').querySelector('select'), ID.preto)
    await t.digitar(t.linha('DUIMP padrão').querySelector('input'), 'ab')
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido.at(-1)[1].campos, { nome: 'Mala nova', cor_id: ID.preto, centro_custo_id: ID.mala, categoria_id: ID.catMala, custo: 35, ncm: '12345678', duimp_padrao: 'ab' })
    t.fim()
  }

  // 5 ─ "Voltar num produto existente" continua igual, sem o bloco; só Criar novo (Tentar de novo)
  {
    const t = await montar({ sku: 'a073', condicao: 'Novo' })
    assert.match(texto(t.el), /Voltar num produto existente/)
    await t.criarNovo()
    assert.ok(t.el.querySelector('[data-novo-nasce]'))
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b).startsWith('a073')))
    assert.equal(t.el.querySelector('[data-novo-nasce]'), null, 'existente escolhido: sem o bloco')
    assert.equal(t.el.querySelector('[data-falta-preencher]'), null)
    assert.equal(t.confirmar().disabled, false)
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido, [['confirm', { destino_sku: 'a073' }]])
    t.fim()
    const s = await montar({ sku: 'a073', condicao: 'Novo', soNovo: true })
    assert.doesNotMatch(texto(s.el), /Voltar num produto existente|Estoques existentes/)
    assert.ok(s.el.querySelector('[data-novo-nasce]'), 'só Criar novo: já escolhido')
    assert.ok(s.linha('Cor').querySelector('select'))
    s.fim()
  }

  // 6 ─ tela antiga: a janela espera o servidor no Criar novo; a recusa volta para ela e reenvia
  {
    const p = telaAntiga()
    const corpo = { sku: 'a073', estoque_nova_tag: '-', estoque_novo_campos: null }
    const pedido = p.askEstoque('a073', 'Novo', 10)
    assert.deepEqual([p.estoqueModal.value.open, p.estoqueModal.value.custo, p.estoqueModal.value.soNovo], [true, 10, false])
    p.onEstoqueConfirm({ nova_tag: '-', campos: {} })
    assert.deepEqual(await pedido, { nova_tag: '-', campos: {} })
    assert.deepEqual([p.estoqueModal.value.open, p.estoqueModal.value.enviando], [true, true], 'Criar novo: a janela espera aberta')
    p.onEstoqueCancel()
    assert.equal(p.estoqueModal.value.open, true, 'enviando: Esc/cancelar não fecha')
    const enviados = []
    const respostas = [erro422({ code: 'falta_preencher', message: 'Falta preencher: Cor. Nada foi criado.', faltam: ['Cor'] }), { ok: true }]
    const envio = p.comJanelaDoEstoque(async () => {
      enviados.push(JSON.parse(JSON.stringify(corpo)))
      const r = respostas.shift()
      if (r instanceof Error) throw r
      return r
    }, (r) => Object.assign(corpo, p.destinoDaJanela(r)))
    await tick()
    assert.deepEqual([p.estoqueModal.value.open, p.estoqueModal.value.enviando], [true, false])
    assert.deepEqual(p.estoqueModal.value.recusa, { message: 'Falta preencher: Cor. Nada foi criado.', campo: null, faltam: ['Cor'] }, 'a recusa vai para a janela')
    p.onEstoqueConfirm({ nova_tag: '-', campos: { cor_id: ID.preto } })
    assert.deepEqual(await envio, { ok: true })
    assert.deepEqual(enviados.map((b) => b.estoque_novo_campos), [null, { cor_id: ID.preto }], 'reenviou com a resposta nova')
    assert.equal(p.estoqueModal.value.open, false, 'deu certo: a janela fecha')
    // cancelar depois da recusa: o erro de sempre (nada foi gravado) e a janela fecha
    p.askEstoque('a073', 'Novo')
    p.onEstoqueConfirm({ nova_tag: '-', campos: {} })
    const recusa = erro422({ code: 'ncm_invalido', message: 'NCM inválido: use os 8 números, com ou sem pontos (ex.: 8517.13.00).', campo: 'NCM' })
    const cancelado = p.comJanelaDoEstoque(async () => { throw recusa }, () => {})
    await tick()
    assert.equal(p.estoqueModal.value.recusa.campo, 'NCM')
    p.onEstoqueCancel()
    await assert.rejects(cancelado, (e) => e === recusa)
    assert.equal(p.estoqueModal.value.open, false)
    // outro erro (não é dos campos): fecha e segue como sempre
    p.askEstoque('a073', 'Novo')
    p.onEstoqueConfirm({ nova_tag: '-', campos: {} })
    const outro = erro422({ code: 'link_envio_obrigatorio', message: 'Link envio' })
    await assert.rejects(p.comJanelaDoEstoque(async () => { throw outro }, () => {}), (e) => e === outro)
    assert.equal(p.estoqueModal.value.open, false)
    // sem a janela esperando (save comum): só manda, e a recusa segue como erro
    await assert.rejects(p.comJanelaDoEstoque(async () => { throw recusa }, () => {}), (e) => e === recusa)
    // voltar num existente: fecha na hora (como antes)
    const existente = p.askEstoque('a073', 'Novo')
    p.onEstoqueConfirm({ destino_sku: 'a073' })
    assert.deepEqual(await existente, { destino_sku: 'a073' })
    assert.equal(p.estoqueModal.value.open, false)
    // o save barrou antes de mandar: a janela que esperava fecha
    p.askEstoque('a073', 'Usado')
    p.onEstoqueConfirm({ nova_tag: '-', campos: {} })
    p.soltarJanelaDoEstoque()
    assert.equal(p.estoqueModal.value.open, false)
    // a linha que voltou: Trocado = o item da troca; Manutenção = o destino; Sucata = nada
    assert.deepEqual(p.entradaDaLinha({ condicao_produto: 'Trocado', sku: 'f105.ci', troca_sku: ' dg020.ci ', troca_condicao: 'Usado' }), { sku: 'dg020.ci', condicao: 'Usado' })
    assert.deepEqual(p.entradaDaLinha({ condicao_produto: 'Manutenção', sku: 'f105.ci', manutencao_destino: 'Novo' }), { sku: 'f105.ci', condicao: 'Novo' })
    assert.equal(p.entradaDaLinha({ condicao_produto: 'Manutenção', sku: 'f105.ci', manutencao_destino: 'Sucata' }), null)
    assert.deepEqual(p.entradaDaLinha({ condicao_produto: 'Usado', sku: 'b005.20' }), { sku: 'b005.20', condicao: 'Usado' })
  }

  // 7 ─ M-596 (acabamento): centro sem a "salvado" vira pergunta (o porquê na linha); escolhido
  //     outro centro, a Categoria do original (de outro centro) também vira pergunta
  {
    const t = await montar({ sku: 'b005.21', condicao: 'Usado' })
    await t.criarNovo()
    const centro = t.linha('Centro de custo')
    assert.ok(centro.querySelector('select'), 'o Centro de custo é perguntado')
    assert.equal(texto(centro.querySelector('td p')), 'o centro de custo Insumos não tem a categoria de venda "salvado" ativa: escolha outro')
    assert.equal(t.linha('Categoria').querySelector('select'), null, 'a Categoria do original vale enquanto o centro é o dele')
    assert.equal(texto(t.linha('Categoria').querySelector('td')), 'Insumos')
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: Centro de custo, Categoria de venda')
    assert.equal(t.confirmar().disabled, true)
    await t.escolher(centro.querySelector('select'), ID.mala)
    assert.equal(texto(t.linha('Categoria de venda').querySelector('td')), 'salvado')
    const categoria = t.linha('Categoria').querySelector('select')
    assert.ok(categoria, 'outro centro: a Categoria do original (Insumos) vira pergunta')
    assert.deepEqual([...categoria.options].map((o) => texto(o)), ['escolha a categoria', 'Mala'])
    assert.equal(texto(t.linha('Categoria').querySelector('td p')), 'a Categoria Insumos do produto de origem é de outro centro de custo: escolha uma do Mala')
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: Categoria')
    await t.escolher(categoria, ID.catMala)
    assert.equal(t.confirmar().disabled, false)
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido, [['confirm', { nova_tag: '-', campos: { centro_custo_id: ID.mala, categoria_id: ID.catMala } }]])
    t.fim()
  }

  // 8 ─ M-596 (acabamento): ERP fora do ar: o erro temporário no lugar do bloco, confirmar desligado;
  //     voltar num existente continua valendo
  {
    const t = await montar({ sku: 'a074', condicao: 'Novo' })
    await t.criarNovo()
    assert.equal(texto(t.el.querySelector('[data-novo-erro]')), 'ERP fora do ar, tente de novo em instantes.')
    assert.equal(t.el.querySelector('[data-novo-nasce]'), null)
    assert.equal(t.el.querySelector('[data-falta-preencher]'), null, 'não vira "Falta preencher"')
    assert.equal(t.confirmar().disabled, true)
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b).startsWith('a073')))
    assert.equal(t.el.querySelector('[data-novo-erro]'), null)
    assert.equal(t.confirmar().disabled, false)
    t.fim()
  }

  // 9 ─ M-596 (acabamento): a prévia leva o texto "produtos" da linha (o Nome sem o do original);
  //     o Nome perguntado de quem voltou Usado avisa do " SALVADO"
  {
    const t = await montar({ sku: 'x900', condicao: 'Usado', custo: 35, produtos: '  Mala Lisa M2  ' })
    assert.deepEqual(chamadas, ['/api/devolutions/sku-suffixes?sku=x900&condicao=Usado&custo=35&produtos=Mala%20Lisa%20M2'])
    await t.criarNovo()
    assert.equal(texto(t.linha('Nome').querySelector('td p')), 'o produto de origem x900 não tem Nome (vai com " SALVADO" no fim)')
    t.fim()
    const n = await montar({ sku: 'x900', condicao: 'Novo' })
    assert.deepEqual(chamadas, ['/api/devolutions/sku-suffixes?sku=x900&condicao=Novo'], 'sem o texto da linha, sem o parâmetro')
    await n.criarNovo()
    assert.equal(texto(n.linha('Nome').querySelector('td p')), 'o produto de origem x900 não tem Nome', 'Novo: sem o aviso')
    n.fim()
  }

  // 10 ─ M-596 (acabamento): a recusa que chega antes da lista (Tentar de novo) com a Categoria de
  //      venda faltando faz o Centro de custo virar pergunta
  {
    const t = await montar({
      sku: 'b005.20', condicao: 'Usado', soNovo: true,
      recusa: { message: 'Falta preencher: Categoria de venda. Nada foi criado.', faltam: ['Categoria de venda'] },
    })
    assert.ok(t.el.querySelector('[data-novo-nasce]'), 'só Criar novo: já escolhido')
    assert.ok(t.linha('Centro de custo').querySelector('select'), 'o Centro de custo vira pergunta')
    assert.equal(texto(t.el.querySelector('[data-recusa]')), 'Falta preencher: Categoria de venda. Nada foi criado.')
    assert.equal(t.confirmar().disabled, true, 'até escolher o centro')
    await t.escolher(t.linha('Centro de custo').querySelector('select'), ID.mala)
    assert.equal(t.confirmar().disabled, false, 'o mesmo centro da Categoria: ela continua valendo')
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido, [['confirm', { nova_tag: '-', campos: { centro_custo_id: ID.mala } }]])
    t.fim()
  }

  // 11 ─ 07/12/2026 (M-596, revisão): falta a Categoria e o centro do produto de origem não tem
  //      nenhuma que o ERP aceite: o menu de Categoria ficava vazio, o Centro não era perguntado e
  //      o confirmar ficava desligado para sempre. Agora o Centro também é perguntado, com o porquê.
  for (const [sku, como] of [['b005.22', 'o servidor manda'], ['b005.23', 'sem o `pergunta` do servidor']]) {
    const t = await montar({ sku, condicao: 'Usado' })
    await t.criarNovo()
    const centro = t.linha('Centro de custo')
    assert.ok(centro.querySelector('select'), `o Centro de custo é perguntado (${como})`)
    assert.equal(texto(centro.querySelector('td p')), 'o centro de custo Mala não tem nenhuma Categoria que o ERP (Produtos 2) aceite: escolha outro')
    const categoria = () => t.linha('Categoria').querySelector('select')
    assert.equal(categoria().disabled, true, 'o centro do original não tem Categoria: espera o centro')
    assert.equal(texto(categoria().options[0]), 'escolha o centro de custo antes')
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: Centro de custo, Categoria')
    assert.equal(t.confirmar().disabled, true)
    await t.escolher(centro.querySelector('select'), ID_CEL.centro)
    assert.deepEqual([...categoria().options].map((o) => texto(o)), ['escolha a categoria', 'Acessórios'], 'as do centro escolhido')
    assert.equal(texto(t.linha('Categoria de venda').querySelector('td')), 'salvado')
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: Categoria')
    await t.escolher(categoria(), ID_CEL.catAcess)
    assert.equal(t.el.querySelector('[data-falta-preencher]'), null)
    assert.equal(t.confirmar().disabled, false, 'respondidos o centro e a Categoria: confirmar ligado')
    await t.clicar(t.confirmar())
    assert.deepEqual(t.emitido, [['confirm', { nova_tag: '-', campos: { centro_custo_id: ID_CEL.centro, categoria_id: ID_CEL.catAcess } }]])
    t.fim()
  }

  // 12 ─ 07/12/2026 (M-597, revisão): falta a Categoria e a lista das que o ERP aceita veio vazia
  //      (nenhuma em nenhum centro): a linha da Categoria diz por que o confirmar está desligado
  {
    const t = await montar({ sku: 'b005.24', condicao: 'Usado' })
    await t.criarNovo()
    assert.equal(t.linha('Centro de custo').querySelector('select'), null, 'trocar o centro não resolve: não é perguntado')
    const categoria = t.linha('Categoria')
    assert.ok(categoria.querySelector('select'), 'a Categoria é perguntada')
    assert.equal(categoria.querySelector('select').disabled, true)
    assert.equal(texto(categoria.querySelector('select').options[0]), 'nenhuma Categoria')
    assert.equal(texto(categoria.querySelector('td p')), 'nenhuma Categoria cadastrada que o ERP aceite: cadastre em Cadastros › Produtos')
    assert.match(categoria.querySelector('td p').className, /text-red-400/)
    assert.equal(texto(t.el.querySelector('[data-falta-preencher]')), 'Falta preencher: Categoria')
    assert.equal(t.confirmar().disabled, true)
    t.fim()
    // com Categorias aceitas em algum centro, o texto de sempre (não o da lista vazia)
    const c = await montar({ sku: 'b005.22', condicao: 'Usado' })
    await c.criarNovo()
    assert.doesNotMatch(texto(c.linha('Categoria')), /nenhuma Categoria cadastrada/)
    c.fim()
  }

  // 13 ─ 07/12/2026 (M-596, revisão): tela antiga, Tentar de novo da linha sem escolha: o Bling sem
  //      responder (503) e o ERP fora são erros temporários: o aviso de erro aparece e a janela
  //      "só Criar novo" NÃO abre. A recusa dos campos (422) abre, como antes.
  for (const [code, message] of [
    ['bling_indisponivel', 'O Bling não respondeu, tente de novo em instantes.'],
    ['erp_fora_do_ar', 'ERP fora do ar, tente de novo em instantes.'],
  ]) {
    const urls = []
    const erro = Object.assign(new Error('503'), { status: 503, data: { detail: { code, message } } })
    const p = telaAntigaEstoque(async (url) => { urls.push(url); throw erro })
    const row = { id: 'L1', pedido_bling: '311419', custo_produto: 100, produtos: 'Kit 2 Rodinha Omaska' }
    await p.acaoEstoque(row, '/api/devolutions/L1/estoque/tentar-de-novo', { confirmo_conferi_no_bling: false }, { sku: 'a073', condicao: 'Usado' })
    assert.equal(urls.length, 1, `${code}: mandou uma vez`)
    assert.equal(p.estoqueModal.value.open, false, `${code}: a janela "só Criar novo" não abre`)
    assert.ok(p.avisos.some((a) => a.kind === 'error' && (a.lines || []).includes(message)), `${code}: o erro aparece`)
  }
  {
    const p = telaAntigaEstoque(async () => { throw erro422({ code: 'falta_preencher', message: 'Falta preencher: Cor. Nada foi criado.', faltam: ['Cor'] }) })
    const row = { id: 'L1', pedido_bling: '311419', custo_produto: 100, produtos: 'Kit 2 Rodinha Omaska' }
    const acao = p.acaoEstoque(row, '/api/devolutions/L1/estoque/tentar-de-novo', {}, { sku: 'a073', condicao: 'Usado' })
    await tick()
    assert.deepEqual([p.estoqueModal.value.open, p.estoqueModal.value.soNovo], [true, true], 'a recusa dos campos abre só o Criar novo')
    assert.equal(p.estoqueModal.value.recusa.message, 'Falta preencher: Cor. Nada foi criado.')
    p.onEstoqueCancel()
    await acao
    assert.equal(p.estoqueModal.value.open, false)
  }

  console.log('ok — janela Devolver ao estoque: o produto novo nasce com (M-597)')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
