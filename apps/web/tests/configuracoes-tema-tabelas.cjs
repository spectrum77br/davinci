// Run from apps/web: node tests/configuracoes-tema-tabelas.cjs
// M-242 (02/12/2026): Configurações no padrão das tabelas do tema (só visual).
// Usuários, Permissões, Tarefas e Faturas com .tabela-padrao (globals.css, base do tema M-235):
// cabeçalho e linha com o mouse na cor do tema, células 12px, colunas no centro e sem linha
// vertical; uma moldura só, a de fora (0,75px, raio 4px). Saem na origem as classes próprias que
// venciam as comuns. As seções de Configurações são lista em pé: ficam como estão (já seguem a
// cor). O RouteTabs (as duas fileiras) continua igual aqui: muda no pedido de Cadastros, NF e
// Jurídico (M-241); aqui só se confere que as páginas não desenham nada em volta dele.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '../pages', rel), 'utf8')

// Compila de verdade (parse + script + template), sem erro.
for (const rel of ['users/index.vue', 'permissoes.vue', 'tarefas.vue', 'faturas.vue', 'configuracoes.vue']) {
  const filename = path.resolve(__dirname, '../pages', rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], rel)
  const script = compileScript(descriptor, { id: rel })
  const tpl = compileTemplate({
    source: descriptor.template.content, filename, id: rel,
    compilerOptions: { bindingMetadata: script.bindings },
  })
  assert.deepEqual(tpl.errors, [], rel)
}

// A tabela principal de cada tela (do <div> da moldura ao </table>).
function tabela(src, marca) {
  const i = src.indexOf(marca)
  assert.ok(i >= 0, `achou a tabela: ${marca}`)
  const ini = src.lastIndexOf('<div', i)
  const fim = src.indexOf('</table>', i)
  return src.slice(ini, fim).replace(/<!--[\s\S]*?-->/g, '') // sem os comentários
}
const celulasDoCorpo = (t) => (t.split('<tbody>')[1] || '').match(/<td\b[^>]*>/g) || []
const linhasDoCorpo = (t) => (t.split('<tbody>')[1] || '').match(/<tr\b[\s\S]*?>/g) || []

const TELAS = {
  'users/index.vue': '<table class="tabela-padrao w-full text-sm min-w-[900px]">',
  'permissoes.vue': '<table class="tabela-padrao w-full">',
  'tarefas.vue': '<table class="tabela-padrao w-full text-sm min-w-[900px]">',
  'faturas.vue': '<table class="tabela-padrao w-full text-sm min-w-[700px] border-collapse">',
}

for (const [rel, marca] of Object.entries(TELAS)) {
  const src = ler(rel)
  const t = tabela(src, marca)
  // Moldura única, a de fora (0,75px, raio 4px); sem .table-card nem grade.
  assert.match(t, /^<div class="(hidden md:block )?rounded border-\[0\.75px\]( bg-card)? overflow-x-auto">/, `${rel}: moldura`)
  assert.doesNotMatch(t, /table-card|\[&_th\]:border|\[&_td\]:border|border-r\b|border-l\b|divide-x/, `${rel}: sem linha vertical nem .table-card`)
  // Cabeçalho sem fundo, letra ou alinhamento próprios (a cor e o 11px/700 vêm da classe comum);
  // à esquerda só o th dos textos compridos (Tarefa, Observação, Detalhes), como o corpo deles.
  assert.match(t, /<thead>/, `${rel}: <thead> sem classe`)
  for (const th of t.match(/<th\b[^>]*>[^<]*/g)) {
    // M-574: em Usuários o Nome continua à esquerda depois da coluna da caixinha (a classe comum
    // só põe à esquerda a 1ª coluna). M-559: em Tarefas a 1ª coluna virou a caixinha de seleção; o
    // Responsável segue à esquerda com o próprio text-left. M-575: em Faturas, o mesmo com o Serviço.
    const longo = /^<th class="px-3 py-2 whitespace-nowrap text-left">(Tarefa|Observação|Detalhes|Nome)$/.test(th) ||
      (rel === 'tarefas.vue' && th === '<th class="px-3 py-2 whitespace-nowrap text-left">Responsável') ||
      (rel === 'faturas.vue' && th === '<th class="px-3 py-2 whitespace-nowrap text-left">Serviço')
    assert.doesNotMatch(longo ? th.replace(' text-left', '') : th, /text-(left|right|center)|bg-|uppercase|tracking-|font-(medium|semibold|bold)|text-muted-foreground|text-xs/, `${rel}: ${th}`)
  }
  // O cabeçalho não quebra linha, como hoje: a classe comum põe white-space: normal direto no th
  // (vence o herdado do tr), então o whitespace-nowrap vai em cada th (Permissões nunca teve).
  const thead = t.split('<thead>')[1].split('</thead>')[0]
  assert.doesNotMatch(thead, /<tr class=/, `${rel}: tr do cabeçalho sem classe (nowrap no tr não vale mais)`)
  if (rel !== 'permissoes.vue') {
    for (const th of thead.match(/<th\b[^>]*>/g)) assert.match(th, /\bwhitespace-nowrap\b/, `${rel}: ${th} sem quebra`)
  }
  // Linhas: sem traço e hover próprios (o hover é o da classe comum, na cor do tema).
  for (const tr of linhasDoCorpo(t)) assert.doesNotMatch(tr, /hover:|border-t\b/, `${rel}: ${tr}`)
  // Células de dados: sem cinza, negrito, mono nem alinhamento à direita (tudo no centro).
  for (const td of celulasDoCorpo(t)) {
    if (/colspan/.test(td)) continue // linha-título de grupo e "nenhum …" ficam como estão
    if (/data-coluna="selecao"/.test(td)) continue // M-574/M-575: a caixinha da peça (no centro, como nas outras telas)
    assert.doesNotMatch(td, /text-right|text-center|text-muted-foreground|font-mono|font-medium|font-semibold|hover:bg-/, `${rel}: ${td}`)
  }
}

