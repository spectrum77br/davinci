// Fluxo da tabela com a API em memória. Não lê nem grava uma conta real.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const web = path.resolve(__dirname, '..')

function compilar(codigo, globais = {}) {
  const { outputText, diagnostics } = ts.transpileModule(codigo, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(diagnostics, [])
  function importar(nome) {
    if (nome.endsWith('.css')) return {}
    if (nome.startsWith('~/')) return compilar(fs.readFileSync(path.join(web, nome.slice(2) + '.ts'), 'utf8'))
    return require(nome)
  }
  const exports = {}
  new Function('exports', 'require', ...Object.keys(globais), outputText)(exports, importar, ...Object.values(globais))
  return exports
}

async function testar() {
  const rota = '/api/financeiro/contas-a-receber'
  let cadastro = []
  const chamadas = []
  async function api(url, opcoes = {}) {
    const { method = 'GET', body } = opcoes
    chamadas.push([method, url, body])
    if (url === rota && method === 'GET') return structuredClone(cadastro)
    if (url === rota && method === 'POST') cadastro.push({ id: 'teste', ...body })
    else if (url === rota + '/teste' && method === 'PATCH') Object.assign(cadastro[0], body)
    else if (url === rota + '/excluir-varias' && method === 'POST') {
      cadastro = cadastro.filter(c => !body.ids.includes(c.id))
      return { excluidos: body.ids, recusados: [], notas: [] }
    } else assert.fail(method + ' ' + url)
  }
  const filename = path.join(web, 'components/ContasAReceberTabela.vue')
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: 'receber' })
  assert.deepEqual(compileTemplate({ id: 'receber', filename, source: descriptor.template.content,
    compilerOptions: { bindingMetadata: script.bindings } }).errors, [])
  let instancia
  const comp = compilar(script.content, {
    useFinanceiroContasApi() { instancia = Vue.getCurrentInstance(); return { api } },
    useIsAdmin: () => Vue.ref(true),
  }).default
  comp.render = () => null
  await renderToString(Vue.createSSRApp(comp))
  const tela = instancia.setupState
  await tela.carregar()
  assert.deepEqual(tela.contas, [])
  tela.abrir(null)
  Object.assign(tela.campos, { descricao: '  Parcela  ', vencimento: '2000-01-01', valor: 'Inválido' })
  await tela.salvar()
  assert.equal(chamadas.length, 1)
  assert.ok(tela.erroFormulario)
  tela.campos.valor = '1.000.000.000.000,00'
  await tela.salvar()
  assert.equal(chamadas.length, 1)
  assert.match(tela.erroFormulario, /máximo/)
  tela.campos.valor = '1.234,56'
  await tela.salvar()
  assert.deepEqual(chamadas[1], ['POST', rota, {
    descricao: 'Parcela', pagador: null, valor: '1234.56', vencimento: '2000-01-01', data_recebimento: null,
  }])
  assert.equal(tela.formulario, false)
  assert.equal(tela.situacao(tela.contas[0]), 'Vencida')
  assert.equal(tela.situacao({ ...tela.contas[0], vencimento: '2099-12-31' }), 'Em aberto')
  tela.abrir(tela.contas[0])
  tela.campos.data_recebimento = '2099-01-01'
  await tela.salvar()
  assert.equal(chamadas.length, 3)
  assert.match(tela.erroFormulario, /não pode ser posterior/)
  tela.campos.data_recebimento = '2000-01-03'
  await tela.salvar()
  assert.deepEqual(chamadas[3], ['PATCH', rota + '/teste', { data_recebimento: '2000-01-03' }])
  assert.equal(tela.situacao(tela.contas[0]), 'Recebida')
  tela.abrir(tela.contas[0])
  tela.campos.data_recebimento = ''
  await tela.salvar()
  assert.deepEqual(chamadas[5], ['PATCH', rota + '/teste', { data_recebimento: null }])
  assert.equal(tela.situacao(tela.contas[0]), 'Vencida')
  const { selecao } = tela
  selecao.alternar(tela.contas[0])
  await selecao.abrir(selecao.excluir)
  selecao.fechar()
  assert.equal(chamadas.length, 7)
  await selecao.abrir(selecao.excluir)
  await selecao.confirmar()
  assert.equal(chamadas[7][1], rota + '/excluir-varias')
  assert.deepEqual(chamadas[7][2].ids, ['teste'])
  assert.deepEqual(tela.contas, [])
  console.log('OK: cadastro vazio, valor em reais, recebimento, reabertura e exclusão confirmada.')
}
testar().catch(e => { console.error(e); process.exitCode = 1 })
