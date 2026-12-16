// Run from apps/web: node tests/pricing-contas-equipe.cjs
// Coluna "Equipe" e filtros da aba Contas (03/11/2026; M-9, 18/11/2026: a
// coluna mostrava só o número e os filtros Plataforma ▾ e Equipe ▾ viraram
// caixas de marcar; M-929, 15/12/2026: a coluna, o filtro e o Excel mostram o
// Nome de Cadastros › Venda › Equipe, em A–Z): executa os helpers reais da página e confere o template.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const names = ['alternarNaLista', 'equipesDaConta', 'rotuloEquipes', 'chavesEquipe',
  'passaFiltroEquipe', 'opcoesEquipe']
const selected = names.map((name) => {
  const node = source.statements.find((candidate) =>
    ts.isFunctionDeclaration(candidate) && candidate.name?.text === name)
  assert.ok(node, `real page helper ${name} exists`)
  return node.getText(source)
})
const semEquipe = source.statements.find((s) => ts.isVariableStatement(s)
  && s.declarationList.declarations.some((d) => d.name.getText(source) === 'SEM_EQUIPE'))
assert.ok(semEquipe, 'SEM_EQUIPE exists')
const compiled = ts.transpileModule([semEquipe.getText(source), ...selected].join('\n'), {
  compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true,
})
assert.deepEqual(compiled.diagnostics, [])
const { alternarNaLista, rotuloEquipes, passaFiltroEquipe, opcoesEquipe } = new Function(
  `${compiled.outputText}\nreturn { alternarNaLista, rotuloEquipes, passaFiltroEquipe, opcoesEquipe }`)()

// O nome vem da API como está no cadastro (routers/pricing.py, _rotulo_equipe).
const um = { equipes: [{ numero: 101, nome: 'Equipe 1' }] }
const dois = { equipes: [{ numero: 102, nome: 'Equipe 2' }] }
const duas = { equipes: [{ numero: 101, nome: 'Equipe 1' }, { numero: 102, nome: 'Equipe 2' }] }
const sem = { equipes: [] }
const antiga = {} // resposta sem o campo (API de antes): sem equipe, sem quebrar
const outroNome = { equipes: [{ numero: 104, nome: 'Londres' }] }

const comNomes = (...pares) => ({ equipes: pares.map(([numero, nome]) => ({ numero, nome })) })

// 1) Coluna: o Nome do cadastro, como vem (M-929; antes, o "Equipe " era cortado).
assert.equal(rotuloEquipes(dois), 'Equipe 2')
assert.equal(rotuloEquipes(duas), 'Equipe 1 / Equipe 2')
assert.equal(rotuloEquipes(sem), '—')
assert.equal(rotuloEquipes(antiga), '—')
assert.equal(rotuloEquipes(outroNome), 'Londres')
// Conta de duas equipes em A–Z, com o número pelo valor; a lista da conta não muda de ordem.
assert.equal(rotuloEquipes(comNomes([101, 'Londres'], [102, 'Israel'])), 'Israel / Londres')
const dezEDois = comNomes([102, 'Equipe 10'], [110, 'Equipe 2'])
assert.equal(rotuloEquipes(dezEDois), 'Equipe 2 / Equipe 10')
assert.deepEqual(dezEDois.equipes.map((e) => e.numero), [102, 110])

// 2) Caixas de marcar: a lista guarda o que está DESMARCADO.
assert.deepEqual(alternarNaLista([], '101'), ['101'])
assert.deepEqual(alternarNaLista(['101', 'sem'], '101'), ['sem'])

for (const conta of [um, dois, duas, sem, antiga]) assert.equal(passaFiltroEquipe(conta, []), true, 'tudo marcado = todas')
assert.equal(passaFiltroEquipe(dois, ['102']), false)
assert.equal(passaFiltroEquipe(um, ['102']), true)
assert.equal(passaFiltroEquipe(duas, ['102']), true, 'conta de duas equipes aparece por qualquer uma marcada')
assert.equal(passaFiltroEquipe(duas, ['101', '102']), false)
assert.equal(passaFiltroEquipe(sem, ['sem']), false)
assert.equal(passaFiltroEquipe(antiga, ['sem']), false)
assert.equal(passaFiltroEquipe(dois, ['sem']), true)
assert.equal(passaFiltroEquipe(sem, ['101', '102']), true)

