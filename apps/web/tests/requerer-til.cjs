// M-761 (11/12/2026): quando um `~/…` chega ao `require` do Node (o teste não tem peça própria
// para ele), carrega o arquivo de verdade: `~/composables/x` e `~/lib/x` (.ts) e `~/components/X.vue`
// (só o <script> comum, onde ficam os exports), transpilados; os imports de dentro deles passam pelo
// mesmo caminho. Nasceu com o cadastro de Plataforma (M-756): o AtendimentoPlataforma.vue passou a
// importar `~/composables/usePlataformas`, e muitos testes antigos montam as peças com o `require`
// do Node. Sem o cadastro carregado vale a reserva (as 11 de antes), como na tela.
// Uso: `require('./requerer-til.cjs')` no começo do teste. Peças que o teste já dá continuam dele.
const Module = require('node:module')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const raiz = path.resolve(__dirname, '..')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } }).outputText

if (!Module._resolveFilename.__til) {
  const original = Module._resolveFilename
  const resolver = function (pedido, pai, ...resto) {
    if (typeof pedido !== 'string' || !pedido.startsWith('~/')) return original.call(this, pedido, pai, ...resto)
    const rel = pedido.slice(2)
    const arq = path.join(raiz, /\.(vue|ts)$/.test(rel) ? rel : `${rel}.ts`)
    if (!require.cache[arq]) {
      const m = new Module(arq, pai)
      m.filename = arq
      m.paths = Module._nodeModulePaths(path.dirname(arq))
      require.cache[arq] = m
      const codigo = arq.endsWith('.vue')
        ? (parse(fs.readFileSync(arq, 'utf8'), { filename: arq }).descriptor.script?.content ?? '')
        : fs.readFileSync(arq, 'utf8')
      try {
        m._compile(transpile(codigo), arq)
      } catch (e) {
        delete require.cache[arq]
        throw e
      }
      m.loaded = true
    }
    return arq
  }
  resolver.__til = true
  Module._resolveFilename = resolver
}
