// Run from apps/web: node tests/marketing-conferencia-sfc.cjs
//
// Conferência (06/10/2026; ML e Amazon desde 07/10/2026):
// components/MarketingConferencia.vue, a sub-aba "Conferência" da Tabela de Preços. Desde a
// M-425 (04/12/2026) as abas (Shopee | Mercado Livre | Amazon | TikTok e Resumo | Horário |
// Conferência) são do components/PrecosConferencia.vue (tests/pricing-conferencia-sfc.cjs);
// aqui a barra e o conteúdo de cada uma, e o que sobrou em pages/marketing.vue (as 4 abas e os
// endereços antigos).
//
// Trava o que a tela promete:
//  - a barra (M-427): Layout (centros de custo e modo de exibição) | Excel | Atualizar (uma
//    plataforma ou Geral, com a mensagem do servidor) | "Atualizado em"; sem Tipo, Gerar agora
//    nem aviso;
//  - o Layout vale no Resumo (M-429), no Horário (M-428) e no Excel (M-430); sem /api/segments
//    nada é filtrado;
//  - a rodada coletando aparece no andamento, que relê a cada 20 s, só com a aba visível e
//    montada; acabou, a aba aberta relê os números;
//  - só quem edita atualiza, cancela e mexe nas contas;
//  - a Conferência (M-431) é a lista das contas com tabela em Contas, com as colunas do Layout e o
//    filtro de Centro de custo do Resumo; marcar uma conta sem cadastro cria o cadastro;
//  - nela, arrastar a linha no Layout muda a ordem das colunas (M-480), só na memória, com a peça
//    comum de verdade (composables/useOrdemColunas.ts; as regras dela em ordem-colunas.cjs).
// Só dados FALSOS aqui; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileTemplate, compileScript } = require('vue/compiler-sfc')
const { renderToString } = require('vue/server-renderer')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

// ---------------------------------------------------------------- SFCs compilam
function compilar(rel) {
  const filename = path.join(__dirname, '..', rel)
  const source = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(source, { filename })
  assert.deepEqual(errors, [], `${rel}: SFC parseia`)
  const id = `${path.basename(rel, '.vue')}-check`
  const compilado = compileTemplate({ source: descriptor.template.content, filename, id })
  assert.deepEqual(compilado.errors, [], `${rel}: template compila`)
  // O render compilado precisa ser JS válido (imports do vue resolvem via require).
  new Function('exports', 'require', transpile(compilado.code))({}, require)
  // O <script setup> também: macro, import e tipo passam pelo compilador.
  compileScript(descriptor, { id })
  return { script: descriptor.scriptSetup.content, tpl: descriptor.template.content }
}
const tela = compilar('components/MarketingConferencia.vue')
const pagina = compilar('pages/marketing.vue')

