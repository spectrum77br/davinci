// Run from apps/web: node tests/importacao-colunas.cjs
// Importação › grade da sub-aba Importação (02/11/2026, tarefas "Ajustes de
// colunas" e "Melhorias na Tabela de Preços" do Eduardo). Roda o <script
// setup> de verdade (API falsa) e renderiza a página (Vue SSR + jsdom):
//  - rótulos Produto/Custo/Estoque; fora consumo diário, memória consumo,
//    reposição estoque, saldo reposição e custo realizado;
//  - 30d = vendas_30d (0 é "0"; sem o campo, "—") e Reposição calculada na
//    tela (utils/reposicao.ts): negativa em vermelho com "−", balão com a
//    conta, recalcula ao mexer no prazo;
//  - M-4 (17/11/2026): sem a caixa âmbar; um prazo só, "Reposição [N] dias",
//    na barra de filtros (depois do filtro reposição, antes da contagem), e
//    a conta usa só ele (o tempo de estoque não entra mais);
//  - Estoque do Celular com as parcelas dos lotes no balão;
//  - Celular: colunas fixas grudadas com left acumulado (larguras da M-240,
//    02/12/2026), sem a sombra depois da Reposição; rowspan = linhas do
//    cabeçalho; colspan da linha vazia = colunas de verdade, com o texto
//    grudado à esquerda;
//  - M-240 (02/12/2026): abas e tabelas no padrão do tema (.abas-padrao,
//    .aba-padrao, .aba-ativa, .tabela-padrao) e, na origem, sem a grade, as
//    cores dos lotes, o divisor de 2px, a listra, o hover âmbar, o fundo
//    amarelo dos campos e as regras do modo escuro;
//  - o filtro da Reposição (M-281, 02/12/2026: o "Filtrar" da Reposição no
//    Layout ▾ — Falta, Sem dado, Sobra — no lugar do "reposição:"); filtro
//    sem resultado diz "Nenhum produto com esse filtro." com "Limpar
//    filtro" (limpa a busca e os filtros; a mensagem de criar produto só com
//    a lista vazia de verdade) e a Cotação não leva o filtro da aba Importação
//    (M-990: é a lista dela, components/ImportacaoCotacao.vue; o resto da barra
//    nova: importacao-m281.cjs);
//  - prazo: o PATCH leva só o tempo_reposicao (não regrava o tempo_estoque
//    da row) e a tela fica com a resposta inteira;
//  - M-279 (02/12/2026): colunas Descrição | Produto modelo | Produto modelo
//    fabricante | Cor | Código | Custo | Estoque | 30d | Reposição | lotes (M-520,
//    06/12/2026: sem DUIMP e NCM nos 3 departamentos — cabeçalho, células e
//    larguras; o 1º lote logo depois da Reposição, com os 16px), com as larguras
//    da prévia; só a Descrição gruda ao rolar para o
//    lado; cabeçalho em 2 linhas (o nome do lote e Quant…) — DI, Abertura…
//    Adicional, Saldo, Fechar, a lixeira e o selo do lote saíram (painel do
//    lote); sem "Criar produto", coluna Bling (Enviar), lixeira do produto e
//    Recarregar; lista vazia "Nenhum produto." (o resto da M-279 está em
//    tests/importacao-m279.cjs).
// O SSR não renderiza @change/@click: a ligação dos eventos é conferida no
// AST do template.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')
const { JSDOM } = require('jsdom')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function lib(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(ler(rel)))(mod, mod.exports, require)
  return mod.exports
}
const REPOSICAO = lib('../utils/reposicao.ts')
const LIBS = {
  '~/lib/categorias': lib('../lib/categorias.ts'),
  '~/lib/date': lib('../lib/date.ts'),
  '~/lib/number': lib('../lib/number.ts'),
  '~/lib/tituloLimpo': lib('../lib/tituloLimpo.ts'),
  // M-281 (02/12/2026): o Excel da lista e as regras da barra nova.
  '~/lib/planilhaXlsx': lib('../lib/planilhaXlsx.ts'),
  '~/lib/importacaoFiltros': lib('../lib/importacaoFiltros.ts'),
  '~/composables/useOrdemColunas': require('./topo-cadastros.cjs').pecaDaOrdem(), // M-473
  // M-275 (02/12/2026): as regras do painel do lote (a página usa as contas da entrada de estoque).
  '~/lib/importacaoLote': lib('../lib/importacaoLote.ts'),
  '~/utils/reposicao': REPOSICAO,
}

// ─── a página: script setup + template compilados ─────────────────────────
const filename = path.resolve(__dirname, '../pages/importacao.vue')
const fonte = fs.readFileSync(filename, 'utf8')
const { descriptor, errors } = parse(fonte, { filename })
assert.deepEqual(errors, [], 'SFC parse')
assert.match(descriptor.scriptSetup.content, /from '~\/utils\/reposicao'/, 'importa a conta explicitamente')
const script = compileScript(descriptor, { id: 'importacao', inlineTemplate: false })
const tpl = compileTemplate({
  source: descriptor.template.content, filename, id: 'importacao',
  compilerOptions: { isTS: true, bindingMetadata: script.bindings },
})
assert.deepEqual(tpl.errors, [], 'template compila')
const render = {}
new Function('exports', 'require', transpile(tpl.code))(render, require)

// `import.meta.client` só existe no bundle do Nuxt; aqui é o servidor.
const codigo = transpile(script.content).replace(/import\.meta\.client/g, 'false')

// Elementos do template (AST do parse, antes das transformações: v-if e v-for
// ainda são diretivas do próprio elemento).
function elementos(no, saida = []) {
  if (no.type === 1) saida.push(no)
  for (const filho of no.children || []) elementos(filho, saida)
  return saida
}
const ELEMENTOS = elementos(descriptor.template.ast)
const diretiva = (el, nome, arg) => el.props.find((p) => p.type === 7 && p.name === nome && (arg == null || p.arg?.content === arg))
// O prazo grava só ele (@change="saveConfig('tempo_reposicao')"); sem o
// argumento o handler recebia o Event e o PATCH não levaria prazo nenhum.
// O tempo de estoque saiu da tela (M-4).
{
  const input = ELEMENTOS.find((el) => el.tag === 'input' && diretiva(el, 'model')?.exp?.content === 'config.tempo_reposicao')
  assert.ok(input, 'campo Reposição na barra de filtros')
  assert.equal(diretiva(input, 'on', 'change')?.exp?.content, "saveConfig('tempo_reposicao')", 'o @change grava só ele')
  assert.ok(!ELEMENTOS.some((el) => el.tag === 'input' && diretiva(el, 'model')?.exp?.content === 'config.tempo_estoque'), 'sem campo de tempo de estoque')
}
const botaoLimpar = ELEMENTOS.find((el) => el.tag === 'button' && el.children.some((c) => c.type === 2 && c.content.trim() === 'Limpar filtro'))
assert.ok(botaoLimpar, 'botão Limpar filtro')
assert.equal(diretiva(botaoLimpar, 'on', 'click')?.exp?.content, 'limparFiltro')

// M-240 (02/12/2026): a sombra depois da Reposição (o divisor do bloco fixo do
// Celular, .lote-divider-anchor) saiu, no claro e no escuro: a célula fixa fica
// sem sombra, fundo branco opaco. E nenhuma regra solta de modo escuro.
const ESCOPO = 'data-v-importacao'
const CSS = compileStyle({ source: descriptor.styles.map((s) => s.content).join('\n'), filename, id: ESCOPO, scoped: true })
assert.deepEqual(CSS.errors, [], 'CSS compila')
const REGRAS = [...CSS.code.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^}]*)\}/g)]
  .map(([, sel, corpo]) => ({ seletores: sel.split(',').map((s) => s.trim()), corpo: corpo.trim() }))
const corposDe = (seletor) => REGRAS.filter((r) => r.seletores.includes(seletor)).map((r) => r.corpo)
assert.ok(!REGRAS.some((r) => r.seletores.some((x) => x.includes('lote-divider-anchor'))), 'sem a regra da sombra depois da Reposição')
assert.ok(!REGRAS.some((r) => /box-shadow/.test(r.corpo)), 'nenhuma sombra nas tabelas da Importação')
assert.ok(!REGRAS.some((r) => r.seletores.some((x) => /^\.dark\b/.test(x))), 'nenhuma regra de modo escuro (.dark)')
assert.ok(!corposDe('.dark').some((c) => c.includes('box-shadow')), 'nenhuma sombra no <html class="dark">')

