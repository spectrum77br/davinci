// Run from apps/web: node tests/pricing-sem-olho.cjs
// Tabela de Preços — M-291 (02/12/2026): saiu o olho "Comparar com preço real"
// (Celular, Eletro e Mala, para todos) e tudo o que só ele usava: o botão (com o
// "carregando" dele), as variáveis de controle, a função que lia o preço no ar,
// a linha "real: X" das células, o aviso amarelo e o Eye do import. O nome fica
// com o espaço do olho: começa à esquerda, numa linha só, e corta com "…" em
// 200px (antes 180px); a coluna continua com 216px e as outras fixas não andam.
// Aqui: o texto do SFC, a linha da grade renderizada (Vue SSR) nos três
// departamentos, as posições reais das colunas fixas e o SFC inteiro compilado.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const texto = fs.readFileSync(filename, 'utf8')
const { descriptor, errors } = parse(texto, { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const semComentariosHtml = (t) => t.replace(/<!--[\s\S]*?-->/g, '')
const transpile = (t) => {
  const out = ts.transpileModule(t, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, removeComments: true },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
// O script sem comentários (o que de fato roda).
const setupSemComentarios = ts.transpileModule(setup, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, removeComments: true },
}).outputText
const tplSemComentarios = semComentariosHtml(tpl)

const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
assert.ok(iTabela >= 0, 'seção da Tabela de Preços')
const tabela = semComentariosHtml(tpl.slice(iTabela, tpl.indexOf('</section>', iTabela)))
const grade = tabela.slice(tabela.indexOf('<table'), tabela.indexOf('</table>'))
const cab = grade.slice(grade.indexOf('<thead'), grade.indexOf('</thead>'))
const corpo = grade.slice(grade.indexOf('<tbody'), grade.indexOf('</tbody>'))

// ---------- 1) o [tab].vue não tem mais o olho nem o que só ele usava
{
  // Nem nos comentários: a tela não chama mais a rota do preço real.
  for (const t of ['actual-prices', 'toggleCompare', 'compareProductIds', 'actualPriceMap', 'competitorLoadingId', 'compareToast',
    'Comparação real ainda não disponível']) {
    assert.ok(!texto.includes(t), `[tab].vue sem ${t}`)
  }
  // Código e template (sem comentários): nenhum botão "Comparar com preço real", nenhum "real: ".
  assert.ok(!setupSemComentarios.includes('Comparar com preço real'))
  assert.ok(!tplSemComentarios.includes('Comparar com preço real'), 'nenhum botão "Comparar com preço real"')
  assert.ok(!tplSemComentarios.includes('real: '), 'nenhuma célula com "real: "')
  assert.doesNotMatch(tplSemComentarios, /<Eye\b/, 'o ícone do olho saiu do template')
  // Import do lucide: sem Eye; o Loader2 ("carregando" de outras partes da tela) fica.
  const imp = source.statements.find((s) => ts.isImportDeclaration(s) && s.moduleSpecifier.text === 'lucide-vue-next')
  assert.ok(imp, 'import do lucide-vue-next')
  const nomes = imp.importClause.namedBindings.elements.map((e) => e.name.text)
  assert.ok(!nomes.includes('Eye'), 'Eye fora do import')
  assert.ok(nomes.includes('Loader2'), 'Loader2 continua no import')
  assert.match(tplSemComentarios, /<Loader2[^>]*animate-spin/, 'Loader2 continua em uso')
  // O aviso amarelo saiu da Tabela (os outros avisos ficam). M-529 (06/12/2026): a única caixa amarela
  // é a das pendências do acerto do cadastro (veio da sub-aba Produtos, que saiu), só com pendências.
  assert.equal((tabela.match(/bg-amber-50/g) || []).length, 1, 'sem o aviso amarelo do olho')
  assert.match(tabela, /<div\s+v-if="pendenciasDoCadastro\.length"\s+class="[^"]*bg-amber-50[^"]*"\s+data-pendencias-do-cadastro/)
  assert.match(tabela, /data-aviso-margem-negativa/, 'o aviso de margem negativa fica')
  // Nada entra no lugar: a linha não tem mais a classe group nem nada que apareça com o mouse.
  assert.doesNotMatch(corpo, /group-hover|opacity-0|text-purple-600|text-cyan-600/)
  console.log('pricing-sem-olho: SFC sem o olho ok')
}

// ---------- 2) a célula do nome e o título da coluna (template)
const iLinha = corpo.indexOf('<tr\n              v-for="(prod, rowIdx) in filteredGridProducts"')
assert.ok(iLinha >= 0, 'linha da grade')
const abreLinha = corpo.slice(iLinha, corpo.indexOf('>', iLinha) + 1)
const iTd = corpo.indexOf('<td', iLinha)
const tdNome = corpo.slice(iTd, corpo.indexOf('</td>', iTd) + '</td>'.length)
{
  assert.match(abreLinha, /class="h-\[34px\] border-t"/, 'linha de 34px, sem a classe group (só o olho a usava)')
  assert.doesNotMatch(abreLinha, /\bgroup\b/)
  assert.match(tdNome, /^<td class="sticky left-0 bg-background px-2 py-1 text-xs whitespace-nowrap z-10" :style="estiloFixa\('produto'\)">/,
    'a mesma célula fixa (px-2, uma linha só)')
  assert.doesNotMatch(tdNome, /<button|flex|gap-1|Loader2|Eye/, 'sem botão, sem "carregando" e sem espaço antes do nome')
  assert.equal((tdNome.match(/<div/g) || []).length, 1, 'só o nome dentro da célula')
  assert.match(tdNome, /<div class="text-xs whitespace-nowrap" :title="`\$\{prod\.sku\} — \$\{prod\.name\}`">\{\{ prod\.name \}\}<\/div>/,
    'nome completo numa linha, dica "SKU — nome" igual')
  assert.ok(!tplSemComentarios.includes('max-w-[180px]'), 'os 180px saíram')
  // Alinhado com o título: os dois com px-2 e à esquerda.
  assert.match(cab, /<th class="sticky left-0 bg-background h-6 px-2 py-0 align-middle text-left [^"]*" :style="estiloFixa\('produto'\)">Descrição<\/th>/)
  // O resto da célula de preço fica: clique no número, cartão vermelho, "(!) anúncio" e o teclado.
  for (const t of ['@click.stop="conferirCelula(prod.id, acc)"', 'divergenciaDe(prod.id, acc.id)', 'data-cartao-clicavel']) {
    assert.ok(corpo.includes(t), `continua: ${t}`)
  }
  assert.match(tabela, /@keydown="handleGridKeyDown"/, 'teclado continua')
  console.log('pricing-sem-olho: célula do nome ok')
}

// ---------- 3) a linha renderizada (Vue SSR), Celular, Eletro e Mala
function compilar(fonte, nome) {
  const { code, errors: errs } = compileTemplate({ source: fonte, filename: nome, id: nome, compilerOptions: { isTS: true } })
  assert.deepEqual(errs, [], `${nome}: compila`)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(code))(require, mod, mod.exports)
  return mod.exports.render
}
async function renderizar(render, ctx) {
  const app = Vue.createSSRApp({ setup: () => ctx, render })
  app.config.warnHandler = () => {}
  return semComentariosHtml(await renderToString(app))
}