// Usuários: 1ª coluna (Nome) à esquerda pela classe comum; o resto no centro; selos ficam.
{
  const src = ler('users/index.vue')
  const t = tabela(src, TELAS['users/index.vue'])
  // M-574 (regra 18): sem a coluna Ações; a 1ª coluna é a da caixinha (cabeçalho vazio) e o Nome
  // segue à esquerda.
  assert.doesNotMatch(t, />Ações</)
  assert.match(t, /<th class="px-2 py-2 w-8 whitespace-nowrap" aria-label="Seleção" data-coluna="selecao"><\/th>\s*<th class="px-3 py-2 whitespace-nowrap text-left">Nome<\/th>/)
  assert.match(t, /<td class="px-2 py-1 text-center" data-coluna="selecao" @click\.stop>\s*<SelecaoLoteCaixa :selecao="selecao" :item="u" \/>\s*<\/td>\s*<td class="px-3 py-2 text-left">/)
  assert.match(t, /<td class="px-3 py-2 hidden lg:table-cell">\{\{ fmtDate\(u\.last_login_at\) \}\}<\/td>/, 'Último login preto, sem cinza')
  assert.match(t, /'border-green-500 text-green-400': u\.status === 'active'/, 'selo de Status fica')
  assert.match(t, /u\.role === 'admin' \? 'border-amber-400 text-amber-300' : ''/, 'selo de Role fica')
  // M-574: o link "permissões" saiu (levava à página da pessoa, a mesma do clique no nome).
  assert.doesNotMatch(src, />permissões<\/NuxtLink>/, 'sem o link "permissões"')
  // (fora a linha "nenhum usuário", que fica como está)
  assert.doesNotMatch(t.replace(/<tr v-if="!loading[\s\S]*?<\/tr>/, ''), /text-primary|text-muted-foreground/, 'nada cinza nem na cor do tema na tabela')
  // Campo na tabela (Threema, ao clicar no lápis): texto simples, sem caixinha; borda só no foco.
  // Faz o mesmo de antes (Enter/blur salvam, Esc fecha).
  assert.match(t, /<Input\s+v-if="editingThreema === u\.id"\s+v-model="threemaDraft"\s+class="h-7 w-28 text-xs text-center border-transparent bg-transparent focus:border-input"\s+placeholder="ex\. CDSA84BZ"\s+autofocus\s+:disabled="savingThreema"\s+@keydown\.enter="saveThreema\(u\)"\s+@keydown\.esc="editingThreema = null"\s+@blur="saveThreema\(u\)"\s+\/>/)
  // O cartão do celular não é tabela: só ganha a caixinha no canto (M-574).
  assert.match(src, /<SelecaoLoteCaixa :selecao="selecao" :item="u" canto \/>/)
}

// Permissões: a .table-card sai (o recuo dela vem para as células); a linha-título do grupo fica
// como era dentro dela; o link "editar usuários" segue na cor do tema.
{
  const src = ler('permissoes.vue')
  assert.doesNotMatch(src.replace(/<!--[\s\S]*?-->/g, ''), /table-card/, 'sem .table-card (fora dos comentários)')
  assert.equal((src.match(/<th class="px-3 py-2\.5">/g) || []).length, 5, 'recuo de hoje no cabeçalho')
  assert.equal((src.match(/<td class="px-3 py-2\.5( tabular-nums)?">/g) || []).length, 5, 'recuo de hoje nas células')
  assert.match(src, /<tr class="bg-muted\/40">\s*<td colspan="5" class="px-3 py-2\.5 text-sm uppercase tracking-\[0\.12em\] font-semibold text-muted-foreground border-b">/)
  assert.match(src, /class="text-xs text-primary inline-flex items-center hover:underline"/)
}

// Tarefas: Tarefa e Observação (textos compridos) à esquerda; a linha da tarefa feita segue
// apagada; a tabela da janela do Conector do Claude não muda.
{
  const src = ler('tarefas.vue')
  assert.match(src, /<td class="px-3 py-2 text-left">\{\{ t\.tarefa \}\}<\/td>/)
  assert.match(src, /<td class="px-3 py-2 text-left">\{\{ t\.observacao \|\| '—' \}\}<\/td>/)
  assert.match(src, /<th class="px-3 py-2 whitespace-nowrap text-left">Tarefa<\/th>/, 'cabeçalho Tarefa à esquerda, como o texto')
  assert.match(src, /<th class="px-3 py-2 whitespace-nowrap text-left">Observação<\/th>/, 'cabeçalho Observação à esquerda')
  assert.match(src, /class="cursor-pointer"\s*:class="\{ 'opacity-60': t\.data_conclusao \}"/)
  assert.match(src, /<div class="border rounded-md overflow-x-auto">\s*<table class="w-full text-sm">\s*<thead class="bg-muted\/40 text-left">/, 'tabela da janela igual')
  assert.match(src, /border-emerald-500\/60 bg-emerald-500\/15 text-emerald-700/, 'Concluída verde fica')
}

// Faturas: Serviço sem negrito, Valor sem mono e no centro; selos de Status ficam.
{
  const src = ler('faturas.vue')
  // M-575 (regra 18): a 1ª coluna é a da caixinha (cabeçalho vazio) e o Serviço segue à esquerda.
  assert.match(src, /<th class="px-2 py-2 w-8 whitespace-nowrap" aria-label="Seleção" data-coluna="selecao"><\/th>\s*<th class="px-3 py-2 whitespace-nowrap text-left">Serviço<\/th>/)
  assert.match(src, /<td class="px-2 py-1 text-center" data-coluna="selecao" @click\.stop>\s*<SelecaoLoteCaixa :selecao="selecao" :item="f" \/>\s*<\/td>\s*<td class="px-3 py-2 whitespace-nowrap text-left">\{\{ f\.servico \}\}<\/td>/)
  assert.match(src, /<td class="px-3 py-2 whitespace-nowrap">\{\{ fmtValor\(f\.valor\) \}\}<\/td>/)
  assert.match(src, /<th class="px-3 py-2 whitespace-nowrap">Valor<\/th>/)
  // Detalhes (uma linha por item) à esquerda, cabeçalho e célula: centralizada ficava serrilhada.
  assert.match(src, /<th class="px-3 py-2 whitespace-nowrap text-left">Detalhes<\/th>/)
  assert.match(src, /<td class="px-3 py-2 text-left align-top">\s*<template v-if="splitDetalhes\(f\.detalhes\)\.length">/)
  assert.match(src, /cls: 'border-red-500 text-red-500'/)
}

// Título da tela 22px/600, −0,55px (Configurações e Permissões já vêm do PageHeader).
for (const [rel, nome] of [['users/index.vue', 'Usuários'], ['tarefas.vue', 'Tarefas'], ['faturas.vue', 'Faturas']]) {
  assert.match(ler(rel), new RegExp(`<h1 class="text-\\[22px\\] font-semibold tracking-\\[-0\\.55px\\]">${nome}</h1>`), rel)
}
for (const rel of ['permissoes.vue', 'configuracoes.vue']) assert.match(ler(rel), /<PageHeader title="/, rel)

// Configurações: as seções são lista em pé (uma embaixo da outra, em qualquer largura): ficam como
// estão, já seguem a cor (bg-primary/10 text-primary). Não viram abas.
{
  const src = ler('configuracoes.vue')
  assert.match(src, /<nav class="space-y-1">\s*<button\s+v-for="s in sections" :key="s\.key"\s+class="w-full flex items-center gap-2\.5 rounded-lg px-3 h-9 text-sm font-medium transition-colors"\s+:class="active === s\.key \? 'bg-primary\/10 text-primary' : 'text-muted-foreground hover:bg-muted hover:text-foreground'"/)
  assert.doesNotMatch(src, /abas-padrao|aba-padrao|aba-ativa|tabela-padrao/)
}

// As fileiras do RouteTabs nas 5 telas: o desenho é do próprio RouteTabs (M-241); a página não
// põe nada em volta (sem fundo, borda, sublinhado nem classe própria) e não usa o `legado`.
for (const rel of ['users/index.vue', 'permissoes.vue', 'tarefas.vue']) {
  assert.match(ler(rel), /<div class="space-y-[45]">\s*<RouteTabs :tabs="TABS_CONFIGURACOES" \/>\s*<RouteTabs :tabs="TABS_USUARIOS" sub \/>/, rel)
}
for (const rel of ['faturas.vue', 'configuracoes.vue']) {
  assert.match(ler(rel), /<div class="space-y-[45]">\s*<RouteTabs :tabs="TABS_CONFIGURACOES" \/>/, rel)
}
for (const rel of ['users/index.vue', 'permissoes.vue', 'tarefas.vue', 'faturas.vue', 'configuracoes.vue']) {
  for (const tag of ler(rel).match(/<RouteTabs\b[^>]*>/g)) assert.match(tag, /^<RouteTabs :tabs="TABS_(CONFIGURACOES|USUARIOS)"( sub)? \/>$/, `${rel}: ${tag}`)
}

console.log('configuracoes-tema-tabelas: ok')