// ─── M-240 (02/12/2026): padrão do tema, conferido no fonte ─────────────────
{
  const semComentario = (t) => t.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '')
  const tpl = semComentario(descriptor.template.content)
  const estilo = semComentario(descriptor.styles.map((s) => s.content).join('\n'))
  const codigoFonte = descriptor.scriptSetup.content
  // Abas (as duas fileiras): classes comuns, sem o fundo cinza em volta.
  assert.equal((tpl.match(/<div class="abas-padrao">/g) || []).length, 2, 'duas fileiras de abas no padrão')
  // M-280 (02/12/2026): a aba Lote, à direita de Mala (o departamento não fica aceso com ela
  // aberta). M-803 (11/12/2026): a fileira de cima é uma lista só (ABAS_DE_CIMA: Gerente, e os
  // departamentos + Lote em A–Z); cada aba sabe quando está acesa.
  assert.equal((tpl.match(/class="aba-padrao"/g) || []).length, 2)
  assert.match(tpl, /:class="\{ 'aba-ativa': a\.ativa\(\) \}"/)
  assert.match(codigoFonte, /ativa: \(\) => !abaLote\.value && !abaGerente\.value && categoria\.value === cat\.key/)
  assert.match(codigoFonte, /ativa: \(\) => abaLote\.value \}/)
  assert.match(tpl, /:class="\{ 'aba-ativa': tab === t \}"/)
  assert.doesNotMatch(tpl, /bg-muted\/40 p-1|bg-background shadow-sm font-medium|bg-card border hover:bg-muted/, 'sem as abas antigas')
  // M-409 (03/12/2026): o título é o PageHeader (o da Tabela de Preços), o 1º da página e um só; as
  // abas sem símbolo e sem contagem; o enquadramento está em tests/importacao-m409.cjs.
  // M-517 (05/12/2026): o título virou "Compras".
  assert.match(tpl, /^\s*<div ref="raiz" class="space-y-4 lg:-mb-\[3px\]">\s*<PageHeader title="Compras" \/>\s*<div class="abas-padrao">/, 'o título em cima das abas')
  assert.doesNotMatch(tpl, /<h1\b/, 'um título só')
  // As 3 tabelas de dados da página (Importação, Resumo, Frete) com a .tabela-padrao e uma
  // moldura só (0,75px, raio 4px). M-990 (16/12/2026): eram 5; a Cotação (Eletro/Mala e a do
  // Celular) virou a lista de components/ImportacaoCotacao.vue, com a mesma tabela e moldura.
  assert.equal((tpl.match(/<table class="tabela-padrao /g) || []).length, 3, '3 tabelas no padrão')
  assert.equal((tpl.match(/<div class="(moldura-aba (moldura-frete )?)?border-\[0\.75px\] rounded overflow-auto"/g) || []).length, 3, 'uma moldura só, a de fora')
  {
    const cot = semComentario(parse(ler('../components/ImportacaoCotacao.vue')).descriptor.template.content)
    assert.equal((cot.match(/<table class="tabela-padrao /g) || []).length, 1, 'a Cotação: a tabela no padrão')
    assert.equal((cot.match(/<div class="moldura-cotacao border-\[0\.75px\] rounded overflow-auto"/g) || []).length, 1, 'a Cotação: uma moldura só')
  }
  assert.doesNotMatch(tpl, /class="border rounded-md overflow/, 'sem a moldura antiga')
  // Na origem: sem listra, hover âmbar, cabeçalho verde, border-l, cor de lote.
  assert.doesNotMatch(tpl, /even:bg-muted|hover:bg-amber-50|bg-emerald-800|uppercase tracking-wide">/, 'sem listra, hover âmbar e cabeçalho verde')
  assert.doesNotMatch(tpl, /\bborder-l\b/, 'sem linha vertical por lote ou fabricante')
  assert.doesNotMatch(tpl + codigoFonte, /loteBgClass\(/, 'lotes sem cor')
  assert.doesNotMatch(tpl, /lote-divider-anchor/, 'sem a sombra depois da Reposição')
  const tabelas = [...tpl.matchAll(/<table[\s\S]*?<\/table>/g)].map((m) => m[0]).join('\n')
  assert.doesNotMatch(tabelas, /class="[^"]*\bcalc\b|font-mono|font-medium">/, 'sem célula cinza nem letra mono nas tabelas')
  // Lotes: começo marcado por 16px (.lote-inicio / .fab-inicio). M-279
  // (02/12/2026): sem os rótulos do lote no cabeçalho (Lote, DI, Abertura…
  // Adicional): no lugar, o nome do lote e o sub-cabeçalho Quant | Valor | Custo
  // (Celular) ou Quant | Total.
  assert.doesNotMatch(tpl, /lote-label|lote-value/, 'sem os rótulos e os dados do lote no cabeçalho')
  assert.match(tpl, /<th class="col-quant lote-inicio">Quant<\/th>/)
  assert.match(tpl, /<th class="col-valor">Valor<\/th>[\s\S]*<th class="col-custo">Custo<\/th>[\s\S]*<th v-else class="col-total">Total<\/th>/)
  assert.match(tpl, /<td class="lote-quant-cell lote-inicio">/)
  assert.match(estilo, /\.grid-table th\.lote-inicio,\s*\.grid-table td\.lote-inicio \{\s*padding-left: 16px;/)
  // M-279 (02/12/2026): larguras do lote (Quant 74 + os 16 do começo = 90, Valor
  // 62, Custo ou Total 90) e alturas: cabeçalho 24 + 22 (sem lote, 46), linha 34 (M-409; era 27).
  assert.match(estilo, /\.col-quant \{\s*width: 90px;\s*min-width: 90px;\s*\}/)
  assert.match(estilo, /\.col-valor \{\s*width: 62px;\s*min-width: 62px;\s*\}/)
  assert.match(estilo, /\.col-custo,\s*\.col-total \{\s*width: 90px;\s*min-width: 90px;\s*\}/)
  assert.match(estilo, /\.estoque-grid > thead > tr\.cab-1 \{\s*height: 24px;\s*\}/)
  assert.match(estilo, /\.estoque-grid > thead > tr\.cab-2 \{\s*height: 22px;\s*\}/)
  assert.match(estilo, /\.estoque-grid > thead > tr\.cab-unica \{\s*height: 46px;\s*\}/)
  assert.match(estilo, /\.estoque-grid > tbody > tr \{\s*height: 34px;\s*\}/)
  // Sem traço entre as 2 linhas do cabeçalho (a regra da M-268, repetida aqui):
  // o de baixo do nome do lote na cor do cabeçalho.
  assert.match(estilo, /\.estoque-grid > thead > tr\.cab-1 > th\.lote-nome \{\s*border-bottom-color: hsl\(var\(--tema-cabecalho\)\);\s*\}/)
  // O nome do lote: as cores da .aba-ativa vêm do globals (aqui nada de fundo nem cor).
  assert.match(estilo, /\.lote-link \{[^}]*\}/)
  assert.doesNotMatch(estilo.match(/\.lote-link \{[^}]*\}/)[0], /background|color/)
  assert.match(estilo, /\.texto-corte \{\s*overflow: hidden;\s*text-overflow: ellipsis;\s*white-space: nowrap;/)
  // M-990: a matriz da Cotação (os fabricantes começando com 16px) saiu.
  assert.doesNotMatch(estilo, /\.cot-table|\.fab-inicio|\.cot-input/, 'sem as regras da matriz da Cotação')
  assert.doesNotMatch(estilo, /\.lote-label|\.lote-value|lote-quant-cell-cel/, 'sem as regras do cabeçalho de 10 a 14 linhas')
  assert.doesNotMatch(estilo, /overflow-wrap: anywhere|width: 50px/, 'o rótulo não quebra no meio')
  // M-279: Saldo, Fechar, Anexar (DI), a lixeira e o selo do lote saíram do
  // cabeçalho da grade: estão no painel do lote (M-275).
  assert.doesNotMatch(tpl, /fmtMoney\(lote\.saldo\)|fmtMoney\(lote\.previsto\)/, 'Saldo e Previsto fora da grade')
  assert.doesNotMatch(tpl, /@click="fecharLote\(lote\)"|@click="removeLote\(lote\)"|anexarDi\(lote|baixarPdfLote\(lote/, 'Fechar, lixeira, DI e Simulação fora da grade')
  assert.doesNotMatch(tpl, /stockRunning\(lote\)|bling_stock_total/, 'sem o selo da entrada de estoque na grade')
  // Campos como texto: sem fundo, sem seta; caixinha só no foco.
  assert.doesNotMatch(estilo, /rgb\(254 252 232|rgb\(255 253 230|rgb\(120 53 15/, 'sem o fundo amarelo dos campos')
  assert.match(estilo, /\.cell-input \{[^}]*background: transparent;[^}]*text-align: inherit;/)
  assert.match(estilo, /-webkit-inner-spin-button[\s\S]*-webkit-appearance: none;/, 'número sem setinhas')
  assert.match(estilo, /\.cell-input:focus \{\s*outline: 1px solid hsl\(var\(--primary\)\);/)
  // M-740 (10/12/2026): a setinha do destino saiu da grade (a célula fica só com a quantidade).
  assert.doesNotMatch(estilo, /quant-dest-overlay|quant-input-cel/, 'sem a setinha do destino')
  // Sem edição (só ver): a letra é a preta da célula, sem o cinza de 70%; só o
  // cursor muda. Campos do lote herdam a cor da célula.
  assert.match(estilo, /\.cell-input:disabled \{\s*cursor: not-allowed;\s*opacity: 1;/)
  // M-990: os campos da Cotação (components/ImportacaoCotacao.vue), a mesma regra.
  {
    const cot = semComentario(parse(ler('../components/ImportacaoCotacao.vue')).descriptor.styles.map((x) => x.content).join('\n'))
    assert.match(cot, /\.cot-campo:disabled \{\s*cursor: not-allowed;\s*opacity: 1;/)
    assert.doesNotMatch(cot, /opacity: 0\.7/, 'a Cotação: campo sem edição sem o cinza de 70%')
  }
  assert.doesNotMatch(estilo, /opacity: 0\.7/, 'campo sem edição sem o cinza de 70%')
  // Cabeçalhos com só a 1ª letra maiúscula também no Frete (M-990: a Cotação do Celular, com o
  // "Tipo frete", saiu).
  assert.doesNotMatch(tpl, /Tipo frete/)
  assert.match(tpl, /<th>Valor unit\. \(US\$\)<\/th>/)
  assert.doesNotMatch(tpl, /Tipo Frete|Valor Unit\./)
  // Sem grade, fundo, maiúsculas e traço escuro locais.
  assert.doesNotMatch(estilo, /border: 1px solid|border-left: 2px|!important|text-transform: uppercase|letter-spacing|hsl\(var\(--muted\)|hsl\(var\(--foreground\) \/ 0\.35\)/)
  assert.doesNotMatch(estilo, /:global\(/, 'nenhum :global(.dark)')
  // Negativo vermelho sem negrito; negrito só no Total do Resumo.
  assert.match(codigoFonte, /return r && r\.valor < 0 \? '!text-red-700 dark:!text-red-400' : ''/)
  assert.deepEqual(tabelas.match(/font-(semibold|bold)/g), ['font-semibold'], 'negrito só numa linha das tabelas')
  assert.match(tabelas, /<tr class="font-semibold">\s*<td colspan="2">Total<\/td>/, 'a do Total do Resumo (M-411: à esquerda)')
  // M-281 (02/12/2026): "mostrar lotes fechados" e o "reposição:" saíram da
  // barra (viraram a caixinha "Lotes fechados" e o "Filtrar" da Reposição do
  // Layout ▾). M-279: sem o "Criar produto" (e a janela dele) e sem o Recarregar.
  assert.doesNotMatch(tpl, /showClosedLotes|mostrar lotes fechados|reposicaoFiltro|reposição:/, 'sem os filtros antigos da barra')
  assert.doesNotMatch(tpl + codigoFonte.replace(/\/\/.*$/gm, ''), /openCreateModal|showCreateModal|saveNewProduct|Criar produto/, 'sem o Criar produto')
  assert.doesNotMatch(tpl, /Recarregar|@click="loadAll"/, 'sem o Recarregar')
}

const icone = { render: () => Vue.h('i') }
function requerer(nome) {
  if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
  return LIBS[nome] || require(nome)
}
const AUTO = ['definePageMeta', 'useApi', 'useAuthStore', 'useRoute', 'useRouter', 'useToasts', 'onBeforeUnmount']
function componente(g) {
  const valores = {
    definePageMeta: () => {},
    useApi: () => ({ api: g.api, url: (u) => u }),
    useAuthStore: () => g.auth,
    useRoute: () => ({ query: { cat: g.cat } }),
    useRouter: () => ({ replace: async () => {} }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    onBeforeUnmount: Vue.onBeforeUnmount,
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...AUTO, codigo)(requerer, mod, mod.exports, ...AUTO.map((n) => valores[n]))
  return { ...mod.exports.default, render: render.render }
}

// ─── API falsa ─────────────────────────────────────────────────────────────
// Campos antigos com valores que não podem aparecer em lugar nenhum da grade.
const ANTIGOS = { consumo_diario: '4.4444', maior_media_30d: '6.6666', memoria_consumo: '5.5555', reposicao_estoque: 98765, saldo_reposicao: 87654, custo_realizado: '54321.99' }
const produto = (id, sku, o = {}) => ({
  id, sku, modelo_bling: `Produto ${sku}`, categoria: 'celular', fornecedor: null, modelo_china: null, cor_china: null,
  fechamento: null, tsa: null, cor: null, custo_bling: 560, estoque_bling: 0, vendas_30d: 0, estoque_partes: null,
  duimp: null, ncm: null, nome_gerado: '', bling_sync_status: null, bling_sync_marked_at: null, bling_product_id: null,
  bling_sync_error: null, bling_sync_attempted_at: null, bling_sync_done_at: null, lote_quantidades: {},
  valor_usd: null, valor_brl_realizado: null, frete_type: 'regular', lote_valores_usd: {}, lote_custos_manuais: {},
  lote_target_skus: {}, lote_item_ids: {}, ...ANTIGOS,
  // M-270: o que o Estoque diz da linha (sem produto no Estoque o servidor
  // manda o sku e o modelo_bling).
  codigo_estoque: sku, nome_estoque: `Produto ${sku}`, china: null, produto_modelo: null,
  produto_modelo_fabricante: null, centro_custo: null, ...o,
})
const lote = (id, nome, o = {}) => ({
  id, nome, abertura: '2026-05-11', fechamento: null, realizado: 0, previsto: 0, previsto_manual: null, saldo: 0,
  prazo: 113, is_aberto: true, transportadora: 'king', taxa: 4.9584, frete_pct: 0.14, adicional: 12,
  bling_stock_total: 0, bling_stock_sent: 0, bling_stock_skipped: 0, bling_stock_errors: 0,
  di_numero: null, tem_simulacao_pdf: false, tem_di_pdf: false, di_pagamento: null, ...o,
})
const CELULAR = [
  // Exemplo da tarefa: estoque 0, 100 por mês, 60 dias → −200 (o tempo de
  // estoque de 30 da row não entra mais na conta).
  produto('p1', 'dg053.ci', { estoque_bling: 0, vendas_30d: 100, lote_quantidades: { l1: 5 }, lote_item_ids: { l1: 'i1' } }),
  // Celular: soma dos lotes; 0 venda é dado (mostra "0") → sobra = o estoque.
  produto('p2', 'dg054.ci', { estoque_bling: 8, vendas_30d: 0, estoque_partes: [{ sku: 'dg054.ci', estoque: 3 }, { sku: 'dg054.sp', estoque: 5 }] }),
  produto('p3', 'dg055.ci', { estoque_bling: 250, vendas_30d: 100 }),
  produto('p4', 'dg056.ci', { estoque_bling: null, vendas_30d: 3 }),
  produto('p5', 'dg057.ci', { estoque_bling: 200, vendas_30d: 100, estoque_partes: [{ sku: 'dg057.ci', estoque: 200 }] }),
  produto('p6', 'dg058.ci', { estoque_bling: 12, vendas_30d: undefined }),
  // 7 × 60 ÷ 30 = 14 necessárias.
  produto('p7', 'dg059.ci', { estoque_bling: 0, vendas_30d: 7 }),
]
const MALA = [
  // Mala (reposição 150; o estoque 30 não conta): 1 venda no mês → 5 para 150 dias.
  produto('m1', 'a015', { categoria: 'mala', custo_bling: 10, estoque_bling: 0, vendas_30d: 1 }),
  produto('m2', 'b045.18', { categoria: 'mala', custo_bling: 59, estoque_bling: 1648, vendas_30d: 3 }),
]
// [tempo_reposicao, tempo_estoque] da row; só o primeiro entra na conta.
const CONFIG = { celular: [60, 30], mala: [150, 30], eletro: [60, 30] }
// `salvo` é a row dos prazos no servidor; o teste mexe nela direto quando
// faz o papel da Tabela de Preços (que edita os mesmos prazos).
function apiFalsa(cat, produtos, lotes, chamadas, salvo) {
  return async (url, opts = {}) => {
    chamadas.push({ url, method: opts.method || 'GET', body: opts.body })
    const rota = url.split('?')[0]
    if (rota === '/api/importacao/config') {
      if (opts.method === 'PATCH') {
        // Como o ImportConfigPatch: inteiro de 0 a 999, senão 422.
        if (!Object.values(opts.body).every((v) => Number.isInteger(v) && v >= 0 && v <= 999)) {
          throw Object.assign(new Error('422'), { status: 422, data: { detail: [{ type: 'less_than_equal' }] } })
        }
        Object.assign(salvo, opts.body)
      }
      return { categoria: cat, ...salvo }
    }
    if (rota === '/api/importacao/products') return produtos.map((p) => ({ ...p }))
    if (rota === '/api/importacao/lotes') return lotes.map((l) => ({ ...l }))
    if (rota === '/api/importacao/resumo') return { items: [], total: 0 }
    if (rota === '/api/importacao/cotacao') return { fabricantes: [], produtos: [], valores: [] }
    if (rota === '/api/importacao/categoria-counts') return { mala: MALA.length, eletro: 0, celular: CELULAR.length }
    // M-280: o número da aba Lote (o resumo dos lotes, sem categoria).
    if (rota === '/api/importacao/lotes/resumo') return { items: [], totais: { lotes: 14, previsto: '0', realizado: '0', saldo: '0', quantidade: 0 } }
    if (rota === '/api/importacao/cotacao/params') return { categoria: cat, taxa_cambio: 5.1, frete_regular_pct: 0.16, frete_swap_pct: 0.06, frete_acessorios_pct: 0.2, adicional: 12 }
    if (rota === '/api/importacao/frete') return { rows: [], transportadoras: [], total_a_entregar: 0, saldo_a_pagar: 0 }
    throw new Error(`API não esperada: ${opts.method || 'GET'} ${url}`)
  }
}
const ADMIN = { isAdmin: true, user: { role: 'admin', permissions: {} } }
const LEITOR = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true } } } }

// M-990 (16/12/2026): os dublês da Cotação e do Simulador (com o departamento que a página manda).
const DUBLES_M990 = {
  ImportacaoCotacao: { props: ['categoria', 'podeEditar', 'podeExcluir', 'admin', 'api'], render() { return Vue.h('div', { 'data-cotacao': this.categoria }) } },
  ImportacaoSimulador: { props: ['api'], render: () => Vue.h('div', { 'data-simulador': '' }) },
}
async function abrir({ cat, produtos, lotes, auth = ADMIN }) {
  const chamadas = []
  const avisos = []
  // cat undefined = a página aberta sem ?cat= (cai no Celular).
  // M-280: ?cat=lote não é departamento (a página fica no Celular, sem ler nada dele).
  const doServidor = cat && cat !== 'lote' ? cat : 'celular'
  const servidor = { tempo_reposicao: CONFIG[doServidor][0], tempo_estoque: CONFIG[doServidor][1] }
  const C = componente({ cat, auth, api: apiFalsa(doServidor, produtos, lotes, chamadas, servidor) })
  const caixa = { estado: null }
  const app = Vue.createSSRApp({
    ...C,
    async setup(p, ctx) {
      const s = await C.setup(p, ctx)
      caixa.estado = Vue.proxyRefs(s)
      return s
    },
  })
  // A aba Certificações é o componente da tela do menu (testado à parte).
  const vazio = { render: () => null }
  app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
  app.component('CertificacoesPainel', vazio)
  // M-281: as caixas dos filtros (testadas em tests/importacao-m281.cjs).
  app.component('ImportacaoCaixas', vazio)
  // M-275: o painel do lote (testado em tests/importacao-m275.cjs).
  app.component('ImportacaoLotePainel', vazio)
  // M-280: a aba Lote (testada em tests/importacao-m280.cjs).
  app.component('ImportacaoLotes', vazio)
  // M-990: a Cotação e o Simulador são componentes (tests/importacao-cotacao-m990.cjs); aqui só os dublês,
  // com o departamento que a página manda.
  for (const [n, d] of Object.entries(DUBLES_M990)) app.component(n, d)
  // M-803 (11/12/2026): o Gerente da Compras (a 1ª aba de cima); aqui só o dublê.
  app.component('GerenteArea', vazio)
  app.config.warnHandler = (msg) => avisos.push(msg)
  const html = await renderToString(app)
  assert.deepEqual(avisos, [], `${cat}: render sem aviso do Vue`)
  assert.equal(caixa.estado.errorText, null, `${cat}: loadAll sem erro`)
  // Renderiza de novo o MESMO estado (depois de mexer nele).
  const deNovo = async () => {
    const app2 = Vue.createSSRApp({ ...C, setup: () => caixa.estado })
    app2.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
    app2.component('CertificacoesPainel', { props: ['embutido'], render: () => Vue.h('div', { 'data-certificacoes': '' }) })
    app2.component('ImportacaoCaixas', { render: () => null })
    app2.component('ImportacaoLotePainel', { render: () => null })
    app2.component('ImportacaoLotes', { render: () => Vue.h('div', { 'data-aba-lote': '' }) })
    for (const [n, d] of Object.entries(DUBLES_M990)) app2.component(n, d)
    app2.component('GerenteArea', { render: () => null })
    return new JSDOM(await renderToString(app2)).window.document
  }
  return { doc: new JSDOM(html).window.document, estado: caixa.estado, chamadas, deNovo, servidor }
}

const texto = (el) => el.textContent.replace(/\s+/g, ' ').trim()
function grade(doc) {
  const tabela = doc.querySelector('table.estoque-grid')
  assert.ok(tabela, 'grade da aba Importação')
  const linhasCab = [...tabela.querySelectorAll('thead > tr')]
  // As colunas da esquerda (M-279: o nome do lote também é TH, .lote-nome).
  const fixas = [...linhasCab[0].children].filter((c) => c.tagName === 'TH' && !c.classList.contains('lote-nome'))
  const colunas = [...linhasCab[0].children].reduce((n, c) => n + c.colSpan, 0)
  const corpo = [...tabela.querySelectorAll('tbody > tr')]
  return { tabela, linhasCab, fixas, colunas, corpo }
}
// M-279: a linha é achada pelo Código (5ª coluna, só leitura).
const celulaDe = (corpo, sku) => {
  const tr = corpo.find((r) => r.children[4]?.textContent.trim() === sku)
  assert.ok(tr, `linha ${sku}`)
  const [, , , , , , estoque, vendas, reposicao] = tr.children
  return { tr, estoque, vendas, reposicao }
}
// A linha única do corpo quando nada aparece (lista vazia ou filtro). O
// texto fica grudado à esquerda: a linha tem a largura de todos os lotes.
function linhaVazia(doc) {
  const { corpo, colunas } = grade(doc)
  assert.equal(corpo.length, 1, 'só a linha vazia')
  assert.equal(corpo[0].children[0].colSpan, colunas, 'a linha vazia ocupa a grade inteira')
  const caixa = corpo[0].querySelector('td > div')
  assert.ok(caixa?.classList.contains('sticky') && caixa.classList.contains('left-0'), 'mensagem grudada à esquerda')
  assert.equal(texto(caixa), texto(corpo[0]), 'todo o texto dentro dela')
  return corpo[0]
}
const MSG_FILTRO = 'Nenhum produto com esse filtro. Limpar filtro'
// M-279: as linhas vêm do Estoque; sem "Criar produto".
const MSG_VAZIA = { celular: 'Nenhum produto.', mala: 'Nenhum produto.', eletro: 'Nenhum produto.' }
// M-240 (02/12/2026): só a 1ª letra maiúscula; siglas inteiras. M-279
// (02/12/2026): as colunas que vêm do Estoque no lugar de Produto e SKU. M-520
// (06/12/2026): DUIMP e NCM saíram (o 1º lote vem logo depois da Reposição).
const ROTULOS = ['Descrição', 'Produto modelo', 'Produto modelo fabricante', 'Cor', 'Código', 'Custo', 'Estoque', '30d', 'Reposição']
// Largura (px) de cada coluna da esquerda, a da prévia da M-279.
const LARGURAS = [230, 92, 112, 92, 84, 62, 60, 44, 74]
const COLUNAS_ESQUERDA = ROTULOS.length
const FORA = /consumo diário|memória consumo|reposição estoque|saldo reposição|custo realizado|modelo bling|custo bling|estoque bling/i
const ANTIGOS_NA_TELA = ['98765', '87654', '54.321,99', '4,44', '5,56', '6,67']
const VERMELHO = '!text-red-700'

;(async () => {
  // ═════════════════════════════════════════════ Celular
  {
    const lotes = [lote('l1', 'AG232'), lote('l2', 'AG233', { is_aberto: false, fechamento: '2026-09-01', taxa: null, frete_pct: null })]
    const { doc, estado, chamadas, deNovo, servidor } = await abrir({ cat: 'celular', produtos: CELULAR, lotes })
    const { tabela, linhasCab, fixas, colunas, corpo } = grade(doc)

    // Rótulos: renomeados, novos e os que saíram.
    assert.deepEqual(fixas.map(texto), ROTULOS)
    assert.doesNotMatch(texto(tabela.querySelector('thead')), FORA)
    assert.doesNotMatch(texto(doc.body), /saldo reposição|reposição estoque|consumo diário|custo realizado/, 'nem nos filtros')
    for (const v of ANTIGOS_NA_TELA) assert.ok(!texto(tabela).includes(v), `campo antigo ${v} fora da grade`)

    // M-279: cabeçalho em 2 linhas — as da esquerda ocupam as duas; na 1ª, o
    // nome de cada lote (Quant | Valor | Custo de largura); na 2ª, o sub-cabeçalho.
    assert.equal(linhasCab.length, 2)
    assert.deepEqual([...linhasCab].map((tr) => tr.className), ['cab-1', 'cab-2'])
    for (const th of fixas) assert.equal(th.rowSpan, 2, `rowspan ${texto(th)}`)
    const nomes = [...linhasCab[0].querySelectorAll('th.lote-nome')]
    assert.deepEqual(nomes.map(texto), ['AG232', 'AG233'])
    for (const th of nomes) {
      assert.equal(th.colSpan, 3)
      assert.ok(!th.hasAttribute('rowspan'), 'o nome do lote é só da 1ª linha (a M-268 tira o traço de baixo dele)')
      assert.ok(th.classList.contains('lote-inicio'), '16px antes de cada lote')
    }
    assert.doesNotMatch(texto(tabela.querySelector('thead')), /\bDI\b|Abertura|Fechamento|Previsto|Realizado|Saldo|Prazo|Simulação|Transportadora|Taxa|Frete %|Adicional|Fechar|Bling/, 'os dados do lote estão no painel')

    // Só a Descrição gruda ao rolar para o lado (M-279), nos 3 departamentos;
    // width e min-width da prévia em cada coluna da esquerda.
    LARGURAS.forEach((w, i) => {
      assert.equal(fixas[i].style.minWidth, `${w}px`, `${ROTULOS[i]} largura`)
      assert.equal(fixas[i].style.width, `${w}px`, `${ROTULOS[i]} largura fixa`)
      // M-240: o fundo do cabeçalho é o comum (cor do tema): sem bg próprio.
      assert.ok(!fixas[i].classList.contains('bg-background'), `${ROTULOS[i]}: cabeçalho sem fundo próprio`)
      assert.equal(fixas[i].classList.contains('sticky'), i === 0, `${ROTULOS[i]}: ${i === 0 ? '' : 'não '}gruda`)
      for (const tr of corpo) assert.equal(tr.children[i].classList.contains('sticky'), i === 0)
    })
    assert.equal(fixas[0].style.left, '', 'o left 0 é da classe left-0')
    assert.ok(fixas[0].classList.contains('left-0') && fixas[0].classList.contains('z-30'))
    for (const tr of corpo) {
      const d = tr.children[0]
      assert.ok(d.classList.contains('left-0') && d.classList.contains('bg-background') && d.classList.contains('z-10'), 'Descrição: fundo branco opaco')
    }
    // M-520: depois da Reposição, o nome do 1º lote (com os 16px), e não mais a DUIMP.
    assert.equal(fixas.length, 9)
    assert.equal(fixas[8].nextElementSibling, nomes[0], 'o 1º lote logo depois da Reposição')
    // M-240: a sombra depois da Reposição saiu (nem no cabeçalho nem nas linhas).
    assert.equal(tabela.querySelectorAll('.lote-divider-anchor').length, 0, 'sem sombra depois da Reposição')
    assert.ok(tabela.classList.contains('tabela-padrao'), 'tabela no padrão do tema')
    // Sem listra nem hover próprio nas linhas.
    for (const tr of corpo) assert.equal(tr.className, '', 'linha sem classe de fundo/hover')
    // Sub-cabeçalho Quant | Valor | Custo.
    assert.deepEqual([...linhasCab.at(-1).children].map(texto), lotes.flatMap(() => ['Quant', 'Valor', 'Custo']))
    assert.deepEqual([...linhasCab.at(-1).children].map((th) => th.className), lotes.flatMap(() => ['col-quant lote-inicio', 'col-valor', 'col-custo']))

    // Toda linha tem o número de colunas do cabeçalho: 9 da esquerda + 3 por lote
    // (M-279: sem Bling e excluir; M-520: sem DUIMP e NCM).
    assert.equal(colunas, COLUNAS_ESQUERDA + lotes.length * 3)
    assert.equal(estado.colunasGrade, colunas)
    for (const tr of corpo) assert.equal(tr.children.length, colunas)
    assert.equal(linhasCab.at(-1).children.length, lotes.length * 3, 'quant | valor | custo por lote')

    // 30d e Reposição: o exemplo da tarefa.
    const p1 = celulaDe(corpo, 'dg053.ci')
    assert.equal(texto(p1.estoque), '0')
    assert.equal(texto(p1.vendas), '100')
    assert.equal(texto(p1.reposicao), '−200', 'negativo com o sinal −')
    assert.ok(p1.reposicao.classList.contains(VERMELHO) && p1.reposicao.classList.contains('dark:!text-red-400'), 'em vermelho (ganha do td.calc)')
    assert.equal(p1.reposicao.title, '100 vendas em 30 dias × 60 dias ÷ 30 = 200 necessárias; estoque 0 → faltam 200 (comprar 200).')
    // M-279: as dicas do Estoque sem "Bling" (o código do Estoque e o número).
    assert.equal(p1.estoque.title, 'Estoque: dg053.ci 0')
    // Soma das tags no balão; 0 venda aparece "0" e a sobra é o estoque.
    const p2 = celulaDe(corpo, 'dg054.ci')
    assert.equal(p2.estoque.title, 'Estoque: dg054.ci 3 + dg054.sp 5 = 8')
    assert.equal(texto(p2.vendas), '0')
    assert.equal(texto(p2.reposicao), '8')
    assert.ok(!p2.reposicao.classList.contains(VERMELHO), 'positivo normal')
    assert.equal(texto(celulaDe(corpo, 'dg055.ci').reposicao), '50')
    const p5 = celulaDe(corpo, 'dg057.ci')
    assert.equal(texto(p5.reposicao), '0')
    assert.equal(p5.estoque.title, 'Estoque: dg057.ci 200')
    assert.match(p5.reposicao.title, /nada a comprar\.$/)
    // Sem estoque lido: — nos dois.
    const p4 = celulaDe(corpo, 'dg056.ci')
    assert.equal(texto(p4.estoque), '—')
    assert.equal(p4.estoque.title, 'Sem estoque lido.')
    assert.equal(texto(p4.reposicao), '—')
    assert.equal(p4.reposicao.title, 'Sem estoque lido ou sem prazos configurados.')
    // Sem vendas_30d (API antiga): — no 30d e na Reposição (zero daria sobra falsa).
    const p6 = celulaDe(corpo, 'dg058.ci')
    assert.equal(texto(p6.vendas), '—')
    assert.equal(texto(p6.reposicao), '—')
    assert.equal(p6.reposicao.title, 'Sem as vendas dos últimos 30 dias.')
    // 7 × 60 ÷ 30 = 14 necessárias (a fração é conferida mais abaixo).
    assert.equal(texto(celulaDe(corpo, 'dg059.ci').reposicao), '−14')

    // Cabeçalhos explicados no balão (M-279: o do Estoque sem "Bling").
    assert.equal(fixas[6].title, 'Estoque, somando as tags do código.')
    assert.equal(fixas[7].title, 'Vendas dos últimos 30 dias (unidades). Kit e conjunto contam em cada peça.')
    assert.equal(
      fixas[8].title,
      'Reposição = Estoque − vendas 30d × 60 ÷ 30; a parte das vendas é arredondada para cima. '
      + 'Negativo (vermelho) = falta: é quanto comprar. Positivo = sobra além do prazo. Não desconta o que já está em lote aberto.',
    )
    // M-4: a caixa âmbar (tempo de reposição, tempo de estoque e a
    // explicação) saiu da tela.
    assert.equal(doc.querySelector('[data-formula-reposicao]'), null, 'sem a explicação da caixa âmbar')
    assert.doesNotMatch(texto(doc.body), /tempo de reposição|tempo de estoque/i, 'sem os dois prazos antigos')

    // M-281 (02/12/2026): o "reposição:" (select) saiu; a Reposição filtra
    // pelo "Filtrar" do Layout ▾ (Falta, Sem dado, Sobra, como antes).
    assert.ok(![...doc.querySelectorAll('select')].some((s) => s.closest('label')?.textContent.includes('reposição:')), 'sem o select reposição')
    // Campo "Reposição [60] dias" na barra: logo depois do Excel ▾ e antes do
    // "+ Criar lote" e de "N produtos · N lotes" (M-409), com a conta no balão.
    const prazo = doc.querySelector('[data-prazo-reposicao]')
    assert.ok(prazo, 'campo Reposição')
    // O compilador do Vue tira o espaço entre <span> e <input>: confere os
    // rótulos um a um (o textContent junto daria "Reposiçãodias").
    assert.deepEqual([...prazo.querySelectorAll('span')].map(texto), ['Reposição', 'dias'])
    assert.equal(prazo.querySelector('input').value, '60')
    assert.equal(prazo.title, fixas[8].title, 'balão com a mesma conta da coluna')
    assert.equal(prazo.previousElementSibling?.getAttribute('data-acao'), 'excel', 'logo depois do Excel ▾')
    assert.equal(texto(prazo.nextElementSibling), 'Criar lote')
    assert.equal(texto(prazo.nextElementSibling.nextElementSibling), '7 produtos · 2 lotes', 'a contagem no fim')
    const skus = () => estado.filteredProducts.map((p) => p.sku)
    const reposicao = (...marcadas) => estado.definirDesmarcadas('reposicao', ['falta', 'sem_dado', 'sobra'].filter((v) => !marcadas.includes(v)))
    assert.equal(estado.filteredProducts.length, CELULAR.length, 'todos = a lista inteira')
    reposicao('falta')
    assert.deepEqual(skus(), ['dg053.ci', 'dg059.ci'])
    reposicao('sobra')
    assert.deepEqual(skus(), ['dg054.ci', 'dg055.ci', 'dg057.ci'], 'zero entra na sobra')
    reposicao('sem_dado')
    assert.deepEqual(skus(), ['dg056.ci', 'dg058.ci'])
    estado.search = 'dg058'
    assert.deepEqual(skus(), ['dg058.ci'], 'em AND com a busca')
    // Filtro sem resultado: a grade diz que é o filtro e oferece limpar, em
    // vez de mandar criar produto (são 7 na categoria).
    estado.search = 'dg054'
    reposicao('falta')
    assert.deepEqual(skus(), [], 'dg054 é sobra: nada falta')
    const vazia = linhaVazia(await deNovo())
    assert.equal(texto(vazia), MSG_FILTRO)
    assert.equal(texto(vazia.querySelector('button')), 'Limpar filtro')
    // Só a busca também conta como filtro.
    estado.definirDesmarcadas('reposicao', [])
    estado.search = 'nao-existe'
    assert.equal(texto(linhaVazia(await deNovo())), MSG_FILTRO)
    // M-990 (16/12/2026): a Cotação é a lista dela (components/ImportacaoCotacao.vue, com a busca
    // dela): a busca e a reposição da aba Compras não vão para lá, e a grade não aparece.
    reposicao('sem_dado')
    estado.tab = 'cotacao'
    {
      const d = await deNovo()
      assert.equal(d.querySelector('[data-cotacao]')?.getAttribute('data-cotacao'), 'celular', 'a Cotação do departamento')
      assert.ok(!d.querySelector('.estoque-grid'), 'sem a grade da Compras')
      assert.ok(!texto(d.body).includes('Nenhum produto'), 'sem a linha vazia da Compras')
    }
    estado.tab = 'mala'
    // "Limpar filtro" zera a busca e os filtros (M-281: limpa tudo).
    estado.limparFiltro()
    assert.equal(estado.search, '')
    assert.deepEqual(estado.desmarcadasDe('reposicao'), [])
    assert.equal(estado.filtroLigado('reposicao'), false)
    assert.equal(estado.filteredProducts.length, CELULAR.length)

    // Mexer no prazo recalcula na hora, sem recarregar os produtos.
    const antes = chamadas.length
    // Só o prazo de reposição entra: 100 × 90 ÷ 30 = 300 (o tempo de
    // estoque 30 da row não soma).
    estado.config.tempo_reposicao = 90
    assert.equal(estado.reposicaoDe(estado.products[0]).valor, -300)
    const doc2 = await deNovo()
    assert.equal(texto(celulaDe(grade(doc2).corpo, 'dg053.ci').reposicao), '−300')
    assert.match(doc2.querySelector('[data-prazo-reposicao]').title, /× 90 ÷ 30/)
    assert.equal(
      celulaDe(grade(doc2).corpo, 'dg053.ci').reposicao.title,
      '100 vendas em 30 dias × 90 dias ÷ 30 = 300 necessárias; estoque 0 → faltam 300 (comprar 300).',
    )
    // Mexer no tempo de estoque (que ainda está na row) não muda nada.
    estado.config.tempo_estoque = 500
    assert.equal(estado.reposicaoDe(estado.products[0]).valor, -300, 'tempo de estoque fora da conta')
    estado.config.tempo_estoque = 30
    // 7 × 45 ÷ 30 = 10,5 → 11 necessárias: −11 (e não −10).
    estado.config.tempo_reposicao = 45
    assert.equal(estado.reposicaoDe(estado.products.find((p) => p.sku === 'dg059.ci')).valor, -11)
    estado.config.tempo_reposicao = ''
    assert.equal(estado.reposicaoDe(estado.products[0]), null, 'prazo apagado: sem conta')
    assert.match(estado.formulaReposicao, /× \? ÷ 30/)
    assert.equal(chamadas.length, antes, 'nada foi buscado na API')
    // O @change grava SÓ o prazo e não recarrega a grade (100 × 75 ÷ 30 = 250).
    estado.config.tempo_reposicao = 75
    await estado.saveConfig('tempo_reposicao')
    assert.deepEqual(chamadas.slice(antes).map((c) => `${c.method} ${c.url}`), ['PATCH /api/importacao/config?categoria=celular'])
    assert.deepEqual(chamadas.at(-1).body, { tempo_reposicao: 75 })
    assert.equal(estado.reposicaoDe(estado.products[0]).valor, -250)
    // O tempo de estoque da row mudou no servidor depois que esta tela abriu:
    // gravar a reposição não volta ele a 30, e a conta continua só com a
    // reposição (100 × 90 ÷ 30 = 300).
    const prazos = () => ({ tempo_reposicao: estado.config.tempo_reposicao, tempo_estoque: estado.config.tempo_estoque })
    servidor.tempo_estoque = 40
    estado.config.tempo_reposicao = 90
    await estado.saveConfig('tempo_reposicao')
    assert.deepEqual(chamadas.at(-1).body, { tempo_reposicao: 90 })
    assert.deepEqual({ ...servidor }, { tempo_reposicao: 90, tempo_estoque: 40 }, 'o 40 do servidor fica')
    assert.deepEqual(prazos(), { tempo_reposicao: 90, tempo_estoque: 40 }, 'a tela fica com a resposta inteira')
    assert.equal(estado.reposicaoDe(estado.products[0]).valor, -300)
    // Prazo recusado pelo servidor: a tela volta ao que está salvo (90).
    for (const ruim of [1000, '', -1]) {
      estado.config.tempo_reposicao = ruim
      await estado.saveConfig('tempo_reposicao')
      assert.deepEqual(chamadas.slice(-2).map((c) => [c.method, c.body]), [['PATCH', { tempo_reposicao: ruim }], ['GET', undefined]])
      assert.deepEqual(prazos(), { tempo_reposicao: 90, tempo_estoque: 40 }, `${JSON.stringify(ruim)} recusado volta ao salvo`)
      assert.match(estado.errorText, /^Prazo inválido: use um número inteiro de dias, de 0 a 999\./)
      assert.equal(estado.reposicaoDe(estado.products[0]).valor, -300)
    }
    estado.errorText = null

    // M-279: o "Enviar" (coluna Bling) e a lixeira do produto saíram da tela.
    assert.equal(estado.sendToBling, undefined)
    assert.equal(estado.removeProduct, undefined)
    assert.ok(!chamadas.some((c) => /sync-bling|\/products\/[^/?]+$/.test(c.url)), 'nada de enviar ou apagar produto')
  }

  // ═════════════════════════════════════════════ Mala (admin)
  {
    const lotes = [lote('ml25', 'ML25', { transportadora: null, taxa: null, frete_pct: null, adicional: null })]
    const { doc } = await abrir({ cat: 'mala', produtos: MALA, lotes })
    const { tabela, linhasCab, fixas, colunas, corpo } = grade(doc)
    assert.deepEqual(fixas.map(texto), ROTULOS)
    assert.doesNotMatch(texto(tabela.querySelector('thead')), FORA)
    assert.equal(linhasCab.length, 2)
    for (const th of fixas) assert.equal(th.rowSpan, 2)
    assert.equal(linhasCab[0].querySelector('th.lote-nome').colSpan, 2)
    // M-279: a Mala também gruda a Descrição (cabeçalho + cada linha) e só ela;
    // sem sombra depois da Reposição (M-240).
    assert.equal(tabela.querySelectorAll('.sticky').length, 1 + MALA.length)
    assert.equal(tabela.querySelectorAll('.sticky.col-descricao').length, 1 + MALA.length)
    assert.equal(tabela.querySelectorAll('.lote-divider-anchor').length, 0)
    assert.deepEqual([...linhasCab.at(-1).children].map(texto), ['Quant', 'Total'])
    assert.deepEqual(fixas.slice(0, 9).map((th) => th.style.minWidth), LARGURAS.map((w) => `${w}px`))
    assert.equal(colunas, COLUNAS_ESQUERDA + lotes.length * 2)
    for (const tr of corpo) assert.equal(tr.children.length, colunas)
    assert.equal(fixas[6].title, 'Estoque do código.')
    // Reposição 150 dias (o tempo de estoque 30 não soma).
    const m1 = celulaDe(corpo, 'a015')
    assert.equal(texto(m1.reposicao), '−5')
    assert.ok(m1.reposicao.classList.contains(VERMELHO))
    assert.equal(texto(celulaDe(corpo, 'b045.18').reposicao), '1633')
    assert.match(fixas[8].title, /× 150 ÷ 30/)
    assert.equal(doc.querySelector('[data-prazo-reposicao] input').value, '150', 'o campo da barra de filtros também na Mala')
  }

  // ═════════════════════════════════════════════ linha "nenhum produto"
  for (const [cat, auth, porLote, lotes] of [
    ['celular', ADMIN, 3, [lote('l1', 'AG232'), lote('l2', 'AG233')]],
    ['mala', LEITOR, 2, [lote('ml25', 'ML25')]],
    ['eletro', ADMIN, 2, []],
  ]) {
    const { doc, estado, deNovo } = await abrir({ cat, produtos: [], lotes, auth })
    const { colunas, linhasCab, fixas } = grade(doc)
    // M-279: sem as colunas Bling e excluir, para quem edita também.
    assert.equal(colunas, COLUNAS_ESQUERDA + lotes.length * porLote, `${cat}: colunas do cabeçalho`)
    // Sem lote: só as colunas da esquerda, numa linha só (sem rowspan).
    assert.equal(linhasCab.length, lotes.length ? 2 : 1, `${cat}: linhas do cabeçalho`)
    if (!lotes.length) {
      assert.equal(linhasCab[0].className, 'cab-unica')
      for (const th of fixas) assert.ok(!th.hasAttribute('rowspan'), `${cat}: ${texto(th)} sem rowspan`)
    }
    // Lista vazia de verdade: "Nenhum produto.", mesmo com filtro ligado
    // (limpar não traria nada).
    assert.equal(texto(linhaVazia(doc)), MSG_VAZIA[cat])
    estado.search = 'dg'
    estado.definirDesmarcadas('reposicao', ['sobra', 'sem_dado'])
    assert.equal(texto(linhaVazia(await deNovo())), MSG_VAZIA[cat], `${cat}: sem produto nenhum, com filtro`)
    if (cat === 'celular') {
      // M-990: o "Nenhum produto na cotação" é da lista (tests/importacao-cotacao-m990.cjs).
      estado.tab = 'cotacao'
      assert.equal((await deNovo()).querySelector('[data-cotacao]')?.getAttribute('data-cotacao'), 'celular')
      estado.tab = 'mala'
    }
    // M-279: sem "Criar produto" (nem a janela dele).
    assert.equal(estado.openCreateModal, undefined)
    assert.ok(![...doc.querySelectorAll('button')].some((b) => /Criar produto/.test(texto(b))), `${cat}: sem o botão Criar produto`)
    assert.ok(![...doc.querySelectorAll('h3')].some((h) => texto(h) === 'Criar produto'), `${cat}: sem a janela`)
  }

  // ═════════════════════ Categorias na ordem de todas as telas (M-23, 23/11/2026:
  // alfabética — Celular, Eletro, Mala); Kit → Certificações
  {
    const botoes = (doc) => [...doc.querySelectorAll('button')].map(texto)
    // M-803 (11/12/2026): sem ?cat= abre no Gerente (a 1ª aba; o departamento de entrada continua o
    // Celular, sem nada dele lido); as sub-abas do departamento, pelo ?cat=celular.
    {
      const sem = await abrir({ cat: undefined, produtos: CELULAR, lotes: [] })
      assert.equal(sem.estado.abaGerente, true)
      assert.equal(sem.estado.categoria, 'celular')
      assert.deepEqual(botoes(sem.doc).filter((b) => /^(Gerente|Celular|Mala|Eletro|Lote)$/.test(b)), ['Gerente', 'Celular', 'Eletro', 'Lote', 'Mala'])
      assert.ok(!sem.chamadas.some((c) => c.url.startsWith('/api/importacao/products')), 'nada do departamento é lido')
    }
    const { doc, estado, chamadas, deNovo } = await abrir({ cat: 'celular', produtos: CELULAR, lotes: [] })
    assert.equal(estado.categoria, 'celular')
    const cats = botoes(doc).filter((b) => /^(Celular|Mala|Eletro)$/.test(b))
    assert.deepEqual(cats, ['Celular', 'Eletro', 'Mala'], 'M-23: ordem alfabética')
    assert.ok(!chamadas.some((c) => c.url.startsWith('/api/importacao/kit')), 'nada da aba Kit é carregado')
    // M-517 (05/12/2026): a sub-aba "Importação" virou "Compras" (mesmo lugar, mesma ordem).
    // M-990 (16/12/2026): + o Simulador, a última nos três departamentos.
    const abas = (d) => botoes(d).filter((b) => ['Compras', 'Importação', 'Resumo', 'Cotação', 'Certificações', 'Frete', 'Kit', 'Simulador'].includes(b))
    assert.deepEqual(abas(doc), ['Compras', 'Resumo', 'Cotação', 'Certificações', 'Frete', 'Simulador'])
    // M-279: o Recarregar saiu de todas as sub-abas (a tela se relê sozinha).
    for (const aba of ['mala', 'resumo', 'cotacao', 'frete', 'simulador']) {
      estado.tab = aba
      assert.ok(!botoes(await deNovo()).includes('Recarregar'), `${aba}: sem Recarregar`)
    }
    estado.tab = 'simulador'
    {
      const d = await deNovo()
      assert.ok(d.querySelector('[data-simulador]'), 'aba Simulador mostra o Simulador')
      assert.ok(!d.querySelector('[data-cotacao]') && !d.querySelector('.estoque-grid'), 'só o Simulador')
    }
    estado.tab = 'certificacoes'
    const d2 = await deNovo()
    assert.ok(d2.querySelector('[data-certificacoes]'), 'aba Certificações mostra a tela de Certificações')
    assert.ok(!botoes(d2).includes('Recarregar'), 'o Recarregar da Importação some (a tela tem o dela)')
    for (const cat of ['mala', 'eletro']) {
      const { doc: d } = await abrir({ cat, produtos: [], lotes: [] })
      assert.deepEqual(abas(d), ['Compras', 'Resumo', 'Cotação', 'Certificações', 'Simulador'], `${cat}: abas`)
    }
    // Quem vê Compras mas não vê Certificações não ganha a aba.
    const { doc: d3 } = await abrir({ cat: 'mala', produtos: [], lotes: [], auth: LEITOR })
    assert.deepEqual(abas(d3), ['Compras', 'Resumo', 'Cotação', 'Simulador'])
    const comCert = { isAdmin: false, user: { role: 'user', permissions: { importacao: { view: true }, financeiro_suprimentos: { view: true } } } }
    const { doc: d4 } = await abrir({ cat: 'mala', produtos: [], lotes: [], auth: comCert })
    assert.deepEqual(abas(d4), ['Compras', 'Resumo', 'Cotação', 'Certificações', 'Simulador'])
    // M-280 (02/12/2026): a aba "Lote" à direita de Mala, igual às outras. M-409 (03/12/2026): sem
    // contagem nenhuma; o resumo dos lotes continua lido (o rodapé do painel usa). M-803 (11/12/2026):
    // o Gerente na frente e os departamentos + Lote em A–Z.
    const fileira = [...doc.querySelector('.abas-padrao').children]
    assert.deepEqual(fileira.map(texto), ['Gerente', 'Celular', 'Eletro', 'Lote', 'Mala'])
    assert.ok(fileira.every((b) => b.classList.contains('aba-padrao')))
    assert.ok(chamadas.some((c) => c.url === '/api/importacao/lotes/resumo'), 'lido com os contadores')
  }

  // ═════════════════════ M-280 (02/12/2026): ?cat=lote não é departamento
  {
    const { doc, estado, chamadas } = await abrir({ cat: 'lote', produtos: CELULAR, lotes: [] })
    assert.equal(estado.abaLote, true)
    assert.equal(estado.categoria, 'celular')
    assert.deepEqual(chamadas.map((c) => c.url), ['/api/importacao/categoria-counts'], 'nada do departamento é lido')
    assert.ok(!chamadas.some((c) => /categoria=lote/.test(c.url)), 'nenhuma rota recebe categoria=lote')
    const fileira = [...doc.querySelector('.abas-padrao').children]
    // M-803: Gerente, Celular, Eletro, Lote, Mala.
    assert.deepEqual(fileira.map((b) => b.classList.contains('aba-ativa')), [false, false, false, true, false], 'só a Lote acesa')
    assert.equal(doc.querySelectorAll('.abas-padrao').length, 1, 'sem sub-abas')
    assert.equal(doc.querySelector('table.estoque-grid'), null)
  }

  // ═════════════════════ M-668 (08/12/2026): "Lote" (M-410) e "Lotes fechados" saíram do Layout (são
  // do botão "Lotes ▾" da barra: importacao-m410.cjs). As duas chaves já guardadas no navegador são
  // ignoradas, e o Layout › Limpar não esconde lote.
  {
    const { COLUNAS_LAYOUT, lerColunasOcultas } = LIBS['~/lib/importacaoFiltros']
    assert.deepEqual(COLUNAS_LAYOUT.map((c) => c.chave),
      ['produto_modelo', 'produto_modelo_fabricante', 'cor', 'codigo', 'custo', 'estoque', 'vendas_30d', 'reposicao'])
    const lotes = [lote('ab', 'AG300'), lote('fe', 'AG232', { is_aberto: false, fechamento: '2026-09-01' })]
    const { estado, deNovo } = await abrir({ cat: 'celular', produtos: CELULAR, lotes })
    const nomes = async () => [...(await deNovo()).querySelectorAll('table.estoque-grid th.lote-nome')].map(texto)
    const fixas = async () => grade(await deNovo()).fixas.map(texto)
    assert.deepEqual(await nomes(), ['AG300', 'AG232'])
    // colunasOcultas="lote,lotes_fechados,cor" (guardada de antes): os lotes aparecem e a Cor segue escondida.
    estado.colunasOcultas = lerColunasOcultas('lote,lotes_fechados,cor')
    assert.deepEqual(estado.colunasOcultas, ['cor'])
    assert.deepEqual([await nomes(), await fixas()], [['AG300', 'AG232'], ROTULOS.filter((r) => r !== 'Cor')])
    // Quem tinha clicado em "Limpar" antes (as 10 caixinhas de então): os lotes continuam todos.
    estado.colunasOcultas = lerColunasOcultas('produto_modelo,produto_modelo_fabricante,cor,codigo,custo,estoque,vendas_30d,reposicao,lote,lotes_fechados')
    assert.deepEqual([await nomes(), await fixas()], [['AG300', 'AG232'], ['Descrição']])
    // Layout › Limpar de agora: só as 8 colunas; não esconde lote.
    estado.marcarColunasLayout(true)
    estado.marcarColunasLayout(false)
    assert.deepEqual([estado.colunasOcultas.length, await nomes(), await fixas()], [8, ['AG300', 'AG232'], ['Descrição']])
    estado.marcarColunasLayout(true)
    // Quem esconde lote é a Situação do menu Lotes.
    estado.marcarSituacaoLote('fechado', false)
    assert.deepEqual([await nomes(), await fixas()], [['AG300'], ROTULOS])
    estado.marcarSituacaoLote('fechado', true)
    estado.marcarSituacaoLote('aberto', false)
    assert.deepEqual(await nomes(), ['AG232'], 'só os fechados')
  }

  // ═════════════════════ M-520 (06/12/2026): sem DUIMP e NCM nos 3 departamentos — cabeçalho,
  // células e larguras; o 1º lote logo depois da Reposição (16px); cabeçalho de 2 linhas, Descrição
  // parada e a linha vazia com as colunas de agora. A duimp e o ncm que a API ainda manda não aparecem.
  {
    const comDuimp = (p) => ({ ...p, duimp: '26BR0001329175-1', ncm: '8517.13.00' })
    const ELETRO = MALA.map((p) => ({ ...p, categoria: 'eletro' }))
    for (const [cat, produtos, porLote, lotes] of [
      ['celular', CELULAR, 3, [lote('l1', 'AG001'), lote('l2', 'AG299'), lote('l3', 'AG300'), lote('l4', 'i30')]],
      ['eletro', ELETRO, 2, [lote('e1', 'EL02')]],
      ['mala', MALA, 2, [lote('ml25', 'ML25'), lote('ml27', 'ML27')]],
    ]) {
      const { doc, estado, deNovo } = await abrir({ cat, produtos: produtos.map(comDuimp), lotes })
      const { tabela, linhasCab, fixas, colunas, corpo } = grade(doc)
      // Cabeçalho: as 9 da esquerda (rowspan 2) e, logo depois da Reposição, o nome do 1º lote.
      assert.deepEqual(fixas.map(texto), ROTULOS, `${cat}: cabeçalho`)
      assert.doesNotMatch(texto(tabela.querySelector('thead')), /DUIMP|NCM/, `${cat}: sem DUIMP e NCM no cabeçalho`)
      assert.equal(linhasCab.length, 2, `${cat}: 2 linhas no cabeçalho`)
      for (const th of fixas) assert.equal(th.rowSpan, 2, `${cat}: rowspan ${texto(th)}`)
      const [primeiro] = linhasCab[0].querySelectorAll('th.lote-nome')
      assert.equal(fixas.at(-1).nextElementSibling, primeiro, `${cat}: o 1º lote logo depois da Reposição`)
      assert.ok(primeiro.classList.contains('lote-inicio'), `${cat}: com os 16px`)
      // Larguras: as 9 da prévia; nenhuma das duas que saíram (140 e 76).
      assert.deepEqual(fixas.map((th) => [th.style.width, th.style.minWidth]), LARGURAS.map((w) => [`${w}px`, `${w}px`]), `${cat}: larguras`)
      assert.ok(![...tabela.querySelectorAll('th, td')].some((c) => /^(140|76)px$/.test(c.style.width) || /^(140|76)px$/.test(c.style.minWidth)), `${cat}: sem as larguras da DUIMP e do NCM`)
      // Só a Descrição parada.
      assert.deepEqual(fixas.map((th) => th.classList.contains('sticky')), ROTULOS.map((_, i) => i === 0), `${cat}: só a Descrição gruda`)
      // Células: 9 + as dos lotes, a Quant do 1º lote logo depois da Reposição; nenhum campo fora dos lotes.
      assert.equal(colunas, ROTULOS.length + lotes.length * porLote, `${cat}: colunas`)
      assert.equal(estado.colunasGrade, colunas)
      for (const tr of corpo) {
        assert.equal(tr.children.length, colunas, `${cat}: células da linha`)
        assert.equal(tr.children[9].className, 'lote-quant-cell lote-inicio', `${cat}: a Quant do 1º lote logo depois da Reposição`)
        assert.ok(tr.children[0].classList.contains('sticky'))
        for (const td of [...tr.children].slice(0, 9)) assert.equal(td.querySelector('input, select'), null, `${cat}: as 9 da esquerda sem campo`)
        assert.doesNotMatch(texto(tr), /26BR0001329175-1|8517\.13\.00/, `${cat}: a duimp e o ncm da API não aparecem`)
        for (const i of tr.querySelectorAll('input')) {
          assert.ok(i.closest('td.lote-quant-cell') || i.dataset.lote, `${cat}: só campos dos lotes`)
          assert.ok(!/26BR|4202/.test(i.getAttribute('placeholder') || ''), `${cat}: sem os exemplos da DUIMP e do NCM`)
        }
      }
      // A linha vazia ocupa as colunas de agora.
      estado.search = 'nao-existe'
      const vazia = linhaVazia(await deNovo())
      assert.equal(vazia.children[0].colSpan, ROTULOS.length + lotes.length * porLote, `${cat}: colspan da linha vazia`)
      estado.search = ''
      // Sem lote à vista (M-668: menu Lotes › Situação "Aberto" desmarcada): uma linha só, com as 9.
      estado.marcarSituacaoLote('aberto', false)
      const semLote = grade(await deNovo())
      assert.deepEqual([semLote.linhasCab.length, semLote.colunas, estado.colunasGrade], [1, 9, 9], `${cat}: sem lote`)
      estado.marcarSituacaoLote('aberto', true)
    }
  }

  console.log('Importação: colunas Descrição…Reposição, cabeçalho em 2 linhas, sem Recarregar ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