// ---------------------------------------------------------------- higiene estática
const { script, tpl } = tela
const BASE = '/api/marketing/conferencia-shopee'
assert.match(script, /const BASE = '\/api\/marketing\/conferencia-shopee'/, 'prefixo do router')
for (const trecho of [
  '`${BASE}/execucoes?limite=30&plataforma=${p}`',
  '`${BASE}/execucoes/${encodeURIComponent(id)}`',
  '`${BASE}/atualizar`, { method: \'POST\', body: { plataforma: qual } }',
  '/cancelar`, { method: \'POST\' }',
  '`${BASE}/resumo.xlsx?${q}`',
  '`${BASE}/contas?plataforma=${props.plataforma}&sem_cadastro=true`',
  '`${BASE}/contas/${encodeURIComponent(c.id)}`, { method: \'PUT\', body: campos }',
]) assert.ok(script.includes(trecho), `endpoint: ${trecho}`)
assert.match(script, /useCan\('marketing', 'edit'\)/, 'escrita atrás de marketing:edit')
assert.match(script, /INTERVALO_ACOMPANHAMENTO = 20_000/, 'relê a cada 20 s')
assert.match(script, /visibilitychange/, 'para quando a aba some')
assert.match(script, /onBeforeUnmount\(\(\) => \{\s*desmontado = true\s*window\.clearTimeout\(timer\)\s*document\.removeEventListener/, 'desmontou, para')
assert.ok(!/localStorage|sessionStorage|document\.cookie/.test(script + tpl), 'sem armazenamento do navegador')
// Escrita só com edit.
assert.match(tpl, /<PopoverRoot v-if="canEdit">[\s\S]{0,400}data-acao="atualizar"/, 'Atualizar só com edit')
assert.match(tpl, /v-if="canEdit"\s+type="button"[^>]*\s:disabled="cancelando"/, 'Cancelar também')
assert.match(tpl, /<p v-else-if="!canEdit"[^>]*>\s*Só quem edita o Marketing vê as contas da conferência\.\s*<\/p>/, 'Contas só com edit')
// M-425: o que saiu da tela (o Threema fica em Cadastros › Envios Threema).
{
  const texto = tpl.replace(/<!--[\s\S]*?-->/g, '')
  for (const fora of [
    'Relatório\n', 'Escolher o relatório', 'recarregar', 'Quem recebe no Threema', 'InformarThreemaModal', 'Baixar:', 'Recalcular',
    // M-427: o Atualizar ficou no lugar do Tipo e do Gerar agora; o andamento, no do aviso.
    'Gerar agora', 'Tipo', 'Tem uma conferência coletando', 'Ver andamento',
    'comparadoCom', 'gerado em', 'semana parcial', 'pill-info" data-grupo', 'Sem dados', 'Afiliados incompletos', 'Nenhum relatório',
    // M-431: o bloco recolhível das contas, com a frase, a Conta no DaVinci e as ligações do ML e da Amazon.
    'contasAberto', 'Vale a partir', 'quem entra, em que grupo', 'Nome no relatório', 'Perfil AdsPower',
    'Conta no DaVinci', 'Integração no DaVinci', "'sim'",
  ]) assert.ok(!texto.includes(fora), `saiu da tela: ${fora}`)
  // M-1001: o useAuthStore voltou só para a cerca dos centros de custo (o /me) e para o que abre marcado
  // (o administrador, no departamento aberto); nada de "só administrador" na tela.
  assert.ok(!/CHAVE_THREEMA|recalcular|\.role\b|avisosDoGrupo|tipoNovo|andamentoAberto|\bgerar\b/.test(script), 'nem sobrou no código')
  assert.deepEqual(script.match(/auth\.[\w.?]+/g), ['auth.user?.centros_departamentos', 'auth.isAdmin'])
  assert.deepEqual(script.match(/isAdmin/g), ['isAdmin'])
}
// Nada cita o Bling na tela (comentário não conta).
{
  const codigo = script.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')
  assert.ok(!/Bling/.test(codigo + tpl.replace(/<!--[\s\S]*?-->/g, '')), 'sem Bling na tela')
}
// As abas são de quem monta; aqui o conteúdo da aba aberta.
assert.ok(!/role="tablist"|aba-padrao|\bPLATAFORMAS\b/.test(tpl + script), 'sem fileira de abas')
assert.match(script, /const props = defineProps<\{\s*plataforma: PlataformaResumo\s*aba: 'resumo' \| 'horario' \| 'conferencia'\s*departamento\?: string\s*centros: Centro\[\]\s*\}>\(\)/, 'props')
assert.ok(!/query\.conf|conf: p/.test(script), 'o ?conf= não é lido nem escrito aqui')
// A barra (M-427) no desenho da barra da Tabela de Preços: botões 12px/28px e menus de 256px;
// cheios na cor do tema, o Atualizar sempre e o Layout com algum centro desmarcado.
{
  const barra = tpl.slice(tpl.indexOf('data-barra-conferencia'), tpl.indexOf('<!-- andamento da coleta -->'))
  const botoes = [...barra.matchAll(/class="btn btn-sm ([^"]*)"/g)].map((m) => m[1])
  assert.deepEqual(botoes, ['h-7 py-0', 'h-7 py-0', 'btn-primary h-7 py-0'], 'Layout, Excel e Atualizar')
  assert.match(barra, /:class="filtroLigado && 'border-primary bg-primary text-primary-foreground /)
  assert.equal((barra.match(/<ChevronDown /g) || []).length, 2, 'seta no Layout e no Atualizar')
  assert.equal((barra.match(/<PopoverContent[^>]* class="z-\[70\] w-64 /g) || []).length, 2)
  // Atualizar no celular: 40px por opção (o menu abre fora do <main>, onde vale o mínimo do site).
  assert.match(barra, /<PopoverClose[^>]* class="flex h-6 [^"]*max-lg:h-10"/)
  // Modo: escolha única. Clicar na marcada não desmarca.
  assert.match(barra, /:checked="modo === m\.chave"\s+@change="modo = m\.chave; \(\$event\.target as HTMLInputElement\)\.checked = true"/)
}
// A planilha antiga do Resumo, o relatório dela e os arquivos dele saíram da tela (M-429 e M-430).
assert.ok(!/planilhaResumo|class="planilha|\/arquivo\/|useRoute\(/.test(script + tpl), 'sem o código antigo')
// Celular: tabelas largas sempre dentro de rolagem horizontal.
const tabelas = tpl.match(/<table /g).length
const rolagens = tpl.match(/overflow-(?:x-)?auto rounded border-\[0\.75px\]/g).length
assert.equal(rolagens, tabelas, 'toda tabela rola por dentro')
// Cor fixa sempre com a variante do escuro.
for (const m of tpl.matchAll(/(?<!dark:)\btext-(?:emerald|red|amber)-\d00\b(?![^"]*dark:)/g)) {
  assert.fail(`cor sem dark: perto de "${tpl.slice(m.index - 40, m.index + 40)}"`)
}

// ---------------------------------------------------------------- página: as abas
// 08/10/2026: as abas Mercado Livre e Shopee (painéis de Ads) saíram. 03/11/2026: entrou a
// aba Lives. 04/12/2026 (Marco): a Conferência saiu do Marketing e virou a sub-aba
// "Conferência" da Tabela de Preços; aqui ficam Gerente | Criativos | Desempenho | Lives | Roteiros (M-796) e
// os endereços antigos da Conferência levam para /pricing/conferencia.
{
  const s = pagina.script
  const t = pagina.tpl
  // M-722 (10/12/2026): + a aba Gerente (Tarefas e Resumo da Marketing). M-796 (11/12): ela primeiro.
  assert.match(s, /type Aba = 'criativos' \| 'roteiros' \| 'desempenho' \| 'lives' \| 'gerente'\n/, 'só as 5 abas')
  assert.match(s, /const canCriativos = useCan\('marketing_criativos', 'view'\)/, 'permissão de Criativos')
  assert.match(s, /if \(!canCriativos\.value && !canLives\.value\) await navigateTo\('\/403'\)/, 'guarda 403 (quem só tem Lives entra)')
  // ?aba= lido no setup e escrito na troca.
  assert.match(s, /const aba = ref<Aba>\(abaDaUrl\(\) \?\? abaPadrao\(\)\)/, 'lê ?aba=, senão o padrão')
  // (M-722: com o ?gerente= da sub-aba do Gerente; fora dele, sai.)
  assert.match(s, /watch\(\[aba, gerenteAba\], \(\[a, g\]\) => \{\s*const query: Record<string, any> = \{ \.\.\.route\.query, aba: a \}\s*if \(a === 'gerente'\) query\.gerente = g\s*else delete query\.gerente\s*void router\.replace\(\{ query \}\)\s*\}\)/, 'escreve a aba na URL')
  // Nada da Conferência nem dos painéis de Ads sobrou na página (nem rede, nem estado).
  // Comentários contam a história; o que vale é o código e a tela.
  const codigo = s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
  const tela = t.replace(/<!--[\s\S]*?-->/g, '')
  for (const fora of [
    'plataformaAds', '/api/marketing/metrics/summary', '/api/marketing/timeseries', '/api/marketing/credit-alerts',
    '/api/marketing/agent/status', '/api/marketing/trigger-all', '/schedule`', '/commands`', '/schedules/',
    'setInterval', 'summary', 'timeseries', 'heatmap', 'scheduleState', 'creditAlerts', 'agentPresence',
    'flashBusy', 'executorBadge', 'canAds', 'emOutraAba', 'canConferencia', "useCan('marketing', 'view')",
  ]) assert.ok(!codigo.includes(fora), `página sem: ${fora}`)
  for (const fora of [
    'Mercado Livre', 'Shopee', 'Heatmap', 'Agenda automática', 'Oferta Relâmpago', 'Alertas de crédito',
    'Evolução', 'Executor local', 'rodar ciclo agora', 'recarregar', "platform = p",
    'Conferência', 'MarketingConferencia', 'PrecosConferencia',
  ]) assert.ok(!tela.includes(fora), `não aparece mais no Marketing: ${fora}`)
  // Um botão por aba, cada um com a permissão de antes; M-796: Gerente primeiro, as demais em A–Z.
  const botoes = [...t.matchAll(/<button v-if="(\w+)"[\s\S]*?@click="aba = '(\w+)'">/g)].map((m) => `${m[2]}:${m[1]}`)
  assert.deepEqual(botoes, ['gerente:canGerente', 'criativos:canCriativos', 'desempenho:canCriativos', 'lives:canLives', 'roteiros:canCriativos'])
  assert.match(t, /<MarketingCriativos\s+v-if="aba === 'criativos' && canCriativos"\s+@abrir-roteiro="abrirRoteiro"/)
  assert.match(t, /<MarketingRoteiros\s+v-else-if="aba === 'roteiros' && canCriativos"\s+ref="roteirosEl"\s+:foco="focoRoteiro"/)
  assert.match(t, /<MarketingDesempenho v-else-if="aba === 'desempenho' && canCriativos" \/>/)
  assert.match(t, /<div v-if="canCriativos \|\| canLives" class="flex max-w-full">/, 'barra de abas pra quem vê alguma')
  // 02/12/2026 (M-239): abas no padrão do tema (.abas-padrao quebra a fileira no celular),
  // cada uma .aba-padrao e a aberta .aba-ativa; sem o fundo cinza em volta. Título 22px/600.
  assert.match(t, /<div class="abas-padrao">/)
  assert.ok(!t.includes('bg-muted/40') && !t.includes('bg-background shadow-sm'), 'sem o fundo cinza nem a aba branca antiga')
  for (const a of ['criativos', 'roteiros', 'desempenho', 'lives']) {
    assert.match(t, new RegExp(`class="aba-padrao"\\s+:class="aba === '${a}' && 'aba-ativa'"\\s+@click="aba = '${a}'"`), `aba ${a}`)
  }
  // M-394: o título pelo PageHeader, como na Tabela de Preços (22px/600, sem símbolo).
  assert.match(t, /<PageHeader title="Marketing" \/>/)

  // abaDaUrl e abaPadrao de verdade, com permissões falsas.
  const ini = s.indexOf('function abaDaUrl')
  const corpo = transpile(s.slice(ini, s.indexOf('const aba = ref')), ts.ModuleKind.ESNext)
  // (M-722: o Gerente é de quem abre os Criativos.)
  const aba = (q, perms) => new Function('route', 'canCriativos', 'canLives', 'canGerente', `${corpo}; return abaDaUrl() ?? abaPadrao()`)(
    { query: q }, { value: !!perms.criativos }, { value: !!perms.criativos || !!perms.lives }, { value: !!perms.criativos },
  )
  assert.equal(aba({ aba: 'gerente' }, { criativos: true }), 'gerente', 'M-722: ?aba=gerente abre o Gerente')
  assert.equal(aba({ aba: 'gerente' }, { lives: true }), 'lives', 'M-722: quem só tem Lives não abre o Gerente')
  assert.equal(aba({}, { criativos: true }), 'gerente', 'M-796: padrão é o Gerente')
  assert.equal(aba({}, { lives: true }), 'lives', 'quem só tem Lives cai nela')
  assert.equal(aba({ aba: 'roteiros' }, { criativos: true }), 'roteiros')
  assert.equal(aba({ aba: 'roteiros' }, { lives: true }), 'lives', 'Roteiros sem permissão cai no padrão')
  assert.equal(aba({ aba: 'lives' }, { criativos: true }), 'lives')
  for (const velha of ['conferencia', 'ml', 'shopee', 'qualquer']) {
    assert.equal(aba({ aba: velha }, { criativos: true }), 'gerente', `?aba=${velha} não é mais aba daqui: cai no Gerente`)
    assert.equal(aba({ aba: velha }, { lives: true }), 'lives', `?aba=${velha} só com Lives: cai nelas`)
  }

  // O middleware da página: os endereços da Conferência levam para /pricing/conferencia
  // (antes de montar), com o relatório, o marketplace e a conta dos Horários do link.
  const mIni = s.indexOf('middleware: [')
  assert.ok(mIni > 0, 'página tem o middleware dos links antigos')
  const mFim = s.indexOf('\n  ],', mIni)
  const lista = transpile(`const lista = [${s.slice(mIni + 'middleware: ['.length, mFim)}\n]`, ts.ModuleKind.ESNext)
  const mwDe = (user) => new Function('navigateTo', 'useAuthStore', `${lista}; return lista[0]`)(
    (alvo, opts) => ({ alvo, opts }), () => ({ user }),
  )
  const com = (...recursos) => ({ role: 'user', permissions: Object.fromEntries(recursos.map((r) => [r, { view: true }])) })
  const ID = '11111111-1111-4111-8111-111111111111'
  const admin = mwDe({ role: 'admin', permissions: {} })
  // o link do aviso do Threema (o de antes de 04/12/2026)
  assert.deepEqual(admin({ path: '/marketing', query: { aba: 'conferencia', execucao: ID }, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: { execucao: ID }, hash: '' }, opts: { replace: true } })
  assert.deepEqual(admin({ path: '/marketing', query: { aba: 'conferencia', conf: 'ml', execucao: ID, horario: 'h1', seg: 'mala' }, hash: '#h' }),
    { alvo: { path: '/pricing/conferencia', query: { conf: 'ml', execucao: ID, horario: 'h1' }, hash: '#h' }, opts: { replace: true } },
    'o segmento dos Horários agora é o departamento: o ?seg= sai')
  // os mais antigos: ?aba=ml e ?aba=shopee
  assert.deepEqual(admin({ path: '/marketing', query: { aba: 'ml' }, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: { conf: 'ml' }, hash: '' }, opts: { replace: true } })
  assert.deepEqual(admin({ path: '/marketing', query: { aba: 'shopee', conf: 'amazon', x: '1' }, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: { x: '1' }, hash: '' }, opts: { replace: true } })
  // as abas que ficaram não saem do lugar
  for (const q of [{}, { aba: 'criativos' }, { aba: 'lives' }, { aba: 'qualquer' }]) {
    assert.equal(admin({ path: '/marketing', query: q, hash: '' }), undefined, `sem redirecionar: ${JSON.stringify(q)}`)
  }
  // quem só tem `marketing` (a Conferência): aqui não sobrou aba, a tela dele é lá
  const soConferencia = mwDe(com('marketing'))
  assert.deepEqual(soConferencia({ path: '/marketing', query: {}, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: {}, hash: '' }, opts: { replace: true } })
  assert.deepEqual(soConferencia({ path: '/marketing', query: { aba: 'criativos' }, hash: '' }),
    { alvo: { path: '/pricing/conferencia', query: {}, hash: '' }, opts: { replace: true } })
  // quem tem `marketing` e alguma aba daqui só sai pelo endereço da Conferência
  const osDois = mwDe(com('marketing', 'marketing_lives'))
  assert.equal(osDois({ path: '/marketing', query: {}, hash: '' }), undefined)
  assert.equal(osDois({ path: '/marketing', query: { aba: 'conferencia' }, hash: '' }).alvo.path, '/pricing/conferencia')
  // quem NÃO tem `marketing` fica aqui (lá o middleware o devolveria), e sem login também
  const semMarketing = mwDe(com('marketing_criativos'))
  assert.equal(semMarketing({ path: '/marketing', query: { aba: 'conferencia', execucao: ID }, hash: '' }), undefined)
  assert.equal(mwDe(null)({ path: '/marketing', query: { aba: 'ml' }, hash: '' }), undefined)
}

// ---------------------------------------------------------------- Resumo | Horário | Conferência
// M-425: cada aba desenha só o seu bloco, embaixo da barra das três (M-427).
const raizTela = parse(`<template>${tpl}</template>`).descriptor.template.ast.children.find((n) => n.type === 1)
{
  const cond = (n) => (n.props.find((p) => p.type === 7 && /^(if|else-if|else)$/.test(p.name)) || {})
  const blocos = raizTela.children.filter((n) => n.type === 1)
  assert.deepEqual(blocos.map((n) => [n.tag, cond(n).name, cond(n).exp?.content]), [
    ['div', undefined, undefined],
    ['template', 'if', "aba === 'resumo'"],
    ['MarketingHorarios', 'else-if', "aba === 'horario'"],
    ['p', 'else-if', '!canEdit'],
    ['div', 'else-if', 'contasErro && !contas'],
    ['div', 'else-if', '!contas'],
    ['p', 'else-if', '!colunas.length'],
    ['div', 'else', undefined],
  ], 'uma cadeia só: um bloco por aba')
  const [barra, resumo, horario] = blocos.map((n) => n.loc.source)
  const contas = blocos.at(-1).loc.source
  assert.match(barra, /^<div class="flex flex-wrap items-center gap-2" data-barra-conferencia>/)
  assert.ok(resumo.includes('<ConferenciaResumoTabela') && resumo.includes('Coletando as contas'))
  // O Resumo e o Horário no mesmo ref: o Atualizar relê o que está aberto.
  for (const aberta of [resumo, horario]) assert.ok(aberta.includes('ref="aberta"'))
  // As contas: linha de 34px, cabeçalho parado, a tabela até 38px do fim da janela (406 = 368 até ela + 38), como
  // no pedido. A ordem, a largura, o lado e a coluna parada estão em ordemDasColunas.
  assert.match(contas, /max-h-\[max\(320px,calc\(100vh-406px\)\)\] overflow-auto[\s\S]*<thead class="sticky top-0 z-10">[\s\S]*class="h-\[34px\]"/)
  assert.match(contas, /type="checkbox" class="size-4 align-middle accent-primary"/)
  assert.match(contas, /v-else-if="editando === c\.id" v-model="nomeNovo"[\s\S]*?@keydown\.esc="editando = null"\s+@blur="salvarNome\(c\)"/)
  assert.ok(!script.includes('/api/marketing/schedules') && !script.includes('/api/marketing/accounts'), 'a Conferência não lê os horários: o componente lê')
}

// ---------------------------------------------------------------- lib real
const L = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/conferencia.ts'), 'utf8')))(L)
const R = {}
new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, '../lib/conferenciaResumo.ts'), 'utf8')))(R, () => L)
const libDaOrdem = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/ordemColunas.ts'), 'utf8')))(libDaOrdem)
const pecaDaOrdem = transpile(fs.readFileSync(path.join(__dirname, '../composables/useOrdemColunas.ts'), 'utf8'))
const apiError = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/apiError.ts'), 'utf8')))(apiError)

// ---------------------------------------------------------------- dados falsos
const ID_PRONTO = '11111111-1111-4111-8111-111111111111'
const ID_COLETANDO = '33333333-3333-4333-8333-333333333333'
const ID_NOVO = '55555555-5555-4555-8555-555555555555'
const SEMANAS = [
  { inicio: '2026-09-28', fim: '2026-10-04', rotulo: '28/09–04/10' },
  { inicio: '2026-09-21', fim: '2026-09-27', rotulo: '21/09–27/09' },
  { inicio: '2026-09-14', fim: '2026-09-20', rotulo: '14/09–20/09' },
  { inicio: '2026-09-07', fim: '2026-09-13', rotulo: '07/09–13/09' },
]
const execResumo = (id, status, criado, over = {}) => ({
  id, tipo: 'semanal', origem: 'agenda', status, criado_em: criado, finalizado_em: null, semanas: SEMANAS,
  resumo: { contas: 3, ok: 2, sem_dados: 1 }, ...over,
})
const LISTA = [
  execResumo(ID_COLETANDO, 'coletando', '2026-10-08T16:30:00Z', { tipo: 'parcial' }),
  execResumo(ID_PRONTO, 'pronto', '2026-10-06T16:30:00Z'),
]
const coleta = (nome, status, over = {}) => ({
  id: `col-${nome}`, nome, grupo: 'celular', status, erro: null, tentativas: 1, adiamentos: 0, concluido_em: null, ...over,
})
function detalhe(id, status) {
  return {
    execucao: {
      ...execResumo(id, status, '2026-10-06T16:30:00Z'),
      afiliados_ate: '2026-10-04', esperar_afiliados_ate: '2026-10-06T18:00:00Z',
      corte: '2026-10-06T20:30:00Z', prazo: '2026-10-06T21:00:00Z',
    },
    coletas: [
      coleta('Alfa', 'ok', { grupo: 'mala', concluido_em: '2026-10-06T16:41:00Z' }),
      coleta('Beta', status === 'coletando' ? 'coletando' : 'sem_automacao', { erro: status === 'coletando' ? null : 'perfil com Firefox' }),
      coleta('Gama', status === 'coletando' ? 'pendente' : 'ok', {
        adiamentos: status === 'coletando' ? 1 : 0, adiamentos_perfil: status === 'coletando' ? 1 : 0,
      }),
    ],
  }
}
// Os centros de custo, como a Tabela de Preços passa (departamentosDasTarefas, já A–Z).
const centro = (nome) => ({ slug: nome.toLowerCase(), nome, segmentId: `s-${nome}` })
const CENTROS = ['Celular', 'Eletro', 'Mala'].map(centro)

// ---------------------------------------------------------------- script setup com tudo falso
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const semImports = (s) => s.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
const ICONES = ['Ban', 'ChevronDown', 'Download', 'Loader2', 'RefreshCw']
const NOMES_L = Object.keys(L)
const RETORNO = `return {
  rodada, andamento, coletas, concluidas, pctConcluidas, prazosTxt, detalheColeta, aberta, atualizadoEm, contasNoHorario,
  comCerca, slugsMarcados, centrosMarcados, filtroCentros, slugsDoFiltro, filtroLigado, marcarCentros, MODOS, modo, linhaAberta, abrirLinha,
  OPCOES_ATUALIZAR, atualizar, atualizando, cancelar, cancelando, baixarExcel, baixando,
  COLUNAS, CLASSE_COLUNA, colunas, colunasNaTela, colunasOrdenadas, ordemOriginal, pegarColuna, classeDaColuna, estiloDaColuna, dicaDaAlca, cabecalhoDaColuna,
  contas, contasVisiveis, contador, contasErro, carregarContas, chaveConta,
  editando, nomeNovo, abrirNome, focar, salvarNome, marcar, marcando, versaoContas,
  canEdit, COLETA_TXT, PILL_TOM, ROTULO_GRUPO,
}`
const fabrica = new AsyncFunction(
  'defineProps',
  'computed', 'onBeforeUnmount', 'onMounted', 'ref', 'watch',
  'useApi', 'useToasts', 'useCan', 'useAuthStore', 'apiErrMsg', 'consultaDoResumo', 'useOrdemColunas',
  'window', 'document', 'URL', 'Blob',
  ...ICONES, ...NOMES_L,
  transpile(semImports(script), ts.ModuleKind.ESNext) + '\n' + RETORNO,
)

function relogioFalso() {
  let id = 0
  const fila = new Map()
  return {
    setTimeout: (fn, ms) => { fila.set(++id, { fn, ms }); return id },
    clearTimeout: (i) => { fila.delete(i) },
    pendentes: () => [...fila.values()],
    async disparar(ms) {
      const achado = [...fila].find(([, t]) => ms === undefined || t.ms === ms)
      assert.ok(achado, `havia um timer${ms ? ` de ${ms} ms` : ''}`)
      fila.delete(achado[0])
      await achado[1].fn()
      await esperar()
    },
  }
}
const esperar = () => new Promise(setImmediate)

// O que a peça da ordem lê ou grava no navegador, em todas as telas montadas.
const noNavegador = []

// `lista` = a da Shopee; `listas` = a dos outros marketplaces ({ ml: [...] }).
// Array ou função (que pode devolver uma Promise, pra segurar a resposta).
// `plataforma`, `aba`, `departamento`, `centros`: as props que o PrecosConferencia passa; `props` volta
// reativo, para trocar a aba e a plataforma da tela montada. `arquivo`: a resposta do Excel.
// `contas`: a lista de cada plataforma ({ shopee: [...] }), também array ou função.
// `cerca`: os `centros_departamentos` do /me (M-1001; null = administrador ou todos os centros).
// `admin`: o isAdmin do /me (sem cerca, o padrão é o administrador; com cerca, nunca é).
async function montar({
  lista = LISTA, listas = {}, detalhes = {}, canEdit = true, confirmar = true,
  post, contas = {}, put, criar, arquivo,
  plataforma = 'shopee', aba = 'resumo', departamento, centros = CENTROS, cerca = null, admin = cerca == null,
} = {}) {
  const auth = Vue.reactive({ user: { centros_departamentos: cerca }, isAdmin: admin })
  const props = Vue.reactive({ plataforma, aba, departamento, centros })
  const calls = []
  const toastLog = []
  const confirms = []
  const ancoras = []
  const relogio = relogioFalso()
  const ouvintes = new Map()
  const montados = []
  const desmontados = []
  const api = (url, opts = {}) => {
    const m = opts.method || 'GET'
    calls.push({ url, opts })
    const lst = new RegExp(`^${BASE}/execucoes\\?limite=30&plataforma=(\\w+)$`).exec(url)
    if (m === 'GET' && lst) {
      const l = lst[1] === 'shopee' ? lista : (listas[lst[1]] ?? [])
      return Promise.resolve(typeof l === 'function' ? l() : l)
    }
    if (m === 'GET' && url.startsWith(`${BASE}/resumo.xlsx?`)) return arquivo(opts)
    const det = new RegExp(`^${BASE}/execucoes/([^/]+)$`).exec(url)
    if (m === 'GET' && det) {
      const id = decodeURIComponent(det[1])
      const d = detalhes[id]
      if (typeof d === 'function') return d()
      if (d) return Promise.resolve(JSON.parse(JSON.stringify(d)))
      return Promise.reject({ statusCode: 404, data: { detail: { code: 'conferencia_nao_encontrada' } } })
    }
    if (m === 'POST' && url === `${BASE}/atualizar`) return post ? post(opts.body) : Promise.reject(new Error('sem POST'))
    if (m === 'POST' && /\/cancelar$/.test(url)) return Promise.resolve({ ok: true })
    const cts = new RegExp(`^${BASE}/contas\\?plataforma=(\\w+)&sem_cadastro=true$`).exec(url)
    if (m === 'GET' && cts) {
      const c = contas[cts[1]] ?? []
      return typeof c === 'function' ? c() : Promise.resolve(JSON.parse(JSON.stringify(c)))
    }
    if (m === 'POST' && url === `${BASE}/contas`) return criar(opts.body)
    const conta = new RegExp(`^${BASE}/contas/([^/]+)$`).exec(url)
    if (m === 'PUT' && conta) {
      const id = decodeURIComponent(conta[1])
      // A conta inteira, com a mudança, como o servidor responde.
      const salva = { ...Object.values(contas).flat().find((x) => x.id === id), ...opts.body }
      return put ? put(salva) : Promise.resolve(salva)
    }
    return Promise.reject(new Error(`api falso não conhece ${m} ${url}`))
  }
  const f = (kind) => (...a) => toastLog.push([kind, ...a])
  const toasts = { success: f('success'), error: f('error'), warning: f('warning'), info: f('info'), push: () => 1, dismiss: () => {} }
  const documento = {
    visibilityState: 'visible',
    addEventListener: (tipo, fn) => ouvintes.set(tipo, fn),
    removeEventListener: (tipo, fn) => { if (ouvintes.get(tipo) === fn) ouvintes.delete(tipo) },
    createElement: () => { const a = { click() { this.clicado = true }, remove() {} }; ancoras.push(a); return a },
    body: { appendChild: () => {} },
  }
  const janela = {
    setTimeout: relogio.setTimeout,
    clearTimeout: relogio.clearTimeout,
    confirm: (msg) => { confirms.push(msg); return confirmar },
  }
  const peca = {}
  let ordem
  new Function('exports', 'require', 'localStorage', pecaDaOrdem)(peca, (n) => (
    n === 'vue' ? { ...Vue, onMounted: (fn) => montados.push(fn), onBeforeUnmount: (fn) => desmontados.push(fn) } : n === '~/lib/ordemColunas' ? libDaOrdem : {}),
  new Proxy({}, { get: (_, k) => { noNavegador.push(k); return () => null } }))
  const urlFalso = { createObjectURL: () => 'blob:falso', revokeObjectURL: () => {} }
  const s = await fabrica(
    () => props,
    Vue.computed, (fn) => desmontados.push(fn), (fn) => montados.push(fn), Vue.ref, Vue.watch,
    () => ({ api }), () => toasts,
    (_r, acao) => Vue.ref(acao === 'view' ? true : canEdit), () => auth,
    apiError.apiErrMsg, R.consultaDoResumo, (...a) => (ordem = peca.useOrdemColunas(...a)),
    janela, documento, urlFalso, Blob,
    ...ICONES.map((n) => ({ name: n, render: () => null })), ...NOMES_L.map((n) => L[n]),
  )
  // A aba aberta de mentira: conta quantas vezes a barra mandou reler.
  const releu = { vezes: 0 }
  s.aberta.value = { ler: () => { releu.vezes++ } }
  for (const fn of montados) fn()
  await esperar()
  await esperar()
  return {
    s, calls, toastLog, confirms, ancoras, relogio, documento, ouvintes, props, releu,
    // O que o PrecosConferencia faz ao trocar a aba da plataforma: muda a prop (o watch troca a tela).
    trocar: async (p) => { props.plataforma = p; await Vue.nextTick() },
    desmontar: () => desmontados.forEach((fn) => fn()),
    // Soltar a linha `col` do Layout logo antes da `antesDe` (null = depois da última).
    soltar: (col, antesDe) => ordem.mover(col, antesDe, s.colunasOrdenadas.value),
  }
}
const urls = (calls) => calls.map((c) => `${c.opts?.method || 'GET'} ${c.url}`)
const LISTA_URL = (p = 'shopee') => `${BASE}/execucoes?limite=30&plataforma=${p}`
const DET = { [ID_COLETANDO]: detalhe(ID_COLETANDO, 'coletando') }

// A tela inteira (o template de verdade) com o estado dela: o que cada aba mostra.
const renderTela = (() => {
  const c = compileTemplate({ source: tpl, filename: 'tela.vue', id: 'tela-check' })
  const mod = {}
  new Function('exports', 'require', transpile(c.code))(mod, require)
  return mod.render
})()
// Os menus da barra saem fechados; com `menus`, os dois abertos.
async function desenhar(t, { menus = false } = {}) {
  const app = Vue.createSSRApp({
    setup: () => ({
      ...t.s, ...Vue.toRefs(t.props),
      ...Object.fromEntries(['tituloRelatorio', 'contasTxt', 'rotuloStatusColeta', 'tomStatusColeta'].map((n) => [n, L[n]])),
    }),
    render: renderTela,
  })
  app.config.warnHandler = (msg) => { throw new Error(msg) }
  for (const n of ICONES) app.component(n, { render: () => null })
  for (const n of ['PopoverRoot', 'PopoverTrigger', 'PopoverPortal']) {
    app.component(n, { props: ['asChild'], emits: ['update:open'], setup: (_, { slots }) => () => slots.default() })
  }
  app.component('PopoverContent', { setup: (_, { slots }) => () => (menus ? Vue.h('dialog', slots.default()) : Vue.h('i')) })
  app.component('PopoverClose', { setup: (_, { slots }) => () => Vue.h('button', slots.default()) })
  // O que cada um recebe da tela: a plataforma, o modo e os centros (sem a prop = todos). M-1001: o Resumo
  // recebe os slugs e o Horário os centros marcados (aqui, o slug de cada um).
  for (const nome of ['ConferenciaResumoTabela', 'MarketingHorarios']) {
    app.component(nome, {
      props: ['plataforma', 'modo', 'centros'],
      setup: (p) => () => {
        const partes = [p.plataforma, p.modo].filter(Boolean)
        if (p.centros) partes.push(p.centros.map((c) => (typeof c === 'string' ? c : c.slug)).join())
        return Vue.h('i', `${nome}/${partes.join('/')}${p.centros ? '' : '/todos'}`)
      },
    })
  }
  return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
}
const textoDe = (html) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

async function run() {
  // Abriu: a rodada coletando aparece no andamento, embaixo da barra, e é relida a cada 20 s.
  {
    let leituras = 0
    let fim = 'coletando'
    const t = await montar({ detalhes: { [ID_COLETANDO]: () => { leituras++; return Promise.resolve(detalhe(ID_COLETANDO, fim)) } } })
    const { s } = t
    assert.deepEqual(urls(t.calls), [`GET ${LISTA_URL()}`, `GET ${BASE}/execucoes/${ID_COLETANDO}`])
    assert.equal(s.rodada.value, ID_COLETANDO)
    assert.equal(s.pctConcluidas.value, 33)
    assert.match(s.prazosTxt.value, /Espera os afiliados de 04\/10 até 15:00\. Conta nova só começa até 17:30; o que faltar às 18:00 fica de fora\./)
    assert.equal(s.detalheColeta(s.coletas.value[2]), 'adiada 1× (perfil em uso)')
    // Só os de perfil em uso têm limite: a tela diz qual foi o motivo.
    const base = { ...s.coletas.value[2], erro: null }
    assert.equal(s.detalheColeta({ ...base, adiamentos: 4, adiamentos_perfil: 0 }), 'adiada 4× (esperando os afiliados)')
    assert.equal(s.detalheColeta({ ...base, adiamentos: 5, adiamentos_perfil: 2 }), 'adiada 5× (2× perfil em uso, 3× esperando os afiliados)')
    assert.equal(s.detalheColeta(s.coletas.value[0]), 'às 13:41')
    s.atualizadoEm.value = 'Atualizado em 02/12/2026 às 14:02'
    assert.match(textoDe(await desenhar(t)),
      /^Layout Excel Atualizar Atualizado em 02\/12\/2026 às 14:02 Coletando as contas 1 de 3 concluídas .* Cancelar .* Beta Celular coletando — .* ConferenciaResumoTabela\/shopee\/semanal/)

    // Navegador em outra aba: não lê; voltou: lê a rodada e a tabela na hora e reagenda.
    t.documento.visibilityState = 'hidden'
    t.ouvintes.get('visibilitychange')()
    await t.relogio.disparar(20000)
    assert.equal(leituras, 1, 'escondida não relê')
    t.documento.visibilityState = 'visible'
    t.ouvintes.get('visibilitychange')()
    await esperar()
    assert.deepEqual([leituras, t.releu.vezes], [2, 1])
    assert.deepEqual(t.relogio.pendentes().map((x) => x.ms), [20000])

    // Acabou: avisa, a tabela relê e o acompanhamento para.
    fim = 'pronto'
    await t.relogio.disparar(20000)
    assert.deepEqual(t.toastLog, [['success', 'Conferência pronta']])
    assert.equal(t.releu.vezes, 2)
    assert.deepEqual([s.rodada.value, s.andamento.value, t.relogio.pendentes().length], [null, null, 0])
    t.desmontar()
    assert.ok(!t.ouvintes.has('visibilitychange'), 'tirou o ouvinte')
  }

  // Cancelada por outra pessoa: sai do andamento sem o aviso de pronta.
  {
    let fim = 'coletando'
    const t = await montar({ detalhes: { [ID_COLETANDO]: () => Promise.resolve(detalhe(ID_COLETANDO, fim)) } })
    fim = 'cancelado'
    await t.relogio.disparar(20000)
    assert.deepEqual([t.s.andamento.value, t.toastLog], [null, []])
  }

  // A rodada da agenda começou com a tela aberta: aparece ao voltar para a aba do navegador ou para o Resumo.
  for (const volta of ['navegador', 'resumo']) {
    let lista = LISTA.slice(1)
    const t = await montar({ lista: () => lista, detalhes: DET })
    assert.equal(t.s.rodada.value, null)
    lista = LISTA
    if (volta === 'navegador') t.ouvintes.get('visibilitychange')()
    else {
      t.props.aba = 'horario'
      await esperar()
      t.props.aba = 'resumo'
    }
    await esperar()
    await esperar()
    assert.equal(t.s.andamento.value?.execucao.id, ID_COLETANDO, volta)
  }
  // No Horário, voltar para o navegador não relê o mapa.
  {
    const t = await montar({ aba: 'horario', detalhes: DET })
    t.ouvintes.get('visibilitychange')()
    assert.equal(t.releu.vezes, 0)
  }

  // Desmontar no meio do acompanhamento: o timer some e nada mais é lido.
  {
    const t = await montar({ lista: [LISTA[0]], detalhes: DET })
    assert.equal(t.relogio.pendentes().length, 1)
    t.desmontar()
    assert.equal(t.relogio.pendentes().length, 0, 'timer limpo')
  }

  // Releitura que falha não tira o andamento; sem a lista das rodadas, a tabela aparece do mesmo jeito.
  {
    let falhar = false
    const det = { [ID_COLETANDO]: () => (falhar ? Promise.reject(new Error('rede caiu')) : Promise.resolve(detalhe(ID_COLETANDO, 'coletando'))) }
    const t = await montar({ lista: [LISTA[0]], detalhes: det })
    falhar = true
    await t.relogio.disparar(20000)
    assert.equal(t.s.andamento.value.execucao.status, 'coletando', 'continua mostrando')
    assert.deepEqual(t.relogio.pendentes().map((x) => x.ms), [20000], 'tenta de novo')
    const semLista = await montar({ lista: () => Promise.reject({ statusCode: 500 }) })
    assert.match(textoDe(await desenhar(semLista)), /^Layout Excel Atualizar ConferenciaResumoTabela/)
  }

  // Atualizar: uma plataforma ou Geral, sem perguntar nada; a mensagem de cada uma é a do
  // servidor, a rodada nova aparece no andamento e a aba aberta relê (o Horário também).
  {
    const pedidos = []
    let lista = LISTA.slice(1)
    const t = await montar({
      aba: 'horario',
      lista: () => lista,
      detalhes: { [ID_NOVO]: detalhe(ID_NOVO, 'coletando') },
      post: (body) => {
        pedidos.push(body)
        lista = [execResumo(ID_NOVO, 'coletando', '2026-10-09T12:00:00Z'), ...LISTA.slice(1)]
        return Promise.resolve([
          { plataforma: 'amazon', situacao: 'ja_atualizando', execucao_id: 'e1', mensagem: 'A Amazon já está atualizando.' },
          { plataforma: 'ml', situacao: 'erro', execucao_id: null, mensagem: 'Nenhuma conta ativa no Mercado Livre.' },
          { plataforma: 'shopee', situacao: 'iniciada', execucao_id: ID_NOVO, mensagem: 'Atualização da Shopee iniciada.' },
          { plataforma: 'tiktok', situacao: 'sem_leitura', execucao_id: null, mensagem: 'O TikTok ainda não tem leitura.' },
        ])
      },
    })
    const menu = /data-menu-atualizar>([\s\S]*?)<\/dialog>/.exec(await desenhar(t, { menus: true }))[1]
    assert.equal(textoDe(menu), 'Amazon Geral Mercado Livre Shopee TikTok')
    assert.ok(!menu.includes('<input'), 'sem caixinha')
    for (const o of t.s.OPCOES_ATUALIZAR) await t.s.atualizar(o.chave)
    assert.deepEqual(pedidos, ['amazon', 'geral', 'ml', 'shopee', 'tiktok'].map((plataforma) => ({ plataforma })))
    assert.deepEqual(t.toastLog.slice(0, 4), [
      ['warning', 'A Amazon já está atualizando.'], ['error', 'Nenhuma conta ativa no Mercado Livre.'],
      ['success', 'Atualização da Shopee iniciada.'], ['warning', 'O TikTok ainda não tem leitura.'],
    ])
    assert.equal(t.confirms.length, 0)
    await esperar()
    assert.equal(t.s.andamento.value.execucao.id, ID_NOVO)
    assert.equal(t.releu.vezes, 5)
    assert.equal(t.s.atualizando.value, false)
  }

  // A lista das rodadas pedida antes do Atualizar chega depois dele: não apaga o andamento que apareceu.
  {
    const seguradas = []
    const t = await montar({
      lista: () => new Promise((r) => seguradas.push(r)),
      detalhes: { [ID_NOVO]: detalhe(ID_NOVO, 'coletando') },
      post: () => Promise.resolve([]),
    })
    const pedido = t.s.atualizar('shopee')
    await esperar()
    seguradas[1]([execResumo(ID_NOVO, 'coletando', '2026-10-09T12:00:00Z')])
    await pedido
    seguradas[0](LISTA.slice(1))
    await esperar()
    assert.equal(t.s.andamento.value?.execucao.id, ID_NOVO)
    assert.deepEqual(t.relogio.pendentes().map((x) => x.ms), [20000], 'segue acompanhando')
  }

  // O pedido de atualizar falhou: frase, não código cru.
  {
    const t = await montar({ detalhes: DET, post: () => Promise.reject({ statusCode: 403, data: { detail: { code: 'forbidden' } } }) })
    await t.s.atualizar('geral')
    assert.deepEqual(t.toastLog, [['error', 'Não consegui atualizar', 'Sem permissão para isso (Marketing › editar).']])
    assert.equal(t.s.atualizando.value, false)
  }

  // Cancelar: confirma e manda.
  {
    const t = await montar({ lista: [LISTA[0]], detalhes: DET })
    await t.s.cancelar()
    assert.equal(t.confirms.length, 1)
    assert.ok(urls(t.calls).includes(`POST ${BASE}/execucoes/${ID_COLETANDO}/cancelar`))
    const t2 = await montar({ lista: [LISTA[0]], detalhes: DET, confirmar: false })
    await t2.s.cancelar()
    assert.ok(!urls(t2.calls).some((u) => u.endsWith('/cancelar')), 'sem confirmar não cancela')
  }

  // Excel (M-430): a plataforma, o modo e os centros da tela, com o nome que vem do servidor.
  {
    const arquivo = (opts) => {
      assert.equal(opts.responseType, 'blob')
      opts.onResponse({ response: { headers: { get: () => 'attachment; filename="conferencia-ml-mensal-04-12-2026.xlsx"' } } })
      return Promise.resolve(new Blob(['x']))
    }
    const t = await montar({ plataforma: 'ml', arquivo })
    const pedidos = () => urls(t.calls).filter((u) => u.includes('/resumo.xlsx')).map((u) => u.split('?')[1])
    t.s.modo.value = 'mensal'
    t.s.slugsMarcados.value = ['eletro', 'mala']
    await t.s.baixarExcel()
    assert.deepEqual([t.ancoras[0].download, t.ancoras[0].clicado], ['conferencia-ml-mensal-04-12-2026.xlsx', true])
    // Nenhum centro marcado: o parâmetro vai vazio (sem ele seriam todos).
    t.s.marcarCentros([])
    await t.trocar('tiktok')
    await t.s.baixarExcel()
    assert.deepEqual(pedidos(), ['plataforma=ml&modo=mensal&centros=eletro%2Cmala', 'plataforma=tiktok&modo=mensal&centros='])
    // Todos marcados, sem cerca: sem o parâmetro (todos, também um centro que a lista não tem), como antes.
    t.s.marcarCentros(CENTROS)
    await t.s.baixarExcel()
    assert.equal(pedidos()[2], 'plataforma=tiktok&modo=mensal')
    assert.equal(t.s.baixando.value, false)

    // O erro vem como Blob (responseType blob): lê o JSON e mostra a frase.
    const erro = { statusCode: 403, data: new Blob([JSON.stringify({ detail: { code: 'forbidden' } })]) }
    const t2 = await montar({ arquivo: () => Promise.reject(erro) })
    await t2.s.baixarExcel()
    assert.deepEqual(t2.toastLog, [['error', 'Não deu para baixar o Excel', 'Sem permissão para isso (Marketing › editar).']])
  }

  // Só quem vê: sem Atualizar nem Cancelar; as contas, com a frase no lugar e sem ler a lista.
  {
    const t = await montar({ detalhes: DET, canEdit: false })
    const texto = textoDe(await desenhar(t))
    assert.match(texto, /^Layout Excel Coletando as contas/)
    assert.ok(!texto.includes('Cancelar'))
    t.props.aba = 'conferencia'
    await esperar()
    assert.equal(textoDe(await desenhar(t)), 'Layout Só quem edita o Marketing vê as contas da conferência.')
    assert.ok(!t.calls.some((c) => c.url.includes('/contas')))
  }

  // ════════════════════ Mercado Livre e Amazon (07/10/2026) ════════════════════
  await plataformas()
  await layout()
  await cercaDosCentros()
  await contas()
  await ordemDasColunas()
  assert.deepEqual(noNavegador, [], 'nada lido nem gravado no navegador')

  console.log('marketing-conferencia-sfc: ok')
}

// M-427: o Layout (centros de custo e modo de exibição) e a barra em cada aba.
async function layout() {
  const marcados = (t) => t.s.centrosMarcados.value.map((c) => c.nome)
  const menu = async (t) => /data-menu-layout>([\s\S]*?)<\/dialog>/.exec(await desenhar(t, { menus: true }))[1]
  const botaoLayout = async (t) => /<button[^>]*data-acao="layout"[^>]*>/.exec(await desenhar(t))[0]
  // O que o Resumo e o Horário recebem.
  const recebe = async (t) => /<i>((?:Conf|Mark)[^<]*)<\/i>/.exec(await desenhar(t))[1]

  // Abre só com o departamento aberto na Tabela de Preços; trocou lá em cima, fica só o novo.
  const t = await montar({ departamento: 'celular' })
  assert.match(await botaoLayout(t), /bg-primary/, 'cheio na cor do tema')
  assert.match(textoDe(await menu(t)), /Centro de custo Filtro ligado/)
  assert.equal(await recebe(t), 'ConferenciaResumoTabela/shopee/semanal/celular')
  t.props.departamento = 'mala'
  await esperar()
  assert.deepEqual(marcados(t), ['Mala'])

  // Aberta já no Horário (o link de uma conta, ou o F5 nela): todos, para a conta do link estar na lista.
  // Trocou o departamento, fica só o novo; clicar na aba Horário não mexe nos marcados.
  const link = await montar({ departamento: 'celular', aba: 'horario' })
  assert.deepEqual(marcados(link), ['Celular', 'Eletro', 'Mala'])
  assert.equal(await recebe(link), 'MarketingHorarios/shopee/todos', 'sem cerca e todos marcados: sem filtro')
  link.props.departamento = 'mala'
  await esperar()
  assert.equal(await recebe(link), 'MarketingHorarios/shopee/mala')
  link.props.aba = 'resumo'
  await esperar()
  link.props.aba = 'horario'
  await esperar()
  assert.deepEqual(marcados(link), ['Mala'])

  // Mais de um, A–Z, e o modo. O Horário recebe os mesmos centros.
  t.s.slugsMarcados.value = ['mala', 'eletro']
  t.s.modo.value = 'mensal'
  assert.equal(await recebe(t), 'ConferenciaResumoTabela/shopee/mensal/eletro,mala')
  t.props.aba = 'horario'
  assert.equal(await recebe(t), 'MarketingHorarios/shopee/eletro,mala')
  // O Horário recebe os centros inteiros (casa pelo id ou pelo nome).
  assert.deepEqual(t.s.filtroCentros.value.map((c) => [c.nome, c.segmentId]), [['Eletro', 's-Eletro'], ['Mala', 's-Mala']])
  t.s.marcarCentros(CENTROS)
  assert.doesNotMatch(await botaoLayout(t), /bg-primary/)
  assert.match(textoDe(await menu(t)), /Centro de custo Filtrar/)
  t.s.marcarCentros([])
  assert.deepEqual(t.s.slugsDoFiltro.value, [], 'Limpar: nenhum, e não todos')

  // As linhas abrem uma por vez. Modo: Semanal no padrão, uma marcada só, sem Marcar todas · Limpar.
  t.props.aba = 'resumo'
  t.s.modo.value = 'semanal'
  t.s.marcarCentros(CENTROS)
  t.s.abrirLinha('centros')
  let html = await menu(t)
  assert.match(textoDe(html), /Filtrar Marcar todas · Limpar Celular Eletro Mala Modo de exibição Semanal/)
  assert.equal((html.match(/<input[^>]* checked/g) || []).length, 3)
  t.s.abrirLinha('modo')
  html = await menu(t)
  assert.match(textoDe(html), /Centro de custo Filtrar Modo de exibição Semanal Diário Mensal Quinzenal Semanal/)
  assert.equal((html.match(/<input[^>]* checked/g) || []).length, 1)
  t.s.modo.value = 'mensal'
  assert.match(textoDe(await menu(t)), /Modo de exibição Mensal/)

  // A barra nas 4 plataformas e nas 3 abas: Excel, Modo e "Atualizado em" só no Resumo; "N contas" no Horário;
  // na Conferência, as colunas no Layout (na ordem da tabela, M-480) e o contador. A alça só nela.
  for (const plataforma of ['shopee', 'ml', 'amazon', 'tiktok']) {
    for (const [aba, antes, meio, fim] of [
      ['resumo', '', ' Modo de exibição Semanal Excel', ` Atualizado em — ConferenciaResumoTabela/${plataforma}/semanal/mala`],
      ['horario', '', '', ` 1 conta MarketingHorarios/${plataforma}/mala`],
      ['conferencia', ' Marcar todas · Limpar · Ordem original Conta', ' Conferência Perfil Observação', ' 0 contas · 0 na conferência Conta Centro de custo'],
    ]) {
      const x = await montar({ plataforma, lista: [], departamento: 'mala' })
      x.props.aba = aba
      await esperar()
      x.s.atualizadoEm.value = 'Atualizado em —'
      x.s.contasNoHorario.value = 1
      const html = await desenhar(x, { menus: true })
      const texto = textoDe(html)
      assert.equal(/ordem-|Arraste/.test(html), aba === 'conferencia')
      const esperado = `Layout${antes} Centro de custo Filtro ligado${meio} Atualizar Amazon Geral Mercado Livre Shopee TikTok${fim}`
      assert.equal(texto.slice(0, esperado.length), esperado)
      assert.ok(x.calls.some((c) => c.url.includes(`/execucoes?limite=30&plataforma=${plataforma}`)))
    }
  }

  // Centro novo entra sozinho.
  const novo = await montar({ departamento: 'brinquedos', centros: [centro('Brinquedos'), ...CENTROS] })
  assert.deepEqual(marcados(novo), ['Brinquedos'])

  // Sem /api/segments, a Tabela de Preços passa a lista fixa, sem os ids. M-1001: filtra assim mesmo, pelo slug
  // (antes ficava sem filtro e sem o "Filtrar": quem só vê o Eletro via todos os centros).
  const semIds = await montar({ departamento: 'celular', centros: CENTROS.map((c) => ({ ...c, segmentId: '' })) })
  assert.equal(await recebe(semIds), 'ConferenciaResumoTabela/shopee/semanal/celular')
  assert.equal(textoDe(await menu(semIds)), 'Centro de custo Filtro ligado Modo de exibição Semanal')
  assert.match(await botaoLayout(semIds), /bg-primary/)
  semIds.s.marcarCentros(CENTROS)
  assert.equal(await recebe(semIds), 'ConferenciaResumoTabela/shopee/semanal/todos')

  // A escolha é da pessoa até trocar o departamento: mudar de plataforma e de aba não mexe nela.
  novo.s.marcarCentros(CENTROS)
  novo.props.aba = 'horario'
  await novo.trocar('ml')
  await esperar()
  assert.deepEqual(marcados(novo), ['Celular', 'Eletro', 'Mala'])
}

// M-1001 (Prévia 179): quem tem a cerca dos centros de custo (o /me, `centros_departamentos`) recebe da
// Tabela de Preços só os centros dela: o Layout vem com todos eles marcados, sem "Filtro ligado", e o Resumo, o
// Excel, o Horário e a Conferência ficam sempre com eles (pelo slug, sem precisar do /api/segments).
async function cercaDosCentros() {
  const marcados = (t) => t.s.centrosMarcados.value.map((c) => c.nome)
  const menu = async (t) => /data-menu-layout>([\s\S]*?)<\/dialog>/.exec(await desenhar(t, { menus: true }))[1]
  const botaoLayout = async (t) => /<button[^>]*data-acao="layout"[^>]*>/.exec(await desenhar(t))[0]
  const recebe = async (t) => /<i>((?:Conf|Mark)[^<]*)<\/i>/.exec(await desenhar(t))[1]
  const semId = (...nomes) => nomes.map((n) => ({ ...centro(n), segmentId: '' }))
  const arquivo = (opts) => {
    opts.onResponse({ response: { headers: { get: () => null } } })
    return Promise.resolve(new Blob(['x']))
  }

  // O usuário "teste": só o Eletro, sem a permissão Segmentos (a lista fixa, sem o id).
  const t = await montar({ departamento: 'eletro', centros: semId('Eletro'), cerca: ['eletro'], arquivo })
  assert.equal(t.s.comCerca.value, true)
  assert.deepEqual(marcados(t), ['Eletro'])
  assert.equal(await recebe(t), 'ConferenciaResumoTabela/shopee/semanal/eletro', 'manda o dele mesmo com todos marcados')
  assert.doesNotMatch(await botaoLayout(t), /bg-primary/, 'todos os dela marcados: não é "Filtro ligado"')
  t.s.abrirLinha('centros')
  const html = await menu(t)
  assert.match(textoDe(html), /^Centro de custo Filtrar Marcar todas · Limpar Eletro Modo de exibição Semanal$/)
  assert.equal((html.match(/<input[^>]* checked/g) || []).length, 1)
  // O Excel e o Horário com o mesmo centro.
  await t.s.baixarExcel()
  assert.deepEqual(t.calls.filter((c) => c.url.includes('/resumo.xlsx')).map((c) => c.url.split('?')[1]),
    ['plataforma=shopee&modo=semanal&centros=eletro'])
  t.props.aba = 'horario'
  await esperar()
  assert.equal(await recebe(t), 'MarketingHorarios/shopee/eletro')
  // Limpar: nenhum, e o Layout liga.
  t.s.marcarCentros([])
  assert.equal(await recebe(t), 'MarketingHorarios/shopee/')
  assert.match(await botaoLayout(t), /bg-primary/)

  // Conferência: só as contas do Eletro, mesmo com todos os dela marcados (o servidor já manda só elas).
  const conta = (nome, centros) => ({
    id: `id-${nome}`, plataforma: 'shopee', nome, ativo: true, centros_custo: centros, adspower_user_id: null,
    observacao_coleta: null, store_info_id: null,
  })
  const lista = [conta('Vita', ['Celular', 'Eletro']), conta('Kia', ['Celular']), conta('Inova', ['Mala']), conta('Nova', ['Eletro'])]
  const c = await montar({ aba: 'conferencia', lista: [], contas: { shopee: lista }, departamento: 'eletro', centros: semId('Eletro'), cerca: ['eletro'] })
  await esperar()
  assert.deepEqual(c.s.contasVisiveis.value.map((x) => x.nome), ['Nova', 'Vita'])
  assert.match(textoDe(await desenhar(c)), /2 contas · 2 na conferência/)

  // Dois centros (Celular e Eletro), aberta no Eletro: os dois marcados, sem "Filtro ligado"; trocar o departamento
  // não desmarca o outro. O Geral vem do servidor (a tabela mostra com 2 ou mais).
  const dois = await montar({ departamento: 'eletro', centros: CENTROS.slice(0, 2), cerca: ['celular', 'eletro'] })
  assert.deepEqual(marcados(dois), ['Celular', 'Eletro'])
  assert.equal(await recebe(dois), 'ConferenciaResumoTabela/shopee/semanal/celular,eletro')
  assert.doesNotMatch(await botaoLayout(dois), /bg-primary/)
  dois.props.departamento = 'celular'
  await esperar()
  assert.deepEqual(marcados(dois), ['Celular', 'Eletro'])
  dois.s.slugsMarcados.value = ['celular']
  assert.equal(await recebe(dois), 'ConferenciaResumoTabela/shopee/semanal/celular')
  assert.match(await botaoLayout(dois), /bg-primary/)

  // O administrador: como antes (M-427), só o departamento aberto, com o "Filtro ligado".
  const adm = await montar({ departamento: 'eletro', cerca: null })
  assert.deepEqual([adm.s.comCerca.value, marcados(adm)], [false, ['Eletro']])
  assert.equal(await recebe(adm), 'ConferenciaResumoTabela/shopee/semanal/eletro')
  assert.match(await botaoLayout(adm), /bg-primary/)

  // Quem não é administrador e tem todos os centros (sem cerca), com ou sem a permissão Segmentos (com ou sem
  // o id): abre com todos marcados, sem "Filtro ligado" e sem filtro (todos, o Geral), como vê hoje
  // (decisão da coordenadora, 17/12). O filtro funciona pelo slug.
  for (const centros of [CENTROS, semId('Celular', 'Eletro', 'Mala')]) {
    const todos = await montar({ departamento: 'eletro', centros, cerca: null, admin: false, arquivo })
    assert.deepEqual([todos.s.comCerca.value, marcados(todos)], [false, ['Celular', 'Eletro', 'Mala']])
    assert.equal(await recebe(todos), 'ConferenciaResumoTabela/shopee/semanal/todos')
    assert.doesNotMatch(await botaoLayout(todos), /bg-primary/)
    todos.s.abrirLinha('centros')
    assert.match(textoDe(await menu(todos)), /^Centro de custo Filtrar Marcar todas · Limpar Celular Eletro Mala /)
    await todos.s.baixarExcel()
    assert.deepEqual(todos.calls.filter((c) => c.url.includes('/resumo.xlsx')).map((c) => c.url.split('?')[1]),
      ['plataforma=shopee&modo=semanal'])
    // Trocar o departamento não desmarca os outros.
    todos.props.departamento = 'mala'
    await esperar()
    assert.deepEqual(marcados(todos), ['Celular', 'Eletro', 'Mala'])
    todos.s.slugsMarcados.value = ['mala']
    assert.equal(await recebe(todos), 'ConferenciaResumoTabela/shopee/semanal/mala')
    assert.match(await botaoLayout(todos), /bg-primary/)
    todos.props.aba = 'horario'
    await esperar()
    assert.equal(await recebe(todos), 'MarketingHorarios/shopee/mala')
  }
}

async function plataformas() {
  // O andamento do ML: as frases do servidor (sem AdsPower) e a mesma releitura de 20 s.
  const doMl = { ml: [execResumo(ID_NOVO, 'coletando', '2026-10-09T12:00:00Z', { plataforma: 'ml' })] }
  {
    const t = await montar({ plataforma: 'ml', detalhes: { [ID_NOVO]: detalhe(ID_NOVO, 'coletando') }, listas: doMl })
    assert.match(textoDe(await desenhar(t)), /Coletando as contas .* O servidor lê uma conta por vez/)
    assert.deepEqual(t.relogio.pendentes().map((x) => x.ms), [20000])
    assert.deepEqual(Object.keys(t.s.COLETA_TXT), ['shopee', 'ml', 'amazon', 'tiktok'])
    assert.ok(!/AdsPower|robô do Mac/.test(t.s.COLETA_TXT.ml))
  }

  // Trocou no meio do acompanhamento: o andamento da Shopee sai, o timer para e entra a rodada da nova.
  {
    const t = await montar({ detalhes: { ...DET, [ID_NOVO]: detalhe(ID_NOVO, 'coletando') }, listas: doMl })
    await t.trocar('tiktok')
    assert.deepEqual([t.s.andamento.value, t.relogio.pendentes().length], [null, 0])
    await t.trocar('ml')
    await esperar()
    await esperar()
    assert.equal(t.s.andamento.value.execucao.id, ID_NOVO)
  }

  // A lista da Shopee que chega depois da troca não entra no ML.
  {
    let soltar
    const t = await montar({ lista: () => new Promise((r) => { soltar = () => r(LISTA) }), detalhes: DET })
    await t.trocar('ml')
    soltar()
    await esperar()
    await esperar()
    assert.equal(t.s.rodada.value, null)
  }
}

// M-431: as contas com tabela em Contas, as colunas do Layout e o filtro do Resumo.
async function contas() {
  const conta = (nome, centros, over = {}) => ({
    id: `id-${nome}`, store_info_id: `loja-${nome}`, plataforma: 'shopee', nome, grupo: 'celular', centros_custo: centros,
    ativo: true, ordem: 0, conta_key: nome.toLowerCase(), observacao: 'nota de dentro', observacao_coleta: null, adspower_user_id: `perfil-${nome}`, ...over,
  })
  const LISTA_CONTAS = [
    conta('Vita', ['Celular', 'Eletro'], { observacao_coleta: 'Atualizado em 02/12/2026 — conta deslogada no perfil' }),
    conta('área', ['celular']), // outra caixa: casa com o "Celular" do Layout
    conta('Inova', ['Mala'], { adspower_user_id: null }),
    conta('Solta', [], { ativo: false }),
    conta('Nova', ['Eletro'], { id: null, ativo: false, adspower_user_id: null }),
  ]
  const abrir = (over = {}) => montar({ aba: 'conferencia', lista: [], contas: { shopee: LISTA_CONTAS }, ...over })
  // As linhas da tabela: o texto de cada célula ([x] = caixinha marcada).
  const linhas = async (t) => (await desenhar(t)).split('<tbody>')[1].split('</tr>').filter((l) => l.includes('<td')).map((l) =>
    [...l.matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map((m) => textoDe(m[1].replace(/<input[^>]*type="checkbox"[^>]*>/, (c) => (/ checked/.test(c) ? '[x]' : '[ ]')))).join(' | '))
  const nomes = (t) => t.s.contasVisiveis.value.map((c) => c.nome)
  const envios = (t) => t.calls.filter((c) => c.opts?.method).map((c) => [c.opts.method, c.url, c.opts.body])
  const acharConta = (t, nome) => t.s.contas.value.find((c) => c.nome === nome)

  // Lida só ao abrir a aba; A–Z, com as 5 colunas. Vazio "—": a observação da conta não entra.
  const t = await montar({ lista: [], contas: { shopee: LISTA_CONTAS } })
  assert.ok(!t.calls.some((c) => c.url.includes('/contas')), 'o Resumo não lê as contas')
  t.props.aba = 'conferencia'
  await esperar()
  await esperar()
  assert.deepEqual(await linhas(t), [
    'área | celular | [x] | perfil-área | —',
    'Inova | Mala | [x] | — | —',
    'Nova | Eletro | [ ] | — | —',
    'Solta | — | [ ] | perfil-Solta | —',
    'Vita | Celular, Eletro | [x] | perfil-Vita | Atualizado em 02/12/2026 — conta deslogada no perfil',
  ])
  assert.match(textoDe(await desenhar(t)), /^Layout Atualizar 5 contas · 3 na conferência Conta Centro de custo Conferência Perfil Observação /)

  // O filtro é o do Resumo: sem maiúscula nem acento; conta sem centro só some com ele ligado.
  t.s.slugsMarcados.value = ['celular']
  assert.deepEqual(nomes(t), ['área', 'Vita'])
  t.s.slugsMarcados.value = ['mala']
  assert.match(textoDe(await desenhar(t)), /Atualizar 1 conta · 1 na conferência/)
  t.s.marcarCentros([])
  assert.deepEqual([await linhas(t), t.s.contador.value], [['—'], '0 contas · 0 na conferência'])
  assert.deepEqual(nomes(await abrir({ departamento: 'eletro' })), ['Nova', 'Vita'], 'abre no departamento')
  t.s.marcarCentros(CENTROS)

  // As colunas: esconder uma tira o cabeçalho e as células; o Limpar tira a tabela.
  t.s.colunas.value = t.s.COLUNAS.filter((c) => c !== 'Perfil')
  assert.match(textoDe(await desenhar(t)), /Conta Centro de custo Conferência Observação área celular — Inova/)
  t.s.colunas.value = []
  assert.match(textoDe(await desenhar(t)), /na conferência Nenhuma coluna marcada no Layout\.$/)
  t.s.colunas.value = [...t.s.COLUNAS]

  // A caixinha grava pelo PUT e o contador muda depois dele.
  const salvando = t.s.marcar(acharConta(t, 'Vita'))
  assert.equal(t.s.contador.value, '5 contas · 3 na conferência', 'espera o servidor')
  await salvando
  assert.deepEqual(envios(t), [['PUT', `${BASE}/contas/id-Vita`, { ativo: false }]])
  assert.equal(t.s.contador.value, '5 contas · 2 na conferência')
  assert.deepEqual(t.toastLog.at(-1), ['success', 'Conta salva', 'Vita: vale a partir da próxima conferência.'])

  // O nome: texto até o clique; sair do campo grava só o que mudou (vazio ou igual, não).
  const campo = /<input[^>]*maxlength="60"[^>]*value="Vita"/
  assert.doesNotMatch(await desenhar(t), campo)
  const trocarNome = (nome, antes = () => {}) => {
    t.s.abrirNome(acharConta(t, 'Vita'))
    t.s.nomeNovo.value = nome
    antes()
    t.s.salvarNome(acharConta(t, 'Vita'))
  }
  t.s.abrirNome(acharConta(t, 'Vita'))
  assert.match(await desenhar(t), campo)
  trocarNome('  ')
  trocarNome(' Vita ')
  trocarNome('abc', () => { t.s.editando.value = null }) // Esc: o campo fecha e depois perde o foco
  assert.deepEqual([t.s.editando.value, envios(t).length], [null, 1])
  trocarNome(' Azul ')
  await esperar()
  assert.deepEqual(envios(t).at(-1), ['PUT', `${BASE}/contas/id-Vita`, { nome: 'Azul' }])
  // A linha fica no lugar (se andasse, o nome aberto na vizinha perdia o foco e ia pela metade).
  assert.deepEqual(nomes(t), ['área', 'Inova', 'Nova', 'Solta', 'Azul'])
  // Reaberto antes de o servidor responder, o campo mostra o nome de antes: sair sem mexer não desfaz a troca.
  {
    let responder
    const x = await abrir({ put: (salva) => new Promise((ok) => { responder = () => ok(salva) }) })
    x.s.abrirNome(acharConta(x, 'Vita'))
    x.s.nomeNovo.value = 'Azul'
    x.s.salvarNome(acharConta(x, 'Vita'))
    await esperar()
    x.s.abrirNome(acharConta(x, 'Vita'))
    responder()
    await esperar()
    x.s.salvarNome(acharConta(x, 'Azul'))
    await esperar()
    assert.deepEqual(envios(x).map((e) => e[2]), [{ nome: 'Azul' }])
  }

  // Mudanças enquanto outra grava: nenhuma se perde, uma de cada vez. Só a caixinha que está na fila
  // trava, e o nome que está sendo digitado continua no campo.
  {
    const respostas = []
    const f = await abrir({ put: (salva) => new Promise((ok, erro) => respostas.push({ ok: () => ok(salva), erro: () => erro({ statusCode: 500 }) })) })
    f.s.marcar(acharConta(f, 'Vita'))
    f.s.marcar(acharConta(f, 'Inova'))
    f.s.abrirNome(acharConta(f, 'área'))
    f.s.nomeNovo.value = 'Area 2'
    f.s.salvarNome(acharConta(f, 'área'))
    f.s.abrirNome(acharConta(f, 'Solta'))
    f.s.nomeNovo.value = 'Solt'
    await esperar()
    assert.deepEqual(envios(f).map((e) => e[2]), [{ ativo: false }], 'a 2ª espera a 1ª')
    assert.equal(((await desenhar(f)).match(/<input type="checkbox"[^>]* disabled/g) || []).length, 2)
    respostas[0].erro()
    await esperar()
    respostas[1].ok()
    await esperar()
    respostas[2].ok()
    await esperar()
    assert.deepEqual(envios(f).map((e) => [e[1].split('/').at(-1), e[2]]), [
      ['id-Vita', { ativo: false }], ['id-Inova', { ativo: false }], [encodeURIComponent('id-área'), { nome: 'Area 2' }],
    ], 'a recusa da 1ª não para as outras')
    assert.deepEqual([f.s.marcando.value, f.s.contador.value, nomes(f)[0]], [[], '5 contas · 2 na conferência', 'Area 2'])
    assert.match(await desenhar(f), /<input[^>]*value="Solt"/)
  }

  // Sem cadastro: marcar cria (M-423), e o id que volta é o usado depois.
  const n = await abrir({ criar: () => Promise.resolve({ ...LISTA_CONTAS[4], id: 'criada', ativo: true }) })
  await n.s.marcar(acharConta(n, 'Nova'))
  assert.deepEqual(envios(n), [['POST', `${BASE}/contas`, { plataforma: 'shopee', store_info_id: 'loja-Nova' }]])
  assert.deepEqual([n.s.contador.value, acharConta(n, 'Nova').id], ['5 contas · 4 na conferência', 'criada'])
  // Sem id e sem loja não tem o que criar: travada, e sem nome para trocar.
  const travada = await desenhar(await abrir({ contas: { shopee: [{ ...LISTA_CONTAS[4], store_info_id: null }] } }))
  assert.match(travada, /<input type="checkbox"[^>]* disabled/)
  assert.ok(!travada.includes('<button type="button" class="block w-full truncate'))

  // Recusou: avisa e a caixinha redesenha (volta ao que está salvo).
  const r = await abrir({ put: () => Promise.reject({ statusCode: 404, data: { detail: { code: 'conta_nao_encontrada' } } }) })
  await r.s.marcar(acharConta(r, 'Vita'))
  assert.deepEqual(r.toastLog.at(-1), ['error', 'Não consegui salvar a conta', 'Essa conta não existe mais.'])
  assert.deepEqual([r.s.versaoContas.value, r.s.marcando.value, r.s.contador.value], [1, [], '5 contas · 3 na conferência'])
  for (const code of ['conta_sem_integracao', 'conta_sem_loja_bling', 'integracao_em_uso', 'loja_bling_em_uso']) {
    assert.ok(L.ERROS_CONFERENCIA[code], `frase para ${code}`)
  }
  assert.ok(!/Bling/.test(JSON.stringify(L.ERROS_CONFERENCIA)), 'as frases de erro também não citam o Bling')

  // A Observação é relida quando a rodada acaba, ao voltar para o navegador e ao abrir a aba.
  {
    let noServidor = [conta('Vita', ['Celular'], { observacao_coleta: 'velha' }), conta('Zeta', ['Celular'])]
    let fim = 'coletando'
    let segurar
    let lista = LISTA
    const t2 = await montar({
      aba: 'conferencia',
      lista: () => lista,
      contas: { shopee: () => (segurar ? new Promise(segurar) : Promise.resolve(noServidor)) },
      detalhes: { [ID_COLETANDO]: () => Promise.resolve(detalhe(ID_COLETANDO, fim)) },
      put: () => Promise.resolve(conta('Zeta', ['Celular'], { ativo: false })),
    })
    const obs = () => t2.s.contas.value.map((c) => c.observacao_coleta)
    assert.deepEqual(obs(), ['velha', null])
    fim = 'pronto'
    lista = []
    noServidor = [conta('Zeta', ['Celular'], { observacao_coleta: 'nova' }), conta('Vita', ['Celular'])]
    await t2.relogio.disparar(20000)
    assert.deepEqual([obs(), nomes(t2)], [[null, 'nova'], ['Vita', 'Zeta']], 'a rodada acabou')
    // Marcou no meio da releitura: a caixinha gravada não volta.
    let soltar
    segurar = (ok) => { soltar = () => ok([conta('Vita', ['Celular'], { observacao_coleta: 'depois' }), conta('Zeta', ['Celular'])]) }
    t2.ouvintes.get('visibilitychange')()
    await esperar()
    await t2.s.marcar(acharConta(t2, 'Zeta'))
    soltar()
    await esperar()
    assert.deepEqual([obs(), t2.s.contador.value], [['depois', null], '2 contas · 1 na conferência'])
    // A releitura que falha não tira a lista da tela.
    segurar = (_, erro) => erro({ statusCode: 500 })
    t2.ouvintes.get('visibilitychange')()
    await esperar()
    assert.deepEqual((await linhas(t2)).length, 2)
    segurar = null
    noServidor = [conta('Vita', ['Celular'], { observacao_coleta: 'aba' })]
    t2.props.aba = 'resumo'
    await esperar()
    t2.props.aba = 'conferencia'
    await esperar()
    await esperar()
    assert.deepEqual(obs(), ['aba'])
  }

  // Foi a outra plataforma e voltou com gravações na fila: a lista é lida depois delas.
  {
    const banco = { A: true, B: true, C: true }
    const puts = []
    let demora = Promise.resolve()
    const v = await abrir({
      contas: {
        shopee: () => {
          const lida = Object.keys(banco).map((n) => conta(n, ['Celular'], { ativo: banco[n] }))
          return demora.then(() => lida)
        },
        ml: [],
      },
      put: (salva) => new Promise((ok) => puts.push((n) => { banco[n] = false; ok(salva) })),
    })
    v.s.marcar(acharConta(v, 'A'))
    v.s.marcar(acharConta(v, 'B'))
    let soltar
    demora = new Promise((ok) => { soltar = ok })
    await v.trocar('ml')
    await v.trocar('shopee')
    await esperar()
    puts[0]('A')
    await esperar()
    puts[1]('B')
    await esperar()
    soltar()
    await esperar()
    assert.equal(v.s.contador.value, '3 contas · 1 na conferência')
  }

  // A lista não veio: erro com Tentar de novo.
  const semLista = await abrir({ contas: { shopee: () => Promise.reject({ statusCode: 500 }) } })
  assert.match(textoDe(await desenhar(semLista)), /^Layout Atualizar Não consegui carregar as contas .* Tentar de novo$/)
  // O servidor recusou a caixinha: ela volta.
  const tk = await abrir({
    plataforma: 'tiktok', contas: { tiktok: [conta('Jlas', ['Celular'], { id: null, plataforma: 'tiktok' })] },
    criar: () => Promise.reject({ statusCode: 409, data: { detail: 'O TikTok ainda não está liberado na Conferência' } }),
  })
  assert.equal(tk.s.contador.value, '1 conta · 1 na conferência')
  await tk.s.marcar(acharConta(tk, 'Jlas'))
  assert.deepEqual(tk.toastLog.at(-1), ['error', 'Não consegui salvar a conta', 'O TikTok ainda não está liberado na Conferência'])
  assert.deepEqual([tk.s.versaoContas.value, tk.s.contador.value], [1, '1 conta · 1 na conferência'])

  // Trocou de plataforma: as contas da outra; a resposta atrasada da Shopee (lista ou gravação) não entra.
  let soltar
  let responder
  const m = await abrir({
    contas: { shopee: () => new Promise((ok) => { soltar = () => ok(LISTA_CONTAS) }), ml: [conta('Do ML', ['Mala'])], amazon: [conta('Kia', ['Mala'])] },
    put: (salva) => new Promise((ok) => { responder = () => ok(salva) }),
  })
  m.trocar('ml')
  soltar()
  await esperar()
  assert.deepEqual(nomes(m), ['Do ML'])
  const gravando = m.s.marcar(acharConta(m, 'Do ML'))
  m.props.aba = 'resumo'
  await m.trocar('amazon')
  responder()
  await gravando
  assert.equal(m.s.contas.value, null, 'a lista da Amazon continua por ler')
  m.props.aba = 'conferencia'
  await esperar()
  await esperar()
  assert.deepEqual(nomes(m), ['Kia'])
}

// M-480: arrastar a linha no Layout muda a ordem das colunas da Conferência.
async function ordemDasColunas() {
  const FABRICA = ['Conta', 'Centro de custo', 'Conferência', 'Perfil', 'Observação']
  const CELULAS = { Conta: 'Vita', 'Centro de custo': 'Celular', Conferência: '', Perfil: 'p1', Observação: 'deslogada' }
  const vita = {
    id: 'v', store_info_id: 'l', plataforma: 'shopee', nome: 'Vita', grupo: 'celular', centros_custo: ['Celular'],
    ativo: true, observacao_coleta: 'deslogada', adspower_user_id: 'p1',
  }
  const abrir = (over = {}) => montar({ aba: 'conferencia', lista: [], contas: { shopee: [vita] }, ...over })
  const celulas = (html, tag) => [...html.matchAll(new RegExp(`<${tag} class="([^"]*)"[^>]*>([\\s\\S]*?)</${tag}>`, 'g'))]
    .map((m) => ({ classe: m[1].split(' '), texto: textoDe(m[2]), html: m[2] }))
  // Menu, cabeçalho e linha com as colunas `naTela` (`noMenu`: todas, marcadas ou não), a 1ª parada e só ela.
  async function confere(t, naTela, onde, noMenu = naTela) {
    const html = await desenhar(t, { menus: true })
    const [menu, tabela] = html.split('<table ')
    const itens = menu.split('</dialog>')[0].split(/<div class="ordem-item"[^>]* data-ordem-item=/).slice(1)
    assert.deepEqual(itens.map((i) => /^"([^"]+)"/.exec(i)[1]), noMenu, `${onde}: menu`)
    assert.deepEqual(itens.map((i) => / checked/.test(/<input[^>]*>/.exec(i)[0])), noMenu.map((c) => naTela.includes(c)), `${onde}: caixinhas`)
    const [th, td] = [celulas(tabela, 'th'), celulas(tabela, 'td')]
    assert.deepEqual(th.map((c) => c.texto), naTela, `${onde}: cabeçalho`)
    assert.deepEqual(td.map((c) => c.texto), naTela.map((c) => CELULAS[c]), `${onde}: linha`)
    for (const linha of [th, td]) {
      linha.forEach((c, i) => {
        assert.equal(c.classe.includes('sticky') && c.classe.includes('left-0'), i === 0, `${onde}: parada ${naTela[i]}`)
        assert.ok(c.classe.includes(naTela[i] === 'Conta' ? 'text-left' : 'text-center'), `${onde}: lado ${naTela[i]}`)
      })
    }
    assert.ok(td[0].classe.includes('bg-background'), `${onde}: a parada com fundo`)
    assert.equal(tabela.includes('min-w-[1100px]'), naTela.includes('Observação'), `${onde}: largura`)
    return { html, itens, th, td }
  }

  // Sem arrastar: a de hoje, com as larguras de hoje.
  const t = await abrir()
  const { th } = await confere(t, FABRICA, 'de fábrica')
  assert.deepEqual(th.map((c) => c.classe.filter((x) => /w-/.test(x)).join(' ')), ['w-[240px] max-sm:w-[130px]', 'w-[200px]', 'w-[160px]', 'w-[200px]', ''])

  // Os exemplos do pedido. Nada é relido, e a ordem mexida não acende o Layout.
  const lidas = t.calls.length
  t.soltar('Observação', 'Centro de custo')
  await confere(t, ['Conta', 'Observação', 'Centro de custo', 'Conferência', 'Perfil'], 'Observação em 2º')
  t.soltar('Observação', 'Conta') // larga demais para ficar parada no celular
  const larga = await confere(t, ['Observação', 'Conta', 'Centro de custo', 'Conferência', 'Perfil'], 'Observação em 1º')
  for (const linha of [larga.th, larga.td]) assert.deepEqual(linha.map((c) => c.classe.includes('max-sm:static')), [true, false, false, false, false])
  // Com poucas marcadas, a Observação parada não fica com a largura das escondidas (cobriria a Conta).
  const minima = (html) => /min-width:\s*(\d+px)/.exec(html.split('<table ')[1].split('>')[0])?.[1]
  assert.equal(minima(larga.html), '1100px')
  t.s.colunas.value = ['Conta', 'Observação']
  assert.equal(minima((await confere(t, ['Observação', 'Conta'], 'só duas', t.s.colunasOrdenadas.value)).html), '500px')
  t.s.colunas.value = [...t.s.COLUNAS]
  t.s.ordemOriginal()
  t.soltar('Perfil', 'Conta')
  const nova = ['Perfil', 'Conta', 'Centro de custo', 'Conferência', 'Observação']
  const { html, td } = await confere(t, nova, 'Perfil em 1º')
  assert.match(td[1].html, /^\s*<button type="button" class="block w-full truncate text-left">Vita</, 'o nome continua editável')
  assert.match(td[3].html, /<input type="checkbox"[^>]* aria-label="Vita na conferência" checked/)
  assert.doesNotMatch(/<button[^>]*data-acao="layout"[^>]*>/.exec(html)[0], /bg-primary/)
  assert.equal(t.calls.length, lidas, 'sem reler o servidor')

  // Marcar e desmarcar não mexem na ordem: a escondida guarda o lugar, e a 1ª à vista é a parada.
  t.s.colunas.value = ['Observação', 'Conferência', 'Centro de custo']
  await confere(t, ['Centro de custo', 'Conferência', 'Observação'], 'sem Perfil e Conta', nova)
  t.s.colunas.value = []
  const vazia = textoDe(await desenhar(t))
  assert.match(vazia, /1 conta · 1 na conferência Nenhuma coluna marcada no Layout\.$/)
  t.s.colunas.value = [...t.s.COLUNAS]
  await confere(t, nova, 'Marcar todas')

  // Ordem original: a de fábrica; as caixinhas e o filtro ficam. Sem conta no filtro, o traço tem a largura da tabela.
  t.s.colunas.value = ['Perfil', 'Conta']
  t.s.slugsMarcados.value = ['celular']
  t.s.ordemOriginal()
  await confere(t, ['Conta', 'Perfil'], 'Ordem original', FABRICA)
  assert.deepEqual(t.s.slugsMarcados.value, ['celular'])
  t.s.slugsMarcados.value = ['mala']
  assert.match(await desenhar(t), /<td colspan="2" class="h-\[34px\] text-center">—<\/td>/)

  // Trocar de aba e de plataforma não mexe na ordem; aberta de novo (a página recarregada), a de fábrica.
  t.s.marcarCentros(CENTROS)
  t.s.colunas.value = [...t.s.COLUNAS]
  t.soltar('Conta', null)
  t.props.aba = 'resumo'
  await t.trocar('ml')
  t.props.aba = 'conferencia'
  await t.trocar('shopee')
  await esperar()
  await esperar()
  await confere(t, [...FABRICA.slice(1), 'Conta'], 'ida e volta')
  await confere(await abrir(), FABRICA, 'recarregada')

  // O menu: três botões numa linha (6px entre eles); a alça fora do label; no Centro de custo, o Filtrar e a caixa
  // dos centros no mesmo bloco, onde ele estiver. Amarelo e Azul: só as cores do tema.
  const m = await abrir()
  m.soltar('Centro de custo', null)
  m.s.abrirLinha('centros')
  const menu = await confere(m, ['Conta', 'Conferência', 'Perfil', 'Observação', 'Centro de custo'], 'Centro de custo no fim')
  assert.match(menu.html, /<div class="flex h-6 items-center gap-\[6px\] whitespace-nowrap px-1"><button/)
  assert.match(menu.html, /<button type="button" class="text-primary hover:underline">Ordem original<\/button>/)
  for (const i of menu.itens) {
    assert.match(i, /^"[^"]+"><div class="[^"]*\bordem-linha"><span class="ordem-alca" title="Arraste para mudar a ordem" aria-hidden="true"><\/span><label /)
    assert.doesNotMatch(i, /(text|bg|border)-(blue|yellow|amber|green|red)-\d/)
  }
  assert.deepEqual(menu.itens.map((i) => textoDe(`<${i}`)),
    ['Conta', 'Conferência', 'Perfil', 'Observação', 'Centro de custo Filtrar Marcar todas · Limpar Celular Eletro Mala'])
  assert.match(tpl, /@pointerdown="aba === 'conferencia' && pegarColuna\(col, \$event\)"/)
}

run().catch((e) => {
  console.error(e)
  process.exit(1)
})
