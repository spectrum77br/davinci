// node tests/pricing-abas-sem-simbolo-m395.cjs — M-395 (03/12/2026, Prévia 86 aprovada pelo
// dono, foto 3; regra dele: "nao colocar simbolos na planilha"): Tabela de Preços com as duas
// fileiras de abas só com o nome.
//  - 1ª fileira: Gerente | Celular | Eletro | Faturamento | Mala (M-797, 11/12/2026: o Gerente primeiro e o resto
//    em A–Z; M-717: antes Tarefas), sem símbolo ou contagem;
//  - A segunda fileira mostra Vendas | Contas | Conferência nos departamentos
//    e Tarefas | Resumo na área de Tarefas (M-823, 12/12/2026: + Chamados). A matriz de permissões fica em
//    pricing-tarefas-subaba.cjs.
//  - o enquadramento não muda (esta tela é o modelo das outras): título em 80, abas em 127,5 e
//    177,5, barra em 227,5 — nos temas Amarelo e Azul (o tema só troca cor).
// Sem navegador: a conta das medidas sai das classes (Tailwind 3) e do globals.css.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
const semComentario = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const pagina = parse(ler('pages/pricing/[tab].vue'), { filename: 'pages/pricing/[tab].vue' })
assert.deepEqual(pagina.errors, [])
const tplBruto = pagina.descriptor.template.content
const setup = pagina.descriptor.scriptSetup.content

// ------------------------------------------------------------------ o código que só servia às abas saiu
assert.doesNotMatch(setup, /const DEPT_ICONS/, 'sem o DEPT_ICONS')
assert.doesNotMatch(setup, /icon: /, 'nem TABS nem DEPARTMENTS levam ícone')
assert.doesNotMatch(setup, /totalTarefas|carregarTotalTarefas/, 'sem o contador de Tarefas')
{
  const imp = setup.slice(setup.indexOf('import {'), setup.indexOf("} from 'lucide-vue-next'"))
  for (const n of ['Smartphone', 'Briefcase', 'Zap', 'DollarSign', 'Settings2', 'Upload', 'Coins', 'ListChecks', 'FileText']) {
    assert.doesNotMatch(imp, new RegExp(`\\b${n}\\b`), `${n} não é mais importado`)
  }
}
// O que alimenta a aba Contas fica. M-529 (06/12/2026): a sub-aba Produtos saiu, e com ela o productsByDept.
for (const nome of ['accountsByDept', 'accountsCurrent']) {
  assert.match(setup, new RegExp(`const ${nome} = computed\\(`), `${nome} fica`)
}
assert.doesNotMatch(setup, /const productsByDept\b/, 'sem o productsByDept (a sub-aba Produtos saiu)')

// ------------------------------------------------------------------ as duas fileiras
const tpl = semComentario(tplBruto)
assert.match(tpl, /^\s*<div class="space-y-4">\s*<PageHeader title="Vendas" \/>\s*<div class="abas-padrao">/,
  'raiz space-y-4, o título e a 1ª fileira logo embaixo (como antes)')
const i1 = tpl.indexOf('<div class="abas-padrao">')
const i2 = tpl.indexOf(`<div v-if="!abaDeCima" class="abas-padrao">`)
assert.ok(i1 > 0 && i2 > i1, 'as duas fileiras, nesta ordem')
const fileira1 = tpl.slice(i1, i2)
const fim2 = tpl.indexOf('</div>', i2) + '</div>'.length
const fileira2 = tpl.slice(i2, fim2)
const botoes = (f) => [...f.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)].map((m) => ({ attrs: m[1], corpo: m[2].trim() }))

