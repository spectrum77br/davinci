// Para os testes que montam componentes por SSR: resolve `~/composables/x`, `~/lib/x` (.ts) e
// `~/components/X.vue` (só o <script> comum, onde ficam os exports). O resto vai ao `requerer`
// do teste (vue, lucide…), que também recebe os imports de dentro desses arquivos.
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const raiz = path.resolve(__dirname, '..')
const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const cache = new Map()

module.exports = (requerer) => function nuxt(nome) {
  if (!nome.startsWith('~/')) return requerer(nome)
  if (!cache.has(nome)) {
    const rel = nome.slice(2)
    const arq = path.join(raiz, rel)
    const mod = { exports: {} }
    cache.set(nome, mod.exports)
    const codigo = rel.endsWith('.vue')
      ? (parse(fs.readFileSync(arq, 'utf8'), { filename: arq }).descriptor.script?.content ?? '')
      : fs.readFileSync(rel.endsWith('.ts') ? arq : `${arq}.ts`, 'utf8')
    new Function('require', 'module', 'exports', transpile(codigo))(nuxt, mod, mod.exports)
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
