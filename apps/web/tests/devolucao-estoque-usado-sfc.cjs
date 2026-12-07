// node tests/devolucao-estoque-usado-sfc.cjs
// Compila o modal real, renderiza com Vue SSR e usa API falsa. Não lança estoque.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

const modalFile = path.join(__dirname, '../components/DevolucaoEstoqueModal.vue')
const modal = parse(fs.readFileSync(modalFile, 'utf8'), { filename: modalFile })
assert.deepEqual(modal.errors, [])
const template = compileTemplate({ source: modal.descriptor.template.content, filename: modalFile, id: 'stock-usado-test' })
assert.deepEqual(template.errors, [])
const compiled = {}
new Function('exports', 'require', transpile(template.code))(compiled, require)

const script = modal.descriptor.scriptSetup.content.replace(/^import.*from\s+'[^']+'\s*$/gm, '')
const factory = new Function('ref', 'computed', 'watch', 'defineProps', 'defineEmits', 'useApi', transpile(script + `
return { loading, errorMsg, data, selectedExisting, criarNovo, q, searching, searchResults, searchErr,
  existing, canConfirm, saldo, runSearch, fetchVariants, pickExisting, pickNovo, confirm, emit,
  CAMPO, CAMPO_ERRO, perguntas, respostas, opcoes, origem, categoriasDoCentro, linhas, faltamAgora, motivo,
  digitarNcm, cancelar };
`))

async function mountModal(props) {
  const emitted = []
  const calls = []
  const state = factory(Vue.ref, Vue.computed, () => {}, () => props,
    () => (...args) => emitted.push(args),
    () => ({ api: async (url) => {
      calls.push(url)
      if (!url.startsWith('/api/devolutions/sku-suffixes?sku=')) throw new Error('unexpected API call')
      const novo = !url.endsWith('&condicao=Usado') // o servidor só oferece ao Usado o .us e o salvado
      return { base: 'b037.28', allowed_suffixes: ['ci', 'pi', 'ra', 'sa', 'sp', 'us', 'cd'],
        variants: [
          { suffix: '', sku: 'b037.28', name: 'Mala nova', exists: novo },
          { suffix: 'sp', sku: 'b037.28.sp', name: 'Mala nova', exists: novo },
          { suffix: 'us', sku: 'b037.28.us', name: 'Mala usada', exists: props.temUs !== false },
          { suffix: 'ra', sku: 'b037.28.ra', name: null, exists: false },
        ],
        novo: {
          sku: 'z2837',
          tag_envio: props.semTag ? null : '.cd',
          condicao: novo ? 'Novo' : 'Salvado',
        } }
    } }))
  await state.fetchVariants()
  const component = {
    // M-597: as props novas da janela, no valor de quem não as passa.
    setup: () => ({ custo: null, soNovo: false, enviando: false, recusa: null, ...props, ...state }),
    render: compiled.render,
  }
  const app = Vue.createSSRApp(component)
  app.component('Button', { setup: (_, { slots }) => () => Vue.h('button', slots.default?.()) })
  for (const name of ['Loader2', 'Search', 'X']) app.component(name, { render: () => Vue.h('i') })
  const html = await renderToString(app)
  assert.equal(calls.length, 1)
  return { html, state, emitted }
}

const pageFile = path.join(__dirname, '../pages/devolucoes-antigo.vue')
const page = parse(fs.readFileSync(pageFile, 'utf8'), { filename: pageFile })
assert.deepEqual(page.errors, [])
const ast = ts.createSourceFile('devolucoes.ts', page.descriptor.scriptSetup.content, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const resolveFunction = ast.statements.find((node) => ts.isFunctionDeclaration(node) && node.name?.text === 'resolveStockModals')
assert.ok(resolveFunction, 'testa a função real da página')
function resolver(condicaoManutencao = 'Usado') {
  const calls = []
  const fn = new Function('isStockTrigger', 'isMalaOrEletro', 'askManutencao', 'askTrocaSku', 'askEstoque',
    transpile(resolveFunction.getText(ast)) + '\nreturn resolveStockModals;')(
      () => true,
      (sku) => /^(b[0-9]|u)/i.test(sku),
      async () => ({ tipo: condicaoManutencao }),
      async () => ({ sku: 'b037.28', condicao: 'Usado' }),
      async (sku, condicao) => {
        calls.push({ sku, condicao })
        return { nova_tag: '-' }
      },
    )
  return { fn, calls }
}

async function main() {
  // Usado: só o .us que já existe e o código novo (texto, sem escolha de tag).
  const usado = await mountModal({ open: true, sku: 'b037.28', condicao: 'Usado' })
  assert.match(usado.html, /z2837<\/span> \(código previsto\)/)
  assert.match(usado.html, /Tag de envio: \.cd · Condição: Salvado/)
  assert.match(usado.html, /b037\.28\.us/)
  assert.doesNotMatch(usado.html, /b037\.28\.(?:ci|pi|ra|sa|sp|cd|mala|eletro)|zXXXX/)
  assert.equal(usado.state.canConfirm.value, false)
  usado.state.pickNovo()
  usado.state.confirm()
  // M-597: o "Criar novo" vai com as respostas da janela (nenhuma pergunta aqui).
  assert.deepEqual(usado.emitted.at(-1), ['confirm', { nova_tag: '-', campos: {} }])
  usado.state.pickExisting('b037.28.us')
  usado.state.confirm()
  assert.deepEqual(usado.emitted.at(-1), ['confirm', { destino_sku: 'b037.28.us' }])

  // .us que não existe não aparece: nada cria base.us.
  const semUs = await mountModal({ open: true, sku: 'b037.28', condicao: 'Usado', temUs: false })
  assert.doesNotMatch(semUs.html, /Estoques existentes|b037\.28\.us/)

  // Novo: os estoques que existem (o próprio código também) e o código novo.
  const novo = await mountModal({ open: true, sku: 'b037.28', condicao: 'Novo', semTag: true })
  assert.match(novo.html, /Estoques existentes/)
  assert.deepEqual(novo.state.existing.value.map((v) => v.sku), ['b037.28', 'b037.28.sp', 'b037.28.us'])
  assert.match(novo.html, /Tag de envio: escolha depois, no cadastro do produto · Condição: Novo/)

  for (const condition of ['Usado', 'Manutenção', 'Trocado']) {
    const r = resolver()
    const fields = await r.fn(condition, 'b037.28', true, true)
    assert.deepEqual(r.calls, [{ sku: 'b037.28', condicao: 'Usado' }], condition)
    assert.equal(fields.estoque_nova_tag, '-')
    assert.equal(fields.estoque_suffix, null)
  }
  // Mala Novo: na correção, a janela; na devolução, direto no próprio código.
  const correcao = resolver()
  await correcao.fn('Novo', 'b037.28', true, true)
  assert.equal(correcao.calls.length, 1)
  const devolucao = resolver()
  const direto = await devolucao.fn('Novo', 'b037.28', true, false)
  assert.equal(devolucao.calls.length, 0)
  assert.equal(direto.estoque_destino_sku, 'b037.28')
  console.log('OK: a janela mostra o código novo em texto e os estoques que já existem.')
}

main().catch((err) => { console.error(err); process.exitCode = 1 })
