// node tests/tema-m239-marketing-conciliacao-consorcio-sfc.cjs — M-239 (02/12/2026, Prévia 68
// aprovada pelo dono): Marketing, Conciliação e Consórcio no padrão novo das tabelas e das abas.
// As classes comuns (.abas-padrao/.aba-padrao/.aba-ativa, .tabela-padrao, .nome-tabela) e as
// variáveis do tema moram no globals.css (pedido da base do tema, M-235); aqui só se trava que
// cada tela LIGA as classes e TIRA na origem o que venceria a comum:
//  - abas: todas as fileiras viram botões (.abas-padrao/.aba-padrao/.aba-ativa), sem o fundo
//    cinza em volta nem a aba branca antiga; na Conciliação as duas fileiras na mesma linha, 28px;
//  - tabelas de dados: .tabela-padrao e UMA moldura (a de fora: 0,75px, raio 4px); saem borda,
//    fundo, listra, hover, maiúsculas e negrito próprios (negrito só nos totais), .table-card;
//  - Conferência: sem azul-marinho, bege, grade e listra (o estilo da planilha está travado no
//    marketing-conferencia-sfc); Criativos: células sem borda, filtro de equipe ligado cheio;
//  - Conciliação: barras azul-marinho → .nome-tabela; linha âmbar branca (a vermelha fica); a
//    escolhida com aria-selected; recuo 4px/9px no início de grupo (selo inteiro);
//  - Margem: SÓ embutida na Conciliação (sem linha grossa, sem cor de plataforma e de coluna);
//    em /margem, nada muda (renderizado com embutido=false e true);
//  - Consórcio: sem verde, grade, listra, creme (.cell-input) e cinza (.calc); moldura única;
//  - títulos 22px/600 e caixinhas/bolinhas em accent-primary.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileTemplate, compileStyle } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
const sfc = (rel) => parse(ler(rel), { filename: rel }).descriptor
const tplDe = (rel) => sfc(rel).template.content
const estiloDe = (rel) => (sfc(rel).styles.find((s) => s.scoped) || { content: '' }).content
const semComentario = (css) => css.replace(/\/\*[\s\S]*?\*\//g, '')
const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const conta = (txt, re) => (txt.match(re) || []).length

// ------------------------------------------------------------------ abas
const ABAS = {
  // 04/12/2026: a Conferência saiu do Marketing (4 abas) e virou sub-aba da Tabela de Preços;
  // a fileira Shopee | Mercado Livre | Amazon dela deu lugar ao filtro de caixinha "Plataforma ▾".
  // M-722 (10/12/2026): + a aba Gerente (a 1ª desde a M-796).
  'pages/marketing.vue': 5,
  'components/MarketingRoteiros.vue': 3,
  'components/MarketingDesempenho.vue': 3, // Todas as marcas, v-for das marcas, v-for dos dias
  'components/MarketingDesempenhoVideos.vue': 1,
  'components/MarketingDesempenhoInvestir.vue': 2,
  'components/MarketingDesempenhoMaisVistos.vue': 1,
  'pages/conciliacao.vue': 2,
}
for (const [rel, n] of Object.entries(ABAS)) {
  const t = tplDe(rel)
  assert.ok(t.includes('class="abas-padrao"'), `${rel}: fileira .abas-padrao`)
  assert.equal(conta(t, /class="aba-padrao"/g), n, `${rel}: ${n} botões .aba-padrao`)
  assert.ok(conta(t, /'aba-ativa'/g) >= 1, `${rel}: a aberta com .aba-ativa`)
  for (const fora of ['bg-background shadow-sm', 'bg-background font-medium shadow-sm', 'hover:bg-background/60']) {
    assert.ok(!t.includes(fora), `${rel}: sem a aba branca antiga (${fora})`)
  }
}
{
  const t = tplDe('components/MarketingRoteiros.vue')
  // ícone e contador na letra da aba: sem a bolinha cheia do contador nem o recuo próprio do ícone
  assert.ok(!/<(NotebookPen|Users|Inbox) class="mr-1 inline/.test(t), 'ícone sem recuo próprio (a aba põe 6px)')
  assert.match(t, /<span\s+v-if="requisicoes\.length \+ conceitos\.length"\s+class="tabular-nums"\s+>\{\{ requisicoes\.length \+ conceitos\.length \}\}<\/span>/, 'contador só o número, sem parênteses')
  assert.ok(!t.includes('>({{ requisicoes.length + conceitos.length }})<'), 'sem parênteses em volta do contador')
}
{
  // Conciliação: as duas fileiras na mesma linha, 28px entre elas; título 22px/600
  const t = tplDe('pages/conciliacao.vue')
  assert.match(t, /<h1 class="text-\[22px\] font-semibold">Conciliação<\/h1>\s*<div class="flex flex-wrap items-center gap-x-\[28px\] gap-y-2">\s*<div (?::key="montado \? 'plataformas' : 'plataformas-servidor'" )?class="abas-padrao">/) // M-764: a :key redesenha as abas depois de montar
  // M-764 (11/12/2026): as abas de plataforma vêm do cadastro (só as com loja): sem o "ativo"
  assert.match(t, /:class="!semMarketplace && tab === m\.key && 'aba-ativa'"/, 'a aba da plataforma marcada como antes')
  assert.doesNotMatch(t, /m\.ativo/, 'sem o campo ativo nas abas de plataforma')
  assert.match(t, /:class="\[visao === v\.key && 'aba-ativa', !v\.ativo && 'opacity-50 cursor-not-allowed'\]"/)
  assert.ok(!t.includes('border-b-2 -mb-px'), 'sem o sublinhado das abas')
}

// ------------------------------------------------------------------ títulos e caixinhas
// M-394: o título do Marketing vem do PageHeader (22px/600), igual ao da Tabela de Preços.
assert.match(tplDe('pages/marketing.vue'), /<PageHeader title="Marketing" \/>/)
// M-805: o Consórcio virou a aba da Contas: o título é o da Contas ("Contas", 22px/600) e a aba não
// tem título próprio.
assert.doesNotMatch(tplDe('components/ContasConsorcio.vue'), /<PageHeader|<h1/)
assert.match(tplDe('pages/financeiro/contas.vue'), /<h1 class="text-\[22px\] font-semibold tracking-\[-0\.55px\]">Contas<\/h1>/)
for (const rel of ['pages/conciliacao.vue', 'components/ContasConsorcio.vue', 'components/MarketingCriativos.vue', 'components/MarketingConferencia.vue']) {
  const t = tplDe(rel)
  // cada <input ... type="checkbox|radio"> (de uma ou várias linhas) tem accent-primary
  for (const m of t.matchAll(/<input\b[^>]*type="(?:checkbox|radio)"[^>]*>/g)) {
    assert.match(m[0], /accent-primary/, `${rel}: caixinha/bolinha na cor do tema: ${m[0].slice(0, 80)}`)
  }
}

// ------------------------------------------------------------------ Conferência (era Marketing › Conferência)
{
  const t = tplDe('components/MarketingConferencia.vue')
  assert.ok(!t.includes('abas-padrao') && !t.includes('role="tablist"'), 'sem fileira de abas: elas são do PrecosConferencia')
  // a tabela do Resumo é do ConferenciaResumoTabela (M-429)
  assert.equal(conta(t, /<table class="tabela-padrao/g), 2, 'lojas coletando e contas na .tabela-padrao')
  assert.equal(conta(t, /overflow-(?:x-)?auto rounded border-\[0\.75px\]/g), 2, 'UMA moldura, a de fora')
  assert.ok(!t.includes('table-card'), 'sem .table-card')
  assert.ok(!/<td class="whitespace-nowrap font-mono text-\[11px\] text-muted-foreground">/.test(t), 'célula preta, letra do sistema')
}

// ------------------------------------------------------------------ Marketing › Criativos
{
  const t = tplDe('components/MarketingCriativos.vue')
  const ini = t.indexOf(`<div v-if="statusFilter !== 'fila'" class="rounded border-[0.75px]`)
  assert.ok(ini > 0, 'tabela dos criativos com UMA moldura')
  const tabelas = t.slice(ini, t.indexOf(`<p v-if="statusFilter !== 'fila'" class="text-xs text-muted-foreground">`))
  assert.equal(conta(tabelas, /<table class="tabela-padrao w-full border-collapse">/g), 2, 'criativos e fila do robô')
  assert.equal(conta(tabelas, /rounded border-\[0\.75px\] overflow-auto/g), 2)
  for (const fora of ['border border-border', 'hover:bg-accent/30', 'bg-muted z-10', 'font-medium border-b', 'text-sm border-collapse']) {
    assert.ok(!tabelas.includes(fora), `Criativos sem ${fora}`)
  }
  // a linha nova (bg-blue-) e o contorno de edição ficam
  assert.match(tabelas, /<tr v-if="canEdit" class="bg-blue-50\/40 dark:bg-blue-900\/10">/)
  assert.ok(conta(tabelas, /'ring-2 ring-blue-500 ring-inset bg-background': isEditing/g) >= 4, 'contorno de edição')
  assert.ok(conta(tabelas, /'bg-emerald-50 dark:bg-emerald-900\/20': isFlashed/g) >= 4, 'recém-gravada em verde')
  // campos da linha nova: texto simples, no centro, caixinha só no foco
  assert.equal(conta(tabelas, /appearance-none rounded border border-transparent bg-transparent px-1\.5 py-1 text-center \[text-align-last:center\] focus:border-ring focus:bg-white focus:outline-none/g), 4)
  // fila do robô: o traço de onde o item vai cair ao arrastar vence a .tabela-padrao (que zera
  // a borda de cima e põe 1px cinza embaixo): com !important
  const scr = sfc('components/MarketingCriativos.vue').scriptSetup.content
  const drop = scr.slice(scr.indexOf('function filaDropClass'), scr.indexOf('}', scr.indexOf('function filaDropClass')) + 1)
  assert.match(drop, /'\[&>td\]:!border-t-2 \[&>td\]:!border-t-primary'/, 'traço em cima visível')
  assert.match(drop, /'\[&>td\]:!border-b-2 \[&>td\]:!border-b-primary'/, 'traço embaixo visível')
  assert.ok(!/\[&>td\]:border-[tb]-/.test(drop), 'sem o traço sem !important (sumiria)')
  // filtro de equipe ligado: cheio na cor do tema
  assert.match(t, /:class="equipeFiltro !== null \? 'border-primary bg-primary text-primary-foreground' : 'bg-background'"/)
  assert.ok(!t.includes(`'border-primary text-primary': equipeFiltro`), 'sem o filtro ligado só contornado')
}

// ------------------------------------------------------------------ Conciliação
{
  const t = tplDe('pages/conciliacao.vue')
  // as barras azul-marinho das tabelas viraram nome da tabela; ficam só as das janelas (NÃO MEXER)
  assert.equal(conta(t, /bg-\[#1f3a5f\] px-3 py-2 text-xs font-semibold text-white/g), 2, 'só as janelas (enviar transações, Melhor Envio)')
  assert.equal(conta(t, /class="nome-tabela flex items-center justify-between rounded-t px-3 py-1\.5"/g), 2, 'Pedidos e Raio-X')
  assert.match(t, /<div class="nome-tabela pt-1">Movimentos deste pedido<\/div>/)
  assert.ok(!t.includes('font-normal text-slate-300'), 'texto da direita preto')
  assert.equal(conta(t, /<table class="tabela-padrao w-full border-collapse">/g), 3, 'Pedidos, comparativo e movimentos')
  // Pedidos: sem hover, sem âmbar; a vermelha e a escolhida ficam
  const ped = t.slice(t.indexOf('<span>Pedidos — uma linha por pedido</span>'), t.indexOf('<span>Raio-X'))
  assert.ok(!ped.includes('hover:bg-muted/60') && !ped.includes('bg-amber-50/60'), 'sem hover próprio e sem linha âmbar')
  assert.match(ped, /'bg-red-50 dark:bg-red-950\/20'/, 'a vermelha fica')
  assert.match(ped, /:aria-selected="selecionado\?\.pedido_bling === p\.pedido_bling"/, 'a escolhida não pinta com o mouse')
  assert.ok(!/border-l-2|text-right|uppercase|tracking-wide|font-bold tabular/.test(ped.replace(/<span[^>]*>[^<]*<\/span>/g, '')), 'sem linha de grupo, alinhamento, maiúsculas e negrito próprios')
  assert.equal(conta(ped, /pl-\[9px\] pr-1 py-1/g), 15, '9px no início de cada grupo (5 + 5 + 5)')
  assert.match(ped, /<td class="whitespace-nowrap px-1 py-1 text-center">\{\{ fmtDia\(p\.data_pedido\) \}\}<\/td>/, 'Data no centro')
  assert.match(ped, /:class="!p\.liberado_em && 'text-muted-foreground'"/, '"prev." segue cinza (a legenda cita)')
}
for (const rel of ['components/ConciliacaoResumo.vue', 'components/ConciliacaoExtrato.vue', 'components/ConciliacaoFechamento.vue']) {
  const t = tplDe(rel)
  assert.ok(!t.includes('bg-[#1f3a5f]'), `${rel}: sem barra azul-marinho`)
  assert.ok(!t.includes('uppercase tracking-wide text-muted-foreground">\n') && !/<thead class="[^"]*uppercase/.test(t), `${rel}: cabeçalho sem maiúsculas`)
  assert.ok(!/<th [^>]*class="[^"]*\b(border-b|text-left|text-right)\b/.test(t), `${rel}: cabeçalho sem borda nem alinhamento próprios`)
  assert.ok(!t.includes('hover:bg-muted/40" @click') && !/class="cursor-pointer border-b hover/.test(t), `${rel}: sem hover próprio`)
  assert.ok(conta(t, /<table class="tabela-padrao w-full border-collapse">/g) >= 1, `${rel}: .tabela-padrao`)
  assert.ok(conta(t, /nome-tabela/g) >= 1, `${rel}: .nome-tabela`)
  assert.ok(!t.includes('rounded-md border bg-card">\n          <div class="flex items-center justify-between nome-tabela'), `${rel}: moldura de 0,75px`)
}
assert.equal(conta(tplDe('components/ConciliacaoResumo.vue'), /<table class="tabela-padrao/g), 5)
{
  const t = tplDe('components/ConciliacaoResumo.vue')
  const din = t.slice(t.indexOf('>Dinheiro nas plataformas</div>'), t.indexOf('</table>', t.indexOf('>Dinheiro nas plataformas</div>')))
  // M-765 (11/12/2026): a sobra "fase seguinte" saiu do Resumo (nunca aparecia)
  assert.doesNotMatch(din, /faseSeguinte|fase seguinte/, 'sem a linha "fase seguinte"')
  assert.equal(conta(din, /<tr class="font-bold">/g), 2, 'negrito só na soma por marketplace e na Empresa')
}
assert.equal(conta(tplDe('components/ConciliacaoFechamento.vue'), /<table class="tabela-padrao/g), 4)
assert.match(tplDe('components/ConciliacaoResumo.vue'), /:aria-selected="d\.dia === dados\.dia" :class="d\.dia === dados\.dia && 'bg-amber-50 dark:bg-amber-950\/20'"/, 'o dia escolhido segue marcado e fora do hover')
{
  // Extrato: a linha âmbar (pendente) virou branca; a vermelha (divergente) fica
  const s = sfc('components/ConciliacaoExtrato.vue').script?.content || sfc('components/ConciliacaoExtrato.vue').scriptSetup.content
  const rowCls = s.slice(s.indexOf('function rowCls'), s.indexOf('}', s.indexOf('function rowCls')) + 1)
  assert.ok(!rowCls.includes('amber'), 'pendente sem âmbar')
  assert.match(rowCls, /if \(m\.status === 'divergente'\) return 'bg-red-50 dark:bg-red-950\/20'/)
  assert.match(tplDe('components/ConciliacaoExtrato.vue'), /:aria-selected="selecionado\?\.id === m\.id"/)
  // M-268: faixa de totais (Saldo inicial … Diferença) sem listra vertical; o traço de cima fica.
  const t = tplDe('components/ConciliacaoExtrato.vue')
  const faixa = t.slice(t.indexOf('<div v-if="dados" class="grid grid-cols-3 border-t'), t.indexOf('{{ notaRodape }}'))
  assert.ok(faixa.includes('Diferença') && faixa.includes('rodape.inicial'), 'achou a faixa de totais')
  assert.ok(!/\bborder-(r|l|x)\b|divide-x/.test(faixa), 'totais do Extrato sem listra vertical')
  assert.equal(conta(faixa, /class="px-2 py-1\.5"/g), 7, 'mesmo espaço nos 7 quadros')
}

// ------------------------------------------------------------------ Margem (só embutida)
{
  const rel = 'components/MargemPainel.vue'
  const t = tplDe(rel)
  // linha grossa e cor de coluna NUNCA no class estático: só com !embutido
  for (const m of t.matchAll(/(?<![:\w-])class="([^"]*)"/g)) {
    assert.ok(!m[1].includes('border-l-[3px]'), `linha grossa fora do class estático: ${m[1]}`)
    assert.ok(!/\bbg-(amber|emerald|orange|blue)-50(\/40)? dark:bg-/.test(m[1]), `cor de coluna fora do class estático: ${m[1]}`)
  }
  assert.match(t, /:class="!embutido && \['border-t hover:brightness-95 dark:hover:brightness-110', platformRowBg\(r\.plataforma\)\]"/, 'cor de plataforma só fora da Conciliação')
  assert.match(t, /<table class="margem-tabela text-xs border-collapse" :class="embutido && 'tabela-padrao'">/)
  assert.match(t, /<div v-if="embutido" class="nome-tabela flex items-center rounded-t border-\[0\.75px\] border-b-0 px-3 py-1\.5">/)
  assert.match(t, /:class="embutido \? 'rounded-b border-\[0\.75px\]' : 'rounded border'"/)
  assert.match(t, /<div :class="embutido \? 'abas-padrao' : 'flex items-center gap-1 border-b'">/)
  const css = semComentario(estiloDe(rel))
  for (const fora of ['uppercase', 'letter-spacing', 'border-left-width', 'hsl(var(--muted)', 'font-size: 11px', 'tbody tr[class*="bg-"]']) {
    assert.ok(!css.includes(fora), `CSS do embutido sem ${fora}`)
  }

  // O cabeçalho renderizado: embutido sem linha grossa nem cor; /margem igual a antes.
  const ini = t.indexOf('<thead class="bg-background sticky top-0 z-20">')
  const thead = t.slice(ini, t.indexOf('</thead>', ini) + '</thead>'.length)
  const c = compileTemplate({ source: `<table>${thead}</table>`, filename: 'margem-thead.vue', id: 'margem-thead' })
  assert.deepEqual(c.errors, [])
  const mod = {}
  new Function('exports', 'require', transpile(c.code))(mod, require)
  const render = (estado) => renderToString(Vue.createSSRApp({ setup: () => estado, render: mod.render }))
  ;(async () => {
    const fora = await render({ embutido: false, isAdmin: true, canSeeFreteResultado: true })
    const dentro = await render({ embutido: true, isAdmin: true, canSeeFreteResultado: true })
    // (conferido contra o render do arquivo de antes, em 02/12/2026: 16 e 16, classes iguais)
    assert.equal(conta(fora, /border-l-\[3px\] border-gray-400 dark:border-gray-600/g), 16, '/margem: as linhas grossas de sempre')
    assert.equal(conta(fora, /bg-(amber|emerald|orange|blue)-50 dark:bg-/g), 16, '/margem: as cores de coluna de sempre')
    assert.ok(!dentro.includes('border-l-[3px]'), 'embutida: sem linha grossa')
    assert.ok(!/bg-(amber|emerald|orange|blue)-50/.test(dentro), 'embutida: células brancas (sem cor de coluna)')
    // embutida: cabeçalho no centro (a .tabela-padrao), à esquerda só Produto e Observação
    const thsEsq = [...dentro.matchAll(/<th[^>]*class="[^"]*\btext-(left|right)\b[^"]*"[^>]*>([^<]*)</g)].map((m) => m[1] + ':' + m[2])
    assert.deepEqual(thsEsq, ['left:Produto', 'left:Observação'], 'embutida: cabeçalho sem alinhamento próprio (fora Produto/Observação)')
    assert.ok(!/<th[^>]*class="[^"]*\b(text-muted-foreground|font-semibold)\b/.test(dentro), 'embutida: cabeçalho sem cinza nem meio-negrito próprios')
    assert.equal(conta(fora, /<th[^>]*class="[^"]*\btext-right\b/g), 14, '/margem: números à direita, como antes (14, igual ao arquivo de antes)')
    const foraNaoAdmin = await render({ embutido: false, isAdmin: false, canSeeFreteResultado: false })
    assert.match(foraNaoAdmin, /class="[^"]*border-l-\[3px\] border-gray-400 dark:border-gray-600[^"]*bg-blue-50 dark:bg-blue-900\/20[^"]*">Final<\/th>/, '/margem sem admin: a linha grossa no Final, como antes')

    // Uma linha do corpo renderizada: embutida no centro e preta (Data também; à esquerda só
    // Produto e Observação), sem meio-negrito; o vermelho/verde dos números fica. Em /margem, as
    // contas de antes (conferido contra o render do arquivo de antes, em 02/12/2026: 12/7/5/0/1).
    const iniB = t.indexOf('<tr\n            v-for="r in items"')
    const corpo = t.slice(iniB, t.indexOf('</tbody>', iniB))
    const cb = compileTemplate({ source: `<table><tbody>${corpo}</tbody></table>`, filename: 'margem-tbody.vue', id: 'margem-tbody' })
    assert.deepEqual(cb.errors, [])
    const modB = {}
    new Function('exports', 'require', transpile(cb.code))(modB, require)
    const nomes = [...new Set([...cb.code.matchAll(/_ctx\.(\w+)/g)].map((m) => m[1]))]
    const renderB = async (embutido) => {
      const estado = { embutido, isAdmin: true, canSeeFreteResultado: true, canEdit: true, editingSaldoEfetivo: null, editingObs: null, STATUS_OPTIONS: ['Pendente'],
        items: [{ bling_order_item_id: 1, plataforma: 'shopee', pedido_bling: '1', status: 'Pendente' }],
        // M-765: a coluna Plataforma mostra o nome do cadastro de plataformas
        plataformasDoCadastro: { nome: (c) => (c === 'shopee' ? 'Shopee' : c), ordem: () => 2 }, doCadastro: () => true }
      for (const n of nomes) if (!(n in estado)) estado[n] = /^(lucro|margem)FinalCls$/.test(n) ? () => 'text-emerald-600 dark:text-emerald-400' : () => ''
      const app = Vue.createSSRApp({ setup: () => estado, render: modB.render })
      app.config.warnHandler = () => {}
      for (const n of ['Loader2', 'Check', 'X', 'Pencil']) app.component(n, { render: () => null })
      return renderToString(app)
    }
    const tdCom = (h, cls) => conta(h, new RegExp(`<td[^>]*class="[^"]*\\b${cls}\\b[^"]*"`, 'g'))
    const bFora = await renderB(false)
    const bDentro = await renderB(true)
    // 17/12 (M-1081): saiu a coluna "Número" (font-medium) e o "Pedido Marketplace" ficou com o
    // font-medium dela (era cinza): uma célula cinza a menos, o resto como antes
    assert.deepEqual(['text-right', 'text-muted-foreground', 'font-medium', 'text-left', 'text-center'].map((c) => tdCom(bFora, c)), [12, 6, 5, 0, 1], '/margem: corpo como antes (sem a coluna Número)')
    assert.deepEqual(['text-right', 'text-muted-foreground', 'font-medium'].map((c) => tdCom(bDentro, c)), [0, 0, 0], 'embutida: corpo sem direita, cinza e meio-negrito próprios')
    assert.equal(tdCom(bDentro, 'text-left'), 2, 'embutida: à esquerda só Produto e Observação')
    assert.match(bDentro, /<td class="px-2 py-1 whitespace-nowrap text-center">/, 'embutida: Data no centro (a comum poria a 1ª coluna à esquerda)')
    assert.equal(conta(bDentro, /text-emerald-600 dark:text-emerald-400/g), 2, 'embutida: o verde/vermelho dos números fica (Lucro e Final)')
    assert.ok(bDentro.includes('justify-center') && !/class="flex items-center gap-2 justify-end"/.test(bDentro), 'embutida: Efetivo no centro')

    // ------------------------------------------------------------------ Consórcio
    {
      const rel2 = 'components/ContasConsorcio.vue' // M-805: a aba Consórcio da Contas
      const t2 = tplDe(rel2)
      // 03/12/2026 (M-401 a M-405): cabeçalho e células saem da lista de colunas (nomes, larguras e
      // alinhamento em tests/consorcio-filtros-imposto-sfc.cjs); o campo só aparece no foco.
      // M-805: entre a classe e o data-moldura, a altura de verdade da barra (:style).
      assert.match(t2, /<div class="[^"]*\boverflow-auto rounded border-\[0\.75px\][^"]*"(?: :style="[^"]*")? data-moldura[^>]*>\s*<table class="tabela-padrao w-full border-collapse">/, 'moldura única')
      for (const f of ['bg-emerald-800', 'uppercase', 'tracking-wide', 'even:bg-', 'hover:bg-amber', 'class="calc', 'text-right']) {
        assert.ok(!t2.includes(f), `Consórcio sem ${f}`)
      }
      assert.match(ler(rel2), /const COLUNAS: Coluna\[\] = \[\s*\{ chave: 'banco', rotulo: 'Banco',[^\n]*\n\s*\{ chave: 'credito', rotulo: 'Crédito',/, 'Banco é a primeira')
      assert.equal(conta(t2, /c\.chave === 'obs' \? 'text-left' : 'text-center'/g), 2, 'M-268: só a Observação vai para a esquerda (título e célula)')
      const css2 = semComentario(estiloDe(rel2))
      assert.ok(!/:global\(\.dark\)|\.dark\b/.test(css2), 'sem o escuro próprio')
      assert.ok(!/td\.calc|254 252 232|border: 1px solid hsl\(var\(--border\)\)|font-weight: 600/.test(css2), 'sem cinza, creme, grade e negrito')
      assert.match(css2, /\.cell-input \{[^}]*opacity: 0;[^}]*font-size: 12px;[^}]*text-align: inherit;[^}]*appearance: none;/, 'fora do foco, só o texto da célula')
      assert.match(css2, /\.cell-input::-webkit-inner-spin-button,\s*\.cell-input::-webkit-outer-spin-button \{\s*-webkit-appearance: none;/, 'sem seta')
      assert.match(css2, /\.cell-input:focus \{[^}]*height: 24px;[^}]*border: 0\.75px solid hsl\(var\(--ring\)\);[^}]*border-radius: 4px;[^}]*opacity: 1;/, 'caixinha só no foco')
      assert.deepEqual(compileStyle({ source: estiloDe(rel2), filename: rel2, id: 'data-v-x', scoped: true }).errors, [])
    }
    console.log('tema-m239-marketing-conciliacao-consorcio: ok')
  })().catch((e) => { console.error(e); process.exit(1) })
}
