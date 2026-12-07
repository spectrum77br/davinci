// Run from apps/web: node tests/pricing-contas-salvado-m586.cjs
// M-586 (07/12/2026), Vendas › Contas: a caixinha "Salvado" por conta, logo
// depois do Catálogo ML. Grava na hora pelo PATCH da conta (no ML, pelo
// Clássico: o servidor grava o Premium junto), sem janela; trava durante a
// gravação; erro = volta ao estado anterior e avisa "Não foi possível gravar.
// Tente de novo."; depois relê as contas e a grade. Sem a permissão de editar
// Contas: travada. Executa as funções reais da página e confere o template.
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
const ref = (v) => ({ value: v })
const tick = () => new Promise((r) => setTimeout(r, 0))

const DICA = 'Condição Salvado: marcada = os produtos de Condição Salvado precisam ter anúncio nesta conta; sem anúncio, viram pendência (cartão vermelho), mesmo sem preço. Desmarcada = produto Salvado não precisa de anúncio aqui: não acende "sem anúncio" nem "sem integração"; se tiver anúncio, os outros avisos continuam. Produto Novo continua como hoje. Não mexe na margem salvado.'

;(async () => {
  // ---------- 1) script
  const fpC = { id: 'fpC', name: 'forpaper', platform: 'mercadolivre', canal: 'kit', par_id: 'p1', exige_anuncio_salvado: false }
  const fpP = { id: 'fpP', name: 'forpaper', platform: 'mercadolivre', canal: 'kit', par_id: 'p1', exige_anuncio_salvado: false }
  const inova = { id: 'inova', name: 'inova', platform: 'shopee', canal: 'kit', par_id: null, exige_anuncio_salvado: true }
  const accounts = ref([fpC, fpP, inova])
  const canEditContas = ref(true)
  const grid = ref({})
  const pedidos = []
  let falhar = false
  let releuContas = 0
  let releuGrade = 0
  let pendente = null
  const api = (url, opts) => {
    pedidos.push([url, opts?.method, JSON.stringify(opts?.body)])
    return new Promise((ok, erro) => { pendente = () => (falhar ? erro(Object.assign(new Error('x'), { status: 500 })) : ok({})) })
  }
  const loadAccounts = async () => { releuContas++ }
  const loadGrid = async () => { releuGrade++ }
  const flashes = []
  const flash = (id, campo) => flashes.push(`${id}:${campo}`)
  const toasts = []
  const toast = { success: (t) => toasts.push(t), error: (t) => toasts.push(`ERRO ${t}`) }
  const g = new Function('accounts', 'canEditContas', 'grid', 'api', 'loadAccounts', 'loadGrid', 'flash', 'toast', 'ref', js([
    funcao('ehCatalogo'), constante('DICA_SALVADO'), constante('salvadoGravando'),
    funcao('salvadoMarcadoNaTela'), funcao('caixaSalvadoTravada'), funcao('dicaCaixaSalvado'),
    funcao('alternarCaixaSalvado'), funcao('gravarSalvado'),
    'return { salvadoGravando, salvadoMarcadoNaTela, caixaSalvadoTravada, dicaCaixaSalvado, alternarCaixaSalvado, gravarSalvado }',
  ].join('\n')))(accounts, canEditContas, grid, api, loadAccounts, loadGrid, flash, toast, ref)
  const clique = (acc, marcada) => {
    const el = { checked: marcada }
    g.alternarCaixaSalvado(acc, { target: el })
    return el
  }

  // Estado e dica.
  assert.equal(g.salvadoMarcadoNaTela(fpC), false)
  assert.equal(g.salvadoMarcadoNaTela(inova), true)
  assert.equal(g.caixaSalvadoTravada(fpC), false)
  assert.equal(g.dicaCaixaSalvado(fpC), DICA, 'a dica do pedido, palavra por palavra')
  assert.equal(g.caixaSalvadoTravada({ ...fpC, canal: 'catalogo' }), true, 'a coluna de catálogo não tem caixinha própria')

  // Marcar: PATCH na hora, só o campo; trava durante a gravação e mostra o novo valor.
  let el = clique(fpC, true)
  assert.equal(el.checked, false, 'o DOM volta ao estado da tela (quem muda é o dado)')
  assert.deepEqual(pedidos, [['/api/pricing/accounts/fpC', 'PATCH', '{"exige_anuncio_salvado":true}']])
  assert.equal(g.salvadoMarcadoNaTela(fpC), true, 'durante a gravação, o que está sendo gravado')
  assert.equal(g.caixaSalvadoTravada(fpC), true, 'trava durante a gravação')
  assert.equal(g.caixaSalvadoTravada(inova), true, 'todas travam durante a gravação')
  clique(inova, false)
  assert.equal(pedidos.length, 1, 'outro clique no meio não grava')
  pendente()
  await tick(); await tick()
  assert.deepEqual([fpC.exige_anuncio_salvado, fpP.exige_anuncio_salvado], [true, true], 'no ML, o par junto na tela')
  assert.deepEqual([releuContas, releuGrade], [1, 1], 'relê as contas e a grade')
  assert.deepEqual(flashes, ['fpC:exige_anuncio_salvado'])
  assert.equal(g.salvadoGravando.value, null)
  assert.equal(g.caixaSalvadoTravada(fpC), false)
  assert.deepEqual(toasts, [], 'sem janela nem aviso no acerto')

  // Desmarcar com erro: volta ao estado anterior e avisa; nada mais relê.
  falhar = true
  clique(inova, false)
  assert.deepEqual(pedidos[1], ['/api/pricing/accounts/inova', 'PATCH', '{"exige_anuncio_salvado":false}'])
  assert.equal(g.salvadoMarcadoNaTela(inova), false)
  pendente()
  await tick(); await tick()
  assert.equal(inova.exige_anuncio_salvado, true)
  assert.equal(g.salvadoMarcadoNaTela(inova), true, 'erro: volta ao estado anterior')
  assert.deepEqual(toasts, ['ERRO Não foi possível gravar. Tente de novo.'])
  assert.deepEqual([releuContas, releuGrade], [1, 1])
  assert.equal(g.caixaSalvadoTravada(inova), false)
  falhar = false

  // Clique que não muda nada (marcada → marcada): não grava.
  clique(inova, true)
  assert.equal(pedidos.length, 2)

  // Sem editar Contas: travada, com a dica dizendo; o clique não grava.
  canEditContas.value = false
  assert.equal(g.caixaSalvadoTravada(fpC), true)
  assert.equal(g.dicaCaixaSalvado(fpC), `${DICA} (sem permissão para mudar)`)
  el = clique(fpC, false)
  assert.equal(el.checked, true)
  assert.equal(pedidos.length, 2)
  canEditContas.value = true

  // Fora da aba Vendas (grade não carregada): só relê as contas.
  grid.value = null
  clique(fpC, false)
  pendente()
  await tick(); await tick()
  assert.deepEqual([releuContas, releuGrade], [2, 1])
  console.log('pricing contas salvado M-586: script ok')

  // ---------- 2) template
  const tpl = descriptor.template.content
  const contas = tpl.slice(tpl.indexOf("tab === 'contas'"), tpl.indexOf("tab === 'tabela'"))
  const cab = contas.slice(0, contas.indexOf('</thead>'))
  const th = /<th\s+v-else-if="col\.chave === 'salvado'"([\s\S]*?)>Salvado<\/th>/.exec(cab)
  assert.ok(th, 'o cabeçalho Salvado')
  // A mesma classe e largura do Catálogo ML.
  const thCat = /<th\s+v-if="col\.chave === 'catalogo'"\s+class="([^"]+)"/.exec(cab)
  assert.match(th[1], new RegExp(`class="${thCat[1].replace(/[[\]]/g, '\\$&')}"`))
  assert.match(th[1], /w-24/)
  assert.match(th[1], new RegExp(`title="${DICA.replace(/"/g, '&quot;').replace(/[.()]/g, '\\$&')}"`))
  assert.ok(cab.indexOf(">Catálogo ML</th>") < cab.indexOf('>Salvado</th>') && cab.indexOf('>Salvado</th>') < cab.indexOf('>Equipe</th>'))
  const linha = contas.slice(contas.indexOf('<!-- data rows grouped by platform'))
  const td = /<td\s+v-else-if="col\.chave === 'salvado'"[\s\S]*?<\/td>/.exec(linha)?.[0]
  assert.ok(td, 'a célula Salvado')
  assert.match(td, /class="px-1 py-1 text-center text-xs"/, 'centralizada')
  assert.match(td, /<input\s+type="checkbox"\s+class="size-4 align-middle accent-primary"/, 'a caixinha igual à da seleção')
  assert.match(td, /caixaSalvadoTravada\(acc\) \? 'cursor-not-allowed' : 'cursor-pointer'/)
  assert.match(td, /:checked="salvadoMarcadoNaTela\(acc\)"/)
  assert.match(td, /:disabled="caixaSalvadoTravada\(acc\)"/)
  assert.match(td, /:title="dicaCaixaSalvado\(acc\)"/)
  assert.match(td, /@change="alternarCaixaSalvado\(acc, \$event\)"/)
  assert.ok(linha.indexOf('data-coluna-catalogo') < linha.indexOf('data-coluna-salvado'))
  console.log('pricing contas salvado M-586: template ok')
  console.log('pricing-contas-salvado-m586: ok')
})().catch((e) => { console.error(e); process.exit(1) })
