// Apoio dos testes das telas de Cadastros (M-414/M-415, 03/12/2026): o topo DE VERDADE
// (CadastrosTopo, RouteTabs, CadastrosSubAbas e, desde a M-755, CadastrosContasAbas) para montar a página por SSR. Sozinho não testa nada.
// Uso: const { registrarTopo } = require('./topo-cadastros.cjs'); registrarTopo(app, { user, rota })
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const nav = {}
new Function('exports', 'require', transpile(ler('lib/navGroups.ts')))(nav, require)

function registrarTopo(app, { user, rota }) {
  // Os globais do Nuxt que o RouteTabs usa.
  const globais = { useAuthStore: () => ({ user }), useRoute: () => ({ path: rota }), useState: () => Vue.ref(0) }
  const requerer = (n) => {
    if (n === 'vue') return Vue
    if (n === '~/lib/navGroups') return nav
    throw new Error(`import inesperado no topo: ${n}`)
  }
  // M-755 (11/12/2026): + CadastrosContasAbas, a fileira da aba Contas (Contas | Celular | E-mail |
  // Plataforma | Servidor).
  for (const nome of ['CadastrosTopo', 'RouteTabs', 'CadastrosSubAbas', 'CadastrosContasAbas']) {
    const { descriptor } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports, ...Object.values(globais))
    app.component(nome, mod.exports.default)
  }
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
}

// M-472: a ordem das colunas do Layout ▾ (composables/useOrdemColunas.ts), a peça comum DE VERDADE,
// uma por página. Sem `onMounted`, fica na ordem de fábrica (a guardada só é lida ao montar).
const libOrdem = {}
new Function('exports', transpile(ler('lib/ordemColunas.ts')))(libOrdem)
const fonteDaOrdem = transpile(ler('composables/useOrdemColunas.ts'))
function pecaDaOrdem({ onMounted = () => {}, localStorage } = {}) {
  const peca = {}
  const requerer = (n) => ({ vue: { ...Vue, onMounted, onBeforeUnmount: () => {} }, '~/lib/ordemColunas': libOrdem, '~/assets/css/ordemColunas.css': {} })[n]
  new Function('exports', 'require', 'localStorage', fonteDaOrdem)(peca, requerer, localStorage)
  return peca
}
// M-757 (12/12/2026): o cadastro de Plataforma (composables/usePlataformas.ts) DE VERDADE, um por processo (o
// estado é do app inteiro, como no navegador). Sem navegador ele não lê /api/plataformas: valem as 11 de reserva.
// `plataformasDeVerdade().aplicarPlataformas(lista)` troca a lista (como a leitura do cadastro faz).
let pecaPlataformas = null
function plataformasDeVerdade() {
  if (!pecaPlataformas) {
    pecaPlataformas = {}
    new Function('exports', 'require', transpile(ler('composables/usePlataformas.ts')))(pecaPlataformas, (n) => (n === 'vue' ? Vue : require(n)))
  }
  return pecaPlataformas
}
module.exports = { registrarTopo, nav, ler, transpile, pecaDaOrdem, plataformasDeVerdade }
