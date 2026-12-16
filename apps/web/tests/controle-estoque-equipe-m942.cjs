// Run from apps/web: node tests/controle-estoque-equipe-m942.cjs
// M-942 (Prévia 165, 15/12/2026): o aviso da equipe no Controle de Estoque (abas Pedidos e Envios) e no
// NF Faturador escreve o nome como está em Cadastros › Venda › Equipe, sem pôr "Equipe " na frente. As
// telas de verdade (SSR) com a API falsa: quem tem equipe vê o aviso; sem nome, ninguém vê; nas outras
// abas não aparece. Só dados inventados.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const web = path.resolve(__dirname, '..')
function evaluate(source, globals = {}) {
  const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } })
  const exports = {}
  const requerer = (n) => (n.startsWith('~/') ? evaluate(fs.readFileSync(path.join(web, `${n.slice(2)}.ts`), 'utf8')) : require(n))
  new Function('exports', 'require', ...Object.keys(globals), outputText)(exports, requerer, ...Object.values(globals))
  return exports
}
// Monta a tela e devolve o estado dela e o HTML de agora.
async function montar(rel, { api, query = {}, usuario = {} }) {
  const filename = path.join(web, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: rel })
  const { code, errors: ruins } = compileTemplate({ source: descriptor.template.content, filename, id: rel, compilerOptions: { bindingMetadata: script.bindings } })
  assert.deepEqual(ruins, [])
  let instancia
  const { render } = evaluate(code)
  const componente = evaluate(script.content, {
    definePageMeta: () => {}, window: { confirm: () => true },
    useAuthStore: () => Vue.reactive({ user: { role: 'user', name: 'Pessoa inventada', email: 'pessoa@exemplo.test', permissions: { controle_estoque: { view: true, edit: true } }, ...usuario } }),
    useRoute: () => ({ path: '/controle-estoque', query }),
    useApi: () => { instancia = Vue.getCurrentInstance(); return { api } },
  }).default
  componente.render = render
  const app = (c) => Vue.createSSRApp(c).component('InformarThreemaModal', { render: () => null }).component('TransferirEstoqueModal', { render: () => null }).component('NuxtLink', { render: () => null })
  await renderToString(app(componente))
  const state = instancia.setupState
  return { fonte, state, html: async () => (await renderToString(app({ setup: () => state, render }))).replace(/<!--[\s\S]*?-->/g, '') }
}
const avisoDe = (html) => /<p class="text-xs text-muted-foreground">\s*([^<]*aqui aparecem só [^<]*?)\s*<\/p>/.exec(html)?.[1] ?? null

;(async () => {
  // A conta do texto.
  const { rotuloEquipe } = evaluate(fs.readFileSync(path.join(web, 'lib/equipes.ts'), 'utf8'))
  assert.equal(rotuloEquipe(['Equipe 1']), 'Equipe 1')
  assert.equal(rotuloEquipe(['Vendas Norte', 'Equipe 10', 'Equipe 2']), 'Equipe 2, Equipe 10, Vendas Norte')
  assert.equal(rotuloEquipe(['', 'Equipe 1', 'Equipe 1']), 'Equipe 1')
  assert.equal(rotuloEquipe(['', '  ', null]), '')
  assert.equal(rotuloEquipe([]), '')

  // Controle de Estoque: o aviso em Pedidos e em Envios, lido da resposta de cada uma.
  let equipe
  const t = await montar('pages/controle-estoque.vue', {
    query: { tab: 'pedidos' },
    api: async (url) => (url.includes('conferencia-hoje') ? { total: 1, conferido: 1, percent: 100 } : { data: [], total: 0, total_envios: 0, equipe }),
  })
  const ler = { pedidos: () => t.state.loadPedidos(), envios: () => t.state.loadEnvios() }
  for (const aba of ['pedidos', 'envios']) {
    t.state.tab = aba
    for (const [nomes, esperado] of [
      [['Equipe 1'], 'Equipe 1: aqui aparecem só os pedidos das contas da sua equipe.'],
      [['Equipe 10', 'Vendas Norte', 'Equipe 2'], 'Equipe 2, Equipe 10, Vendas Norte: aqui aparecem só os pedidos das contas da sua equipe.'],
      [[''], null],
      [[], null],
    ]) {
      equipe = { numeros: [101], nomes }
      await ler[aba]()
      assert.equal(avisoDe(await t.html()), esperado, `${aba}: ${JSON.stringify(nomes)}`)
    }
    equipe = null // sem cerca de equipe (administrador, quem vê todas)
    await ler[aba]()
    assert.equal(avisoDe(await t.html()), null, `${aba}: sem equipe`)
  }
  equipe = { numeros: [101], nomes: ['Equipe 1'] }
  await t.state.loadEnvios()
  t.state.tab = 'estoque'
  assert.equal(avisoDe(await t.html()), null, 'nas outras abas não aparece')
  assert.doesNotMatch(t.fonte, /Londres|Israel|Marrocos/)

  // NF Faturador: o mesmo texto; a frase da lista vazia não muda.
  const nf = await montar('components/FaturadorUploadNf.vue', { api: async () => ({ stores: [], equipe }) })
  for (const [nomes, aviso, vazia] of [
    [['Equipe 2', 'Equipe 10'], 'Equipe 2, Equipe 10: aqui aparecem só as contas ML da sua equipe.', 'Nenhuma conta ML ativa da sua equipe.'],
    [[], null, 'Nenhuma integração ML ativa encontrada.'],
  ]) {
    equipe = { numeros: [102], nomes }
    await nf.state.loadNfStores()
    const html = await nf.html()
    assert.equal(avisoDe(html), aviso)
    assert.ok(html.includes(vazia), vazia)
  }
  equipe = { numeros: [102], nomes: [''] }
  await nf.state.loadNfStores()
  assert.equal(avisoDe(await nf.html()), null, 'nome vazio: sem aviso')
  console.log('controle-estoque-equipe-m942: ok')
})().catch((e) => { console.error(e); process.exit(1) })
