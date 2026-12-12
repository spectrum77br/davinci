// node tests/marketing-enquadramento-m394-sfc.cjs — M-394 (03/12/2026, Prévia 86 aprovada pelo
// dono, fotos 2, 7 e 8): Marketing no enquadramento da Tabela de Preços.
//  - título só "Marketing" pelo PageHeader (22px/600, linha 27,5px, −0,55px), sem símbolo;
//  - as abas só com o nome (sem símbolo e sem contagem), em A–Z depois do Gerente (M-796, 11/12/2026;
//    o Gerente tem as travas dele em marketing-gerente-m722.cjs), cada uma com a
//    permissão de antes e abrindo o mesmo conteúdo de antes. Desde 04/12/2026 são quatro: a
//    Conferência virou sub-aba da Tabela de Preços (tests/pricing-conferencia-sfc.cjs);
//  - a mesma raiz da Tabela de Preços (space-y-4): título em 80, abas em 127,5 e o conteúdo da
//    aba em 177,5 (20px do título às abas, 16px das abas ao conteúdo);
//  - nenhum dos componentes põe folga em cima do seu primeiro bloco (Criativos e Roteiros: os
//    campos de arquivo escondidos têm o atributo `hidden`, que o space-y-3 pula). A
//    Conferência segue na conta: na Tabela de Preços ela também é o primeiro bloco da aba.
// Sem navegador: a conta das medidas sai das classes (Tailwind 3) e do globals.css.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
const sfc = (rel) => parse(ler(rel), { filename: rel }).descriptor
const semComentario = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
function renderDe(rel, source) {
  const c = compileTemplate({ source, filename: rel, id: path.basename(rel, '.vue') + '-m394' })
  assert.deepEqual(c.errors, [], `${rel}: template compila`)
  const mod = {}
  new Function('exports', 'require', transpile(c.code))(mod, require)
  return mod.render
}

// M-796: depois do Gerente (que fica de fora daqui), em A–Z.
const ABAS = [
  ['criativos', 'Criativos', 'canCriativos'],
  ['desempenho', 'Desempenho', 'canCriativos'],
  ['lives', 'Lives', 'canLives'],
  ['roteiros', 'Roteiros', 'canCriativos'],
]

// ------------------------------------------------------------------ código da página
const pagina = sfc('pages/marketing.vue')
const tpl = semComentario(pagina.template.content)
const script = pagina.scriptSetup.content
assert.ok(!script.includes('lucide-vue-next'), 'sem os ícones importados (só serviam aos símbolos)')
for (const icone of ['BarChart3', 'ClipboardCheck', 'Clapperboard', 'NotebookPen', 'TrendingUp', 'Radio']) {
  assert.ok(!tpl.includes(`<${icone}`), `sem o símbolo ${icone}`)
}
assert.ok(!tpl.includes('<h1'), 'título pelo PageHeader, não escrito na página')

// Mesma raiz e mesmo cabeçalho da Tabela de Preços.
const precos = semComentario(sfc('pages/pricing/[tab].vue').template.content)
assert.match(precos, /^\s*<div class="space-y-4">\s*<PageHeader title="Vendas" \/>/, 'molde: a tela Vendas')
assert.match(tpl, /^\s*<div class="space-y-4">\s*<PageHeader title="Marketing" \/>\s*<div v-if="canCriativos \|\| canLives" class="flex max-w-full">\s*<div class="abas-padrao">/,
  'raiz space-y-4, título sem description e as abas logo embaixo, sem margem própria')

