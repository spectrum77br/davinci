// Run from apps/web: node tests/pricing-tema-padrao.cjs
// M-237 (02/12/2026): Tabela de Preços (Celular, Eletro e Mala × Tabela, Contas,
// Produtos, Tarefas e Resumo) e Faturamento no padrão do tema (classes do
// globals.css da base do tema, M-235): abas .abas-padrao/.aba-padrao/.aba-ativa;
// as 6 tabelas com .tabela-padrao (cabeçalho e linha com o mouse na cor do
// tema, células brancas com letra preta de 12px/400, sem linha vertical); filtro
// ligado cheio na cor do tema; azul fixo → primary. Só visual: confere o
// template e compila os 4 SFCs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const ler = (rel) => {
  const filename = path.resolve(__dirname, '..', rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], rel)
  return { filename, descriptor, tpl: descriptor.template.content, setup: descriptor.scriptSetup.content }
}
const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')
const tabelaDe = (texto, marca) => {
  const i = texto.indexOf(marca)
  assert.ok(i >= 0, marca)
  const ini = texto.indexOf('<table', i)
  return semComentarios(texto.slice(ini, texto.indexOf('</table>', ini)))
}
const corpoDe = (t) => t.slice(t.indexOf('<tbody'))
const cabDe = (t) => t.slice(t.indexOf('<thead'), t.indexOf('</thead>'))
const HOVERS_VELHOS = /hover:bg-muted\/20|hover:bg-accent\/30|group-hover\/linha:/
const LIGADO = "'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground'"
const LAYOUT_LIGADO = "filtroLayoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"

