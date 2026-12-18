// Run from apps/web: node tests/configuracoes-tema-tabelas.cjs
// M-242 (02/12/2026): Configurações no padrão das tabelas do tema (só visual).
// Tarefas e Faturas com .tabela-padrao (globals.css, base do tema M-235; Usuários e Permissões
// saíram de Configurações em 08/12/2026: são Cadastros › Usuários e Usuários grupos, conferidas em
// tests/cadastro-usuarios-grupos.cjs):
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
for (const rel of ['tarefas.vue', '../components/ContasTabela.vue', 'financeiro/contas.vue', 'configuracoes.vue']) {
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
  'tarefas.vue': '<table class="tabela-padrao w-full text-sm min-w-[900px]">',
  // M-727: Financeiro › Contas (Pagar e Receber, a mesma tabela).
  '../components/ContasTabela.vue': '<table class="tabela-padrao w-full text-sm min-w-[700px] border-collapse"',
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
    // M-559: em Tarefas a 1ª coluna virou a caixinha de seleção; o Responsável segue à esquerda com
    // o próprio text-left. M-575/M-727: na Contas, o mesmo com o Fornecedor/Cliente e a Observação.
    const longo = /^<th class="px-3 py-2 whitespace-nowrap text-left">(Tarefa|Observação|Detalhes)$/.test(th) ||
      (rel === 'tarefas.vue' && th === '<th class="px-3 py-2 whitespace-nowrap text-left">Responsável') ||
      (rel === '../components/ContasTabela.vue' && th.includes(":class=\"{ 'text-left': coluna.esquerda }\""))
    assert.doesNotMatch(longo ? th.replace('text-left', '') : th, /text-(left|right|center)|bg-|uppercase|tracking-|font-(medium|semibold|bold)|text-muted-foreground|text-xs/, `${rel}: ${th}`)
  }
  // O cabeçalho não quebra linha, como hoje: a classe comum põe white-space: normal direto no th
  // (vence o herdado do tr), então o whitespace-nowrap vai em cada th.
  const thead = t.split('<thead>')[1].split('</thead>')[0]
  assert.doesNotMatch(thead, /<tr class=/, `${rel}: tr do cabeçalho sem classe (nowrap no tr não vale mais)`)
  for (const th of thead.match(/<th\b[^>]*>/g)) assert.match(th, /\bwhitespace-nowrap\b/, `${rel}: ${th} sem quebra`)
  // Linhas: sem traço e hover próprios (o hover é o da classe comum, na cor do tema).
  for (const tr of linhasDoCorpo(t)) assert.doesNotMatch(tr, /hover:|border-t\b/, `${rel}: ${tr}`)
  // Células de dados: sem cinza, negrito, mono nem alinhamento à direita (tudo no centro).
  for (const td of celulasDoCorpo(t)) {
    if (/colspan/.test(td)) continue // linha-título de grupo e "nenhum …" ficam como estão
    if (/data-coluna="selecao"/.test(td)) continue // M-574/M-575: a caixinha da peça (no centro, como nas outras telas)
    assert.doesNotMatch(td, /text-right|text-center|text-muted-foreground|font-mono|font-medium|font-semibold|hover:bg-/, `${rel}: ${td}`)
  }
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

// Contas (M-727): Fornecedor/Cliente e Observação à esquerda (as quebras da Observação ficam);
// Valor sem mono e no centro; o Status (dias) saiu.
{
  const src = ler('../components/ContasTabela.vue')
  const lib = ler('../lib/financeiroContas.ts')
  assert.match(src, /aria-label="Seleção" data-coluna="selecao"><\/th>/)
  assert.match(lib, /\{ chave: 'agente', rotulo: ABAS\[tipo\]\.agente, esquerda: true \}/)
  // M-1102 (18/12/2026): a Observação virou "Histórico" (a chave fica), também à esquerda.
  assert.match(lib, /\{ chave: 'observacao', rotulo: 'Histórico', esquerda: true \}/)
  assert.match(lib, /\{ chave: 'valor', rotulo: 'Valor' \}/)
  assert.match(src, /v-for="coluna in colunasVisiveis"/)
  assert.match(src, /<template v-if="coluna\.chave === 'observacao'">\s*<span class="whitespace-pre-line">/)
  assert.doesNotMatch(src + lib, /statusOf|chave: 'status'|rotulo: 'Status'/, 'sem a coluna Status (dias)')
}

