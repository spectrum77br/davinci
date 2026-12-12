// Run from apps/web: node tests/integrations-hidratacao-m778.cjs
// M-778 (11/12/2026): Cadastros › Integrações agrupa pela ordem do cadastro de Plataforma. O servidor
// desenha com a reserva (a ordem de hoje); no navegador a lista do cadastro chega ANTES da hidratação
// (a página espera o refresh() no setup) e a hidratação do Vue corrige o texto, mas não as classes.
// Sem cuidado, depois de reordenar o cadastro e dar F5, o 1º cartão (agora de outra plataforma) fica
// com as classes do cartão de antes (selo "falhou" verde). A página troca a chave dos grupos no
// onMounted (`montado`), como a Conciliação na M-764, e eles são redesenhados.
//  (a) a página usa a chave com `montado` no laço dos grupos e liga `montado` no onMounted;
//  (b) com o mesmo laço (servidor numa ordem, navegador na outra), a chave com `montado` deixa as
//      classes certas; sem ela, a classe errada fica (o teste pega o defeito).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<div id="app"></div>')
for (const n of ['window', 'document', 'Node', 'Element', 'HTMLElement', 'SVGElement', 'Text', 'Comment']) globalThis[n] = n === 'window' ? window : window[n]
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
// o compiler-dom vem junto do vue (não é dependência direta do projeto)
const { compile } = require(require.resolve('@vue/compiler-dom', { paths: [path.dirname(require.resolve('vue'))] }))
const { parse } = require('vue/compiler-sfc')

// (a) a página
const { descriptor } = parse(fs.readFileSync(path.resolve(__dirname, '../pages/integrations.vue'), 'utf8'))
const tpl = descriptor.template.content
const setup = descriptor.scriptSetup.content
assert.match(tpl, /<div v-for="group in grouped" :key="\(montado \? 'grupo-' : 'grupo-servidor-'\) \+ group\.platform"/)
assert.match(setup, /const montado = ref\(false\)\s*\nonMounted\(\(\) => \{\s*\n\s*montado\.value = true/)

// (b) o mesmo laço, servidor × navegador
const LACO = (chave) => `<div><div v-for="group in grupos" :key="${chave}"><h2>{{ group.platform }}</h2>`
  + `<div v-for="i in group.items" :key="i.id"><span :class="i.ok ? 'verde' : 'vermelho'">{{ i.ok ? 'ok' : 'falhou' }}</span></div></div></div>`
const DADOS = { ml: [{ id: 'm1', ok: true }], shopee: [{ id: 's1', ok: false }] }
function componente(chave, ordem) {
  const render = new Function('Vue', compile(LACO(chave), { mode: 'function', hoistStatic: false }).code)(Vue)
  return {
    render,
    setup() {
      const montado = Vue.ref(false)
      Vue.onMounted(() => { montado.value = true })
      return { montado, grupos: ordem.map((platform) => ({ platform, items: DADOS[platform] })) }
    },
  }
}
async function hidratar(chave) {
  const el = window.document.getElementById('app')
  const servidor = Vue.createSSRApp(componente(chave, ['ml', 'shopee'])) // reserva: ML primeiro
  servidor.config.warnHandler = () => {}
  el.innerHTML = await renderToString(servidor)
  const app = Vue.createSSRApp(componente(chave, ['shopee', 'ml'])) // cadastro: Shopee primeiro
  app.config.warnHandler = () => {}
  const erro = console.error
  console.error = () => {}
  app.mount(el)
  console.error = erro
  await Vue.nextTick()
  const span = el.querySelector('span')
  const r = [el.querySelector('h2').textContent, span.textContent, span.className]
  app.unmount()
  return r
}
;(async () => {
  assert.deepEqual(await hidratar("(montado ? 'grupo-' : 'grupo-servidor-') + group.platform"), ['shopee', 'falhou', 'vermelho'],
    'com a chave do montado: o 1º cartão é o da Shopee, "falhou" em vermelho')
  assert.deepEqual(await hidratar('group.platform'), ['shopee', 'falhou', 'verde'],
    'sem ela (o defeito): texto corrigido, classe do cartão do ML')
  console.log('ok — integrações (M-778): grupos redesenhados depois de montar; classes certas depois de reordenar o cadastro')
})().catch((e) => { console.error(e); process.exit(1) })