const b1 = botoes(fileira1)
// M-717 (10/12/2026): o botão de cima virou "Gerente" (as sub-abas continuam Tarefas | Resumo).
assert.deepEqual(b1.map((b) => b.corpo), ['Gerente', 'Faturamento', '{{ a.rotulo }}'], '1ª fileira: só o nome, nesta ordem')
const b2 = botoes(fileira2)
assert.deepEqual(b2.map((b) => b.corpo), ['{{ t.label }}'], '2ª fileira: só o nome')
const iTarefas = tpl.indexOf('data-subabas-tarefas', fim2)
assert.ok(iTarefas > fim2, 'sub-abas da área de Tarefas')
const fimTarefas = tpl.indexOf('</div>', iTarefas) + '</div>'.length
const internas = botoes(tpl.slice(iTarefas, fimTarefas))
// M-823 (Eduardo 12/12/2026): + a sub-aba Chamados do Gerente (só o administrador).
assert.deepEqual(internas.map((b) => b.corpo), ['Tarefas', 'Resumo', 'Chamados'])
// M-956 (15/12/2026): a fileira do Faturamento (Comissão | Faturamento, A–Z), no mesmo padrão.
const iFaturamento = tpl.indexOf('data-subabas-faturamento', fimTarefas)
const fimFaturamento = tpl.indexOf('</div>', iFaturamento) + '</div>'.length
assert.match(tpl.slice(fimTarefas, fimFaturamento), /^\s*<div v-else-if="verComissao" class="abas-padrao" data-subabas-faturamento>/)
const doFaturamento = botoes(tpl.slice(iFaturamento, fimFaturamento))
assert.deepEqual(doFaturamento.map((b) => b.corpo), ['Comissão', 'Faturamento'])
for (const b of [...b1, ...b2, ...internas, ...doFaturamento]) {
  assert.match(b.attrs, /class="aba-padrao"/, 'abas no padrão do tema')
  assert.doesNotMatch(b.attrs, /\btitle=|:title=|aria-label|aria-description/, 'sem dica nem texto de leitor de tela')
  assert.doesNotMatch(b.corpo, /</, 'nenhum elemento dentro da aba (nem símbolo, nem contagem)')
}
// Quem vê, a aba acesa e o clique: os mesmos de antes.
// (04/12/2026: quem só tem a Conferência também escolhe o departamento dela; com o Faturamento,
// as Tarefas ou o Resumo abertos nenhum departamento fica aceso.)
// M-797: o Gerente primeiro; depois um v-for só (abasDeCimaAZ) com os departamentos e o Faturamento em A–Z.
assert.match(fileira1, /<template v-for="a in abasDeCimaAZ" :key="a\.chave">\s*<button\s+v-if="a\.faturamento"/)
assert.match(setup, /if \(podePrecos\.value \|\| podeConferencia\.value\) \{\s*for \(const d of DEPARTMENTS\.value\)/)
assert.match(b1[2].attrs, /v-else[\s\S]*:class="!abaDeCima && department === a\.departamento \? 'aba-ativa' : ''"\s*@click="department = a\.departamento"/)
assert.match(b1[1].attrs, /v-if="a\.faturamento"[\s\S]*data-botao-faturamento\s*@click="tab !== 'faturamento' && setTab\('faturamento'\)"/)
assert.match(b1[0].attrs, /v-if="verTarefas \|\| verResumo"[\s\S]*data-botao-tarefas/)
assert.match(internas[0].attrs, /data-subaba-tarefas/)
assert.match(internas[1].attrs, /data-botao-resumo/)
assert.match(internas[2].attrs, /v-if="verChamados"[\s\S]*data-subaba-chamados/)
// A 2ª fileira: os nomes saem do TABS, na ordem.
{
  const corpo = setup.slice(setup.indexOf('const TABS:'), setup.indexOf('\n]', setup.indexOf('const TABS:')))
  // M-529 (06/12/2026): a sub-aba Produtos saiu.
  assert.deepEqual([...corpo.matchAll(/label: '([^']+)'/g)].map((m) => m[1]), ['Vendas', 'Contas', 'Ads'],
    '2ª fileira: Vendas | Contas | Conferência')
}
assert.match(fileira2, /<button\s+v-for="t in abasVisiveis"/)
assert.match(b2[0].attrs, /:class="tab === t\.key \? 'aba-ativa' : ''"\s*@click="setTab\(t\.key\)"/)
// Logo depois da 2ª fileira vêm as seções (nada novo no meio).
assert.match(tpl.slice(fimFaturamento), /^\s*<section v-if="tab === 'contas'" class="space-y-3">/)

// ------------------------------------------------------------------ medidas (janela larga, 2133)
const css = ler('assets/css/globals.css')
const corpoAba = css.slice(css.indexOf('  .aba-padrao {'), css.indexOf('}', css.indexOf('  .aba-padrao {')))
const alturaAba = Number((corpoAba.match(/\bheight: (\d+)px;/) || [])[1])
assert.equal(alturaAba, 34, '.aba-padrao com 34px (altura fixa: sem o símbolo a aba só fica mais estreita)')
const ph = parse(ler('components/PageHeader.vue')).descriptor.template.content
assert.match(ph, /class="page-header flex flex-wrap items-end gap-3 mb-4 sm:mb-5"/)
assert.match(ph, /class="page-header-title text-xl sm:text-\[22px\] font-semibold tracking-tight leading-tight"/)

// Os temas Amarelo e Azul só trocam cor: nada de altura, recuo, letra ou borda.
for (const tema of ['amarelo', 'azul']) {
  for (const sel of [`[data-tema="${tema}"] {`, `[data-tema="${tema}"] .dark {`]) {
    const ini = css.indexOf(sel)
    assert.ok(ini >= 0, sel)
    const bloco = css.slice(ini + sel.length, css.indexOf('}', ini))
    const props = [...bloco.matchAll(/^\s*([a-z-]+)\s*:/gm)].map((m) => m[1])
    assert.ok(props.length > 0 && props.every((p) => p.startsWith('--')), `${sel} só variáveis de cor`)
  }
  assert.doesNotMatch(css, new RegExp(`\\[data-tema="${tema}"\\][^{]*\\.aba-`), `tema ${tema} não mexe nas abas`)
}

{
  const linha = 22 * 1.25 // título 22px, leading-tight
  const espacoRaiz = 16 // space-y-4
  const baixoTitulo = 20 // sm:mb-5 do PageHeader (colapsa com o space-y-4)
  const topoTitulo = 80
  const topoAbas1 = topoTitulo + linha + Math.max(baixoTitulo, espacoRaiz)
  const topoAbas2 = topoAbas1 + alturaAba + espacoRaiz
  const topoBarra = topoAbas2 + alturaAba + espacoRaiz
  assert.equal(topoAbas1, 127.5, '1ª fileira em 127,5')
  assert.equal(topoAbas2, 177.5, '2ª fileira em 177,5')
  assert.equal(topoBarra, 227.5, 'barra em 227,5')
}
// A barra da Tabela é o primeiro bloco da seção, como antes (a tabela segue em 268,5).
assert.match(tpl, /<section v-else-if="tab === 'tabela'" class="space-y-3">\s*<div class="flex flex-wrap items-center gap-2">/)

console.log('pricing-abas-sem-simbolo-m395: ok')