// Título da tela 22px/600, −0,55px (Configurações já vem do PageHeader).
assert.match(ler('financeiro/contas.vue'), /<h1 class="text-\[22px\] font-semibold tracking-\[-0\.55px\]">Contas<\/h1>/)
// 09/12/2026: Tarefas é a 3ª aba de Cadastros › Usuários; o título fica só para quem não é
// administrador (que não tem o topo de Cadastros).
assert.match(ler('tarefas.vue'), /<h1 v-if="!isAdmin" class="text-\[22px\] font-semibold tracking-\[-0\.55px\]">Tarefas<\/h1>/)
assert.match(ler('configuracoes.vue'), /<PageHeader title="/)

// Configurações: as seções são lista em pé (uma embaixo da outra, em qualquer largura): ficam como
// estão, já seguem a cor (bg-primary/10 text-primary). Não viram abas.
{
  const src = ler('configuracoes.vue')
  assert.match(src, /<nav class="space-y-1">\s*<button\s+v-for="s in sections" :key="s\.key"\s+class="w-full flex items-center gap-2\.5 rounded-lg px-3 h-9 text-sm font-medium transition-colors"\s+:class="active === s\.key \? 'bg-primary\/10 text-primary' : 'text-muted-foreground hover:bg-muted hover:text-foreground'"/)
  assert.doesNotMatch(src, /abas-padrao|aba-padrao|aba-ativa|tabela-padrao/)
}

// A fileira do RouteTabs nas duas telas (08/12/2026: uma só; a segunda, de Usuários › Permissões ›
// Tarefas, saiu com as duas telas): o desenho é do próprio RouteTabs (M-241); a página não põe nada
// em volta (sem fundo, borda, sublinhado nem classe própria) e não usa o `legado`.
{
  const rel = 'configuracoes.vue'
  assert.match(ler(rel), /<div class="space-y-[45]">\s*<RouteTabs :tabs="TABS_CONFIGURACOES" \/>/, rel)
  assert.deepEqual(ler(rel).match(/<RouteTabs\b[^>]*>/g), ['<RouteTabs :tabs="TABS_CONFIGURACOES" />'], rel)
  assert.doesNotMatch(ler(rel), /TABS_USUARIOS/, rel)
}
// 09/12/2026: Tarefas foi para Cadastros › Usuários (a fileira de dentro, no topo de Cadastros).
assert.deepEqual(ler('tarefas.vue').match(/<RouteTabs\b[^>]*>/g), ['<RouteTabs :tabs="TABS_USUARIOS" sub />'])
assert.match(ler('tarefas.vue'), /<CadastrosTopo v-if="isAdmin"><RouteTabs :tabs="TABS_USUARIOS" sub \/><\/CadastrosTopo>/)
// As telas de antes não existem mais (os endereços redirecionam: tests/cadastro-usuarios-grupos.cjs).
for (const rel of ['users/index.vue', 'permissoes.vue']) assert.equal(fs.existsSync(path.resolve(__dirname, '../pages', rel)), false, rel)
assert.doesNotMatch(ler('../components/ContasTabela.vue'), /RouteTabs|TABS_CONFIGURACOES/)
// M-805: a fileira aparece mesmo com uma aba (quem só vê o Consórcio).
assert.deepEqual(ler('financeiro/contas.vue').match(/<RouteTabs\b[^>]*>/g), ['<RouteTabs :tabs="TABS_CONTAS" mesmo-com-uma />'], 'M-727/M-805: Gerente | Consórcio | Pagar | Receber')

console.log('configuracoes-tema-tabelas: ok')
