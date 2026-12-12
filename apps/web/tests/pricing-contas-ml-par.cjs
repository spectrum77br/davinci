// Run from apps/web: node tests/pricing-contas-ml-par.cjs
// M-52..M-54 (25/11/2026), aba Contas da Tabela de Preços:
// - M-52: Plataforma e depois Conta, as duas à esquerda;
// - M-53: Clássico e Premium da mesma conta ML (mesmo par_id) viram UMA linha
//   (a do Clássico), sem a coluna Tipo ML; Comissão "14% · 19%" com a janela
//   do ADM (PUT /comissao-ml em frações); contadores contam a conta uma vez;
//   excluir com uma confirmação (M-572: pela lixeira da barra, a linha da janela
//   avisa que saem o Clássico e o Premium); conta ML nova sem comissão no corpo;
// - M-54/M-585: Catálogo ML numa caixinha (marcar liga na hora; desmarcar pede
//   confirmação) e as Margens do ADM na janela delas, gravando pelo id do Clássico.
// Executa as funções reais da página e confere o template.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (texto) => {
  const out = ts.transpileModule(texto, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const funcao = (nome) => {
  const n = source.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === nome)
  assert.ok(n, `${nome} existe na página`)
  return n.getText(source)
}
const constante = (nome) => {
  const st = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
  assert.ok(st, `${nome} existe na página`)
  return st.getText(source)
}
// computed(() => …) vira um getter `.value` que recalcula sempre.
const computado = (nome) => {
  const st = source.statements.find((s) => ts.isVariableStatement(s)
    && s.declarationList.declarations.some((d) => d.name.getText(source) === nome))
  assert.ok(st, `${nome} existe na página`)
  const ini = st.declarationList.declarations.find((d) => d.name.getText(source) === nome).initializer
  assert.ok(ini && ts.isCallExpression(ini) && ini.expression.getText(source) === 'computed', `${nome} é computed`)
  return `const ${nome} = { get value() { return (${ini.arguments[0].getText(source)})() } }`
}
const ref = (v) => ({ value: v })
const tick = () => new Promise((r) => setTimeout(r, 0))

// ---------- 1) o par: uma linha na aba (a do Clássico), contadores uma vez
const accounts = ref([])
const isAdmin = ref(true)
const canEditContas = ref(true)
const LABELS = { mercadolivre: 'ML', amazon: 'Amazon', shopee: 'Shopee' }
const platformLabel = (p) => LABELS[p] ?? p
const rotuloTipo = (a) => (/premium/.test(a.listing_type || '') ? 'premium' : /cl[aá]ssico/.test(a.listing_type || '') ? 'clássico' : '')
const pedidos = []
let respostas = []
const api = async (url, opts = {}) => {
  pedidos.push([url, opts.method ?? 'GET', opts.body])
  const r = respostas.shift()
  if (r instanceof Error) throw r
  return typeof r === 'function' ? r() : r
}
const piscadas = []
const flash = (id, campo) => piscadas.push(`${id}:${campo}`)

const f = new Function('accounts', 'isAdmin', 'canEditContas', 'platformLabel', 'rotuloTipo', 'api', 'flash', 'reactive', 'ref', js([
  funcao('ehCatalogo'), funcao('ordemTipo'), funcao('lerPct'),
  computado('linhasPorPar'), funcao('parDe'), funcao('escondidaNaAba'), funcao('irmaDe'),
  funcao('tituloConta'), funcao('tipoDaContaSolta'), funcao('comissaoPadraoMl'),
  constante('CAMPOS_SO_DA_LINHA'), funcao('espelharNaIrma'),
  constante('comissaoMlId'), constante('comissaoMlValores'), constante('comissaoMlSalvando'), constante('comissaoMlErro'),
  funcao('textoComissao'), funcao('textoComissaoPar'), funcao('abrirComissaoMl'), funcao('fecharComissaoMl'), funcao('textoErroComissaoMl'),
  funcao('salvarComissaoMl'),
  computado('accountsByDept'),
  `return { linhasPorPar, parDe, escondidaNaAba, irmaDe, tituloConta, tipoDaContaSolta, comissaoPadraoMl, espelharNaIrma,
    comissaoMlId, comissaoMlValores, comissaoMlErro, textoComissao, textoErroComissaoMl, textoComissaoPar, abrirComissaoMl, fecharComissaoMl, salvarComissaoMl, accountsByDept }`,
].join('\n')))(accounts, isAdmin, canEditContas, platformLabel, rotuloTipo, api, flash, (o) => o, ref)

const conta = (id, extra = {}) => ({
  id, name: id, platform: 'mercadolivre', canal: 'kit', department: 'mala', sort_order: 0, par_id: null,
  listing_type: null, commission: null, ...extra,
})
const fpC = conta('fpC', { name: 'forpaper', listing_type: 'ml classico', par_id: 'P1', commission: '0.1400', observation: 'a' })
const fpP = conta('fpP', { name: 'forpaper', listing_type: 'ml premium', par_id: 'P1', commission: '0.1900', observation: 'a' })
const fpCat = conta('fpCat', { name: 'forpaper', canal: 'catalogo', conta_base_id: 'fpC', par_id: null })
const nexus = conta('nexus', { listing_type: 'ml premium', par_id: 'P2', commission: '0.1900' }) // só Premium
const kfa = conta('kfa', { platform: 'amazon', commission: '0.1500' })
// O Premium vem antes na lista do servidor: o Clássico continua sendo a linha da aba.
accounts.value = [fpP, fpC, fpCat, nexus, kfa]

assert.deepEqual(f.parDe(fpP), { classico: fpC, premium: fpP })
assert.deepEqual(f.parDe(fpC), { classico: fpC, premium: fpP })
assert.equal(f.parDe(nexus), null, 'só um tipo: sem par, como hoje')
assert.equal(f.parDe(kfa), null)
assert.equal(f.parDe(fpCat), null, 'coluna de catálogo não entra no par')
assert.equal(f.escondidaNaAba(fpP), true)
assert.equal(f.escondidaNaAba(fpC), false)
assert.equal(f.escondidaNaAba(nexus), false)
assert.equal(f.irmaDe(fpC), fpP)
assert.equal(f.irmaDe(fpP), fpC)
assert.equal(f.irmaDe(kfa), null)
assert.deepEqual(f.accountsByDept.value.mala.map((a) => a.id), ['fpC', 'kfa', 'nexus'], 'Mala: o par conta uma vez')
assert.equal(f.tituloConta(fpC), 'ML forpaper')
assert.equal(f.tituloConta(kfa), 'Amazon kfa')
assert.equal(f.tipoDaContaSolta(fpC), '', 'com par: sem tipo ao lado')
assert.equal(f.tipoDaContaSolta(nexus), 'Premium')
assert.equal(f.tipoDaContaSolta(conta('x')), 'sem tipo')
assert.equal(f.tipoDaContaSolta(kfa), '')
assert.equal(f.comissaoPadraoMl('mala'), '14% · 19%')
assert.equal(f.comissaoPadraoMl('celular'), '11% · 16%')
assert.equal(f.comissaoPadraoMl('eletro'), '11% · 16%')
// O que o servidor repetiu no Premium: a cópia local acompanha (menos a comissão).
fpC.observation = 'b'
fpC.commission = '0.1500'
f.espelharNaIrma(fpC, ['observation', 'commission'])
assert.equal(fpP.observation, 'b')
assert.equal(fpP.commission, '0.1900', 'comissão é de cada tipo')
fpC.commission = '0.1400'
console.log('pricing contas ML par: par ok')