// As posições reais das colunas fixas (as declarações da página, sem API nem DOM).
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })
const declaracao = (nome) => {
  const st = source.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
    || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
  assert.ok(st, `${nome} existe na página`)
  return ts.transpileModule(st.getText(source), { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
}
// M-528 (06/12/2026): as colunas novas (Código e as do cadastro) entram à vista; escondidas no
// Layout, as outras voltam exatamente para onde estavam.
// M-547 (06/12/2026): a Cor (240px, logo depois da Condição) também.
const NOVAS_M528 = ['codigo', 'comprimento', 'largura', 'altura', 'peso', 'certificado', 'modeloCertificado', 'garantia', 'centroCusto', 'categoria',
  'cor']
function colunas({ admin = true, dept = 'celular', ocultas = [] } = {}) {
  const ctx = {
    ocultarCondicao: ref(false), ocultarEstoque: ref(false), ocultar7d: ref(false), ocultar30d: ref(false), ocultarReposicao: ref(false),
    ocultarModelo: ref(false), ocultarCategoriaVenda: ref(false), ocultarCondicaoVenda: ref(false),
    colunasOcultas: ref(new Set(ocultas)), kitsMarcadosFiltro: ref(null),
    fixasSoltas: ref(false), // tela larga (a estreita: pricing-fixas-tela-estreita.cjs)
    isAdmin: ref(admin), department: ref(dept),
  }
  const nomes = ['LARGURA_PRODUTO', 'larguraDescricao', 'LARGURA_FIXA', 'LARGURA_REPOSICAO', 'LARGURA_CONDICAO', 'LARGURA_MODELO', 'LARGURA_CATEGORIA_VENDA',
    'LARGURA_CONDICAO_VENDA', 'COLUNAS_LAYOUT', 'ehColunaKit', 'numeroDaColunaKit', 'colunasDoLayout', 'OCULTAR_COLUNA',
    'colunaLayoutVisivel', 'colunasNaGrade', 'ESPACO_GRUPO', 'colunasComEspaco',
    'colunasFixas', 'colunaFixaPorChave', 'COLUNAS_LARGURA_EXATA', 'estiloFixa']
  // M-476 (04/12/2026): as colunas na ordem de fábrica (a ordem mudada: pricing-ordem-colunas.cjs).
  const corpoJs = `${nomes.map(declaracao).join('\n')}\nconst colunasOrdenadas = ref(COLUNAS_LAYOUT)`
  return new Function('ref', 'computed', ...Object.keys(ctx), `${corpoJs}\nreturn { colunasFixas, estiloFixa }`)(
    ref, computed, ...Object.values(ctx))
}

async function principal() {
  // A coluna do nome continua com 216px e as outras fixas ficam onde estavam.
  const pos = (m) => m.colunasFixas.value.map((c) => `${c.chave}@${c.left}`)
  const adm = colunas({ ocultas: NOVAS_M528 })
  assert.equal(adm.colunasFixas.value[0].largura, 216)
  assert.deepEqual(adm.estiloFixa('produto'), { left: '0px', minWidth: '216px', width: '216px', maxWidth: '216px' })
  assert.deepEqual(pos(adm), ['produto@0', 'condicao@216', 'modelo@288', 'categoriaVenda@400', 'condicaoVenda@500', 'estoque@588',
    'v7@644', 'v30@700', 'reposicao@756', 'kit1@820', 'kit2@876', 'kit3@932', 'kit4@988', 'kit5@1044', 'kit6@1100', 'kit7@1156', 'kit8@1212',
    'catalogo@1268']) // M-529: + Catálogo
  assert.deepEqual(pos(colunas({ admin: false, ocultas: NOVAS_M528 })).slice(0, 5), ['produto@0', 'condicao@216', 'modelo@288', 'categoriaVenda@400', 'estoque@500'])
  for (const dept of ['eletro', 'mala']) {
    assert.deepEqual(pos(colunas({ dept, ocultas: NOVAS_M528 })), ['produto@0', 'condicao@216', 'modelo@288', 'categoriaVenda@400', 'condicaoVenda@500',
      'estoque@588', 'v7@644', 'v30@700', 'reposicao@756', 'custo@820', 'catalogo@876'])
  }
  // M-528: com as novas à vista (o padrão), na ordem pedida; +16px antes de Dimensões, de
  // Certificado e de Centro de custo (a que vem logo depois do grupo).
  // M-547: + Cor (240px) logo depois da Condição; as da direita andam 240px.
  assert.deepEqual(pos(colunas({ dept: 'mala' })), ['produto@0', 'codigo@216', 'condicao@368', 'cor@440', 'modelo@680', 'comprimento@792',
    'largura@888', 'altura@952', 'peso@1016', 'certificado@1080', 'modeloCertificado@1176', 'garantia@1264', 'centroCusto@1328',
    'categoria@1432', 'categoriaVenda@1520', 'condicaoVenda@1620', 'estoque@1708', 'v7@1764', 'v30@1820', 'reposicao@1876', 'custo@1940',
    'catalogo@1996'])
  {
    const m = colunas({ dept: 'mala' })
    assert.deepEqual(m.estiloFixa('codigo'), { left: '216px', minWidth: '152px', width: '152px', maxWidth: '152px' })
    assert.deepEqual(m.estiloFixa('cor'), { left: '440px', minWidth: '240px', width: '240px', maxWidth: '240px' })
    assert.deepEqual(m.estiloFixa('comprimento'), { left: '792px', paddingLeft: '20px', minWidth: '96px', width: '96px', maxWidth: '96px' })
    assert.deepEqual(m.estiloFixa('largura'), { left: '888px', minWidth: '64px', width: '64px', maxWidth: '64px' })
  }

  // A linha de verdade (abertura do <tr> + a célula do nome) com as linhas do exemplo.
  const render = compilar(`<table class="tabela-padrao"><tbody>${abreLinha}${tdNome}</tr></tbody></table>`, 'linha-nome')
  const linhas = {
    celular: [
      { id: 'p1', sku: 'oc58', name: 'Oukitel C58 PRO 6.256 AVULSO' },
      { id: 'p2', sku: 'oc61', name: 'Oukitel C61 PRO-S155B 8.256 AVULSO' },
    ],
    eletro: [{ id: 'e1', sku: 'uaf001m1', name: 'Airfryer 4L vidro' }],
    mala: [{ id: 'm1', sku: 'abs12', name: 'Mala ABS 12 M1 Listrada bordo' }],
  }
  for (const [dept, produtos] of Object.entries(linhas)) {
    const m = colunas({ dept })
    // "Com e sem o mouse em cima": a linha é a mesma (nada aparece com o hover).
    const html = await renderizar(render, { filteredGridProducts: produtos, estiloFixa: m.estiloFixa })
    assert.equal((html.match(/<tr /g) || []).length, produtos.length, `${dept}: uma linha por produto`)
    assert.doesNotMatch(html, /<button|<svg|Comparar com preço real|real: |group|opacity-0|purple|cyan/, `${dept}: sem o olho`)
    for (const p of produtos) {
      assert.ok(html.includes(`<div class="text-xs whitespace-nowrap" title="${p.sku} — ${p.name}">${p.name}</div>`),
        `${dept}: ${p.sku} com o nome inteiro na dica numa linha sem corte`)
    }
    assert.ok(html.includes('style="left:0px;min-width:216px;width:216px;max-width:216px;"'), `${dept}: coluna com 216px`)
    assert.ok(html.includes('class="h-[34px] border-t" data-linha-grade'), `${dept}: linha de 34px`)
  }
  console.log('pricing-sem-olho: linha renderizada nos três departamentos ok')

  // ---------- 4) o SFC inteiro compila e não expõe mais nada do olho
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['Eye', 'toggleCompare', 'compareProductIds', 'actualPriceMap', 'competitorLoadingId', 'compareToast']) {
    assert.ok(!script.bindings[b], `${b} não existe mais`)
  }
  for (const b of ['Loader2', 'estiloFixa', 'handleGridKeyDown', 'conferirCelula', 'divergenciaDe']) {
    assert.ok(script.bindings[b], `${b} continua`)
  }
  console.log('pricing-sem-olho: ok')
}

principal().catch((e) => { console.error(e); process.exit(1) })
