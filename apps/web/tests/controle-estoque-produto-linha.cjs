// Run from apps/web: node tests/controle-estoque-produto-linha.cjs
// Controle de Estoque (M-662, parte da M-657). Decisão do dono (Prévia 119):
//  - aba Pedidos (lista principal e quadro dos vídeos solicitados pela
//    Devoluções): coluna Produto INTEIRA, numa linha só, sem "…" — sai o
//    truncate max-w-[280px], entra whitespace-nowrap; a tabela rola para o lado;
//  - aba Estoque: Produto continua com truncate e sem max-w (como era);
//  - letras do padrão nas abas Estoque e Pedidos: cabeçalho sem MAIÚSCULAS,
//    11px negrito, sem letra espaçada; SKU na letra do sistema (sem font-mono), 12px.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { createRequire } = require('node:module')
const path = require('node:path')
const requireWeb = createRequire(path.resolve(__dirname, '../package.json'))
const { parse, compileTemplate } = requireWeb('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../components/PedidosEstoqueOperacao.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename, id: 'ce' }).errors, [])
const tpl = descriptor.template.content

// Pedaço do template: do <div> do quadro até o fim da tabela dele.
function quadro(marca) {
  const i = tpl.indexOf(marca)
  assert.ok(i > 0, `quadro ${marca}`)
  const ini = tpl.lastIndexOf('<div', i)
  const fim = tpl.indexOf('</table>', i)
  assert.ok(ini >= 0 && fim > i, `tabela do quadro ${marca}`)
  return { abre: tpl.slice(ini, tpl.indexOf('>', i) + 1), corpo: tpl.slice(ini, fim) }
}
function classes(tag) {
  const m = tag.match(/\bclass="([^"]*)"/)
  assert.ok(m, `class em ${tag}`)
  return m[1].split(/\s+/).filter(Boolean)
}
function td(corpo, conteudo, nome) {
  const escapado = conteudo.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const re = new RegExp('<td\\b[^>]*>' + escapado + '</td>')
  const m = corpo.match(re)
  assert.ok(m, `célula ${nome}`)
  return classes(m[0])
}

const estoque = quadro('aria-label="Tabela de estoque"')
const videos = quadro('class="stock-pending-videos')
const pedidos = quadro('aria-label="Tabela de pedidos"')

for (const [nome, q] of [['Estoque', estoque], ['Pedidos/vídeos', videos], ['Pedidos', pedidos]]) {
  // Cabeçalho: sem caixa alta, sem letra espaçada, 11px negrito.
  assert.doesNotMatch(q.corpo, /\buppercase\b/, `${nome}: cabeçalho sem MAIÚSCULAS`)
  assert.doesNotMatch(q.corpo, /\btracking-wide\b/, `${nome}: cabeçalho sem letra espaçada`)
  assert.doesNotMatch(q.corpo, /<tr class="[^"]*text-\[10px\]/, `${nome}: cabeçalho sai dos 10px`)
  assert.match(q.corpo, /<tr class="bg-muted\/30 text-\[11px\] font-bold">/, `${nome}: cabeçalho 11px negrito`)
  // O quadro rola para o lado.
  assert.ok(classes(q.abre).some((c) => c === 'overflow-x-auto' || c === 'overflow-auto'), `${nome}: quadro rola para o lado`)
}

// SKU na letra do sistema, 12px.
for (const [nome, cls] of [
  ['Estoque', td(estoque.corpo, '{{ row.sku }}', 'SKU do Estoque')],
  ['Pedidos/vídeos', td(videos.corpo, "{{ it.sku || '—' }}", 'SKU dos vídeos')],
  ['Pedidos', td(pedidos.corpo, "{{ row.sku || '—' }}", 'SKU dos Pedidos')],
]) {
  assert.ok(!cls.includes('font-mono'), `${nome}: SKU sem letra de máquina`)
  assert.ok(cls.includes('text-xs'), `${nome}: SKU em 12px`)
  assert.ok(!cls.includes('text-[11px]'), `${nome}: SKU sai dos 11px`)
}

// Estoque: Produto como era — truncate, sem max-w; à esquerda.
const prodEstoque = td(estoque.corpo, '{{ row.nome }}', 'Produto do Estoque')
assert.ok(prodEstoque.includes('truncate'), 'Estoque: Produto com truncate')
assert.ok(!prodEstoque.some((c) => c.startsWith('max-w')), 'Estoque: Produto sem max-w')
assert.ok(prodEstoque.includes('text-left'), 'Estoque: Produto à esquerda')

// Pedidos (as duas tabelas): Produto inteiro numa linha só.
for (const [nome, cls] of [
  ['Pedidos/vídeos', td(videos.corpo, "{{ it.produto || '—' }}", 'Produto dos vídeos')],
  ['Pedidos', td(pedidos.corpo, "{{ row.produto || '—' }}", 'Produto dos Pedidos')],
]) {
  assert.ok(!cls.includes('truncate'), `${nome}: Produto sem truncate (sem "…")`)
  assert.ok(!cls.includes('max-w-[280px]'), `${nome}: Produto sem max-w-[280px]`)
  assert.ok(!cls.some((c) => c.startsWith('max-w')), `${nome}: Produto sem largura máxima`)
  assert.ok(cls.includes('whitespace-nowrap'), `${nome}: Produto numa linha só`)
  assert.ok(cls.includes('text-left'), `${nome}: Produto à esquerda`)
  assert.ok(cls.includes('text-xs'), `${nome}: Produto em 12px`)
}

// Aba Envios não muda (continua como era).
const envios = quadro('aria-label="Tabela de envios"')
assert.match(envios.corpo, /<tr class="bg-muted\/30 text-\[10px\] uppercase tracking-wide">/, 'Envios: cabeçalho como era')

console.log('PASS: Pedidos (lista e vídeos) com Produto inteiro numa linha e quadro rolando; Estoque com truncate sem max-w; cabeçalhos 11px negrito sem maiúsculas; SKU na letra do sistema; Envios sem mudança')