// ---------- Tabela de Preços ([tab].vue)
const tp = ler('pages/pricing/[tab].vue')
{
  const tpl = tp.tpl
  // 1) Abas: departamentos + Faturamento e sub-abas no padrão; sem o fundo em volta.
  const iDep = tpl.indexOf('Department pills')
  const dep = tpl.slice(iDep, tpl.indexOf('<!-- ============================================ Sub-tabs', iDep))
  assert.match(dep, /<div class="abas-padrao">/)
  // 04/12/2026: Tarefas e Resumo subiram para esta fileira, ao lado do Faturamento.
  assert.equal((dep.match(/class="aba-padrao"/g) || []).length, 4, 'departamentos, Faturamento, Tarefas e Resumo')
  assert.match(dep, /:class="!abaDeCima && department === d\.value \? 'aba-ativa' : ''"/)
  for (const aba of ['faturamento', 'tarefas', 'resumo']) {
    assert.match(dep, new RegExp(`:class="tab === '${aba}' \\? 'aba-ativa' : ''"`), aba)
  }
  assert.doesNotMatch(dep, /hover:bg-muted|rounded-md border px-3/, 'sem as classes próprias de antes')
  const iSub = tpl.indexOf('<!-- ============================================ Sub-tabs')
  const sub = tpl.slice(iSub, tpl.indexOf('<!-- ============================================ CONTAS', iSub))
  assert.match(sub, /<div v-if="!abaDeCima" class="abas-padrao">/)
  assert.match(sub, /class="aba-padrao"\s*:class="tab === t\.key \? 'aba-ativa' : ''"/)
  assert.doesNotMatch(sub, /bg-muted\/40|w-fit|shadow-sm|text-muted-foreground/, 'sem fundo em volta')
  // M-395 (03/12/2026): as abas só com o nome — sem ícone e sem contagem, nas duas fileiras.
  assert.doesNotMatch(sub, /<component|<span|data-contador-tarefas|totalTarefas/, 'sub-abas sem ícone e sem contador')
  assert.doesNotMatch(dep, /<component|<Coins|contas\)|accountsByDept/, 'categorias e Faturamento sem ícone e sem contagem')

  // 2) As 3 tabelas da página com .tabela-padrao; as de janela ficam como estão.
  const contas = tabelaDe(tpl, '<!-- ============================================ CONTAS')
  const produtos = tabelaDe(tpl, 'barra de filtros: busca + filtro de mídias')
  const grade = tabelaDe(tpl, '<!-- ============================================ TABELA DE PREÇOS (grid)')
  for (const [nome, t] of [['Contas', contas], ['Produtos', produtos], ['Tabela', grade]]) {
    assert.match(t, /^<table class="tabela-padrao /, `${nome}: .tabela-padrao`)
    assert.doesNotMatch(t, HOVERS_VELHOS, `${nome}: sem o hover próprio`)
    assert.doesNotMatch(t, /\bborder border-border\b|border-b border-border/, `${nome}: sem linha vertical`)
  }
  assert.equal((tpl.match(/<table class="tabela-padrao /g) || []).length, 3, 'só as 3 tabelas da página')
  assert.ok((tpl.match(/<table class="w-full text-xs">/g) || []).length >= 3, 'tabelas de janela sem a classe')

  // 3) Contas: as 2 fixas sem o realce próprio (o group/linha fica), letra sem cinza,
  //    % como texto simples (caixinha só ao clicar; a borda vermelha fica).
  const cc = corpoDe(contas)
  assert.match(cc, /<tr class="group\/linha border-t">/)
  assert.doesNotMatch(cabDe(contas), /text-muted-foreground/, 'marg/frete na letra do cabeçalho')
  assert.doesNotMatch(cc, /'text-muted-foreground': !equipesDaConta|class="ml-1 text-muted-foreground"|font-medium cursor-pointer/)
  assert.match(cc, /class="h-6 w-\[34px\] min-w-0 rounded border bg-transparent px-0\.5 text-center text-xs"/)
  assert.match(cc, /\? 'border-destructive ring-1 ring-destructive'\s*: anotacaoTravada\(acc, f\) \? 'border-transparent' : 'border-transparent focus:border-input'/)
  // Ads (abre a janela): texto simples como os outros %, sem caixinha nem fundo branco
  // (a linha com o mouse fica inteira); borda com o mouse no botão e caixinha só com a
  // janela aberta; o "%" sem cinza.
  assert.match(cc, /class="group\/ads flex w-full items-center justify-center gap-0\.5"/)
  assert.match(cc, /class="inline-flex h-6 w-\[34px\] items-center justify-center rounded border border-transparent bg-transparent text-xs group-hover\/ads:border-input group-data-\[state=open\]\/ads:border-input group-data-\[state=open\]\/ads:bg-background"/)
  assert.doesNotMatch(cc, /rounded border bg-background text-xs hover:bg-muted/, 'sem a caixinha branca do Ads')
  assert.doesNotMatch(cc, /<span class="text-xs text-muted-foreground">%<\/span>/)
  assert.match(cc, /'font-bold text-red-600 dark:text-red-400': ads && modoAds/, '(!) vermelho fica')
  assert.match(cc, /<tr v-if="showAddAcc" class="border-t bg-blue-50\/40 dark:bg-blue-900\/10">/, 'linha nova igual')

  // 4) Produtos: SKU, Produto e Descrição à esquerda; EAN no centro; sem cinza;
  //    Prioridade como texto (sem caixinha nem seta); moldura com raio de 4px.
  const cp = cabDe(produtos)
  assert.match(cp, /text-center px-2 py-2 text-\[11px\] font-semibold leading-\[14px\] min-w-\[100px\]">EAN</)
  assert.match(cp, /text-left px-2 py-2 text-\[11px\] font-semibold leading-\[14px\]">Descrição</)
  assert.match(cp, /<span v-if="kitNome\(k\)" class="block text-\[11px\] leading-\[14px\] whitespace-normal line-clamp-2">/)
  const cpo = corpoDe(produtos)
  assert.match(cpo, /class="h-\[33px\] whitespace-nowrap" :class="\{ 'opacity-50': !p\.is_active \}"/)
  assert.match(cpo, /class="px-2 py-1\.5 text-xs text-left cursor-pointer"\s*:class="\{ 'ring-2 ring-blue-500 ring-inset bg-background': isEditing\(p\.id, 'name'\)/)
  assert.match(cpo, /class="px-2 py-1\.5 text-xs text-left cursor-pointer"\s*:class="\{ 'ring-2 ring-blue-500 ring-inset bg-background': isEditing\(p\.id, 'description'\)/)
  assert.doesNotMatch(cpo, /'text-muted-foreground': !p\.certificacao|'text-muted-foreground': p\.(preco_catalogo|garantia_meses)|font-semibold text-amber-700|border-amber-400/)
  // M-296 (02/12/2026): a Prioridade virou texto só leitura (a prioridade do produto no
  // Estoque): saem o menu (a classe dele) e as 2 cores âmbar (select e texto).
  assert.doesNotMatch(cpo, /appearance-none text-xs border border-transparent rounded px-1 py-0\.5 bg-transparent text-center cursor-pointer/, 'sem o menu da Prioridade')
  assert.doesNotMatch(cpo, /p\.prioridade_estoque|text-amber-700 dark:text-amber-400/, 'sem o âmbar da Prioridade')
  assert.match(cpo, /<td class="px-1 py-1 text-center text-xs" data-celula-prioridade>/, 'Prioridade na letra das outras células')
  assert.match(cpo, /p\.certificacao\?\.fim \? certValidadeClasse\(p\.certificacao\) : ''/, 'vencido/vencendo continuam coloridos')
  assert.match(tpl, /<div class="border rounded overflow-auto max-h-\[calc\(100vh-320px\)\]">\s*<table class="tabela-padrao w-full text-sm border-collapse">\s*<thead class="sticky top-0 bg-muted z-10">/)
  assert.match(tpl, /:class="filtroMidias \? 'border-primary bg-primary font-medium text-primary-foreground' : 'bg-background text-foreground'"/, 'Mídias ligado cheio')

  // 5) Tabela: cabeçalho sem cor de plataforma, sem verde, "custo" preto, kits sem
  //    cinza; quebra entre palavras (sem nowrap; "…" para a palavra maior).
  const cg = cabDe(grade)
  assert.doesNotMatch(cg, /HeaderBg|bg-teal-50|dark:bg-teal-950|text-blue-700|text-muted-foreground|whitespace-nowrap|\btruncate\b/)
  // M-528 (06/12/2026): + o nome do grupo de colunas (Dimensões, Certificado) na 2ª linha.
  assert.equal((cg.match(/overflow-hidden text-ellipsis/g) || []).length, 4, 'grupo, grupo de colunas, conta e tipo')
  const cgo = corpoDe(grade)
  // M-291 (02/12/2026): a classe group saiu com o olho (só ele a usava); altura e linha iguais.
  assert.match(cgo, /class="h-\[34px\] border-t"\s*data-linha-grade/, 'linha de 34px com o traço de cima')
  assert.doesNotMatch(cgo, /bg-\[#f8fefd\]|colunaBg|font-bold text-foreground|'text-muted-foreground',/)
  // M-289 (02/12/2026): + Produto modelo, Categoria de venda e Condição de venda, com as classes da Condição.
  // M-528 (06/12/2026): + Código e as do cadastro (Dimensões, Certificado, Centro de custo, Categoria: um td só).
  assert.equal((cgo.match(/class="sticky bg-background px-1 py-1 text-center text-xs text-foreground z-10"/g) || []).length, 10,
    'Condição, Produto modelo, Categoria de venda, Condição de venda, Estoque, 7d, 30d, Reposição, Código e as do cadastro brancos, sem negrito')
  assert.match(cgo, /class="sticky bg-background text-blue-700 font-bold px-1 py-1 text-center text-xs z-10 cursor-pointer"/, 'valor azul do custo fica')
  assert.match(cgo, /'ring-2 ring-blue-500 ring-inset' : ''/, 'anel da célula selecionada fica')
  assert.match(cgo, /'bg-blue-100\/80': pushStates/, 'envio em andamento fica')
  assert.doesNotMatch(tp.setup, /function (platformBg|platformHeaderBg|colunaBg|colunaHeaderBg|grupoHeaderBg)\b/)

  // 6) Filtro ligado cheio (Contas: Plataforma, Contas, Equipes; Layout da Tabela);
  //    janelas (Margens do catálogo, Categoria do Ads) continuam com a borda.
  const barraContas = tpl.slice(tpl.indexOf('data-barra-contas'), tpl.indexOf('data-acao="excel-contas"'))
  assert.equal(barraContas.split(LIGADO).length - 1, 3)
  assert.doesNotMatch(barraContas, /border-blue-400|text-blue-700/)
  assert.ok(tpl.includes(LAYOUT_LIGADO), 'Layout da Tabela cheio')
  assert.equal((tpl.match(/'border-blue-400 font-medium'/g) || []).length, 2, 'só as das janelas')
  assert.doesNotMatch(tpl, /bg-blue-600|class="text-blue-700 hover:underline/)
  assert.equal((tpl.match(/bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground/g) || []).length, 2, 'Atualizar e Executar')
}

// ---------- Tarefas, Resumo e Faturamento
const pt = ler('components/PrecosTarefas.vue')
{
  const t = tabelaDe(pt.tpl, 'Visual da sub-aba Tabela de Preços')
  assert.match(t, /^<table class="tabela-padrao w-full text-xs border-collapse" data-tabela-tarefas>/)
  assert.doesNotMatch(t, HOVERS_VELHOS)
  assert.match(t, /:class="l\.nova \? 'bg-blue-50\/40 dark:bg-blue-900\/10' : ''"/, 'linha nova igual; sem hover')
  for (const c of ['plataformas\\.length', 'contas\\.length', 'vezes', 'cobrancaTipo']) {
    assert.match(t, new RegExp(`'text-muted-foreground': l\\.nova && !l\\.${c}`), `${c}: cinza só na linha nova`)
  }
  // 04/12/2026: + o filtro Departamento ▾ (as Tarefas mostram todos os departamentos).
  assert.equal(pt.tpl.split(LIGADO).length - 1, 3, 'Departamento, Plataforma e Contas')
  assert.doesNotMatch(pt.tpl, /border-blue-400|text-blue-700/)
}
const pr = ler('components/PrecosResumo.vue')
{
  const t = tabelaDe(pr.tpl, 'data-tabela-resumo')
  assert.match(t, /^<table class="tabela-padrao w-full min-w-\[1000px\] table-fixed text-xs border-collapse">/)
  assert.doesNotMatch(t, HOVERS_VELHOS)
  assert.match(t, /class="truncate text-muted-foreground" data-escreva-melhoria>Escreva a melhoria</, '"Escreva a melhoria" cinza fica')
  assert.equal(pr.tpl.split(LIGADO).length - 1, 5, 'Departamento (04/12/2026), Plataforma, Contas, Equipes e Data')
  assert.ok(pr.tpl.includes(LAYOUT_LIGADO), 'Layout do Resumo cheio')
  assert.doesNotMatch(pr.tpl, /border-blue-400|text-blue-700/)
}
const fp = ler('components/FaturamentoPainel.vue')
{
  const t = tabelaDe(fp.tpl, 'Tabela no padrão da aba Contas')
  assert.match(t, /^<table class="tabela-padrao w-full text-sm border-collapse">/)
  assert.match(fp.tpl, /<div class="border rounded overflow-auto max-h-\[calc\(100vh-240px\)\]" :aria-busy="loading" data-faturamento-tabela>/, 'uma moldura, raio 4px')
  assert.doesNotMatch(t, HOVERS_VELHOS)
  assert.doesNotMatch(t, /class="border border-border |border-b border-border|text-right|font-medium|whitespace-nowrap/, 'sem linha vertical, à direita nem negrito nas linhas')
  assert.match(t, /<tfoot v-if="linhasFiltradas\.length" class="sticky bottom-0 z-10 bg-background" data-total>\s*<tr class="h-\[33px\] font-semibold">/, 'Total branco em negrito')
  assert.match(t, /class="inline-block rounded border border-border bg-muted px-1\.5 py-0\.5 text-\[11px\] leading-none text-muted-foreground"/, 'selo do Tipo fica')
  assert.match(fp.setup, /if \(pct == null\) return ''\n\s*return pct < 0 \? 'text-red-600' : ''/, 'negativa vermelha; "—" preto')
  assert.match(fp.tpl, /class="btn btn-sm h-7 py-0 bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground"\s*data-acao="atualizar"/)
  assert.doesNotMatch(fp.tpl, /bg-blue-600|text-blue-700/)
}

// ---------- caixinhas dos menus da barra na cor do tema
for (const f of [tp, pt, pr, fp]) {
  assert.doesNotMatch(f.tpl, /type="checkbox"\s+class="size-4"|class="size-4"\s+:checked/, `${path.basename(f.filename)}: caixinha accent-primary`)
}

// ---------- os 4 SFCs compilam
for (const f of [tp, pt, pr, fp]) {
  const script = compileScript(f.descriptor, { id: 'tema', inlineTemplate: false })
  const out = compileTemplate({ source: f.tpl, filename: f.filename, id: 'tema', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], path.basename(f.filename))
}
console.log('pricing-tema-padrao: ok')