// 3) Opções: os nomes em A–Z (o valor é o código) e "Sem equipe" no fim, se houver conta sem.
assert.deepEqual(opcoesEquipe([dois, sem, um]), [
  { valor: '101', rotulo: 'Equipe 1' },
  { valor: '102', rotulo: 'Equipe 2' },
  { valor: 'sem', rotulo: 'Sem equipe' },
])
assert.deepEqual(opcoesEquipe([dois, duas]), [{ valor: '101', rotulo: 'Equipe 1' }, { valor: '102', rotulo: 'Equipe 2' }])
assert.deepEqual(opcoesEquipe([dois]), [{ valor: '102', rotulo: 'Equipe 2' }])
assert.deepEqual(opcoesEquipe([comNomes([110, 'Equipe 10']), dois]).map((o) => o.rotulo), ['Equipe 2', 'Equipe 10'])
assert.deepEqual(opcoesEquipe([comNomes([101, 'Londres']), sem, dois]), [
  { valor: '102', rotulo: 'Equipe 2' },
  { valor: '101', rotulo: 'Londres' },
  { valor: 'sem', rotulo: 'Sem equipe' },
])
// Só aparece com mais de uma opção (ou com uma opção desta aba desmarcada).
assert.match(setup, /const mostrarFiltroEquipe = computed\(\(\) => \{\s*const opcoes = equipesPresentesNoDept\.value\s*return opcoes\.length > 1 \|\| opcoes\.some\(\(o\) => contasEquipesDesmarcadas\.value\.includes\(o\.valor\)\)/)
// Ao recarregar, tudo marcado: as listas começam vazias (não ficam salvas).
assert.match(setup, /const contasPlataformasDesmarcadas = ref<string\[\]>\(\[\]\)/)
assert.match(setup, /const contasEquipesDesmarcadas = ref<string\[\]>\(\[\]\)/)
assert.doesNotMatch(setup, /contasPlataformasDesmarcadas[^\n]*localStorage|localStorage[^\n]*contasEquipesDesmarcadas/)
assert.match(setup, /if \(pd\.includes\(a\.platform\)\) return false\s*\n\s*if \(!passaFiltroEquipe\(a, ed\)\) return false/)

// 4) Template: a coluna fica entre Catálogo ML e Kit, no cabeçalho, na linha
// de cada conta e na linha de adicionar conta.
const tpl = descriptor.template.content
const contas = tpl.slice(tpl.indexOf("tab === 'contas'"), tpl.indexOf("tab === 'tabela'")) // M-529: a seção da sub-aba Produtos (que vinha depois) saiu; a de Vendas é a seguinte
const cab = contas.slice(0, contas.indexOf('</thead>'))
const ths = [...cab.matchAll(/<th[\s\S]*?>([^<]*)<\/th>/g)].map((m) => m[1].trim())
const iKit = ths.indexOf('Kit')
assert.ok(iKit > 0, 'Kit header exists')
assert.equal(ths[iKit - 1], 'Equipe')
assert.equal(ths[iKit - 2], 'Salvado') // M-586: logo depois do Catálogo ML
assert.equal(ths[iKit - 3], 'Catálogo ML')
const linha = contas.slice(contas.indexOf('<!-- Catálogo ML (M-54'))
assert.ok(linha.indexOf('data-coluna-equipe') < linha.indexOf('<!-- kit -->'),
  'equipe cell comes right before the kit cell')
assert.match(linha, /data-coluna-equipe\s*>\{\{ rotuloEquipes\(acc\) \}\}<\/td>/)
// M-477 (04/12/2026): cabeçalho, linha de adicionar e linhas das contas pela mesma lista
// (o alinhamento, com a tela montada, em pricing-contas-ordem-colunas.cjs).
assert.equal((contas.match(/<template v-for="col in colunasContasNaTela" :key="col\.chave">/g) || []).length, 3,
  'add-account row keeps the columns aligned')
assert.match(contas, /newAcc\.kit_number[\s\S]*?<td v-else class="[^"]*">—<\/td>\s*<\/template>/)

// 5) Cabeçalho no formato da Tabela de Preços: 11px, peso 600, linha 14px;
// centralizado, menos Plataforma, Conta e Obs (à esquerda; M-52).
const abreTh = [...cab.matchAll(/<th\b[^>]*>/g)].map((m) => m[0])
assert.ok(abreTh.length >= 9, 'achou os cabeçalhos da aba Contas')
for (const th of abreTh) {
  assert.match(th, /text-\[11px\] font-semibold leading-\[14px\]/, `formato do cabeçalho: ${th.slice(0, 80)}`)
  assert.doesNotMatch(th, /font-medium/)
}
const aEsquerda = abreTh.filter((th) => /\btext-left\b/.test(th))
assert.equal(aEsquerda.length, 3, 'só Plataforma, Conta e Obs à esquerda')
assert.match(cab, /text-left[^>]*>Plataforma<\/th>\s*<th[^>]*text-left[^>]*>Conta<\/th>/)
assert.doesNotMatch(cab, />(Nome|Tipo ML)<\/th>/)
assert.ok(aEsquerda.some((th) => th.includes('v-for="f in col.campos"')), 'Obs à esquerda')
for (const th of abreTh.filter((t) => !/\btext-left\b/.test(t))) assert.match(th, /\btext-center\b/)
// O `v-for` das anotações vale por 6 colunas (7 com a Margem mínima do ADM,
// M-85): o alinhamento de cada uma sai da expressão do :class (revisão
// M-7..M-12: o Ads ficava à esquerda).
const campos = new Function(`${ts.transpileModule(source.statements.find((s) => ts.isVariableStatement(s)
  && s.declarationList.declarations.some((d) => d.name.getText(source) === 'STORE_NOTE_FIELDS')).getText(source),
{ compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText}\nreturn STORE_NOTE_FIELDS`)()
const thNotas = abreTh.find((th) => th.includes('v-for="f in col.campos"'))
const classeNota = new Function('f', `return ${/:class="([^"]*)"/.exec(thNotas)[1]}`)
const alinhamento = Object.fromEntries(campos.map((f) => [f.key, /\btext-left\b/.test(classeNota(f)) ? 'esquerda' : 'centro']))
assert.deepEqual(alinhamento, {
  afiliado_pct: 'centro', desconto_pct: 'centro', ads: 'centro', custo_total_pct: 'centro',
  margem_minima_pct: 'centro', observation: 'esquerda',
}, 'das anotações, só Obs à esquerda')
for (const f of campos) assert.match(classeNota(f), /\btext-(left|center)\b/)
assert.match(contas, /v-else-if="f\.key === 'ads'"\s+class="[^"]*\btext-center\b/, 'célula do Ads centralizada')
// "marg" e "frete" herdam o formato do cabeçalho (sem tamanho próprio; M-237,
// 02/12/2026: nem cor própria — a letra preta do cabeçalho).
assert.match(cab, /<div class="flex justify-center gap-3">\s*<span>marg<\/span><span>frete<\/span>/)

// 6) Filtros: Plataforma ▾ e Equipe ▾ com caixas, "Marcar todas" e "Limpar".
// M-572 (07/12/2026): o "N conta(s)" que fechava o trecho saiu; o Vincular
// Integrações vem logo depois do Excel, no mesmo lugar.
const filtros = contas.slice(contas.indexOf('v-model="contasSearch"'), contas.indexOf('@click="autoMatchAccounts"'))
assert.ok(filtros.includes('data-filtro-equipe') && filtros.includes('@click="exportarExcelContas"'), 'trecho dos filtros achado')
assert.doesNotMatch(filtros, /<select/, 'não são mais select')
const menuPlat = filtros.slice(filtros.indexOf('data-filtro-plataforma'), filtros.indexOf('</PopoverRoot>'))
assert.match(menuPlat, /v-for="p in platformsPresentInDept"[\s\S]*?type="checkbox"[\s\S]*?:checked="!contasPlataformasDesmarcadas\.includes\(p\)"[\s\S]*?alternarNaLista\(contasPlataformasDesmarcadas, p\)/)
assert.match(menuPlat, /@click="contasPlataformasDesmarcadas = \[\]">Marcar todas</)
assert.match(menuPlat, /@click="contasPlataformasDesmarcadas = \[\.\.\.platformsPresentInDept\]">Limpar</)
const iEquipe = filtros.indexOf('<PopoverRoot v-if="mostrarFiltroEquipe">')
assert.ok(iEquipe > 0, 'Equipe ▾ só com mais de uma opção')
const menuEq = filtros.slice(iEquipe, filtros.indexOf('</PopoverRoot>', iEquipe))
// M-51: o botão passou a se chamar "Equipes", igual ao da Tabela de Preços.
assert.match(menuEq, /data-filtro-equipe\s*>\s*Equipes\s*<ChevronDown/)
assert.match(menuEq, /data-filtro-equipe[\s\S]*?v-for="o in equipesPresentesNoDept"[\s\S]*?type="checkbox"[\s\S]*?:checked="!contasEquipesDesmarcadas\.includes\(o\.valor\)"[\s\S]*?\{\{ o\.rotulo \}\}/)
assert.match(menuEq, /@click="contasEquipesDesmarcadas = \[\]">Marcar todas</)
assert.match(menuEq, /@click="contasEquipesDesmarcadas = equipesPresentesNoDept\.map\(\(o\) => o\.valor\)">Limpar</)
// No mesmo visual dos menus da Tabela de Preços: mesma largura, "Marcar todas
// · Limpar" no topo (azul; M-237, 02/12/2026: na cor do tema, text-primary) e a
// lista numa área com rolagem embaixo.
const tabela = tpl.slice(tpl.indexOf('v-model="gridSearch"'))
const menuTabela = tabela.slice(tabela.indexOf('data-menu-plataforma'), tabela.indexOf('</PopoverContent>'))
const visual = (menu) => {
  const conteudo = menu.slice(menu.indexOf('data-menu-'))
  return {
    caixa: /class="([^"]*)"/.exec(conteudo)[1],
    topo: /<div class="([^"]*)">\s*<button[^>]*>Marcar todas<\/button>\s*<span class="text-muted-foreground">·<\/span>/.exec(conteudo)?.[1],
    // Atributos entre aspas (o @click do Limpar tem "=>").
    botoes: [...conteudo.matchAll(/<button type="button" class="([^"]*)"(?:\s+[^\s=>]+="[^"]*")*>(?:Marcar todas|Limpar)</g)].map((m) => m[1]),
    lista: /<\/div>\s*<div class="([^"]*)">\s*<label/.exec(conteudo)?.[1],
    ordem: conteudo.indexOf('Marcar todas') < conteudo.indexOf('<label'),
  }
}
const daTabela = visual(menuTabela)
assert.deepEqual(daTabela, {
  caixa: 'z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg',
  topo: 'flex items-center gap-2 px-1 pb-1 text-xs',
  botoes: ['text-primary hover:underline', 'text-primary hover:underline'],
  lista: 'max-h-72 overflow-y-auto border-t pt-1',
  ordem: true,
}, 'menu Plataforma da Tabela (referência)')
assert.deepEqual(visual(menuPlat), daTabela, 'Plataforma ▾ da aba Contas igual ao da Tabela')
assert.deepEqual(visual(menuEq), daTabela, 'Equipe ▾ da aba Contas igual ao da Tabela')
assert.doesNotMatch(filtros, /justify-between/, 'sem o rodapé antigo')

// Conta nova (nasce sem equipe) não some atrás de um filtro desmarcado.
assert.match(setup, /accounts\.value\.push\(created\)\s*\n(\s*\/\/.*\n)*\s*if \(!passaFiltroEquipe\(created, contasEquipesDesmarcadas\.value\)\) \{\s*contasEquipesDesmarcadas\.value = contasEquipesDesmarcadas\.value\.filter\(\(v\) => !chavesEquipe\(created\)\.includes\(v\)\)/)
assert.match(setup, /if \(contasPlataformasDesmarcadas\.value\.includes\(created\.platform\)\) \{\s*contasPlataformasDesmarcadas\.value = alternarNaLista\(contasPlataformasDesmarcadas\.value, created\.platform\)/)

console.log('pricing-contas-equipe: ok')
