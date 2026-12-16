// Run with node tests/faturador-upload-nf.cjs. To compare two implementations,
// optionally pass a copy of the previous page/component as the first argument.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript } = require('vue/compiler-sfc')

const web = path.resolve(__dirname, '..')
const currentFile = path.join(web, 'components/FaturadorUploadNf.vue')

function evaluate(source, globals = {}) {
  const result = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(result.diagnostics, [])
  const exports = {}
  const localRequire = (name) => name.startsWith('~/')
    ? evaluate(fs.readFileSync(path.join(web, name.slice(2) + '.ts'), 'utf8'))
    : require(name)
  new Function('exports', 'require', ...Object.keys(globals), result.outputText)(
    exports, localRequire, ...Object.values(globals),
  )
  return exports
}

async function mountUpload(filename, api) {
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: 'nf-upload' })
  let instance
  const component = evaluate(script.content, {
    definePageMeta: () => {},
    useAuthStore: () => ({ user: { role: 'admin' } }),
    useApi: () => { instance = Vue.getCurrentInstance(); return { api } },
  }).default
  // Exercise the component's actual handlers; SSR skips unrelated stock-page timers.
  component.render = () => null
  await renderToString(Vue.createSSRApp(component))
  return instance.setupState
}

const xml = (name, content) => new File([content], name, { type: 'application/xml' })
const uploads = [
  xml('um.xml', '<teste>Árvore</teste>'),
  xml('dois.xml', '<teste>Dois</teste>'),
  xml('tres.xml', '<teste>Três</teste>'),
  xml('um.xml', '<teste>Outro tamanho</teste>'),
]

async function readMultipart(body) {
  assert.ok(body instanceof FormData)
  const request = new Request('https://example.invalid/api/nf/upload', { method: 'POST', body })
  assert.match(request.headers.get('Content-Type'), /^multipart\/form-data; boundary=/)
  const entries = await request.formData()
  const fields = []
  for (const [key, value] of entries) {
    fields.push(typeof value === 'string' ? [key, value] :
      [key, value.name, value.type, Buffer.from(await value.arrayBuffer()).toString('hex')])
  }
  return fields
}

async function run(filename, denyTeam) {
  const calls = []
  const requests = []
  let listings = 0
  const state = await mountUpload(filename, async (url, options) => {
    calls.push([options?.method || 'GET', url])
    if (url === '/api/nf/stores') {
      assert.equal(options?.body, undefined)
      listings++
      return {
        stores: listings === 1 ? ['A', 'B', 'C', 'A'] : ['C'],
        equipe: { numeros: [101], nomes: ['Equipe 1'] },
      }
    }
    assert.equal(url, '/api/nf/upload')
    assert.equal(options.method, 'POST')
    requests.push(await readMultipart(options.body))
    if (requests.length === 2 && denyTeam) {
      throw { status: 403, data: { detail: { code: 'loja_de_outra_equipe', lojas: ['A'] } } }
    }
    if (requests.length === 2) return { success: false, error: 'XML invalido ou corrompido' }
    if (requests.length === 3) throw { status: 400, data: { detail: { code: 'not_xml' } } }
    return {
      success: true, order_id: 'pedido-teste', store_name: 'A', shipping_id: 'envio-teste',
      attempts_details: [{ store: 'A', success: true, error: null, shipping_id: 'envio-teste' }],
    }
  })

  await state.loadNfStores()
  assert.deepEqual([...state.nfSelectedStores], ['A', 'B', 'C'])
  assert.deepEqual(state.nfEquipeNomes, ['Equipe 1'])
  // M-942 (15/12/2026): o aviso diz os nomes como estão no cadastro, em A–Z, sem "Equipe " na frente.
  assert.equal(state.rotuloEquipe(['Equipe 1']), 'Equipe 1')
  assert.equal(state.rotuloEquipe(['Vendas Norte', 'Equipe 10', 'Equipe 2']), 'Equipe 2, Equipe 10, Vendas Norte')
  assert.equal(state.rotuloEquipe(['', 'Equipe 1', 'Equipe 1']), 'Equipe 1')
  await state.processNfFiles()
  const addFiles = (files) => {
    const target = { files, value: 'arquivo' }
    state.onNfFileChange({ target })
    assert.equal(target.value, '')
  }
  addFiles(uploads.slice(0, 1))
  addFiles([uploads[0], ...uploads.slice(1), xml('remover.xml', '<teste/>')])
  state.removeNfFile(4)
  assert.deepEqual(state.nfFiles.map((f) => [f.name, f.size]), uploads.map((f) => [f.name, f.size]))
  for (const name of ['A', 'B', 'C']) state.toggleNfStore(name)
  await state.processNfFiles()
  assert.deepEqual(calls, [['GET', '/api/nf/stores']])
  for (const name of ['C', 'A']) state.toggleNfStore(name)
  await state.processNfFiles()
  await Vue.nextTick()

  const expectedFiles = denyTeam ? uploads.slice(0, 2) : uploads
  const expectedBodies = await Promise.all(expectedFiles.map(async (file) => [
    ['file', file.name, file.type, Buffer.from(await file.arrayBuffer()).toString('hex')],
    ['selected_stores', 'C'], ['selected_stores', 'A'],
  ]))
  assert.deepEqual(requests, expectedBodies)
  const results = JSON.parse(JSON.stringify(state.nfResults))
  assert.deepEqual(results.map((row) => row.filename), uploads.map((f) => f.name))
  assert.deepEqual(results.map((row) => row.success), denyTeam ? [true, false, false, false] : [true, false, false, true])
  assert.deepEqual([state.nfProcessing, state.nfCurrentFile], [false, null])
  assert.equal(state.nfSuccessCount, denyTeam ? 1 : 2)
  assert.equal(state.nfFailCount, denyTeam ? 3 : 2)
  assert.equal(listings, denyTeam ? 2 : 1)
  assert.deepEqual([...state.nfSelectedStores], denyTeam ? ['C'] : ['C', 'A'])
  if (denyTeam) {
    assert.match(results[1].error, /outra equipe.*\(A\)/)
    assert.deepEqual(results.slice(1).map((row) => row.error), Array(3).fill(results[1].error))
  } else {
    assert.equal(results[1].error, 'XML invalido ou corrompido')
    assert.equal(results[2].error, 'not_xml')
  }
  state.clearNfAll()
  assert.deepEqual([state.nfFiles.length, state.nfResults.length, state.nfCurrentFile], [0, 0, null])
  return { calls, requests, results, stores: [...state.nfSelectedStores] }
}

async function main() {
  for (const denyTeam of [false, true]) {
    const current = await run(currentFile, denyTeam)
    if (process.argv[2]) assert.deepEqual(current, await run(path.resolve(process.argv[2]), denyTeam))
    console.log('PASS:', denyTeam ? 'cross-team rejection and account reload' : 'success, XML rejection, HTTP error and continuation',
      '(' + current.requests.length + ' multipart POSTs)')
  }
  if (process.argv[2]) console.log('PASS: identical request fields, file bytes, store order, responses and selection in both versions')
}
main().catch((error) => { console.error(error); process.exitCode = 1 })
