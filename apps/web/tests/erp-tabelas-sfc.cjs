// Run from apps/web: node tests/erp-tabelas-sfc.cjs
// Produtos 2 e Pedidos 2 (23/11/2026): as telas do próprio DaVinci ERP dentro do DaVinci.
// O que este teste trava:
//  · as duas páginas compilam e mostram a tela do ERP (iframe em /erp?embed=1, mesmo site e mesmo
//    portão), Produtos e Lidos das lojas;
//  · só quem entra no ERP vê e abre: middleware `admin` + `erp` (u.erp === true) e itens do
//    menu com erpOnly, logo abaixo de Produtos, fora de /erp/* (que o Caddy manda ao ERP).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const root = path.join(__dirname, '..')
for (const [file, src] of [
  ['pages/erp-produtos.vue', null],
  ['pages/erp-pedidos.vue', null],
  ['components/ErpTelas.vue', '/erp?embed=1#products'],
]) {
  const source = fs.readFileSync(path.join(root, file), 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.deepEqual(errors, [], file)
  const script = compileScript(descriptor, { id: file })
  const template = compileTemplate({ source: descriptor.template.content, filename: file, id: file, compilerOptions: { bindingMetadata: script.bindings } })
  assert.deepEqual(template.errors, [], file)
  if (src === null) {
    // M-258: o Estoque abre também para quem tem só a aba Movimentação (o middleware erp decide).
    // 09/12/2026: o Pedidos, também para quem o tem só para consultar (erp_pedidos); o middleware erp decide.
    assert.match(source, /definePageMeta\(\{ middleware: \['erp'\] \}\)/, file)
    continue
  }
  // A tela fica no layout e só some da vista (v-show): voltar não recarrega o ERP.
  assert.ok(source.includes("'/erp-produtos': { src: '/erp?embed=1#products'"), file)
  assert.ok(source.includes("'/erp-pedidos': { src: '/erp?embed=1#orders/store'"), file)
  assert.match(source, /v-show="atual === caminho"/, file)
  assert.match(source, /v-if="completo \|\| soMovimentacao \|\| soPedidos"/, file)
  assert.match(source, /const soPedidos = computed\(\(\) => !completo\.value && auth\.user\?\.erp_pedidos === true\)/, file)
  assert.match(source, /const completo = computed\(\(\) => auth\.user\?\.erp === true\)/, file)
  // "V 310306" num lançamento de estoque abre o pedido em Pedidos 2: só mensagens do próprio site.
  assert.match(source, /evento\.origin !== window\.location\.origin \|\| evento\.data\?\.tipo !== 'erp-abrir-pedido'/, file)
  assert.ok(source.includes('`/erp?embed=1#orders/store/${pedidoInicial.value}`'), file)
  assert.match(source, /navigateTo\(PEDIDOS\)/, file)
}
const layout = fs.readFileSync(path.join(root, 'layouts/default.vue'), 'utf8')
assert.match(layout, /<slot \/>\n\s*<ClientOnly><ErpTelas \/><\/ClientOnly>/)
const middleware = fs.readFileSync(path.join(root, 'middleware/erp.ts'), 'utf8')
assert.match(middleware, /if \(u\.erp === true\) return\n  if \(\(u\.erp_movimentacao === true \|\| u\.erp_produtos === true\) && ERP_SO_MOVIMENTACAO\.includes\(to\.path\)\) return\n  if \(u\.erp_pedidos === true && ERP_SO_PEDIDOS\.includes\(to\.path\)\) return\n  return navigateTo\('\/403'\)/)
const sidebar = fs.readFileSync(path.join(root, 'components/AppSidebar.vue'), 'utf8')
const produtos = sidebar.indexOf("{ to: '/produtos', label: 'Produtos'")
const dois = sidebar.indexOf("{ to: '/erp-produtos', label: 'Estoque', icon: Package, erpOnly: true, erpMovimentacao: true }")
// 02/12/2026 (pedido do dono): "Pedidos 2" virou "Pedidos" (só o nome; a rota e a tela são as mesmas).
// 09/12/2026: sem o adminOnly (o `erp` já é só de administrador) e também para quem tem o erp_pedidos.
const pedidos = sidebar.indexOf("{ to: '/erp-pedidos', label: 'Pedidos', icon: ShoppingCart, erpOnly: true, erpPedidos: true }")
assert.ok(produtos > 0 && dois > produtos && pedidos > dois, 'Estoque e Pedidos logo abaixo de Produtos')
assert.ok(sidebar.slice(produtos, pedidos).split('\n').length <= 9, 'sem outros itens entre eles')
assert.ok(!/label: 'Pedidos 2'/.test(sidebar), 'o nome antigo saiu do menu')
// O item "DaVinci ERP" saiu do menu (as telas usadas estão em Estoque e Pedidos); nada no menu leva a /erp.
assert.ok(!/label: 'DaVinci ERP'/.test(sidebar) && !/to: '\/erp'/.test(sidebar), 'sem o item DaVinci ERP')
assert.ok(!/\bBoxes\b/.test(sidebar), 'o ícone dele não fica sobrando')
console.log('ok erp-tabelas-sfc')