// ---------- 2) janela da Comissão do ML
;(async () => {
  assert.equal(f.textoComissao('0.1400'), '14')
  assert.equal(f.textoComissao('0.1650'), '16,5')
  assert.equal(f.textoComissao(null), '')
  assert.equal(f.textoComissaoPar({ classico: fpC, premium: fpP }), '14% · 19%')
  assert.equal(f.textoComissaoPar({ classico: { commission: '0.1550' }, premium: { commission: null } }), '15,5% · —')
  f.abrirComissaoMl(fpC)
  assert.equal(f.comissaoMlId.value, 'fpC')
  assert.deepEqual({ ...f.comissaoMlValores }, { classico: '14', premium: '19' })
  // Nada mudou: fecha sem gravar.
  await f.salvarComissaoMl()
  assert.equal(pedidos.length, 0)
  assert.equal(f.comissaoMlId.value, null)

  f.abrirComissaoMl(fpC)
  f.comissaoMlValores.classico = '16,5'
  f.comissaoMlValores.premium = 'abc'
  await f.salvarComissaoMl()
  assert.equal(f.comissaoMlErro.value, 'Premium: use um número de 0 a 99,99, ex.: 14 ou 16,5.')
  assert.equal(pedidos.length, 0)
  // 100% o servidor recusa (a comissão é menor que o preço): a janela já recusa.
  for (const cem of ['100', '100,0', '99,99999']) {
    f.comissaoMlValores.premium = cem
    f.comissaoMlErro.value = ''
    await f.salvarComissaoMl()
    assert.equal(f.comissaoMlErro.value, 'Premium: use um número de 0 a 99,99, ex.: 14 ou 16,5.', cem)
    assert.equal(pedidos.length, 0, cem)
  }
  assert.equal(f.textoErroComissaoMl({ status: 422, data: { detail: [] } }), 'Use um número de 0 a 99,99, ex.: 14 ou 16,5.')

  f.comissaoMlValores.premium = '21'
  respostas = [{ classico: { ...fpC, commission: '0.1650' }, premium: { ...fpP, commission: '0.2100' } }]
  await f.salvarComissaoMl()
  assert.deepEqual(pedidos.pop(), ['/api/pricing/accounts/fpC/comissao-ml', 'PUT', { classico: 0.165, premium: 0.21 }])
  assert.equal(fpC.commission, '0.1650')
  assert.equal(fpP.commission, '0.2100')
  assert.equal(f.comissaoMlId.value, null, 'salvou: fecha')
  assert.deepEqual(piscadas.pop(), 'fpC:commission')

  // Recusa: a janela fica aberta com o motivo.
  f.abrirComissaoMl(fpC)
  f.comissaoMlValores.classico = ''
  respostas = [Object.assign(new Error('x'), { status: 400, data: { detail: { code: 'sem_par' } } })]
  await f.salvarComissaoMl()
  assert.deepEqual(pedidos.pop()[2], { classico: null, premium: 0.21 }, 'vazio = null')
  assert.match(f.comissaoMlErro.value, /não tem Clássico e Premium juntos/)
  assert.equal(f.comissaoMlId.value, 'fpC')
  f.fecharComissaoMl()

  // Só o ADM abre; conta sem par não abre.
  isAdmin.value = false
  f.abrirComissaoMl(fpC)
  assert.equal(f.comissaoMlId.value, null)
  isAdmin.value = true
  f.abrirComissaoMl(nexus)
  assert.equal(f.comissaoMlId.value, null)
  console.log('pricing contas ML par: comissão ok')

  await catalogo()
  await excluirECriar()
  await estouroNaTabela()
  await slots()
  await plataforma()
  template()
  console.log('pricing-contas-ml-par: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})

// ---------- 3) Catálogo ML (M-585): a caixinha liga na hora, desligar pede
// confirmação; as margens próprias (só ADM) na janela delas. Grava pelo Clássico.
async function catalogo() {
  const fpCat2 = { ...fpCat, margens_catalogo: { 1: '0.6400', 2: '0.4400', 3: null, 4: null } }
  const contasDepois = [fpC, fpP, fpCat2, kfa]
  let recarregou = 0
  let releuGrade = 0
  const loadAccounts = async () => { recarregou++; accounts.value = contasDepois.slice() }
  const grid = ref({})
  const loadGrid = async () => { releuGrade++ }
  const toasts = []
  const toast = { success: (t, d) => toasts.push(`${t} | ${d}`), error: (t) => toasts.push(`ERRO ${t}`) }
  const department = ref('mala')
  const DEPARTMENTS = ref([{ value: 'celular', label: 'Celular' }, { value: 'eletro', label: 'Eletro' }, { value: 'mala', label: 'Mala' }])
  const TYPE_HEADERS = ref({ mala: ['Acessórios', '12"', '18" e 20"', '24" acima'] })
  const nTiposAba = ref(4)
  const fmtMargin = (v) => (v == null || v === '' ? '—' : `${(Number(v) * 100).toFixed(1)}%`)
  const computed = (fn) => ({ get value() { return fn() } })
  const onKeyStroke = () => {}
  const g = new Function('accounts', 'isAdmin', 'canEditContas', 'api', 'flash', 'ref', 'computed', 'loadAccounts', 'loadGrid', 'grid',
    'toast', 'department', 'DEPARTMENTS', 'TYPE_HEADERS', 'nTiposAba', 'fmtMargin', 'platformLabel', 'rotuloTipo', 'onKeyStroke', js([
      constante('MAX_CATEGORIAS_VENDA'), funcao('ehCatalogo'), funcao('ordemTipo'), funcao('parseDec'),
      computado('linhasPorPar'), funcao('parDe'), funcao('tituloConta'),
      computado('catalogoPorBase'), funcao('catalogoAtivo'), funcao('podeTerCatalogo'), funcao('margemPropria'),
      funcao('temMargemPropria'), funcao('resumoMargemPropria'),
      constante('catalogoGravando'), constante('catalogoDesligarId'),
      funcao('catalogoMarcadoNaTela'), funcao('caixaCatalogoTravada'), funcao('dicaCaixaCatalogo'),
      funcao('alternarCaixaCatalogo'), funcao('textoErroCatalogo'), funcao('gravarCatalogo'),
      computado('contaCatalogoDesligar'), funcao('rotuloDeptDaConta'), funcao('margensPropriasHojeTexto'),
      funcao('cancelarDesligarCatalogo'), funcao('confirmarDesligarCatalogo'),
      constante('catalogoJanelaId'), constante('catalogoJanelaUsarDaConta'), constante('catalogoJanelaValores'),
      constante('catalogoJanelaUsarAberto'), constante('catalogoJanelaValoresAbertos'),
      constante('catalogoJanelaSalvando'), constante('catalogoJanelaErro'),
      funcao('textoMargemCatalogo'), funcao('margemDaContaTexto'), funcao('podeAbrirMargensCatalogo'),
      funcao('abrirMargensCatalogo'), funcao('fecharMargensCatalogo'), computado('contaMargensCatalogo'),
      funcao('textoErroMargensCatalogo'), funcao('salvarMargensCatalogo'),
      `return { catalogoGravando, catalogoDesligarId, catalogoMarcadoNaTela, caixaCatalogoTravada, dicaCaixaCatalogo,
        alternarCaixaCatalogo, gravarCatalogo, contaCatalogoDesligar, rotuloDeptDaConta, margensPropriasHojeTexto,
        cancelarDesligarCatalogo, confirmarDesligarCatalogo, catalogoJanelaId, catalogoJanelaUsarDaConta,
        catalogoJanelaValores, catalogoJanelaErro, margemDaContaTexto, abrirMargensCatalogo, fecharMargensCatalogo,
        salvarMargensCatalogo, catalogoAtivo, textoMargemCatalogo }`,
    ].join('\n')))(accounts, isAdmin, canEditContas, api, flash, ref, computed, loadAccounts, loadGrid, grid,
    toast, department, DEPARTMENTS, TYPE_HEADERS, nTiposAba, fmtMargin, platformLabel, rotuloTipo, onKeyStroke)
  // O clique na caixinha: o evento traz o estado novo do DOM.
  const clique = (acc, marcada) => {
    const el = { checked: marcada }
    const p = g.alternarCaixaCatalogo(acc, { target: el })
    return { el, p }
  }

  // ---- Estado da caixinha
  accounts.value = [fpC, fpP, kfa] // sem catálogo
  assert.equal(g.catalogoMarcadoNaTela(fpC), false)
  assert.equal(g.caixaCatalogoTravada(fpC), false)
  assert.equal(g.dicaCaixaCatalogo(fpC), 'Catálogo ML desligado — marque para ligar')
  // Conta que não é do ML: desmarcada e travada, com a dica.
  assert.equal(g.catalogoMarcadoNaTela(kfa), false)
  assert.equal(g.caixaCatalogoTravada(kfa), true)
  assert.equal(g.dicaCaixaCatalogo(kfa), 'Catálogo só existe em conta do ML')
  clique(kfa, true)
  assert.equal(pedidos.length, 0, 'não-ML: nada grava')
  // Sem editar Contas: travada, no estado de hoje; o clique não grava.
  canEditContas.value = false
  assert.equal(g.caixaCatalogoTravada(fpC), true)
  assert.match(g.dicaCaixaCatalogo(fpC), /sem permissão/)
  const semPerm = clique(fpC, true)
  assert.equal(semPerm.el.checked, false, 'o DOM volta ao estado da tela')
  assert.equal(pedidos.length, 0)
  canEditContas.value = true

  // ---- Marcar: liga na hora (sem janela), pelo Clássico; trava durante; relê contas e grade.
  respostas = [{}]
  const ligar = clique(fpC, true)
  assert.equal(g.catalogoGravando.value?.ativo, true)
  assert.equal(g.catalogoMarcadoNaTela(fpC), true, 'durante a gravação mostra marcada')
  assert.equal(g.caixaCatalogoTravada(fpC), true, 'travada durante a gravação')
  assert.equal(g.catalogoDesligarId.value, null, 'ligar não abre janela')
  await ligar.p
  await tick()
  assert.deepEqual(pedidos.shift(), ['/api/pricing/accounts/fpC/catalogo', 'POST', { ativo: true }])
  assert.equal(pedidos.length, 0)
  assert.equal(recarregou, 1, 'relê as contas')
  assert.equal(releuGrade, 1, 'relê a grade de Vendas')
  assert.equal(g.catalogoGravando.value, null)
  assert.equal(g.catalogoMarcadoNaTela(fpC), true)
  assert.match(toasts.pop(), /^Catálogo ML ligado \| ML forpaper: colunas novas/)
  assert.ok(piscadas.includes('fpC:catalogo'))

  // Erro: volta ao estado anterior e avisa (409 tipo_obrigatorio tem o texto dele).
  accounts.value = [fpC, fpP, kfa]
  recarregou = 0
  respostas = [Object.assign(new Error('x'), { status: 409, data: { detail: { code: 'tipo_obrigatorio' } } })]
  await clique(fpC, true).p
  assert.equal(g.catalogoMarcadoNaTela(fpC), false, 'voltou a desmarcada')
  assert.equal(g.catalogoGravando.value, null)
  assert.equal(toasts.pop(), 'ERRO Preencha o tipo da conta (Clássico ou Premium) antes de ligar o catálogo.')
  assert.equal(recarregou, 0)
  respostas = [Object.assign(new Error('x'), { status: 500, data: { detail: { code: 'boom' } } })]
  await clique(fpC, true).p
  assert.equal(toasts.pop(), 'ERRO Não foi possível gravar. Tente de novo.')
  pedidos.length = 0

  // ---- Desmarcar: NÃO grava; abre a confirmação com o nome, o centro de custo e as margens.
  accounts.value = [fpC, fpP, fpCat2, kfa]
  assert.equal(g.catalogoMarcadoNaTela(fpC), true)
  assert.equal(g.dicaCaixaCatalogo(fpC), 'Catálogo ML ligado — desmarque para desligar')
  const desmarcar = clique(fpC, false)
  assert.equal(desmarcar.el.checked, true, 'continua marcada até confirmar')
  assert.equal(pedidos.length, 0)
  assert.equal(g.catalogoDesligarId.value, 'fpC')
  assert.equal(g.contaCatalogoDesligar.value, fpC)
  assert.equal(g.rotuloDeptDaConta(fpC), 'Mala')
  assert.equal(g.margensPropriasHojeTexto(fpC), 'Acessórios 64,0% · 12" 44,0%')
  // Cancelar (ou Fechar/Esc): nada muda.
  g.cancelarDesligarCatalogo()
  assert.equal(g.catalogoDesligarId.value, null)
  assert.equal(pedidos.length, 0)
  // Desligar: POST {ativo: false}, relê.
  clique(fpC, false)
  contasDepois.splice(0, contasDepois.length, fpC, fpP, kfa)
  recarregou = 0
  releuGrade = 0
  respostas = [{}]
  await g.confirmarDesligarCatalogo()
  assert.equal(g.catalogoDesligarId.value, null)
  assert.deepEqual(pedidos.pop(), ['/api/pricing/accounts/fpC/catalogo', 'POST', { ativo: false }])
  assert.equal(pedidos.length, 0, 'desligar não mexe em margem')
  assert.equal(recarregou, 1)
  assert.equal(releuGrade, 1)
  assert.match(toasts.pop(), /^Catálogo ML desligado \| ML forpaper$/)
  assert.equal(g.catalogoMarcadoNaTela(fpC), false)
  // Sem margens próprias: "nenhuma".
  accounts.value = [fpC, fpP, { ...fpCat, margens_catalogo: {} }, kfa]
  assert.equal(g.margensPropriasHojeTexto(fpC), 'nenhuma')

  // ---- Margens próprias (só ADM, conta ligada): janela própria, grava no Salvar.
  contasDepois.splice(0, contasDepois.length, fpC, fpP, fpCat2, kfa)
  accounts.value = [fpC, fpP, kfa]
  g.abrirMargensCatalogo(fpC)
  assert.equal(g.catalogoJanelaId.value, null, 'catálogo desligado: sem Margens')
  accounts.value = contasDepois.slice()
  isAdmin.value = false
  g.abrirMargensCatalogo(fpC)
  assert.equal(g.catalogoJanelaId.value, null, 'só o ADM')
  isAdmin.value = true
  fpC.margin2 = '0.3000'
  assert.equal(g.margemDaContaTexto(fpC, 2), '30,0')
  assert.equal(g.margemDaContaTexto(fpC, 5), '—')
  g.abrirMargensCatalogo(fpC)
  assert.equal(g.catalogoJanelaId.value, 'fpC')
  assert.equal(g.catalogoJanelaUsarDaConta.value, false)
  assert.deepEqual(g.catalogoJanelaValores.value, ['64', '44', '', ''])
  // Salvar sem mexer: nenhuma margem vai ao servidor.
  recarregou = 0
  await g.salvarMargensCatalogo()
  assert.equal(pedidos.length, 0, 'nada mudou: sem PATCH')
  assert.equal(g.catalogoJanelaId.value, null)
  // Mexer num campo manda só ele, na coluna de catálogo do Clássico (o servidor copia).
  g.abrirMargensCatalogo(fpC)
  g.catalogoJanelaValores.value = ['64', '31', '', '']
  respostas = [{}]
  await g.salvarMargensCatalogo()
  assert.deepEqual(pedidos.pop(), ['/api/pricing/accounts/fpCat', 'PATCH', { margin2: '0.3100' }], 'só o campo mexido')
  assert.equal(recarregou, 1)
  assert.equal(g.catalogoJanelaId.value, null)
  // "Usar as margens da conta": grava vazio (null) só onde havia margem própria.
  accounts.value = contasDepois.slice()
  g.abrirMargensCatalogo(fpC)
  g.catalogoJanelaUsarDaConta.value = true
  respostas = [{}]
  await g.salvarMargensCatalogo()
  assert.deepEqual(pedidos.pop(), ['/api/pricing/accounts/fpCat', 'PATCH', { margin1: null, margin2: null }])
  // Margem com 2 casas (0,4425): abre "44,25" e Salvar sem mexer não regrava arredondada.
  assert.equal(g.textoMargemCatalogo(0.4425), '44,25')
  assert.equal(g.textoMargemCatalogo(0.445), '44,5')
  assert.equal(g.textoMargemCatalogo(0.4), '40')
  assert.equal(g.textoMargemCatalogo(null), '')
  accounts.value = [fpC, fpP, { ...fpCat, margens_catalogo: { 1: '0.4425', 2: '0.3000', 3: null, 4: null } }, kfa]
  g.abrirMargensCatalogo(fpC)
  assert.deepEqual(g.catalogoJanelaValores.value, ['44,25', '30', '', ''])
  await g.salvarMargensCatalogo()
  assert.equal(pedidos.length, 0, 'nada mudou: sem PATCH')
  // Desmarcar e marcar de novo a caixa (volta como abriu): nada vai.
  g.abrirMargensCatalogo(fpC)
  g.catalogoJanelaUsarDaConta.value = true
  g.catalogoJanelaUsarDaConta.value = false
  await g.salvarMargensCatalogo()
  assert.equal(pedidos.length, 0)
  // Margem inválida: não grava e avisa na janela.
  accounts.value = contasDepois.slice()
  g.abrirMargensCatalogo(fpC)
  g.catalogoJanelaValores.value = ['6x4', '', '', '']
  await g.salvarMargensCatalogo()
  assert.equal(g.catalogoJanelaErro.value, 'Margem inválida em Acessórios')
  assert.equal(pedidos.length, 0)
  assert.equal(g.catalogoJanelaId.value, 'fpC', 'fica aberta')
  // Recusa do servidor: fica aberta com o motivo.
  g.catalogoJanelaValores.value = ['65', '44', '', '']
  respostas = [Object.assign(new Error('x'), { status: 500, data: { detail: {} } })]
  await g.salvarMargensCatalogo()
  assert.equal(g.catalogoJanelaErro.value, 'Não foi possível gravar. Tente de novo.')
  assert.equal(g.catalogoJanelaId.value, 'fpC')
  pedidos.length = 0
  g.fecharMargensCatalogo()
  assert.equal(g.catalogoJanelaId.value, null)
  accounts.value = [fpP, fpC, fpCat, nexus, kfa]
  console.log('pricing contas ML par: catálogo ok')
}

// ---------- 4) excluir o par e criar conta ML
// M-572 (07/12/2026): a lixeira de cada linha (com o confirm) saiu; o par sai
// pelas caixinhas e pela lixeira da barra, com a janela da peça comum. Aqui, a
// linha dessa janela (o aviso de hoje); o envio de 1 id só (o do Clássico) e a
// lista relida, com a tela montada, em pricing-contas-selecao-m572.cjs.
async function excluirECriar() {
  const fpCat2 = { ...fpCat }
  const accountsErr = ref(null)
  const h = new Function('accounts', 'platformLabel', 'rotuloTipo', js([
    funcao('ehCatalogo'), funcao('ordemTipo'),
    computado('linhasPorPar'), funcao('parDe'),
    computado('catalogoPorBase'), funcao('catalogoAtivo'),
    funcao('tipoDaContaSolta'), funcao('nomeDaContaNaSelecao'), funcao('linhaDaJanelaExcluir'),
    'return { nomeDaContaNaSelecao, linhaDaJanelaExcluir }',
  ].join('\n')))(accounts, platformLabel, rotuloTipo)
  accounts.value = [fpC, fpP, fpCat2, kfa, nexus]
  assert.equal(h.nomeDaContaNaSelecao(fpC), 'ML forpaper')
  assert.equal(h.linhaDaJanelaExcluir(fpC), 'ML forpaper: saem o Clássico e o Premium e o Catálogo ML',
    'uma linha para o par, com o catálogo ligado')
  assert.equal(h.linhaDaJanelaExcluir(kfa), 'Amazon kfa', 'fora do ML, só plataforma e conta')
  assert.equal(h.linhaDaJanelaExcluir(nexus), 'ML Premium nexus', 'ML sem par: o tipo, como na coluna Plataforma')
  // Catálogo ligado só no Premium do par: o aviso sai igual.
  accounts.value = [fpC, fpP, { ...fpCat2, conta_base_id: 'fpP' }, kfa]
  assert.match(h.linhaDaJanelaExcluir(fpC), /e o Catálogo ML$/)
  // Sem catálogo: só o par.
  accounts.value = [fpC, fpP, kfa]
  assert.equal(h.linhaDaJanelaExcluir(fpC), 'ML forpaper: saem o Clássico e o Premium')
  // Conta solta com catálogo.
  accounts.value = [nexus, { ...fpCat2, conta_base_id: 'nexus' }]
  assert.equal(h.linhaDaJanelaExcluir(nexus), 'ML Premium nexus: sai também o Catálogo ML')
  // A função de excluir uma por uma (com o confirm) não existe mais.
  assert.ok(!source.statements.some((s) => ts.isFunctionDeclaration(s) && s.name?.text === 'deleteAccount'))
  accounts.value = [kfa]

  // Conta ML nova: sem comissão no corpo (o servidor usa a da categoria) e a
  // lista é relida para trazer o Premium.
  const newAcc = { name: 'nova', platform: 'mercadolivre', kit_number: 2, commission: '13' }
  const showAddAcc = ref(true)
  const addingAcc = ref(false)
  let recarregou = 0
  const loadAccounts = async () => { recarregou++; accounts.value = [...accounts.value, { id: 'novaC' }, { id: 'novaP' }] }
  const k = new Function('newAcc', 'department', 'isAdmin', 'api', 'accounts', 'loadAccounts', 'showAddAcc', 'addingAcc',
    'accountsErr', 'passaFiltroEquipe', 'contasEquipesDesmarcadas', 'contasPlataformasDesmarcadas', 'chavesEquipe',
    'alternarNaLista', 'parseDec', js([funcao('submitNewAcc'), 'return submitNewAcc'].join('\n')),
  )(newAcc, ref('mala'), isAdmin, api, accounts, loadAccounts, showAddAcc, addingAcc, accountsErr, () => true,
    ref([]), ref([]), () => [], (l) => l, (v) => Number(String(v).replace(',', '.')))
  respostas = [{ id: 'novaC', platform: 'mercadolivre' }]
  await k()
  assert.deepEqual(pedidos.pop(), ['/api/pricing/accounts', 'POST', { name: 'nova', platform: 'mercadolivre', department: 'mala', kit_number: 2 }])
  assert.equal(recarregou, 1)
  assert.deepEqual(accounts.value.map((a) => a.id), ['kfa', 'novaC', 'novaP'], 'não duplica a resposta')
  // Outras plataformas: como antes (comissão digitada vai no corpo, sem reler).
  newAcc.platform = 'shopee'
  respostas = [{ id: 'sh', platform: 'shopee' }]
  await k()
  assert.deepEqual(pedidos.pop()[2], { name: 'nova', platform: 'shopee', department: 'mala', kit_number: 2, commission: '0.1300' })
  assert.equal(recarregou, 1)
  assert.equal(accounts.value.at(-1).id, 'sh')
  console.log('pricing contas ML par: excluir e criar ok')
}

// ---------- 5) Afiliado/Desconto/Custo total: estouro volta o valor (M-56);
// gravação boa repete na irmã do par
async function estouroNaTabela() {
  const accountsErr = ref(null)
  const erroCustoTotal = ref(null)
  let recarregou = 0
  const loadAccounts = async () => { recarregou++ }
  const p = new Function('accounts', 'api', 'flash', 'accountsErr', 'erroCustoTotal', 'loadAccounts', 'confirm', 'erroPlataforma', js([
    funcao('ehCatalogo'), funcao('ordemTipo'), funcao('lerPct'), funcao('parseDec'),
    computado('linhasPorPar'), funcao('parDe'), funcao('irmaDe'),
    constante('CAMPOS_SO_DA_LINHA'), funcao('espelharNaIrma'),
    computado('catalogoPorBase'), funcao('catalogoAtivo'),
    funcao('erroCustoTotalDe'), funcao('_patchAccount'),
    'return _patchAccount',
  ].join('\n')))(accounts, api, flash, accountsErr, erroCustoTotal, loadAccounts, () => true, ref(null))
  fpC.afiliado_pct = '4.00'
  fpP.afiliado_pct = '4.00'
  fpC.desconto_pct = null
  fpP.desconto_pct = null
  accounts.value = [fpC, fpP, kfa]
  // M-94: o servidor manda só a dupla que passou.
  const MSG = 'Afiliado 4% + Desconto 10% = 14%. Passa do Custo total (10%). Não gravado.'
  respostas = [Object.assign(new Error('x'), { status: 422, data: { detail: { code: 'custo_total_estourado', mensagem: MSG } } })]
  await p('fpC', 'desconto_pct', '10')
  assert.deepEqual(pedidos.pop(), ['/api/pricing/accounts/fpC', 'PATCH', { desconto_pct: 10 }])
  assert.equal(fpC.desconto_pct, null, 'volta ao anterior')
  assert.deepEqual(erroCustoTotal.value, { id: 'fpC', campo: 'desconto_pct', mensagem: MSG })
  assert.equal(recarregou, 0, 'sem reler a lista')
  assert.equal(accountsErr.value, null, 'sem a faixa de erro geral')

  respostas = [{ ...fpC, desconto_pct: '5.00', conta_catalogo_id: null }]
  await p('fpC', 'desconto_pct', '5')
  assert.equal(fpC.desconto_pct, '5.00')
  assert.equal(fpP.desconto_pct, '5.00', 'a irmã acompanha')
  assert.equal(erroCustoTotal.value, null, 'gravou: o aviso sai')
  pedidos.length = 0

  // Conta do par não troca de plataforma por aqui.
  await p('fpC', 'platform', 'shopee')
  assert.equal(pedidos.length, 0)
  console.log('pricing contas ML par: custo total ok')
}

// ---------- 6) janela de Slots da conta ML com par: abre com o Premium onde o
// Clássico está vazio, avisa se os dois diferem e só manda o que mudou
async function slots() {
  // M-93: a janela mostra os 5 de sempre, ou até 10 quando a aba da conta tem mais categorias.
  const TYPE_HEADERS = ref({
    mala: ['Acessórios', '12"', '18" e 20"', '24" acima'],
    eletro: ['Acessórios', 'airfryer', 'barbecue', 'slush', '5', 'cafeteira', 'cooktop', 'cookware', 'purificador',
      'smart cooking'],
  })
  const p = new Function('accounts', 'api', 'ref', 'TYPE_HEADERS', js([
    constante('MAX_CATEGORIAS_VENDA'), funcao('ehCatalogo'), funcao('ordemTipo'),
    computado('linhasPorPar'), funcao('parDe'), funcao('irmaDe'),
    constante('CAMPOS_SO_DA_LINHA'), funcao('espelharNaIrma'),
    constante('slotPopoverAccountId'), constante('slotPopoverValues'), constante('slotPopoverAbertos'),
    constante('slotPopoverDiferentes'), constante('slotPopoverSaving'), constante('slotPopoverError'),
    funcao('nSlotsDaConta'), funcao('openSlotPopover'), funcao('closeSlotPopover'), funcao('saveSlotPopover'),
    `return { MAX_CATEGORIAS_VENDA, slotPopoverAccountId, slotPopoverValues, slotPopoverDiferentes, slotPopoverError,
      nSlotsDaConta, openSlotPopover, closeSlotPopover, saveSlotPopover }`,
  ].join('\n')))(accounts, api, ref, TYPE_HEADERS)
  assert.equal(p.MAX_CATEGORIAS_VENDA, 10, 'M-93: até 10 categorias de venda')
  const sl = (v) => Object.fromEntries([1, 2, 3, 4, 5].map((n, i) => [[`slot${n}_segment_id`, v[i]], [`slot${n}_segment_name`, v[i] && `nome-${v[i]}`]]).flat())
  // atlas: Clássico sem slots, Premium preenchido (como em produção);
  // slot5 diferente nos dois.
  const atC = conta('atC', { name: 'atlas', listing_type: 'ml classico', par_id: 'P9', ...sl([null, null, null, null, 'x5']) })
  const atP = conta('atP', { name: 'atlas', listing_type: 'ml premium', par_id: 'P9', ...sl(['s1', 's2', null, 's4', 'y5']) })
  const solta = conta('solta', { platform: 'amazon', ...sl(['a1', null, null, null, null]) })
  accounts.value = [atP, atC, solta]
  p.openSlotPopover(atC)
  assert.equal(p.slotPopoverAccountId.value, 'atC')
  assert.deepEqual(p.slotPopoverValues.value, ['s1', 's2', null, 's4', 'x5'], 'vazio no Clássico: abre com o do Premium')
  assert.deepEqual(p.slotPopoverDiferentes.value, [false, false, false, false, true], 'aviso só no campo com os dois diferentes')
  // Salvar sem mexer: nada vai (antes mandava os 5 e apagava os do Premium).
  await p.saveSlotPopover('atC')
  assert.equal(pedidos.length, 0)
  assert.equal(p.slotPopoverAccountId.value, null)
  // Muda só o slot3: só ele vai; a irmã local acompanha (id e nome).
  p.openSlotPopover(atC)
  p.slotPopoverValues.value[2] = 's3'
  respostas = [{ ...atC, slot3_segment_id: 's3', slot3_segment_name: 'nome-s3' }]
  await p.saveSlotPopover('atC')
  assert.deepEqual(pedidos.pop(), ['/api/pricing/accounts/atC', 'PATCH', { slot3_segment_id: 's3' }])
  const atC2 = accounts.value.find((a) => a.id === 'atC')
  assert.equal(atC2.slot3_segment_id, 's3')
  assert.equal(atP.slot3_segment_id, 's3', 'Premium local acompanha')
  assert.equal(atP.slot3_segment_name, 'nome-s3')
  assert.equal(atP.slot1_segment_id, 's1', 'o que não mudou fica')
  assert.equal(atP.slot5_segment_id, 'y5')
  assert.equal(atP.commission, null)
  // Limpar um campo também é mudança (vai null).
  p.openSlotPopover(atC2)
  p.slotPopoverValues.value[0] = null
  respostas = [{ ...atC2, slot1_segment_id: null, slot1_segment_name: null }]
  await p.saveSlotPopover('atC')
  assert.deepEqual(pedidos.pop()[2], { slot1_segment_id: null })
  assert.equal(atP.slot1_segment_id, null)
  // Conta sem par: como sempre (os 5, mesmo sem mudar nada), sem aviso.
  p.openSlotPopover(solta)
  assert.deepEqual(p.slotPopoverDiferentes.value, [false, false, false, false, false])
  respostas = [{ ...solta }]
  await p.saveSlotPopover('solta')
  assert.deepEqual(pedidos.pop()[2], { slot1_segment_id: 'a1', slot2_segment_id: null, slot3_segment_id: null, slot4_segment_id: null, slot5_segment_id: null })
  // Recusa: a janela fica aberta com o código.
  p.openSlotPopover(atC2)
  p.slotPopoverValues.value[1] = 'zz'
  respostas = [Object.assign(new Error('x'), { status: 400, data: { detail: { code: 'slot_invalido' } } })]
  await p.saveSlotPopover('atC')
  assert.equal(p.slotPopoverError.value, 'slot_invalido')
  assert.equal(p.slotPopoverAccountId.value, 'atC')
  pedidos.length = 0
  p.closeSlotPopover()
  // M-93: Eletro com 10 categorias → 10 slots; a conta sem par manda os 10 (os novos vazios).
  const sl10 = (v) => Object.fromEntries(v.flatMap((id, i) => [[`slot${i + 1}_segment_id`, id], [`slot${i + 1}_segment_name`, id && `nome-${id}`]]))
  const el = conta('el', { platform: 'amazon', department: 'eletro', ...sl10(['e1', 'e2', 'e3', 'e4', 'e5']) })
  accounts.value = [el]
  assert.equal(p.nSlotsDaConta(el), 10)
  p.openSlotPopover(el)
  assert.deepEqual(p.slotPopoverValues.value, ['e1', 'e2', 'e3', 'e4', 'e5', null, null, null, null, null])
  assert.deepEqual(p.slotPopoverDiferentes.value, Array(10).fill(false))
  p.slotPopoverValues.value[7] = 'e8'
  respostas = [{ ...el, slot8_segment_id: 'e8', slot8_segment_name: 'nome-e8' }]
  await p.saveSlotPopover('el')
  assert.deepEqual(pedidos.pop()[2], {
    slot1_segment_id: 'e1', slot2_segment_id: 'e2', slot3_segment_id: 'e3', slot4_segment_id: 'e4', slot5_segment_id: 'e5',
    slot6_segment_id: null, slot7_segment_id: null, slot8_segment_id: 'e8', slot9_segment_id: null, slot10_segment_id: null,
  })
  // Mala (4 ativas) continua com os 5 de sempre; slot gravado depois do 5º também aparece.
  assert.equal(p.nSlotsDaConta(conta('m', {})), 5)
  assert.equal(p.nSlotsDaConta(conta('m7', { slot7_segment_id: 'x' })), 7)
  assert.equal(p.nSlotsDaConta(conta('m12', { department: 'eletro', slot12_segment_id: 'x' })), 10, 'nunca passa de 10')
  // Par do ML no Eletro: Clássico com 5 e Premium com o 9º preenchido → 10 campos, só o que mudou vai.
  const eC = conta('eC', { department: 'eletro', listing_type: 'ml classico', par_id: 'P10', ...sl10(['e1', null, null, null, null]) })
  const eP = conta('eP', { department: 'eletro', listing_type: 'ml premium', par_id: 'P10', ...sl10(['e1', null, null, null, null, null, null, null, 'e9']) })
  accounts.value = [eC, eP]
  p.openSlotPopover(eC)
  assert.equal(p.slotPopoverValues.value.length, 10)
  assert.equal(p.slotPopoverValues.value[8], 'e9', 'vazio no Clássico: abre com o do Premium')
  await p.saveSlotPopover('eC')
  assert.equal(pedidos.length, 0, 'nada mudou: nada vai')
  p.openSlotPopover(eC)
  p.slotPopoverValues.value[9] = 'e10'
  respostas = [{ ...eC, slot10_segment_id: 'e10', slot10_segment_name: 'nome-e10' }]
  await p.saveSlotPopover('eC')
  assert.deepEqual(pedidos.pop()[2], { slot10_segment_id: 'e10' })
  assert.equal(eP.slot10_segment_id, 'e10', 'Premium local acompanha')
  assert.equal(eP.slot9_segment_id, 'e9')
  pedidos.length = 0
  console.log('pricing contas ML par: slots ok')
}

// ---------- 7) troca de plataforma: "ML" só para quem já é do ML; o 400 do
// servidor (tipo_obrigatorio) aparece no campo
async function plataforma() {
  // M-768 (11/12/2026): a lista vem do cadastro de Plataforma (sem o Site), em A–Z pelo nome.
  const { plataformasDaVendas } = require('./plataformas-vendas-duble.cjs').vendas()
  const computed = (fn) => ({ get value() { return fn() } })
  const PLATS = new Function('computed', 'plataformasDaVendas',
    js([constante('PLATFORMS'), funcao('plataformasDaTroca'), 'return plataformasDaTroca'].join('\n')))(computed, plataformasDaVendas)
  assert.deepEqual(PLATS(conta('mlSolta0', { listing_type: 'ml premium' })).map((x) => x.label),
    ['AliExpress', 'Amazon', 'Carrefour', 'Magalu', 'ML', 'Netshoes', 'Shein', 'Shopee', 'Temu', 'TikTok'], 'A–Z, sem o Site')
  const amz = conta('amz', { platform: 'amazon' })
  const mlSolta = conta('mlSolta', { listing_type: 'ml premium' })
  assert.ok(!PLATS(amz).some((x) => x.value === 'mercadolivre'), 'conta Amazon: sem ML na lista')
  assert.ok(PLATS(amz).some((x) => x.value === 'amazon'))
  assert.ok(PLATS(mlSolta).some((x) => x.value === 'mercadolivre'), 'conta ML: o valor atual continua')

  const accountsErr = ref(null)
  const erroPlataforma = ref(null)
  let recarregou = 0
  const p = new Function('accounts', 'api', 'flash', 'accountsErr', 'erroCustoTotal', 'loadAccounts', 'confirm', 'erroPlataforma', js([
    funcao('ehCatalogo'), funcao('ordemTipo'), funcao('lerPct'), funcao('parseDec'),
    computado('linhasPorPar'), funcao('parDe'), funcao('irmaDe'),
    constante('CAMPOS_SO_DA_LINHA'), funcao('espelharNaIrma'),
    computado('catalogoPorBase'), funcao('catalogoAtivo'),
    funcao('erroCustoTotalDe'), funcao('_patchAccount'),
    'return _patchAccount',
  ].join('\n')))(accounts, api, flash, accountsErr, ref(null), async () => { recarregou++ }, () => true, erroPlataforma)
  accounts.value = [amz]
  const MSG = 'Conta do ML nasce pelo + Adicionar Conta, com Clássico e Premium.'
  respostas = [Object.assign(new Error('x'), { status: 400, data: { detail: { code: 'tipo_obrigatorio', message: MSG } } })]
  await p('amz', 'platform', 'mercadolivre')
  assert.deepEqual(pedidos.pop(), ['/api/pricing/accounts/amz', 'PATCH', { platform: 'mercadolivre' }])
  assert.equal(amz.platform, 'amazon', 'volta ao anterior')
  assert.deepEqual(erroPlataforma.value, { id: 'amz', mensagem: MSG })
  assert.equal(accountsErr.value, null, 'no campo, não na faixa geral')
  assert.equal(recarregou, 0)
  // Troca aceita: o erro sai.
  respostas = [{ ...amz, platform: 'shopee', conta_catalogo_id: null }]
  await p('amz', 'platform', 'shopee')
  assert.equal(amz.platform, 'shopee')
  assert.equal(erroPlataforma.value, null)
  pedidos.length = 0
  console.log('pricing contas ML par: plataforma ok')
}

// ---------- 8) template
function template() {
  const tpl = descriptor.template.content
  const contas = tpl.slice(tpl.indexOf("tab === 'contas'"), tpl.indexOf("tab === 'tabela'")) // M-529: a seção da sub-aba Produtos (que vinha depois) saiu; a de Vendas é a seguinte
  const cab = contas.slice(0, contas.indexOf('</thead>'))
  const ths = [...cab.matchAll(/<th[\s\S]*?>([^<]*)<\/th>/g)].map((m) => m[1].trim()).filter(Boolean)
  assert.deepEqual(ths.slice(0, 5), ['Plataforma', 'Conta', 'Catálogo ML', 'Salvado', 'Equipe'], 'M-52/M-53 (M-586: Salvado): ordem das colunas')
  assert.ok(!ths.includes('Tipo ML') && !ths.includes('Nome'))
  const linha = contas.slice(contas.indexOf('<!-- data rows grouped by platform'))
  const ordem = ['data-coluna-plataforma', '<!-- conta (o nome', 'data-coluna-catalogo', 'data-coluna-salvado', 'data-coluna-equipe']
    .map((t) => linha.indexOf(t))
  assert.ok(ordem.every((i, k) => i > 0 && (k === 0 || i > ordem[k - 1])), `células na ordem do cabeçalho: ${ordem}`)
  // M-572: a caixinha de seleção vem antes; a Plataforma encosta nela (32px).
  assert.match(linha, /<td\s+class="px-2 py-1\.5 text-xs text-left whitespace-nowrap sticky left-\[32px\] [^"]*"[\s\S]*?data-coluna-plataforma/)
  assert.match(linha, /data-tipo-conta-solta>\{\{ tipoDaContaSolta\(acc\) \}\}/)
  assert.ok(!contas.includes('definirTipoMl') && !contas.includes('rotuloTipoMl'))
  // T5: a troca de plataforma usa a lista sem ML; o erro do servidor no campo.
  const celPlat = linha.slice(linha.indexOf('<td\n                class="px-2 py-1.5 text-xs text-left whitespace-nowrap sticky left-[32px]'), linha.indexOf('<!-- conta (o nome'))
  assert.ok(celPlat.length > 200, 'célula da Plataforma')
  assert.ok(celPlat.includes('<option v-for="p in plataformasDaTroca(acc)" :key="p.value" :value="p.value">{{ p.label }}</option>'))
  assert.match(celPlat, /v-if="erroPlataforma\?\.id === acc\.id"[\s\S]*?role="alert"[\s\S]*?data-erro-plataforma\s*>\{\{ erroPlataforma\?\.mensagem \}\}<\/p>/)
  assert.ok(celPlat.includes("'ring-1 ring-destructive ring-inset': erroPlataforma?.id === acc.id"))
  // T1: aviso do campo de slot com Clássico e Premium diferentes.
  const slotsTpl = linha.slice(linha.indexOf('v-if="slotPopoverAccountId === acc.id"'), linha.indexOf('saveSlotPopover(acc.id)'))
  assert.match(slotsTpl, /v-if="slotPopoverDiferentes\[i - 1\]"[\s\S]*?>Clássico e Premium estão diferentes neste campo; se você mudar, o novo valor vale para os dois\.<\/p>/)
  // Linha de adicionar: Plataforma, Conta; ML mostra a comissão da categoria.
  const add = contas.slice(contas.indexOf('<!-- add row'), contas.indexOf('<!-- data rows grouped'))
  assert.ok(add.indexOf('v-model="newAcc.platform"') < add.indexOf('id="new-acc-name"'))
  assert.match(add, /v-if="newAcc\.platform === 'mercadolivre'"[\s\S]*?\{\{ comissaoPadraoMl\(department\) \}\}<\/td>\s*<td v-else[\s\S]*?v-model="newAcc\.commission"/)
  // Comissão do par: "14% · 19%" e a janela "ML forpaper" com Clássico e Premium.
  const com = linha.slice(linha.indexOf('<td\n                v-else-if="col.chave === \'comissao\' && parDe(acc)"'), linha.indexOf('<!-- as outras (e conta ML sem par)'))
  assert.ok(com.length > 100, 'célula da comissão do par')
  for (const t of [
    '{{ textoComissaoPar(parDe(acc)!) }}',
    ':open="comissaoMlId === acc.id"',
    '<div class="px-1 pb-2 text-xs font-bold">{{ tituloConta(acc) }}</div>',
    'v-model="comissaoMlValores[t.chave]"',
    'class="h-6 w-14 rounded border bg-background px-1 text-right text-xs"',
    '@click="fecharComissaoMl()"',
    '@click="salvarComissaoMl()"',
  ]) assert.ok(com.includes(t), `comissão do par tem ${t}`)
  assert.match(setup, /const TIPOS_COMISSAO_ML = \[\s*\{ chave: 'classico', rotulo: 'Clássico' \},\s*\{ chave: 'premium', rotulo: 'Premium' \},/)
  // Catálogo ML (M-585): a caixinha igual à da seleção, no centro; "Margens" (ADM) ao passar o
  // mouse; a confirmação de desligar e a janela das margens fora da tabela.
  const cat = linha.slice(linha.indexOf('data-coluna-catalogo'), linha.indexOf('data-coluna-equipe'))
  for (const t of [
    'type="checkbox"',
    'class="size-4 align-middle accent-primary"',
    ":class=\"caixaCatalogoTravada(acc) ? 'cursor-not-allowed' : 'cursor-pointer'\"",
    ':checked="catalogoMarcadoNaTela(acc)"',
    ':disabled="caixaCatalogoTravada(acc)"',
    ':title="dicaCaixaCatalogo(acc)"',
    '@change="alternarCaixaCatalogo(acc, $event)"',
    'v-if="podeAbrirMargensCatalogo(acc)"',
    'group-hover/catalogo:opacity-100',
    'text-[11px] font-medium text-foreground',
    '@click.stop="abrirMargensCatalogo(acc)"',
    '>Margens</button>',
  ]) assert.ok(cat.includes(t), `catálogo tem ${t}`)
  assert.match(linha, /class="relative px-1 py-1 text-center text-xs group\/catalogo"[\s\S]{0,200}data-coluna-catalogo/)
  assert.match(cat, /class="absolute right-1 top-1\/2 -translate-y-1\/2/)
  assert.ok(!/'Ativo' : 'Inativo'|PopoverRoot|Catálogo ativo|confirm\(/.test(cat), 'sem o botão e a janela de antes')
  const des = tpl.slice(tpl.indexOf('data-janela-desligar-catalogo'), tpl.indexOf('data-janela-margens-catalogo'))
  for (const t of [
    'aria-label="Fechar"',
    'class="pr-6 text-[16px] font-semibold leading-snug text-foreground"',
    'Desligar o Catálogo ML da conta {{ contaCatalogoDesligar.name }} ({{ rotuloDeptDaConta(contaCatalogoDesligar) }})?',
    'class="mt-2 text-[12px] leading-relaxed text-foreground"',
    'As colunas da {{ contaCatalogoDesligar.name }} (Clássico e Premium) saem do grupo ML Catálogo da tela Vendas, e somem os cartões delas. Serão apagados os preços fixados à mão nessas colunas e as margens próprias do catálogo (hoje: {{ margensPropriasHojeTexto(contaCatalogoDesligar) }}). Ligar de novo começa sem eles. A coluna Kit da conta volta a mandar preço também para o anúncio de catálogo.',
    'h-7 rounded-[8px]',
    '>Cancelar</button>',
    'bg-primary',
    '@click="confirmarDesligarCatalogo"',
    '>Desligar</button>',
  ]) assert.ok(des.includes(t), `confirmação tem ${t}`)
  const mar = tpl.slice(tpl.indexOf('data-janela-margens-catalogo'))
  for (const t of [
    'aria-label="Fechar"',
    'Margens do catálogo · {{ contaMargensCatalogo.name }}',
    'v-model="catalogoJanelaUsarDaConta"',
    'Usar as margens da conta',
    'v-for="(nome, i) in tiposAba"',
    ':value="margemDaContaTexto(contaMargensCatalogo, i + 1)"',
    'v-model="catalogoJanelaValores[i]"',
    '>Cancelar</button>',
    '@click="salvarMargensCatalogo()"',
  ]) assert.ok(mar.includes(t), `janela das margens tem ${t}`)
  assert.ok(!mar.slice(0, mar.indexOf('</Teleport>')).includes('Catálogo ativo'), 'sem a caixa "Catálogo ativo" dentro')
}