// A fileira: só os quatro botões, só com o nome (sem componente dentro e sem contagem).
const iAbas = tpl.indexOf('<div class="abas-padrao">')
const fileira = tpl.slice(iAbas, tpl.indexOf('</div>', iAbas))
const botoes = [...fileira.matchAll(/<button v-if="(\w+)"\s+class="aba-padrao"\s+:class="aba === '(\w+)' && 'aba-ativa'"\s+@click="aba = '(\w+)'">\s*([^<]*?)\s*<\/button>/g)]
assert.deepEqual(botoes.map((m) => [m[2], m[4], m[1]]), ABAS.map(([a, nome, perm]) => [a, nome, perm]), 'as quatro abas (fora o Gerente), em A–Z, só com o nome e a permissão de antes')
assert.ok(botoes.every((m) => m[2] === m[3]), 'cada botão abre a própria aba')
assert.ok(!/<[A-Z]|\{\{/.test(fileira), 'nenhum símbolo nem contagem dentro das abas')
assert.ok(!/canConferencia|MarketingConferencia|Confer[êe]ncia<|'conferencia'/.test(tpl) && !script.includes('canConferencia'),
  'a Conferência não é mais aba daqui (é a sub-aba da Tabela de Preços)')

// ------------------------------------------------------------------ medidas (janela larga)
{
  const ph = sfc('components/PageHeader.vue').template.content
  assert.match(ph, /class="page-header flex flex-wrap items-end gap-3 mb-4 sm:mb-5"/, 'PageHeader: 20px embaixo (16px no celular)')
  assert.match(ph, /class="page-header-title text-xl sm:text-\[22px\] font-semibold tracking-tight leading-tight"/, 'PageHeader: 22px/600, leading-tight, tracking-tight')
  const css = ler('assets/css/globals.css')
  const corpoAba = css.slice(css.indexOf('  .aba-padrao {'), css.indexOf('}', css.indexOf('  .aba-padrao {')))
  const alturaAba = Number((corpoAba.match(/\bheight: (\d+)px;/) || [])[1])
  assert.equal(alturaAba, 34, '.aba-padrao com 34px')
  assert.match(corpoAba, /font-size: 14px;[\s\S]*font-weight: 400;/, 'abas 14px/400')
  assert.match(corpoAba, /border-radius: 8px;/, 'abas com raio 8px')

  const fonte = 22
  const linha = fonte * 1.25 // leading-tight
  assert.equal(linha, 27.5, 'linha do título 27,5px')
  assert.equal(Number((fonte * -0.025).toFixed(2)), -0.55, 'espaçamento −0,55px (tracking-tight)')
  const espacoRaiz = 16 // space-y-4
  const baixoTitulo = 20 // sm:mb-5 do PageHeader; colapsa com os 16px do space-y-4 (raiz é bloco)
  const topoTitulo = 80 // o mesmo da Tabela de Preços (mesmo layout, mesma raiz)
  const topoAbas = topoTitulo + linha + Math.max(baixoTitulo, espacoRaiz)
  assert.equal(topoAbas, 127.5, 'abas em 127,5')
  assert.equal(topoAbas + alturaAba + espacoRaiz, 177.5, 'conteúdo da aba em 177,5')
}

// ------------------------------------------------------------------ os componentes
// Nada de folga em cima do primeiro bloco visível: a raiz sem margem/recuo de cima, e o que vem
// antes dele (campos de arquivo escondidos) com o atributo `hidden` (o space-y pula [hidden]).
{
  const attr = (n, nome) => n.props.find((p) => p.type === 6 && p.name === nome)
  const classe = (n) => (attr(n, 'class') && attr(n, 'class').value ? attr(n, 'class').value.content : '')
  const folgaCima = /(^|\s)(m|p)(t|y)?-\S+/
  for (const nome of ['Conferencia', 'Criativos', 'Roteiros', 'Desempenho', 'Lives']) {
    const rel = `components/Marketing${nome}.vue`
    const raiz = sfc(rel).template.ast.children.find((n) => n.type === 1)
    assert.ok(raiz, `${rel}: tem raiz`)
    assert.ok(!folgaCima.test(classe(raiz)), `${rel}: raiz sem margem/recuo em cima (${classe(raiz)})`)
    const filhos = raiz.children.filter((n) => n.type === 1)
    const i = filhos.findIndex((n) => !attr(n, 'hidden'))
    assert.ok(i >= 0, `${rel}: tem bloco visível`)
    for (const f of filhos.slice(0, i)) {
      assert.equal(f.tag, 'input', `${rel}: antes do primeiro bloco, só campo de arquivo escondido`)
      assert.match(classe(f), /(^|\s)hidden(\s|$)/, `${rel}: campo escondido segue com a classe hidden`)
    }
    assert.ok(!/(^|\s)(m|p)(t|y)?-\S+/.test(classe(filhos[i])), `${rel}: primeiro bloco sem margem/recuo em cima`)
  }
  // Conferência (agora dentro da Tabela de Preços, M-425): as duas fileiras de abas são do
  // PrecosConferencia, a 50px uma da outra (34px + 16px); embaixo, a barra Layout | Excel | Atualizar (M-427).
  const conf = semComentario(sfc('components/MarketingConferencia.vue').template.content)
  assert.match(conf, /^\s*<div class="min-w-0 space-y-3">\s*<div class="flex flex-wrap items-center gap-2" data-barra-conferencia>/,
    'Conferência: a barra primeiro')
  const precosConf = semComentario(sfc('components/PrecosConferencia.vue').template.content)
  assert.match(precosConf, /^\s*<div class="min-w-0 space-y-4" data-conferencia-precos>/, 'Conferência da Tabela de Preços: raiz sem folga em cima')
}

// ------------------------------------------------------------------ tela renderizada
;(async () => {
  const renderPagina = renderDe('pages/marketing.vue', pagina.template.content)
  const renderCabecalho = renderDe('components/PageHeader.vue', sfc('components/PageHeader.vue').template.content)
  const PageHeader = { props: { title: String, description: String, resource: String }, render: renderCabecalho }
  const stub = (aba) => ({ inheritAttrs: false, render: () => Vue.h('section', { 'data-aba': aba }) })
  const renderizar = async (aba, perms) => {
    const app = Vue.createSSRApp({
      setup: () => ({ aba, focoRoteiro: null, abrirRoteiro: () => {}, canCriativos: false, canLives: false, ...perms }),
      render: renderPagina,
    })
    app.config.warnHandler = () => {}
    app.component('PageHeader', PageHeader)
    app.component('MarketingCriativos', stub('criativos'))
    app.component('MarketingRoteiros', stub('roteiros'))
    app.component('MarketingDesempenho', stub('desempenho'))
    app.component('MarketingLives', stub('lives'))
    return renderToString(app)
  }
  const todas = { canCriativos: true, canLives: true }
  for (const [a, nome] of ABAS) {
    const html = semComentario(await renderizar(a, todas))
    assert.ok(!html.includes('<svg'), `${a}: título e abas sem svg`)
    const h1 = [...html.matchAll(/<h1 class="([^"]*)">([^<]*)<\/h1>/g)]
    assert.equal(h1.length, 1, `${a}: um título`)
    assert.equal(h1[0][2], 'Marketing', `${a}: título só "Marketing"`)
    assert.match(h1[0][1], /sm:text-\[22px\] font-semibold tracking-tight leading-tight/)
    assert.ok(!html.includes('page-header-description'), `${a}: sem a linha de descrição`)
    const nomes = [...html.matchAll(/<button class="([^"]*)">([^<]*)<\/button>/g)]
    assert.deepEqual(nomes.map((m) => m[2].trim()), ABAS.map((x) => x[1]), `${a}: as quatro abas, só o nome`)
    assert.deepEqual(nomes.filter((m) => m[1].split(' ').includes('aba-ativa')).map((m) => m[2].trim()), [nome], `${a}: a aberta marcada`)
    assert.deepEqual([...html.matchAll(/data-aba="(\w+)"/g)].map((m) => m[1]), [a], `${a}: abre o mesmo conteúdo de antes`)
  }
  // Quem vê cada aba segue igual.
  const so = async (aba, perms) => [...semComentario(await renderizar(aba, perms)).matchAll(/<button class="[^"]*">([^<]*)<\/button>/g)].map((m) => m[1].trim())
  assert.deepEqual(await so('criativos', { canCriativos: true, canLives: true }), ['Criativos', 'Desempenho', 'Lives', 'Roteiros'])
  // Com o Gerente (botão com data-aba-gerente): ele primeiro.
  const comGerente = semComentario(await renderizar('criativos', { canCriativos: true, canLives: true, canGerente: true }))
  assert.deepEqual([...comGerente.matchAll(/<button class="[^"]*"[^>]*>([^<]*)<\/button>/g)].map((m) => m[1].trim()), ['Gerente', 'Criativos', 'Desempenho', 'Lives', 'Roteiros'])
  assert.deepEqual(await so('lives', { canLives: true }), ['Lives'])
  console.log('marketing-enquadramento-m394: ok')
})().catch((e) => { console.error(e); process.exit(1) })
