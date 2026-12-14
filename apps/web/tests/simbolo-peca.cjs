// Apoio dos testes da Prévia 152 (M-856/M-857/M-858, 13/12/2026): a peça "Símbolo/Logo com Trocar e Tirar"
// (components/SimboloTrocarTirar.vue) DE VERDADE, compilada para entrar no SSR das telas. Sozinho não testa nada.
// Uso:
//   const { pecaSimbolo } = require('./simbolo-peca.cjs')
//   app.component('SimboloTrocarTirar', pecaSimbolo({ api }))   // api: a mesma api falsa da página
//   const s = await montarSimbolo({ api, props })               // o setup (as funções) para chamar direto
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { ler, transpile } = require('./topo-cadastros.cjs')

const ARQ = 'components/SimboloTrocarTirar.vue'
const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const requerer = (n) => {
  if (n === 'vue') return Vue
  if (n === 'lucide-vue-next') return icones
  throw new Error(`import inesperado na peça: ${n}`)
}
const fonte = ler(ARQ)
const { descriptor } = parse(fonte, { filename: 'SimboloTrocarTirar.vue' })

// Com o desenho junto (para o SSR das telas).
function pecaSimbolo({ api }) {
  const mod = { exports: {} }
  const codigo = transpile(compileScript(descriptor, { id: 'simbolo', inlineTemplate: true }).content)
  new Function('require', 'module', 'exports', 'useApi', codigo)(requerer, mod, mod.exports, () => ({ api }))
  return mod.exports.default
}

// Sem o desenho: o setup devolve as funções e os refs (trocar, aoEscolher, tirar, salvando…).
const semDesenho = compileScript(descriptor, { id: 'simbolo' })
const desenho = compileTemplate({ source: descriptor.template.content, filename: 'SimboloTrocarTirar.vue', id: 'simbolo', compilerOptions: { bindingMetadata: semDesenho.bindings, comments: false } })
async function montarSimbolo({ api, props = {} }) {
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', 'useApi', transpile(semDesenho.content))(requerer, mod, mod.exports, () => ({ api }))
  const def = mod.exports.default
  // Os padrões das props, como o Vue aplica.
  const padroes = Object.fromEntries(Object.entries(def.props).map(([k, v]) => [k, typeof v?.default === 'function' && v.type !== Function ? v.default() : v?.default]))
  const reativas = Vue.reactive({ ...padroes, ...props })
  const emitidos = []
  const cru = def.setup(reativas, { expose() {}, emit: (nome, ...args) => emitidos.push([nome, ...args]), attrs: {}, slots: {} })
  return { s: Vue.proxyRefs(cru), cru, props: reativas, emitidos, def }
}

module.exports = { pecaSimbolo, montarSimbolo, fonte, desenho, ARQ }
