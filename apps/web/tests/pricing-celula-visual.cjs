// Run from apps/web: node tests/pricing-celula-visual.cjs
// Tabela de Preços — M-198 (30/11/2026): número no centro da célula e cartão
// preso à direita; colunas de conta com 76px fixos; nenhuma linha vertical
// (nem o traço grosso entre os grupos); Estoque, 7d, 30d e Reposição brancos com
// letra preta (M-237, 02/12/2026: saíram o verde e o negrito); Condição branca. Confere o template
// (Celular, Eletro e Mala usam o mesmo) e compila o SFC inteiro.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const setup = descriptor.scriptSetup.content

const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
const grade = tabela.slice(tabela.indexOf('<table'), tabela.indexOf('</table>'))
const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')
const cab = semComentarios(grade.slice(grade.indexOf('<thead'), grade.indexOf('</thead>')))
const corpo = semComentarios(grade.slice(grade.indexOf('<tbody')))
// A tag de abertura do elemento que tem `marca`.
const abre = (texto, marca, tag) => {
  const i = texto.indexOf(marca)
  assert.ok(i >= 0, `${marca} no template`)
  const ini = texto.lastIndexOf(`<${tag}`, i)
  return texto.slice(ini, texto.indexOf('>', i) + 1)
}

// ---------- 1) nenhuma linha vertical na grade; as horizontais ficam
assert.doesNotMatch(grade, /border-l\b|border-l-\[|border-r\b|border-x\b|divide-x|border-gray-500/, 'sem linha vertical (nem o traço grosso dos grupos)')
assert.match(corpo, /class="h-\[34px\] border-t[^"]*"\s*data-linha-grade/, 'linhas horizontais e altura de 34px ficam')
assert.match(tabela, /class="overflow-auto rounded border /, 'a moldura de fora fica')
console.log('pricing-celula-visual: sem linha vertical ok')

// ---------- 2) colunas de conta: 76px fixos no cabeçalho (nome e tipo) e no corpo
const L76 = 'w-[76px] min-w-[76px] max-w-[76px]'
{
  const thNome = abre(cab, 'data-cab-conta', 'th')
  const thTipo = abre(cab, 'data-cab-tipo', 'th')
  // M-528 (06/12/2026): as colunas de conta da tela (contasNaTela: os filtros da barra com o Layout).
  const td = abre(corpo, 'v-for="(acc, accIdx) in contasNaTela"', 'td')
  for (const [nome, t] of [['nome', thNome], ['tipo', thTipo], ['célula', td]]) {
    assert.ok(t.includes(L76), `${nome}: ${L76}`)
    assert.doesNotMatch(t, /min-w-\[110px\]/, `${nome}: sem os 110px`)
  }
  // Nome e tipo em 68px (76 − 2×4 de recuo) e a dica com o texto inteiro. M-237
  // (02/12/2026): quebram entre palavras; a palavra maior que a coluna corta com "…".
  assert.match(cab, /:title="nomeColuna\(acc\)"\s*data-cab-conta\s*>\s*<div class="w-\[68px\] overflow-hidden text-ellipsis">\{\{ nomeColuna\(acc\) \}\}<\/div>/)
  assert.match(cab, /:title="tipoDe\(acc\) \|\| platformLabel\(acc\.platform\)"\s*data-cab-tipo\s*>\s*<div class="w-\[68px\] overflow-hidden text-ellipsis">\{\{ tipoDe\(acc\) \|\| platformLabel\(acc\.platform\) \}\}<\/div>/)
  assert.doesNotMatch(cab, /\btruncate\b|whitespace-nowrap/, 'cabeçalho quebra entre palavras')
  // O nome do grupo (colspan) não alarga as colunas: largura 0 + mínimo de 100%, cortado, com dica.
  const thGrupo = abre(cab, 'data-cab-grupo', 'th')
  assert.match(thGrupo, /:title="group\.catalogo \? `\$\{group\.label\}: [^`]*` : group\.label"/, 'dica do grupo (a do catálogo continua)')
  assert.match(cab, /data-cab-grupo\s*>\s*<div class="w-0 min-w-full overflow-hidden text-ellipsis">\{\{ group\.label \}\}<\/div>/)
  // O corpo da célula também tem 68px de conteúdo (o número não alarga).
  assert.match(corpo, /<div class="flex w-\[68px\] flex-col gap-0\.5">/)
}
console.log('pricing-celula-visual: 76px ok')

// ---------- 3) número no centro, cartão à direita na altura do número, sem empurrar
{
  const iLinha = corpo.indexOf('data-linha-preco')
  const linha = corpo.slice(corpo.lastIndexOf('<div', iLinha), corpo.indexOf('data-divergencia', iLinha))
  assert.match(linha, /^<div class="relative flex h-4 items-center justify-center" data-linha-preco>/, 'número centralizado na linha de 16px')
  assert.match(linha, /\{\{ liveCellLabel\(prod, acc\) \}\}/, 'o mesmo texto ("—", NA, SV e ∅ também)')
  assert.doesNotMatch(linha, /justify-between/)
  // O cartão fica num canto fora do fluxo (absolute, à direita, centrado na altura da linha).
  const canto = abre(linha, 'data-canto-direito', 'div')
  assert.match(canto, /class="absolute inset-y-0 right-0 flex items-center gap-0\.5"/)
  const iCanto = linha.indexOf('data-canto-direito')
  for (const marca of ['data-cartao-conferindo', 'data-cartao-clicavel', 'data-cartao']) {
    assert.ok(linha.indexOf(marca, iCanto) > iCanto, `${marca} dentro do canto direito`)
  }
  // O desenho do cartão e o clique nele não mudam.
  assert.match(linha, /class="block h-\[10px\] w-\[7px\] rotate-12 rounded-\[1px\] bg-red-600 shadow-sm cursor-pointer hover:bg-red-700"/)
  assert.match(linha, /@click\.stop="conferirCelula\(prod\.id, acc\)"/)
  // A linha "(!)…" fica como hoje: presa no pé, cortada, com a dica.
  assert.match(corpo, /class="absolute inset-x-1 bottom-px truncate cursor-help text-\[9px\] font-bold leading-\[9px\] text-red-600 dark:text-red-400"\s*:title="tituloDivergencia\(divergenciaDe\(prod\.id, acc\.id\)!\)"/)
  // M-335 (03/12/2026): "(!) 1190" sem a palavra "anúncio"; só com algum fora.
  assert.match(corpo, /v-if="divergenciaDe\(prod\.id, acc\.id\)\?\.fora\.length"/)
  assert.match(corpo, /data-divergencia="1"\s*>\s*\(!\) \{\{ Math\.round\(divergenciaDe\(prod\.id, acc\.id\)!\.fora\[0\]\.preco!\) \}\}<template v-if="divergenciaDe\(prod\.id, acc\.id\)!\.fora\.length > 1"> \+\{\{ divergenciaDe\(prod\.id, acc\.id\)!\.fora\.length - 1 \}\}<\/template>/)
  assert.doesNotMatch(corpo, /\(!\) anúncio/)
  // O verde "(1) 1175": no mesmo lugar e com a mesma letra, em text-green-700, só sem o vermelho.
  const verde = abre(corpo, 'data-projetado-ok="1"', 'div')
  assert.match(verde, /v-else-if="divergenciaDe\(prod\.id, acc\.id\)\?\.verde"/)
  assert.match(verde, /class="absolute inset-x-1 bottom-px truncate cursor-help text-\[9px\] font-bold leading-\[9px\] text-green-700"/)
  assert.match(verde, /:title="tituloVerde\(divergenciaDe\(prod\.id, acc\.id\)!\)"/)
  assert.match(corpo, /data-projetado-ok="1"\s*>\s*\(\{\{ divergenciaDe\(prod\.id, acc\.id\)!\.verde!\.precos \}\}\) \{\{ divergenciaDe\(prod\.id, acc\.id\)!\.verde!\.valor \}\}<template v-if="divergenciaDe\(prod\.id, acc\.id\)!\.verde!\.outros > 0"> \+\{\{ divergenciaDe\(prod\.id, acc\.id\)!\.verde!\.outros \}\}<\/template>/)
  assert.ok(corpo.indexOf('data-divergencia="1"') < corpo.indexOf('data-projetado-ok="1"'), 'o verde é o v-else-if do vermelho')
}
console.log('pricing-celula-visual: número e cartão ok')

// ---------- 4) Estoque, 7d, 30d e Reposição: M-237 (02/12/2026) sem o verde claro
// da Shein e sem negrito: branco opaco (bg-background, a coluna é fixa) e letra
// preta; o cabeçalho na cor do tema vem da .tabela-padrao.
{
  assert.doesNotMatch(setup, /function (platformBg|colunaBg)\b/, 'saiu a cor de plataforma das colunas')
  for (const chave of ['estoque', 'v7', 'v30', 'reposicao']) {
    const th = abre(cab, `estiloFixa('${chave}')`, 'th')
    const td = abre(corpo, `estiloFixa('${chave}')`, 'td')
    assert.match(th, /\bsticky bg-background\b/, `${chave}: cabeçalho opaco`)
    assert.match(th, /\btext-foreground\b/, `${chave}: nome do cabeçalho preto`)
    assert.match(td, /\bsticky bg-background\b/, `${chave}: corpo branco opaco (a coluna é fixa)`)
    assert.match(td, /\btext-foreground\b/)
    assert.match(th, /font-bold/, 'M-657: cabeçalho negrito')
    assert.doesNotMatch(td, /font-bold/, 'célula sem negrito')
    for (const t of [th, td]) {
      assert.doesNotMatch(t, /bg-teal|#f8fefd|dark:bg-/, `${chave}: sem verde e sem negrito`)
      assert.doesNotMatch(t, /text-(green|blue|red|amber|emerald|gray)-|text-muted-foreground|bg-(green|blue|amber)\b|bg-(green|blue|amber)-|dark:bg-(green|blue|amber)-950|dark:text-/,
        `${chave}: sem verde, azul, vermelho, âmbar ou cinza`)
      assert.doesNotMatch(t, /:class=/, `${chave}: a cor não depende do valor (0, negativo, "—")`)
    }
  }
  // A Condição fica branca, fora do verde.
  assert.match(abre(corpo, "estiloFixa('condicao')", 'td'), /sticky bg-background /)
  assert.match(abre(cab, "estiloFixa('condicao')", 'th'), /sticky bg-background /)
  // M-289 (02/12/2026): Produto modelo, Categoria de venda e Condição de venda também
  // (as classes da Condição: branca, letra preta, sem negrito, sem cor pelo valor).
  for (const chave of ['modelo', 'categoriaVenda', 'condicaoVenda']) {
    const th = abre(cab, `estiloFixa('${chave}')`, 'th')
    const td = abre(corpo, `estiloFixa('${chave}')`, 'td')
    assert.match(th, /\bsticky bg-background\b/, `${chave}: cabeçalho opaco`)
    assert.match(td, /class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"/, `${chave}: corpo como a Condição`)
    assert.match(th, /font-bold/, 'M-657: cabeçalho negrito')
    assert.doesNotMatch(td, /font-bold/, 'célula sem negrito')
    for (const t of [th, td]) {
      assert.doesNotMatch(t, /border-l|:class=|text-(green|blue|red|amber|emerald|gray)-|bg-(green|blue|amber|teal)/, `${chave}: sem cor nem negrito`)
    }
  }
  // As outras fixas não mudaram de cor (Produto e kits).
  assert.match(abre(cab, "estiloFixa('produto')", 'th'), /sticky left-0 bg-background /)
  // M-528: um kit por coluna do Layout (antes um v-for nos kitsNaGrade).
  assert.match(abre(corpo, 'v-else-if="ehColunaKit(col.chave)"', 'td'), /sticky bg-background /)
  // Os textos não falam mais de vermelho na Reposição.
  assert.doesNotMatch(tpl + setup, /Negativo \(vermelho\)|Negativo, em vermelho/)
}
console.log('pricing-celula-visual: cores ok')

// ---------- 5) o SFC inteiro compila
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
}
console.log('pricing-celula-visual: ok')
